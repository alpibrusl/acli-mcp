"""ACLI introspect JSON -> MCP tool specs (pure, framework-agnostic).

ACLI (alpibrusl/acli) CLIs self-describe via `<bin> introspect`, emitting a
command tree:

    { "name", "version", "description",
      "flags":       [ {"name","short","description","type":"bool|str","default"} ],
      "subcommands": [ {"name","description","flags","positionals",
                        "subcommands"?} ],
      "positionals": [ {"name","description","required"} ] }

This module turns that tree into MCP tool definitions: one tool per LEAF command
(a command with no subcommands), with a JSON-Schema built from its flags +
positionals. Command results come back in the ACLI envelope
`{ok, command, data|error, meta}`.

Pure: no I/O, no MCP/subprocess deps — trivially unit-testable. The runtime
bridge (server.py) wraps these with FastMCP + subprocess execution.
"""
from __future__ import annotations

import json
from typing import Any

# ACLI flag/positional types -> JSON-Schema types.
_TYPE_MAP = {"str": "string", "bool": "boolean", "int": "integer", "float": "number"}

# Auto-injected ACLI flags we don't surface as tool params (we add --output ourselves).
_SKIP_FLAGS = {"output"}


def _flag_schema(flag: dict) -> dict:
    return {
        "type": _TYPE_MAP.get(flag.get("type", "str"), "string"),
        "description": flag.get("description", ""),
    }


def _tool_spec(node: dict, path: list[str]) -> dict:
    """Build a tool spec for one leaf command at `path`."""
    props: dict[str, Any] = {}
    required: list[str] = []

    for p in node.get("positionals", []) or []:
        props[p["name"]] = {"type": "string", "description": p.get("description", "")}
        if p.get("required"):
            required.append(p["name"])

    flags = [f for f in (node.get("flags", []) or []) if f.get("name") not in _SKIP_FLAGS]
    for f in flags:
        props[f["name"]] = _flag_schema(f)

    schema: dict[str, Any] = {"type": "object", "properties": props}
    if required:
        schema["required"] = required

    return {
        "name": "_".join(path),
        "description": node.get("description", ""),
        "path": path,
        "input_schema": schema,
        "positionals": [p["name"] for p in (node.get("positionals", []) or [])],
        "flags": [f["name"] for f in flags],
        "flag_types": {f["name"]: f.get("type", "str") for f in flags},
    }


def _walk(node: dict, path: list[str], out: list[dict]) -> None:
    subs = node.get("subcommands") or []
    if subs:
        for s in subs:
            _walk(s, path + [s["name"]], out)
    else:
        out.append(_tool_spec(node, path))


def tools_from_introspect(doc: dict) -> list[dict]:
    """Return one tool spec per leaf command in an ACLI introspect document.

    Accepts either the raw tree or an ACLI envelope ({"data": <tree>})."""
    if "subcommands" not in doc and isinstance(doc.get("data"), dict):
        doc = doc["data"]
    out: list[dict] = []
    for s in doc.get("subcommands", []) or []:
        _walk(s, [s["name"]], out)
    return out


def build_argv(
    binary: str,
    spec: dict,
    args: dict,
    output_json: bool = True,
    global_flags: dict | None = None,
) -> list[str]:
    """Build the argv to invoke a leaf command: [bin, --global..., path..., positionals..., --flags..., --output json]."""
    argv = [binary]
    for k, v in (global_flags or {}).items():
        if v not in (None, ""):
            argv += [f"--{k}", str(v)]
    argv += list(spec["path"])

    for name in spec["positionals"]:
        if name in args and args[name] not in (None, ""):
            argv.append(str(args[name]))

    for name in spec["flags"]:
        if name not in args or args[name] in (None, ""):
            continue
        if spec["flag_types"].get(name, "str") == "bool":
            if args[name] in (True, "true", "True", 1, "1"):
                argv.append(f"--{name}")
        else:
            argv += [f"--{name}", str(args[name])]

    if output_json:
        argv += ["--output", "json"]
    return argv


def parse_envelope(stdout: str) -> dict:
    """Parse an ACLI command's stdout into a dict.

    Handles a JSON object, an NDJSON stream (returns the last JSON line), or
    falls back to wrapping plain text."""
    s = (stdout or "").strip()
    if not s:
        return {"ok": False, "error": "empty output"}
    try:
        return json.loads(s)
    except Exception:
        last = None
        for line in s.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                last = json.loads(line)
            except Exception:
                pass
        return last if last is not None else {"ok": True, "data": s}
