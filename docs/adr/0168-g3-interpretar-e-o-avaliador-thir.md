# ADR-0168 — G3: interpretar é o avaliador THIR

- **Status:** accepted
- **Data:** 2026-12-01
- **Decisores:** Cássio Dalla (dono do projeto) e agente (DSH)
- **Relacionados:** [ADR-0149](0149-motores-primarios-thir-e-congelamento.md) (motores),
  [ADR-0157](0157-invocacao-e-distribuicao-do-thir-eval.md) (invocação; §1/§2/§6/§7),
  [ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md) (congelamento na 1.4),
  [ADR-0159](0159-harness-de-paridade-e-soak-do-thir-eval.md) (harness),
  [ADR-0160](0160-escopo-e-janela-da-2-0-adiada-para-o-lts.md) (versão congelada)
- **Implementação:** [`../../loxia/cli_commands.py`](../../loxia/cli_commands.py),
  [`../../loxia/cli_args.py`](../../loxia/cli_args.py),
  [`../../loxia/test_runner.py`](../../loxia/test_runner.py),
  [`../../loxia/mcp.py`](../../loxia/mcp.py), `tests/runner.py`,
  [`../spec/garantias.md`](../spec/garantias.md) e o `CHANGELOG.md`

## Contexto

O [ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md) congelou a linguagem na
1.4 e deixou o **G3** como a única mudança de comportamento pendente: "interpretar" passa a
ser o avaliador THIR (`loxvm`), e o tree-walk fica só como oráculo congelado. O
[ADR-0157](0157-invocacao-e-distribuicao-do-thir-eval.md) já tinha fixado a forma:
`run --engine=native|thir|tree`, sem comando novo, com recusa por flag (nunca redirecionamento
silencioso) e REPL no tree-walk até a F5.

O harness G1 está verde (396/396) e o soak/fuzz fecharam; o que faltava era mover o default
da superfície **interpretada** sem transformar os testes diferenciais em comparações
thir × thir (o risco real: um teste que perde o oráculo sem ninguém notar).

## Decisão

1. **`--interpret` é o avaliador THIR.** O flag vira alias de `--engine=thir`; combinar
   `--interpret` com `--engine` continua erro. `run prog.lx` sem flag continua **nativo**
   ([ADR-0149](0149-motores-primarios-thir-e-congelamento.md) §1).
2. **O tree-walk só roda com `--engine=tree`.** Ele é o oráculo congelado; o REPL fica nele
   até a F5 (exceção declarada, [ADR-0157](0157-invocacao-e-distribuicao-do-thir-eval.md) §7).
3. **As flags que implicam interpretação caem no avaliador e são recusadas por nome**
   ([ADR-0157](0157-invocacao-e-distribuicao-do-thir-eval.md) §6): `--json`, `--json-lines`,
   `--error-format` ≠ `human`, `--color=always` e `--debug` saem com `exit 2` e a dica
   `use --engine=tree`. `--sandbox` é aplicado pelo avaliador e `--stdin` é do front end —
   os dois funcionam no THIR.
4. **`loxia test` e o `run` do MCP ficam no oráculo congelado** até a F5, como exceções
   declaradas: o runner de testes não exige anotações (o check estrito recusaria `E3004`) e o
   MCP precisa de `--json` estruturado, que o avaliador ainda não implementa. Ambos passam a
   dizer `--engine=tree` explicitamente — nada de fallback silencioso.
5. **O oráculo dos testes passa a ser explícito.** `tests/runner.py`, a suíte oficial, a
   determinismo, o backend e o harness de paridade/fuzz agora chamam `--engine=tree`; um teste
   que queira o avaliador diz `--engine=thir`.
6. **A superfície interpretada passa a exigir o extra `llvm`.** Sem `llvmlite`/`cc`/`libgc`,
   `--interpret`/`--engine=thir` recusam com `E4004` e a dica `--engine=tree`; é a quebra
   declarada no `CHANGELOG.md` (a mesma que o [ADR-0157](0157-invocacao-e-distribuicao-do-thir-eval.md) §4 antecipou).

## Consequências

- Um programa sem anotações que rodava com `--interpret` agora sai 65; a alternativa
  documentada é `--engine=tree` (oráculo) ou anotar.
- `run --json`/`--color=always`/`--error-format`/`--debug` passam a exigir `--engine=tree`
  até o avaliador implementá-los.
- Os testes diferenciais ficam mais explícitos: cada um nomeia o motor que quer, o que impede
  um "oráculo" acidental em thir.
- Fecha o G3; a #284 só fecha com o G4 (já entregue) e este ADR.

## Emendas

- **2026-12-02 — fatia #375 (ADR-0169).** As decisões 3 e 4 são substituídas: o avaliador
  implementa `--json`/`--json-lines`/`--error-format`/`--color` e o `--debug` passa a ser
  recusado por significado (aritmética checada é dos motores compilados); `--engine=thir`
  aceita programas graduais como o tree-walk. O `loxia_run` do MCP deixa de fixar
  `--engine=tree` e passa a rodar no THIR (`--engine=thir`), com o envelope v2; `loxia test`
  continua no oráculo até a issue de follow-up (a instalação do runner é o que segura).
