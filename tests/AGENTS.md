# tests — suite and corpus

Scoped context for `tests/`. The root [`AGENTS.md`](../AGENTS.md) still applies; the
operational guide is the `lox-testing` skill.

## Golden cases (`tests/cases/*.lx`)

The `.lx` file carries its own expectation:

```lox
print(1 + 2)                       # expect: 3
print(inexistente);
# expect runtime error: Undefined variable 'inexistente'.
```

| Marker | Effect |
| --- | --- |
| `# expect: X` | one expected stdout line (order matters) |
| `# expect runtime error: MSG` | stderr contains MSG; exit **70** |
| `# expect error: MSG` | syntax/resolution error; exit **65** |
| `# expect exit: N` | explicit exit code |
| `# requires: rust` | skip when `cargo` is missing; own line in the top comment block, lowercase; longer timeout |

Without an error marker the case requires identical stdout, empty stderr and exit 0.
A case that needs an external toolchain declares `# requires: rust` in the leading comment
block (own line, lowercase): the golden runner and the differential skip it when `cargo` is
absent instead of failing the suite, and give it a longer timeout for the first build.
Exit codes: 65 syntax, 70 runtime, 66 file not found.

## Rules

- **Every fixed bug gets a regression case in the same commit.** If the case already existed,
  say in the commit message that it failed before the fix.
- Never adjust an expectation to make a test pass: if behavior is wrong, the code is wrong.
- Prefer a small public-API test (scanner/parser/interpreter through the CLI) over a test of
  a private helper.
- Use the existing helpers (`run`, `parse`, `ast`, `scan`) instead of duplicating setup; there
  is no global error state, so inspect `lox.reporter`/`scanner.reporter`/`parser.reporter`.
