# acli-mcp

Expose **any [ACLI](https://github.com/alpibrusl/acli) CLI as an MCP server** — no
hand-written tool definitions. The CLI is the single source of truth: `acli-mcp`
reads its `introspect` command tree and registers each leaf command as an MCP
tool (schema from the command's flags + positionals), then runs the CLI with
`--output json` on each call and returns the ACLI envelope `{ok, command, data|error, meta}`.

Built for elu's agent layer (`elu introspect` → MCP tools, so the tool surface
derives itself and never drifts), but works with any ACLI tool.

## How it works

```
<bin> introspect  ──▶  translate.tools_from_introspect()  ──▶  one MCP tool per leaf command
   (ACLI JSON)              (pure, tested)                       (typed schema)

tools/call  ──▶  translate.build_argv()  ──▶  subprocess: <bin> … --output json  ──▶  parse_envelope()
```

- **`translate.py`** — pure, framework-agnostic: `tools_from_introspect`,
  `build_argv`, `parse_envelope`. Fully unit-tested (`test_translate.py`).
- **`server.py`** — FastMCP 3 wrapper: codegens a typed function per command (so
  FastMCP derives a real schema; hyphenated CLI flags become snake_case params and
  map back when building argv), and dispatches via subprocess.

## Run

```bash
pip install -r requirements.txt

# point it at any ACLI CLI on PATH
ACLI_BIN=elu ACLI_ENV=prod python -m server                  # stdio
MCP_TRANSPORT=http MCP_PORT=8099 ACLI_BIN=elu python -m server  # HTTP

# offline: feed a cached introspect tree instead of running the CLI
ACLI_INTROSPECT_JSON=./elu-introspect.json python -m server
```

## Env

| Env | Default | Purpose |
|-----|---------|---------|
| `ACLI_BIN` | `elu` | CLI binary/command to drive |
| `ACLI_ENV` | — | optional `--env` global flag passed to every call |
| `ACLI_INTROSPECT_JSON` | — | cached introspect JSON (else run `<bin> introspect`) |
| `MCP_TRANSPORT` | `stdio` | `http` / `sse` for remote clients |
| `MCP_HOST` / `MCP_PORT` | `0.0.0.0` / `8099` | HTTP transport |

## Notes / limitations
- Per-parameter descriptions aren't surfaced yet (names + types + required are);
  the command/tool description is.
- Execution shells out to the CLI, so the CLI must be installed + configured
  (its own auth/config, e.g. `~/.elu/config.toml`).
- The introspect tree is read once at startup; restart to pick up CLI changes.
