# ADR-0182 — Juízo de tipos e envelope de soundness do checker

- **Status:** accepted
- **Data:** 2026-12-17
- **Decisores:** Cassio Dalla (dono do projeto) e agente (DSH)
- **Relacionados:** [ADR-0010](0010-tipagem-estatica.md),
  [ADR-0014](0014-identidade-e-invariantes.md),
  [ADR-0023](0023-soundness-do-checker.md),
  [ADR-0039](0039-decisoes-tipos-pendentes.md),
  [ADR-0059](0059-i4-check-limpo-compila.md),
  [ADR-0141](0141-soundness-de-fluxo-do-checker.md),
  [ADR-0142](0142-check-por-fases.md),
  [ADR-0144](0144-any-dinamico-exige-estreitamento.md),
  [ADR-0168](0168-g3-interpretar-e-o-avaliador-thir.md),
  [ADR-0170](0170-witness-de-containers-adiado.md),
  [ADR-0173](0173-congelamento-do-backend-no-g3.md),
  [ADR-0179](0179-view-de-cast-de-any.md),
  [ADR-0180](0180-resumos-de-efeito-de-escrita.md),
  [ADR-0181](0181-ponto-fixo-de-laco.md), [`../../TIPOS.md`](../../TIPOS.md),
  [`../spec/semantica.md`](../spec/semantica.md),
  [`../spec/erros.md`](../spec/erros.md),
  [`../tech/checker-rules.md`](../tech/checker-rules.md)
- **Implementação:** [`loxia_core/semantics/check_mode.py`](../../loxia_core/semantics/check_mode.py),
  [`check_result.py`](../../loxia_core/semantics/check_result.py),
  [`check_artifacts.py`](../../loxia_core/semantics/check_artifacts.py),
  [`flow.py`](../../loxia_core/semantics/flow.py),
  [`checker/`](../../loxia_core/semantics/checker/),
  [`loxia/check_report.py`](../../loxia/check_report.py);
  [`tests/test_checker_flow.py`](../../tests/test_checker_flow.py),
  [`tests/test_checker_sweep.py`](../../tests/test_checker_sweep.py),
  [`tests/test_checker_totality.py`](../../tests/test_checker_totality.py),
  [`tests/test_checker_rules.py`](../../tests/test_checker_rules.py)

## Contexto

O código tem as regras; os ADRs têm decisões isoladas; a spec tem o comportamento. Faltava
um único enunciado dos juízos que o checker implementa e do que “aceito”, “rebaixado” e
“rodando” significam. Sem ele, cada issue nova reinventa o vocabulário, e quem lê um
`--check` limpo não sabe exatamente qual promessa recebeu.

As peças já existem, mas estão espalhadas. O
[ADR-0141](0141-soundness-de-fluxo-do-checker.md) fixou a dominância dos refinamentos e a
política de fluxo; o [ADR-0142](0142-check-por-fases.md) criou os quatro `CheckMode`s e os
axiomas de aceitação; o [ADR-0144](0144-any-dinamico-exige-estreitamento.md) tratou `Any` e
o estreitamento; o [ADR-0179](0179-view-de-cast-de-any.md) introduziu views internas para
casts de `Any`; o [ADR-0180](0180-resumos-de-efeito-de-escrita.md) tornou os efeitos de
escrita um resumo conservador. Nenhum deles enuncia, porém, a relação completa entre o
juízo de tipos, a publicação para o THIR e a execução.

O congelamento da 1.4 ([ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md),
[ADR-0173](0173-congelamento-do-backend-no-g3.md)) torna essa lacuna mais urgente, não
menos: o F6 vai portar o checker e precisa de um contrato que o Python cumpra hoje e que
uma implementação em Loxia possa reproduzir.

## Decisão

### 1. Juízos e ambientes

Depois do resolver, um programa é checado com um ambiente léxico `Γ` e um ambiente de
refinamento `ρ`. `Γ` guarda um tipo por sítio de declaração, além dos nomes globais,
das tabelas de classes/interfaces/enums/aliases e dos parâmetros de tipo da função
corrente. `ρ` é um mapa parcial de **caminhos** (binding, captura, `this`, campo ou índice
literal) para tipos refinados. `ρ` não é uma segunda declaração de variável: ele só pode
estreitar o tipo que `Γ` já dá.

