# ADR-0163 — Orçamento de pilha do THIR eval, sítios de erro e contratos do G3

- **Status:** accepted
- **Data:** 2026-11-29
- **Decisores:** Cássio Dalla (dono do projeto) e agente (DSH)
- **Relacionados:** [ADR-0149](0149-motores-primarios-thir-e-congelamento.md) (motores e
  congelamento), [ADR-0154](0154-fronteira-do-thir.md) (fronteira do THIR),
  [ADR-0156](0156-sem-desugaring-no-thir.md) (forma v1), [ADR-0157](0157-invocacao-e-distribuicao-do-thir-eval.md)
  (invocação e distribuição), [ADR-0159](0159-harness-de-paridade-e-soak-do-thir-eval.md)
  (paridade e soak), [ADR-0077](0077-limite-de-pilha.md) (limite de pilha),
  [ADR-0089](0089-stack-trace-de-runtime.md) (stack trace), [ADR-0160](0160-escopo-e-janela-da-2-0-adiada-para-o-lts.md)
  e [ADR-0161](0161-parenteses-opcionais-em-if-while.md) (janela da 1.4)
- **Implementação (F3):** `loxia/thir_eval.py` (build/cache do avaliador),
  `loxia_core/thir_eval/` (avaliador em Loxia), `loxia_core/backend/driver.py`
  (`max_call_depth`), `docs/tech/thir.md` (tabela erro → span) e
  `tests/test_thir_stack.py` (calibração)

## Contexto

A F3 constrói o THIR eval em Loxia e o G3 o torna o motor de `--interpret`/`loxia test`
([ADR-0157](0157-invocacao-e-distribuicao-do-thir-eval.md)). Três pontos ficaram abertos no
planejamento e só aparecem quando o avaliador roda de verdade.

**1. Pilha do host.** O contrato da linguagem é **10.000 chamadas Lox** (ADR-0077), e o corpus
tem `f(10000)` (`tests/cases/stack_overflow.lx`, `stack_overflow_caught.lx`). O avaliador é um
programa Loxia: cada chamada Lox custa ~6–10 ativações do **host** (`eval` → `call` →
`execBlock` → ...), e o host conta as próprias ativações contra `LOX_MAX_CALL_DEPTH` (10.000,
define de build) com reserva de 128 MiB. Sem um orçamento próprio o avaliador estoura a pilha
do host bem antes das 10.000 chamadas Lox. Medição de planejamento (2026-11-29, frames com a
forma do avaliador): com o limite elevado, **960.000 frames** rodaram na reserva de 128 MiB
(RSS 104 MB, sem crash) e produziram o `R1015` com elisão de trace. O tree-walk já tem o mesmo
tipo de teto interno (Python elevado a 500.000 frames), e lá o estouro seria um
`RecursionError`, não um diagnóstico — a assimetria é declarada, não nova.

**2. Sítios de erro.** O THIR v1 carrega o `span` mesclado do nó mais os sítios específicos
(`op_span`, `paren_span`, `name_span`, `bracket_span`, `method_span`, `superclass_span`,
`decl_span`) e `Decl.span` (token do nome). O tree-walk usa o **token** do erro; o avaliador
precisa do mesmo `file:line:col` byte a byte (I1). Não há um campo "error_span" por nó.

**3. Flags no G3.** O ADR-0157 §6 exige que `--json`, `--json-lines`, `--error-format≠human`,
`--color=always`, `--sandbox` e `--stdin` sejam implementados ou recusados **por flag**; hoje
elas implicam silenciosamente o tree-walk. O G3 muda o dono da rota interpretada.

## Decisão

