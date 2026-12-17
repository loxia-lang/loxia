# ADRs — Architecture Decision Records

Record of the decisions that shape the language and the compiler. An ADR explains **why**
the choice was made, what it costs and what was discarded — things the diff does not tell.

## When to create an ADR

Create one when the decision:

- changes syntax, semantics or observable behavior;
- is hard to reverse (value representation, type model, backend, error format);
- has relevant trade-offs (immutability by default, `Int` vs `Float`, `|>` vs UFCS);
- establishes process/architecture that everyone must follow.

Do **not** create one for a bug fix, an internal refactor with no external consequence or a
TODO item.

## Flow

1. Discuss in [Discussions › Ideas](https://github.com/loxia-lang/loxia/discussions/categories/ideas)
   or in an issue labeled `decision`; pending type questions stay in
   [`../../TIPOS.md`](../../TIPOS.md).
2. Decide, with a test case that demonstrates the behavior.
3. Create `NNNN-slug.md` from the [template](template.md), with status `accepted`.
4. Update [`../spec/`](../spec/) to reflect what the code does.
5. Add it to the index below.

## Rules

- **An accepted ADR is immutable.** Changed your mind? Create a new ADR and mark the old one
  as `superseded by ADR-XXXX`.
- Sequential 4-digit numbering; never reuse a number.
- Language: existing ADRs are written in Portuguese (they are not being translated now);
  code identifiers stay in English.
- Every ADR lists **negative** consequences or costs. A decision with no cost is suspect.
- Open discussion is **not** an ADR — it lives in Discussions › Ideas or in a `decision`
  issue. A deferred language/runtime decision is recorded in
  [ADR-0107](0107-adiados-e-nao-objetivos.md); a deferred process/release decision gets its
  own ADR and is cross-referenced there.

## Status

| Status | Meaning |
| --- | --- |
| `proposed` | under discussion; may still change |
| `accepted` | decided and (where applicable) implemented |
| `rejected` | discarded; the reason why is recorded |
| `superseded by ADR-XXXX` | replaced by another ADR |
| `deprecated` | still valid, but should not be used in new code |

## Index

| # | Decision | Status | Date |
| --- | --- | --- | --- |
| [0001](0001-registrar-decisoes-em-adrs.md) | Recording decisions in ADRs | accepted | 2026-11-11 |
| [0002](0002-tree-walk-como-oraculo.md) | The tree-walk is the executable specification | accepted | 2026-11-11 |
| [0003](0003-diagnosticos-por-execucao.md) | Per-run diagnostics, with no global state | accepted | 2026-11-11 |
| [0004](0004-identidade-dos-nos-de-ast.md) | AST nodes have identity | accepted | 2026-11-11 |
| [0005](0005-val-var-imutabilidade.md) | `val`/`var` and binding immutability | accepted | 2026-11-11 |
| [0006](0006-int-float-separados.md) | `Int` (i64) and `Float` (f64) separate | accepted | 2026-11-11 |
| [0007](0007-ranges-e-iteracao.md) | Ranges and iteration with a built-in protocol | accepted | 2026-11-11 |
| [0008](0008-heranca-class-parens.md) | Inheritance with `class Dog(Animal)` and an `init` constructor | accepted | 2026-11-11 |
| [0009](0009-defaults-e-campos.md) | Default parameters and declared fields | accepted | 2026-11-11 |
| [0010](0010-tipagem-estatica.md) | Gradual static typing with `--check` | accepted | 2026-11-11 |
| [0011](0011-fn-elif-ponto-e-virgula.md) | `fn`, `elif` and optional `;` | accepted | 2026-11-11 |
| [0012](0012-comentarios-divisao-potencia-bits.md) | Comments, `//`, `**` and bits | accepted | 2026-11-11 |
| [0013](0013-ternario-nil-aware-escapes.md) | Ternary, `??`, `?.` and escapes | accepted | 2026-11-11 |
| [0014](0014-identidade-e-invariantes.md) | Identity: three invariants and an admission gate | accepted | 2026-11-11 |
| [0015](0015-listas-tipadas.md) | Typed `List[T]` lists, mutable and invariant | accepted | 2026-11-11 |
| [0016](0016-api-stdlib-hibrida.md) | Stdlib API: hybrid model, minimal prelude and reserved builtins | accepted | 2026-11-11 |
| [0017](0017-mapas-hash.md) | `Map[K, V]` maps, `{ k: v }` literal and explicit missing key | accepted | 2026-11-11 |
| [0018](0018-narrowing.md) | Flow narrowing for `T?` | accepted | 2026-11-11 |
| [0019](0019-interpolacao.md) | `"${expr}"` interpolation | accepted | 2026-11-11 |
| [0020](0020-assinaturas-explicitas.md) | Explicit signatures and functions declared later | accepted | 2026-11-12 |
| [0021](0021-tipos-de-funcao.md) | Function types in annotations | accepted | 2026-11-12 |
| [0022](0022-lambdas.md) | Lambdas with `fn(x) => ...` and contextual typing | accepted | 2026-11-12 |
| [0023](0023-soundness-do-checker.md) | Checker soundness: return, fields and override | accepted | 2026-11-12 |
| [0024](0024-mutacao-monomorfica.md) | Monomorphic mutation and `var x = nil` | accepted | 2026-11-12 |
| [0025](0025-is-e-narrowing.md) | `is T` and union narrowing | accepted | 2026-11-12 |
| [0026](0026-freeze-1.0.md) | 1.0 freeze: errors, determinism, UTF-8 and scope | accepted | 2026-11-12 |
| [0027](0027-generics-t3b.md) | Generics T3b: functions, monomorphization and inference | accepted | 2026-11-12 |
| [0028](0028-overflow-debug.md) | Checked overflow in `--debug` mode | accepted | 2026-11-12 |
| [0029](0029-conversoes-math.md) | Conversions (`as`, parse) and deterministic `math.*` | accepted | 2026-11-12 |
| [0030](0030-tuplas.md) | Tuples: chosen syntax, post-1.0 implementation | accepted (post-1.0) | 2026-11-12 |
| [0031](0031-backend-nativo.md) | Native backend: value contract, runtime and corpus | accepted (L0–L4; L5–L7 pending) | 2026-11-12 |
| [0032](0032-narrowing-campos-indices.md) | Narrowing of fields and literal indices | accepted | 2026-11-12 |
| [0033](0033-inferencia-t3c-t4.md) | T3c/T4 inference | accepted (T4; T3c reverted in ADR-0034) | 2026-11-12 |
| [0034](0034-t3c-revertido.md) | T3c reverted: the implicit parameter is out | accepted | 2026-11-12 |
| [0035](0035-strings-texto.md) | Strings as text: code points and order | accepted | 2026-11-12 |
| [0036](0036-tuplas-implementacao.md) | Tuples: implementation in the interpreter and checker | accepted | 2026-11-12 |
| [0037](0037-async-direcao.md) | Async: colored, deterministic and post-M7 | accepted (direction; keywords reserved) | 2026-11-12 |
| [0038](0038-traits-nominais.md) | Interfaces (formerly traits), nominal, with default methods | superseded by ADR-0080 (naming) and ADR-0081 (constraints) | 2026-11-12 |
| [0039](0039-decisoes-tipos-pendentes.md) | Pending type decisions | accepted | 2026-11-12 |
| [0040](0040-generics-classes-desenho.md) | Generic classes (T6a): design | accepted (MVP; follow-ups deferred) | 2026-11-12 |
| [0041](0041-enums-match.md) | Generic enums, exhaustive `match` and `Result` | accepted (MVP; backend L6) | 2026-11-13 |
| [0042](0042-excecoes.md) | Exceptions: `try`/`except`/`finally`/`raise` | accepted (tree-walk; backend L6) | 2026-11-13 |
| [0043](0043-layout-l5-classes.md) | L5 layout: classes, fields, vtable and `init` | accepted (design; backend L5 pending) | 2026-11-13 |
| [0044](0044-identidade-classe.md) | Class identity at runtime (`is`/`as`/`except`) | accepted (tree-walk; backend L5 pending) | 2026-11-13 |
| [0045](0045-narrowing-representacao.md) | Narrowing and representation types | accepted (checker/tree-walk; backend L5 pending) | 2026-11-13 |
| [0046](0046-closures-celulas-l4.md) | L4: closures, cells and function values | accepted (backend L4 implemented) | 2026-11-13 |
| [0047](0047-optionais-escalares-l2-5.md) | L2.5: scalar optionals, contextual `nil` and safe unwrap | accepted (backend L2.5 implemented) | 2026-11-13 |
| [0048](0048-abi-classes-l5.md) | L5: method ABI, class descriptor and instance | accepted (L5a/L5b/L5c implemented) | 2026-11-13 |
| [0049](0049-any-boxeado-spike-l6.md) | L6: boxed `Any` as a union spike | accepted (spike; not full `Any`) | 2026-11-13 |
| [0050](0050-monomorfizacao-t7.md) | T7: monomorphization of generic functions and classes | accepted (T7a/b/c; containers in L6) | 2026-11-13 |
| [0051](0051-l6-range-for-in-escalares.md) | L6a: Range, `for-in` and scalar operations | accepted (containers/tuples/Any/enums/exceptions pending) | 2026-11-13 |
| [0052](0052-l6-listas.md) | L6b: boxed lists in the runtime | accepted (Map/tuples/Any/enums/exceptions pending) | 2026-11-13 |
| [0053](0053-l6-mapas.md) | L6c: boxed maps in the runtime | accepted (tuples/Any/enums/exceptions pending) | 2026-11-13 |
| [0054](0054-l6-tuplas.md) | L6d: boxed tuples | accepted (Any/is/as/tuple for-in pending) | 2026-11-13 |
| [0055](0055-l6-any-casts.md) | L6e: `Any` with unbox, `is`/`as`, equality and tuple `for-in` | accepted (first slice) | 2026-11-13 |
| [0056](0056-l6-math-parse.md) | L6f: `math.*` and `Int.parse`/`Float.parse` | accepted | 2026-11-13 |
| [0057](0057-l6-defaults-as-value.md) | L6g: function with defaults as a value | accepted | 2026-11-13 |
| [0058](0058-l6-loop-capture-uninit.md) | L6h: per-iteration capture, nil variable and `Any` tuple index | accepted | 2026-11-13 |
| [0059](0059-i4-check-limpo-compila.md) | I4: a clean check compiles; promotion only in arithmetic | accepted | 2026-11-13 |
| [0060](0060-orcamento-de-memoria.md) | Memory budget (64 MiB arena) in the contract | superseded by [0074](0074-gc-boehm-e-contrato-de-memoria.md) | 2026-11-13 |
| [0061](0061-l6-enums-match.md) | L6i: enums, `Result` and `match` | accepted | 2026-11-13 |
| [0062](0062-l6-excecoes-unwinding.md) | L6j: exceptions, unwinding ABI and cleanup | accepted | 2026-11-13 |
| [0063](0063-orcamento-monomorfizacao.md) | Monomorphization budget and generic value | accepted (implemented) | 2026-11-13 |
| [0064](0064-orcamento-do-corpus.md) | Corpus ceiling: 5% for `PENDING` and the I1 promise | accepted | 2026-11-13 |
| [0065](0065-hir-lite-controle.md) | HIR-lite: scope, trigger and not doing full HIR | accepted | 2026-11-13 |
| [0066](0066-orcamento-e-gate-sintatico.md) | Syntax budget and gate: ceilings, non-goals and human approval | accepted | 2026-11-13 |
| [0067](0067-desambiguacao-sintatica.md) | Disambiguation: `//`, brackets, `fn` in methods, union in `is`, map | accepted | 2026-11-13 |
| [0068](0068-not-substitui-bang.md) | `not` replaces `!` as negation (one spelling, same precedence) | accepted | 2026-11-13 |
| [0069](0069-destructuring-aninhado.md) | Recursive nested destructuring in `val`/`var` | accepted | 2026-11-13 |
| [0070](0070-strings-multilinha-e-raw.md) | Canonical `"""` for multiline and raw `r"..."`/`r"""..."""` | accepted | 2026-11-13 |
| [0071](0071-primitivas-de-runtime.md) | Runtime primitives: native boundary, single table and linear complexity | accepted (plan; implementation pending) | 2026-11-14 |
| [0072](0072-stdlib-batteries.md) | Stdlib: native kernel, library in Lox and batteries policy | accepted (plan; implementation pending) | 2026-11-14 |
| [0073](0073-imports-modulos.md) | Imports, file modules, private `_` and desugaring | accepted (implemented) | 2026-11-14 |
| [0074](0074-gc-boehm-e-contrato-de-memoria.md) | Boehm GC and memory contract (hard cap updated to 512 MiB by ADR-0087) | accepted (implemented) | 2026-11-14 |
| [0075](0075-diagnosticos-estruturados.md) | Structured diagnostics: model, stable codes, `human`/`short`/`json` and determinism | accepted (implemented) | 2026-11-14 |
| [0076](0076-std-lists-sort.md) | `std.lists.sort`: three-way comparator, stable, new list | accepted (implemented) | 2026-11-14 |
| [0077](0077-limite-de-pilha.md) | Call depth limit (10,000) and `Stack overflow.` | accepted (implemented) | 2026-11-15 |
| [0078](0078-nome-loxia-extensao-lx.md) | Name **Loxia**, `.lx` extension and prelude without the brand (`RuntimeError`) | accepted (implemented) | 2026-11-15 |
| [0079](0079-stdlib-t2.md) | Stdlib T2: kernel 17, container fields, `str(Any)` and `Map` key validation in C | accepted (implemented) | 2026-11-15 |
| [0080](0080-interfaces-nominais-implementacao.md) | Nominal interfaces: syntax, checking, defaults, types and ABI | accepted (implemented) | 2026-11-15 |
| [0081](0081-constraints-generics.md) | Constraints on generic functions: `T: Ord + Num + Interface` | accepted (implemented) | 2026-11-15 |
| [0082](0082-iterador-de-usuario.md) | User iterator in `for-in`: `iter()` + `next() -> T?` | accepted (implemented) | 2026-11-15 |
| [0083](0083-variadicos.md) | Variadics `...args` and final spread `f(...xs)` | accepted (implemented) | 2026-11-15 |
| [0084](0084-type-alias.md) | Transparent, non-generic `type` alias | accepted (implemented) | 2026-11-15 |
| [0085](0085-print-como-funcao.md) | `print` as a builtin function (`Any -> Nil`); statement removed | accepted (implemented) | 2026-11-15 |
| [0086](0086-narrowing-captura-e-merge.md) | Narrowing: invalidation of captured `var` and flow merge | accepted (implemented) | 2026-11-15 |
| [0087](0087-heap-cap-e-self-hosting.md) | Heap: 512 MiB default and build-time `--max-heap` | accepted (implemented) | 2026-11-15 |
| [0088](0088-distribuicao-e-raizes-de-modulo.md) | Distribution: `loxia` command, embedded stdlib and declared module roots | accepted (implemented) | 2026-11-15 |
| [0089](0089-stack-trace-de-runtime.md) | Runtime stack trace: frames, call site and R1015 position | accepted (implemented) | 2026-11-15 |
| [0090](0090-lsp-escopo-e-hospedagem.md) | LSP: Python in the repo, JSON-RPC, diagnostics and phases | accepted (partial implementation) | 2026-11-16 |
| [0091](0091-doc-comments-e-geracao-de-docs.md) | Documentation: `///` doc comments, Markdown and generation | accepted (partial implementation) | 2026-11-16 |
| [0092](0092-estilo-e-formatter.md) | Style and formatter: names, profile and dogfooding in Lox | accepted (partial implementation) | 2026-11-16 |
| [0093](0093-cli-agent-friendly-e-reparo.md) | Agent-friendly CLI: subcommands, JSONL/watch, timeout, warnings and repair | accepted (partial implementation) | 2026-11-16 |
| [0094](0094-kernel-io-flush-e-read-utf8.md) | Kernel: `io.flush`, `io.readUtf8` and flush per write on stdio | accepted (implemented) | 2026-11-16 |
| [0095](0095-processos-streams-poll.md) | Processes, streams and `poll` in the kernel (`std.proc`) | accepted (implemented) | 2026-11-16 |
| [0096](0096-testes-biblioteca-e-runner.md) | Tests: `std.test` (library) and `loxia test` (runner) | accepted (implemented) | 2026-11-16 |
| [0097](0097-ranges-inclusivos.md) | Inclusive ranges (`..=`) | accepted (implemented) | 2026-11-16 |
| [0098](0098-property-based-testing.md) | Property-based testing (`std.property`) | accepted (implemented) | 2026-11-16 |
| [0099](0099-notas-de-proveniencia.md) | Provenance notes in type errors | accepted (implemented) | 2026-11-16 |
| [0100](0100-dependencias-path.md) | `path` dependencies and resolution by package name | accepted (implemented) | 2026-11-16 |
| [0101](0101-licenca-dual-e-politica-de-contribuicao.md) | Dual MIT/Apache-2.0 license and contribution policy (DCO) | accepted (partial implementation) | 2026-11-17 |
| [0102](0102-ingles-na-vitrine-e-docs-pt-br.md) | English in the public showcase; internal docs in pt-BR until the translation | accepted (first stage) | 2026-11-17 |
| [0103](0103-site-de-documentacao-e-versionamento.md) | Documentation site: Starlight, staging and reference version | accepted (implemented; deploy on the flip) | 2026-11-17 |
| [0104](0104-lock-e-frozen.md) | Package lock: tree hash, `--frozen`, local cache and `C0002` | accepted (implemented) | 2026-11-17 |
| [0105](0105-dependencias-git.md) | Git dependencies: pinned `rev`, bare mirror, clean checkout and offline fetch | accepted (implemented) | 2026-11-17 |
| [0106](0106-scaffolding-new-init.md) | Scaffolding: `loxia new`/`init`, minimal template, git and name rules | accepted (implemented) | 2026-11-17 |
| [0107](0107-adiados-e-nao-objetivos.md) | Deferred and non-goals: consolidated reopen triggers | accepted (consolidation) | 2026-11-18 |
| [0108](0108-contratos-como-biblioteca.md) | Contracts as a library: `std.contracts`, no syntax yet | accepted (library implemented; adoption pending) | 2026-11-18 |
| [0109](0109-editor-repo-e-assets.md) | Editor client in its own repo; generated grammar as a release asset | accepted (implemented; publishing pending accounts) | 2026-11-18 |
| [0110](0110-help-do-cli-e-modulos.md) | CLI help per command; CLI split into args/commands/engine | accepted (implemented) | 2026-11-19 |
| [0111](0111-indice-de-documentacao.md) | Deterministic documentation index for agents, site and MCP | accepted (implemented) | 2026-11-19 |
| [0112](0112-mcp-servidor-stdio.md) | MCP server over the CLI: modern-only stdio, sandbox profile, zero-dep | accepted (implemented) | 2026-11-19 |
| [0113](0113-protocolo-stdio-jsonrpc-framing-documents.md) | Stdio protocol as three modules: JSON-RPC envelopes, `Content-Length` framing and document store | accepted (implemented) | 2026-11-19 |
| [0114](0114-ast-recuperada-para-tooling.md) | Recovered AST for tooling: strict CLI, parser prefix for the LSP | accepted (implemented) | 2026-11-19 |
| [0115](0115-corpus-de-conformidade-adiado.md) | Conformance corpus artifact: deferred until a published `lox-core` spec exists | accepted (deferred) | 2026-11-19 |
| [0116](0116-benchmarks-publicos-adiados.md) | Public benchmarks: deferred until a reproducible protocol and a performance-led release exist | accepted (deferred) | 2026-11-19 |
| [0117](0117-ast-manual-e-cobertura-de-visitantes.md) | AST stays manual: visitor coverage enforced by protocols and a hierarchy guard | accepted (implemented) | 2026-11-19 |
| [0118](0118-toml-na-toolchain-e-edicao-de-manifest.md) | TOML: data model in the language (spike first), comment-preserving editing in the tool | accepted (implemented) | 2026-11-19 |
| [0119](0119-fs-open-handles-e-erro-de-host.md) | File handles plus one `Result` pattern for host failures across the stdlib | accepted (implementation partial) | 2026-11-19 |
| [0120](0120-localizacao-de-falha-em-excecoes.md) | Caught exceptions expose `e.site` (`file:line:column`) for test failure location | accepted (implemented) | 2026-11-19 |
| [0121](0121-matriz-de-cobertura-de-features.md) | Curated feature → golden/differential matrix, snapshot and generated coverage page | accepted (implemented) | 2026-11-19 |
| [0122](0122-contrato-de-data-e-instante.md) | Time is milliseconds; civil date is an `(Int, Int, Int)` tuple; `timex` v2 validates, formats offsets and does calendar arithmetic | proposed | 2026-11-20 |
| [0123](0123-orcamento-do-kernel-por-grupo.md) | Kernel budget per group with an executable test; `fs` mutation and vendored SHA-256 approved, table stays in Python | proposed | 2026-11-20 |
| [0124](0124-fmt-self-host-e-pacotes-por-repo.md) | Lox front-end and formatter as the first self-hosted consumer; tooling packages are born as org repos, `glob` is the pilot | proposed | 2026-11-20 |
| [0125](0125-bytes-tipo-binario.md) | `Bytes`: immutable binary value type, no new syntax, native-module buffer ABI | proposed | 2026-11-21 |
| [0126](0126-modulo-nativo-embutido-sqlite.md) | Bundled native modules, SQLite first: separate budget, conditional link, vendored amalgamation | proposed | 2026-11-21 |
| [0127](0127-pacotes-com-codigo-nativo.md) | Third-party native packages: contract recorded, implementation deferred with four triggers | proposed | 2026-11-21 |
| [0128](0128-contrato-de-motores.md) | Three engine layers (core/ambient/native-only) with an explicit interpreter refusal instead of silent divergence | proposed | 2026-11-21 |
| [0129](0129-oraculo-do-front-end.md) | Front-end oracle: per-file AST, versioned JSON with spans, and a frozen AST/formatter/diagnostics snapshot | accepted (implemented) | 2026-11-21 |
| [0130](0130-regex-pcre2-embutido.md) | Regex: vendored PCRE2, one engine behind `run` (ctypes) and `--emit=exe`, `bundled/regex` | superseded by ADR-0131 | 2026-11-22 |
| [0131](0131-regex-motor-rust-dois-modos.md) | Regex: Rust engine (`regex` linear by default, `fancy-regex` opt-in), own C ABI, two-stage distribution | accepted (implemented in #119) | 2026-11-22 |
| [0132](0132-nos-de-erro-na-arvore-recuperada.md) | Recovered AST: inert `ErrorStmt`/`ErrorExpr`, line-aware recovery, `--allow-errors` opt-in | accepted (implemented) | 2026-11-22 |
| [0134](0134-trivia-side-table.md) | Trivia as a scanner side table: exact comments/whitespace, normalized round-trip, deterministic attachment | accepted (implemented) | 2026-11-22 |
| [0133](0133-suite-rapida-in-process-e-xdist.md) | Fast suite: CLI in-process for case tests, xdist in the local loop, real processes where they matter | accepted (implemented) | 2026-11-22 |
| [0135](0135-politica-de-erro.md) | Error policy: defect (`RuntimeError`), expected failure (`Result`), user flow (`raise`); one channel per signature, `OrRaise` shell, stdlib allowlist, `Err` at top = exit 70 | accepted (migration tracked) | 2026-11-23 |
| [0136](0136-formatter-2-doc-ir.md) | Formatter 2.0: Doc IR + item layer, width-aware wrapping, comment preservation, blank-line policy and the `format_source` contract | accepted (implemented) | 2026-11-23 |
| [0137](0137-mcp-format.md) | MCP `loxia_format`: formatted text + `TextEdit[]`, source/path read-only, range by expanded hunks, check/diff | accepted (implemented) | 2026-11-23 |
| [0138](0138-remocao-for-c-style.md) | Remove C-style `for (;;)`; keep `for-in`/`while`, targeted migration diagnostic | accepted (breaking; target 2.0) | 2026-11-23 |
| [0139](0139-break-continue.md) | `break`/`continue` without labels: innermost loop, `finally` cleanup, function boundary; keyword budget 27→29 | accepted (implemented) | 2026-11-23 |
| [0140](0140-match-literais.md) | Literal `match` patterns: Int/String/Bool/nil, `_` required outside enums; no Float, guards or structural match | accepted (implemented) | 2026-11-23 |
| [0141](0141-soundness-de-fluxo-do-checker.md) | Checker flow soundness: `break`/`continue` terminate post-loop refinement, `match` forks/joins per arm, jump-aware merges and a flow-policy gate; precision stays with alias/effects/CFG deferred | accepted (implemented; split `TypeOps`/`DeclTable` included) | 2026-11-24 |
| [0142](0142-check-por-fases.md) | `--check` in phases: gradual mode plus checking in `loxia test`/CI, blocking `run` later; type errors stop being optional | accepted (phases 1–3 implemented; no escape) | 2026-11-24 |
| [0143](0143-lsp-didchange-coalescing-e-reuso.md) | LSP `didChange`: coalesce changes with a lazy flush, reuse unchanged module parses by content and build the `SymbolIndex` lazily; diagnostics stay full-file and only the latest version is published | accepted (implemented, #191) | 2026-11-25 |
| [0144](0144-any-dinamico-exige-estreitamento.md) | Dynamic access on `Any` (member get/set, call, index) requires narrowing (`is`/`as`, `E3025`); the backend honors the checker's flow type by unboxing at the use; value operations stay dynamic | accepted (implemented) | 2026-11-25 |
| [0145](0145-campo-any-slot-largo.md) | `Any` fields take two inline words (`{tag, payload}`) with an absolute `slot` next to the bitmap `index`; instance size comes from `word_count()` and the GC-scanned slab keeps the payload rooted | accepted (implemented) | 2026-11-25 |
| [0146](0146-is-as-interface.md) | `is I`/`as I`: runtime check against the descriptor's interface table (own + inherited, kind `J<id>`); a cast from a concrete class that does not implement the interface is a static error; no new tag or ABI; functions and class objects remain in issue #213 | accepted (implemented) | 2026-11-25 |
| [0147](0147-valores-de-funcao-assinatura-runtime.md) | Function values carry a static signature (`min/max` arity, variadic, param/return type trees); `is`/`as fn` compare the actual signature with the target by the checker's subtyping **plus ABI-compatible representations**; no new tag, nested function types supported, natives/class objects out | accepted (implemented) | 2026-11-25 |
| [0148](0148-ponto-de-entrada-main-result.md) | Opt-in entry point: the entry file's top-level `fn main` returning `Result[T, String]` (no params/generics) runs after top-level statements; `Ok` exits 0, `Err(msg)` prints `error[R1016]: msg` and exits 70; modules/REPL never have one, `main -> Nil` stays an ordinary function, near-miss signatures are `E3026` | accepted (implemented) | 2026-11-26 |
| [0149](0149-motores-primarios-thir-e-congelamento.md) | Primary engines: `run` compiles with a content-addressed cache (AOT) and the tree-walk becomes REPL/`--interpret`/oracle; THIR (typed, desugared tree) is the seam between the Python checker and the Loxia engines; a backend-internal control IR (blocks/phi/cleanup) honours ADR-0065; Python is frozen per module at parity+soak gates, the oracle migrates to spec+corpus+golden, and self-host has three levels (self-executing, self-hosted, reproducible) | accepted | 2026-11-26 |
| [0150](0150-objeto-de-classe-nao-e-valor-de-funcao.md) | A class object is a nominal value (callable through its own type, comparable by `==`, printable) and **not** a function value: `ClassObjectTy` is not assignable to `FnTy` in any position, the diagnostic points to the lambda factory; `Type[C]`, `is`/`as fn` for class objects and dynamic construction are deferred (design recorded) because the binary has no tag to tell a class descriptor from a closure and no consumer needed it; class rebinding stays by ADR-0044 | accepted (implemented) | 2026-11-26 |
| [0151](0151-cache-de-analise-por-arquivo-no-lsp.md) | LSP workspace analysis: module tokens are attributed to the real path (`lox.module_files`), references cross the root while rename refuses to edit outside it, and the fingerprint includes external modules/manifest/lock; the cache has three content-addressed layers (workspace, file and module contribution shared across importers), one workspace at a budget of 2048 files / 512 modules / 200k module tokens, degrading to no retention above it | accepted (implemented, #195) | 2026-11-26 |
| [0152](0152-run-aot-aceitacao-flags-e-cache.md) | `run` AOT (F0 of ADR-0149): the AOT path uses the strict `build` check and refuses missing annotations with a `--interpret` hint (no silent fallback); the toolchain-unavailable refusal is `E4004` with an install hint; `--json`, `--json-lines`, `--error-format!=human`, `--sandbox`, `--stdin` and `--color=always` imply `--interpret`; the cache key is the loader closure + manifest/lock + build flags + a mtime/size toolchain fingerprint (with a memoized `cc` identity) and is pruned at a 1 GiB limit (`loxia cache prune`) | accepted (implemented, #244) | 2026-11-27 |
| [0153](0153-ir-de-controle-desenho.md) | Control IR (F1): a backend-internal block/phi/cleanup model, control-only and not serialized, with C1–C7 invariants plus C8 diagnostics, an explicit cleanup matrix and a builder/emitter boundary; the Python implementation is transient and will be reimplemented for the self-hosted compiler | accepted (implemented, #245) | 2026-11-27 |
| [0154](0154-fronteira-do-thir.md) | THIR boundary (F2, amends ADR-0149 §2): the THIR carries declarations, not layout — field offsets/bitmap/vtable and monomorphization are derived by each engine; bindings are `DeclId`-based with explicit captures and no `depth`, in canonical name order; v1 stays AST-faithful (no new desugaring) so the boundary migration can be gated byte-for-byte on the `.ll`, while desugaring moves to v2 with a behavioral gate | accepted | 2026-11-27 |
| [0155](0155-troca-de-coletor.md) | Collector swap (amends ADR-0074): three clauses keep a GC swap local to `runtime/core.c` — untyped allocation via `lox_alloc*`, nobody frees, every live reference reachable from globals + conservatively scanned stack slots + the cell/`env` graph; breaking any clause requires a new ADR plus root maps in the lowering, and `alloca` is explicitly outside the contract | accepted | 2026-11-27 |
| [0156](0156-sem-desugaring-no-thir.md) | No control desugaring in the THIR (amends ADR-0149 §2 and ADR-0154 §4, closing #287): `for-in`, `match`, `?:`, `??`, `?.` and interpolation stay explicit nodes/fields — desugaring would fix one lowering strategy for every engine and needs types/builtins the language does not have (iterator, variant test, language `stringify`); "THIR v2" becomes schema evolution only, and reopening requires a new ADR with a declared trigger (third engine, F4 evidence, or an unmanageable evaluator dispatch) | accepted | 2026-11-28 |
| [0157](0157-invocacao-e-distribuicao-do-thir-eval.md) | THIR eval invocation and distribution (#288, F3): no new command and no "loxvm" in the CLI — `loxia run --interpret` becomes THIR eval at G3 and `--engine=native\|thir\|tree` selects explicitly during the transition; the payload is compact `canonical` JSON in a temp file (stdin/stdout stay with the program); the evaluator ships as Loxia sources in the wheel and is compiled on demand with a content-addressed cache; without the toolchain the THIR path refuses (`E4004`, `--engine=tree` as the explicit fallback); the REPL is a declared exception until F5; G3 covers one-shot execution, not `run`'s default | accepted | 2026-11-28 |
| [0158](0158-json-sem-cap-de-aninhamento.md) | JSON reader without a nesting cap (amends ADR-0079): `std.json.parse`/`parseResult` use an explicit stack (iterative, no fixed cap, memory-bound) so the THIR payload (32 levels) and any valid JSON are readable; `stringify`/`pretty` stay recursive and are bounded by the call-depth contract (ADR-0077), with a declared trigger to make them iterative; the `nesting is too deep` error disappears and the change is a documented break | accepted | 2026-11-28 |
| [0159](0159-harness-de-paridade-e-soak-do-thir-eval.md) | G1/G2 harness for the THIR eval (#289, F3): the declared corpus (393) is split into an **evaluator** block (`LEVELS` + `PENDING`, 281) and a **refusal** block (`NEGATIVE` + `COMPILE_ERRORS`, 112: 101 refusals + 11 deferred), both required at 100%; the whole corpus reports per level from the first run (L0–L3 is only a smoke target); one process per case via `run --engine=thir`, no batch (measured trigger only); the harness is a Python CLI plus a pytest wrapper with categories pass/divergence/gap/internal/skip; the oracle is the live tree-walk until G4; G2 uses a versioned append-only ledger (`tests/thir_eval/soak.json`, one full run/day, N=28) and a 24 h source-mutation fuzz (seeded, minimized failures become goldens), with a separate THIR-robustness suite; CI runs a per-PR smoke and the full corpus on schedule/at the gate | accepted | 2026-11-28 |
| [0160](0160-escopo-e-janela-da-2-0-adiada-para-o-lts.md) | 2.0 scope and window (#292): the four-item table is stale — formatter 2.0, AST JSON v2, class object outside `fn`, C-style `for` removal and AOT `run` already shipped in 1.3.0; only #291 remains, accepted (ADR-0161), and enters **1.4** before the G1/G2 corpus/golden freeze. The 2.0 is **deferred to the LTS milestone** (scope decided then, in its own ADR); 1.x continues, no retroactive renumbering, and the frozen version at G4 is 1.4, not 2.0 | accepted | 2026-11-28 |
| [0161](0161-parenteses-opcionais-em-if-while.md) | Optional parentheses in `if`/`while` (#291): `if expr`/`while expr` (and `elif`) become canonical; `if (expr)` stays valid as a parenthesized expression; the parser parses the full expression (no `Expect '('`), empty condition is `Expect expression.`, and a same-line body starting with `(` gets a directed "parsed as a call" error; the formatter removes the outer group and redundant groups around primaries (`if (a) and b` → `if a and b`), preserves operator groups (`if (a or b) and c`), canonicalizes the `match` scrutinee, puts a non-block body on the next line, keeps the outer group when the condition has a comment, and does not change grouping outside conditions; the parser unwraps one outer group so `if (a)` keeps the old AST while THIR still drops `Grouping`; 109 tracked `.lx` files and the `.ll`/THIR/oracle snapshots are regenerated; enters 1.4 before the G1/G2 freeze, no warning period (the old grouping form remains valid; only the ambiguous same-line body is an exception) | accepted (implemented 2026-11-28) | 2026-11-28 |
| [0162](0162-reparos-de-e3016-wiring-e-geracao.md) | E3016 repairs (#281): a **SAFE** fix wires an existing `init` parameter (`this.<field> = <param>`) when the field was never assigned, the parameter is not reassigned/shadowed, the type is assignable, and the field is missing on the normal path with no `return` left missing; an **UNSAFE** fix generates the parameter (before optional ones; skipped when the `init` is variadic) or the whole `init` (only when the superclass has no explicit `init`), one field at a time; the `= <default>` fix stays unsafe and only when the annotation has a default. Multi-return and ambiguous bindings get no wiring fix; the generated block matches `loxia fmt`; `loxia fix` applies only the safe one and the LSP prefers it | accepted | 2026-11-28 |
| [0163](0163-orcamento-de-pilha-sitios-de-erro-e-g3.md) | THIR eval budgets and G3 contracts (#284): the evaluator is built with an **internal** `max_call_depth` (250,000 host frames) and enforces the language's 10,000 Lox calls with its own counter; a host `RuntimeError` at the top becomes `E4001` + `--engine=tree`, never a raw panic; an expression work-stack replaces this approach if a supported platform has < 32 MiB of usable stack, if a legal program inside the 10k contract exhausts the host budget, or if self-hosting runs the compiler inside the evaluator (full CEK only with its own ADR). Error sites stay in v1: a documented error→span table (`op/paren/name/bracket/method/superclass/decl` spans + `Decl.span`), policed by the differential; an ambiguous site becomes an additive v1 field with a golden case. At G3, `--sandbox`/`--stdin`/`--debug` are implemented by the evaluator and `--json`/`--json-lines`/non-human `--error-format`/`--color=always` are refused by flag, never rerouted. #291 already landed (`add6745`), so the frozen version at G4 is 1.4 | accepted | 2026-11-29 |
| [0164](0164-composicao-do-thir-eval.md) | THIR eval composition (#284): the single `main.lx` was the deliberate shape through S6 (an intra-file cosmetic split does not reduce coupling); after S6 the file was split into `errors`/`payload`/`values`/`state`/`eval`/`exec`/`call` with `EvalState` and **no `Any`-typed state parameter**. The split does **not** require `mod.Type` (#320): `from mod import T` already covers type positions, and the real blocker was the import cycle, solved by ADR-0165. Types stay outside the eval/exec/call cycle; `main.lx` is only the entry. Parity (281/281) was the guard; `tests/test_thir_eval_structure.py` keeps the boundary | accepted (amended 2026-11-30; implemented) | 2026-11-29 |
| [0172](0172-nomes-de-modulo-nativo-reservados.md) | Native module names are reserved at global scope (#403): `digest`, `process`, `term` and `regex_engine` joined `fs`/`io`/`os`/`time` in `BUILTIN_NAMES`; `val`/`var`/`fn`/`class` with one of those names is `E3014` (exit 65) in the tree, native and THIR engines, while locals/parameters may still shadow them. The backend-only alternative was rejected because it leaves the THIR divergent and duplicates the rule; the tree exit changes 70 → 65 under the ADR-0167 soundness exception, and existing corpus cases stay byte-identical | accepted (implemented, #403) | 2026-12-03 |
| [0173](0173-congelamento-do-backend-no-g3.md) | The Python backend (`loxia_core/backend/**`) freezes at F4's G3 as the reference emitter for language ≤ 1.4, under the ADR-0167 rule (regression fixes only, corpus byte-identical; `loxia/engine.py` may change only while the corpus stays identical). From G3 `loxia build`/`run` compile **every** 1.4 program with the Loxia compiler, so the corpus is parity **evidence** (393/393), never a whitelist, and an unsupported node is the explicit `E4001` — no fallback. `--emit=ll` survives as the inspection artifact served by the frozen Python until G5, deprecated from G3. The runtime C, the CLI/tooling, the THIR schema and the Loxia compiler do **not** freeze; the promise stays "language ≤ 1.4" | accepted (implementation in F4/G3) | 2026-12-04 |
| [0174](0174-atribuicao-definitiva-de-locais.md) | Definite assignment for locals (#512, CHK-P0.2): a read of a local before an assignment that dominates it on every path is `E3029` (`Variable 'x' is used before it is assigned.`, exit 65), instead of being typed and dying with `R1006` in the oracle. The dedicated pass intersects `if`/else, ternary, `match`, `and`/`or` and `try`; loop bodies may run zero times; `return`/`raise`/`break`/`continue` end the path; handlers and `finally` start from the pre-`try` state. A lambda/nested function checks its body with the capture state at the **creation point** and does not propagate assignments outward. Globals/top-level keep today's behavior until #512b; `E4001` for a typed read of the `Any` slot stays until the backend slice #411. The `T \| Nil` alternative was rejected (I2: don't rewrite the annotation) | accepted (implemented, #512) | 2026-12-11 |
| [0175](0175-atribuicao-definitiva-de-globais.md) | Definite assignment for typed globals (#512b, CHK-P0.2): `var g: T` without an initializer is unassigned at its declaration; a top-level read before an assignment that dominates it is `E3029`, and a read inside a function/method/lambda (or a field initializer) is `E3029` while an uninitialized declaration can still run — the pass intersects/defers like the locals slice and the global redeclaration reuses the binding. A global with an initializer, or `T?`/`Any`, is readable. The `fn` `nil`-sentinel is removed for typed globals: the explicit `T?` spelling keeps `nil` and requires narrowing, and the four global `ALLOWED` entries leave the soundness ratchet (only the five value-dependent ones stay). The backend `E4001` for the typed `Any` slot remains until #411 | accepted (implemented, #512) | 2026-12-11 |
| [0176](0176-interseccao-de-interfaces.md) | Interface intersection (#524, CHK-P1.5): `intersect_types` keeps returning `NEVER` for two incomparable nominals, so `x is A and x is B` does not refine `x` and member access fails with `E3001`; the internal intersection is deferred because the THIR `TGet` carries only `name` + `FnTy` and the lowering dispatches by the receiver's `ty` — erasing `A & B` to one member would use the wrong itab slot. The partial meet is documented and pinned by a limitation test; the post-freeze issue #567 decides between an internal `IntersectionTy` with THIR v2 dispatch and a surface annotation (syntax gate) | accepted (deferred, #567) | 2026-12-13 |
| [0178](0178-variance-readonly.md) | Collection variance (#521, CHK-P1.3): `List[T]`/`Map[K,V]` stay mutable and invariant; a post-freeze **`readonly` view** (`readonly List[T]`, `readonly Map[K,V]`) is covariant in the read position (T; V for maps, K stays invariant for `get`/`has`), has no mutation methods, and is erased to the underlying boxed container in the THIR/C — so no layout, ABI, monomorphization instance or budget changes. Declared `+T`/`-T` variance is not adopted (it requires validating every T position and the syntax gate). Approved; implementation in #572 | accepted (deferred, #572) | 2026-12-13 |
| [0177](0177-dominios-literais-internos.md) | Internal literal domains (#520, CHK-P1.2): `LiteralSetTy(base, values)` lives **only** in the checker's narrowing map, so `match` exhaustiveness can prove `Bool`/literal `Int`/`String`/`nil` arms — and `x == <literal>`/`x != <literal>` can narrow — without a surface literal type. `erase_literals` widens at every boundary (`_lookup`, `_publish`, `_narrowed_at`, `display`, `union`, `intersect_types`, `join_states`), the THIR serializer keeps refusing unknown `Ty`, and `INTERNAL_TY_NAMES` marks the checker-only class. A finite domain lists the missing values (`Non-exhaustive match; missing false.`); an unknown domain keeps `add a '_' arm.`. `Bool` literals keep the full `{true,false}` domain, `val` literals seed the domain and `var` does not; no syntax, no `E4xxx`, no backend/runtime change | accepted (implemented, #520) | 2026-12-13 |
| [0179](0179-view-de-cast-de-any.md) | Cast de `Any` para container mutável (#579, achado de #518): o cast explícito `Any as List[T]`/`Map[K,V]` cria uma view interna (`CastViewTy`) que vive só no mapa de narrowings; mutar o container por ela (`push`/`pop`/`remove`/`xs[i]=v`/`m[k]=v`) é `E3025`, e qualquer escrita/chamada que possa alcançá-la (resumo sintático conservador de efeitos) invalida a view, cuja leitura posterior também é `E3025` e exige novo `as`. Views do mesmo tipo do receptor sobrevivem à escrita tipada; a leitura continua aceita (`std_jsonrpc_data.lx`), e o `std/json.lx::_finish` usa `is` positivo. Sem runtime/backend/THIR, sem código novo; o irmão com `is`/view declarada segue no ADR-0170/#386 | accepted (implemented, #579) | 2026-12-14 |
| [0180](0180-resumos-de-efeito-de-escrita.md) | Resumos conservadores de efeito de escrita (#519, CHK-P1.1): o checker acumula `escreve_heap` no passe do corpo de cada função/método/lambda (reticulado de dois pontos; `Set`/`IndexSet`, `push`/`pop`/`remove`, escrita em capturada/global, iteração de tipo de usuário, chamada a escritor/construtor/valor de função/lambda/callback/desconhecido/override/`Any` e dependência para frente ⇒ `true`; só leitura/cálculo e chamadas diretas provadamente puras já checadas ⇒ `false`), publica-o em `CheckArtifacts.write_effects` (o THIR não o consome) e o consulta em `_call_may_run_user_code`, limpando o falso positivo do ADR-0142 sem mudar nativas puras atuais, views de cast do ADR-0179, sintaxe, ABI ou THIR. `make bench-check` ~1,25× do baseline sem atualizá-lo | accepted (implemented, #519) | 2026-12-15 |
| [0171](0171-f4-emite-c.md) | F4 emits **C11**, not textual LLVM IR: a Loxia compiler cannot use `llvmlite`, and text `.ll` is only consumed by `clang` (not `gcc`), which would narrow the promised "cc, clang or gcc" toolchain; the llvmlite wheel in use ships the native target only (wasm32/aarch64/riscv64 fail), so "runs wherever LLVM runs" was never available; measured over the 288-case corpus — 31 IR constructs (12 present in 100% of cases), 36,127/36,215 bitcasts are pointer→pointer, 157 runtime symbols all declared in the headers, 20 POD struct shapes, no unsigned `icmp`; so C carries no SSA/`phi` (blocks + `goto`), the runtime header is the single ABI source (`_Static_assert` of `sizeof`/`offsetof`), the emitter never infers types (I4), `alloca` outside `entry` gets hoisting plus an escape check, indirect calls take the signature from the model, and verification becomes a deliverable (model invariants, `-Wall -Wextra -Wconversion -Werror`, UBSan, `-O0`/`-O2` differential, `.c` digest); explicitly **not** the C VM refused by ADR-0107; the LLVM verifier is lost, so the `E4002` class can compile silently; `--emit=c` lands with S1 as the refusal surface (amended 2026-12-04) and emits in S2, while `--emit=ll` stays Python-only until G5; nothing observable changes yet | accepted (implementation in F4) | 2026-12-02 |
| [0170](0170-witness-de-containers-adiado.md) | Element-type witness for containers (#386), **deferred**: the `Any as Map/List` hole is a variance gap (the checker enforces invariant containers, but the runtime erases the element type and `Any as Map[String, Any]` cannot be verified; a write through the wide view invalidates the original's reads). The sound fix is a creation-time witness with covariant reads and checked writes (`R1017`), which must land in all three engines (tree, native and the self-hosted THIR eval) and would duplicate the Python that F5/F6 replaces; the 1.4 freeze keeps the current behaviour as a known I1/I3 limitation. The checker-only alternative (B) is an acceptance change and waits for F6. | accepted (deferred, #386) | 2026-12-02 |
| [0169](0169-diagnosticos-estruturados-nos-tres-motores.md) | Structured diagnostics across the three engines (#261): a private JSONL record channel (side file created by the CLI; env for the native binary, private argv for the THIR evaluator) feeds a single CLI-side envelope; `schema_version: 2` adds `engine` and makes `end`/`offset` optional (core projection tested differentially); `run --json` always emits the envelope and gains `--json-out=PATH`; the flag matrix has one meaning per engine — `--debug` is native/tree by meaning, `--max-heap`/`--no-cache` native, and nothing is refused as "yet"; `run --engine=thir` becomes gradual (same acceptance as the tree; `--emit=thir` stays strict) so `loxia_run` moves to the THIR evaluator; the native sandbox is a build profile (`sandbox=1` in the cache key) and native `--stdin` uses a virtual entry; three slices (#374/#375/#376) | accepted (implementation in three slices) | 2026-12-01 |
| [0168](0168-g3-interpretar-e-o-avaliador-thir.md) | G3: `--interpret` becomes `--engine=thir`; the frozen tree-walk is only `--engine=tree` (oracle), the REPL stays there until F5; flags that imply interpretation are refused by name (`--json`, `--json-lines`, `--error-format`≠human, `--color=always`, `--debug`) while `--sandbox`/`--stdin` work on THIR; `loxia test` and the MCP `run` stay on the oracle until F5; the interpreted surface now needs the `llvm` extra (declared break) | accepted (implemented) | 2026-12-01 |
| [0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md) | Freeze at **1.4** (G4 of #284): `language ≤ 1.4`; the Python interpreter, resolver and the checker that feeds them are **frozen** (no new features, only regression fixes that keep the corpus byte-identical and hardening with no observable change); the frozen corpus (`tests/cases/`, `tests/official/`, the snapshots and the differential suite) is the executable specification; the only pending behavioural change is G3 (`--interpret`/`loxia test` moving to the THIR evaluator, `--engine=tree` as the explicit oracle, REPL on the tree-walk until F5) | accepted (G4, docs-only; G3 tracked separately) | 2026-12-01 |
| [0166](0166-term-kernel-capability.md) | `term` kernel capability for the interactive TUI (T1): `term.size() -> List[Int]` (`[0,0]` outside a TTY), `term.raw(enabled) -> Nil` (idempotent, catchable R1000) and `term.read(timeoutMs, maxBytes) -> Bytes?` (`nil` timeout, empty `Bytes` EOF, non-empty data); three ambient primitives, denied by `--sandbox` via the `term.` prefix, exposed by the THIR evaluator and wrapped by `std.term`; kernel 40 → **43** with group `term` 3; native restore is a runtime contract through `atexit` plus SIGTERM/SIGHUP/SIGQUIT handlers, police by PTY tests; no `SIGWINCH` in v1, no new external library | accepted (implemented 2026-11-30) | 2026-11-30 |
| [0165](0165-ciclos-de-import.md) | Import cycles (#284): cycles between modules are **allowed** and flattened in deterministic DFS post-order (dependencies before importers, entry last); `class X(Y)`/`implements I` require the declaration earlier in the flattened program (`E3028`), closing a pre-existing clean-`--check`-then-`R1003` hole; **types crossing a cycle edge live in a module outside the cycle** (in the THIR eval split, `EvalState` stays in `state` and the value classes in `values`); LSP `rename`/`references` must fall back to the semantic path when occurrences leave the document (the local fast path silently dropped them in a cycle); no syntax, THIR, ABI or runtime change, and #320 (`mod.Type`) stays open and independent — `from mod import T` already covers type positions | accepted (implemented 2026-11-29) | 2026-11-29 |
| [0181](0181-ponto-fixo-de-laco.md) | Ponto fixo de laço (#523, CHK-P1.4): medido primeiro e **recusado** — 348 arquivos válidos policiados tiveram 0 erros E3007/E3002 ou refino perdido atribuível a laço; 271 entradas de `LEVELS` sem expectativa de erro (268 aceitos + 2 `requires: rust` limpos + 1 `expect exit: 3`), 30/31 de `std/` (só `std/bytes.lx` isolado por mangling), 10 exemplos, 2 `tests/lox/` e 34 self-hosted/bundled; 7 aceitos PENDING fora de `LEVELS` também check-clean e com 0 laços. Instrumentação #518 com 0 falhas (268 + 7 = 275 aceitos) e `allow = []`. As 6 recusas de refino carregado por laço são sondas construídas em `/tmp`, não corpus. Lower bound de segunda passada no `synthetic_1500` é ~26,6 ms (~1% do check in-process; 300 `while` + 300 `for-in`), sem snapshot/rollback nem iterações até convergência, e o `make bench-check` local ficou em 1,36× (acima do ratchet de 1,35×, baseline intacto; variação de ambiente). Mantém a limitação declarada do ADR-0141 e o freeze 1.4; sem mudança de código/teste/snapshot/corpus | rejected (decision docs-only; ADR-0141 limitation kept) | 2026-12-15 |
| [0182](0182-juizo-de-tipos-e-envelope-de-soundness.md) | Juízo de tipos e envelope de soundness: `Aceito_π`, `Rebaixa` e `Roda_engine` são separados pela política efetiva (modo + `defer_lowerable` + `-Werror`); a dominância do refino é invariante; a matriz erro × momento distingue bloqueio, adiamento de `lowerable` por I1, erro de valor, lacuna `E4001` e contradição pós-check; `Any`/`Never`/`<error>` e os tipos internos são explicitados; lacunas abertas são ligadas a issues. O índice de regras gerado é um mapa de cobertura, não outra fonte normativa | accepted (contract docs-only; rule index in #540) | 2026-12-17 |


## Next decisions that call for an ADR

Open decisions have an issue labeled `decision`; the ADR is written when the issue closes.

- contracts/DbC — decided as a library in [ADR-0108](0108-contratos-como-biblioteca.md);
  the syntax remains deferred with triggers (issue #14 closes with this ADR);
- `fs.open` streaming — [#16](https://github.com/loxia-lang/loxia/issues/16).

Language decisions still open: `if`/blocks as an expression (recoverable exceptions were decided in
[ADR-0042](0042-excecoes.md) and their policy in [ADR-0135](0135-politica-de-erro.md)),
generic methods/inheritance/reification, constraints in classes and mutable unification.
Deferred items are consolidated in [ADR-0107](0107-adiados-e-nao-objetivos.md); async has a
decided direction, but the implementation is pending ([ADR-0037](0037-async-direcao.md)).

The summary of decisions **already closed** lives in [`../decisoes.md`](../decisoes.md); this
index remains the complete history.

Identity and the feature admission criterion are **no longer** in that queue: they were
decided in [ADR-0014](0014-identidade-e-invariantes.md) (see also
[`../spec/garantias.md`](../spec/garantias.md)).