Os juízos usados pelo checker são:

- **Síntese:** `Γ, ρ ⊢ e ⇒ T` — a expressão é inferida e publica `T`.
- **Checagem:** `Γ, ρ ⊢ e ⇐ T` — a expressão é checada contra o tipo esperado. O checker
  pode propagar `T` para dentro do nó (listas vazias, lambdas, braços de `match`, chamadas,
  construtores e enums) e só então inferir o tipo; quando não há propagação, infere `U` e
  exige `assignable(T, U)`.
- **Statement:** `Γ, ρ ⊢ s : Γ', ρ'` — `s` cai normalmente com o estado de saída. `return`,
  `raise`, `break` e `continue` encerram o caminho normal: `return`/`raise` terminam o
  fluxo, `break` registra o estado do salto para o laço e `continue` não grava estado
  próprio, ficando com o tratamento conservador do laço. A política de fluxo
  (`transparent`, `fork`, `loop`, `jump`, `terminator`, `isolated`) declara qual desses
  casos cada nó implementa ([`flow.py`](../../loxia_core/semantics/flow.py)).

Toda expressão aceita é publicada pelo ponto de saída único do juízo (`_publish`), usado
tanto por `_check` quanto por `_infer`; os dois não são sistemas independentes. Um
diagnóstico de tipo é emitido no ponto que o causou, e a recuperação local continua com
`ERROR` para evitar diagnósticos em cascata, sem transformar `ERROR` num tipo de programa
aceito.

### 2. Refinamento e dominância

O invariante de dominância é o do [ADR-0141](0141-soundness-de-fluxo-do-checker.md):
um fato `k : T` em `ρ` só vale num ponto se um teste que o estabelece domina esse ponto em
**todos** os caminhos, e se nenhuma operação posterior o invalidou. Não basta o teste
aparecer em um braço ou numa iteração: a saída de um construto é o join dos caminhos que
caem, e o join só preserva um fato garantido por todos os caminhos de entrada.

As consequências operacionais são:

- `if`/`elif`, `match`, ternário e `and`/`or` checam cada braço a partir do estado de
  entrada e juntam os estados que caem; `while`/`for-in` não inventam um refinamento
  garantido pelo corpo; `break` registra o estado do salto para o merge pós-laço e
  `continue` não grava estado próprio, sendo tratado de forma conservadora (sem ponto
  fixo);
- escrita em um caminho, chamada que pode executar código de usuário, captura de `var`
  mutável e mutação de container invalidam os fatos que a operação pode alcançar, com a
  granularidade conservadora do [ADR-0141](0141-soundness-de-fluxo-do-checker.md) e do
  [ADR-0180](0180-resumos-de-efeito-de-escrita.md);
- `try`/`finally` replica as invalidações do `finally` nos estados de `break` gravados, mas não
  reaplica refinamentos estabelecidos só no `finally`, porque eles podem depender do
  caminho de entrada;
- ausência de refino é permitida e conservadora; invenção de refino não é. Um falso
  positivo pode virar issue de precisão; um falso negativo de soundness é bug.

Só o tipo base chega ao runtime. Tipos internos de refino (`LiteralSetTy` e
`CastViewTy`) vivem em `ρ`/nos mapas internos do checker e são apagados antes de
`_publish`, do THIR e do lowering; não viram tipo de armazenamento nem representação de
máquina.

### 3. Aceitação, rebaixa e execução

Os quatro `CheckMode`s e suas propriedades nominais são os do
[ADR-0142](0142-check-por-fases.md), emenda #525:

| Modo | Contextos | `any_consistent` | `missing_annotation` | `blocking` | `lowerable` |
| --- | --- | --- | --- | --- | --- |
| `STRICT` | `--check` estrito, build/`run` nativo, LSP, precheck `test --native` | não | `ERROR` | sim | `ERROR` |
| `RUN` | `run --engine=tree`, `run --engine=thir` | sim | `SILENT` | sim | `DEFERRED` |
| `CHECK_GRADUAL` | `check --gradual`, precheck default do `loxia test` | sim | `WARNING` | sim | `ERROR` |
| `ADVISORY` | REPL | sim | `WARNING` | não | `WARNING` |

