---
sources:
  - loxia_core/c_backend/**
  - loxia/c_backend.py
  - loxia/cli_commands.py
  - tests/c_backend/**
  - tests/c_backend_harness.py
  - tests/test_c_backend.py
  - tests/test_c_backend_harness.py
  - tests/test_c_backend_structure.py
  - tests/test_c_abi.py
  - tools/c_abi.py
  - tools/c_coverage.py
  - tools/c_measure.py
  - runtime/lox_runtime.h
---

# F4 compiler — THIR → C11

The Loxia compiler that consumes the serialized THIR v1 and emits C11 for the system C
compiler ([ADR-0171](../adr/0171-f4-emite-c.md)). It is a Loxia program, packaged like the
THIR evaluator and built on first use by the Python backend (stage0); the Python
lowering/driver freezes at the G3 gate ([ADR-0173](../adr/0173-congelamento-do-backend-no-g3.md)).

## What exists today (S2, #418)

| Piece | Where | State |
| --- | --- | --- |
| Compiler entry (`--out`, `--debug`, envelope/schema) | [`main.lx`](../../loxia_core/c_backend/main.lx) | **S2** |
| Diagnostics channel (human/short/JSONL, same shape as the THIR eval) | [`errors.lx`](../../loxia_core/c_backend/errors.lx) | S1 |
| Payload accessors (total, never raise) | [`payload.lx`](../../loxia_core/c_backend/payload.lx) | S1 |
| ABI asserts generated from the header | [`abi.lx`](../../loxia_core/c_backend/abi.lx), [`abi_gen.lx`](../../loxia_core/c_backend/abi_gen.lx) | **S2** |
| Typed C model (values, blocks, `goto`, invariants) | [`c_model.lx`](../../loxia_core/c_backend/c_model.lx), [`c_type.lx`](../../loxia_core/c_backend/c_type.lx) | **S2** |
| C11 writer (`#line`, literals, escaping, ABI asserts) | [`c_writer.lx`](../../loxia_core/c_backend/c_writer.lx) | **S2** |
| Emitter of the declared subset | [`emit.lx`](../../loxia_core/c_backend/emit.lx) | **S2** |
| Build + content cache of the compiler binary | [`loxia/c_backend.py`](../../loxia/c_backend.py) | S1 |
| `build --emit=c` (payload, `-o`/stdout, refusal) | [`loxia/cli_commands.py`](../../loxia/cli_commands.py) | **S2** |
| Verification harness + ledger measurement | [`tests/c_backend_harness.py`](../../tests/c_backend_harness.py), [`tools/c_measure.py`](../../tools/c_measure.py) | **S2** |

**Contract:** the compiler has no source parser and no fallback. It reads the THIR v1
payload (`--emit=thir` canonical), validates the envelope and refuses the nodes outside the
declared subset with `E4001` (`not supported by the backend yet`) **with the node site**.
A payload that is not a `TModule` of schema 1 is `E4002`. The CLI protocol is the THIR
eval's: `--diagnostics` and `--diagnostics-file` before the payload; stdout carries the C
only when it is the requested artifact, stderr never carries the payload.

## Command and output protocol

The compiler is invoked as `c-backend [--diagnostics FORMAT] [--diagnostics-file PATH]
[--debug] --out PATH PAYLOAD`. It writes the C to `--out` only after the whole module
emitted; a refusal leaves no file. The CLI:

- `build --emit=c prog.lx` writes the C to **stdout** (same convention as `--emit=ll`);
- `build --emit=c -o prog.c prog.lx` writes the file;
- `--debug` on the legacy surface (`loxia --emit=c --debug`; the `build` command does not
  define the flag) selects the checked runtime helpers (`lox_int_*_checked`); release
  arithmetic is UB-clean wrap in C (`(int64_t)((uint64_t)a + (uint64_t)b)`);
- `-o`/`--debug` are no longer refused (the S1 refusal was a declared gap).

## Refusal and payload contract

- `E4001` — a node the emitter does not represent yet, with `file:line:column` of the node.
  Exit 65, no C.
- `E4002` — payload contract failure (unreadable, truncated, not an object, not a
  `TModule`, `schema_version != 1`) or an internal model/verification failure. Exit 65, no
  traceback, no C.
- The check comes first: a program with a type error dies in the CLI (`E3001` and friends)
  before the compiler is invoked.
- The compiler sources (`loxia_core/c_backend/*.lx`) pass the strict check and are covered
  by [`tests/test_c_backend_structure.py`](../../tests/test_c_backend_structure.py).

## ABI: the header is the source

`tools/c_abi.py` compiles a probe against [`runtime/lox_runtime.h`](../../runtime/lox_runtime.h)
and generates [`abi_gen.lx`](../../loxia_core/c_backend/abi_gen.lx) with the
`sizeof`/`offsetof` of the 19 named struct shapes plus the instance header. The C writer
emits those lines as `_Static_assert`; the emitter **names** types and fields and never
computes offsets by hand. `make c-abi` regenerates the table, `make regen` includes it, and
[`tests/test_c_abi.py`](../../tests/test_c_abi.py) proves the table is current and that a
perturbed header (an extra `LoxStr` field in an isolated copy) makes the generated C fail
to compile.

## Declared subset (S2)

- **Values:** `TConst` for `Nil`, `Bool`, `Int`, `Float`, `String`; static `LoxStr`
  constants (UTF-8, exact lengths, `\xNN` escapes).
- **Operators:** `TUnary` (`-`, `not`), `TBinary` (`+ - * / // % **`, bits and shifts,
  comparisons, equality), `TLogical` (`and`/`or` with short-circuit; the result is a
  value of the same coercible type, so a mixed/union result — `nil or 5`, `0 or "y"`,
  `1 and true` — is outside the subset and `E4001`).
  Promotion is only `Int → Float`; `/` always returns `Float`; `//` is Int-only; `%` and
  `**` follow the Python lowering; string concat/compare/equality use the runtime.
- **Variables:** `TVar`, `TVarStmt`, `TAssign` for globals (top-level) and locals (nested)
  with an initializer; `val`/`var` runtime immutability (`R1009`) is not emitted yet and is
  an explicit refusal.
- **Control:** `TExprStmt`, `TBlock`, `TIf`, `TWhile`; `break`/`continue` are S4.
- **Calls:** native `print`, `len` (String) and `str` (scalars/String).
- **Errors:** division/modulo/pow/shift panics with the operator site (runtime helpers).
- **Out:** user functions/closures, containers, ranges, `for-in`, `match`, classes/enums/
  interfaces, `try`/`raise`, entry `Result`, interpolation, optionals/`Any`, `is`/`as`.
  Everything outside is `E4001`, never "roughly right" C.

## Coverage by THIR group

| Group | Nodes | Slice |
| --- | --- | --- |
| Scalars and interpolation | `TConst` (Nil/Bool/Int/Float/String) **S2**; `TInterp` | S3 |
| Unary/binary/logical/conditional | `TUnary`, `TBinary`, `TLogical` **S2**; `TConditional` | S3 |
| Variables | `TVar`, `TVarStmt`, `TAssign` (initialized) **S2**; optionals/`Any`/sem init | S3 |
| Containers | `TList`, `TMap`, `TTuple`, `TRange` | S4 |
| Calls, closures, classes in expressions | `TCall` nativo **S2**; `TCall` de usuário, `TLambda`, `TGet`, `TSet`, `TIndex`, `TIndexSet`, `TThis`, `TSuper` | S4/S5 |
| Casts and tests | `TIs`, `TAs` | S4 |
| Pattern matching | `TMatch` (+ patterns) | S4 |
| Statements / control | `TExprStmt`, `TBlock`, `TIf`, `TWhile` **S2**; `TForIn`, `TBreak`, `TContinue`, `TReturn` | S4 |
| Declarations | `TVarStmt` global/local **S2**; `TDestructureStmt`, `TFnDecl`, `TClassDecl`, `TInterfaceDecl`, `TEnumDecl`, `TTypeAlias` | S5 |
| Errors and entry | `TTry`, `TRaise`, entry `Result` | S6 |

The progress indicator is the **construct registry** (31 entries, the same denominator as
the ADR ladder); S2 supports 17 of them. The fixture
[`tests/c_backend/constructs.lx`](../../tests/c_backend/constructs.lx) exercises the 17 and
must be identical to the oracle.

## Progress and verification

Measured on 2026-12-04 (`make c-measure`, ledger S2):

| Cases | Count |
| --- | --- |
| total | 430 |
| identical (three channels) | 142 = **38 emitted** + 104 front-end (check/syntax fail before the compiler) |
| refusals (`E4001`) | 288 |
| divergences | 0 |
| constructs | 17/31 |

The emitter coverage is the **38 emitted** cases: **36 of the 305 differential cases
(11.8%)** plus 2 `PENDING` cases the C emitter accepts (`38/430 = 8.8%` of the whole
corpus). `cases_identical` counts emitted + front-end; the ledger keeps `cases_emitted`
as the emitter coverage and never conflates the two. The 142 also counts the
compile-error/syntax cases, which never reach the compiler. The ADR's
"17 constructs ⇒ ~30% of the corpus" was measured over the textual IR of 288 cases with a
naive IR-to-C emitter; the THIR→C compiler reconstructs the lowering, so the S2 subset is
smaller and the 30%-emitted milestone moves to S3/S4 (ADR-0171 amendment, 2026-12-04).

The verification harness is a deliverable, not a good intention:

- **model invariants:** every block has one terminator and every `goto` names an existing
  label ([`c_model.lx`](../../loxia_core/c_backend/c_model.lx)); `--selftest` (internal)
  proves the verifier rejects an unterminated block. Operand types and declared slots are
  checked at emission; a violation is `E4002`, never C "almost right".
- **strict flags:** `-std=c11 -fsyntax-only -Wall -Wextra -Wconversion -Werror` on every
  emitted `.c` (gcc and clang in the `c-surface` matrix).
- **UBSan:** the generated C is compiled with `-fsanitize=undefined
  -fno-sanitize-recover=undefined` and must not report `runtime error:`.
- **`-O0` vs `-O2`:** both binaries must match the tree-walk on the three channels.
- **digest:** the same THIR produces the same `.c` bytes; the digest manifest is
  [`tests/c_backend/manifest.json`](../../tests/c_backend/manifest.json), written by
  `make c-measure`.
- **`_Static_assert` perturbation:** an isolated header copy with one extra field must
  break the generated C compilation ([`tests/test_c_abi.py`](../../tests/test_c_abi.py)).

The harness is marked `c_harness` and excluded from `make check`/`make test`; it runs in
`make c-harness` (xdist) and in the `c-surface` CI matrix (gcc 11, clang 14, latest).

## Commands

```bash
uv run main.py build --emit=c prog.lx             # C11 no stdout
uv run main.py build --emit=c -o prog.c prog.lx   # arquivo
make c-abi        # regrava abi_gen.lx (precisa de cc + libgc)
make c-harness    # corpus + flags estritas + UBSan + O0/O2 + digest
make c-measure    # mede e anexa a entrada da fatia ao ledger
make c-coverage   # imprime o ledger
```

## Keeping this page honest

A slice that lands updates the state table and appends a ledger entry in the same PR. The
next session starts from this page plus the slice's subissue; if the page and the emitter
disagree, the emitter is wrong until proven otherwise (the page is the contract the harness
checks).
