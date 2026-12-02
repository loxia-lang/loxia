# ADR-0159 — Harness de paridade e soak do THIR eval (decisão da #289)

- **Status:** accepted
- **Data:** 2026-11-28
- **Decisores:** Cássio Dalla (dono do projeto) e agente (DSH)
- **Relacionados:** [ADR-0149](0149-motores-primarios-thir-e-congelamento.md) (motores e
  congelamento), [ADR-0157](0157-invocacao-e-distribuicao-do-thir-eval.md) (invocação do
  avaliador), [ADR-0158](0158-json-sem-cap-de-aninhamento.md) (leitor do payload),
  [ADR-0031](0031-backend-nativo.md) (diferencial de três canais),
  [ADR-0064](0064-orcamento-do-corpus.md) (`LEVELS` como promessa do I1),
  [ADR-0133](0133-suite-rapida-in-process-e-xdist.md) (oráculo in-process)
- **Implementação (F3):** `tests/thir_eval_parity.py` (harness + relatório),
  `tests/test_thir_eval_parity.py` (wrapper pytest), `tests/thir_eval/soak.json` (ledger),
  `tests/thir_eval_fuzz.py` (mutador), `tests/test_thir_eval_payload.py` (robustez de THIR),
  alvos do `Makefile` e job de CI.

## Contexto

O [ADR-0149](0149-motores-primarios-thir-e-congelamento.md) coloca o THIR eval em Loxia como
substituto do interpretador na F3, com G1 (paridade 100%) e G2 (soak 4 semanas + fuzz 24 h).
*(Os números do G2 foram substituídos pela emenda de 2026-11-30: sinal contínuo e fuzz
manual — ver Emendas.)* O
harness atual (`tests/corpus_manifest.py`, `tests/inprocess.py`) é Python-in-process e não tem
caminho para executar o avaliador Loxia. A #289 abriu as decisões que faltavam.

Três coisas já estavam decididas e **não** são reabertas aqui: o payload chega ao avaliador por
arquivo temporário em `canonical` com o caminho no argv ([ADR-0157](0157-invocacao-e-distribuicao-do-thir-eval.md) §3);
o leitor não tem cap ([ADR-0158](0158-json-sem-cap-de-aninhamento.md)); e o padrão é **processo
por caso** via `run --engine=thir`, com lote deixado explicitamente para esta decisão
(ADR-0157 §8).

O corpus classificado hoje tem **383 casos**: 271 `LEVELS` + 1 `PENDING` (`LEVELS` é a promessa
do I1 e `PENDING` é lacuna do backend, não do interpretador), 7 `NEGATIVE` e 104
`COMPILE_ERRORS`. Os 111 últimos nunca geram THIR: exercitam o front end Python e o fato de o
CLI recusar antes de chamar o avaliador. Uma decisão precisa dizer o que é "o módulo" para um
**avaliador**, sem transformar recusa de compilação em paridade do loxvm.

## Decisão

1. **G1 tem dois blocos explícitos.** O corpus é o declarado inteiro (383 casos), mas o
   relatório separa:
   - **avaliador**: `LEVELS` + `PENDING` (hoje 272 casos) — todo positivo que o interpretador
     consegue executar; é o bloco que congela o interpretador e o número do scorecard;
   - **recusas**: `NEGATIVE` + `COMPILE_ERRORS` (hoje 111 casos) — rodam por
     `run --engine=thir` só para provar que o CLI recusa antes do avaliador, com o mesmo exit
     65 e os mesmos diagnósticos; não avaliam o loxvm.
   O portão exige **272/272 e 111/111**; nenhum dos dois pode faltar. Os números são um retrato
   do corpus, não a regra: a regra é a classificação do manifesto.
2. **Corpus inteiro desde o primeiro relatório.** Nada de fechar G1 por nível: a primeira
   execução já publica a tabela por nível. L0–L3 (49 casos) é alvo de **smoke**, não de portão;
   o G1 só fecha com os dois blocos em 100%, porque as partes difíceis (closures `l4`, classes
   `l5`, `l6`) são justamente as que um corte adiaria.
