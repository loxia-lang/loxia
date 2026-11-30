# ADR-0164 — Composição do THIR eval: arquivo único até S6 e tipos qualificados

- **Status:** accepted (amended 2026-11-30; implemented)
- **Data:** 2026-11-29
- **Decisores:** Cássio Dalla (dono do projeto) e agente (DSH)
- **Relacionados:** [ADR-0066](0066-orcamento-e-gate-sintatico.md) (gate de sintaxe),
  [ADR-0149](0149-motores-primarios-thir-e-congelamento.md) (motores e congelamento),
  [ADR-0154](0154-fronteira-do-thir.md) (fronteira do THIR),
  [ADR-0163](0163-orcamento-de-pilha-sitios-de-erro-e-g3.md) (pilha/sítios/erros), issue
  [#284](https://github.com/loxia-lang/loxia/issues/284) (F3)
- **Implementação:** `loxia_core/thir_eval/` (split em `errors`/`payload`/`values`/`state`/
  `eval`/`exec`/`call`; ver Emendas), nota em
  [`docs/plano-de-motores.md`](../plano-de-motores.md). A premissa de que o split exigia
  `mod.Type` foi corrigida pelo [ADR-0165](0165-ciclos-de-import.md).

## Contexto

A F3 cresceu por fatias e o avaliador virou um arquivo único:
`loxia_core/thir_eval/main.lx` tem **3.417 linhas**, das quais **~2.195** são a classe
`Evaluator` (payload, avaliação de expressões, execução de statements, chamadas, classes,
enums, `try`/`match` e tipos). O handoff da F3 estipulou reavaliar a composição quando o
arquivo passasse de ~1.800–2.200 linhas, **depois de S3/S4/S6**; o gatilho foi atingido antes
de S6, que ainda acrescenta builtins, `Bytes`, namespaces nativos e sandbox.

A composição desejada é `EvalState` + módulos `errors`/`values`/`eval`/`exec`/`call`, com o
`main.lx` só fazendo payload e entry. O modelo mental “é só distribuir as mesmas linhas em
arquivos diferentes” não fecha na linguagem de hoje por causa da **fronteira de tipos**, não
das linhas.

### O que a linguagem permite hoje

`import a` traz o **valor** do módulo; não traz os **nomes de tipo** das declarações:

| Tentativa | Resultado |
| --- | --- |
| `import moda` + `fn f(c: C)` | `E3005: Unknown type 'C'` |
| `fn f(c: moda.C)` | `E1001: Expect ')' after parameters` (a gramática de tipo não aceita `mod.Type`) |
| `if c is moda.C` / `c as moda.C` | `E1001: Expect expression` |
| `fn f(state: Any)` + `state.get()` | `E3025: Can't access a member of Any; narrow it with is or cast it with as first` |
| `moda.C()` como **expressão** | funciona: construção cross-module é valor, não tipo |

Como toda função/campo exige anotação (`E3004`), uma função movida para `eval.lx` que recebe o
estado do avaliador não tem como escrever o parâmetro: `Evaluator`/`EvalState` não é um nome
visível no outro módulo, e `Any` não deixa acessar membros nem estreitar (o `as` precisaria do
mesmo nome). Duplicar as classes também não resolve: a identidade de classe em Loxia é o
**objeto** (ADR-0044), então um `ListValue` duplicado em outro módulo é outra classe e falha em
`is`/`as`/dispatch dos valores criados no `main.lx`.

Os workarounds disponíveis são piores que o arquivo único:

- mover só funções puras de tipos primitivos (ganho pequeno, o estado continua no `main.lx`);
- trocar o estado por `Map[String, Any]` para poder anotar o parâmetro — cada campo vira
  lookup por string e o avaliador perde a checagem estática inteira;
- concatenar fragmentos em build-time (`#include`) — as mesmas linhas em arquivos diferentes,
  mas sem fronteira verificável, com etapa de geração, formatter/freshness/snapshot confusos;
- dividir agora só com `Any`/callbacks — o avaliador vira service locator, com dezenas de
  funções passadas à mão e recursão mútua entre eval/exec/call impossível de tipar.

### O que `mod.Type` destrava

Com nomes de tipo qualificados em posição de tipo (`values.EvalState` em anotações, campos,
`is`/`as`), o checker resolve o nome qualificado para o **mesmo `Decl`** de classe (com o nome
canônico que o loader já usa). Aí:

```lox
import loxia_core.thir_eval.values as values

fn evalExpr(state: values.EvalState, node: Any) -> Any { ... }
```

é tipável, mantém a identidade de classe e permite distribuir `eval`/`exec`/`call` em módulos
com uma dependência declarada. O total de linhas **não cai** — composição é fronteira, não
contagem —, mas cada arquivo passa a ter um dono e o `Evaluator` deixa de ser uma classe god.

O custo não é só de parser: o `Ty`/`Ref` do THIR e o lowering também precisam carregar a
referência canônica da classe (hoje `is`/`as`/`super` resolvem por **nome** no ambiente), e a
gramática de tipo é gate do ADR-0066 (aprovação humana, orçamento, spec, testes e impacto
LLVM declarado). Por isso `mod.Type` não entra como efeito colateral da F3.

## Decisão

1. **Manter `loxia_core/thir_eval/main.lx` único até o fim de S6**, incluindo builtins,
   `Bytes`, namespaces nativos e sandbox. Não fazer split cosmético intra-arquivo (mover
   métodos para funções livres no mesmo arquivo não reduz LOC nem acoplamento; só churn com
   risco de I1).
2. **`mod.Type` é o enabler declarado do split mecânico**, a ser proposto no gate do
   ADR-0066 com spec, testes e impacto no THIR/lowering. Não é pré-requisito de S6.
3. **Depois de S6**, reavaliar a composição com a paridade do recorte medida: se `mod.Type`
   estiver aceito, o split vira mecânico (`errors`/`values`/`eval`/`exec`/`call` + `EvalState`);
   se não estiver, a decisão volta ao owner e o arquivo único continua documentado.
4. Enquanto o arquivo for único, toda fatia mantém `make check` verde e `make thir-parity`
   como guarda; novas seções ficam no `main.lx` e novas abstrações que atravessem o estado
   exigem ADR próprio.

## Consequências

### Positivas

- S6 fecha sem uma refatoração de 3,4 mil linhas no meio, com a rede de paridade como guarda.
- O split futuro é tipado e mecânico, preservando a identidade de classe e a checagem.
- A decisão fica registrada: o tamanho é dívida declarada, não esquecimento.

### Negativas / custos

- O arquivo passa de ~3,4 mil linhas e a revisão de diffs fica mais cara até o split.
- O `Evaluator` concentra estado mutável; o split depende de uma feature de linguagem que
  ainda não existe.
- `mod.Type` tem custo próprio (parser, checker, THIR, lowering, spec, testes) e não é
  justificado só por este arquivo.

### Neutras

- O total de linhas continua o mesmo depois do split; o ganho é de fronteira e navegação.
- O `make thir-parity` continua sendo o contrato de comportamento nas duas pontas.

## Alternativas consideradas

| Alternativa | Por que não |
| --- | --- |
| Split agora em módulos, sem `mod.Type` | impossível anotar o estado/valores; `Any` não acessa membro e duplicar classes quebra identidade |
| Estado como `Map[String, Any]` para permitir módulos | perde a checagem estática e transforma todo acesso em lookup/cast; pior que o arquivo único |
| Duplicar as classes em cada módulo | duas classes distintas; `is`/`as`/dispatch falham por identidade de objeto |
| Gerar `main.lx` por concatenação de fragmentos | mesmas linhas em arquivos diferentes, sem fronteira de tipo; adiciona geração e confunde snapshots/formatter |
| Fazer o split agora e depois `mod.Type` | retrabalho e risco de I1 sem guarda; a fronteira continuaria sem tipos |

## Como verificar

- `wc -l loxia_core/thir_eval/main.lx` e a divisão por seção registrada neste ADR.
- `make check` e `make thir-parity` verdes em cada fatia até S6.
- No dia do split: `values.EvalState` compila em outro módulo, a paridade do recorte não cai e
  os casos de classe/`is`/`as` continuam verdes (identidade preservada).
- Revisitar quando S6 fechar, quando `mod.Type` for aceito ou quando o arquivo passar de
  ~4.500 linhas sem split (o que vier primeiro).

## Emendas

- **2026-11-30 — premissa corrigida e split executado (#321).** O [ADR-0165](0165-ciclos-de-import.md)
  mostrou que `from mod import T` já cobre anotações, campos, `is`/`as`, aliases e
  genéricos; o bloqueio real era o ciclo de import (`eval` → `call` → `exec` → `eval`),
  agora permitido com ordem determinística e a regra do módulo folha. S6 fechou em
  **281/281 `same`** e o split foi executado em cinco fatias: `errors` + `payload`,
  `values`, `state` (`EvalState` com os 23 campos), `eval`/`exec`/`call` e a guarda
  estrutural. `eval`/`exec`/`call` são mutuamente recursivos e não declaram classes; os
  tipos ficam em `values`/`state`/`errors`/`payload`, fora do ciclo. `main.lx` ficou com
  **145 linhas** (só o entry e o wiring do payload). Nenhuma mudança de comportamento:
  `make check` verde e `make thir-parity` **281/281**. A guarda é
  `tests/test_thir_eval_structure.py`. A verificação original abaixo cita
  `values.EvalState` porque a hipótese era `mod.Type`; no layout final `EvalState` está em
  `state.lx` (importado com `from state import EvalState`). O Context registra 3.417 linhas
  na data da decisão; no fim de S6 o arquivo tinha 4.516 (ADR-0165).

## Referências

- [ADR-0066](0066-orcamento-e-gate-sintatico.md) — gate de sintaxe e orçamento.
- [ADR-0149](0149-motores-primarios-thir-e-congelamento.md) — motores e congelamento.
- [ADR-0154](0154-fronteira-do-thir.md) — `Ref`/`Decl` e a fronteira do THIR.
- [ADR-0163](0163-orcamento-de-pilha-sitios-de-erro-e-g3.md) — orçamento e sítios do avaliador.
- Issue [#284](https://github.com/loxia-lang/loxia/issues/284) — F3, S3/S4/S6.