O modo sozinho não define a aceitação: o pipeline pode ligar `defer_lowerable` no
reporter (é o que o build/`run` nativo e o precheck de `loxia test` fazem para rebaixar o
erro que o oráculo também levantaria) e `-Werror` pode transformar um aviso em bloqueio.
Chamamos de **política efetiva `π`** a combinação de `CheckMode`, `defer_lowerable` e
`-Werror` que a borda usa. A matriz acima é o ponto de partida; a política usada em cada
execução é a de `CheckDiagnosticPolicy`/`check_report.py`.

Com isso:

- `Aceito_π` é o conjunto dos programas que passam pelo resolver e pelo checker sem
  diagnóstico bloqueante sob `π`. Uma política que defere `lowerable` pode aceitar um
  programa cujo erro estático só aparecerá no runtime; isso é o desenho do
  [ADR-0142](0142-check-por-fases.md), não uma exceção de soundness. Programa aceito não é
  programa que não pode falhar.
- **Rebaixa** é a relação entre um programa em `Aceito_{π_native}` e o contrato tipado que
  o lowering consome: `CheckArtifacts.types`/`storage_types` totais para os nós aceitos,
  instâncias genéricas publicadas, tipos internos de refino apagados, e nenhuma regra de
  tipo re-inventada no backend. Nesse sentido, `Aceito_{π_native} ⊆ Rebaixa`; a relação
  promete que o lowering não encontrará um tipo que o checker não publicou, não que ele
  emitirá código.
- Depois de Rebaixa, o lowering **emite** o artefato ou para em uma recusa declarada. Na
  fronteira de tipos, a única recusa admissível é a lacuna `E4001` (“not supported by the
  backend yet”), como exige o [ADR-0059](0059-i4-check-limpo-compila.md); `E4003`
  (orçamento de monomorfização) e `E4004` (toolchain/ambiente ausente) são limites
  operacionais do compilador, com contratos próprios, não erros de tipo. Um `E4002`
  interno ou um erro de tipo novo depois de um check limpo é violação de I4, não forma
  legítima de recusa.
- A execução é um conjunto separado. Se `Roda_e` significa “o motor `e` inicia a execução
  de `P`”, então `Roda_native ⊆ Aceito_{π_native}`, `Roda_tree` e `Roda_thir` estão em
  `Aceito_{π_run}`, e `Roda_repl ⊆ Aceito_{π_advisory}`. São essas as qualificações de
  “roda ⊆ aceito”: o caminho nativo só executa depois do gate estrito, os oráculos usam
  `RUN`, o REPL usa `ADVISORY`. Não se afirma uma inclusão global entre “qualquer
  execução” e “check estrito”.

O envelope **não** promete terminação, ausência de erro de runtime, divisão por zero,
índice fora dos limites, chave ausente, sucesso de um `Any` dinâmico, efeitos ou aliasing
além do que os ADRs declaram, nem comportamento de capacidade ambiental fora do corpus. A
promessa é sobre a coerência entre os tipos publicados, o lowering e os valores que os
motores representam dentro do contrato; erros que dependem de valor continuam sendo
runtime.

`Any` merece uma frase própria: em modos graduais ele é consistente com qualquer tipo,
mas não é uma prova. Um valor `Any` que alimenta um parâmetro tipado pode ser aceito pelo
checker e falhar no runtime quando o programa fizer um `is`/`as` explícito, com o
diagnóstico de runtime correspondente. `Never` descreve caminho que não retorna
(`raise`-only) e não é um valor armazenável; `<error>` é só recuperação diagnóstica.

### 4. Erro × momento

| Classe | Origem | Desfecho típico | Contrato |
| --- | --- | --- | --- |
| Forma, nome ou escopo | scanner, parser, resolver | exit 65, antes do checker | bloqueia; não chega ao lowering |
| Tipo que o oráculo não observaria | juízo de tipos | `E3xxx`, exit 65 | bloqueia |
| Tipo que o oráculo também observa (`lowerable`) | juízo de tipos | check vira diagnóstico; em política com `defer_lowerable`, vira o mesmo `Rxxxx` do runtime no sítio | é conhecido em tempo estático, mas pode ser adiado para preservar I1; não é buraco |
| Erro dependente de valor | runtime | `Rxxxx`, exit 70 | o checker não promete pegá-lo; a allow-list de `tests/checker_soundness_allow.toml` documenta os casos que dependem de valor |
| Construto sem lowering | backend | `E4001`, exit 65 | lacuna declarada; o checker não deve inventar um tipo para evitá-la |
| Recurso ou ambiente | compilador/runtime | `E4003`, `E4004`, orçamento de pilha/memória | limites operacionais declarados, fora do juízo de tipos |
| Contradição depois de check limpo | lowering/runtime | crash, erro de tipo novo ou divergência I1 | **proibido**; vira bug e regressão, nunca exceção |

