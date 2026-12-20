# Plano de motores — nativo primário, THIR e congelamento por módulo

Esta página é a **operação** do [ADR-0149](adr/0149-motores-primarios-thir-e-congelamento.md).
A divisão de responsabilidades é deliberada:

| Onde | O que guarda |
| --- | --- |
| ADR-0149 | a decisão, o porquê e o custo |
| **esta página** | fases, portões, indicadores e o painel |
| issues | o status (aberta/fechada, milestone) |

O `AGENTS.md` manda que issue é trabalho com critério de pronto e que o roadmap é
narrativa. Por isso: fases que vão acontecer nas próximas ~6 semanas viram issue agora; as
demais entram aqui e viram issue quando o portão anterior fechar. O painel desta página é
atualizado **no portão**, não a cada commit.

## Princípios

1. **Nativo é o produto.** `run` compila com cache; o tree-walk é REPL, `--interpret` e
   oráculo. Dev e prod usam o mesmo backend.
2. **Congela-se o motor, não o Python inteiro.** O checker é serviço de build e a última
   peça; enquanto ele for Python, "Python congelado" tem uma fronteira declarada.
3. **THIR é o eixo.** Uma árvore tipada e resolvida, sem desugaring de controle
   ([ADR-0156](adr/0156-sem-desugaring-no-thir.md)); não é CFG. O AST fica para tooling.
4. **IR de controle é interna ao backend.** Blocos/phi/cleanup; não é pública.
5. **Um interpretador.** THIR eval em Loxia; VM só com decisão explícita.
6. **O oráculo migra.** Python congelado → corpus dourado + spec; o diferencial vira
   THIR eval × compilador.
7. **Portão é técnico; data é consequência.** Nenhuma fase "fecha" por calendário.

## Ordem de congelamento

| # | Módulo Python | Substituto | Fica pinado por | Fase |
| --- | --- | --- | --- | --- |
| 1 | `execution/interpreter` + `semantics/resolver` | THIR eval em Loxia | REPL/oráculo | F3 |
| 2 | `backend/` (lowering + driver) | compilador Loxia | — | F4 |
| 3 | `frontend/` (+ `loader/`) | front Loxia | checker (até a ponte) | F5 |
| 4 | `semantics/checker` | checker Loxia | — | F6 |

O **runtime C nunca congela** (é o produto). O CLI/tooling pode ficar em Python
indefinidamente; portá-lo é projeto separado.

## Fases

As janelas são ilustrativas (meses a partir do início). O que decide é o portão.

