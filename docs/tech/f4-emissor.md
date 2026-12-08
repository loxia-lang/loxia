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

## What exists today (S4c, #435)

| Piece | Where | State |
| --- | --- | --- |
| Compiler entry (`--out`, `--debug`, envelope/schema) | [`main.lx`](../../loxia_core/c_backend/main.lx) | **S2** |
| Diagnostics channel (human/short/JSONL, same shape as the THIR eval) | [`errors.lx`](../../loxia_core/c_backend/errors.lx) | S1 |
| Payload accessors (total, never raise) | [`payload.lx`](../../loxia_core/c_backend/payload.lx) | S1 |
| ABI asserts generated from the header | [`abi.lx`](../../loxia_core/c_backend/abi.lx), [`abi_gen.lx`](../../loxia_core/c_backend/abi_gen.lx) | **S2** |
| Typed C model (values, blocks, `goto`, invariants) | [`c_model.lx`](../../loxia_core/c_backend/c_model.lx), [`c_type.lx`](../../loxia_core/c_backend/c_type.lx) | **S2** |
| C11 writer (`#line`, literals, escaping, ABI asserts, optional typedefs) | [`c_writer.lx`](../../loxia_core/c_backend/c_writer.lx) | **S3** |
| Type/representation mapping (`T?`, unions, `Any`, `Bytes`, containers, `fn`) | [`c_type.lx`](../../loxia_core/c_backend/c_type.lx) | **S4b** |
| Emitter of the declared subset (scalars, `Bytes`, containers, index, methods, `for-in`, `is`/`as`, destructuring, functions/closures/`match`, generics/variadics/spread) | [`emit.lx`](../../loxia_core/c_backend/emit.lx) | **S4c** |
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

## Declared subset (S4c)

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
  (`lox_print_any`/`lox_str_from_any`/`lox_any_equal`). The emitter never invents a type:
  the THIR `ty`/`storage_ty` decide the representation.
- **Operators:** `TUnary` (`-`, `not`), `TBinary` (`+ - * / // % **`, bits and shifts,
  comparisons, equality), `TLogical` (`and`/`or` with short-circuit and `??` coalesce;
  the result may be a union, boxed as `Any`), `TConditional` (`a if c else b`, nested and
  with side effects). Promotion is only `Int → Float`; `/` always returns `Float`; `//`
  is Int-only; `%` and `**` follow the Python lowering; string concat/compare/equality
  use the runtime. Container equality/`str` use `lox_*_equal`/`lox_str_from_*`.
- **Variables:** `TVar`, `TVarStmt`, `TAssign` for globals (top-level) and locals (nested);
  `TDestructureStmt` for tuple patterns (`TNamePattern`/`TTuplePattern`, nested). `T?`/
  `Any` slots without initializer start at `nil`; `var x: Int` (a typed slot that starts
  `nil` in the tree) is refused as the declared #388 gap.
- **Index and methods:** `TIndex`/`TIndexSet` on List/Map/Tuple/Bytes with the bracket
  site (`R1007`/`R1008`; map index is checked, `map.get` is not); `TCall(TGet(...))` for
  List (`push`/`pop`), Map (`get`/`has`/`remove`/`keys`/`values`), Bytes
  (`toHex`/`toText`/`toBase64`/`toList`/`slice`) and the native namespaces `Int.parse`,
  `Float.parse`, `math.*`. `math.min`/`max`/`clamp` keep `Int` exact when every argument
  is `Int` (no `double` round-trip, which loses precision above 2^53). `TGet` as a value
  (method value) is `E4001`; host namespaces (`io`, `fs`, `term`) are S7.
- **Control:** `TExprStmt`, `TBlock`, `TIf`, `TWhile`, `TForIn` (Range/List/Map/Tuple/
  String/Bytes) with the version guard `R1012`, `TBreak`/`TContinue` via `goto`/labels.
  A `range()` loop stops before the increment would overflow `int64`, so a step that does
  not land on the end is safe at `INT64_MAX`/`MIN`.
