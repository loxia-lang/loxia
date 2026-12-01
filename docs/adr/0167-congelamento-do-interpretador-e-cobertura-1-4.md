# ADR-0167 — Congelamento do interpretador Python e cobertura da 1.4

- **Status:** accepted
- **Data:** 2026-12-01
- **Decisores:** Cássio Dalla (dono do projeto) e agente (DSH)
- **Relacionados:** [ADR-0014](0014-identidade-e-invariantes.md) (I1–I4),
  [ADR-0149](0149-motores-primarios-thir-e-congelamento.md) (motores e congelamento por
  módulo), [ADR-0157](0157-invocacao-e-distribuicao-do-thir-eval.md) (invocação do THIR eval),
  [ADR-0159](0159-harness-de-paridade-e-soak-do-thir-eval.md) (harness e soak),
  [ADR-0160](0160-escopo-e-janela-da-2-0-adiada-para-o-lts.md) (versão congelada no G4),
  [ADR-0166](0166-term-kernel-capability.md) (último ADR antes deste)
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