“Adiado por I1” nesta tabela significa exatamente a terceira linha: o checker reconhece o
erro, mas, no caminho em que o interpretador é o oráculo, o desfecho tem de ser o mesmo
diagnóstico de runtime no mesmo sítio. Isso é diferente de um erro que só o valor
revela — e diferente de uma lacuna de backend.

### 5. Lacunas conhecidas

O registro abaixo é o retrato de 2026-12-17. Lacunas de soundness, de completude e de
feature não se misturam:

| Caso | Classe | Issue/estado |
| --- | --- | --- |
| Cast de `Any` para container parametrizado sem witness de elementos no runtime | furo de soundness (I1/I3); pode confiar em um tipo que o valor não tem | [#386](https://github.com/loxia-lang/loxia/issues/386), aberta; witness adiado pelo [ADR-0170](0170-witness-de-containers-adiado.md), mutação por view mitigada pelo [ADR-0179](0179-view-de-cast-de-any.md) |
| Campo antecipado e assinatura que depende de enum/alias declarado depois | falso positivo de completude | [#322](https://github.com/loxia-lang/loxia/issues/322), aberta |
| Interseção de interfaces no refino (`is A and is B`) | falso positivo de completude | [#567](https://github.com/loxia-lang/loxia/issues/567), aberta; meet parcial do [ADR-0176](0176-interseccao-de-interfaces.md) |

O corpo de `while`/`for-in` sem ponto fixo é uma limitação de precisão declarada e mantida
pelo [ADR-0181](0181-ponto-fixo-de-laco.md); não há nela um programa aceito que morra por
erro de tipo no corpus policiado. Alias/efeitos/CFG completos continuam fora do escopo
vigente. As recusas `E4001` de construtos sem lowering são lacunas declaradas do backend,
listadas no manifesto do corpus, não furos do checker.

### 6. Índice de regras

O mapa operacional “construção → regra → código → teste → doc” é o índice gerado em
[`../tech/checker-rules.md`](../tech/checker-rules.md). Ele não é fonte normativa: o ADR, a
spec e os ADRs específicos continuam sendo as fontes; o índice existe para que a regra de
um nó ou de um `Ty` seja encontrada em um salto e para que um nó/tipo novo não entre sem
dono. O teste de cobertura descobre o universo de nós `Expr`/`Stmt` e de variantes de `Ty`
(inclusive cada primitivo canônico) a partir das classes, não de uma lista manual, e falha
quando falta uma entrada. IDs são estáveis: a entrada mantém o ID quando a regra muda de
texto ou de módulo, e uma retirada deve ir para `RETIRED_IDS`; o teste rejeita ID ativo
com formato inválido, duplicado ou colidindo com um ID retirado. A disciplina de registrar
a retirada permanece no registro versionado, não numa máquina de histórico.

## Consequências

### Positivas

- “O que `--check` promete” passa a ter um enunciado único, com modo e motor explícitos.
- O F6 pode portar o checker contra um contrato escrito, sem redescobrir as diferenças
  entre aceitação estrita, gradual e de `run`.
- O índice de regras transforma a cobertura de nós/tipos em gate de CI e dá um ponto de
  entrada para “onde está a regra de X?”.
- As lacunas de soundness, de completude e de backend ficam distinguidas por issue e
  classe; nenhuma delas vira “detalhe” implícito.

### Negativas / custos

- O contrato tem uma matriz de políticas; leitores precisam olhar `π` (modo + override +
  `-Werror`), não apenas o nome do modo.
- O ADR é uma fotografia aceita: uma política nova, um motor novo ou um tipo novo exigem
  emenda/decisão própria. O índice é vivo, mas seus metadados ainda dependem de revisão
  humana quando uma regra muda de lugar.
- O índice gerado e o teste de cobertura adicionam arquivos e uma etapa de regeneração;
  um nó/tipo novo passa a custar uma entrada explícita.
- Abrir espaço para “conhecido” não corrige a #386: o witness de containers continua no
  pós-freeze, agora com uma exceção declarada em vez de silenciosa.

### Neutras

- Nada muda em runtime, backend, ABI, sintaxe, THIR ou snapshots; os gates de
  comportamento existentes continuam sendo a evidência executável.
- O índice gerado não substitui os testes que provam cada regra; é um mapa e um gate de
  cobertura estrutural.

## Alternativas consideradas

| Alternativa | Por que não |
| --- | --- |
| Uma prova mecanizada (Lean/Coq) do checker | O custo é desproporcional ao contrato que se quer fixar agora; o código Python está congelado e o F6 precisa de um enunciado portável, não de um teorema que envelhece junto com a implementação. |
| Reescrever as regras num DSL e gerar o checker | Seria uma reescrita da superfície congelada para resolver um problema de documentação; a fonte continuaria sendo o código que o F6 terá de portar. |
| Uma página de spec com todas as regras | Duplicaria ADRs, testes e código e passaria a brigar pela autoria da regra. O ADR fixa o contrato; o índice aponta; a spec descreve o comportamento observável. |
| Manter literalmente `Aceito ⊆ Rebaixa` e `Roda ⊆ Aceito` sem modo/motor | `Roda` no tree-walk ou no REPL não é aceito pelo modo estrito, e a rebaixa admite a lacuna declarada `E4001`. As duas inclusões só são verdadeiras depois de qualificar os conjuntos. |
| Tratar todo `lowerable` como erro bloqueante para “limpar” a aceitação | Mudaria o desfecho do oráculo e violaria I1: o interpretador precisa continuar reportando o erro de runtime no mesmo sítio. |
| Considerar todo refinamento não dominado como suficiente porque o caso é raro | É exatamente o furo que o [ADR-0141](0141-soundness-de-fluxo-do-checker.md) fechou; a ausência de um caso no corpus não é garantia. |

## Como verificar

- [`tests/test_checker_flow.py`](../../tests/test_checker_flow.py): política de fluxo,
  fork/join, saltos e regressões de dominância.
- [`tests/test_checker_sweep.py`](../../tests/test_checker_sweep.py): check limpo não
  esconde erro de tipo de runtime; a allow-list de valor é monotônica.
- [`tests/test_checker_totality.py`](../../tests/test_checker_totality.py): todo nó aceito
  tem tipo/storage type publicados; o contrato para o THIR não tem `None` silencioso.
- [`tests/test_checker_code_coverage.py`](../../tests/test_checker_code_coverage.py),
  [`tests/test_ty_identity.py`](../../tests/test_ty_identity.py),
  [`tests/test_ty_union.py`](../../tests/test_ty_union.py): cobertura de códigos e as
  invariantes de tipos.
- [`tests/test_checker_rules.py`](../../tests/test_checker_rules.py): todo `Expr`/`Stmt` e
  toda variante de `Ty` têm entrada; IDs estáveis; referências de código/teste/doc
  existem; o índice gerado está atualizado.
- `make check` verde, sem alteração de snapshots, corpus ou comportamento. Revisitar o ADR
  quando um `CheckMode`, um motor, um tipo de armazenamento ou a #386 mudar o envelope.

## Referências

- Issues: [#539](https://github.com/loxia-lang/loxia/issues/539),
  [#540](https://github.com/loxia-lang/loxia/issues/540),
  [#386](https://github.com/loxia-lang/loxia/issues/386),
  [#322](https://github.com/loxia-lang/loxia/issues/322),
  [#567](https://github.com/loxia-lang/loxia/issues/567).
- [ADR-0014](0014-identidade-e-invariantes.md) (I1–I4 e portão de admissão),
  [ADR-0141](0141-soundness-de-fluxo-do-checker.md) (dominância e fluxo),
  [ADR-0142](0142-check-por-fases.md) (modos e fases).
- [`../spec/garantias.md`](../spec/garantias.md), [`../spec/erros.md`](../spec/erros.md),
  [`../spec/semantica.md`](../spec/semantica.md).
