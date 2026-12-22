# Roadmap

Esta é a página para responder **"o que vem agora?"**. O detalhe executável vive nas
issues; ideias em [Discussions › Ideas](https://github.com/loxia-lang/loxia/discussions/categories/ideas);
decisões adiadas no [ADR-0107](adr/0107-adiados-e-nao-objetivos.md) (linguagem/runtime)
ou no ADR próprio (processo/release). Este arquivo é
narrativa, não status: a fonte de status é a issue (aberta/fechada e milestone).

## Onde estamos (2026-12-03)

- Repositório público; **1.4.0** é a release atual (no PyPI desde 2026-12-03). A **1.3.0**
  foi a release anterior; a **1.2.0** foi a primeira com o servidor MCP e a **1.1.0** a
  primeira release pública.
- A linguagem está na 1.x, com o backend **L0–L6 + T7** fechado e o runtime C como produto.
  A 1.3.0 entregou o ponto de entrada `main -> Result`
  ([ADR-0148](adr/0148-ponto-de-entrada-main-result.md)), valores de função com assinatura
  em runtime ([ADR-0147](adr/0147-valores-de-funcao-assinatura-runtime.md)),
  `break`/`continue`, `match` de literais, `Bytes`/`regex`, o objeto de classe fora do tipo
  função ([ADR-0150](adr/0150-objeto-de-classe-nao-e-valor-de-funcao.md)) e o formatter 2.0.
  Foi também a leva mais pesada de entradas de quebra; a **2.0 fica adiada para o LTS**
  ([ADR-0160](adr/0160-escopo-e-janela-da-2-0-adiada-para-o-lts.md)) e a linha 1.x continua.
- **Motores**: o [ADR-0149](adr/0149-motores-primarios-thir-e-congelamento.md) mudou o eixo
  do projeto — o nativo vira o produto e o `run` compila com cache. **F0–F3 entregues**:
  `run` compila ([ADR-0152](adr/0152-run-aot-aceitacao-flags-e-cache.md)), a IR de controle
  é interna ([ADR-0153](adr/0153-ir-de-controle-desenho.md)), o lowering consome o THIR
  ([ADR-0154](adr/0154-fronteira-do-thir.md)) e o avaliador THIR em Loxia fecha a paridade
  ([ADR-0159](adr/0159-harness-de-paridade-e-soak-do-thir-eval.md)); `--interpret` é o
  avaliador e o tree-walk é o oráculo ([ADR-0168](adr/0168-g3-interpretar-e-o-avaliador-thir.md)).
  A linguagem congelou na **1.4** ([ADR-0167](adr/0167-congelamento-do-interpretador-e-cobertura-1-4.md));
  a **F4** — o compilador em Loxia (THIR → C11 → `cc`,
  [ADR-0171](adr/0171-f4-emite-c.md)) — é o próximo passo, com a F4.1 fechada em 2026-12-03.
- **Editor/LSP**: as lacunas P1 e o [#46](https://github.com/loxia-lang/loxia/issues/46)
  estão fechados; o build frio do workspace deixou de rodar checker e o recheck por edição
  coalesce ([ADR-0143](adr/0143-lsp-didchange-coalescing-e-reuso.md),
  [ADR-0151](adr/0151-cache-de-analise-por-arquivo-no-lsp.md)). O cliente VS Code 1.1.0
  está pronto em [`loxia-lang/loxia-vscode`](https://github.com/loxia-lang/loxia-vscode);
  falta o publisher/namespace e a publicação no Marketplace/Open VSX.
- **MCP**: `loxia mcp`/`loxia-mcp` segue empacotado desde a 1.2.0, com `server.json`; a 1.3.0
  acrescentou `loxia_format` com `TextEdit[]` exatos e o catálogo de códigos no índice
  ([ADR-0112](adr/0112-mcp-servidor-stdio.md), [ADR-0137](adr/0137-mcp-format.md)).
- **Site no ar**: <https://loxia-lang.github.io/loxia/>
  ([#4](https://github.com/loxia-lang/loxia/issues/4)).

## Programa de motores (ADR-0149)

Decisão de 2026-11-26: o **nativo vira o produto**. `loxia run` compila com cache
content-addressed (fonte + deps + identidade do compilador + flags + plataforma + heap) e o
tree-walk fica como REPL, `--interpret` e oráculo. O **THIR** (árvore tipada e resolvida)
passa a ser o eixo entre o checker e os motores; a **IR de controle** (blocos/phi/cleanup)
fica interna ao backend, honrando o [ADR-0065](adr/0065-hir-lite-controle.md); o Python
congela **por módulo** — interpretador → lowering → front → checker — em portões de
paridade e soak; o oráculo migra para spec + corpus + golden; e o self-host tem três níveis
(self-executing, self-hosted, reprodutível).

Fases, portões G1–G5, indicadores, riscos e o painel vivem em
[`plano-de-motores.md`](plano-de-motores.md) — esta página não os duplica. Regra do
programa: a fase seguinte vira issue quando o portão anterior fecha; o status real está na
issue.

## Agora (Now)

1. **F4 — compilador Loxia (THIR → C11 → `cc`)** ([#338](https://github.com/loxia-lang/loxia/issues/338)):
   aberta em 2026-12-02 ([ADR-0171](adr/0171-f4-emite-c.md)); a **F4.1** (pré-requisitos)
   fechou em 2026-12-03 com a #403 ([ADR-0172](adr/0172-nomes-de-modulo-nativo-reservados.md)).
   A **S1** foi entregue em 2026-12-04 ([#417](https://github.com/loxia-lang/loxia/issues/417),
   PR [#420](https://github.com/loxia-lang/loxia/pull/420)): payload THIR v1 canônico, driver,
   cache do compilador e `build --emit=c` recusando todo módulo com `E4001`. A **S2**
   ([#418](https://github.com/loxia-lang/loxia/issues/418)) entregou a ABI gerada do header,
   o modelo/writer C11, o subset declarado e o harness de verificação. A **S3**
   ([#425](https://github.com/loxia-lang/loxia/issues/425)) entrou em `dev` pelo PR
   [#426](https://github.com/loxia-lang/loxia/pull/426): interpolação, ternário,
   optionais/união/`Any`, `Bytes` pelo namespace estreito e panics `R1009` no C. A S4 foi
   dividida em três PRs ([#427](https://github.com/loxia-lang/loxia/issues/427)): a **S4a**
   ([#433](https://github.com/loxia-lang/loxia/issues/433)) entrou em `dev` com containers,
   indexação, métodos de valor, `for-in` e `is`/`as`; a **S4b**
   ([#434](https://github.com/loxia-lang/loxia/issues/434)) entrou com funções,
   closures/células, `return`, valores de função e `match` literal/wildcard; a **S4c**
   ([#435](https://github.com/loxia-lang/loxia/issues/435)) entrou em `dev` pelo PR
   [#440](https://github.com/loxia-lang/loxia/pull/440) com monomorfização de genéricos,
   variádicos/spread e `and`/`or` heterogêneo (#438). A
   medição está no ledger (`make c-coverage`): **262/436 idênticos = 158 emitidos (154 dos
   311 diferenciais, 49,5%, + 2 PENDING + 2 de erro de compilação) + 104 de front-end,
   26/31 construtos, 0 divergências**; o alvo de 30% **emitido** foi atingido na S4a. A
   **S5** foi dividida em seis PRs ([#441](https://github.com/loxia-lang/loxia/issues/441)):
   [S5a](https://github.com/loxia-lang/loxia/issues/443) classes núcleo (medida:
   292/436 idênticos = 188 emitidos + 104 front-end, 27/31, 0 divergências; PR
   [#449](https://github.com/loxia-lang/loxia/pull/449) merged) →
   [S5b](https://github.com/loxia-lang/loxia/issues/444) herança/local (medida:
   309/436 idênticos = 205 emitidos + 104 front-end, 27/31, 0 divergências; PR
   [#450](https://github.com/loxia-lang/loxia/pull/450) merged) →
   [S5c](https://github.com/loxia-lang/loxia/issues/445) enums/`Result`/`match` de
   variante (medida: 322/436 idênticos = 218 emitidos + 104 front-end, 28/31, 0
   divergências; PR [#451](https://github.com/loxia-lang/loxia/pull/451) merged) →
   [S5d](https://github.com/loxia-lang/loxia/issues/446) interfaces (medida: 330/436
   idênticos = 226 emitidos + 104 front-end, 29/31, 0 divergências; PR
   [#454](https://github.com/loxia-lang/loxia/pull/454) merged) →
   [S5e](https://github.com/loxia-lang/loxia/issues/447) classes genéricas (medida:
   334/438 idênticos = 230 emitidos + 104 front-end, 29/31, 0 divergências; PR
   [#458](https://github.com/loxia-lang/loxia/pull/458) merged) →
   [S5f](https://github.com/loxia-lang/loxia/issues/448) slot tipado que começa nil e
   redeclaração global (medida: 340/439 idênticos = 236 emitidos + 104 front-end,
   29/31, 0 divergências; PR [#461](https://github.com/loxia-lang/loxia/pull/461) merged) →
   [S5g](https://github.com/loxia-lang/loxia/issues/462) união de instâncias (medida:
   341/439 idênticos = 237 emitidos + 104 front-end, 29/31, 0 divergências; PR
   [#465](https://github.com/loxia-lang/loxia/pull/465) merged) →
   [S6a](https://github.com/loxia-lang/loxia/issues/466) entry `main -> Result` (medida:
   345/439 idênticos = 241 emitidos + 104 front-end, 29/31, 0 divergências; PR
   [#470](https://github.com/loxia-lang/loxia/pull/470) merged) →
   [S6b](https://github.com/loxia-lang/loxia/issues/467) classes sintéticas
   `Exception`/`RuntimeError` (medida: 346/439 idênticos = 242 emitidos + 104 front-end,
   29/31, 0 divergências; PR [#478](https://github.com/loxia-lang/loxia/pull/478) merged) →
   [S6c](https://github.com/loxia-lang/loxia/issues/468) `try`/`raise`/`finally` (medida:
   379/439 idênticos = 275 emitidos + 104 front-end, 29/31, 0 divergências; PR
   [#481](https://github.com/loxia-lang/loxia/pull/481) merged) →
   [S6d](https://github.com/loxia-lang/loxia/issues/469) fechamento 31/31 e medição S6
   (medida: 379/439 idênticos = 275 emitidos + 104 front-end, 31/31, 0 divergências; PR
   [#483](https://github.com/loxia-lang/loxia/pull/483) merged; **S6 fechada**,
   [#463](https://github.com/loxia-lang/loxia/issues/463)) →
   [S7](https://github.com/loxia-lang/loxia/issues/484) host/std, campos chamáveis,
   módulos nativos como valor e contratos de runtime/GC (aberta em 2026-12-10): S7a–S7d
   e os follow-ups #498/#499/#500 entregues; a **S7e**
   ([#493](https://github.com/loxia-lang/loxia/issues/493)) fecha a verificação — os
   contratos de heap/GC, pilha, rooting em `-O2` e determinismo no caminho C, com a
   medição única **468/475 idênticos = 324 emitidos + 144 front-end, 7 recusas, 31/31,
   0 divergências**, sem mudança de comportamento, ABI ou C emitido. Na S7e, os bloqueados
   remanescentes ficaram declarados com dono na tabela do `f4-emissor` (#462 para o iterável
   de usuário, #388/#403/#413 para o slot `Any`, classe genérica local, captura de função
   genérica local e `Never`/#513); o plumbing de `--max-heap` fica na #488. Cada PR termina com
   `lox-converge` completo e entra em `dev` por squash, sem automerge. A **S8** fechou em
   2026-12-18 ([#626](https://github.com/loxia-lang/loxia/issues/626)): a S8a
   ([#627](https://github.com/loxia-lang/loxia/issues/627), PR
   [#628](https://github.com/loxia-lang/loxia/pull/628)) entregou o stage0 → C0 → stage1, a
   S8b ([#629](https://github.com/loxia-lang/loxia/issues/629), PR
   [#630](https://github.com/loxia-lang/loxia/pull/630)) o stage2 e a equivalência
   comportamental, e a S8c ([#631](https://github.com/loxia-lang/loxia/issues/631)) a
   evidência de fechamento e o status final — a suíte classifica 475 casos (324 emitidos +
   144 front-end + 7 recusas declaradas) e compara stage0 ≡ stage1 ≡ stage2 nos 331 casos
   emitidos/recusa (340 payloads com os 9 de front-end lowerable) e em 10 payloads de
   protocolo `E4001`/`E4002`, com 648 binários contra o tree (I1), 31/31 construtos, 0
   divergências; o default de
   512 MiB fica intacto (o teto de 1 GiB é só do bootstrap) e a #488 segue com a política
   de heap/`--max-heap`. O **G3** ainda não fechou (`run`/`build` continuam no backend
   Python; o compilador Loxia está em `build --emit=c`/bootstrap), e a **S9**
   ([#632](https://github.com/loxia-lang/loxia/issues/632)) assume G1–G4/G5, a troca de
   default no G3, o ledger/status final, os docs de freeze e o G5; a #338 segue aberta até
   lá. A **S9-634** ([#634](https://github.com/loxia-lang/loxia/issues/634)) alinhou o
   emissor C ao lowering de referência no slot `Any` com atribuição definitiva; a
   **S9-462** ([#462](https://github.com/loxia-lang/loxia/issues/462)) fechou o `for-in`
   de iterável de usuário no emissor C (`iter()`/`next()` pelo tipo estático, payload
   opcional desembalado sem panic, slot/célula por iteração e `break`/`continue`; o
   lowering Python de referência recebeu a pilha de laço que faltava em `_for_instance`);
   a **S9-635** ([#635](https://github.com/loxia-lang/loxia/issues/635)) representa o tipo
   bottom `-> Never` (raise-only, #513) no emissor C (`neverType()` kind `never`, bloco
   terminado na chamada divergente, referência `(void)` no slot de inicializador `Never` e
   coerção devolve o zero da representação alvo; os caminhos de método/interface/genérico/parâmetro/campo/builtins/controle são pinados por `never_edges.lx`, `never_global_inferred.lx` e `never_global_annotated.lx`).
   Medição única vigente **473/475 idênticos = 329 emitidos + 144 front-end, 2 recusas,
   31/31, 0 divergências** (`corpus_hash=2bde6100…`), bootstrap com payload `adfcd056…`,
   C0 `6e989f4d…` (6.386.927 bytes) e digest de equivalência `5a62e7fa…`;
   as recusas restantes são `local_generic_class` (#636) e
   `generic_local_function_capture_outer` (#637) (`PENDING`); `never_raise` (#635) emite
   desde a S9-635 e segue `PENDING` até o G3 (o backend Python congelado de `run` ainda
   recusa o tipo). O lowering Python congela no
   G3 ([ADR-0173](adr/0173-congelamento-do-backend-no-g3.md)).
2. **F0 — `run` AOT com cache** ([#244](https://github.com/loxia-lang/loxia/issues/244)):
   **entregue em 2026-11-27** ([ADR-0152](adr/0152-run-aot-aceitacao-flags-e-cache.md)):
   `run prog.lx` compila e executa o binário, `--interpret` mantém o tree-walk, o REPL segue
   interpretado e o cache não muda bytes. A medição cold/warm vive no
   [`plano-de-motores.md`](plano-de-motores.md).
3. **F1 — IR de controle** ([#245](https://github.com/loxia-lang/loxia/issues/245)):
   **entregue**: blocos, terminadores, phi e cleanup internos ao backend, com exceções,
   `match` e classes migrados ([ADR-0153](adr/0153-ir-de-controle-desenho.md)).
4. **F2 — THIR + serialização** ([#270](https://github.com/loxia-lang/loxia/issues/270)):
   **entregue em 2026-11-28**. O THIR é o contrato tipado entre checker e motores — modelo,
   produtor, serialização v1 com snapshot determinístico, e o lowering consome o THIR
   (side tables por identidade de nó e `analyze_captures` removidos; `.ll` do corpus
   byte a byte no gate). O desugaring de controle foi decidido fora do THIR
   ([ADR-0156](adr/0156-sem-desugaring-no-thir.md)); “v2” é só evolução de schema.
5. **Publicar o cliente VS Code 1.1.0**: criar o publisher `loxia-lang` no Marketplace e o
   namespace no Open VSX, configurar `VSCE_PAT`/`OVSX_PAT` e taguear no repo
   [`loxia-vscode`](https://github.com/loxia-lang/loxia-vscode). É o último item do
   ecossistema que não depende de código novo.
6. **Parênteses opcionais em `if`/`while`** ([#291](https://github.com/loxia-lang/loxia/issues/291)):
   **entregue** (implementado em 2026-11-28, [ADR-0161](adr/0161-parenteses-opcionais-em-if-while.md));
   entra na **1.4** — parser, formatter, corpus/snapshots e spec.
7. **Diagnósticos estruturados nos três motores** ([#261](https://github.com/loxia-lang/loxia/issues/261),
   [ADR-0169](adr/0169-diagnosticos-estruturados-nos-tres-motores.md)): **entregue** (as três
   fatias: #374 envelope v2/`--json-out`/MCP, #375 THIR, #376 runtime nativo/sandbox de
   build/`--stdin`). A #261 fecha com o merge dos PRs empilhados.

## Próximo (Next)

- **F3 — THIR eval em Loxia (codename `loxvm`)** ([#284](https://github.com/loxia-lang/loxia/issues/284)):
  **entregue em 2026-12-01** — G1 396/396, G2 declarado pelo dono (6,75 h de fuzz, ~127,5 mil
  casos check-clean pós-correção), G4 congelou a linguagem em 1.4
  ([ADR-0167](adr/0167-congelamento-do-interpretador-e-cobertura-1-4.md)) e o G3 fez
  `--interpret` ser o avaliador THIR, com o tree-walk congelado em `--engine=tree`
  ([ADR-0168](adr/0168-g3-interpretar-e-o-avaliador-thir.md)). O segundo motor consome o THIR
  serializado (sem parser) e reproduz o oráculo. As decisões de abertura estão fechadas: o THIR mantém os nós de açúcar
  ([ADR-0156](adr/0156-sem-desugaring-no-thir.md)), a invocação é
  `run --interpret`/`--engine=thir` com payload em arquivo temporário
  ([ADR-0157](adr/0157-invocacao-e-distribuicao-do-thir-eval.md)), o `std.json` perdeu o
  cap de 16 níveis ([ADR-0158](adr/0158-json-sem-cap-de-aninhamento.md)) e o harness G1/G2
  está definido ([ADR-0159](adr/0159-harness-de-paridade-e-soak-do-thir-eval.md)).
  O split do `main.lx` foi **entregue** (#321, 2026-11-30): `errors`/`payload`/`values`/
  `state` ficam fora do ciclo (`payload` é a folha; `state` depende dos outros três),
  `eval`/`exec`/`call` são mutuamente recursivos e `main.lx` ficou só com o entry. S7
  (harness/ledger, 2026-11-30) e S8 (sinal contínuo de soak/fuzz) também entregues; a #284
  está fechada.
- **Piloto de `std.contracts`** em módulos da stdlib/exemplos e property tests
  ([ADR-0108](adr/0108-contratos-como-biblioteca.md)) — em andamento em
  `std.paths`/`std.convert`; `std.numeric`/`std.lists` ficaram só com property tests após o
  benchmark.
- **Primeiro programa real + tutorial/cookbook**
  ([#12](https://github.com/loxia-lang/loxia/issues/12)): um programa que roda no wheel, um
  tutorial de 30 minutos e uma página "por que Loxia" ancorada nele.

## Depois (Later)

- **F5–F6**: front Loxia com ponte AST JSON e checker Loxia, cada uma com os seus portões. O self-host do `loxia fmt`
  ([ADR-0124](adr/0124-fmt-self-host-e-pacotes-por-repo.md)) anda junto do front.
- **`mod.Type` e pré-declaração pós-freeze**: nomes de tipo qualificados (#320) depois da
  paridade de F5/F6 — gramática no front (F5) e resolução no checker (F6), não no Python; a
  pré-declaração de campos/assinaturas (#322) vem depois da paridade do F6
  ([ADR-0167](adr/0167-congelamento-do-interpretador-e-cobertura-1-4.md), emenda 2026-12-02).
- **2.0 no LTS** ([ADR-0160](adr/0160-escopo-e-janela-da-2-0-adiada-para-o-lts.md)): a 2.0 fica
  adiada para o modo LTS; as quebras da 1.3.0 já saíram, a 1.4 levou a #291 e a 1.5 leva o
  compilador em Loxia. O escopo da 2.0 será decidido quando a linguagem e o toolchain
  estiverem prontos.
- Corpus de conformidade como artefato `lox-core`
  ([#10](https://github.com/loxia-lang/loxia/issues/10)): adiado até existir spec `lox-core`
  publicada e implementação externa pedindo
  ([ADR-0115](adr/0115-corpus-de-conformidade-adiado.md)).
- Suíte pública de benchmarks ([#13](https://github.com/loxia-lang/loxia/issues/13)): adiada
  até um release em que performance faça parte da mensagem e existir protocolo reprodutível
  + consumidor ([ADR-0116](adr/0116-benchmarks-publicos-adiados.md)).
- **Runner**: worker pool/cache nativo, se a suíte crescer.
- `std.toml` (dados, paridade com `tomllib`): promoção só com consumidor real
  ([ADR-0118](adr/0118-toml-na-toolchain-e-edicao-de-manifest.md)).
- `REPL :type`, gerador de release notes em Loxia, tree-sitter e snapshot de AST.
- `net`, registry de pacotes e bindgen TOML: só com o gatilho da thread de Ideas.
- Playground WASM, debugger DAP e hot reload: ideias em Discussions.
- `if`/bloco como expressão, exceções recuperáveis, constraints em classes e unificação
  mutável: abertas, sem issue até doer.

## Decidido não agora

Sintaxe de contratos (`requires`/`ensures`/`invariant`; ADR-0108), generics além do MVP, operator overloading, trailing closure, `match` estrutural,
extension methods, metaclasses/decorators, math transcendentais e paralelismo. Gatilhos em
[ADR-0107](adr/0107-adiados-e-nao-objetivos.md); para contratos, [ADR-0108](adr/0108-contratos-como-biblioteca.md).
**VM de bytecode**: adiada — só entra se o REPL virar primeira classe ou a medição exigir, e
nunca junto com o THIR eval ([ADR-0149](adr/0149-motores-primarios-thir-e-congelamento.md) §4).
Gerador de AST/visitor: mantido manual com cobertura de protocolo ([ADR-0117](adr/0117-ast-manual-e-cobertura-de-visitantes.md)); reabre com 3+ nós por ciclo ou um 5º visitante.

## Regras

- **Issue** = trabalho com critério de pronto e ciclo de vida; fecha no PR.
- **Discussion › Ideas** = ideia sem compromisso; vira issue só quando o gatilho dispara.
- **ADR** = decisão tomada, inclusive "não agora".
- Board/kanban é **view**, nunca fonte; labels `P0–P3`, `area:*`, `size:*`.
- Se não vai ser feito nas próximas ~6 semanas, não é issue: é Next/Later ou Ideas.
