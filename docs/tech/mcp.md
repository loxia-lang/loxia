---
sources:
  - loxia/mcp.py
  - loxia/docs_index.py
  - loxia/cli_args.py
  - loxia/cli_commands.py
  - loxia_core/execution/primitives.py
  - loxia_core/execution/interpreter.py
  - loxia/formatter/edits.py
  - tests/test_mcp.py
  - server.json
  - pyproject.toml
---

# MCP server

`loxia-mcp` (or `loxia mcp`) exposes a thin [Model Context Protocol](https://modelcontextprotocol.io/)
server over the agent-friendly CLI. It is **modern-only**: MCP `2026-07-28`, stateless,
newline-delimited JSON-RPC 2.0 on stdio. There is no SDK dependency; the transport is
written by hand, like the LSP. The decision is in [ADR-0112](../adr/0112-mcp-servidor-stdio.md).

## Configure a client

```json
{
  "mcpServers": {
    "loxia": {
      "command": "loxia",
      "args": ["mcp"]
    }
  }
}
```

The `loxia-mcp` console script is equivalent. The process writes only MCP messages to
stdout; diagnostics and internal errors go to stderr.

## Protocol

- Every request must carry `_meta` with
  `io.modelcontextprotocol/protocolVersion: "2026-07-28"` and
  `io.modelcontextprotocol/clientCapabilities: {}`.
- `server/discover` returns `supportedVersions`, `capabilities.tools`, `instructions`,
  `ttlMs`, `cacheScope` and `_meta.serverInfo`.
- `tools/list` is deterministic and cacheable; `tools/call` returns
  `resultType: "complete"`, `content`, `structuredContent`, `isError` and
  `_meta.serverInfo`.
- There is no `initialize` handshake. A version mismatch returns `-32022` with
  `supported: ["2026-07-28"]`; an unknown method returns `-32601`.
- Invalid tool input is a **tool execution error** (`isError: true`), so the model can
  correct it; an unknown tool is a protocol error (`-32602`).

## Tools

| Tool | Input | Output |
| --- | --- | --- |
| `loxia_check` | `source`, optional `file_name`, `timeout_ms` | exact `check --stdin --json` stdout; parsed envelope in `structuredContent.result` |
| `loxia_run` | `source`, optional `args`, `file_name`, `timeout_ms` | exact program stdout/stderr/exit code from `run --stdin --json --json-out <tmp> --engine=thir --sandbox -- ...`, plus the v2 envelope in `structuredContent.result` and `engine` |
| `loxia_ast` | `source`, optional `file_name` | exact S-expression from `ast --stdin --json` |
| `loxia_format` | `source` or `path`, optional `range`/`lines`, `check`, `diff`, `max_width`, `timeout_ms` | formatted text + `TextEdit[]`; range expands to whole hunks; never writes |
| `loxia_spec` | optional `query`, `limit` | section id/page id/free text searched over `loxia/_spec/index.json` (ADR-0111) |
| `loxia_explain` | `code` | code, phase, severity, description and doc URL; resolved from the generated catalog at call time |
| `loxia_version` | none | Loxia version, MCP protocol and docs index version |

For `loxia_check`, `loxia_run` and `loxia_ast`, `structuredContent` preserves the exact
CLI bytes and the process exit code; the tests compare them with the CLI invocation. The
server never reimplements parsing, checking or diagnostics. For `loxia_run` the envelope
goes through `--json-out`, so `content` carries only the program's stdout/stderr and the
diagnostics (success or error) live in `structuredContent.result`.

`loxia_explain` reads the diagnostic catalog from `loxia/_spec/index.json` on every call
(there is no process cache), falling back to the in-process enum when the index predates
the catalog. A long-lived server therefore resolves codes added by `make codes`/`make
docs-sync` — or by a wheel upgrade — without a restart, and `loxia_version` reports the
on-disk docs version. A genuinely unknown code names the server version and asks for a
restart.

### Formatter tool

`loxia_format` is the one tool that returns an edit list. It calls
`fmt --stdin --check --edits=json --max-width N` (the envelope now also carries the
formatted `text`), so the CLI core remains the only formatter. `source` and `path` are
exclusive; `path` must be a regular `.lx` file (absolute or relative, at most 1 MiB,
UTF-8) and is only read. `file_name` is only accepted with `source`.

`range: {"start_line": 3, "end_line": 7}` (1-based, inclusive) and the `lines: "3-7"`
alias restrict the returned edits to the whole hunks that intersect the selection. A
hunk that starts or ends outside the range is expanded; the effective range is returned
in `structuredContent.range`, so a caller can see that a neighbor line moved. The
formatter still runs over the whole source, which is what preserves comments and keeps
the output stable. Without `range`/`lines`, `formatted` is the whole canonical file.

`formatted` is always the result of applying the returned `edits` to the normalized
source. `check` is a dry-run hint (the tool never writes); `diff: true` adds the unified
diff to `structuredContent.diff` and as a second content block. Invalid source keeps the
CLI exit 65 diagnostics in `structuredContent` (the envelope is parsed from stderr when
the CLI writes it there); invalid ranges, paths and ambiguous source/path inputs are tool
errors. `timeout_ms` defaults to 10 s and caps at 60 s; if the child is killed or times
out, the tool returns a stable `formatter did not finish within N ms.` error instead of
an empty result. `file` labels are relative to the server cwd (or a `../`-relative
fallback), never absolute.

## Sandbox and limits

`loxia_run` always adds `--sandbox` and `--engine=thir`:

- `io.readFile`, `io.writeFile`, `fs.exists`, `fs.listDir` and every `process.*` call
  raise a runtime error (`R1000`);
- stdin/stdout, `io.write`, `io.writeErr` and the pure standard library remain available;
- the language has no network primitives, and `process.*` is denied;
- module imports are resolved by the loader from the project directory, not by the
  program;
- the CLI runs in a subprocess with `cwd` at the server directory, a process group,
  timeout (default 10 s, max 60 s), `RLIMIT_AS` 512 MiB (shared by the THIR evaluator and
  the program), `RLIMIT_CPU`, `RLIMIT_FSIZE`
  and an 8 MiB cap per stream. `build`/`--emit=exe` are not exposed.

This is a capability profile, not an OS jail: without bwrap/namespaces the host can still
read whatever the loader reads. The residual risk is documented in the ADR.

## Packaging and registry

The server ships in the `loxia` wheel; there is no separate MCP download:

```bash
uvx --from loxia loxia-mcp     # fetch from PyPI and run
pip install loxia               # then use `loxia mcp` or `loxia-mcp`
```

`loxia_run` builds and runs the THIR evaluator, so it needs the `llvm` extra (`llvmlite`,
`libgc` and `cc`) and returns `E4004` with an install hint without it. The server builds the
evaluator once, outside the child's resource limits; the program itself still runs under the
sandbox limits. `loxia_check`, `loxia_ast` and `loxia_format` stay on the tree-walk and need
no extra.

`server.json` at the repository root is the MCP Registry manifest:

- name: `io.github.loxia-lang/loxia`;
- package: PyPI `loxia`, stdio transport;
- runtime: `uvx`, with the positional argument `mcp` (so the client runs `loxia mcp`);
- version must match `pyproject.toml`.

The README carries the matching `<!-- mcp-name: io.github.loxia-lang/loxia -->` marker,
which is what the registry uses to verify PyPI ownership. Publishing is an explicit
release step: the registry preview requires its publisher CLI and the PyPI release must
already exist.

### MCP Inspector

Inspector defaults to the legacy handshake. Loxia is modern-only (`2026-07-28`), so select
**Protocol era: modern** (or pass `--protocol-era modern`) and use `server/discover`, not
`initialize`. For a local checkout, the command is the absolute path to
`.venv/bin/loxia-mcp` with no arguments; `--from loxia loxia-mcp` belongs to `uvx`, not to
`loxia-mcp`.

## What is intentionally out of scope

- HTTP/SSE transport, OAuth and remote hosting.
- Legacy `initialize` handshake / dual-era.
- Concurrent tool calls and cancellation (the server is sequential).
- Prompts/resources; the server exposes tools only.
