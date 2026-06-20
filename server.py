"""acli-mcp — expose any ACLI CLI as an MCP server.

Loads an ACLI CLI's `introspect` command tree and registers each leaf command as
an MCP tool (schema from the command's flags + positionals). On a tools/call it
runs the CLI as a subprocess with `--output json` and returns the parsed ACLI
envelope. Any ACLI tool (e.g. elu-cli) becomes an MCP server with no hand-written
tool definitions — the CLI is the single source of truth.

Each tool is registered as a real, typed Python function (built at runtime from
the command's schema) so FastMCP validates args properly; CLI flag names with
hyphens are exposed as snake_case params and mapped back when building argv.

Env:
  ACLI_BIN              CLI binary/command (default "elu")
  ACLI_ENV              optional --env global flag passed to every call
  ACLI_INTROSPECT_JSON  optional cached introspect JSON (else run `<bin> introspect`)
  MCP_TRANSPORT         stdio (default) | http | sse ; MCP_HOST / MCP_PORT
"""
from __future__ import annotations

import json
import keyword
import os
import subprocess

from fastmcp import FastMCP
from fastmcp.tools import Tool

import translate

ACLI_BIN = os.environ.get("ACLI_BIN", "elu")
SUBPROCESS_TIMEOUT_S = float(os.environ.get("ACLI_TIMEOUT_S", "120"))

_PY_TYPE = {"string": "str", "boolean": "bool", "integer": "int", "number": "float"}
_SPECS: dict[str, dict] = {}  # tool name -> spec, for dispatch


def _global_flags() -> dict:
    env = os.environ.get("ACLI_ENV")
    return {"env": env} if env else {}


def load_introspect() -> dict:
    """Get the ACLI command tree — from ACLI_INTROSPECT_JSON or `<bin> introspect`.

    Resilient: returns an empty tree (zero tools) on any failure, so importing
    this module never crashes when the CLI isn't installed/configured yet."""
    try:
        path = os.environ.get("ACLI_INTROSPECT_JSON")
        if path and os.path.exists(path):
            with open(path) as f:
                return json.load(f)
        out = subprocess.run(
            [ACLI_BIN, "introspect", "--output", "json"],
            capture_output=True, text=True, timeout=SUBPROCESS_TIMEOUT_S,
        )
        return translate.parse_envelope(out.stdout)
    except Exception:  # noqa: BLE001
        return {"subcommands": []}


def _dispatch(tool_name: str, cli_args: dict) -> dict:
    """Run the CLI command for a tool and return the parsed ACLI envelope."""
    spec = _SPECS[tool_name]
    argv = translate.build_argv(ACLI_BIN, spec, cli_args, True, _global_flags())
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=SUBPROCESS_TIMEOUT_S)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"exec failed: {exc}"}
    out = r.stdout if r.stdout.strip() else r.stderr
    return translate.parse_envelope(out)


def _py_ident(name: str) -> str:
    s = name.replace("-", "_").replace(".", "_")
    return f"{s}_" if keyword.iskeyword(s) or not s.isidentifier() else s


def _build_tool_fn(spec: dict):
    """Codegen a typed function for a leaf command so FastMCP derives a real schema."""
    props = spec["input_schema"]["properties"]
    required = set(spec["input_schema"].get("required", []))
    # positionals first (required), then flags; preserve order, dedupe.
    order, seen = [], set()
    for cli in spec["positionals"] + spec["flags"]:
        if cli not in seen:
            seen.add(cli)
            order.append(cli)
    pymap = {}  # py_name -> cli_name
    req_sig, opt_sig, arg_pairs = [], [], []
    for cli in order:
        py = _py_ident(cli)
        pymap[py] = cli
        pyt = _PY_TYPE.get(props.get(cli, {}).get("type", "string"), "str")
        arg_pairs.append(f"{cli!r}: {py}")
        if cli in required:
            req_sig.append(f"{py}: {pyt}")
        else:
            opt_sig.append(f"{py}: Optional[{pyt}] = None")
    sig = ", ".join(req_sig + opt_sig)
    src = (
        f"def _tool({sig}) -> dict:\n"
        f"    return _dispatch({spec['name']!r}, {{{', '.join(arg_pairs)}}})\n"
    )
    ns = {"_dispatch": _dispatch, "Optional": __import__("typing").Optional}
    exec(src, ns)  # noqa: S102 - source is built from sanitized names + types only
    fn = ns["_tool"]
    fn.__doc__ = spec["description"] or spec["name"]
    return fn


def build_server(introspect_doc: dict, name: str = "acli") -> FastMCP:
    mcp = FastMCP(name)
    for spec in translate.tools_from_introspect(introspect_doc):
        _SPECS[spec["name"]] = spec
        tool = Tool.from_function(_build_tool_fn(spec), name=spec["name"], description=spec["description"])
        mcp.add_tool(tool)
    return mcp


mcp = build_server(load_introspect(), name=os.environ.get("ACLI_BIN", "acli"))


if __name__ == "__main__":
    transport = os.environ.get("MCP_TRANSPORT", "stdio")
    if transport == "stdio":
        mcp.run()
    else:
        mcp.run(
            transport=transport,
            host=os.environ.get("MCP_HOST", "0.0.0.0"),
            port=int(os.environ.get("MCP_PORT", "8099")),
        )
