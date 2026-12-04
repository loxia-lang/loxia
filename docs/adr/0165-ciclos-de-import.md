# ADR-0165 — Ciclos de import entre módulos

- **Status:** accepted (implemented 2026-11-29)
- **Data:** 2026-11-29
- **Decisores:** Cássio Dalla (dono do projeto) e agente (DSH)
- **Relacionados:** [ADR-0073](0073-imports-modulos.md) (imports e módulos),
  [ADR-0164](0164-composicao-do-thir-eval.md) (composição do THIR eval),
  [ADR-0149](0149-motores-primarios-thir-e-congelamento.md) (motores),
  [ADR-0157](0157-invocacao-e-distribuicao-do-thir-eval.md) (invocação do avaliador),
  issue [#320](https://github.com/loxia-lang/loxia/issues/320) (`mod.Type`),
  issue [#284](https://github.com/loxia-lang/loxia/issues/284) (F3),
  issue [#322](https://github.com/loxia-lang/loxia/issues/322) (checker em duas fases)
- **Implementação:** [`loxia_core/loader/loader.py`](../../loxia_core/loader/loader.py),
  [`loxia_core/semantics/checker.py`](../../loxia_core/semantics/checker.py),
  [`loxia/lsp.py`](../../loxia/lsp.py), `tests/test_modules.py`, `tests/test_lsp.py`;
  sem mudança no THIR, no runtime ou no backend.

## Contexto

O [ADR-0073](0073-imports-modulos.md) decidiu que o loader resolve o grafo, **rejeita
ciclo** e produz um programa plano: cada declaração vira `modulo$decl`, imports e
`alias.nome` são reescritos, e as declarações dos módulos entram antes do código do entry.
Módulos só podem conter imports e declarações; os statements `import` **não** chegam ao
programa executado. Consequência importante: em runtime não existe objeto de módulo, nem
inicialização parcial — o modo de falha clássico do import circular do Python não existe
aqui.

O [ADR-0164](0164-composicao-do-thir-eval.md) quer dividir
`loxia_core/thir_eval/main.lx` (4.516 linhas em 2026-11-29, `Evaluator` com ~3.150) em
`errors`/`values`/`eval`/`exec`/`call` + `EvalState`. O grafo de chamadas do `Evaluator` é
mutuamente recursivo por construção:

```
eval → call → callFunc → execStatements → exec → eval
```

Qualquer divisão que tire `eval`, `call` e `exec` do mesmo arquivo cria um ciclo de import.
Sob a regra atual, esse split é impossível — independentemente de sintaxe de tipo.

### Correção factual sobre o bloqueio

O ADR-0164 e [`docs/plano-de-motores.md`](../plano-de-motores.md) afirmam que `import` só
traz valores e que o split exige `mod.Type`. O spike de 2026-11-29 mostrou que **não é
isso**: `from mod import T` já resolve nome de tipo em anotações, campos, `is`/`as`, RHS de
`type`, argumentos genéricos, `List`/`Map`/tupla/função e no backend nativo. O que falta é
apenas a grafia qualificada `mod.Type` (#320), que permanece aberta como ergonomia —
**não** como pré-requisito do split. Este ADR não decide a #320.

### Evidência do spike (2026-11-29)

Patch de 2 linhas removendo o guard de ciclo, revertido ao fim; três motores e a suíte
foram exercitados.

| Caso | Resultado |
| --- | --- |
| Ciclo só de funções, tipos em módulo folha (`valores.lx`) | `--check` 0; tree, nativo e THIR imprimem o mesmo valor; determinístico |
| Ordem achatada | DFS pós-ordem estável (`executor` antes de `avaliador`, entry por último) |
| `class Sub(Base)` cross-módulo no ciclo | `--check` **0**, runtime `R1003 Undefined variable 'Base'` — **falso aceite** |
| `class Sub(Base)` no mesmo arquivo, `Base` depois | mesmo falso aceite — **pré-existente**, não é do ciclo |
| Campo de classe do outro lado do ciclo | `E3003` do checker, antes dos dois motores — rejeição consistente, campos não são pré-declarados |
| Método com parâmetro enum do outro lado | `E3003` — assinatura não é pré-declarada (regra conservadora) |
| LSP no ciclo | diagnostics limpos, hover e definition cross-módulo ok; **rename e references silenciosamente incompletos** |
| Suíte | só `test_ciclo_e_erro` falha (codifica o banimento); determinismo verde |

O falso aceite da superclasse é o risco real: um programa com `--check` limpo morre em
runtime. Ele **já existe** em arquivo único; o ciclo só o torna alcançável pela ordem dos
módulos. Os falsos rejeites de campo/enum são gaps de pré-declaração do checker
([issue #322](https://github.com/loxia-lang/loxia/issues/322)), também pré-existentes.

O bug de LSP é específico de ciclo: quando a declaração está num módulo cujo *closure*
inclui o importador (o caso do ciclo), o caminho rápido local de
[`_rename_target`](../../loxia/lsp.py) encontra o alvo e monta edições só com os tokens do
documento atual, descartando as ocorrências do outro módulo. `semantic_rename` e
`semantic_references` devolvem o conjunto correto (verificado chamando a API diretamente).

## Decisão

Ciclos de import passam a ser **permitidos**, com as regras abaixo.

1. **Ordem determinística.** O loader achata os módulos em DFS pós-ordem: dependências
   antes dos importadores, entry por último. A ordem depende só do texto e da ordem dos
   imports (I3); não há ordem de hash nem de filesystem.
2. **Regra de ordem de declaração (`E3028`).** Em `class X(Y)` e `class X implements I`, a
   declaração de `Y`/`I` tem de aparecer **antes** de `X` no programa achatado. Violação é
   diagnóstico estático (`E3028`), nunca erro de runtime. A regra vale também para arquivo
   único e fecha o falso aceite pré-existente. Implementação no checker, que já visita na
   ordem achatada: guardar as classes/interfaces já visitadas e diagnosticar no token da
   superclasse/interface; o loader não ganha passe extra. A regra de superclasse vale para
   declarações executadas na ordem achatada (topo); uma classe dentro de função é criada na
   chamada, então a superclasse dela não é ordenada por `E3028`.
3. **Regra de composição.** Tipo que atravessa a fronteira de um ciclo mora num módulo
   **fora** do ciclo (folha). No split, `EvalState` e as classes de valor ficam em
   `values.lx`; `eval`/`exec`/`call` trocam funções e métodos, não declarações de tipo
   novas. A regra é documentada e policiada por teste; o caso de campo cross-ciclo continua
   sendo rejeitado até a #322, mas com mensagem dirigida que aponta a folha — não o
   `E3003 Undefined property` genérico.
4. **LSP consistente.** `textDocument/rename` e `textDocument/references` têm de cair no
   caminho semântico quando o alvo tem ocorrências fora do documento (o caminho rápido
   local só vale para locais/parâmetros). Teste com dois módulos em ciclo é obrigatório
   antes do aceite.
5. **Sem mudança de runtime, ABI, THIR ou sintaxe.** Imports continuam apagados no
   achatamento; nenhuma keyword, forma de statement/declaração ou precedência muda; o
   orçamento do [ADR-0066](0066-orcamento-e-gate-sintatico.md) fica igual.
6. **Fora de escopo.** Tipos dos dois lados de um ciclo (exige a #322); reexportação;
   imports lazy por nome como no Python; ciclos envolvendo o entry.

`tests/test_modules.py::test_ciclo_e_erro` passa a teste positivo
(`test_ciclo_de_funcoes_e_permitido`), e o comportamento vira contrato na spec.

## Consequências

### Positivas

- O split do `main.lx` deixa de ser bloqueado por semântica de módulo; `EvalState` e os
  valores ficam no folha e a fronteira é verificada.
- O modelo continua mais simples que o do Python: não há inicialização parcial de módulo
  nem estado de runtime a corromper; o pior caso é um diagnóstico falso, nunca um valor
  silenciosamente errado.
- A regra `E3028` conserta um falso aceite que já existia em arquivo único.
- Nenhum custo para programas acíclicos: o grafo é o mesmo e os imports continuam
  apagados.

### Negativas / custos

- Reverte a decisão "rejeita ciclo" do ADR-0073; a ordem de declaração passa a fazer parte
  do contrato e precisa de spec/teste.
- Exige corrigir rename/references no LSP e adicionar teste de ciclo; sem isso o rename
  quebra código em silêncio.
- Torna alcançáveis os gaps de pré-declaração do checker; a regra do folha os evita no
  split, mas o campo cross-ciclo continua rejeitado (com mensagem dirigida) até a #322, e
  os gaps valem para quem tentar tipos dos dois lados.
- Diagnóstico novo (`E3028`) e regeneração de `docs/spec/erros.md`.
- Mudança de comportamento observável: um programa que hoje falha com `E1001 Import cycle`
  passa a rodar. Entra na spec e no log.

### Neutras

- O total de linhas do avaliador não muda; o ganho é de fronteira.
- Performance do loader é a mesma (o grafo já é percorrido); só o caso de aresta de volta
  deixa de abortar.
- A ordem passa a ser observável apenas por `E3028` e por efeitos de declaração de classe;
  não entra em stdout/stderr.

## Alternativas consideradas

| Alternativa | Por que não |
| --- | --- |
| Manter o banimento e fazer só o split DAG (`values.lx` + `main.lx`) | entrega parcial: move ~1.200 linhas, mas o `Evaluator` de ~3.150 continua inteiro |
| Passar callbacks/`Any` em vez de importar `eval`/`exec` | vira service locator, perde a checagem e foi rejeitado no ADR-0164 |
| Imports lazy por nome, como o Python | não há import em runtime para adiar; introduziria estado e ordem não determinística |
| Concatenar fragmentos em build-time | mesmas linhas sem fronteira verificável; confunde formatter/snapshots |
| Começar pelo checker em duas fases (#322) | não é necessário com a regra do folha; mistura mudança de aceitação do checker com um refactor de 4,5 mil linhas |
| Ordenar declarações topologicamente entre módulos | a ordem das declarações é semântica (criação de classe, herança); reordenar muda o programa |

## Como verificar

- `tests/test_modules.py`:
  - ciclo só de funções com tipos no folha: `--check` 0, tree e nativo com a mesma saída,
    duas execuções idênticas (I3);
  - `class Sub(Base)` com `Base` depois (arquivo único e módulos): `E3028`, exit 65,
    nunca `--check` 0 seguido de `R1003`;
  - classe dentro de função herdando de classe declarada depois: aceita (criada na chamada);
  - campo de classe do outro lado do ciclo: rejeitado com mensagem dirigida que aponta a
    folha (não o `E3003` genérico);
  - `test_ciclo_e_erro` renomeado e invertido.
- `tests/test_lsp.py`: dois módulos em ciclo com diagnostics limpos, hover/definition
  cross-módulo e `rename`/`references` incluindo os dois arquivos.
- `make check` e `make thir-parity` verdes; `tests/test_determinism.py` inalterado.
- Critério para revisitar: se o split precisar de tipos dos dois lados de um ciclo, a #322
  vira pré-requisito; se um programa suportado depender de herança cross-ciclo, a regra
  `E3028` é reavaliada.

## Emendas

- **2026-11-30 — layout do split do THIR eval (#321).** A regra do folha foi honrada com
  `EvalState` em `state.lx`, os valores em `values.lx`, os diagnósticos em `errors.lx` e
  os acessores de payload em `payload.lx`; `eval`/`exec`/`call` são mutuamente recursivos
  e não declaram classes. A menção a "`EvalState` e as classes de valor ficam em
  `values.lx`" na decisão 3 era uma sugestão de layout; a regra é o **tipo fora do
  ciclo**, e ela foi mantida. Nenhuma mudança de comportamento; paridade 281/281.

## Referências

- [ADR-0073](0073-imports-modulos.md) — imports, módulos-arquivo e privacidade `_`.
- [ADR-0164](0164-composicao-do-thir-eval.md) — composição do THIR eval.
- [ADR-0149](0149-motores-primarios-thir-e-congelamento.md) — motores primários.
- [ADR-0157](0157-invocacao-e-distribuicao-do-thir-eval.md) — invocação do THIR eval.
- [ADR-0066](0066-orcamento-e-gate-sintatico.md) — orçamento e gate sintático.
- Issue [#322](https://github.com/loxia-lang/loxia/issues/322) — checker em duas fases.
- Issue [#320](https://github.com/loxia-lang/loxia/issues/320) — nomes de tipo
  qualificados (`mod.Type`), aberta e independente.
