---
title: Builtins e kernel
sources:
  - loxia/builtins_docs.py
  - loxia_core/execution/primitives.py
  - loxia_core/execution/prelude.py
---

# Builtins and kernel

Global names available without an import, generated from `loxia/builtins_docs.py`.
Namespaces are read-only. `std.*` modules are documented separately.

## Global functions

### `args() -> List[String]`

Returns the program arguments.

The list excludes the program name (`argv[0]`) and contains the remaining arguments as strings, in command-line order. Ambient: it depends on how the process was launched.

### `chars(s: String) -> List[String]`

Splits a string into its Unicode code points.

Each element is a one-code-point `String`; `chars("")` is `[]`. Indices count code points, not UTF-8 bytes or UTF-16 units. A non-string argument raises `RuntimeError`.

### `charCodeAt(s: String, index: Int) -> Int`

Returns the Unicode code point at a code-point index.

`index` must be in `0..len(s)-1`; anything else raises `RuntimeError`. Astral code points (above U+FFFF) are returned as a single scalar, not as a surrogate pair.

### `fromCodePoint(codePoint: Int) -> String`

Builds a one-code-point string from a Unicode scalar.

Accepts `0..U+10FFFF` except the surrogate range `U+D800..U+DFFF`; invalid values raise `RuntimeError`.

### `join(parts: List[String], separator: String) -> String`

Joins a list of strings with a separator between elements.

Every element must be a `String`, otherwise `RuntimeError` is raised. `join([], ",")` is `""`; no separator is added at either end.

### `len(value: Any) -> Int`

Returns the length of a string, list, map or tuple.

Strings count code points (not bytes); maps count entries; tuples count positions. Any other value raises `RuntimeError`.

### `range(start: Int, end: Int, step: Int) -> Range`

Creates a lazy integer range from `start` to `end` with an explicit step.

`start`, `end` and `step` must be `Int`; `step` can be negative to iterate downwards but cannot be zero. Ranges are immutable and reusable. The two-argument form is the `start..end` operator, which is sugar for a step of 1; `range(a, b)` with two arguments is not accepted.

### `print(value: Any) -> Nil`

Writes the display form of `value` followed by a newline.

Strings are printed raw (without quotes); list, map, tuple and enum elements use their display forms, with string elements quoted. Returns `nil`.

### `repr(value: Any) -> String`

Returns the debug representation of `value`.

Strings are quoted and escaped (`\\`, `"`, newline, CR, tab and NUL); other values match `str`. Used by tests and diagnostics.

### `str(value: Any) -> String`

Returns the display form of `value`.

Strings are returned unchanged, `nil` is `"nil"`, booleans are `true`/`false`, `Int` is decimal and `Float` uses the canonical short form (`1.0`, not `1`).

### `substr(text: String, start: Int, end: Int) -> String`

Returns the half-open code-point slice `[start, end)`.

Requires `start >= 0`, `end >= start` and `end <= len(text)`; any other bound raises `RuntimeError`. `substr(s, 0, len(s))` returns a copy.

## Namespaces

### `Int`

Namespace for integer conversions.

Read-only; the only member is `Int.parse`.

#### `Int.parse(text: String) -> Int?`

Parses a decimal integer.

Accepts an optional `+`/`-` followed by ASCII digits only; whitespace, other bases and values outside the i64 range return `nil`. A non-string argument raises `RuntimeError`.

### `Float`

Namespace for float conversions.

Read-only; the only member is `Float.parse`.

#### `Float.parse(text: String) -> Float?`

Parses a decimal float.

Accepts digits with an optional fraction and exponent (`1`, `-2.5`, `1e3`). Whitespace, `NaN`, infinities and overflow return `nil`. A non-string argument raises `RuntimeError`.

### `math`

Deterministic math namespace.

No locale or host state is consulted. Functions returning `Int` (`floor`, `ceil`, `round`, `trunc`) require a finite value in i64 range and raise `RuntimeError` otherwise.

#### `math.abs(value: Int | Float) -> Int | Float`

Returns the absolute value, preserving the argument type.

An `Int` stays `Int` (under `--debug`, `abs(INT_MIN)` raises on overflow); a `Float` stays `Float`.

#### `math.min(a: Int | Float, b: Int | Float) -> Int | Float`

Returns the smaller of two numbers.

Promotes to `Float` when either argument is `Float`; any `NaN` argument makes the result `NaN`.

#### `math.max(a: Int | Float, b: Int | Float) -> Int | Float`

Returns the larger of two numbers.

Promotes to `Float` when either argument is `Float`; any `NaN` argument makes the result `NaN`.

#### `math.clamp(value: Int | Float, low: Int | Float, high: Int | Float) -> Int | Float`

Clamps `value` into the inclusive range `[low, high]`.