3. **Processo por caso, sem lote na F3.** Cada caso é um `run --engine=thir` (o loxvm é o
   subprocesso; o oráculo e o build do payload ficam in-process). Isolamento total, crash
   contido, rust/ctypes sem herança de handle. Lote só com medição e ADR próprio: o gatilho é
   a vazão do fuzz (hoje manual, sem bloco de 24 h — ver Emendas) não caber; ele exigiria
   reset de estado por programa e framing de
   saída (um ABI novo), e não evita o parse do payload, só o spawn.
4. **Um harness, duas superfícies.** `tests/thir_eval_parity.py` é um módulo Python com CLI
   (`--level`, `--filter`, `--json`, `--report`) e exit não-zero em divergência/lacuna/interno;
   `tests/test_thir_eval_parity.py` é um wrapper pytest parametrizado por caso (marcado
   `slow`/`thir-eval`) para xdist. O oráculo é `run_cli("--interpret")` in-process; casos
   `# requires: rust` usam o oráculo em subprocesso (#239); o avaliador é
   `run_cli("run", "--engine=thir", ...)`; `--keep-thir` serve para depurar. Nenhuma
   expectativa é escrita à mão — a comparação é sempre oráculo × avaliador nos três canais.
5. **Relatório com taxonomia fixa.** Cada caso recebe `pass`, `divergence` (stdout, stderr ou
   exit diferente), `gap` (nó não implementado / `not supported by the backend yet` / recusa
   declarada do avaliador), `internal` (crash, payload inválido, timeout) ou `skip` (rust
   ausente). O relatório mostra por caso o canal e o esperado × obtido (diff truncado) e uma
   tabela por nível/bloco; G1 exige zero `divergence` e zero `gap`, e `internal` é sempre bug.
   O primeiro relatório (mesmo vermelho) é anexado à #284/#289 na F3.
6. **Oráculo vivo na F3; golden de máquina no portão G4.** A comparação é contra o tree-walk
   atual; o relatório grava `commit`, hash do corpus e versão do oráculo. O golden normativo
   continua sendo entrega do **portão G4** (o fechamento da F3), gerado pelo Python congelado —
   nunca pelo motor sob teste.
7. **G2 em ledger versionado.** `tests/thir_eval/soak.json` é append-only e versionado, com uma
   entrada por corrida: `run_id`, `date`, `commit`, `corpus_hash`, `engine_hash`, contagens por
   nível/bloco/categoria e a lista de divergências. Uma corrida completa por dia, **N = 28**;
   `soak_days` é a sequência de dias limpos e o portão exige zero divergências abertas por 28
   dias. O runner do soak atualiza o ledger; um teste valida o schema.
8. **Fuzz por mutação de fonte, separado da robustez de THIR.** ~~24 h~~ (o bloco de 24 h foi
   substituído pelo fuzz manual da emenda de 2026-11-30). O mutador parte do
   corpus, aplica mutações determinísticas (seed logado; troca de literal/operador, inserção/
   remoção de statement, aninhamento limitado), mantém só programas que passam no `--check` e
   compara os três canais pelo mesmo harness. Falha é minimizada e vira caso golden no commit
   da correção; a campanha grava uma entrada `kind: "fuzz"` no ledger com seed, duração e
   contagem. Uma suíte **separada** de robustez de payload (k desconhecido, JSON truncado,
   schema errado, tipos errados) exige diagnóstico estável, nunca crash — e não entra no
   contador do I1.
9. **CI: smoke por PR, corpus completo agendado e no portão.** Um caso por nível no PR (como o
   smoke do backend), corpus completo em job agendado e na abertura/fechamento do portão;
   `LOX_REQUIRE_LLVM=1` transforma ausência de toolchain em falha; rust continua `slow`/gate.
   O harness exige o loxvm e o `--engine=thir` (F3) e não roda antes disso.
10. **Limites declarados.** O G1 do loxvm **não** valida o resolver/checker/front end: eles são
    compartilhados (Python) entre oráculo e avaliador; a paridade deles é F5/F6. O modo de
    aceitação do `run --engine=thir` (check estrito do `build` × gradual do `run`) tem que
    coincidir com o do `--interpret` ou a diferença tem que estar declarada (ADR-0152/F0). Casos
    ambient/native-only ficam fora do I1 por definição; o corpus é determinístico.

## Consequências

### Positivas

- Um número honesto para o avaliador (272) e outro para a wiring do CLI (111), sem inflar o
  primeiro com recusas de compilação.
- O relatório por nível desde a primeira corrida mostra o buraco real e evita "verde de mentira"
  em L0–L2.
- Sem ABI de lote: isolamento total e menos risco de estado global no bootstrap.
- O soak fica auditável num ledger versionado, e o fuzz reusa o mesmo harness e vira regressão.
- O golden de máquina não é gerado pelo motor sob teste: a regra do portão G4 é preservada.

### Negativas / custos

- O relatório tem 383 linhas, e 111 delas não exercitam o loxvm — o custo é a transparência.
- Processo por caso paga spawn + parse do payload por caso; o lote fica como dívida medida.
- O primeiro relatório fica vermelho por um tempo (lacunas de nós), e o custo de manter os dois
  blocos verdes cresce com o corpus.
- O ledger diário adiciona commits e disciplina de atualização.
- O fuzz por mutação de fonte é mais raso que geração gramatical; a robustez de THIR cobre outro
  eixo, não a semântica.

### Neutras

- `# expect` continua a camada humana; o golden de máquina é G4.
- O harness usa o cache do `run` para o avaliador; nada novo de distribuição.
- A contagem 272/111 é um retrato: o teste do harness usa a classificação, não o número.

## Alternativas consideradas

| Alternativa | Por que não |
| --- | --- |
| Só `LEVELS` (270) | Deixa de fora o `PENDING`, que o interpretador executa, e a wiring das recusas; subestima o avaliador. |
| 383 como um número só | Mistura 111 recusas de compilação (front end) com 272 casos avaliados; um "383/383" pode esconder que o loxvm não rodou. |
| Fechar G1 por nível (L0–L2/L3) | Adia closures, classes e `l6`, que são o risco real do avaliador. |
| Lote desde o início | Exige reset/framing (ABI nova) e não evita o parse do payload; sem medição, é complexidade paga adiantada. |
| Ledger só em artefato de CI | Não é auditável e some; o G2 contínuo precisa de registro versionado. |
| Fuzz de THIR no mesmo contador do I1 | Robustez de payload não é paridade semântica; misturar esconde as duas coisas. |
| Golden de máquina já na F3 | Gerar golden do motor sob teste é proibido; o G4 define o golden pelo Python congelado. |

## Como verificar

- Harness: corpus completo com **272/272 no bloco avaliador e 111/111 no bloco de recusas**,
  exit não-zero em qualquer divergência/lacuna/interno; primeiro relatório anexado.
- `tests/thir_eval/soak.json`: schema validado, uma entrada por corrida, `soak_days` ≥ 28 e zero
  divergências abertas no portão.
- Fuzz: entrada `kind: "fuzz"` com seed/duração/contagem; toda falha minimizada tem caso golden.
- Robustez de THIR: suíte separada com k desconhecido, JSON truncado/schema errado, sem crash.
- CI: smoke por nível no PR, corpus completo no job agendado e no portão.
- Critérios para revisitar: vazão do fuzz (lote), crescimento do corpus (blocos), e a primeira
  medição de startup/parse por caso (se dominar, volta ao ADR).

## Emendas

- **2026-11-30 — S7: harness canônico, referência das recusas e R1003.** O retrato do corpus
  passou a **393 casos**: `LEVELS` 278 + `PENDING` 3 = **281** no bloco avaliador e `NEGATIVE`
  7 + `COMPILE_ERRORS` 105 = **112** no bloco de recusas. A medição do S7 mostrou que os 112
  não são homogêneos: **101** recusam no front end (exit 65) e **11** produzem THIR porque o
  check estrito do `run` rebaixa erros *lowerable*; desses, 10 batem com o oráculo e 1
  (`undefined_assignment.lx`) respondia R1009 em vez de R1003. A referência do bloco de
  recusas passou a ser o **`build --emit=thir`** (o mesmo `prepare_thir` do
  `run --engine=thir`, sem toolchain): se ele sai 65, o `run --engine=thir` tem que sair 65
  com o mesmo stderr (prova que o avaliador não foi chamado); se ele produz THIR, o caso é
  `deferred` e compara com o oráculo `--interpret`. O relatório mostra as categorias
  `refusal` (101) e `deferred` (11); os dois sub-blocos fecham os 112. O `state.lx` ganhou o
  branch `UNRESOLVED` → R1003; a regressão é
  `test_engine_thir_atribuicao_indefinida_e_r1003`. O harness canônico é
  `tests/thir_eval_parity.py`; `tools/thir_eval_parity.py` fica como shim e `make thir-parity`
  é alias de `make thir-eval`. Exit codes: 0 pass, 1 divergence, 3 gap, 4 internal, 2 uso. O
  wrapper pytest usa o marker `thir_eval`, fora do `make check` e do loop local; os alvos
  próprios são `make thir-eval` (completo, serial) e `make thir-eval-pytest` (xdist).
  `LOX_REQUIRE_LLVM=1` transforma toolchain ausente em falha, não em `skip`.

- **2026-11-30 — S7b: ledger, robustez de payload e fuzz smoke.** O ledger versionado
  `tests/thir_eval/soak.json` (schema 1) ganhou a entrada gênese da corrida 393/393 em
  `f0fbec8` (`soak: false`) e o harness passou a aceitar `--ledger`/`--soak` (append atômico,
  `run_id` `data-commit12-kind-NNN`). ~~A janela N=28 só começa no S8~~ (substituído pela
  emenda de 2026-11-30: G2 contínuo), quando o job diário marcar `soak: true`; `--soak` exige
  o corpus completo e só grava `soak: true` se a corrida
  estiver limpa. `tests/test_thir_eval_soak.py` valida o schema, a consistência das contagens
  e os dias consecutivos. A robustez de payload saiu para `tests/test_thir_eval_payload.py`
  (k/schema desconhecido, JSON truncado, tipos errados e nó desconhecido → `E4001`/`E4002`,
  exit 65, nunca traceback nem `R1008`). O fuzz por mutação de fonte está em
  `tests/thir_eval_fuzz.py` (seed, `--duration`, `--max-cases`, `--ledger`, filtro
  `--check`, minimização por remoção de linhas, entrada `kind: "fuzz"`); o smoke de 60 s
  rodou 207 casos, 96 check-clean e 0 divergências, e virou a entrada `fuzz-001`. ~~A campanha
  de 24 h fica para depois do congelamento~~ (substituído pela emenda de 2026-11-30: fuzz
  manual). O fuzz achou um crash do loader
  (`import` depois de statement virava traceback); o `ModuleError` agora é capturado e vira
  diagnóstico exit 65, com regressão em `tests/test_loader_errors.py`.

- **2026-11-30 — convergência do S7 (pós-merge).** O corpo desta ADR
  (Contexto/Decisão/Consequências) e o "Como verificar" mantêm o retrato 383/272/111 da
  decisão; a regra é a classificação do manifesto e o retrato atual é **393/281/112**
  (`LEVELS`+`PENDING` 281; `NEGATIVE`+`COMPILE_ERRORS` 112, 101 `refusal` + 11 `deferred`). O
  §4 descreve o oráculo in-process e o avaliador via `run_cli("run", "--engine=thir")`; a
  implementação roda o avaliador em **subprocesso** (o filho escreve nos fds do processo) e o
  harness não usa `--keep-thir` (a flag é do CLI, para debug). O `--soak` só grava
  `soak: true` com `pass == total` e zero skips; `make thir-eval-soak` exige
  `LOX_REQUIRE_LLVM=1`; uma recusa 65 não-idêntica é `divergence`, não `gap`.

- **2026-11-30 — S8: G2 contínuo e F4 em paralelo.** O G2 deixa de ser um bloqueio de
  28 dias + 24 h: o soak vira **sinal contínuo** (uma corrida completa por dia na branch
  `soak`, ledger append-only; merge semanal/manual para `dev`) e o fuzz é **manual**
  (`make thir-eval-fuzz FUZZ_SECONDS=N`), com as correções no mesmo ciclo. O owner declara
  o G2 quando a sequência de dias verdes + horas de fuzz que ele definir for atingida;
  `make thir-eval-status` mostra `soak_days`/`fuzz_seconds`; a recomendação inicial é
  **7 dias + 2 h**, revisável. A janela é identificada por `corpus_hash`/`engine_hash`:
  mudar o avaliador ou o corpus zera a sequência. A branch `soak` roda o código congelado
  do início da janela e o merge leva só o ledger. A F4 pode começar em paralelo, desde que
  não toque `loxia_core/thir_eval/**`/`tests/cases/**`/manifesto (ou aceite o reset).

- **2026-11-30 — runner local do soak.** O workflow agendado só é lido do branch default;
  até a próxima release, o runner diário é `tools/soak_daily.sh` (worktree congelado da
  branch `soak`, ledger append-only, push) com o timer de usuário
  `tools/systemd/lox-thir-soak.timer` (`make soak-install`). O primeiro dia já está na branch
  `soak` (commit `0f4ba4c`); quando o workflow chegar ao `main`, o timer local pode ser
  desligado.

- **2026-11-30 — timeout do fuzz não é divergência.** A campanha de 10 min
  (`2026-12-01-22f2af9a6711-fuzz-001`, `--jobs 8 --timeout 3`) gravou 18 achados e **todos**
  eram `internal`/`timeout after 3s`: os 18 casos, reexecutados com folga, batem byte a byte.
  A causa não é o avaliador, é o orçamento — cada caso gasta oráculo + payload + referência
  das recusas (~1–4 s com cache quente, ~47 s no build frio do avaliador) e, com 8 shards no
  mesmo box, um caso honesto passa de 3 s; `std_contracts_pilot` mutado leva 3,85 s quente e
  portanto estoura 3 s de forma determinística. Duas consequências no harness de fuzz
  (`tests/thir_eval_fuzz.py`): (i) um `timeout` é reexecutado com `max(4x, 30 s)` antes de
  virar achado — se passar, era contenção e nada entra no ledger; se sobreviver, é travamento
  real e é gravado como `internal` com o orçamento que o confirmou; (ii) travamento
  confirmado **não** é minimizado (minimizar tempo não reduz a causa e cada tentativa custa o
  orçamento cheio). A entrada `kind: "fuzz"` ganhou o campo aditivo `timeout` (o orçamento por
  caso da campanha), porque sem ele não se audita se o achado é do avaliador ou da máquina. A
  classificação não muda: divergência de canal continua sendo o achado do I1; o ajuste é de
  robustez, não de expectativa.

- **2026-12-01 — endurecimento do soak/fuzz (S8).** Lote de lacunas de ferramenta, sem
  mudar a classificação (divergência de canal continua sendo o achado do I1). Decisão do
  owner: lacuna de S8/fuzz não vira issue, corrige-se no mesmo ciclo.
  - **Seed do fuzz pelo relógio.** Sem `--seed`, a campanha usa `int(time.time())`, loga
    `seed N (timestamp)` e grava o número na entrada. Repetir a mesma seed revisita a mesma
    sequência de casos; era o que fazia 29 min de campanhas parecerem cobertura nova.
  - **Bases com `# requires:` fora do fuzz (#363).** `std_regex/limits.lx` paga o build do
    crate Rust (~49–115 s frio, ~1,4 s quente) e dominava o orçamento sem cobrir semântica
    nova; esses casos continuam na paridade/gate.
  - **Minimização com orçamento de relógio.** `--minimize-seconds` (default 20 s; 0 = sem
    limite) e `minimize(max_seconds=...)`: um achado de ~2 s não trava mais a campanha em
    200 tentativas.
  - **Status lê a `soak` (#343).** `make thir-eval-status` usa o ledger do worktree da
    `soak` (`SOAK_LEDGER`/`SOAK_WORKTREE` para apontar outro) e imprime qual leu; o `dev`
    só vê a corrida no merge semanal.
  - **Corrida parcial não é dia verde (#344).** `--soak`/`--smoke` com skip sai 4;
    `append_ledger` recusa um segundo `soak: true` no mesmo dia; o runner diário define
    identidade git e recupera entrada não empurrada (push antes do `reset --hard`, rebase
    no retry).
  - **Ledger sem corrida órfã (#345).** `pass_equals_total` exige `total > 0` e as entradas
    ganham `ref` (a branch que rodou), porque um `commit` de ref morta não é reproduzível.
  - **Teste do gate alinhado à produção (#348).** O teste importa `soak_days`/`pass_equals_total`
    (a cópia local devolvia a maior streak e mascarava a regra real) e o smoke passa a exigir
    1 `refusal` + 1 `deferred`.
  - **Trace no corpus (#347).** `tests/cases/property_failure_trace.lx` (LEVELS, R1010 de
    `forAll` com a linha `at`) faz o soak diário pegar regressão de stack trace. Retrato
    atual: **395** casos = 283 no bloco avaliador (`LEVELS` 280 + `PENDING` 3) + 112 recusas.
  - **Prosa alinhada (#346).** 28 dias/24 h marcados como substituídos no corpo da ADR e no
    plano; a linha da F4 aponta para a #338.
  - **stdin determinístico no harness.** O oráculo in-process montava `sys.stdin` como
    `StringIO` (sem `.buffer`) e o motor em subprocesso herdava o stdin do fuzzer: um caso
    mutado que lê stdin (`io.readUtf8(--1)` → `io.readUtf8(1)`) respondia
    `io.readUtf8() requires binary standard input.` no oráculo e travava no avaliador,
    virando `internal`/timeout sem nenhum canal divergir. Agora `run_cli` usa um stdin
    binário vazio (`TextIOWrapper(BytesIO)`) e o subprocesso roda com `stdin=DEVNULL`: os
    dois veem EOF e o caso compara determinístico.
  - **Nomes locais no R1011 e R1003 na superclasse (fuzz, 2 h).** A campanha de 2 h
    (`2026-12-01-2f3a5b02cefd-fuzz-001`, seed `1796126436`) achou 7 divergências em
    dois sites: (a) o `tyDisplay` do avaliador lia o nome mangled do tipo
    (`std$jsonrpc$RpcFailure`), enquanto o `ty.display` do checker usa o nome local
    (`_short_name`, `rsplit('$')`) — o R1011 imprimia o nome interno; (b) o
    `declareClass` consultava o registro de classes e dobrava "nome não ligado" em
    `nil`, respondendo R1014 "Superclass must be a class." quando o tree-walk
    avalia a variável e dá R1003. Os dois foram corrigidos no avaliador
    (`values.lx::shortName`, `exec.lx::declareClass`), com regressão de CLI
    (`test_superclasse_indefinida_e_r1003_no_site_da_variavel`,
    `test_cast_para_classe_de_modulo_usa_o_nome_local`) e o caso
    `tests/cases/cast_module_class.lx` em `LEVELS/l6`; o de superclasse fica fora do
    corpus porque o backend recusa herança não resolvida (`E4001`, lacuna declarada).

- **2026-12-01 — motor configurável e lançador de um comando.** O mesmo fuzz passa a mirar o
  **backend compilado** e o dashboard deixa de exigir flags:
  - `--engine native|thir` no harness e no fuzz: `native` roda `run` (default) e compara com o
    oráculo; lacuna declarada (`not supported by the backend yet`) vira `gap` contado, não
    achado, e `PENDING` fica fora das bases; a entrada do ledger ganha `engine` e `gaps`.
  - `--status` funciona com `--jobs > 1`: cada shard escreve `status-<shard>.json` e o pai
    agrega `status.json` a cada segundo (o dashboard lê um arquivo só).
  - `tools/fuzz.py` (e `make fuzz`/`make fuzz-watch`): defaults do projeto (1 h, 8 shards, AST
    depth 2, `fuzz-out/status.json`), stderr em log e `--watch` abrindo o dashboard
    `fuzz_watch` do pacote `tui`; sem o pacote, imprime uma linha de status. O motor continua
    sendo `tests/thir_eval_fuzz.py` — o lançador não duplica lógica.

- **2026-12-01 — fuzz profundo: composição, replay e raízes.** Depois do #367, uma campanha
  de 37 min com o mutador AST (8 shards, ~2 300 check-clean por shard) deu **zero** achados: o
  espaço de uma edição estava coberto. Três mudanças:
  - **Composição e tipos novos.** `mutate` aplica **1..depth** edições (default 2) e, quando um
    tipo não acha alvo, tenta os outros antes de desistir. Entraram `change_handler_type`
    (`except A` → `except B`, muda **qual** erro é capturado), `rename_member` (`.a` → `.b`,
    caminho de propriedade), `duplicate_statement` (redeclaração R1009/R1013) e
    `swap_type_annotation` (`Int` → `Any`/`Float`, promoção/narrowing). `--ast-depth` controla
    a composição.
  - **Replay.** `--replay DIR` roda os `.lx` de um diretório pelo harness **sem mutar**, com a
    mesma confirmação de timeout; o artefato histórico (antes só em `fuzz-out/`, gitignored)
    vira regressão e pode ser anexado ao ledger (`mutator: "replay"`).
  - **Raízes por assinatura.** Cada achado ganha `signature` (canal + primeira linha que difere,
    caminho normalizado para `<case>`) e a entrada do ledger ganha `roots`; a campanha de 2 h
    tinha 7 achados para 2 raízes, e o número agora reflete raízes.

- **2026-12-01 — mutador estrutural (AST).** O mutador de texto (literal/operador/linha,
  1–3 mutações) saturou: a campanha de 2 h fez 70 k casos check-clean e achou 7 divergências
  em 2 raízes, todas a uma mutação de distância. Entra `tests/thir_eval_ast_mutator.py`, que
  usa o parser para localizar nós e **edita a fonte no span dos tokens** (não reemite o
  programa): `negate_condition` (`not (C)`), `unwrap_try` (o erro deixa de ser tratado),
  `rethrow_handler` (`raise <binding>` no handler) e `swap_is_as`. O alvo é o caminho de
  erro, onde todos os achados reais moraram (trace/site/mensagem). A escolha é por campanha
  (`--mutator text|ast|both`, default `text`; `FUZZ_MUTATOR` no make) e a entrada do ledger
  grava `mutator`, para comparar vazão. O filtro `--check` continua: só entra o que o checker
  aceita, então a mutação estrutural precisa produzir programa válido. Medição de 5 min com
  a mesma seed e 4 shards: texto 3541 casos/1612 check-clean/0 achados; AST 1678 casos/1376
  check-clean (82% vs 46%)/**2 achados** — os dois no stringify de método ligado. O
  `swap_is_as` trocou `print(m is fn(...))` por `as`, e imprimir o método expôs `<fn soma>`
  no tree-walk/backend contra `<native fn>` no avaliador; `BoundMethod` com `func != nil`
  agora renderiza `<fn display_name>` (o nativo de lista/mapa/bytes segue `<native fn>`,
  como o oráculo). Regressão: `tests/cases/print_bound_method.lx` em `LEVELS/l5`.

- **2026-12-02 — E3004 deixa de ser recusa do `run` (fatia #375, ADR-0169).** O `run
  --engine=thir` passou a ser gradual: o `build --emit=thir` estrito continua classificando o
  bloco de recusas, mas a execução compara com o oráculo `--interpret` (o tree-walk), porque
  um caso recusado só por E3004 agora roda. Uma recusa real (E1001, E3001, ...) continua
  saindo 65 no oráculo e o avaliador tem que bater. Regressão:
  `test_recusa_estrita_por_e3004_compara_com_o_oraculo`.

## Referências

- #289 (a decisão), #284 (F3), #288 (invocação), #270 (F2)
- [ADR-0149](0149-motores-primarios-thir-e-congelamento.md),
  [ADR-0157](0157-invocacao-e-distribuicao-do-thir-eval.md),
  [ADR-0158](0158-json-sem-cap-de-aninhamento.md),
  [ADR-0031](0031-backend-nativo.md), [ADR-0064](0064-orcamento-do-corpus.md),
  [ADR-0133](0133-suite-rapida-in-process-e-xdist.md)
- [`docs/plano-de-motores.md`](../plano-de-motores.md), `tests/corpus_manifest.py`