1. **Orçamento de pilha do host é interno ao avaliador, com contador de chamadas Lox.**
   - O build ganha um knob interno `max_call_depth` (`loxia_core/backend/driver.py`), que
     substitui `-DLOX_MAX_CALL_DEPTH` **só** no binário que o pedir; o default continua
     `MAX_CALL_DEPTH` (10.000) e o contrato do produto não muda.
   - O avaliador é compilado com **250.000** frames de host (`MAX_CALL_DEPTH` em
     `loxia/thir_eval.py`), 2,5–4,2× o pior caso (10.000 chamadas × 6–10 frames de host), e a
     chave do cache do avaliador inclui
     esse valor (mudar o orçamento recompila).
   - O contrato de **10.000 chamadas Lox** é aplicado pelo próprio avaliador, com contador
     (a partir da fatia de chamadas): a 10.001ª vira `R1015` com o `Decl.span` do chamado e o
     trace, capturável, igual ao oráculo.
   - A guarda: um `RuntimeError` de host que escapar até o topo do avaliador é traduzido para
     `E4001` + `hint: --engine=tree` (exit 65), nunca um panic cru. O avaliador levanta
     `ThirError` para os erros da linguagem, então um `RuntimeError` no topo é sempre falha de
     host.
   - **Calibração:** `tests/test_thir_stack.py` compila um probe com o mesmo knob e exige
     ≥ 120.000 frames hospedados (a forma do avaliador); a calibração ponta a ponta (10.000
     chamadas Lox × k) entra com a fatia de chamadas (`stack_depth_ok.lx`/`stack_overflow.lx`
     no diferencial) e falha se a
     margem cair abaixo de 2×.
   - **Gatilhos para trocar a abordagem** (work-stack de expressões: `eval` iterativo com
     pilha explícita, chamadas ainda recursivas): (a) plataforma suportada com stack utilizável
     < 32 MiB (macOS main thread/Windows); (b) qualquer programa legal dentro do contrato de
     10.000 chamadas que esgote o orçamento do host no corpus ou no fuzz; (c) self-host rodando
     o compilador **dentro** do avaliador. A CEK completa (statements iterativos) só com um ADR
     próprio; ela deixa de ser tree-walk na prática e é a última opção.
2. **Sítios de erro: mapa documentado, sem mudar o schema v1.** O avaliador usa `span` para os
   erros cujo nó começa no token do erro (`TBinary.op_span`, `TCall.paren_span`,
   `TGet.name_span`, `TIndex.bracket_span`, `TClass.superclass_span`, `TSuper.method_span`,
   `TAssign.name_span`, `TMatch`/`TRaise` cujo `span` começa no keyword) e `Decl.span` para
   nomes (`R1013` de campo, variável de `for-in`, declaração do `R1015`). A tabela completa
   fica em [`docs/tech/thir.md`](../tech/thir.md). O diferencial (G1) policia as linhas dos
   nós que o avaliador já executa; as demais são contrato declarado e cada fatia passa a
   exercitá-las. Se um sítio ambíguo aparecer, ele vira um campo **aditivo** na v1 (produtor e
   leitor viajam juntos), com caso golden — nunca um `schema_version` novo por causa disso.
3. **No G3, as flags são implementadas ou recusadas por nome.** `--sandbox`, `--stdin`,
   `--debug` e `--timeout` são requisitos do G3 (o avaliador aplica a política de sandbox ao
   programa, lê o payload antes dela; `--timeout` já é do processo). `--json`, `--json-lines`,
   `--error-format ≠ human` e `--color=always` podem ser recusadas com diagnóstico por flag
   até a F4/F5, mas **nunca** redirecionadas em silêncio para o tree-walk. `--interpret`
   continua sendo alias do tree-walk até o G3; depois, do THIR eval.
4. **A janela da #291 fechou antes do congelamento.** A sintaxe entrou no `dev` (`add6745`,
   ADR-0161), os snapshots e o corpus já a incluem, e a versão congelada no G4 é **1.4**
   (ADR-0160). Não há trabalho de sintaxe pendente para o G1/G2.

## Consequências

### Positivas

- O avaliador cumpre o contrato de 10.000 chamadas no corpus sem máquina de estados explícita,
  mantendo o código recursivo e legível; o custo é um knob interno e um contador.
