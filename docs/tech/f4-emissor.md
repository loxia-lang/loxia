---
sources:
  - .github/workflows/ci.yml
  - Makefile
  - pyproject.toml
  - loxia_core/c_backend/**
  - loxia/c_backend.py
  - loxia/cli_commands.py
  - tests/c_backend/**
  - tests/c_backend_harness.py
  - tests/c_bootstrap_harness.py
  - tests/test_c_backend.py
  - tests/test_c_backend_harness.py
  - tests/test_c_backend_structure.py
  - tests/test_c_bootstrap.py
  - tests/test_c_abi.py
  - tools/c_bootstrap.py
  - tools/c_abi.py
  - tools/c_coverage.py
  - tools/c_measure.py
  - runtime/lox_runtime.h
---

# F4 compiler — THIR → C11

The Loxia compiler that consumes the serialized THIR v2 and emits C11 for the system C
compiler ([ADR-0171](../adr/0171-f4-emite-c.md)). It is a Loxia program, packaged like the
THIR evaluator and built on first use by the Python backend (stage0); the Python
lowering/driver freezes at the G3 gate ([ADR-0173](../adr/0173-congelamento-do-backend-no-g3.md)).

## What exists today (S8, #626)

> **Composição (2026-12-10).** O emissor foi dividido por domínio. `emit.lx` guarda o
> núcleo mutuamente recursivo (as 70 funções que trocam chamadas entre expressão,
> statement, chamada, classe, enum, exceção, função e interface); `emit_state` guarda os
> registros/`EmitState`; `emit_support`/`emit_types`/`emit_coerce`/`emit_ops` são as
> folhas puras; `emit_module` faz o wiring do payload; `emit_classes`/`emit_enums`/
> `emit_interfaces`/`emit_exceptions`/`emit_functions`/`emit_generics`/`emit_containers`/
> `emit_statements`/`emit_builtins` cobrem os domínios. O ciclo de imports é o declarado
> em `tests/test_c_backend_structure.py` (ADR-0164/0165). É refactor sem comportamento:
> o `.c` gerado e a medição não mudam.

| Piece | Where | State |
| --- | --- | --- |
| Compiler entry (`--out`, `--debug`, envelope/schema) | [`main.lx`](../../loxia_core/c_backend/main.lx) | **S2** |
| Diagnostics channel (human/short/JSONL, same shape as the THIR eval) | [`errors.lx`](../../loxia_core/c_backend/errors.lx) | S1 |
| Payload accessors (total, never raise) | [`payload.lx`](../../loxia_core/c_backend/payload.lx) | S1 |
| ABI asserts generated from the header | [`abi.lx`](../../loxia_core/c_backend/abi.lx), [`abi_gen.lx`](../../loxia_core/c_backend/abi_gen.lx) | **S2** |
| Typed C model (values, blocks, `goto`, invariants) | [`c_model.lx`](../../loxia_core/c_backend/c_model.lx), [`c_type.lx`](../../loxia_core/c_backend/c_type.lx) | **S2** |
| C11 writer (`#line`, literals, escaping, ABI asserts, optional typedefs, generated instance structs with the base→derived prefix) | [`c_writer.lx`](../../loxia_core/c_backend/c_writer.lx) | **S5b** |
| Type/representation mapping (`T?`, unions, `Any`, `Bytes`, containers, `fn`, class/instance/class-object, local-class `C<id>`, class-object `O<id>`, enum `E<id>`, interface `J<id>`) | [`c_type.lx`](../../loxia_core/c_backend/c_type.lx), [`emit_types.lx`](../../loxia_core/c_backend/emit_types.lx), [`emit_coerce.lx`](../../loxia_core/c_backend/emit_coerce.lx) | **S5b**/S5c/**S5d** |
| Emitter of the declared subset (scalars, `Bytes`, containers, index, methods, `for-in`, `is`/`as`, destructuring, functions/closures/`match`, generics/variadics/spread, classes/instances/inheritance/`super`/local classes, enums/`Result`/variant `match`, interfaces/`implements`/itab/defaults, monomorphized generic classes, typed slots that start `nil`, global redeclaration, unions of nominal instances, the entry `main -> Result`, the built-in `Exception`/`RuntimeError` and `try`/`raise`/`finally`) | [`emit.lx`](../../loxia_core/c_backend/emit.lx), [`emit_module.lx`](../../loxia_core/c_backend/emit_module.lx), [`emit_builtins.lx`](../../loxia_core/c_backend/emit_builtins.lx) | **S6** |
| Host/std calls (`io`, `fs`, `term`, `time`, `os`, `process`, `args`, `digest`) and `regex_engine.*`: direct `lox_*` symbol with the THIR signature, `R1005` at the paren after evaluating the arguments, `(line, column)` for `site: true` primitives and the sandbox denial as the tree's `R1000` | [`emit_host.lx`](../../loxia_core/c_backend/emit_host.lx) | **S7b**/**S7d** |
| Native module values and method values (stable name pointer, tag 14 and fixed display `<native module NAME>`; bound thunk with a GC-scanned `{NULL, receptor}` cell, `<native fn>` display, `signature=NULL` and panic at the binding token for `Bytes`/`List`/`Map`) | [`c_type.lx`](../../loxia_core/c_backend/c_type.lx), [`emit_coerce.lx`](../../loxia_core/c_backend/emit_coerce.lx), [`emit_ops.lx`](../../loxia_core/c_backend/emit_ops.lx), [`emit_builtins.lx`](../../loxia_core/c_backend/emit_builtins.lx) | **S7c**/**#498** |
| Class model (instance struct per class with base prefix, descriptor/vtable/register, vtable copy/override, effective `init`, ctor, fields/bitmap, `this`, `super`, bound method, local class, effective-interface itab in the descriptor, generic instance with its own struct/descriptor/ctor behind an idempotent getter) | [`emit_classes.lx`](../../loxia_core/c_backend/emit_classes.lx), [`c_model.lx`](../../loxia_core/c_backend/c_model.lx) | **S5b**/**S5d**/**S5e** |
| Synthetic exceptions (`Exception` id 900/`RuntimeError` id 901, `message`/`site`, descriptors registered base→derived, class global slots, 1-`String` ctor without `lox_stack_enter`, `BUILTIN` `TVar` → slot and `C<900>`/`C<901>` in `is`/`as`) | [`emit_exceptions.lx`](../../loxia_core/c_backend/emit_exceptions.lx) | **S6b** |
| Exception control flow (`TTry`/`TRaise`: heap `LoxTryFrame`, `_setjmp` on the buffer, pop before dispatch/finally, handler descriptor match, typed binding with `RuntimeError` materialization for panics, `finally` inline on every exit, `raise;` through the handler stack, catchable `R1000–R1016`, `volatile` locals/parameters across the `longjmp`) | [`emit_exceptions.lx`](../../loxia_core/c_backend/emit_exceptions.lx), [`c_model.lx`](../../loxia_core/c_backend/c_model.lx), [`c_writer.lx`](../../loxia_core/c_backend/c_writer.lx) | **S6c** |
| Enum model (`Result` 0/`BytesError` -1/user 1.., no-op `TEnumDecl`, variant construction `lox_enum_new`/`lox_enum_set`, `LoxEnumValue`, `match` by enum id + variant name with payload bindings) | [`emit_enums.lx`](../../loxia_core/c_backend/emit_enums.lx), [`c_type.lx`](../../loxia_core/c_backend/c_type.lx) | **S5c** |
| Interface model (ids 1.. in source order, `J<id>`, no-op `TInterfaceDecl`, per-interface default closures, per-class itab `{interface_id, itab}` in the descriptor, erased instance-pointer representation) | [`emit_interfaces.lx`](../../loxia_core/c_backend/emit_interfaces.lx), [`c_type.lx`](../../loxia_core/c_backend/c_type.lx) | **S5d** |
| Build + content cache of the compiler binary | [`loxia/c_backend.py`](../../loxia/c_backend.py) | S1 |
| `build --emit=c` (payload, `-o`/stdout, refusal) | [`loxia/cli_commands.py`](../../loxia/cli_commands.py) | **S2** |
| Verification harness + ledger measurement (S7e heap/GC/stack/rooting/determinism contracts on the C path) | [`tests/c_backend_harness.py`](../../tests/c_backend_harness.py), [`tests/test_c_backend_harness.py`](../../tests/test_c_backend_harness.py), [`tests/test_determinism.py`](../../tests/test_determinism.py), [`tools/c_measure.py`](../../tools/c_measure.py) | **S7e** |
| Bootstrap stage0 → C0 → stage1 → stage2 + corpus equivalence (payload canônico, cache `c-bootstrap`, heap só do bootstrap, strict gcc/clang, UBSan, `-O0`/`-O2`, três canais dos estágios, bloco de recusa/erro, binários stage1/stage2 contra o tree) | [`tools/c_bootstrap.py`](../../tools/c_bootstrap.py), [`tests/c_bootstrap_harness.py`](../../tests/c_bootstrap_harness.py), [`tests/test_c_bootstrap.py`](../../tests/test_c_bootstrap.py) | **S8** |

**Contract:** the compiler has no source parser and no fallback. It reads the THIR v2
payload (`--emit=thir` canonical), validates the envelope and refuses the nodes outside the
declared subset with `E4001` (`not supported by the backend yet`) **with the node site**.
A payload that is not a `TModule` of schema 2 is `E4002`. The CLI protocol is the THIR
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

The cached compiler binary is located without re-parsing its closure when nothing
changed: a content-addressed memo under the build cache (`c-backend-closure.json`, keyed
by the digest of `loxia_core/c_backend/**/*.lx` plus `std/`/`bundled/`) records the
closure texts for the next `build --emit=c`. It stores only the texts, so the binary
cache key stays the same `native_cache` closure key; editing the compiler or a std
module invalidates the memo and falls back to the full loader. On a warm cache this
measured ~1.2 s -> ~0.1 s per `Compiler.ensure()` invocation.

## Refusal and payload contract

- `E4001` — a node the emitter does not represent yet, with `file:line:column` of the node.
  Exit 65, no C.
- `E4002` — payload contract failure (unreadable, truncated, not an object, not a
  `TModule`, `schema_version != 2`) or an internal model/verification failure. Exit 65, no
  traceback, no C.
- The check comes first: a program with a type error dies in the CLI (`E3001` and friends)
  before the compiler is invoked.
- The compiler sources (`loxia_core/c_backend/*.lx`) pass the strict check and are covered
  by [`tests/test_c_backend_structure.py`](../../tests/test_c_backend_structure.py).

## Bootstrap (S8, #626)

[`tools/c_bootstrap.py`](../../tools/c_bootstrap.py) implements the behavioral bootstrap
of [ADR-0171](../../docs/adr/0171-f4-emite-c.md) §10. S8a/S8b delivered the path and S8c
(#631) re-verified and closed the S8 evidence:

1. **Canonical payload.** The Python front end/checker produces the THIR v2 of
   `loxia_core/c_backend/main.lx` in strict `build --emit=c` mode, using the compact
   `serialize.canonical` form (not the pretty `--emit=thir` artifact). The payload is
   temporary, keeps a relative `source_path`, and is identified by SHA-256. The
   2026-12-18 measurement is **3,896 declarations, 518 top-level statements and 33
   source files**; the compact payload is 15,880,675 bytes (~15.1 MiB), while the pretty
   `--emit=thir` file is ~55.9 MB.
2. **stage0.** Built by the Python backend through [`loxia/c_backend.py`](../../loxia/c_backend.py)
   with a bootstrap-only `max_heap`. The cache kind is `c-bootstrap`; its key includes
   the stage, payload/source digests, heap, flags, toolchain/`cc`, runtime units and the
   harness identity (the stage1 build uses `Toolchain` flags/code). The product default
   remains `DEFAULT_HEAP_BYTES = 512 MiB`.
3. **C0 and validation.** stage0 reads the payload and emits C0. C0 must pass
   `-fsyntax-only -Wall -Wextra -Wconversion -Werror` on **both** gcc and clang (a missing
   compiler fails the gate), and is built and run at `-O0`, `-O2` and
   `-O2 -fsanitize=undefined`; each run must emit C whose digest equals C0. (Local clang 23
   only: the new `unused-but-set-global` warning for unused module-function slots is not
   promoted to error by the bootstrap validator; the CI matrix uses clang 14 and the
   emitted C is valid C11.)
4. **stage1.** C0 compiled/linked with the same runtime and heap cap, cached by content
   with the same identity plus the C0 digest. stage1 runs twice on the same payload and
   both emissions must equal the C0 digest.
5. **stage2.** The C emitted by stage1 (C1, whose digest equals C0) is compiled/linked with
   the same runtime and heap cap and cached by content under its own `stage=stage2` key
   (C1 digest, payload/source digests, heap, flags, toolchain/`cc`, runtime units, harness
   identity and regex identity). stage1 and stage2 never share a cache entry; stage2 runs
   twice and both emissions must equal the C0/C1 digest.
6. **Corpus and refusal/error equivalence.** Each frozen corpus case gets the same strict
   canonical THIR v2 payload as `build --emit=c`, with a relative `source_path` and the
   case's module root. The 144 front-end cases are classified as `front_end`: 135 are
   rejected by the strict front end and never reach a stage, while 9 lowerable
   `COMPILE_ERRORS` reach the emitter and are refused with `E4001`; none counts as a
   declared refusal. For the 331 emitted/refusal cases (plus those 9, 340 payloads in all),
   stage0, stage1 and stage2 must produce the same emitted C (or absence), stdout, stderr
   and exit: the 324 emitted C digests match the digest manifest, the 7 refusals are
   exactly the declared set (with owners in the blocked table), and no accidental
   `E4001`/`E4002` appears. A fixed 10-case protocol block (truncated/list/non-module/
   schema/missing-schema payloads, an undeclared slot, an untyped node, a missing payload
   file and the `--diagnostics short` variants actually passed to the compiler) must
   produce the same `E4001`/`E4002` channels on all three stages. For every emitted case,
   binaries compiled from the stage1 and stage2 C are run against the tree-walk on stdout,
   stderr and exit (648 binaries, I1), using the product's default heap and `-O2`.

`make c-bootstrap` runs the pytest wrapper (marker `c_bootstrap`, serial because the
session fixture runs the bootstrap and equivalence once). The marker is outside
`make check`/`make test` and the CI unit matrix; `c-surface` and `c-ledger` are unchanged.
`--measure` adds peak RSS and elapsed time as evidence. The tool's default summary contains
only counts and digests; the pytest wrapper used by `make c-bootstrap` prints its own
duration, which is not part of that deterministic summary.

The harness pins the payload digest/stats, the stage0/stage1/stage2 cache-key axes and
stage isolation, the equivalence counts/digest, the manifest and declared-refusal sets,
the protocol block and the `Compiler` product default; the measured timeout path and the
deterministic summary are covered by unit tests too.

**Measurement (2026-12-18, local, compact payload).** 512 MiB OOMs during the JSON parse
(stage0 exit 70, `R1000`, ~644 MiB RSS at failure); 577 MiB still fails and **578 MiB** is
the smallest cap that completed. At 1 GiB, stage0 took ~9.54 s and ~716 MiB RSS (parse
~8.34 s / ~616 MiB, emission ~1.11 s / ~711 MiB, write ~0.003 s); stage1 took ~2.6 s /
~535 MiB, `-O0` ~4.6 s / ~624 MiB and UBSan ~3.1 s / ~529 MiB. The exact Boehm OOM point
is not deterministic, so these are evidence, not a gate. The 1 GiB bootstrap cap is
embedded in stage0 and in the runtime of stage1/stage2; product heap policy stays in
[#488](https://github.com/loxia-lang/loxia/issues/488).

**S8b measurement (2026-12-18, local, compact payload).** stage1 and stage2 both emitted
the C0 digest (`sha256=36eec694…`, 6,130,202 bytes) twice; stage2 took ~2.63 s with
`peak_rss_kb=535512` (stage1 was ~2.63 s / `peak_rss_kb=534588`; the repeat runs were
within noise). The corpus equivalence checked 475 cases (331 payloads: 324 emitted + 7
refusals; 144 front-end), 10 protocol payloads and 648 binaries (stage1 + stage2 per
emitted case) in ~125.8 s wall-clock, with `peak_rss_kb=115016` across the per-case
compiler invocations. The `make c-bootstrap` pytest gate (bootstrap + equivalence +
18 tests, including the cross-cwd/payload determinism check) took ~3:49 locally. The
deterministic equivalence digest is
`08ca5737e1694f7726a72b22a44e7620b0c79bd02213c5826b6f31f20bbbf826` and the corpus hash is
`2bde6100097843e1d2a46b1bdae8bffad522f943862790702ea8876fd9f3df06`. RSS/time are
evidence only (Boehm OOM points and wall clock are not deterministic); the gate reads
only counts, digests, the manifest and the declared refusal set. No emitter, runtime,
THIR, ABI or Python-backend file changed, so the S7 ledger and digest manifest remain
the measured evidence and no `make c-measure` entry is added for S8b.

**S8c re-verification (2026-12-18, local, compact payload).** On the merged S8a/S8b state
(`dev` at `572e6926`; its tree is identical to the S8b branch tip) the closing pass re-ran
`uv run python tools/c_bootstrap.py --measure` and `make c-bootstrap`. The deterministic
summary is unchanged: payload `sha256=2f484ba0…` (3,896 declarations, 518 statements, 33
files), stage0 heap `1073741824` with product default `536870912`, C0
`sha256=36eec694…` (6,130,202 bytes), strict `gcc clang`, stage1/stage2/C1 emission
`sha256=36eec694…` after the `stage1 stage1-repeat stage2 stage2-repeat O0 ubsan` checks,
and equivalence `cases=475 payloads=331 front_end=144 emitted=324 refusals=7 binaries=648
error_block=10 divergences=0 corpus_hash=2bde6100… digest=08ca5737…`. Volatile evidence
(`--measure`, not a gate): stage0 ~10.19 s / `peak_rss_kb=710828`; stage1 ~2.90 s /
`542648`, repeat ~2.77 s / `542844`; stage2 ~2.77 s / `534400`, repeat ~2.87 s / `531780`;
`-O0` ~4.70 s / `624252`; UBSan ~3.40 s / `528848`; equivalence ~129.49 s with
`peak_rss_kb=115092`. The `make c-bootstrap` gate passed on the same tree (18 passed,
236.38 s / ~3:56 local; the pytest duration is volatile evidence). S8c changed only closing
docs and the marker description (`Makefile`/`pyproject.toml`/`AGENTS.md`), not the emitter,
runtime, THIR, ABI, Python backend or bootstrap tool, so no `c-measure`/`c-harness` pass is
added: the S7 ledger/manifest remain the latest measured evidence (468/475 = 324 emitted +
144 front-end, 7 declared refusals, 31/31 constructs, 0 divergences).

## Final S8 status and S9 hand-off

S8 closes [#626](https://github.com/loxia-lang/loxia/issues/626) through
[#631](https://github.com/loxia-lang/loxia/issues/631); [#338](https://github.com/loxia-lang/loxia/issues/338)
stays open for S9. The S8 evidence covers the umbrella acceptance: stage0/1/2 are
reproducible from the same canonical THIR, stage1 ≡ stage2 (with stage0 as sanity) on the
three compiler channels over the 331 emitted/refusal cases (340 payloads including the 9
lowerable front-end cases) and the 10-case protocol block (the 144 front-end cases are
classified without invoking a stage), C emission is deterministic (I3), the stage1/stage2
binaries match the tree-walk on stdout/stderr/exit
(648 binaries, I1), 31/31 constructs are preserved with no accidental `E4001`/`E4002`, and
the 7 refusals are the declared table with owners: `std_iter`/`user_iterator` (#462),
`local_any_slot_assigned_typed_use`/`definite_assignment_block_interface` (#388/#403/#413),
`local_generic_class`, `generic_local_function_capture_outer`, and `never_raise` (#513/G3).
The later S9-634 slice moved `local_any_slot_assigned_typed_use`/
`definite_assignment_block_interface` to emitted, S9-462 closed the user-iterable
`for-in` (`std_iter`/`user_iterator`), and S9-635 represents `-> Never` as a raise-only
bottom type, emitting `never_raise` (#635); the two current refusals are in the blocked
table above (`#636`, `#637`).
The heap/RSS measurement is recorded above; the product default remains 512 MiB, the
bootstrap cap stays 1 GiB only for stage0/stage1/stage2, and
[#488](https://github.com/loxia-lang/loxia/issues/488) owns profiles/`off`/`--max-heap`
plumbing and any policy change.

The final gates status is deliberate: **G3 is not closed** — `run`/`build` still use the
frozen Python native backend as the default, while the Loxia compiler is exercised through
`build --emit=c` and the bootstrap; **G4** (final F4 freeze/docs) and **G5** (moving/removing
the Python lowering and `--emit=ll` after the release window) remain open; **G1/G2** stay
recorded through the S7 ledger/status until S9 formalizes them. S9
([#632](https://github.com/loxia-lang/loxia/issues/632)) owns G1–G4/G5, the G3 default
switch, the final ledger/status, freeze docs and the G5 removal;
[#338](https://github.com/loxia-lang/loxia/issues/338) closes only with S9/G5. `docs/spec/`
is no-change for S8c: no observable language behavior, corpus membership, diagnostic or
generated contract changed.

## ABI: the header is the source

`tools/c_abi.py` compiles a probe against [`runtime/lox_runtime.h`](../../runtime/lox_runtime.h)
and generates [`abi_gen.lx`](../../loxia_core/c_backend/abi_gen.lx) with the
`sizeof`/`offsetof` of the 19 named struct shapes plus the instance header. The C writer
emits those lines as `_Static_assert`; the emitter **names** types and fields and never
computes offsets by hand. `make c-abi` regenerates the table, `make regen` includes it, and
[`tests/test_c_abi.py`](../../tests/test_c_abi.py) proves the table is current and that a
perturbed header (an extra `LoxStr` field in an isolated copy) makes the generated C fail
to compile.

## Declared subset (S6)

- **Values:** `TConst` for `Nil`, `Bool`, `Int`, `Float`, `String`; static `LoxStr`
  constants (UTF-8, exact lengths, `\xNN` escapes); `Bytes` built by `Bytes.fromText` /
  `Bytes.empty` / `fromHex` / `fromBase64` / `fromList` (never by literal: the language has
  no `b"..."`); `TList`/`TMap`/`TTuple`/`TRange` literals.
- **Representation:** containers are pointers (`LoxList *`, `LoxMap *`, `LoxTuple *`,
  `LoxRange *`) and their elements are always boxed `LoxValue` (typed list storage is a
  later optimization, not an observable decision). `T?` for a pointer kind is the same
  pointer with `NULL`; `T?` for `Int`/`Float`/`Bool` is the generated
  `LoxOptInt`/`LoxOptFloat`/`LoxOptBool` (`{present, value}`, ADR-0047); a union of
  scalars/containers (or `Any`, `Any?`) is the runtime `LoxValue` box
  (`lox_print_any`/`lox_str_from_any`/`lox_any_equal`). A union whose non-`nil` members
  are all `instance`/`interface` is the dynamic instance pointer (`instanceType("")`,
  `void *`), with `nil` as `NULL` when present; the representation carries no layout,
  and direct method/field dispatch only exists after the coercion to an interface or a
  narrowing (`is`/`as`). `x is T`/`x is (A \| B)` and `x as T` for a concrete
  class/interface use the runtime matcher; `x as (A \| B)` is E3013 from the checker,
  and dispatch directly on the dynamic pointer is E4001. Class-object unions and mixed
  nominal+scalar/container unions remain E4001. The emitter never invents a type: the
  THIR `ty`/`storage_ty` decide the representation.
- **Operators:** `TUnary` (`-`, `not`), `TBinary` (`+ - * / // % **`, bits and shifts,
  comparisons, equality), `TLogical` (`and`/`or` with short-circuit and `??` coalesce;
  the result may be a union, boxed as `Any`), `TConditional` (`a if c else b`, nested and
  with side effects). Promotion is only `Int → Float`; `/` always returns `Float`; `//`
  is Int-only; `%` and `**` follow the Python lowering; string concat/compare/equality
  use the runtime. Container equality/`str` use `lox_*_equal`/`lox_str_from_*`.
- **Variables:** `TVar`, `TVarStmt`, `TAssign` for globals (top-level) and locals (nested);
  `TDestructureStmt` for tuple patterns (`TNamePattern`/`TTuplePattern`, nested). `T?`/
  `Any` slots without initializer start at `nil`. A typed slot without initializer
  (`var x: Int`) also starts `nil`, so it is represented as `Any`: `print`, `==`,
  truthiness, interpolation, literal `match` and assignment are dynamic, while a typed
  read unboxes the slot after the checker proves definite assignment (#512/ADR-0174/
  ADR-0175, `E3029`), like the reference lowering (#634). The defensive
  `uninitializedAny` mark is not set by the declaration anymore; it only escalates on
  copy/assignment of a value that already carries it and never clears (a lexical clear
  would be unsound, #412). `T?`/`Any` slots without initializer keep reading `nil`
  dynamically. The declaration
  site stores the type zero, so a local `var x: T` re-executed in a loop/block starts
  `nil` again; `var b = a` copies the transient `Any` (and the defensive mark, if
  present) of an uninitialized source. Top-level `var` slots are pre-declared before the interface
  defaults, so a default body that reads a global finds the slot instead of the old
  internal `E4002` (#459); the value is still stored in source order. A global
  redeclaration reuses the same `CGlobal` because the tree has a single binding: code
  already emitted (function, lambda, method) reads the new value; `var g: Int; var g: Int`
  resets the slot to `nil`, and a typed slot built from an initializer (`var x = 1`)
  reuses the `Int` storage on `var x = 2`. Changing the representation of a global
  already touched by emitted code stays `E4001`; if nothing read/wrote/captured it, the
  new slot is invisible to the old code and matches the tree (`var x = 1; var x = 2.5`,
  `global_redeclare_retype`).
- **Index and methods:** `TIndex`/`TIndexSet` on List/Map/Tuple/Bytes with the bracket
  site (`R1007`/`R1008`; map index is checked, `map.get` is not); `TCall(TGet(...))` for
  List (`push`/`pop`), Map (`get`/`has`/`remove`/`keys`/`values`), Bytes
  (`toHex`/`toText`/`toBase64`/`toList`/`slice`) and the native namespaces `Int.parse`,
  `Float.parse`, `math.*`. `math.min`/`max`/`clamp` keep `Int` exact when every argument
  is `Int` (no `double` round-trip, which loses precision above 2^53). `TGet` as a value
  is a bound method on a class instance (S5a) and a bound native closure for **Bytes**
  methods (S7c, `bytes_method_value`) and **List/Map** methods (#498,
  `container_method_values`); a native module as a value is the stable module
  name with the fixed display `<native module NAME>` (S7c, `native_module_value`).
  The List/Map thunk boxes each parameter with the `TGet.ty` element type and unboxes
  the returned `LoxValue` with the same published type (I4), and `pop`/`remove` anchor
  their panic at the method token (the binding site, as the tree does); native-module
  members as values remain declared `E4001`; host namespaces (`io`, `fs`, `term`) are S7.
- **Callable fields:** `TCall(TGet(this, campo))` with a `fn`-typed field reads the field
  once (bitmap/`R1004` at the name) and calls the stored closure through the `TGet.ty`
  signature published by the checker, with the call paren site — no dynamic dispatch and
  no re-inference (S7c, `callable_field`/`std_collections`).
- **Classes:** `TClassDecl` of top-level and local classes, `TClass`/`TField`/
  `TFunction` methods, `TThis`, `TGet`/`TSet` on instances, `TCall` of a class object,
  `TCall(TGet(...))` for a method and `TSuper` for `super.m()`/`super.init(...)`. Each
  class gets a generated C struct `{ void *klass; int64_t bitmap; <typed fields>; }`; the
  fields are in base→derived order, so a derived struct **repeats the base prefix** with
  the same members/indices (the offset of a base field is identical in the derived
  struct; `Any` is inline as `LoxValue`, two words). An instance is `void *` in the common
  representation; the cast to the struct happens only at field access, so no offset is
  computed by hand. `FieldInfo.index` is the global bitmap ordinal (base first) and
  `field_count` counts base+derived. The 10-field `LoxClassDescRuntime` descriptor has
  `super` pointing at the base descriptor, a vtable that **copies the base slots and
  overwrites an override at the same index**, appending new methods in declaration order
  (`init` outside the vtable), and the **effective** `init` (own or inherited) with its
  `init_min`/`init_max`. `C(args)` evaluates the callee (the class object value), passes
  that descriptor to the ctor — never a fixed global slot, so captured/local class objects
  work — allocates `sizeof(struct)`, stores the descriptor, runs the constant field
  initializers base→derived, calls the effective `init` through the descriptor closure
  (with its `env`, so a local class `init` can capture) and checks the bitmap of every
  field without an initializer (`R1013` at the field site). A class without `init` called
  with arguments emits the tree's `R1005` at the paren; defaults in `init` are filled at
  the direct call (including an inherited `init` and `super.init`). Defaults in non-`init`
  methods are `E4001` (the same declared gap as the Python lowering, because a bound method
  called indirectly would lack the metadata). Field read/write uses the bitmap
  (`R1004`/`R1009`/`R1014` at the name site), `val` may be written once inside `init`,
  and `this` is the second C parameter of a method `ret name(void *env, void *this,
  <params>)`. Class objects are first-class values (slot starts `NULL`, read is `R1003`);
  class equality/display/stringify are identity/name/name, instance equality is identity.
  Bound method is a `LoxClosure` with `env = {method_closure, instance}` and a thunk per
  method (ADR-0048); `super.m()` binds the **base implementation directly** (no dispatch)
  with the current `this`, and `super.init` loads the base descriptor's effective `init`
  closure. `super` inside a lambda/local function keeps the lexical receiver. A local
  class builds its descriptor/vtable at the class statement, gets a deterministic id
  (`len(classes)+1`), stores the binding in the lexical slot (a cell when captured), and
  its `init`/methods capture outer variables through the closure `env`; `is`/`as` of a
  local class compare the **class object in scope** (the descriptor), so two executions of
  the same `class` statement are different classes and an `as` from another execution is
  `R1011`. A local class shadowing another class with fields/methods, local inheritance and
  generic local classes are `E4001` (the Python lowering rules). Interfaces and generic
  classes have their own bullets below; exceptions S6; a typed read of a definitely
  assigned slot that started `nil` unboxes (#634), and explicit `T?`/`Any` remain dynamic.
- **Generic classes:** the checker publishes every concrete instantiation in
  `TModule.instances` and the generic construction site in `TCall.class_instance`; the
  emitter monomorphizes from those and never re-infers a type (I4). A top-level
  `TClassDecl` with `type_params` is a **no-op** in runtime (a generic class is not a
  value; `val c = Box` is `E4001`). Each concrete `(Class, type args)` gets one logical key
  `<Class>$<type>$<type>` (deterministic; no `$` inside a type text) and one deterministic
  id; the C symbols use the id (`LoxInst<id>`, `ctor<id>`, `m<id>_...`, the `gcls<id>`
  global and the `gdesc<id>` getter), so no sanitization collision exists. The layout is
  **per instance**: fields/methods/`init`/vtable/ctor are built with the class type
  parameters substituted, so `Box[Int]` and `Box[String]` do not share a struct and an
  `Any` field stays inline (`LoxValue`, two words). The descriptor/vtable/itab/`init`
  closure are built by an **idempotent getter** on the first construction, stored in the
  `gcls<id>` global and registered once; the getter runs before the object exists, so a
  generic instance first discovered inside an already-emitting body (a method or generic
  function instantiating another generic class) is still correct. The worklist drains until
  stable. A generic class that `implements` an interface gets its own itab per instance;
  `Box[Box[Int]]`, `Pair[Box[Int], String]`, a self-recursive `No[T]` (`No[T]?` field),
  `Range`/`Any`/`Nil` as type arguments and a defaulted `init` are covered. Budget: 256
  instances, depth 8 and key ≤ 1024 bytes (ADR-0063); over the ceiling is `E4001` at the
  template site. Declared refusals with the site: local generic class (the Python lowering
  refuses it too), generic method/`init`, a construction whose type argument is still a
  type variable and a generic class used as a value. A generic class may inherit a
  **non-generic** base (`class Box[T](Base)`): the base prefix, vtable copy/override,
  effective interfaces and `super` are included per instance. Inheriting *from* a generic
  class (`class B[T](A[T])`) stays a checker `E1005`. An enum payload of a generic class
  (`Maybe[Box[Int]]`, `Result[Box[Int], _]`) resolves to the instance key, so a `match`
  binding exposes the right layout.
- **Interfaces:** `TInterfaceDecl` is pre-declared before any body: ids **1..** in source
  order (the same order as the frozen lowering), method names in interface order and
  `nominalIds["J:Nome"]` feeding the `J<id>` text of `is`/`as`/`fn`. The declaration is a
  **no-op** in runtime (an interface is not a value; using it as an expression is a checker
  error) and the value representation is the **erased** instance pointer, so
  `I`/`I?`/`List[I]`/`Map[String, I]` need no wrapper. A nominal annotation that arrives as
  `class` in the THIR is rewritten to `interface` in one deterministic pass, like the enum
  annotation of S5c. Each non-abstract method (including the empty-body default
  `fn m() {}`) gets one closure in a C global, emitted **before the top-level statements**
  with `this: InterfaceTy(I)`; `this` sees only interface methods (no fields/`super`/`init`),
  and calling an abstract method inside a default dispatches through
  `lox_interface_method(instance, interface_id, index)` on the concrete implementation,
  never a static call to the interface. Each class that `implements` (top-level, derived or
  local) builds, at its class statement, an `LoxInterfaceEntryRuntime[interface_count]` with
  the **effective** interfaces (own first, then the base's, without duplicate) and one itab
  of `LoxClosure *` per interface in method order: the class method wins by loading its
  vtable slot, otherwise the interface default closure is used. `interface_count`/
  `interfaces` are written in the descriptor (replacing the S5c `0`/`NULL`). A call with an
  interface static type (or a default visible through a class static type) loads the closure
  from the itab and calls it with the instance as `this`; `obj.m` as a value is an interface
  bound method (`lox_interface_method` + a thunk). Interface ids never collide with class
  ids because the kind in the runtime type text differs (`J<id>` × `C<id>`). A generic class
  that `implements` an interface builds the itab per instance (S5e); interfaces themselves
  have no generic v1.
- **Enums and `Result`:** the enum registry is pre-declared before any body — `Result`
  (id **0**) and `BytesError` (id **-1**) are built in, user enums get ids **1..** in
  source order (a generic enum gets one id: the runtime erases the type arguments). The
  THIR annotation of an enum arrives as `class`; the representation mapping rewrites it to
  `enum` so a parameter/field/`val` annotated `BytesError` gets the `void *` enum
  representation. `TEnumDecl` is a **no-op** in runtime (the enum object has no value;
  `Enum.Variante` resolves by name), so the enum object as a value is `E4001` (the same
  refusal as the Python lowering). `Enum.Variante(args)` becomes a temp from
  `lox_enum_new(enum_id, display_name, variant_name, count)` plus `lox_enum_set` per
  payload: the arguments are evaluated left to right, coerced/boxed by the payload type
  resolved from the use (`Result[Int, String]` gives `Int`; an unresolved type variable is
  an `Any` box) and the arity is the variant's (`R1005` at the paren). The argument list
  is evaluated **before** the arity check, because the tree evaluates it before
  `LoxEnumVariant.call`; an arity panic therefore does not swallow argument side effects
  (the Python lowering has the same regression fix). `Enum.Variante`
  without payload builds `count = 0`; with payload as a value it is `E4001`. The value is
  the header's `LoxEnumValue`; `print`/`str`/interpolation use `lox_print_enum`/
  `lox_str_from_enum`, equality is `lox_enum_equal` (identity + variant + payload, never
  object identity) and `is`/`as` use `E<id>` through `lox_type_matches_str`/`R1011` at the
  `as` site. `print`/`str`/`??` of a nominal `T?` (`E?`, class/instance optional) keep the
  present side's kind/name, not just the pointer (a `plainType`-only lookup used to crash
  the compiler on a check-clean program). `Bytes.fromHex`/`fromBase64`/`toText` return the built-in `Result`, while
  `fromText`/`empty`/`fromList` return `Bytes`; `Bytes.concat` is emitted too.
- **Control:** `TExprStmt`, `TBlock`, `TIf`, `TWhile`, `TForIn` (Range/List/Map/Tuple/
  String/Bytes) with the version guard `R1012`, `TBreak`/`TContinue` via `goto`/labels.
  A `range()` loop stops before the increment would overflow `int64`, so a step that does
  not land on the end is safe at `INT64_MAX`/`MIN`.
- **Casts and tests:** `TIs`/`TAs` serialize the THIR type to the runtime text grammar
  (`lox_type_matches_str`) with `R1011` at the `as` site; `fn` is S4b, class is `C<id>`
  (S5a), interface `J<id>` (S5d) and enum `E<id>` (S5c). `Int → Float` and `Float → Int` casts use the runtime conversion, including an
  `Any`/union operand: the box tag is dispatched before the match, so `Any(3.9) as Int`
  truncates like the tree instead of hitting `R1011`.
- **Functions, closures and cells:** `TFnDecl`, `TFunction`, `TParam`, `TCapture`,
  `TLambda`, `TReturn` and `TCall` for user functions. Each `TFunction` becomes one
  `static` C function `ret name(void *env, <typed params>)`; `Nil` returns are `void` and
  `TReturn` jumps to a single epilogue that runs `lox_stack_leave` once, so a `return`
  inside `if`/`for`/`match` cannot leak a frame or duplicate the leave. The closure is the
  header's `LoxClosure` (`fn`/`env`/`display`/`min_arity`/`max_arity`/`signature`), built
  with `lox_alloc_closure`; `display` is `<fn name>`/`<lambda>` and the trace name is the
  function's `display_name`. A captured binding lives in a `lox_alloc_cell()` cell (16
  bytes) and the `lox_alloc_env(n)` env holds the cell pointers in the canonical
  `TFunction.captures` order (transitive captures share the same cell); `for-in` allocates
  a **fresh cell per iteration**, so a closure keeps that iteration's value. Top-level
  functions are pre-declared with a `NULL` slot (reading before the declaration executes
  is `R1003`, like the tree); a non-optional uninitialized `fn` variable holds
  `lox_uninitialized_function` and calling it is `R1001`. Defaults are filled at the
  **direct** call site (the default expression is constant by contract) using the
  *`TFunction` signature*, which wins over a narrower static `FnTy` (`val f: fn(Int) ->
  Int = soma` still passes `b = 10`, because an annotation does not convert at runtime,
  L2); an indirect call whose argument count differs from the static parameter count
  cannot fill a default without `TFunction` metadata and is `E4001`, checked before the
  arity panic. A coercion that would erase defaults (a `fn` with more parameters converted
  to a narrower `fn` in an argument/return) is the same `E4001` variance refusal as in the
  Python lowering, never a short call. Calls go through
  `((ret (*)(void *, ...))closure->fn)(closure->env, ...)` with
  the static `FnTy` signature (decision 7 of the ADR), the call site's `paren_span` in
  `lox_call_file`/`line`/`column`, and `lox_stack_enter` per frame (so `R1015` reports the
  tree's declaration site). `root.entry != nil` (`main -> Result`) runs **after** every
  top-level statement (ADR-0148), called through the closure captured when the `TFnDecl`
  executes (a dedicated global, never the mutable `main` slot — `main = outro` does not
  change the entry) with the THIR's `fn.ret_ty`: `Ok` returns 0 and `Err` delegates to
  `lox_unhandled_result` (`error[R1016]: msg`, exit 70).
- **Generics:** the checker already publishes the instantiation in `TCall.instance`
  (`name` + `type_args`); the emitter monomorphizes from that, never re-inferring (I4).
  Each `(FnId, type args)` becomes one `static` C function named
  `g<FnId>_<sanitized types>` (deterministic) and is registered **before** the body is
  emitted, so direct and mutual recursion reuse the symbol. Type parameters come from
  `TFunction.type_params`; substitution is by name over the THIR type (`var` in the body,
  `class` in the annotation) and a type argument may itself come from another
  already-substituted generic body. The budget mirrors ADR-0063 (256 instances, depth 8,
  mangled name ≤ 1024 bytes); over budget is `E4001` with the node site. A generic
  lambda (`TLambda.storage_ty` is `GenericFnTy`) has no runtime value:
  `val f = fn(x) => x` registers the node without a slot and each `f(...)` instantiates
  the body; its param/return types come from the `FnTy` template (the `TParam.ty` is
  `nil`). A captured generic **lambda** builds its closure at the call site (like the
  reference lowering); a captured generic **named** function is `E4001`.
- **Variadics and spread:** the variadic `TParam` is the element type and the last C
  parameter is a `LoxList *`; the closure's `max_arity` is `INT64_MAX` and the
  `K<min,variadic,n,...>` signature keeps the element type. A call coerces the fixed
  arguments, boxes the extras into a fresh list (`lox_list_new`/`lox_list_push`) and
  passes it. A final `f(...list)` copies the elements into a **new** list, because the
  tree binds `LoxList(arguments[index:])` and mutating the rest inside the function must
  not leak into the caller's list; the spread panics (`R1005`/`R1006`) keep the tree
  messages. A variadic function with a default fixed parameter fills it at the direct
  call site like any other default.
- **Function values:** `fn` is `LoxClosure *`; `fn?` is the same pointer with `NULL` and a
  non-optional `fn` slot starts at the sentinel (prints/compares as `nil`). Boxing a
  function normalizes the sentinel to the `nil` tag (`fn_uninitialized`), equality is
  closure identity with the sentinel normalized on both sides (so `fn?` holding `NULL`
  and `fn?` holding the sentinel compare equal, like two `nil`s in the tree); truthiness is
  `!lox_function_is_nil`; `is`/`as` use the signature text
  `K<min,variadic,n,params...,ret>` (`lox_fn_sig_cached` + `lox_type_matches_str`), so a
  function with defaults does not satisfy `fn(Int) -> Int` (`R1011`).
- **Type aliases:** the THIR keeps the raw alias reference plus the `type_aliases` table;
  the compiler expands it in one deterministic pass before mapping types (`type F =
  fn(Int) -> Int`), so `F?`, `List[F]` and `as F` reach the same representation.
- **`match`:** `TMatch` with `TLiteralPattern` (Int/String/Bool/nil),
  `TWildcardPattern` and `TVariantPattern`; the scrutinee is evaluated once (boxed only
  when an arm reads it) and compared **strictly by tag** (the tree's `literalMatches` does
  not promote `Int`/`Float`). A variant arm matches the enum **id** plus the stable variant
  name, never a static `C<id>`; the payload bindings are declared at the start of the arm
  (a cell when captured, a dummy slot for `Nil`, an `Any` box when the payload type is not
  concrete) and loaded with `lox_enum_payload`; arms not chosen do not evaluate, and the
  result goes to a temp with each arm jumping to a join (no `phi`). A non-exhaustive match
  is a checker error (`E3023`).
- **Errors:** division/modulo/pow/shift panics with the operator site; indices and map
  keys with the bracket/key site; `R1009` on `val` assignment/redeclaration; `R1012` on
  mutation during iteration; `R1011` on a failed `as`; `R1003`/`R1001`/`R1005`/`R1015` on
  the function paths (undefined forward reference, uninitialized call, arity, stack).
- **Host/std calls:** `TCall(TGet(BUILTIN io/fs/term/time/os/process/digest, m))` and the
  `core` `args()` emit the direct `lox_*` symbol of the single primitive table
  (`loxia_core/execution/primitives.py`), with the parameters and the return type taken
  from the THIR (`callee.ty`/`node.ty`, I4), never re-inferred. The name→symbol, the
  `site: true` set and the sandbox denial set live in `emit_host.lx` and
  `tests/test_c_backend.py` polices every entry against the table, so a new primitive
  cannot silently become a made-up symbol. Argument order is the tree's: every argument
  is evaluated, then arity panics `R1005` at the call paren; `site: true` primitives
  append `(line, column)`, always the closing paren (the tree's `expr.paren`). `Nil`
  results are statements; `Bool` compares the C `int32_t` with zero; pointer kinds
  (`String`/`Bytes`/`List`/`Tuple`/optional) are a cast from `void *`, so `nil` stays
  `NULL`. `io.readFile`/`readAll`/`readLine`/`readUtf8`, `fs.*`, `term.*`, `time.*`,
  `os.exit`/`getenv`, `process.*`, `args()` and `digest.sha256`/`sha256Bytes` are
  covered; `regex_engine.compile`/`find`/`groupNames`/`free` join in S7d with the same
  named-dispatch rule (the namespace is a global `BUILTIN`, never a text scan), the tree's
  arity/messages and a `(line, column)` at the closing paren. A host failure inside `try` is a
  catchable `RuntimeError` at the same site (the kernel panics through the same
  `lox_panic`/`longjmp` path). The reads validate strict UTF-8 like the tree where the
  failure has a site: `io.readFile` returns `nil` for invalid bytes or a directory (a
  directory is an error, not an empty file) and `io.readUtf8`/`fs.read` panic `R1000` at
  the paren with the tree's message. `io.readLine`/`io.readAll` validate strict UTF-8
  too and panic `R1000` at the paren (`site: true` in the table, so their emitted `.c`
  carries the pair; the digest change was measured in S7-followups, #500). `os.exit` throws a reserved,
  uncatchable exit signal through the same `longjmp` path, so every active `finally` runs
  (and a `return`/`raise` in a `finally` wins over the exit, like the tree's `SystemExit`);
  the code is flushed and returned only at the top when unhandled. The frozen lowering and
  the THIR evaluator (via `ExitSignal`) follow the same contract
  ([#499](https://github.com/loxia-lang/loxia/issues/499)). `--sandbox` (build profile, ADR-0128 §6) lowers a denied
  capability to `lox_panic` at the paren with the tree's message and `R1000`; the
  `build --emit=c --sandbox` path forwards the profile to the compiler.
- **Runtime units:** the base units (`core`, `objects`, `strings`, `containers`,
  `numeric`, `kernel`, `term`, `proc`, `digest`, `bytes`) are **always** compiled and
  linked — the host emitter does not select units per capability. Only `regex.c` is
  conditional (`regex_engine.*`, ADR-0126/ADR-0131); it is built from the native crate and
  only enters the link when the named dispatch emitted one of its four symbols. The
  harness keys its runtime-object cache by `(optimize, sanitize, regex)` and names the
  directory `runtime-<opt>[-ubsan][-regex]`, so a build with the motor never reuses the
  objects (or the directory) of a build without it; when `regex` is on it passes
  `runtime_sources(regex=True)`, links the static archive plus the Rust native libs before
  `-lgc -lm`, and both `build` paths (`--emit=exe` in the frozen Python reference and the
  C product path) do the same inside `native_link._link_objects`. The cache key hashes
  every unit and header (and, with regex, the ABI
  header and `Cargo.lock`), so this decision still needs no capacity→unit map
  (ADR-0171 amendments, S7b/S7d).
- **`and`/`or` with a never-falsy left:** an `Int`/`Float`/`String`/`Bytes`/container
  operand is always true, so `and` always returns the right side and the checker types
  the node as the right side; the emitter evaluates the left for its effects and returns
  the coerced right, never coercing the left to `Bool` (#438). An optional non-`Bool`
  left whose falsy branch is `nil` writes the nil of the result representation
  (`Bool?`) instead of coercing the payload.
- **Exceptions:** `Exception` (id 900) and `RuntimeError` (id 901) are **synthetic**
  classes, not `TClassDecl`: the THIR cites them as a `TVar` with
  `Ref.storage == "BUILTIN"` and `decl: null`. The emitter materializes the runtime
  contract (`runtime/strings.c::instance_display` reads id 900, `bitmap` bit 0 and word 2
  for `message`; `runtime/core.c::lox_exception_matches` walks the descriptor chain):
  fields `message` (String, no initializer, bit 0) and `site` (String, initializer `""`,
  bit 1), `klass`/`bitmap` header, descriptors registered base→derived, class global slots
  and a 1-`String` synthetic ctor without `lox_stack_enter`. `Exception("x")`/
  `RuntimeError("y")` evaluate the arguments and panic `R1005` on any arity other than 1;
  the class objects are values, `print`/`str`/`repr`/interpolation print `Name: message`,
  `e.message`/`e.site` read the fields, equality is identity and `is`/`as` use
  `C<900>`/`C<901>`. Ids 900/901 are reserved: the user-class allocation skips them
  (`nextClassId`), so the 900th user class is 902 instead of colliding with
  `Exception`; a program with 900 classes cannot make `x is Exception` true by id.
  A direct construction stores the tree's `current_site()` in `site`:
  `lox_exception_site(0, 0)` returns `""` without a frame (top level, even after a
  previous call) and the caller's site inside a call; the shared ctor does not inherit
  the pending call site ([#476](https://github.com/loxia-lang/loxia/issues/476), fixed in
  the runtime). A user `class E(Exception)` inherits the field prefix and the
  descriptor chain (so `e is Exception` is true for `E`); `super.init(...)` on the
  synthetic base is `R1004` at the method site (the tree has no `init` there), never a
  no-op.
- **`try`/`raise`/`finally`:** `TTry` pushes a heap `LoxTryFrame`
  (`lox_try_push`), branches on `if (_setjmp((void *)lox_try_buffer(frame)) == 0)`, and
  never stores the `setjmp` return in a local (it returns twice). The body runs with a
  `Cleanup` registered; the normal path pops the frame and then runs the `finally`, and
  the caught path pops the frame first, reads `lox_try_exception`, matches each handler
  with `lox_exception_matches(exception, descriptor, type_name)` — the descriptor comes
  from the visible class (synthetic 900/901 included, qualified `mod$E` reduced to its
  last segment) and falls back to `NULL` + the name — then enters the body with
  `lox_handler_push`. The binding is `INSTANCE`-typed (a cell when captured); when the
  panic has no instance (`lox_exception_instance == NULL`) the emitter materializes
  `RuntimeError` through `ctor901` (class slot as `env`) with `message` from
  `lox_exception_message` and `site` from `lox_exception_site_at`; a `raise;` override
  from `lox_exception_rethrow_site` rewrites the binding `site`. `raise value` accepts
  only an instance (otherwise the catchable `R1004` "Can only raise exceptions." at the
  node site), writes the instance `site` with `lox_exception_site(line, column)` (bitmap
  aware: an unset `message` passes `NULL` instead of reading an indeterminate field) and
  calls `lox_throw(instance, display_name, message, line, column)`; `raise;` uses the
  static handler pointer with `lox_raise_value` (or `lox_raise_current` from a nested
  function, whose body clears/saves/restores the state). Every function containing
  `TTry`/`TRaise` (without descending into a nested `TFunction`/`TLambda`) emits every
  `CDecl` and parameter as `T volatile name` (pointer qualifier, not pointee), so a
  `longjmp` back to the `_setjmp` never reads an indeterminate local. No runtime/ABI
  change: `lox_panic` already longjmps while a frame is active, so `R1000–R1016`
  (`R1015` included, with the `lox_try_pop` restoring `lox_call_depth`) are catchable
  inside the `try` and exit 70 outside it. Formatted panic messages (`containers.c::
  panic_index`, `kernel.c`, `proc.c`) live in stack buffers; `lox_throw_at` copies the
  text to GC memory before storing it on the heap frame (`stable_panic_message`), so a
  caught `e.message` is the tree's text instead of bytes reclaimed by the `longjmp`.
  That is a correctness fix inside the existing runtime contract, not an ABI change.
- **Cleanup on every exit:** `return`, `break` and `continue` walk the `Cleanup` stack
  (innermost first, `emitting` skipped, `break`/`continue` limited to the loop's
  `cleanupDepth`), pop the frames/handlers and emit the active `finally` bodies **inline**
  (duplication approved, mirrors `_run_cleanups`). A `return` inside a `finally`
  overwrites the pending value and wins; the emitted `finally` is never re-entered. Each
  duplicated `finally` gets a fresh copy of the declaration maps, so a `val`/local class
  in it is not mistaken for a redeclaration. The body of a nested function/lambda/method
  saves and clears the cleanup stack and the current handler, so a nested `return`/`raise`
  cannot re-run or swallow the outer `finally` (`finally_nested_fn`).
- **Out:** inheritance from a local class or from a generic class (S5e), local generic
  classes and a generic class as a value (S5e);
  dynamic arithmetic on `Any`
  (`lox_any_*`), defaults in non-`init` methods;
  generic functions that capture, generic lambdas used as values, and generic calls
  whose type argument is still a type variable; `for-in` over a user iterable (`iter()`/
  `next()` — the declared `for-in` subset is Range/List/Map/Tuple/String/Bytes);
  class-object unions and mixed nominal+scalar/container unions. Local class inheritance
  and generic local
  classes are `E4001`, the same refusals as the Python lowering. `is L?`/`is (L | A)` for a
  local class L compare the descriptor member by member; a local class nested in a
  `List`/`Map`/tuple/`fn` **inside a type test** is `E4001` (the static text matcher would
  reuse the id across executions). Everything outside is `E4001`, never "roughly right" C.

## Coverage by THIR group

| Group | Nodes | Slice |
| --- | --- | --- |
| Scalars and interpolation | `TConst` (Nil/Bool/Int/Float/String) **S2**; `TInterp` **S3**; `Bytes` values/namespace **S3** | S3 |
| Unary/binary/logical/conditional | `TUnary`, `TBinary`, `TLogical` **S2** (incl. `??` **S3**); `TConditional` **S3** | S3 |
| Variables | `TVar`, `TVarStmt`, `TAssign` (initialized) **S2**; `T?`/`Any`/`Any?`, sem init opcional **S3** | S3 |
| Containers | `TList`, `TMap`, `TTuple`, `TRange` | **S4a** |
| Calls, closures, classes in expressions | `TCall` nativo **S2**; `Bytes.empty`/`fromText` **S3**; `TCall(TGet(...))` e namespaces nativos **S4a**; `TCall` de usuário, `TLambda`, `TFnDecl`/`TFunction`/`TParam`/`TCapture`/`TReturn` **S4b**; `TCall` genérico/`TInstance` e variádicos/spread **S4c**; `TThis`, `TGet`/`TSet` de instância, `TCall` de classe e bound method **S5a**; `TSuper` **S5b**; `TCall` de variante e `TGet` de variante sem payload **S5c**; dispatch de interface e bound method de interface **S5d**; `TCall`/`TVar` de `Exception`/`RuntimeError` **S6b** | **S6b** |
| Index | `TIndex`, `TIndexSet` | **S4a** |
| Casts and tests | `TIs`, `TAs` (escalares/containers/uniões/`fn`) **S4b**; classe `C<id>` **S5a**; enum `E<id>` **S5c**; interface `J<id>` **S5d**; exceções sintéticas `C<900>`/`C<901>` **S6b** | **S6b** |
| Pattern matching | `TMatch` (literal/wildcard) **S4b**; `TVariantPattern` (enum id + variante, bindings de payload) **S5c** | **S5c** |
| Statements / control | `TExprStmt`, `TBlock`, `TIf`, `TWhile` **S2**; `TForIn`, `TBreak`, `TContinue` **S4a**; `TReturn` **S4b**; cleanup de `TReturn`/`TBreak`/`TContinue` com `finally` **S6c** | **S6c** |
| Declarations | `TVarStmt` global/local **S2**; `TDestructureStmt` (tupla) **S4a**; `TFnDecl` e `TFunction` genérica **S4b/S4c**; `TTypeAlias` (sem efeito, expandido) **S4b**; `TClassDecl` de topo e local **S5a/S5b**; `TEnumDecl` (no-op, ids pré-declarados) **S5c**; `TInterfaceDecl` (no-op, ids/defaults pré-declarados) **S5d** | **S5d** |
| Errors and entry | entry `Result` **S6a**; `TTry`, `TRaise` **S6c** | **S6c** |

The progress indicator is the **construct registry** (31 entries, the same denominator as
the ADR ladder); S6 completes all 31 (29 from S2–S5 + `exceptions` + `entry`): generics,
variadics, spread and generic classes are exercised in the fixture but are not separate
markers, to keep the 17 → 21 → 25 → 26 → 27 → 28 → 29 → 31 series comparable. The fixture
[`tests/c_backend/constructs.lx`](../../tests/c_backend/constructs.lx) exercises the 31 and
must be identical to the oracle; it also covers nested tuple destructuring, `Any` numeric
casts, optional-receiver `?.push` with a `Nil` result, `math.*` above 2^53, `range()` at the
`int64` edge, loops whose body always breaks (no orphan label under `-Werror`), top-level
and nested functions, a lambda closure, defaults at a direct call, a function value,
`match` literal/wildcard, the per-iteration cell of a captured `for-in` variable,
monomorphized generic functions and a generic lambda, a generic instantiated with
`Nil` and with `Range` (the parameter with no representation is still used under
`-Werror`), variadics with a default fixed parameter and a spread whose list is copied
under mutation, the never-falsy `and`/`or` of #438, a class with fields/`init`, a method
using `this`, a class value, a bound method and `is` `C<id>`, an inheritance chain
with field prefix/override/`super.init`/`super.method`, an inherited `init`, a local class
whose `init`/method capture and mutate an outer variable through a class-object binding,
a monomorphized generic class (`CaixaF4[Int]`/`[String]`, a nested `CaixaF4[CaixaF4[Int]]`
and a `T`-returning method) without a new marker, and a user enum with payload (zero-payload variant, `is E<id>`/equality/print), a generic
recursive enum (`Arvore[T]`), the built-in `Result` with variant `match` bindings, and an
interface with an abstract method, a default that calls the abstract method through
`this`, a class implementing two interfaces, an inherited default, `is`/`as` `J<id>`,
dispatch through the itab, an interface bound method and `?.` on an interface, and the
S6d close: exceptions (`try`/`except`/`finally`, a user `Exception` subclass, `is
Exception`, a caught panic and a nested `raise;`) and the entry `fn main() -> Result`
returning `Ok` after the top-level statements.

## Cases blocked by later slices

S6c unblocked every `exception_*`/`try_*`/`stack_*`/`entry_main_try` case, S7a–S7d
closed host/std, native module values/method values, callable fields and regex, S9-634
closed the definitely-assigned `Any` slot reads, S9-462 closed the user-iterable
`for-in` (`std_iter`/`user_iterator`) and S9-635 represents `-> Never` as a raise-only
bottom type. The **two** refusals left on the C path after
S9-635 stay `E4001` with the node site and are declared blocked with an owner, never
accidental refusals:

| Case | Blocked by |
| --- | --- |
| `local_generic_class.lx` | a local generic class (declared `E4001`; the Python lowering refuses it too; no slice assigned) |
| `generic_local_function_capture_outer.lx` | a named generic function that captures an outer variable (declared `E4001`, same as the Python lowering; no slice assigned) |

The other `Any`-slot cases moved to the strict check (`COMPILE_ERRORS`, `E3029`), and
`local_any_slot_assigned_typed_use.lx`/`definite_assignment_block_interface.lx` emit
after #634; `never_raise.lx` emits after #635 (the `-> Never` raise-only bottom type,
with the call site of the `raise` preserved).

A top-level function that reads a **global variable declared later** is `E4001` as well:
the checker types that read as `<error>` (the tree only fails if the read executes before
the declaration); the Python lowering refuses it too, so it stays a declared gap.

The canonical refusal fixture in the tests is now the local generic class
(`local_generic_class.lx`/#636), not the user-iterable `for-in`; `val f = Bytes.fromText`
remains a declared `E4001` gap, but it is no longer the canonical fixture. S7b closed
`kernel_io.lx`, `native_edges.lx`, `std_hash*`, `std_framing.lx`, `digest_local_shadow.lx`,
`property_failure_trace.lx`, `std_test*`, the `std_property`/`std_contracts*` wrappers and
`std_test_any.lx`, and added the focused `host_io.lx` to `k0` (`std_cli`/`std_timex*` had
already emitted at S7c). S7c closed `bytes_method_value.lx`, `native_module_value.lx`,
`std_collections.lx` and `callable_field.lx`; #498 closed `container_method_values.lx` with
the List/Map bound method value and the element coercion from `TGet.ty`; their three
`PENDING` entries (`bytes_method_value`, `native_module_value`, `container_method_values`)
are emitted and identical on the C path, waiting only for the frozen Python `run`
(G3). S7d closed the three `std_regex/*` cases of `t4` (`basic.lx`, `errors.lx`,
`limits.lx`) with `regex.c` plus the Rust archive, never for a program that does not use
the namespace.
`bytes_method_value.lx`, `native_module_value.lx` and `container_method_values.lx` stay
in the corpus `PENDING` only because `run` still compiles with the frozen Python backend,
which refuses a native module value and a value-method closure (and refuses a List/Map
method value with `E4001` at the line, with the construct label and without the node
column; the C emitter has emitted it with the node site since #498); promotion to `LEVELS`
follows the G3 switch, not this slice (the harness already polices their three channels). `std_property`/
`std_contracts*` are no longer blocked: S7a merged (`substr`/`join`/`fromCodePoint`) and
S7b removes the host/std refusal, so the harness records them as emitted and identical.

## Progress and verification

### P0.2 — checker definite assignment (2026-12-12)

Measured with `make c-measure SLICE=P0.2` after the checker/P0 wave (#504): **448/454
identical** = **319 emitted** + **129 front-end**, 6 refusals, 31/31 constructs, 0
divergences. The corpus migrated to the definite-assignment rule (#512a/#512b): the
implicit nil-sentinel cases became checker errors (`E3029`) or explicit `T?`; the four
global `E4001` cases left the emitted set and `fn_optional_call`, `local_definite_assignment`
and `local_any_slot_assigned_typed_use` entered it. `tests/c_backend/constructs.lx` uses an
initialized function value and the explicit `T?` (still 31 markers). The Python lowering
emits the definitely-assigned local `Any` slot (#411); the C emitter keeps its declared
local-`Any` gap. The S7-followups table below is kept as history.

### P0.3 — post-P0 corpus remeasurement (2026-12-12)

Measured with `make c-measure SLICE=P0.3` after the P0 close (#559/#562/#563): **453/460
identical** = **321 emitted** + **132 front-end**, 7 refusals, 31/31 constructs, 0
divergences. The six cases added by #562/#563 entered the corpus (three strict-check
errors and three `LEVELS`: `alias_definite_assignment`, `definite_assignment_block_interface`
and `interface_default_global`); `any_slot_match_literal`, `any_slot_match_enum` and the
four `local_any_slot_*`/`global_redeclare_typed_use` cases moved to `COMPILE_ERRORS` with
the `T?`/`Any` narrowing rule, so they are front-end now, not refusals. The new refusal is
`definite_assignment_block_interface.lx` at the interface-default local read: the Python
lowering emits it after #563, the C emitter keeps the declared local-`Any` gap.

### P1.2 — literal domains (2026-12-13)

Measured with `make c-measure SLICE=P1.2` after CHK-P1.2 (#520): **456/463 identical** =
**322 emitted** + **134 front-end**, 7 refusals, 31/31 constructs, 0 divergences. The corpus
gains the accepted `match_literal_domains.lx` (emitted) and the two strict-check cases
`errors/match_literal_missing.lx` and `errors/match_literal_narrowing_missing.lx`; the
checker-only literal domain does not change the emitted C of the existing cases (the
manifest gains only the new digest).

### FIX597 — converge de #528/#530 (2026-12-17)

Measured with `make c-measure SLICE=FIX597` after the converge follow-up: **460/467
identical** = **324 emitted** + **136 front-end**, 7 refusals, 31/31 constructs, 0
divergences. Relative to P1.1 (465), the corpus gains `duplicate_method.lx` (#595) and the
new `tests/cases/fn_class_object_return.lx` (LEVELS l6, emitted): `cases_emitted` goes
323 → 324 and front-end 135 → 136. The new case emits `O<id>` for the class-object return
type (`ClassObjectTy`), covering the runtime kind `-6`/pointer rep 5 in the C emitter and
the shared representation table.

### FIX616 — resumo checado único para views de cast (2026-12-17)

Measured with `make c-measure SLICE=FIX616` after the #616 fix: **464/471 identical** =
**324 emitted** + **140 front-end**, 7 refusals, 31/31 constructs, 0 divergences. The
change is checker-only (ADR-0180/0179 amendments): no emitted case changed, and the four
new strict-check error cases (`any_cast_stale_user_iteration.lx`,
`any_cast_stale_native_member_name.lx`, `any_cast_stale_callable_field_get.lx`,
`any_cast_stale_forward_pure.lx`) are front-end, moving `cases_total` 467 → 471 and
front-end 136 → 140 while `cases_emitted` stays 324. The local measurement used a clang
wrapper for the missing system `libubsan` runtime; the emitted C digests are compiler
independent.

### FIX615 — cast para parâmetro de tipo recusado e `std/sets` sem `as T` (2026-12-17)

Measured with `make c-measure SLICE=FIX615` after #615: **467/474 identical** =
**324 emitted** + **143 front-end**, 7 refusals, 31/31 constructs, 0 divergences. The
corpus adds the three strict-check error cases (`generic_cast_any_param.lx`,
`generic_cast_any_param_alias.lx`, `generic_cast_union_param.lx`), all front-end, so
front-end moves 140 → 143 and total 471 → 474; `cases_emitted` stays 324. The
`std/sets.lx` migration (private `_items` membership map + parallel `_ordered` `List[T]`
instead of `key as T`) changes the emitted C digest of `tests/cases/std_sets.lx`; the
manifest was remeasured in the same pass. As above, the local measurement used the clang
wrapper for the missing `libubsan`.

### FIX618 — sem diagnóstico derivado depois de erro de operando (2026-12-17)

Measured with `make c-measure SLICE=FIX618` after #618: **468/475 identical** =
**324 emitted** + **144 front-end**, 7 refusals, 31/31 constructs, 0 divergences. The
corpus adds the strict-check error case `tests/cases/errors/stale_view_no_cascade.lx`
(front-end), moving total 474 → 475 and front-end 143 → 144; `cases_emitted` stays 324
and the check-only change leaves emitted C digests unchanged. The local measurement used
the same clang wrapper for the missing `libubsan`.

### S7 — contratos de runtime/GC no C e fechamento da S7 (S7e, #493)

Measured with `make c-measure SLICE=S7` on 2026-12-18 at the final code commit:
**468/475 identical** = **324 emitted** + **144 front-end**, **7 refusals**, **31/31
constructs**, **0 divergences**. The slice is verification-only: the emitted C, the
runtime and the ABI did not change, so the digest manifest is the same as FIX618 (0
digests changed). The C harness adds the native backend's heap/GC contracts (128 MiB hard
cap with deterministic channel/message/exit, default 512 MiB allowing ~140 MiB, GC
recycling, static/object roots, and `try` frame/exception roots) through the test-only
`runtime_flags(heap_bytes=...)` hook (`--max-heap` product plumbing stays in #488); the
nine stack contract cases are pinned; the `-O2` rooting edge keeps values alive across
`io.readUtf8`/`time.sleep` under GC pressure, showing that the conservative Boehm scan is
enough (`lox_keep` was not added); and `tests/test_determinism.py` now covers C emission,
native module/method-value display without addresses and hash-seed independence. The
canonical refusal fixture is the user-iterable `for-in` (#462). The seven refusals have
owners in the blocked table above (and the #485 reclassification remains: lowerable
`errors/` cases are front-end, never declared refusals). The local measurement used the
clang wrapper for the missing system `libubsan` (and clang 23's new
`unused-but-set-global` warning); emitted C digests are compiler independent.

### S8a — bootstrap stage0 → C0 → stage1 (#627)

The 2026-12-18 bootstrap run uses the canonical compact payload
(`sha256=2f484ba0c3112e2c60dad36203f4da691895290030c3ba5e2616d6f5e228eb68`, 3,896
declarations, 518 statements, 33 files). stage0 (Python backend, bootstrap-only 1 GiB cap)
emitted C0 with `sha256=36eec6946c438ea970a057b2e22f950805b9831059f76321ae13f50432325d43`
(6,130,202 bytes); C0 passed strict gcc/clang, UBSan and `-O0`/`-O2` with the same digest,
and stage1 (C0 linked with runtime and 1 GiB) emitted the same C twice. The self-compile
did not expose an accidental `E4001`/`E4002` or invalid C; no emitter, runtime, ABI or
Python-backend file changed, so there is no `c-measure` entry for S8a (the S7 ledger and
digest manifest remain the latest measured evidence). The measurement of the heap budget
is in the Bootstrap section above and goes to #488.

### S8b — stage2 and behavioral equivalence (#629)

The 2026-12-18 run extends the behavioral bootstrap to **stage2**: stage1 emits C1 (the same
C0 digest), stage2 is linked from C1 with the same runtime and bootstrap heap and cached
under its own `stage=stage2` content key, and stage2 emits the same C0 digest twice. The
equivalence pass covers the frozen corpus and the refusal/error block on the three compiler
channels and checks the stage1/stage2 binaries against the tree-walk on the three channels
(I1). Measurement: **475 cases = 324 emitted + 144 front-end + 7 declared refusals**,
**648 binaries** checked, **10 protocol payloads**, 0 divergences, 31/31 constructs,
equivalence digest `08ca5737…`, corpus hash `2bde6100…`; wall clock ~125.8 s for the
equivalence pass, stage2 ~2.63 s / `peak_rss_kb=535512`. No emitter, runtime, THIR, ABI or Python
backend changed; the S7 ledger/manifest remain current and no `c-measure` entry is needed.
The closing docs/evidence and final status stay in S8c.

### S8c — closing evidence, docs and final status (#631)

The 2026-12-18 closing pass re-verified the merged S8a/S8b state with
`uv run python tools/c_bootstrap.py --measure` and `make c-bootstrap` and recorded the
commands, deterministic counts/digests and volatile RSS/time in the Bootstrap section above.
The S8 evidence stays green: payload `2f484ba0…` (3,896 declarations, 518 statements, 33
files), C0/C1/stage1/stage2 emission `36eec694…` (6,130,202 bytes), **475 cases = 324
emitted + 144 front-end + 7 declared refusals**, 648 binaries against the tree (I1), 10
protocol payloads, 31/31 constructs, 0 divergences, `corpus_hash=2bde6100…` and equivalence
digest `08ca5737…`; stage0 ~10.19 s / `peak_rss_kb=710828`, stage2 ~2.77 s / `534400`,
equivalence ~129.49 s / `peak_rss_kb=115092`. No emitter, runtime, THIR, ABI, Python backend
or bootstrap-tool file changed in S8c; the S7 ledger/manifest remain the latest measured
evidence (468/475 = 324 emitted + 144 front-end, 7 refusals, 31/31) and no
`c-measure`/`c-harness` pass is added. The product default stays 512 MiB (bootstrap cap 1 GiB
only; #488 keeps the heap policy), `docs/spec/` is no-change, and the final G3/G4/G5 status
and S9 hand-off ([#632](https://github.com/loxia-lang/loxia/issues/632)) are in the section
above; #626 closes and #338 remains open.

### S9-634 — local `Any` slot with definite assignment (#634)

Measured with `make c-measure SLICE=S9-634` on 2026-12-18 at the code commit:
**470/475 identical** = **326 emitted** + **144 front-end**, **5 refusals**, **31/31
constructs**, **0 divergences** (`corpus_hash=2bde6100…`). The emitter follows the
reference lowering after #512: `var x: T` without initializer remains an `Any` slot whose
zero is `nil`, but no longer starts with `uninitializedAny`; the checker proves definite
assignment (`E3029`, ADR-0174/0175) in every scope, so a typed read unboxes the slot from
the flow `ty` the checker publishes (I4) instead of refusing with `E4001`. The defensive
mark only escalates on copy/assignment and never clears (a lexical clear would be unsound,
#412); `T?`/`Any` slots without initializer still read `nil` dynamically. No type rule,
THIR v2, ABI or syntax changed. `local_any_slot_assigned_typed_use.lx` and
`definite_assignment_block_interface.lx` leave `DECLARED_REFUSALS` and enter the manifest
with new digests; the same alignment covers top-level globals (`var g: Int; g = 5;
take(g)`) and global redeclarations, pinned by a focused C harness test. Four existing
emitted cases keep their three-channel output but change emitted C because the typed read
now unboxes (`local_definite_assignment`, `local_var_uninitialized_int`,
`global_redeclare_annotation`, `global_redeclare_no_init`). The
single bootstrap pass re-verified **475 cases = 326 emitted + 144 front-end + 5 refused**
(331 payloads, 340 with the 9 lowerable front-end cases), **652 binaries** against the
tree (I1), **10 protocol payloads**, 31/31 constructs, 0 divergences: payload
`bab9a4b3…` (3,896 declarations, 518 statements, 33 files), C0/C1/stage1/stage2 emission
`ed755255…` (6,130,623 bytes), equivalence digest `5cddcf13…`,
`corpus_hash=2bde6100…`. `make c-harness` (gcc and clang), `make c-bootstrap` and
`make c-check` are green; the local clang 23 run used the same compatibility wrapper
(`-Wno-error=unused-but-set-global`) documented for S8a, while CI runs the clang 14
matrix. The ledger/manifest entry added by S9-634 is kept in history; S9-462 below is the
current evidence.
The same-series measurement tooling (`tools/c_measure.py --jobs`, default `min(8, CPUs)`)
classifies the corpus in parallel processes with one `Toolchain` per worker and merges
results/digests in deterministic corpus order.

### S9-462 — `for-in` over a user iterable (#462)

Measured with `make c-measure SLICE=S9-462` on 2026-12-19 at the code commit:
**472/475 identical** = **328 emitted** + **144 front-end**, **3 refusals**, **31/31
constructs**, **0 divergences** (`corpus_hash=2bde6100…`). `emitForInstance` resolves the
`iter()` call from the published static type (class, interface, default or already
monomorphized generic instance), calls `next() -> T?` in the loop condition, ends on
`nil` without a panic and unwraps the optional payload with `optionalPlainValue`
(keeping the present type); a nilable scalar union that collapses to the `Any` box
checks `LOX_TAG_NIL` and keeps the box as the binding. The binding gets a fresh slot/cell per iteration,
`break`/`continue` use the loop labels with the same cleanup depth as the other
`for-in`s, and the call site of `iter()`/`next()` is the binding token (as the tree).
No type rule in the backend, THIR v2, ABI or syntax changes. The frozen Python reference
lowering also received the missing loop context in `_for_instance` (regression fix:
`break`/`continue` over a user iterator did not lower before). `user_iterator.lx` and
`std_iter.lx` leave `DECLARED_REFUSALS` and enter the manifest with new digests; the
focused C harness case `tests/c_backend/user_iterable_control.lx` pins `break`/`continue`,
nested loops, per-iteration capture and `try`/`finally` cleanup, while
`tests/c_backend/user_iterable_error.lx` pins the binding-token error site inside
`next()`. The canonical refusal fixture moves to the
local generic class (`local_generic_class.lx`/#636). The single bootstrap pass re-verified
**475 cases = 328 emitted + 144 front-end + 3 refused** (331 payloads, 340 with the 9
lowerable front-end cases), **656 binaries** against the tree (I1), **10 protocol
payloads**, 31/31 constructs, 0 divergences: payload `7a000f39…` (3,913 declarations,
519 statements, 33 files), C0/C1/stage1/stage2 emission `98583304…` (6,171,609 bytes),
equivalence digest `223b7fe1…`, `corpus_hash=2bde6100…`. `make c-harness` (gcc and
clang), `make c-bootstrap` and `make c-check` are green; the local clang 23 run used the
same compatibility wrapper (`-Wno-error=unused-but-set-global`) documented for S8a, while
CI runs the clang 14 matrix. The ledger/manifest entry above is the current evidence.

### S9-635 — `Never` as raise-only bottom (#635)

Measured with `make c-measure SLICE=S9-635` on 2026-12-19 at the code commit:
**473/475 identical** = **329 emitted** + **144 front-end**, **2 refusals**, **31/31
constructs**, **0 divergences** (`corpus_hash=2bde6100…` — the focused fixture lives under
`tests/c_backend/`, outside the corpus hash). `cTypeOf` maps `Never` to `neverType()`
(`void` with the distinct kind `never`); `emitClosureCall` terminates the block with
`/* never returns */` after a call to a `-> Never` function — no return value, no
following flow, and the `raise` call site is preserved (R1010 at the `raise` call paren,
trace `at boom`); `emitVarStmt` skips the slot write when the initializer is a `Never`
call and emits a `(void)` reference to the slot instead (the body `uses` covers only
locals; an unread global would fall into `-Werror=unused-variable`); `coerce` returns the
zero of the target representation for `Never`. `Never` uses the dynamic box as an inert storage placeholder in slots, parameters and generic fields; every call emitter (closure, method, interface, generic and optional) terminates the block and returns `never`; `coerce` returns the zero of the target representation; consumers (assignment/return/argument/field, builtins, control, match and indexing) propagate the divergence without inventing a value or emitting invalid C. Focused fixtures `never_edges.lx` (45 caught scenarios covering method/interface/generic/lambda calls, `Never` parameters and fields, `Box[Never]`, builtins and control), `never_global_inferred.lx` and `never_global_annotated.lx` pin these paths; `never_nested_call.lx` pins the nested divergence. No type rule in the backend, THIR v2, ABI or syntax
changes. `never_raise.lx` leaves `DECLARED_REFUSALS` and emits identical to the tree on
the three channels (stage1/stage2 C, `-O0`/`-O2`/UBSan); the focused C harness case
`tests/c_backend/never_nested_call.lx` pins the nested divergence (`boom` called from
`useIt`); the `Never?`/optional-callee edge is covered by `never_edges.lx`. The declared refusals drop from 3 to 2 (local
generic class #636 and local generic function capture #637). The single bootstrap pass
re-verified **475 cases = 329 emitted + 144 front-end + 2 refused** (331 payloads, 340
with the 9 lowerable front-end cases), **658 binaries** against the tree (I1), **10
protocol payloads**, 31/31 constructs, 0 divergences: payload `adfcd056…` (3,955
declarations, 527 statements, 33 files), C0/C1/stage1/stage2 emission `6e989f4d…`
(6,386,927 bytes), equivalence digest `5a62e7fa…`, `corpus_hash=2bde6100…`. The frozen
Python `run` backend keeps refusing the type with `E4001` until G3 (ADR-0173);
`never_raise.lx` stays `PENDING`. `make c-harness` (gcc and clang), `make c-bootstrap`
and `make c-check` are green; the local clang 23 run used the same compatibility wrapper
(`-Wno-error=unused-but-set-global`) documented for S8a, while CI runs the clang 14
matrix. The ledger/manifest entry above is the current evidence.

Proveniência: o campo `commit` de cada entrada é o commit de código em que a medição rodou
(pré-squash do PR); o `corpus_hash` e os digests do manifesto são a prova do corpus no HEAD
final. O squash reescreve o SHA, então o `commit` histórico pode não ser um ancestral do
`dev`.

**S7-followups (history).** Measured on 2026-12-11 (`make c-measure SLICE=S7-followups`; the S7a/S7b/S7c/S7d/S7-485/S6
entries are kept as history):

| Cases | Count |
| --- | --- |
| total | 446 |
| identical (three channels) | 432 = **319 emitted** + 113 front-end (the strict check rejects; the C path does not emit) |
| refusals (`E4001`) | 14 |
| divergences | 0 |
| constructs | 31/31 |

The S7-followups slice (#498/#499/#500) adds three `os_exit_finally*` cases to `k0`
(LEVELS) and the `container_method_values.lx` PENDING case, so the total goes 442 → 446
and `cases_emitted` 315 → 319; the 14 refusals stay the same (the new cases are emitted).
The `io.readLine`/`io.readAll` `site: true` change moved the emitted `.c` of the cases
that include `std/io.lx` (the manifest was remeasured in the same pass). #499 is
runtime-only (no digest change) and #498 closes the last List/Map method value refusal.

S7b added `host_io.lx` and unblocked the 14 cases whose first `E4001` was host/std —
digest_local_shadow, kernel_io, native_edges, property_failure_trace,
std_contracts_pilot, std_contracts_property, std_framing, std_hash, std_hash_bytes,
std_hash_sha256, std_property, std_test, std_test_any and std_test_hooks — so
`cases_emitted` goes 297 → 312, refusals 31 → 17 and the total 441 → 442. (`std_cli`,
`std_timex` and `std_timex_invalid` already emitted since S7c, after S7a removed the
`substr`/`fromCodePoint` refusal.) S7d closed the three `std_regex/*` of `t4`, so
`cases_emitted` went 312 → 315 and refusals 17 → 14 without changing the total: the 14
declared refusals are 8 `LEVELS` (the six `errors/any_slot_*` of #388/#403/#413 and
`std_iter`/`user_iterator` of #462) plus 6 `PENDING`; the 113 front-end are the
strict-check rejections.

The S6 ledger recorded 379 = 275 + 104 and 60 refusals. Nine of those 60 are
`tests/cases/errors/*` that the strict checker rejects and that `build --emit=c` refuses
with `E4001`: the gradual build (ADR-0031) sends the lowerable `<error>` node to the
emitter, which cannot represent it. They are front-end cases, not declared gaps — S7-485
reclassifies them and the table above is the corrected count
([#485](https://github.com/loxia-lang/loxia/issues/485)). Emitted coverage is unchanged.

The S6 measurement is evidence-only: the emitter code did not change between S6c and S6.
The slice adds the `exceptions`/`entry` markers, switches the canonical refusal to the
native module as a value (`val d = digest`, 1:9, owner S7) and records 31/31; the corpus
hash is unchanged (`f601ea3503624bfa2f9ab0382549c6621a2afcb60356b8d3c98fdd993588d7cf`), so
the 275 emitted cases are the same as S6c and the digest manifest stays byte-identical.

The emitter coverage is the **319 emitted** cases: **312 of the 320 differential cases
(97.5%)** plus 5 `PENDING` and 2 compile-error cases (`319/446 = 71.5%` of the whole
corpus). The 2 compile-error cases are the mirror of the S7-485 finding:
`list_push_arity`/`range_arity` are lowerable arity errors that the emitter *can*
represent, and their binary matches the tree at runtime; they stay counted as emitted
coverage (dropping them would trip the ledger's emitted monotonicity). S6c added 33 cases: the 26 whose first `E4001`
was a `try`/`raise` (`exception_*`, `try_*`, `stack_*`, `entry_main_try`, `bytes_errors`,
`char_code_at_bounds`, `break_finally`, `break_continue`, `finally_nested_fn`,
`super_exception_init`, `std_sets`) and 7 std wrappers whose own Loxia source used `try`/`raise`/`Result` and now
compiles (`std_asserts`, `std_bytes`, `std_bytes_errors`, `std_contracts`, `std_rand`,
`std_timex`, `std_timex_invalid`); `native_edges.lx` stays blocked, now at host/std
(`io.readUtf8`/`time.sleep`/`os.exit`, S7). S6a added `entry_main_ok`, `entry_main_err`,
`entry_main_order` and `entry_main_alias` (entry `main -> Result`); S5g added
`interfaces.lx` (union of nominal
instances returning an interface, #462); S5f added `var_uninitialized_int`,
`local_var_uninitialized_int`, `global_redeclare_annotation`,
`global_redeclare_no_init`, `any_slot_match_literal` and the new case
`global_redeclare_visible` (the redeclaration is visible to function/lambda/method code
emitted before it, the latent I1 divergence from #388). `any_slot_match_enum`
stays declared because a variant `match` over the nil of an `Any` slot needs the tree's
`R1014` check; `global_redeclare_typed_use`/`local_any_slot_*`/
`errors/any_slot_{len,index,index_set,method,for}` keep the #403/#413 typed-operation
refusals. `global_redeclare_retype` keeps emitting because nothing touched the old
binding before the representation change. `user_iterator.lx` still stops at the
custom-iterable `for-in` (34:1, second half of #462) and `local_generic_class.lx` stays
`PENDING` (local generic class); host/std (S7) keeps its declared cases. `cases_identical` counts
emitted + front-end; the ledger keeps `cases_emitted` as the emitter coverage. The enum
subset reconstructs the frozen Python lowering (`lower_enums._prepare_enums`/
`_enum_construct`/`_enum_get`/`_match`): ids 0/-1/1.., no-op declaration, variant
construction with `lox_enum_new`/`lox_enum_set`, variant `match` by enum id + stable
variant name with payload bindings (cell when captured, `Nil` without representation,
`Any` for an unresolved type variable) and `is`/`as` `E<id>`. The ADR's "17 constructs ⇒
~30% of the corpus" was measured over the textual IR of 288 cases with a naive IR-to-C
emitter; the THIR→C compiler reconstructs the lowering, so the 30%-emitted milestone
landed in S4a; classes, enums and interfaces add emitted cases and one marker each
(ADR-0171 amendment, 2026-12-08). The interface subset reconstructs the frozen Python
lowering (`lower_class_codegen._prepare_interface_ids`/`_prepare_interface_signatures`/
`_emit_interface_defaults`/`_class_interface_table`): ids 1.., no-op declaration, default
closures before the statements, effective itab with the class method winning over the
default, erased instance-pointer representation and `J<id>` in `is`/`as`. The
synthetic-exception subset reconstructs
`lower_exceptions._prepare_exception_classes`: ids 900/901 fixed (user classes keep
1.. and do not enter the counter), `message`/`site` as the two-word prefix that
`runtime/strings.c` reads, descriptors emitted after `lox_init` and before the
statements so a user subclass finds its base, and a hand-written 1-`String` ctor
(`lox_exception_site(0, 0)`, no `lox_stack_enter`) because these classes have no `init`
in the tree. `Exception`/`RuntimeError` are not `TClassDecl` and never appear in
`root.statements`; the `BUILTIN` `TVar` is the only handle on them. The
`try`/`raise`/`finally` subset reconstructs `lower_exceptions._raise`/`_try`/
`_bind_handler_exception`/`_emit_finally` and the cleanup walk of
`lower._run_cleanups`/`lower_base.CleanupContext`: the frame is heap-allocated and popped
before dispatch, the normal and caught paths each emit their own `finally` inline, the
handler gets its own frame only when a `finally` must run after an exception escapes the
body, `raise;` keeps the current handler pointer (a nested body clears it and relies on the
runtime stack), and `locally modified` locals/parameters are `volatile` because `setjmp`
returns twice. No ABI change was needed: `lox_try_*`, `lox_handler_*`, `lox_exception_*`,
`lox_throw`/`lox_rethrow` and `lox_panic` already implement the contract. The one runtime
fix is `stable_panic_message` in `lox_throw_at` (copy a formatted panic message to GC
memory before the `longjmp`); without it a caught index panic read a dead stack buffer.

The verification harness is a deliverable, not a good intention:

- **model invariants:** every block has one terminator and every `goto` names an existing
  label ([`c_model.lx`](../../loxia_core/c_backend/c_model.lx)); `--selftest` (internal)
  proves the verifier rejects an unterminated block. Operand types and declared slots are
  checked at emission; a violation is `E4002`, never C "almost right".
- **strict flags:** `-Wall -Wextra -Wconversion -Werror` on every emitted `.c` (gcc and
  clang in the `c-surface` matrix). `classify()` applies them to the `-O0` compile itself,
  saving a `cc` invocation per case, with `-Wno-clobbered` (gcc's codegen-only warning,
  which `-fsyntax-only` never emitted; clang does not accept the option and does not
  need it); `Toolchain.strict()` and the bootstrap keep
  `-std=c11 -fsyntax-only -Wall -Wextra -Wconversion -Werror` for C0.
- **runtime cache:** `Toolchain` compiles the runtime units into a content-addressed
  per-user cache shared across workers and runs (`LOX_BUILD_CACHE` base; key includes
  `cc` + version, optimize/sanitize, regex, heap, flags, `CPATH` and the source/header
  digests), with a process lock and atomic replace, falling back to the private directory.
  Per-case C compilation remains the dominant cost of the harness.
- **UBSan:** the generated C is compiled with `-fsanitize=undefined
  -fno-sanitize-recover=undefined` and must not report `runtime error:`.
- **`-O0` vs `-O2`:** both binaries must match the tree-walk on the three channels.
- **digest:** the same THIR produces the same `.c` bytes; the digest manifest is
  [`tests/c_backend/manifest.json`](../../tests/c_backend/manifest.json), written by
  `make c-measure`.
- **`_Static_assert` perturbation:** an isolated header copy with one extra field must
  break the generated C compilation ([`tests/test_c_abi.py`](../../tests/test_c_abi.py)).

The harness is marked `c_harness` and excluded from `make check`/`make test`; the
compiler-dependent part runs in `make c-harness` (xdist) and, when the C surface changed,
in the `c-surface` CI matrix on the minimum compilers (gcc 11, clang 14). The latest
gcc/clang run on push to `dev`/`main` in `c-surface-latest`. The whole-corpus measurement
and the digest manifest are `c_ledger` and run once in the `c-ledger` CI job on push to
`dev`/`main` (not on a PR) with gcc plus the pinned Rust toolchain (the `std_regex/*` build
needs `runtime/regex.c` and the static archive since S7d); `classify()` reuses its own
emission to fill the manifest, so the ledger has a single pass. A PR always runs the cheap
`make c-check` in the lint job.

**Local loop (do not buy a corpus pass twice).** `make c-check` validates the ledger schema,
monotonicity and the manifest against the last measured entry in ~1 s, with no compiler;
`make c-harness` is the differential gate (~8–11 min per compiler on CI). `make c-measure
SLICE=<slice>` is a once-per-slice deliverable at the final **code** commit (it appends the
ledger and rewrites the manifest in the same pass). `make c-ledger` is CI-only; locally it
requires `ALLOW_C_LEDGER=1` and is reserved for a release/milestone. A docs/test-only commit
after the measurement does not justify another pass: the ledger records the code commit and
the prose lives here/ADR.

## Commands

```bash
uv run main.py build --emit=c prog.lx             # C11 no stdout
uv run main.py build --emit=c -o prog.c prog.lx   # arquivo
# Link (the compiler emits text, not a binary). The base units are the 10 .c files in
# runtime/ except regex.c; the emitted C includes "lox_runtime.h"/"kernel_gen.h", so pass
# -I runtime. A program that uses regex_engine.* also compiles runtime/regex.c and links
# the Rust staticlib plus its native libs before -lgc -lm:
#   cc -std=c11 -I runtime prog.c runtime/core.c runtime/objects.c runtime/strings.c \
#      runtime/containers.c runtime/numeric.c runtime/kernel.c runtime/term.c \
#      runtime/proc.c runtime/digest.c runtime/bytes.c [runtime/regex.c \
#      <liblox_regex.a> <native libs>] -lgc -lm -o prog
# loxia_core.native_build.static_library() is the single source for the archive path and
# the native libs; native_link.runtime_sources(regex) lists the exact units for each build.
make c-abi        # regrava abi_gen.lx (precisa de cc + libgc)
make c-check      # ledger + manifesto, sem compilador (~1 s; todo PR)
make c-harness    # corpus + flags estritas + UBSan + O0/O2 (por compilador)
make c-measure SLICE=S5d  # UMA passada por fatia; anexa ledger + manifesto
make c-ledger     # SÓ CI (push dev/main): remede o corpus inteiro (~11-14 min; ALLOW_C_LEDGER=1 local)
make c-bootstrap  # S8 stage0 -> C0 -> stage1 -> stage2 + equivalência (local, serial; marcador c_bootstrap)
uv run python tools/c_bootstrap.py --measure  # inclui RSS/tempo como evidência volátil
make c-coverage   # imprime o ledger
```

## Keeping this page honest

A slice that lands updates the state table and appends a ledger entry in the same PR
(`make c-measure SLICE=<slice>` once, never a baseline run). The next session starts from
this page plus the slice's subissue; if the page and the emitter
disagree, the emitter is wrong until proven otherwise (the page is the contract the harness
checks).