Requires `low <= high`; otherwise `RuntimeError` is raised. A `NaN` in any argument makes the result `NaN`; mixed `Int`/`Float` promotes to `Float`.

#### `math.floor(value: Float) -> Int`

Rounds down to an integer.

Requires a `Float`; the value must be finite and fit in i64, otherwise `RuntimeError` is raised.

#### `math.ceil(value: Float) -> Int`

Rounds up to an integer.

Requires a `Float`; the value must be finite and fit in i64, otherwise `RuntimeError` is raised.

#### `math.round(value: Float) -> Int`

Rounds to the nearest integer, with ties away from zero.

Requires a `Float`; the value must be finite and fit in i64, otherwise `RuntimeError` is raised.

#### `math.trunc(value: Float) -> Int`

Truncates toward zero.

Requires a `Float`; the value must be finite and fit in i64, otherwise `RuntimeError` is raised.

#### `math.sqrt(value: Float) -> Float`

Returns the square root as a `Float`.

Requires a `Float`. A negative argument returns `NaN` instead of raising.

### `io`

Standard input/output namespace.

`write`, `writeErr` and `flush` are deterministic; the read functions are ambient and may block.

#### `io.readFile(path: String) -> String?`

Reads a UTF-8 file into a string, or `nil` when it cannot be read.

Ambient. Invalid UTF-8 counts as unreadable (`nil`); the content is returned exactly as stored, including any trailing newline.

#### `io.readAll() -> String`

Reads all remaining standard input as text.

Ambient. At immediate end of input it returns `""`; invalid UTF-8 raises `RuntimeError`.

#### `io.write(text: String) -> Nil`

Writes `text` to standard output without a trailing newline.

Flushes immediately, so output order is observable before the next read or process exit.

#### `io.writeErr(text: String) -> Nil`

Writes `text` to standard error without a trailing newline.

Flushes immediately; stderr is not part of the default golden comparison.

#### `io.writeFile(path: String, text: String) -> Bool`

Writes `text` as UTF-8, creating or truncating the file.

Ambient. Returns `true` on success and `false` on a filesystem error; the parent directory must exist.

#### `io.readLine() -> String?`

Reads one line from standard input.

Ambient. A trailing LF or CRLF is removed; `nil` means immediate end of input. Invalid UTF-8 raises `RuntimeError`.

#### `io.readUtf8(n: Int) -> String?`

Reads exactly `n` bytes and decodes them as strict UTF-8.

Ambient. `nil` only at immediate end of input; a short read or invalid UTF-8 raises `RuntimeError`. `n` must be non-negative; `n == 0` returns `""`.

#### `io.flush() -> Nil`

Flushes standard output and standard error.

### `fs`

Filesystem namespace (ambient).

Operations read the host filesystem and are outside the I1 corpus; tests use temporary directories and never print absolute paths.

#### `fs.exists(path: String) -> Bool`

Returns whether `path` exists.

Ambient. True for files, directories and other entries the host can stat.

#### `fs.open(path: String, mode: String) -> Int`

Opens `path` in mode `r`, `w` or `a` and returns a 1-based handle.

Ambient. `w` truncates/creates and `a` creates and appends; failure raises `RuntimeError` with a stable kind prefix (`notFound: ...`).

#### `fs.read(id: Int, n: Int) -> String?`

Reads at most `n` bytes from a file handle, always a complete UTF-8 prefix.

Ambient. `nil` is end of file; invalid UTF-8 or a handle not open for reading raises.

#### `fs.readBytes(id: Int, n: Int) -> Bytes?`

Reads at most `n` raw bytes from a file handle, without UTF-8 validation.

Ambient. `nil` is immediate end of file and `n == 0` is the empty `Bytes`; a handle not open for reading or a negative `n` raises.

#### `fs.write(id: Int, text: String) -> Nil`

Writes all of `text` to a file handle.

Ambient. A handle opened with `r`, a closed handle or a failed write raises.

#### `fs.close(id: Int) -> Nil`

Closes a file handle; closing it again is a no-op.

Ambient. An id that never existed raises.

#### `fs.rename(source: String, target: String) -> Nil`

Renames `source` to `target` with POSIX semantics: atomic and replacing an existing `target`.

Ambient. Failure raises `RuntimeError` with a stable kind prefix (`notFound: ...`); across filesystems the kind is `crossDevice`.

#### `fs.remove(path: String) -> Nil`

Removes a file or symlink.

Ambient. A directory is an `isDirectory` error; failure raises `RuntimeError`.

#### `fs.mkdir(path: String) -> Nil`

Creates one directory level.

Ambient. An existing path is `alreadyExists`; a missing parent is `notFound`.

#### `fs.stat(path: String) -> (Int, Int, Bool)`