- `tests/runner.py` runs the CLI in-process **with `--engine=tree`** (the oracle is the frozen tree-walk;
  `run` compiles by default) and compares the three channels; cases with `# requires: rust` run in a subprocess (the native regex engine
  keeps handles in the process; #239); `LOX_GOLDEN_SUBPROCESS=1` forces one process per case. Use `subprocess` only
  when the test needs a real process (hash seed, signals/timeout, REPL stdin, sandbox,
  backend). `pytest -k <substring>` is the fast path; `make test-fast` uses xdist.

## Differential corpus (I1)

Every case lives in `LEVELS`, `PENDING` or `NEGATIVE` in `tests/corpus_manifest.py`:

- Promoting a case = move it from `PENDING` to `LEVELS` in the same commit, with the three
  channels green.
- A level key never shrinks; promotion is monotonic.
- `PENDING` must stay **≤ 5%** of the corpus, always with a level and a reason; `l?` is
  forbidden. A new case without backend support waits in an issue/branch instead of inflating
  `PENDING`.
- The generated status in `docs/spec/garantias.md` comes from the manifest; never copy
  numbers by hand.

## Soundness ratchet

`tests/checker_soundness_allow.toml` is the single allow-list of
[`test_checker_sweep.py`](test_checker_sweep.py) ([ADR-0141](../docs/adr/0141-soundness-de-fluxo-do-checker.md),
[`plano_checker.md`](../plano_checker.md) §8 CHK-HRD.2); nothing is inline in the test. The
sweep visits every runtime-error golden whose `--check` is clean: an observed
`R1000`/`R1001`/`R1005`/`R1006` must match an entry, and an entry whose case stopped failing
is itself a failure (monotonicity). Each `[[allow]]` entry has exactly four keys — `case`
(canonical repo-relative path of a file under `tests/cases/`), `code` (`Code` name, one of the
four type-error codes), `issue` (positive int) and `reason` (non-empty) — and a duplicated
`(case, code)` pair is rejected by the loader with `ValueError`.

To add an entry: write the issue and the reason (value-dependent, or the tracked checker gap)
in the same PR that needs the exception. When the bug or gap is fixed, remove the entry in
that same PR; leaving it behind fails the sweep as resolved. Never delete an entry just to
make the suite green — that is exactly the regression this ratchet exists to catch.

## Type instrumentation ratchet (CHK-HRD.3)

`tests/test_checker_type_instrumentation.py` runs the accepted corpus in the tree-walk with
`LOX_TYPE_INSTRUMENT=1` (a debug env var, never a CLI flag) and compares the transient probe
failures with `tests/checker_type_instrumentation_allow.toml`. The instrumentation is only
attached to the tree-walk's gradual `run` check (`--engine=tree`; in-process `Loxia.run`);
strict `--check` and the REPL do not attach or observe the probes (the env var remains inert
there; `--check` does not execute, and the REPL runs its advisory check without probes). The
checker records the
expected type at binding (annotated declaration, assignment and conservative destructuring),
call argument (including variadic/spread), return, field write (`Set`) and index write
(`IndexSet`); it also observes the value produced by an `as` cast (`cast`) and the read of
a cast view binding/field (`view`, #619), so a stale `Any` cast view whose container changed
through an alias is caught even if the check misses the invalidation. The interpreter
observes each evaluated expression with `matches_type` and
reports `file:line:column: site: expected T, found dynamic` without touching stdout, stderr,
exit code, the reporter or the program verdict. `Any`, `Never`, `<error>`, `TyVar`/
uninstantiated generics, `NativeFnTy`, `NativeModuleTy`, `EnumObjectTy` and `LiteralSetTy`
(erased to its base) are skipped; `FnTy` is only tested when the value carries the runtime
signature, so native function values do not produce false alarms.

The sweep runs in-process (no CLI subprocess per case, env var saved/restored):
275 accepted golden cases (all `tests/cases/**/*.lx` without `# requires:`, without an
error/runtime-error expectation and with exit code 0), 30 `std/*.lx` modules executed
directly (`std/bytes.lx` is skipped as an entry because its module-mangled names collide with
the builtins in the snapshot context; it is covered through golden cases importing it) and
10 `examples/**/*.lx` files. Files rejected by the parser/resolver/checker or skipped for an
external requirement are not treated as probe failures and do not enter the ratchet.

Each `[[allow]]` entry has exactly the keys `case` (canonical repo-relative corpus path of the
file containing the probe, including an imported module), `line`, `column`, `site` (one of
`binding`, `argument`, `return`, `field_write`, `index_write`, `cast`, `view`), `expected`
(`display` of the
static type), `actual` (deterministic dynamic type name), `issue` (positive int) and `reason`
(non-empty). A duplicated failure key is rejected with `ValueError`. The ratchet is monotonic:
an observed failure without an entry and an entry that stopped being observed both fail. Add
an entry only for a real finding, with its issue and reason in the same PR; remove it when the
bug or gap is fixed. Do not invent issues or placeholders. Run it with
`uv run pytest tests/test_checker_type_instrumentation.py -q` (the sweep is ~8 s serial; it is
part of the fast suite). The older soundness ratchet
(`tests/checker_soundness_allow.toml`, five entries) is separate and unchanged.

## THIR eval parity harness (ADR-0159)

`tests/thir_eval_parity.py` is the canonical harness (CLI + `run_case`); `tests/test_thir_eval_parity.py`
is the pytest wrapper, marked `thir_eval` and excluded from `make check`/`make test` by addopts.
Run `make thir-eval` (full corpus, serial) or `make thir-eval-pytest` (xdist); `make thir-parity`
is the historical alias. The evaluator block compares `run --engine=thir` with `--interpret`; the
refusal block is classified by `build --emit=thir` (exit 65 = the case cannot become THIR), but
because `run --engine=thir` is gradual (ADR-0169) execution compares with `--interpret` — a real
refusal still exits 65 there. Lowerable cases are `deferred` against `--interpret`. `LOX_REQUIRE_LLVM=1` turns a missing
toolchain into failure; rust cases are `skip` without cargo. `tools/thir_eval_parity.py` is a shim.

The soak ledger is `tests/thir_eval/soak.json` (schema/`soak_days` validated by
`tests/test_thir_eval_soak.py`). `make thir-eval-smoke` runs one case per level + one refusal +
one deferred (the PR job); `make thir-eval-status` prints `soak_days`/`fuzz_seconds` for the
continuous G2 and reads the ledger from the `soak` worktree (`SOAK_LEDGER`/`SOAK_WORKTREE`
override), printing which ledger it read. The daily full run is `tools/soak_daily.sh` (`make soak-daily`), driven by the
user timer (`make soak-install`) while `.github/workflows/thir-eval-soak.yml` is not on the
default branch; the workflow takes over once it reaches `main`. Both append to the `soak` branch
(the ledger is merged weekly/manual). `make thir-eval-fuzz FUZZ_SECONDS=N` is the manual
campaign; a 24 h block is no longer a gate. The campaign bounds the in-process oracle with a
signal timeout (a hang becomes `skip`) and warms the evaluator once; the oracle and the engine
both see an empty binary stdin (`run_cli` wraps `BytesIO`; the subprocess runs with `DEVNULL`),
so a mutated program that reads stdin compares deterministically; `--timeout` is the per-case
bound; a case that times out is re-run at `max(4x, 30 s)` before it becomes a
finding (contention is not a divergence; a surviving hang is `internal` and is not minimized).
The seed defaults to the clock (`--seed` pins it), bases carrying `# requires:` stay out of
the fuzz (they pay the native build), and minimization has a wall-clock budget
(`--minimize-seconds`, default 20 s; 0 = none). `--mutator ast` (or `both`) switches to
`tests/thir_eval_ast_mutator.py`: AST-guided edits at token spans (`not (C)`, unwrap `try`,
`raise <binding>` in a handler, `is`/`as` swap, handler-type swap, member rename, statement
duplication, type-annotation widening), aimed at the error path; it composes 1..`--ast-depth`
edits (default 2) and retries other kinds when one has no target. `--replay DIR` runs the
existing `.lx` artifacts through the harness without mutating (a regression sweep) and
records `mutator: "replay"`. Each finding carries a `signature` and the entry a `roots` count,
so 7 cases of one bug report as 1 root. `text` is the default and the ledger records the
`mutator`.
`--engine native|thir` escolhe o motor candidato no fuzz e no harness (`native` = `run` default);
no nativo, `PENDING` fica fora das bases e uma lacuna declarada vira `gap` contado, não achado.
`--status` funciona com `--jobs > 1`: cada shard escreve `status-<shard>.json` e o pai agrega
`status.json`. `make fuzz`/`make fuzz-watch` são o lançador `tools/fuzz.py` (defaults + TUI).
`--jobs N` roda N shards em processos separados (o oráculo in-process segura
o GIL), com warm-up único, ledger agregado (`jobs` e `timeout` na entrada), dedupe dos achados
por sha e progresso por shard e na minimização; `tools/fuzz_shards.sh`
(`make thir-eval-fuzz-shards FUZZ_SHARDS=N`) faz o mesmo por shell. Payload robustness lives
in `tests/test_thir_eval_payload.py`.

## F4 compiler harness (S2-S8c)

`tests/c_backend_harness.py` is the canonical harness of the Loxia compiler (ADR-0171 §8):
it classifies the whole corpus (identical / refusal / front-end), compiles every emitted
`.c` with the strict flags, UBSan and `-O0`/`-O2`, and compares the three channels with the
tree-walk. `classify()` carries the strict warning flags on the `-O0` compile (no separate
`-fsyntax-only` pass; gcc's codegen-only `-Wclobbered` is disabled to match that gate) and
`Toolchain` shares its runtime objects in a content-addressed
cache across workers/runs under the `LOX_BUILD_CACHE` base; `Toolchain.strict()` still
uses `-fsyntax-only` for C0/bootstrap. `cases_identical` counts emitted + front-end; `cases_emitted` is the emitter
coverage, and the digest manifest covers every emitted case (including accepted `PENDING`).
Front-end cases (`COMPILE_ERRORS`/`NEGATIVE`) are decided by the strict check, not by the
tree exit: `build` is gradual (ADR-0031), so a lowerable `<error>` node can reach the
emitter and be refused with `E4001`; that is still `front_end`, never a declared refusal.
Only a clean-check `E4001` counts as a coverage gap (#485). `tests/test_c_backend_harness.py` is the pytest wrapper, marked `c_harness` and
excluded from `make check`/`make test` by addopts. `make c-harness` (xdist) runs only the
compiler-dependent part on the minimum gcc/clang matrix (latest on push to `dev`/`main`);
the two `c_ledger` tests (whole-corpus measurement + digest manifest) do not depend on the
compiler and run once in the `c-ledger` CI job on push to `dev`/`main`, never on a PR.
`classify()` captures the digest in the same emission the measurement already does,
so the ledger does not re-emit the corpus. The digest manifest is
`tests/c_backend/manifest.json` and the measured ledger entry is written by
`make c-measure`, never by hand.
`tests/test_c_backend_structure.py` guards the composition: the compiler is split by
domain, the only import cycle is the declared `CYCLE` (functions, never types), the pure
helpers form a DAG outside it, and `emit.lx`/each `emit_*` have a line budget. A new module
goes into `MODULES`; a new cycle needs a composition reason and a `CYCLE` update.

**S8 bootstrap:** `tools/c_bootstrap.py` builds the canonical THIR v2 of the compiler
(compact payload, relative `source_path`), compiles **stage0** through the Python backend
with the bootstrap-only heap cap, runs stage0 to emit **C0**, validates C0 with gcc/clang
strict flags, UBSan and `-O0`/`-O2`, links **stage1** with the same runtime/heap (content
cache `stage=stage1`, C0 digest), and links **stage2** from the C1 emitted by stage1 under
its own `stage=stage2` key (C1 digest, payload/sources, heap, flags, toolchain/`cc`,
runtime units, harness identity and regex identity). stage1 and stage2 each emit the C0
digest twice and never share a cache entry; the product default stays 512 MiB while the
bootstrap uses 1 GiB (2026-12-18 measurement: 512 MiB OOM in the JSON parse, 578 MiB the
smallest successful cap). C0 strict validation requires both gcc and clang.
`run_equivalence` checks the frozen corpus and the refusal/error block on the three
compiler channels: 144 front-end cases are `front_end` (135 rejected by the strict front end
with no payload; 9 lowerable `COMPILE_ERRORS` reach the emitter and refuse `E4001`, never
counted as declared refusals), 331 emitted/refusal cases (340 payloads with those 9) = 324
emitted C digests (equal to `tests/c_backend/manifest.json`) + the 7 declared refusals
(`DECLARED_REFUSALS`, with owners in the blocked table), and a fixed 10-case `E4001`/
`E4002` protocol block (the `--diagnostics short` variants pass the flag to the compiler).
For every emitted case it compiles and runs the stage1 and stage2 C binaries against the
tree-walk on stdout/stderr/exit (648 binaries, I1). The deterministic summary has
counts/digests only; `--measure` adds RSS/time as evidence.
`tests/c_bootstrap_harness.py` holds the reusable result checks and
`tests/test_c_bootstrap.py` is the pytest wrapper (marker `c_bootstrap`, **serial** because
the session fixture runs bootstrap + equivalence once). `make c-bootstrap` is the local
target; the marker is excluded from `make check`/`make test` and from the CI unit matrix.
RSS/time are evidence (`--measure`) only and never part of the tool's deterministic summary.
S8c (#631) records the closing docs/evidence for #626 and hands the final G3/G5 status to
S9; the state and hand-off live in [`../docs/tech/f4-emissor.md`](../docs/tech/f4-emissor.md).

The **S7e contracts** run against the C path in the same harness: the native backend's
five heap/GC tests (with the test-only `runtime_flags(heap_bytes=...)` hook and the
`heap_bytes`-keyed runtime cache; product `--max-heap` plumbing stays in #488), the nine
`stack_*` cases (`R1015` site/trace, catch and counter restore after `longjmp`), an `-O2`
rooting edge where live objects/closures survive `io.readUtf8(0)`/`time.sleep(0)` under GC
pressure (the conservative Boehm scan suffices; no `lox_keep` was added), and the
C-path determinism tests in `tests/test_determinism.py` (C emission across
`PYTHONHASHSEED`, cwd independence, fixed `<native module NAME>`/`<native fn>` displays
without addresses). The canonical refusal fixture is the local generic class
(`local_generic_class.lx`/#636), not a native-module member as a value; the user-iterable
`for-in` emits since #462.

**Local F4 loop (do not duplicate the corpus pass):** run `make c-check` (ledger schema +
monotonicity + manifest, ~1 s, no compiler) on every PR, and `make c-harness` (gcc and
clang) when the emitter/ABI changed. `make c-measure SLICE=<slice>` is a **once-per-slice**
deliverable at the final code commit; `make c-ledger` is CI-only on push to `dev`/`main`
(`ALLOW_C_LEDGER=1` for a release/milestone). Docs/test-only commits after the measurement
do not justify another run: the ledger records the code commit and the prose lives in
`docs/tech/f4-emissor.md`/ADR.

`tests/c_backend/constructs.lx` is the fixture of the
31 S2+S3+S4a+S4b+S5a+S5c+S5d+S6 constructs (S4c adds no marker; S5a adds `classes`; S5b adds
inheritance/`super`/local-class sub-cases without a new marker; S5c adds `enums`; S5d adds
`interfaces`; S5e adds generic classes, S5f the typed slot that starts `nil`/global
redeclaration, S5g the union of nominal instances, S6a the entry `main -> Result`, S6b
the synthetic `Exception`/`RuntimeError` and S6c `try`/`raise`/`finally` (inline cleanup
and `volatile`), and S6d adds the `exceptions`/`entry` markers that close the registry at
31/31), not a golden case.

## Backend tests

```bash
make test-backend               # backend without the slow Rust cases; xdist, ~12 s
make test-backend TEST_JOBS=0   # backend serial, to debug one case
make test-backend-all           # backend including slow (the Rust crate; ~30 s cold)
make smoke-backend              # one case per level, real-process path (~5 s)
uv run pytest -m backend -q     # every backend case; needs libgc
make test                       # everything, includes backend (xdist)
make test-serial                # everything serial, to investigate a failure
```

Cases that use the Rust regex engine carry `@pytest.mark.slow` (manifest `# requires:
rust`, `test_regex_*`, the `std_regex/limits` golden). The local loop excludes them; the
gate (`make check`), CI (`LOX_REQUIRE_LLVM=1`) and `make test-backend-all` run everything —
a new slow case without the marker, or a gate that filters `slow`, fails the suite.

The differential path runs the **oracle and the build in the pytest process**
(`tests/inprocess.py::run_cli`, the same three-channel contract as the golden suite); the
compiled binary is still executed in a subprocess (ADR-0133). Use `_interpret_process`/
`_build_process` when the test's object is the process (`std.proc`, real stdin) and
`_oracle` for programs that use the native regex engine — the `ctypes` binding is global
to the process, so handles from one program would leak into the next. The smoke
(`-m smoke`) runs one case per level through the real process, and
`test_caminho_in_process_bate_com_subprocesso` polices the parity of the three channels.

The runtime is cached by a hash of sources/headers/compiler/flags; a backend failure is a
contract violation (I1/I4), not a flake. Do not mark it `xfail` to get green.

## Official suite

`tests/official/` is the book suite (chapters 10–13), adapted in `tests/test_official_suite.py`
(`fun`→`fn`, `//`→`#`, declared `this.x` fields, `class B < A`→`class B(A)`). It runs through
the CLI; a new documented `xfail` needs a reason in the test.