- A calibração é um teste, não uma promessa: o teto do host fica medido e a margem policiada.
- O mapa erro → span vira contrato documentado; um erro novo do avaliador tem onde se ancorar
  sem abrir o schema.
- As flags do G3 não mudam de motor sem avisar, e a quebra é declarada no CHANGELOG quando
  chegar.

### Negativas / custos

- O binário do avaliador tem 250k frames estáticos (`lox_frames`, ~10 MB de BSS) e depende da
  reserva de 128 MiB; em plataforma com stack menor o gatilho (a) obriga o work-stack.
- Um programa patológico (aninhamento de expressão × profundidade) pode esgotar o host antes
  das 10.000 chamadas; a guarda vira `E4001` + `--engine=tree` e a calibração só cobre a forma
  representativa — a diferença é declarada, não medida caso a caso.
- O mapa de sítios precisa ser mantido a cada nó novo; o diferencial pega, mas o ciclo é mais
  longo que um campo no modelo.
- A tabela aditiva da v1 (se necessária) mexe em produtor e leitor ao mesmo tempo; snapshots
  do THIR são regenerados.

### Neutras

- `--debug` continua recusado na rota `thir` até os checks de overflow entrarem; a recusa é
  explícita.
- O knob não aparece no `--help` público (é interno do build do avaliador).

## Alternativas consideradas

| Alternativa | Por que não |
| --- | --- |
| Work-stack de expressões já na S2 | Custo de ~1 fatia (máquina de fases por nó) para um teto que o Linux hospeda com 2,5–4,2× de folga; fica como gatilho declarado, não como trabalho especulativo. |
| CEK completo | Zero recursão de host, mas é a maior implementação, a mais lenta, e beira a VM que o plano veta; só com decisão própria se o self-host rodar dentro do avaliador. |
| Não elevar o limite do host | O corpus tem `f(10000)`; o avaliador falharia no G1 antes do contrato da linguagem. |
| Contar frames do host no avaliador | Não há como ler a profundidade do host na linguagem; o contador de chamadas Lox + a guarda no topo cobrem o contrato e a falha de host. |
| `error_span` em todo nó agora | Muda o schema v1 na véspera da F3 e regenera snapshots; o mapa documentado resolve os sítios conhecidos e o aditivo fica para o caso ambíguo. |
| Manter as flags implicando o tree-walk no G3 | Redirecionamento silencioso de motor, exatamente o que o ADR-0157 §6 proíbe. |

## Como verificar

- `tests/test_thir_stack.py`: probe com a forma do avaliador hospeda ≥ 120.000 frames com o
  knob; a chave do cache do avaliador inclui o orçamento.
- `uv run main.py run --engine=thir` nos casos L0/L1 e nos de erro aritmético: três canais
  iguais ao oráculo (S1) e, a partir de S4, `f(10000)` → `R1015` catchable com o trace igual.
- `tests/thir_eval_parity.py` (S7) exige zero divergência; um sítio de erro errado aparece como
  `divergence` de stderr.
- `make check` e `make docs-fresh` verdes; `tests/test_thir_docs.py` garante que todo nó do
  modelo aparece em `docs/tech/thir.md`, e o diferencial exercita as linhas de erro à medida
  que cada fatia chega.

## Referências

- #284 (F3), #288/#289 (invocação/harness), [ADR-0077](0077-limite-de-pilha.md),
  [ADR-0089](0089-stack-trace-de-runtime.md), [ADR-0149](0149-motores-primarios-thir-e-congelamento.md),
  [ADR-0154](0154-fronteira-do-thir.md), [ADR-0156](0156-sem-desugaring-no-thir.md),
  [ADR-0157](0157-invocacao-e-distribuicao-do-thir-eval.md),
  [ADR-0159](0159-harness-de-paridade-e-soak-do-thir-eval.md)
- [`docs/tech/thir.md`](../tech/thir.md), [`docs/plano-de-motores.md`](../plano-de-motores.md),
  `tests/cases/stack_overflow.lx`, `tests/cases/stack_overflow_caught.lx`