Returns `(size, mtimeMs, isDir)` for `path`, following symlinks.

Ambient. `mtimeMs` is floor milliseconds since the epoch; the filesystem may have coarser resolution. Failure raises `RuntimeError`.

#### `fs.listDir(path: String) -> List[String]?`

Returns the entry names of a directory, sorted, or `nil` when unreadable.

Ambient. The sort makes the result deterministic for a given directory; `.` and `..` are not included.

### `process`

Process and stream handles for the kernel (POSIX, ambient).

Handles are opaque, 1-based `Int` ids; `0` is never a valid handle and is returned by `spawn` on failure.

#### `process.spawn(argv: List[String]) -> Int`

Starts a process without a shell.

Ambient. `argv[0]` is the program and the remaining items are its arguments; stdin/stdout/stderr are pipes. Returns a process handle, or `0` when the process cannot start.

#### `process.stdin(handle: Int) -> Int`

Returns the stream handle for a process's standard input.

Ambient. The process handle must be valid.

#### `process.stdout(handle: Int) -> Int`

Returns the stream handle for a process's standard output.

Ambient. The process handle must be valid.

#### `process.stderr(handle: Int) -> Int`

Returns the stream handle for a process's standard error.

Ambient. The process handle must be valid.

#### `process.wait(handle: Int) -> Int`

Waits for a process and returns its exit code.

Ambient. A negative code means the child was terminated by a signal; the status is cached after the first wait.

#### `process.kill(handle: Int) -> Bool`

Sends `SIGKILL` to a process.

Ambient. Returns `false` when the process already exited; records the exit status when it reaps the child.

#### `process.close(handle: Int) -> Nil`

Releases a process or stream handle.

Ambient. Does not kill a running process; after closing, any use of the handle raises `RuntimeError`.

#### `process.read(handle: Int, n: Int) -> String?`

Reads up to `n` bytes from a stream as UTF-8.

Ambient. `nil` at end of stream; an incomplete UTF-8 sequence is buffered for the next call, so a character is never split. `n` must be non-negative.

#### `process.write(handle: Int, text: String) -> Bool`

Writes all of `text` to a stream.

Ambient. Returns `false` when the other side closed the pipe.

#### `process.poll(handles: List[Int], timeoutMs: Int) -> List[Int]`

Returns the handles that are ready.

Ambient. A negative timeout waits forever and `0` is non-blocking; streams are ready when readable or at EOF, processes when they have exited. The result is deduplicated.

### `os`

Operating-system namespace.

#### `os.exit(code: Int) -> Nil`

Flushes both streams and terminates the process with `code`.

`code` must be in `0..255`; anything else raises `RuntimeError`.

#### `os.getenv(name: String) -> String?`

Returns the value of an environment variable, or `nil` when unset.

Ambient: it reads the host environment.

### `time`

Time namespace (ambient).

Functions read the host clock; they are outside the I1/I3 corpus.

#### `time.now() -> Int`

Returns the current Unix time in milliseconds.

Ambient and non-deterministic; tests must not assert an exact value.

#### `time.sleep(milliseconds: Int) -> Nil`

Suspends the current process for at least `milliseconds`.

Ambient. A negative duration raises `RuntimeError`.

### `term`

Terminal namespace (ambient).

Talks to the controlling terminal; outside the I1/I3 corpus and denied by `--sandbox`. Prefer `std.term` in application code.

#### `term.size() -> List[Int]`

Returns `[columns, rows]` for the terminal attached to stdout.

Ambient. Returns `[0, 0]` when stdout is not a terminal; the app chooses its fallback and compares the size each frame (no `SIGWINCH` in v1).

#### `term.raw(enabled: Bool) -> Nil`

Enters or leaves raw mode.

Ambient and idempotent. The runtime restores termios on exit, panic and SIGTERM/SIGHUP/SIGQUIT; `enabled = false` restores immediately. Failure raises `RuntimeError`.

#### `term.read(timeoutMs: Int, maxBytes: Int) -> Bytes?`

Reads raw terminal bytes.

Ambient. `nil` is a timeout, an empty `Bytes` is EOF and non-empty `Bytes` is data (possibly a partial escape sequence or UTF-8 code point). The caller buffers and parses; this function never decodes UTF-8. `timeoutMs >= 0` and `maxBytes > 0`.

### `digest`

SHA-256 namespace for integrity checks.

Deterministic (`core`): same bytes in every engine. Use `std.hash` for the public wrappers.

#### `digest.sha256(text: String) -> String`

Returns the SHA-256 of the UTF-8 bytes of `text` as 64 lowercase hex characters.

Deterministic (`core`): same bytes in both engines. This is an integrity digest, not a password hash; for a human API use `std.hash.sha256`.

#### `digest.sha256Bytes(data: Bytes) -> Bytes`

