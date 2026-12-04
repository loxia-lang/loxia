---
sources:
  - loxia_core/c_backend/**
  - loxia/c_backend.py
  - tests/c_backend/coverage.json
  - runtime/lox_runtime.h
---

# F4 compiler — THIR → C11

The Loxia compiler that consumes the serialized THIR v1 and emits C11 for the system C
compiler ([ADR-0171](../adr/0171-f4-emite-c.md)). It is a Loxia program, packaged like the
THIR evaluator and built on first use by the Python backend (stage0); the Python
lowering/driver freezes at the G3 gate ([ADR-0173](../adr/0173-congelamento-do-backend-no-g3.md)).

## What exists today (S1, delivered in #420)

| Piece | Where | State |
| --- | --- | --- |
| Compiler entry (payload → envelope/schema → refusal) | `loxia_core/c_backend/main.lx` | **S1** |
| Diagnostics channel (human/short/JSONL, same shape as the THIR eval) | `loxia_core/c_backend/errors.lx` | **S1** |
| Payload accessors | `loxia_core/c_backend/payload.lx` | **S1** |
| Build + content cache of the compiler binary | `loxia/c_backend.py` | **S1** |
| `build --emit=c` (payload, invocation, refusal) | `loxia/cli_commands.py` | **S1** |
| C emitter (writer, blocks/`goto`, ABI) | — | S2 |
| Verification harness (invariants, UBSan, `-O0`/`-O2`) | — | S2 |

**Contract:** the compiler has no source parser and no fallback. It reads the THIR v1 payload
(`--emit=thir` canonical), validates the envelope and refuses **every** module with
`E4001` (`not supported by the backend yet`) until the emitter lands. A payload that is not a
`TModule` of schema 1 is `E4002`. The CLI protocol is the THIR eval's: `--diagnostics` and
`--diagnostics-file` before the payload path, stdout/stderr never carry the payload.

## Refusal and payload contract

- `E4001` — a node the emitter does not represent yet. Exit 65, no C is written.
- `E4002` — payload contract failure: unreadable, truncated, not an object, not a
  `TModule`, or `schema_version != 1`. Exit 65, no traceback.
- The check comes first: a program with a type error dies in the CLI (`E3001` and friends)
  before the compiler is invoked.
- `-o/--output` and `--debug` are refused by name with `--emit=c` until the C path honours
  them (S2); the refusal is explicit, never a silently ignored flag.
- The ledger entry of S1 is `measured: false`: the pipe is tested, the corpus is not run
  yet, so the ledger claims nothing and the first measurement is S2's.

## Coverage by THIR group

All nodes are refused in S1; the owning slice is where each group becomes emitted.

| Group | Nodes | Slice |
| --- | --- | --- |
| Scalars and interpolation | `TConst`, `TInterp` | S3 |
| Unary/binary/logical/conditional | `TUnary`, `TBinary`, `TLogical`, `TConditional` | S3 |
| Variables | `TVar`, `TAssign` | S3 |
| Containers | `TList`, `TMap`, `TTuple`, `TRange` | S4 |
| Calls, closures, classes in expressions | `TCall`, `TLambda`, `TGet`, `TSet`, `TIndex`, `TIndexSet`, `TThis`, `TSuper` | S4/S5 |
| Casts and tests | `TIs`, `TAs` | S4 |
| Pattern matching | `TMatch` (+ `TVariantPattern`, `TWildcardPattern`, `TLiteralPattern`) | S4 |
| Statements / control | `TExprStmt`, `TBlock`, `TIf`, `TWhile`, `TForIn`, `TBreak`, `TContinue`, `TReturn` | S4 |
| Declarations | `TVarStmt`, `TDestructureStmt`, `TFnDecl`, `TClassDecl`, `TInterfaceDecl`, `TEnumDecl`, `TTypeAlias` | S5 |
| Errors and entry | `TTry`, `TRaise`, entry `Result` | S6 |

## Progress and verification

- `make c-coverage` prints the coverage ledger (`tests/c_backend/coverage.json`), append-only
  and monotonic: a case that was byte-identical cannot regress to a refusal, and an IR
  construct that was supported cannot regress. The ladder is 17 → 21 → 26 → 31 constructs
  (≈30% → 58% → 90% → 100% of the corpus).
- The verification harness is a **S2 deliverable**, not a good intention: model invariants,
  `_Static_assert` of `sizeof`/`offsetof`, `-fsyntax-only -Wall -Wextra -Wconversion -Werror`,
  UBSan, the `-O0` vs `-O2` differential over the corpus and the digest of the generated `.c`.
  The measured divergences of the prototype were invisible to the C compiler — only the
  differential against the oracle catches them.

## Commands

```bash
uv run main.py build --emit=c prog.lx      # S1: exit 65 with E4001 (no C yet)
uv run main.py build --emit=c --json prog.lx
make c-coverage
```

## Keeping this page honest

A slice that lands updates the state table and appends a ledger entry in the same PR. The
next session starts from this page plus the slice's subissue; if the page and the emitter
disagree, the emitter is wrong until proven otherwise (the page is the contract the harness
checks).
