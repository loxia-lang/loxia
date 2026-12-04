---
title: std.term
sources:
  - std/term.lx
  - loxia/docgen.py
---

# std.term

Terminal size, raw mode and raw byte reads (POSIX, ambient).

## API

## Classes

### `class TermError`

Host failure of a terminal operation.

#### `val kind: String`

Stable token: `invalidArgument`, `notTty` or `io`.

#### `val message: String`

Human-readable detail; never contains a path, PID or timestamp.

#### `fn init(kind: String, message: String)`

Builds a failure from a stable kind and a message.

## Functions

### `fn size() -> List[Int]`

Current terminal size as `[columns, rows]`.

Returns `[0, 0]` when stdout is not a terminal; the app chooses its fallback.

### `fn raw(enabled: Bool) -> Result[Nil, TermError]`

Enters (`enabled = true`) or leaves raw mode.

Idempotent. The runtime also restores the terminal on exit, panic and
SIGTERM/SIGHUP/SIGQUIT.

### `fn read(timeoutMs: Int, maxBytes: Int) -> Result[Bytes | Nil, TermError]`

Reads up to `maxBytes` raw bytes, waiting at most `timeoutMs`.

`Ok(nil)` is a timeout, `Ok(Bytes)` with length 0 is EOF (or a hangup), and a
non-empty `Bytes` is data (possibly a partial escape sequence). The caller
buffers and parses; this function never decodes UTF-8.