Returns the raw 32-byte SHA-256 of `data`.

Deterministic (`core`): same bytes in both engines. Use `toHex()` for the printable form or `std.hash.sha256Bytes` for the wrapper.

### `regex_engine`

Bundled regex engine with compiled handles.

Low level and not ambient: requires the Rust toolchain (`cargo`). Most programs should use the `regex` module, which wraps it.

#### `regex_engine.compile(pattern: String, flags: Int, mode: Int) -> List[Int]`

Compiles a pattern and returns `[1, handle]`; on a failure it returns `[0, code, offset]`, where `offset` is the byte offset of a syntax error (`-1` when unavailable) and `code` is negative (`-9` is the per-program size limit, reported as `size` by the public module).

`mode` is `0` (linear, the default: guaranteed linear time) or `1` (full: backreferences and lookaround, bounded by a fixed backtracking limit). `flags` is a mask: `1` caseless, `2` multiline, `4` dot-all, `8` extended. Low level: most programs should use the `regex` module on top of it.

#### `regex_engine.find(handle: Int, subject: String, start: Int) -> List[Int]?`

Matches a compiled pattern starting at the code-point offset `start`.

Returns `nil` when there is no match, otherwise the flat span list `[start0, end0, start1, end1, ...]`, one pair per group, with `-1` for a group that did not participate. Offsets count code points, like every string index. Exceeding the backtracking limit raises `RuntimeError`.

#### `regex_engine.groupNames(handle: Int) -> List[String]`

Capture-group names of a compiled pattern, one entry per group.

Index `0` is always the empty string; unnamed groups are empty too, so a name maps to its index and the public `regex` module expands `$name`.

#### `regex_engine.free(handle: Int) -> Nil`

Releases a compiled pattern.

Idempotent: freeing twice, or freeing an unknown handle, is not an error. There is no finalizer, so a program that compiles in a loop must free.

### `Bytes`

Immutable sequence of bytes (0..255).

`len(b)` counts bytes; `b[i]` is an `Int` 0..255; `str`/`repr` render `0x<hex>`; equality is structural and `b == s` is `false`. `Bytes` is not a `Map` key and has no literal syntax. Build with `Bytes.fromText`, `fromList`, `fromHex` or `fromBase64`; slice/concat and conversions are value methods.

#### `Bytes.empty() -> Bytes`

Returns the empty `Bytes`.

#### `Bytes.fromList(xs: List[Int]) -> Bytes`

Copies a list of integers 0..255 into `Bytes`.

A value outside 0..255 (or a non-integer element) raises `RuntimeError`.

#### `Bytes.fromText(text: String) -> Bytes`

Encodes the UTF-8 bytes of `text`.

#### `Bytes.fromHex(text: String) -> Result[Bytes, BytesError]`

Decodes RFC 4648 base16.

Accepts lowercase and uppercase digits; an odd length or a non-hex character is `Err(BytesError.InvalidHex(message))`.

#### `Bytes.fromBase64(text: String) -> Result[Bytes, BytesError]`

Decodes canonical RFC 4648 base64 (standard alphabet, padding required).

Invalid, unpadded or non-canonical input is `Err(BytesError.InvalidBase64(message))`.

#### `Bytes.slice(start: Int, end: Int) -> Bytes`

Returns the half-open byte range `start..end`.

Same bounds rules as `substr`: negative, inverted or past-the-end ranges raise `RuntimeError`.

#### `Bytes.concat(other: Bytes) -> Bytes`

Returns a new `Bytes` with `other` appended; neither operand is mutated.

#### `Bytes.toList() -> List[Int]`

Copies the bytes into a new `List[Int]`.

#### `Bytes.toText() -> Result[String, BytesError]`

Decodes strict UTF-8; invalid input is `Err(BytesError.InvalidUtf8(message))` and is never replaced.

#### `Bytes.toHex() -> String`

Returns lowercase RFC 4648 base16.

#### `Bytes.toBase64() -> String`

Returns canonical RFC 4648 base64 with padding.

## Built-in types

### `Result[T, E]`

Built-in generic sum type with `Result.Ok(value)` and `Result.Err(error)`.

Use an exhaustive `match` to inspect it, or the combinators in `std.results`.

### `BytesError`

Failure of a `Bytes` conversion.

Variants: `BytesError.InvalidHex(message)`, `InvalidBase64(message)` and `InvalidUtf8(message)`. Available without an import; use `match` to inspect it.

### `Exception`

Base class for catchable runtime errors.

`except Exception as e` catches user exceptions and runtime panics converted to `RuntimeError`.

### `RuntimeError`

Catchable runtime error type, below `Exception`.

Raised by the `raise` statement and by runtime panics; the `message` field holds the diagnostic text.
