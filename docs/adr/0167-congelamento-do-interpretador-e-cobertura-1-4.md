# ADR-0167 — Congelamento do interpretador Python e cobertura da 1.4

- **Status:** accepted
- **Data:** 2026-12-01
- **Decisores:** Cássio Dalla (dono do projeto) e agente (DSH)
- **Relacionados:** [ADR-0014](0014-identidade-e-invariantes.md) (I1–I4),
  [ADR-0149](0149-motores-primarios-thir-e-congelamento.md) (motores e congelamento por
  módulo), [ADR-0157](0157-invocacao-e-distribuicao-do-thir-eval.md) (invocação do THIR eval),
  [ADR-0159](0159-harness-de-paridade-e-soak-do-thir-eval.md) (harness e soak),
  [ADR-0160](0160-escopo-e-janela-da-2-0-adiada-para-o-lts.md) (versão congelada no G4),
  [ADR-0166](0166-term-kernel-capability.md) (último ADR antes deste),
  [ADR-0180](0180-resumos-de-efeito-de-escrita.md) (exceção de precisão P1.1)
- **Implementação:** [`../spec/garantias.md`](../spec/garantias.md) (seção "Freeze"),
  [`../../CHANGELOG.md`](../../CHANGELOG.md), [`../../AGENTS.md`](../../AGENTS.md) §2 e a
  issue [#284](https://github.com/loxia-lang/loxia/issues/284) (F3/G4)

## Contexto

A F3 fechou G1 (paridade **396/396** — 284 avaliador + 112 recusas) e G2 (6,75 h de fuzz,
~127,5 mil casos check-clean pós-correção sem divergência, declarado pelo dono em
2026-12-01). O G4 exige registrar o **congelamento** e a **cobertura** de forma durável:
`docs/spec/garantias.md`, um ADR e o `CHANGELOG.md`, com a versão do congelamento ("language
≤ version N"). O [ADR-0160](0160-escopo-e-janela-da-2-0-adiada-para-o-lts.md) §4 já fixou
**N = 1.4**.

O G3 (fazer o `loxvm` ser o caminho padrão da interpretação) ainda não foi executado; ele é
uma mudança de comportamento, não uma feature: flipa `--interpret`/`loxia test` para o
avaliador THIR e deixa o tree-walk só como oráculo do corpus congelado. Sem registrar o
congelamento agora, o G4 não fecha e a F5 (front end em Loxia) fica sem base explícita.

## Decisão

1. **A linguagem congela na 1.4.** O `language ≤ N` do plano passa a ter **N = 1.4**; features
   novas não entram mais no interpretador Python. O que já está na 1.4 (parênteses opcionais
   de `if`/`while`, #291/[ADR-0161](0161-parenteses-opcionais-em-if-while.md)) continua.
2. **O interpretador e o resolver Python estão congelados.** A partir da 1.4,
   `loxia_core/execution/interpreter.py` e `loxia_core/semantics/resolver.py` (e o checker que
   os acompanha) **não recebem feature nova**: só correção de regressão que mantenha o corpus
   byte a byte igual (I1) e endurecimento sem mudança observável. Feature nova é código
   Loxia (F5+), não uma exceção no oráculo.
3. **A especificação executável é o corpus congelado.** `tests/cases/` + `tests/official/` +
   os snapshots (`thir`, `ll`, `ast`, `oracle`) e a suíte diferencial passam a ser a
   definição normativa da superfície congelada; o tree-walk é a sua implementação de
   referência, não um lugar para crescer.
4. **O G3 é a única mudança de comportamento pendente e não é feature.** Quando ele entrar,
   `--interpret` e `loxia test` passam a rodar o avaliador THIR; `--engine=tree` continua
   disponível como oráculo explícito e o REPL fica no tree-walk até a F5 (exceção declarada
   no [ADR-0157](0157-invocacao-e-distribuicao-do-thir-eval.md) §7). A superfície interpretada
   passa a depender do extra `llvm` — quebra declarada no `CHANGELOG.md`.
5. **Registro.** Este ADR fecha o G4; o `garantias.md` ganha a seção "Freeze (1.4)", o
   `CHANGELOG.md` a nota do Unreleased e o `AGENTS.md` §2 a regra para agentes. O G3 segue
   como issue própria, e a #284 só fecha quando ele também fechar.

## Consequências

- Pedido de feature no interpretador Python passa a ser recusado por padrão (a resposta é
  "isso é F5/F6", salvo regressão).
- O corpus vira o contrato explícito: um caso novo no corpus é uma mudança de especificação,
  não um teste a mais.
- O `--engine=tree` deixa de ser "o motor de hoje" e passa a ser o oráculo congelado; a
  documentação e os testes precisam dizer o motor que querem, nunca herdar o default.
- A F5 (front end em Loxia) pode começar sem renegociar o que é "linguagem congelada".

## Emenda 2026-12-02 — triagem de issues contra o congelamento

O congelamento precisa valer para a fila, não só para o código: uma issue aberta que peça
feature na superfície congelada é uma promessa que a 1.4 não pode cumprir. Toda issue que
toque `interpreter.py`, `resolver.py`, o checker ou a gramática 1.4 passa a ter uma de três
disposições, e só a primeira entra no Python:

| Disposição | Critério | Onde |
| --- | --- | --- |
| **Regressão / hardening** | o corpus continua byte a byte igual (I1) e não há mudança observável; ou é um `--check` limpo que morre em runtime (soundness) | no módulo congelado, com teste |
| **Reescopo** | feature nova ou mudança de aceitação; implementada em Loxia depois da paridade | F5 (front/gramática) ou F6 (checker), com `post-freeze` e milestone |
| **Fechar** | a premissa caiu ou a ausência não dói (gate do [ADR-0014](0014-identidade-e-invariantes.md)); a análise fica em Discussions › Ideas | `wontfix`, com justificativa |

Regras:

1. **Exceção só para soundness.** Programa com `--check` limpo que morre em runtime é o único
   caso que justifica mexer no congelado fora de regressão; ergonomia nunca justifica. Foi o
   caso do `E3028` ([ADR-0165](0165-ciclos-de-import.md)), fechado antes do congelamento.
2. **F6 é paridade, não melhoria.** Mudança de aceitação do checker durante o port quebraria o
   portão de paridade; ela vem depois, no checker Loxia.
3. **Sintaxe nova não entra em Python.** A gramática é do F5; qualquer forma nova passa pelo
   [ADR-0066](0066-orcamento-e-gate-sintatico.md) e é implementada no front Loxia.

Disposições em 2026-12-02: a #320 (`mod.Type`) fica aberta como F5+F6, sem implementação em
Python; a #322 (pré-declaração de campos/assinaturas) fica para depois da paridade do F6; a
#353 (import do módulo raiz) divide docs agora e loader depois do F5; a #378 (`loxia test` no
THIR) espera o F5, conforme a exceção declarada no
[ADR-0168](0168-g3-interpretar-e-o-avaliador-thir.md) §4. O G3, a única mudança de
comportamento prevista neste ADR, fechou no ADR-0168.

## Emenda 2026-12-15 — exceção aprovada de precisão P1.1 (#519)

O dono aprovou explicitamente a fatia P1.1 ([#519](https://github.com/loxia-lang/loxia/issues/519),
[ADR-0180](0180-resumos-de-efeito-de-escrita.md)) como exceção pontual ao congelamento para
**precisão de fluxo**: chamada de usuário provadamente pura não derruba refino de
campo/índice nem de variável capturada/global. A emenda alarga a aceitação de um falso
positivo documentado do ADR-0142 e adiciona o golden
`tests/cases/pure_method_field_refinement.lx` em `l6`, mantendo o resumo estritamente
conservador (nenhum programa aceito hoje é recusado) e o `--check` dentro do ratchet de
1,35×. A exceção fica registrada aqui, com o ADR-0180 e a #519; **não** muda a regra geral:
outras mudanças de aceitação continuam reescopo pós-freeze (F6), e uma fatia futura sem dor
real medida — como P1.4 ([#523](https://github.com/loxia-lang/loxia/issues/523), ADR-0181)
— permanece recusada. O [`../spec/garantias.md`](../spec/garantias.md) registra a exceção na
seção Freeze.

## Emenda 2026-12-17 — fechamento de soundness do cast para parâmetro de tipo (#615)

O dono aprovou no próprio issue [#615](https://github.com/loxia-lang/loxia/issues/615) a
opção 1 para fechar o furo de soundness de `Any as T`: **o checker recusa `x as T` quando
`T` é parâmetro de tipo e `x` não tem exatamente o tipo `T`** (`Any as T`, união → `T`,
`T? as T` e concreto → `T`), com `E3013`. `T as T` continua identidade, sem verificação
dinâmica nova.

### Contexto

`fn cast[T](a: Any) -> T { return a as T }` passava no `--check` porque o checker tratava
`Any → T` como válido. O tree-walk apagava `T` e devolvia o valor por identidade; o backend
monomorfizava `T` para um tipo concreto e emitia um cast checado. Resultado: I1 violado no
repro A (`R1006` no tree contra `R1011` no nativo, mesma linha de erro diferente) e, com
alteração por alias no repro B, o binário nativo estourava (`SIGSEGV`). Sem witness de
runtime para `T` ([ADR-0170](0170-witness-de-containers-adiado.md)), o checker não tem como
verificar o cast; a opção "identidade em todos os motores" consertaria a divergência I1 mas
manteria o type confusion no código nativo, e por isso foi descartada.

### Decisão

1. `_validate_as_target` continua aceitando `TyVar` como alvo sintático, mas
   `visit_as_expr` só preserva `as T` quando a origem é o mesmo `T`; qualquer outra origem
   (`Any`, união/opcional, concreto) recebe `E3013` em vez de virar identidade ou confiar
   na monomorfização.
2. `std/sets.lx` deixa de usar `key as T`. `Map[T, Bool]` não é expressável hoje (`E3009`,
   [ADR-0079](0079-stdlib-t2.md)), então o conjunto mantém `Map[Any, Bool]` para
   pertencimento e passa a rastrear a ordem de inserção em `List[T]`; `add`/`remove`
   atualizam as duas estruturas e `toList` devolve uma cópia. O erro de chave do `Map`
   para `Set[Float].add` continua o mesmo (sem relaxar a regra de chave).
3. Os repros A e B viram casos de erro no `--check`; os três motores (tree, THIR e nativo)
   concordam no exit 65 sem executar. O corpus congelado ganha os casos de regressão e o
   snapshot de diagnósticos é atualizado explicitamente.

### Freeze e aceitação

A mudança é a exceção de **soundness** do próprio ADR-0167: hoje o `--check` limpo morre em
runtime (ou estoura o binário). Ela estreita a aceitação, não abre feature nova; o corpus
existente fica byte a byte igual nos três canais. Sem sintaxe, sem backend/runtime/THIR/ABI,
sem diagnóstico novo (`E3013` reutilizado) e sem mudança no interpreter/resolver congelados.
O [`../spec/semantica.md`](../spec/semantica.md) documenta que `as T` só é identidade para o
mesmo `T`, e o [`../spec/garantias.md`](../spec/garantias.md) registra a emenda na seção
Freeze.