| Fase | Janela | Entrega | Portão para avançar | Congela | Issue |
| --- | --- | --- | --- | --- | --- |
| **F0** | 0–1 | `run` AOT+cache; `--interpret`; medição | paridade de canais + latência aceitável + docs | — | [#244](https://github.com/loxia-lang/loxia/issues/244) |
| **F1** | 1–2 | IR de controle (blocos/phi/cleanup; [ADR-0153](adr/0153-ir-de-controle-desenho.md)) | ADR-0065 honrado; corpus verde; I4 | — | [#245](https://github.com/loxia-lang/loxia/issues/245) |
| **F2** | 2–5 | THIR + serialização; lowering consome THIR | **concluída em 2026-11-28**: 100% do corpus via THIR; side tables removidas; snapshot | — | [#270](https://github.com/loxia-lang/loxia/issues/270) |
| **F3** | 5–8 | THIR eval em Loxia (codename `loxvm`) | G1–G4 + soak contínuo + fuzz manual | interpretador (+resolver) | [#284](https://github.com/loxia-lang/loxia/issues/284) |
| **F4** | 8–12 | compilador Loxia (THIR → C11 → `cc`) | G1–G4 + I4 + erros | lowering+driver | [#338](https://github.com/loxia-lang/loxia/issues/338) |
| **F5** | 12–15 | front Loxia + ponte AST JSON | AST/JSON/diagnósticos 100% | frontend (+loader) | a abrir no fim de F4 |
| **F6** | 15–18+ | checker Loxia | paridade de `--check` + bootstrap | checker | a abrir no fim de F5 |

Dependências que não podem ser ignoradas:

- **F3 precisa do THIR serializado.** O `loxvm` não tem parser: ele consome THIR produzido
  pelo checker Python. É isso que permite congelar o interpretador **antes** do front.
- **F3 tem invocação decidida** ([ADR-0157](adr/0157-invocacao-e-distribuicao-do-thir-eval.md)):
  uma chamada só (`run --interpret`, THIR eval no G3; `--engine=thir|tree|native` na
  transição), payload em arquivo temporário e avaliador empacotado no wheel; a REPL fica no
  tree-walk congelado até a F5 e o G3 cobre execução one-shot.
- **F3 tem harness entregue (S7, 2026-11-30)** ([ADR-0159](adr/0159-harness-de-paridade-e-soak-do-thir-eval.md)):
  G1 em dois blocos (avaliador **281** + recusas **112**, retrato de 2026-11-30), corpus inteiro
  desde o primeiro relatório, processo por caso via `run --engine=thir`, relatório com
  `pass`/`divergence`/`gap`/`internal`/`skip`, ledger de soak e fuzz por mutação de fonte. O
  harness canônico é [`tests/thir_eval_parity.py`](../tests/thir_eval_parity.py); `make thir-eval`
  roda o corpus completo e `make thir-parity` é alias histórico. No bloco de recusas, o
  `build --emit=thir` separa **101 refusal** (exit 65, avaliador nunca chamado) de **11
  deferred** (erro *lowerable* rebaixado, compara com `--interpret`); `tools/thir_eval_parity.py`
  é shim. O ledger `tests/thir_eval/soak.json`, a robustez de payload
  (`tests/test_thir_eval_payload.py`) e o fuzz (`tests/thir_eval_fuzz.py`,
  `make thir-eval-fuzz`) fecham o S7; o S8 trocou a campanha de 24 h e o N=28 pelo sinal
  contínuo (uma corrida diária + fuzz manual), como registra a emenda de 2026-11-30 da ADR-0159.
- **Composição do avaliador** ([ADR-0164](adr/0164-composicao-do-thir-eval.md),
  [ADR-0165](adr/0165-ciclos-de-import.md)): **entregue (#321, 2026-11-30)**. O
  `loxia_core/thir_eval/main.lx` (4.516 linhas em 2026-11-29, `Evaluator` ~3.150) virou
  `errors`/`payload`/`values`/`state`/`eval`/`exec`/`call`; `EvalState` dono dos 23 campos
  fica em `state.lx` e os tipos ficam fora do ciclo eval/exec/call (regra do folha).
  `main.lx` ficou com 145 linhas (entry + payload). A premissa de `mod.Type` foi corrigida:
  `from mod import T` já cobre anotações, `is`/`as`, alias e genéricos; `#320` segue aberta
  como ergonomia. Paridade 281/281 em cada fatia; a guarda é
  `tests/test_thir_eval_structure.py`.
- **#291 entra antes do G1/G2**: parênteses opcionais em `if`/`while`
  ([ADR-0161](adr/0161-parenteses-opcionais-em-if-while.md)) mudam corpus e snapshots; a janela
  é antes do congelamento e a versão congelada no G4 é **1.4**, não 2.0 — a 2.0 fica para o LTS
  ([ADR-0160](adr/0160-escopo-e-janela-da-2-0-adiada-para-o-lts.md)).
- **S6 fechado no THIR eval (2026-11-29).** `make thir-parity` fecha **281/281 `same`**,
  0 `gap`, 0 `divergence`; builtins de valor, `Bytes`, namespaces nativos (`Int`/`Float`,
  `math`, `io`, `os`, `time`, `fs`, `digest`, `regex_engine`), iterador de usuário e
  `--sandbox` aplicado pelo avaliador. **S7 entregue em 2026-11-30**: harness/relatório
  (`281/281` avaliador + `101/101` refusal + `11/11` deferred), ledger com a entrada gênese,
  robustez de payload e fuzz smoke (207 casos/0 divergências). **S8** entrega o smoke por PR,
  o soak diário na branch `soak` e o `make thir-eval-status` do G2 contínuo; o runner diário é
  `tools/soak_daily.sh` + timer local (`make soak-install`) enquanto o workflow não chega ao
  `main`. A F4 pode começar em paralelo.
- **F5 precisa da ponte AST JSON.** Sem ela, o checker Python não tem o que consumir e o
  front fica pinado; a fase não congela.
- **F4 e F3 podem andar em paralelo** (ambas consomem THIR), mas F4 depende de F3 ser um
  oráculo confiável.
- **F6 é o maior risco.** Se escorregar, o Nível 1 do self-host já está entregue e o Python
  só não foi totalmente aposentado.

### Condução da F4 (2026-12-04)

A F4 é uma fase de meses: nove fatias, cada uma com um compilador que cresce por cima da
anterior. A condução foi fechada antes da S1 para o handoff não depender de memória:

- **Uma subissue por fatia, sessão nova por fatia, sequencial.** S2–S6 editam o mesmo
  artefato (o writer C, a tabela de suporte e a chave de cache), então sessões paralelas
  compram calendário e pagam em conflito e drift de contrato. A subissue carrega o contrato
  (escopo, aceite numérico, recusas esperadas, arquivos, dependência, estado do emissor);
  a sessão seguinte começa por ela e pela página de estado.
- **PR por fatia (ou por parte) direto em `dev`, por squash, sem branch de integração.**
  Cada fatia termina com `dev` verde e recusa explícita para todo nó ainda não suportado,
  porque `E4001` é o contrato. Converge por PR, modo completo nas fatias de risco (S1, S2,
  S4, S5, S6, S8, S9) e leve nas de escala (S3, S7); o fechamento de fatia ganha um re-check
  curto contra o contrato.
- **Estado do emissor versionado.** `docs/tech/f4-emissor.md` (tabela construto → estratégia
  → estado) e `tests/c_backend/coverage.json` (ledger de cobertura, `make c-coverage`,
  monotônico) são os artefatos que a sessão nova lê antes de escrever código.
- **Parâmetros fechados:** bootstrap **comportamental** (ADR-0171 §10), G2 **7 dias + 2 h**
  (ADR-0159), matriz **gcc ≥ 11 / clang ≥ 14** (ADR-0171), freeze do backend no G3
  ([ADR-0173](adr/0173-congelamento-do-backend-no-g3.md), `loxia_core/backend/**` + driver,
  `--emit=ll` depreciado até o G5).
- **A escada de cobertura é o indicador:** 17 → 21 → 26 → 31 construtos (30% → 58% → 90% →
  100% do corpus), não semanas.

| Fatia | Entrega | Aceite | Estado |
| --- | --- | --- | --- |
| S1 | payload THIR v1 + driver + `--emit=c` (recusa) | payload canônico byte a byte; recusa `E4001`; cache e determinismo | entregue (PR #420) |
| S2 | ABI + núcleo do emissor + harness de verificação | 1º caso byte-idêntico; 17 construtos; cobertura medida (30% emitido → S4) | entregue (PR #424) |
| S3 | interpolação, ternário, optionais/união/`Any`, `Bytes` (namespace estreito), `R1009`, bordas numéricas | 21 construtos; casos S3-only emitidos; UBSan e `-O0`/`-O2` | entregue (PR #426) |
| S4a | containers, indexação, métodos de valor, `for-in`, `is`/`as`, destructuring de tupla | 25 construtos; 209/434 idênticos = 105 emitidos + 104 front-end; 0 divergências | entregue (PR #436) |
| S4b | funções, closures, cells, retorno, `match`, ABI de chamada | 26 construtos; 250/434 idênticos = 146 emitidos + 104 front-end; 0 divergências | entregue (PR #437) |
| S4c | genéricos, variádicos e spread; `and`/`or` heterogêneo (#438) | casos S4-only polimórficos emitidos; 262/436 idênticos = 158 emitidos + 104 front-end; 26/31; 0 divergências | entregue (PR #440) |
| S5a | classes núcleo: campos, `init`, métodos/vtable, `this`, valor de classe, bound method | 27 construtos; 292/436 idênticos = 188 emitidos + 104 front-end; 0 divergências | entregue (PR [#449](https://github.com/loxia-lang/loxia/pull/449), [#443](https://github.com/loxia-lang/loxia/issues/443)) |
| S5b | herança, `super`, classes locais | 27 construtos; 309/436 idênticos = 205 emitidos + 104 front-end; 0 divergências | entregue (PR [#450](https://github.com/loxia-lang/loxia/pull/450), [#444](https://github.com/loxia-lang/loxia/issues/444)) |
| S5c | enums, `Result`/`BytesError`, `match` de variante | 28 construtos; 322/436 idênticos = 218 emitidos + 104 front-end; 0 divergências | entregue (PR [#451](https://github.com/loxia-lang/loxia/pull/451), [#445](https://github.com/loxia-lang/loxia/issues/445)) |
| S5d | interfaces (itab, defaults, `is`/`as` `J<id>`) | 29 construtos; 330/436 idênticos = 226 emitidos + 104 front-end; 0 divergências | entregue (PR [#454](https://github.com/loxia-lang/loxia/pull/454), [#446](https://github.com/loxia-lang/loxia/issues/446)) |
| S5e | classes genéricas monomorfizadas | casos genéricos emitidos; sem marcador novo | entregue (PR [#458](https://github.com/loxia-lang/loxia/pull/458), [#447](https://github.com/loxia-lang/loxia/issues/447)) |
| S5f | família `#388` (slot tipado que começa `nil`, redeclaração global) | casos `#388` emitidos ou recusa declarada | entregue (PR [#461](https://github.com/loxia-lang/loxia/pull/461), [#448](https://github.com/loxia-lang/loxia/issues/448)) |
| S5g | união de instâncias (ponteiro dinâmico, `interfaces.lx`) | 29 construtos; 341/439 idênticos = 237 emitidos + 104 front-end; 0 divergências | entregue (PR [#465](https://github.com/loxia-lang/loxia/pull/465), [#462](https://github.com/loxia-lang/loxia/issues/462)) |
| S6 | erros, `try`/`finally`, R1000–R1016, entry `Result` | 31 construtos; 379/439 idênticos = 275 emitidos + 104 front-end; 0 divergências | entregue (PRs [#470](https://github.com/loxia-lang/loxia/pull/470), [#478](https://github.com/loxia-lang/loxia/pull/478), [#481](https://github.com/loxia-lang/loxia/pull/481); issue [#469](https://github.com/loxia-lang/loxia/issues/469) em revisão) |
| S7 | runtime, GC (varredura conservadora, sem `lox_keep`), host calls, valores nativos, regex | contratos de heap/GC/pilha/rooting/determinismo no C verdes; 468/475 idênticos = 324 emitidos + 144 front-end; 7 recusas declaradas | entregue (S7a–S7e; [#484](https://github.com/loxia-lang/loxia/issues/484), [#493](https://github.com/loxia-lang/loxia/issues/493)) |
| S8 | bootstrap stage0/1/2 | stage1 ≡ stage2 nos três canais | entregue (S8a–S8c; [#626](https://github.com/loxia-lang/loxia/issues/626), PRs [#628](https://github.com/loxia-lang/loxia/pull/628)/[#630](https://github.com/loxia-lang/loxia/pull/630), issue [#631](https://github.com/loxia-lang/loxia/issues/631)) |
| S9 | G1–G4/G5 | G1–G2 formalizados, default no G3, docs/freeze no G4, remoção no G5 | aberta ([#632](https://github.com/loxia-lang/loxia/issues/632)); [#338](https://github.com/loxia-lang/loxia/issues/338) fecha só no G5 |

A S3 antecipou para **21** os quatro construtos que a escada previa no S4; a contagem de
S4–S6 precisa de re-baseline na abertura de cada fatia — o indicador é o ledger medido,
não a linha da tabela.

A **S5** foi dividida em **seis PRs sequenciais** em 2026-12-08
([#441](https://github.com/loxia-lang/loxia/issues/441)) — classes núcleo, herança/local,
enums, interfaces, classes genéricas e `#388` — porque um único PR não cabe em review
convergente e as partes editam o mesmo `emit.lx`. A ordem é a da tabela; cada PR termina com
`make c-measure SLICE=S5x` (ledger monotônico), **`lox-converge` completo** e PR em inglês
para `dev` por squash, **sem automerge**. A S5g fecha a união de instâncias; a **S6** foi
dividida em quatro fatias (entry, classes sintéticas, `try`/`raise`/`finally` e a evidência
S6d) e fecha **31/31** construtos na medição S6.

A **S8** fechou em 2026-12-18 ([#626](https://github.com/loxia-lang/loxia/issues/626)): a
S8a (stage0 → C0 → stage1, PR [#628](https://github.com/loxia-lang/loxia/pull/628)), a S8b
(stage2 e equivalência, PR [#630](https://github.com/loxia-lang/loxia/pull/630)) e a S8c
(evidência de fechamento, [#631](https://github.com/loxia-lang/loxia/issues/631)) entregam
o bootstrap comportamental — a suíte classifica **475 casos = 324 emitidos + 144 front-end +
7 recusas declaradas** e compara stage0 ≡ stage1 ≡ stage2 nos 331 emitidos/recusa (340
payloads) e em 10 payloads de protocolo `E4001`/`E4002`, com 648 binários contra o tree
(I1), 31/31 construtos, 0 divergências, com default de 512 MiB intacto e teto de 1 GiB só do
bootstrap (a [#488](https://github.com/loxia-lang/loxia/issues/488) consome a medição de
heap). O **G3** continua aberto (`run`/`build` ainda no backend Python) e a **S9**
([#632](https://github.com/loxia-lang/loxia/issues/632)) assume G1–G4/G5, a troca de default
no G3, o ledger/status final, os docs de freeze e a remoção do G5; a
[#338](https://github.com/loxia-lang/loxia/issues/338) fecha só na S9/G5.

A primeira fatia da S9, a **S9-634** ([#634](https://github.com/loxia-lang/loxia/issues/634)),
alinhou o emissor C ao lowering de referência no slot `Any` com atribuição definitiva:
**470/475 idênticos = 326 emitidos + 144 front-end, 5 recusas declaradas, 31/31, 0
divergências**; os dois casos `LEVELS` saíram de `DECLARED_REFUSALS` e o bootstrap reproduz
payload `bab9a4b3…`, C0 `ed755255…` (6.130.623 bytes), 652 binários e digest de equivalência
`5cddcf13…`. Em seguida, a **S9-462** ([#462](https://github.com/loxia-lang/loxia/issues/462))
fechou o `for-in` de iterável de usuário no emissor C (`iter()`/`next()` pelo tipo estático,
payload opcional desembalado sem panic, slot/célula por iteração e `break`/`continue` com
os labels do laço; o lowering Python de referência ganhou a pilha de laço ausente em
`_for_instance`), com medição única **472/475 idênticos = 328 emitidos + 144 front-end, 3
recusas, 31/31, 0 divergências** e bootstrap reproduzindo payload `7a000f39…`, C0
`98583304…` (6.171.609 bytes), 656 binários e digest de equivalência `223b7fe1…`. E depois,
a **S9-635** ([#635](https://github.com/loxia-lang/loxia/issues/635)) representa o tipo
bottom `-> Never` (raise-only, #513) no emissor C — `neverType()` com kind `never`, bloco
terminado na chamada divergente, referência `(void)` no slot de inicializador `Never` e
coerção devolve o zero da representação alvo; método/interface/genérico/parâmetro/campo/builtins/controle
pinados pelos fixtures `never_edges.lx` e `never_global_*.lx` —, com `never_raise.lx` fora de `DECLARED_REFUSALS` e medição única
**473/475 idênticos = 329 emitidos + 144 front-end, 2 recusas, 31/31, 0 divergências**. As
duas recusas restantes são classe genérica local (#636) e captura de função genérica local
(#637); o `Never` (#635) segue `PENDING` até o G3, porque o backend Python congelado de
`run` ainda recusa o tipo (ADR-0173).

### Triagem de issues vs freeze (2026-12-02)

O [ADR-0167](adr/0167-congelamento-do-interpretador-e-cobertura-1-4.md) congela a superfície
na 1.4; issue que peça feature nela não entra no Python. A disposição de cada uma fica
registrada aqui para a fila não prometer o que a fase não entrega:

| Issue | Pedido | Disposição | Fase |
| --- | --- | --- | --- |
| [#320](https://github.com/loxia-lang/loxia/issues/320) | `mod.Type` em posição de tipo | aberta; gramática no front, resolução no checker | F5 + F6 |
| [#322](https://github.com/loxia-lang/loxia/issues/322) | pré-declaração de campos e assinaturas | aberta; só depois da paridade (mudança de aceitação) | pós-F6 |
| [#353](https://github.com/loxia-lang/loxia/issues/353) | import do módulo raiz | B (docs/scaffold) agora; A/C no loader | pós-F5 |
| [#378](https://github.com/loxia-lang/loxia/issues/378) | `loxia test` no THIR | espera a exceção declarada do ADR-0168 §4 | F5 |
| [#386](https://github.com/loxia-lang/loxia/issues/386) | cast `Any` → container parametrizado confia no tipo estático (I1/I3) | adiada; witness de elementos nos três motores ([ADR-0170](adr/0170-witness-de-containers-adiado.md)) | pós-F5/F6 |
| [#413](https://github.com/loxia-lang/loxia/issues/413) | atribuição definitiva para devolver os casos seguros do slot `Any` local | entregue (#512 no checker, #634 no emissor C); leitura tipada desembala depois do `E3029` | 1.4/F4 |

A 1.4 também pagou uma exceção de soundness que **não** é adiamento: a #403 (nomes de módulo
nativo no escopo global e slot `Any` local em posição tipada) foi corrigida antes do F4, com a
reserva no checker ([ADR-0172](adr/0172-nomes-de-modulo-nativo-reservados.md), `E3014` nos três
motores); a recusa conservadora do slot local (`E4001`) foi removida para o slot com
atribuição definitiva na S9-634 (#634), restando o `E3029` do checker e `T?` explícito.
A #390 (ABI) também
saiu da fila de dívida: o header é a fonte única e o gate é `tests/test_abi.py` (§2 do
[ADR-0171](adr/0171-f4-emite-c.md)).

## Medição F0 (2026-11-27)

`run` AOT com cache ([#244](https://github.com/loxia-lang/loxia/issues/244),
[ADR-0152](adr/0152-run-aot-aceitacao-flags-e-cache.md)), 8 núcleos físicos, cache limpo,
N=15 por cenário:

| Caso | `--interpret` P50/P95 | cold (runtime frio) | cold (runtime quente, `--no-cache`) P50/P95 | hit P50/P95 |
| --- | --- | --- | --- | --- |
| `examples/fizzbuzz.lx` | 94/97 ms | 1,27 s | 167/169 ms | 100/101 ms |
| `examples/fib.lx` | 96/97 ms | 1,27 s | 169/170 ms | 100/101 ms |
| `bench/cases/loop_sum.lx` | 581/589 ms | 1,26 s | 164/166 ms | 100/101 ms |

O hit paga ~5 ms sobre o interpretado em programa minúsculo (parse + chave + exec) e ganha
~5,8× no `loop_sum`. A primeira execução da máquina paga ~1,1 s das unidades de runtime
(cache por conteúdo, uma vez por versão/toolchain) — acima do gatilho de 1 s do ADR-0149;
registrado como candidato a aquecer o runtime no primeiro `build`/install, não resolvido na
F0. `make bench` continua medindo o interpretador (`--interpret`); `bench/run.py --native`
mede o binário.

## Portões

Um módulo congela quando **todos** valem. O portão é verificável; a data não.

| Portão | Critério | Como medir |
| --- | --- | --- |
| **G1 Paridade** | 100% do corpus declarado em dois blocos: **avaliador** (`LEVELS`+`PENDING`, 281 em 2026-11-30) e **recusas** (`NEGATIVE`+`COMPILE_ERRORS`, 112 = 101 refusal + 11 deferred), byte a byte | `tests/corpus_manifest.py` + `tests/thir_eval_parity.py` (ADR-0159) |
| **G2 Soak** | sinal contínuo: **X dias verdes + Y h de fuzz** (owner; recomendação 7 + 2), com `corpus_hash`/`engine_hash` fixos; sem bloqueio de 28 dias/24 h | `make thir-eval-status` + ledger na branch `soak` |
| **G3 Default** | o substituto é o caminho padrão; o antigo só roda no corpus congelado | flag/engine padrão |
| **G4 Docs** | `spec/garantias.md` + ADR + CHANGELOG registram o congelamento e a cobertura ("linguagem ≤ versão N") | diff de docs revisado |
| **G5 Remoção** | após 2 releases sem rollback, mover para `oracle/` (read-only) ou remover | release notes |

"Congelado" significa **não recebe feature nova**; só bugfix de regressão do núcleo antigo.
O módulo continua rodando o corpus congelado como rede de regressão.

## Indicadores

Não use LOC como progresso. Use:

| Indicador | O que mede | Meta no portão |
| --- | --- | --- |
| `parity_<módulo>` | casos que batem / total | 100% |
| `open_divergences` | divergências abertas | 0, tendência zero |
| `soak_days` | dias verdes consecutivos com os mesmos hashes | X do owner (recomendação 7) |
| `fuzz_hours` | horas de diferencial manual sem diff | Y do owner (recomendação 2) |
| `default_engine` | qual motor `run`/`build` usa | substituto = verdadeiro |
| `python_imports_from_<módulo>` | acoplamento residual | 0 (teste de camadas) |
| `pending` | lacunas declaradas no corpus | ≤ 5% (ADR-0064) |
| `run_latency_p50/p95` | cold/warm do `run` | registrado; cold < 1 s em programa pequeno |
| `golden_coverage` | casos com golden versionado | 100% no portão |

### Painel (scorecard)

Atualize a cada portão; um exemplo no fim de F3:

| Módulo | Substituto | Paridade | Soak | Default | Status |
| --- | --- | --- | --- | --- | --- |
| interpretador | THIR eval (Loxia) | 264/264 | 31 d | sim | 🟢 congelado |
| lowering | compilador Loxia | 240/264 | 9 d | sim | 🟡 em soak |
| front | front Loxia | 310/338 | 2 d | não | 🔴 em paridade |
| checker | checker Loxia | 120/240 | 0 | não | ⚪ não iniciado |

O painel é **manual e datado**; o status real está nas issues. Se o painel e a issue
divergirem, a issue vence.

## O corpus como oráculo

Enquanto o Python não congela, ele é normativo (I1 de hoje). No portão F3:

- cada caso ganha um **golden** com stdout/stderr/exit em bytes;
- o golden do núcleo ≤ N é gerado pelo **Python congelado** (independente);
- o golden de feature nova é **escrito a partir da spec**, nunca gerado pelo motor sob teste;
- atualizar golden é revisão consciente, como o snapshot do [ADR-0129](adr/0129-oraculo-do-front-end.md);
  "consertar para passar" é proibido;
- o diferencial continua como segunda checagem de codegen (THIR eval × compilador).

O `.lx` continua com `# expect:` para humanos; o golden é a camada de máquina. O formato
exato (diretório, JSON por caso, hash de versão) é decidido na F2/F3, mas o princípio acima
não muda.

## Self-host em níveis

| Nível | Definição | Meta |
| --- | --- | --- |
| **1 — self-executing** | front + interpretador + compilador em Loxia; checker Python como serviço de build; Python só no bootstrap | ano 1 |
| **2 — self-hosted** | checker em Loxia; o toolchain se constrói sozinho | ano 2 |
| **3 — reprodutível** | stage0 → stage1 → stage2; stage1 ≡ stage2 | depois de 2 |

"Self-executing" já é uma vitória de credibilidade: o binário roda e compila Loxia sem
Python. "Self-hosted" é o objetivo pessoal; o checker é a conta.

## Riscos e mitigação

| Risco | Sinal | Mitigação |
| --- | --- | --- |
| Port do checker escorrega | F6 sem paridade | Nível 1 entregue; checker Python como build service; issue separada |
| Front pinado pelo checker | F5 não congela | ponte AST JSON antes de F5; round-trip testado |
| THIR vira CFG | nós de fluxo/phi no THIR | THIR é árvore; controle desce para a IR do backend |
| Avaliador estoura a pilha do host antes das 10k chamadas Lox | R1015 cedo demais, ou crash | contador de chamadas Lox no avaliador + limite de host próprio (medido: ~1M frames na reserva de 128 MiB); guarda vira diagnóstico estável |
| Parse do payload domina a latência | caso de 2,4 MB ≈ 0,46 s e ~106 MB | processo por caso (ADR-0159); medição no primeiro relatório; lote só com ADR |
| Tentação da VM | "o REPL precisa ser rápido" | decisão explícita; um interpretador; medir antes |
| Golden drift | expectation muda "para passar" | golden do núcleo gerado pelo Python congelado; diff revisado |
| Cache do `run` erra | binário velho/stale | chave cobre fonte+deps+compilador+flags+plataforma+heap; teste de invalidação |
| Bootstrap quebrado | stage1 ≠ stage2 | stage0/stage1 reprodutível; comparar comportamento antes de bits |

## Ritual de atualização

1. Ao fechar um portão: atualizar o painel, registrar a data, congelar a cobertura no
   `spec/garantias.md` e no CHANGELOG.
2. Abrir a issue da fase seguinte (regra das ~6 semanas do roadmap).
3. Se um risco mudar de ordem, atualizar a tabela de riscos **antes** de mudar o código.
4. Este documento é versionado; mudou a estratégia, muda aqui e no ADR (novo ADR se a
   decisão mudar, não edição do aceito).

## Issues macro

| Fase | Issue | Estado |
| --- | --- | --- |
| F0 | [#244](https://github.com/loxia-lang/loxia/issues/244) `tooling: run compila com cache (AOT) e --interpret` | entregue (2026-11-27) |
| F1 | [#245](https://github.com/loxia-lang/loxia/issues/245) `backend: IR de controle (blocos, phi, cleanup)` | entregue (2026-11-27, [#275](https://github.com/loxia-lang/loxia/pull/275)) |
| F2 | [#270](https://github.com/loxia-lang/loxia/issues/270) `backend: THIR + serialization` | **concluída** (2026-11-28) |
| F3 | [#284](https://github.com/loxia-lang/loxia/issues/284) `loxvm: THIR eval in Loxia` | aberta |
| F4–F6 | — | a abrir no fim da fase anterior |

## Referências

- [ADR-0149](adr/0149-motores-primarios-thir-e-congelamento.md) — a decisão.
- [ADR-0002](adr/0002-tree-walk-como-oraculo.md) — o tree-walk como oráculo.
- [ADR-0065](adr/0065-hir-lite-controle.md) — o gatilho da IR de controle.
- [ADR-0129](adr/0129-oraculo-do-front-end.md) — o snapshot do front.
- [`docs/spec/garantias.md`](spec/garantias.md) — I1–I4.
- [`tests/corpus_manifest.py`](../tests/corpus_manifest.py) — o corpus e os níveis.