- **Casts and tests:** `TIs`/`TAs` serialize the THIR type to the runtime text grammar
  (`lox_type_matches_str`) with `R1011` at the `as` site; `fn`/class/enum targets are
  S4b/S5. `Int → Float` and `Float → Int` casts use the runtime conversion, including an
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
  tree's declaration site). `root.entry != nil` (`main -> Result`) is `E4001` (S6).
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
- **`match`:** `TMatch` with `TLiteralPattern` (Int/String/Bool/nil) and
  `TWildcardPattern`; the scrutinee is evaluated once, boxed, and compared **strictly by
  tag** (the tree's `literalMatches` does not promote `Int`/`Float`); the result goes to a
  temp and each arm jumps to a join (no `phi`). `TVariantPattern` (enum) is S5, and a
  non-exhaustive match is a checker error (`E3023`).
- **Errors:** division/modulo/pow/shift panics with the operator site; indices and map
  keys with the bracket/key site; `R1009` on `val` assignment/redeclaration; `R1012` on
  mutation during iteration; `R1011` on a failed `as`; `R1003`/`R1001`/`R1005`/`R1015` on
  the function paths (undefined forward reference, uninitialized call, arity, stack).
- **`and`/`or` with a never-falsy left:** an `Int`/`Float`/`String`/`Bytes`/container
  operand is always true, so `and` always returns the right side and the checker types
  the node as the right side; the emitter evaluates the left for its effects and returns
  the coerced right, never coercing the left to `Bool` (#438). An optional non-`Bool`
  left whose falsy branch is `nil` writes the nil of the result representation
  (`Bool?`) instead of coercing the payload.
- **Out:** classes/enums/interfaces and generic **classes**, `try`/`raise`, entry
  `Result` (S5/S6); dynamic arithmetic on `Any` (`lox_any_*`), method values, host/std
  (S7), `#388`; generic functions that capture, generic lambdas used as values, and
  generic calls whose type argument is still a type variable. Everything outside is
  `E4001`, never "roughly right" C.

## Coverage by THIR group

| Group | Nodes | Slice |
| --- | --- | --- |
| Scalars and interpolation | `TConst` (Nil/Bool/Int/Float/String) **S2**; `TInterp` **S3**; `Bytes` values/namespace **S3** | S3 |
| Unary/binary/logical/conditional | `TUnary`, `TBinary`, `TLogical` **S2** (incl. `??` **S3**); `TConditional` **S3** | S3 |
| Variables | `TVar`, `TVarStmt`, `TAssign` (initialized) **S2**; `T?`/`Any`/`Any?`, sem init opcional **S3** | S3 |
| Containers | `TList`, `TMap`, `TTuple`, `TRange` | **S4a** |
| Calls, closures, classes in expressions | `TCall` nativo **S2**; `Bytes.empty`/`fromText` **S3**; `TCall(TGet(...))` e namespaces nativos **S4a**; `TCall` de usuário, `TLambda`, `TFnDecl`/`TFunction`/`TParam`/`TCapture`/`TReturn` **S4b**; `TCall` genérico/`TInstance` e variádicos/spread **S4c**; `TThis`, `TSuper` | **S4c**/S5 |
| Index | `TIndex`, `TIndexSet` | **S4a** |
| Casts and tests | `TIs`, `TAs` (escalares/containers/uniões/`fn`) | **S4b** |
| Pattern matching | `TMatch` (literal/wildcard) **S4b**; padrões de enum/classe | **S4b**/S5 |
| Statements / control | `TExprStmt`, `TBlock`, `TIf`, `TWhile` **S2**; `TForIn`, `TBreak`, `TContinue` **S4a**; `TReturn` **S4b** | S4b |
| Declarations | `TVarStmt` global/local **S2**; `TDestructureStmt` (tupla) **S4a**; `TFnDecl` e `TFunction` genérica **S4b/S4c**; `TTypeAlias` (sem efeito, expandido) **S4b**; `TClassDecl`, `TInterfaceDecl`, `TEnumDecl` | S4c/S5 |
| Errors and entry | `TTry`, `TRaise`, entry `Result` | S6 |

The progress indicator is the **construct registry** (31 entries, the same denominator as
the ADR ladder); S4c keeps 26 of them (25 from S2+S3+S4a + `functions`): generics,
variadics and spread are exercised in the fixture but are not separate markers, to keep
the 17 → 21 → 25 → 26 series comparable. The fixture
[`tests/c_backend/constructs.lx`](../../tests/c_backend/constructs.lx) exercises the 26 and
must be identical to the oracle; it also covers nested tuple destructuring, `Any` numeric
casts, optional-receiver `?.push` with a `Nil` result, `math.*` above 2^53, `range()` at the
`int64` edge, loops whose body always breaks (no orphan label under `-Werror`), top-level
and nested functions, a lambda closure, defaults at a direct call, a function value,
`match` literal/wildcard, the per-iteration cell of a captured `for-in` variable,
monomorphized generic functions and a generic lambda, a generic instantiated with
`Nil` and with `Range` (the parameter with no representation is still used under
`-Werror`), variadics with a default fixed parameter and a spread whose list is copied
under mutation, and the never-falsy `and`/`or` of #438.

## Cases blocked by later slices

These exercise S4c surface but also need S5/S6/S7/#388 constructs. They stay `E4001`
with the node site and are **declared blocked** in #435, not left as accidental refusals:

| Case | Blocked by |
| --- | --- |
| `bytes_empty.lx` | `Result` enum patterns in `match` (S5/S6) |
| `bytes_core.lx`, `bytes_shapes.lx`, `match_literals.lx`, `match_capture.lx` | class/enum patterns in `match` (S5) |
| `fn_any.lx`, `result.lx`, `typed_functions.lx`, `this_in_lambda.lx`, `type_alias.lx` | classes (S5) |
| `generic_class.lx`, `generic_constraints.lx`, `local_generic_class.lx` | generic classes/enums/interfaces and `match` of enum (S5) |
| `generic_local_function_capture_outer.lx` | a named generic function that captures an outer variable (declared `E4001`, same as the Python lowering; the interpreter runs it) |
| `variadic.lx` | the variadic **method** of the `Junta` class (S5); the class-free surface is `variadic_core.lx` and it emits |
| `bytes_method_value.lx` | method value (declared `PENDING`) |
| `var_uninitialized_int.lx`, `any_slot_match_literal.lx`, `any_slot_*` | `var x: Int` starting `nil` (declared gap, #388 family) |
| `global_redeclare_no_init.lx`, `global_redeclare_annotation.lx`, `global_redeclare_typed_use.lx` | #388 (the redeclaration annotation does not reach the THIR) |
| `native_module_value.lx` | native module as a value (S6) |
| `list_typed_storage.lx`, `kernel_*`, `std_*` (incl. `std_hash*`) | `join`/`digest.*`/host/std primitives (S7) |

A top-level function that reads a **global variable declared later** is `E4001` as well:
the checker types that read as `<error>` (the tree only fails if the read executes before
the declaration); the Python lowering refuses it too, so it stays a declared gap.

## Progress and verification

Measured on 2026-12-08 (`make c-measure SLICE=S4c`, ledger S4c):

| Cases | Count |
| --- | --- |
| total | 436 |
| identical (three channels) | 262 = **158 emitted** + 104 front-end (check/syntax fail before the compiler) |
| refusals (`E4001`) | 174 |
| divergences | 0 |
| constructs | 26/31 |

The emitter coverage is the **158 emitted** cases: **154 of the 311 differential
cases (49.5%)** plus 4 other cases the emitter accepts (2 `PENDING` and 2 compile-error)
(`158/436 = 36.2%` of the whole corpus). S4c added **12 emitted cases**: the seven
generics/lambda/local cases (`generics`, `generic_functions`, `generic_lambda_*`,
`generic_local_function_capture`, `generic_local_shadow`), two new golden cases
(`variadic_core`, `logical_truthy_left`) and three cases that only needed a lambda with
inferred parameter types (`nested_destructure`, `std_lists`, `std_maps`, now that the
lambda's `FnTy` fills the `nil` `TParam.ty`); it also turned `1 and true` from `E4001`
into emitted C (#438). `variadic.lx`
still refuses because its variadic **method** needs S5; the class-free surface is
`variadic_core.lx`. The cases that also need S5/S6/S7/#388 are declared as blocked in
#435, not left as accidental refusals. `cases_identical` counts emitted + front-end; the
ledger keeps `cases_emitted` as the emitter coverage and never conflates the two. The
ADR's "17 constructs ⇒ ~30% of the corpus" was measured over the textual IR of 288 cases
with a naive IR-to-C emitter; the THIR→C compiler reconstructs the lowering, so the subset
is smaller and the 30%-emitted milestone landed in S4a; generics/variadics add emitted
cases without a new marker (ADR-0171 amendments, 2026-12-07).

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

The harness is marked `c_harness` and excluded from `make check`/`make test`; the
compiler-dependent part runs in `make c-harness` (xdist) and in the `c-surface` CI matrix
(gcc 11, clang 14, latest). The whole-corpus measurement and the digest manifest are
`c_ledger`, compiler-independent, and run once in `make c-ledger` / the `c-ledger` CI job;
`classify()` reuses its own emission to fill the manifest, so the ledger has a single pass.

## Commands

```bash
uv run main.py build --emit=c prog.lx             # C11 no stdout
uv run main.py build --emit=c -o prog.c prog.lx   # arquivo
make c-abi        # regrava abi_gen.lx (precisa de cc + libgc)
make c-harness    # corpus + flags estritas + UBSan + O0/O2 (por compilador)
make c-ledger     # medição + manifesto do .c (uma vez, independe do compilador)
make c-measure SLICE=S4c  # mede e anexa a entrada da fatia ao ledger
make c-coverage   # imprime o ledger
```

## Keeping this page honest

A slice that lands updates the state table and appends a ledger entry in the same PR. The
next session starts from this page plus the slice's subissue; if the page and the emitter
disagree, the emitter is wrong until proven otherwise (the page is the contract the harness
checks).
