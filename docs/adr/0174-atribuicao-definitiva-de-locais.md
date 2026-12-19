# ADR-0174 — Atribuição definitiva para locais

- **Status:** accepted
- **Data:** 2026-12-11
- **Decisores:** Cássio Dalla (dono do projeto) e agente (DSH)
- **Relacionados:** [ADR-0023](0023-soundness-do-checker.md) (soundness do checker e
  inicialização de campos), [ADR-0141](0141-soundness-de-fluxo-do-checker.md) (fluxo do
  checker), [ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md)
  (congelamento e exceção de soundness), [ADR-0045](0045-narrowing-representacao.md)
  (slot `Any` de armazenamento), [ADR-0175](0175-atribuicao-definitiva-de-globais.md)
  (fatia dos globais, #512b)
- **Implementação:** [#512](https://github.com/loxia-lang/loxia/issues/512) (CHK-P0.2,
  [`plano_checker.md`](../../plano_checker.md) §5), código `E3029`

## Contexto

`var x: Int` sem inicializador tem slot de armazenamento `Any` com `nil` no runtime
([`semantica.md`](../spec/semantica.md)). O checker tipa a leitura como `Int`, então
`var x: Int; print(x + 1)` passa no `--check` e morre com `R1006` no oráculo: um
programa com check limpo não pode falhar por um erro que o tipo prometia. A leitura
tipada (argumento, retorno, campo) já era recusada pelo backend com `E4001`, mas a
leitura aritmética não, e o `E4001` é conservador — recusa até
`var g: Int; g = 5; take(g)`.

O [ADR-0023](0023-soundness-do-checker.md) resolveu o mesmo problema para **campos**
com um dataflow de inicialização (`_check_field_initialization`). A decisão de produto
é recusar a leitura (I2: nada implícito), não tipar o slot como `T | Nil`: mudar a
semântica da anotação reescreveria o significado de `var x: Int` e esconderia o `nil`
em vez de expulsá-lo.

## Decisão

**Um local só pode ser lido depois de uma atribuição que domine o uso em todos os
caminhos; caso contrário o checker reporta `E3029` (`Variable 'x' is used before it is
assigned.`, exit 65).**

O passe é dedicado (`loxia_core/semantics/definite_assignment.py`) e roda ao final de
`Checker.check`, depois do type check. O estado é um conjunto de ids de binding (cada
declaração local ganha um id; sombrear cria outro), o que evita comparar nomes. O
domínio desta fatia são **corpos de função/método/lambda**; globais e statements de
topo não são analisados e continuam com o comportamento anterior até a fatia #512b.

As regras de fluxo:

- declaração sem inicializador nasce **não atribuída**; com inicializador, parâmetro,
  variável de `for-in`, binding de `catch` e binding de padrão nascem atribuídos;
- atribuição simples marca o binding; `Assign` avalia o valor antes de marcar;
- `if`/`else`, ternário, `match`, `and`/`or` e `try` fazem **interseção** dos caminhos
  (o lado direito de `and`/`or` pode não rodar; só um braço de `match` roda);
- o corpo de `while`/`for-in` pode rodar zero vezes: atribuições de dentro não são
  definitivas na saída; `break`/`continue` encerram o caminho e não contribuem para a
  saída do laço;
- `return`/`raise` encerram o caminho e não entram no merge da continuação;
- `except` e `finally` partem do estado **anterior ao `try`** (o corpo pode lançar em
  qualquer ponto); o `finally` roda em todo caminho e suas atribuições são definitivas;
  se o `finally` terminar incondicionalmente, a continuação é inalcançável;
- lambda/função aninhada analisa o corpo com o estado de captura do **ponto de criação**
  e não propaga atribuições para fora. É conservador de propósito: um local atribuído
  depois da criação da closure mas antes da chamada ainda é erro dentro dela.

O passe não roda quando o type check já reportou erro (evita diagnóstico em cascata).
Em `--check` estrito, `--gradual` e no `run` o diagnóstico é erro; no REPL (advisory,
`warn_only`) vira warning, como todo diagnóstico do checker naquele modo. O código
`E3029` é novo e está no catálogo (`docs/spec/erros.md`, gerado); o backend congela
como está ([ADR-0173](0173-congelamento-do-backend-no-g3.md)) e o `E4001` de leitura
tipada do slot só cai na fatia #411, quando o lowering passar a confiar na análise.

## Alternativas consideradas

- **Tipar `var x: Int` como `Int | Nil`.** Recusada: muda a semântica da anotação,
  espalha `nil` para todo uso e contraria I2; além disso o valor já é `nil` no runtime,
  então o check passaria a aceitar um programa que o binário não representa.
- **Só recusar leitura tipada (o `E4001` atual).** Recusada: não pega a leitura
  aritmética nem o `print`, que são o buraco original (#512), e é cega a caminhos.
- **Analisar globais nesta fatia.** Adiada para #512b: a redeclaração global muda o
  slot/representação e o comportamento do `run` congelado; misturar as duas mudanças
  tornaria o corpus e o backend difíceis de atribuir.
- **Reusar `E3016` (`MISSING_INITIALIZATION`).** Recusada: `E3016` é campo faltando no
  fim do `init`; a família é outra (leitura de local antes da atribuição) e o catálogo
  não reaproveita códigos.

## Consequências

- `var x: Int; print(x + 1)` em uma função é erro de checker (exit 65) nos caminhos
  estrito/gradual/`run`; o oráculo deixa de receber um programa que só falharia em
  runtime.
- Programas que atribuem antes de ler continuam compilando; os casos locais que eram
  `PENDING` por `E4001` viram erro de checker (`local_any_slot_typed_use`,
  `local_any_slot_captured`) e `local_any_slot_assigned_typed_use` segue `PENDING`
  (checker aceita, backend recusa até #411).
- Globais/topo mantêm o comportamento atual (incluindo os quatro `ALLOWED` do ratchet)
  até #512b; a spec registra a diferença explicitamente.
- A análise é conservadora em `try`/`finally` e em captura; um falso positivo é
  preferível a um check limpo que morre em runtime, e os casos de valor continuam no
  ratchet de soundness (ADR-0141).
- A leitura tipada de um local já atribuído passou a compilar na #411: o lowering
  desembala o slot `Any` quando a declaração está num corpo analisado pelo passe (a
  garantia do checker é o que torna o unbox seguro). A recusa conservadora (`E4001`)
  como rede de segurança fica só para um valor capturado/tainted que escapasse do passe.
- Um **bloco de topo** é escopo local: seus locais entram na mesma análise, e um corpo
  default de interface é corpo deferido como um método. Uma anotação nilable (`T?`,
  `Any` ou um alias resolvido para um deles) sem inicializador é legível em local e em
  global, porque `nil` é um valor do próprio tipo; aliases de tipo são transparentes.
  Ver a emenda abaixo.

> **Emenda (#512b):** a fatia dos globais/topo é o
> [ADR-0175](0175-atribuicao-definitiva-de-globais.md). Ela estende este passe ao
> escopo de módulo e remove os quatro `ALLOWED` de leitura de global do ratchet.

> **Emenda (#512 follow-up, 2026-12-12):** o passe passou a analisar locais de blocos
> de topo e corpos default de interface e a resolver aliases de tipo antes de decidir
> a isenção `T?`/`Any`; o lowering passou a confiar na leitura tipada nesses escopos
> (a recusa `E4001` de #411 fica como defesa, não como destino de um slot com
> atribuição provada).

> **Emenda (#634, 2026-12-18):** o emissor C alinhou-se ao lowering de referência no
> slot `Any` com atribuição definitiva ([ADR-0171](0171-f4-emite-c.md)): o
> `local_any_slot_assigned_typed_use` saiu de `DECLARED_REFUSALS` e a leitura tipada
> desembala em locais, blocos de topo, defaults de interface, capturas e globais. O
> `E4001` deixa de ser o destino de um slot com atribuição provada; restam o `E3029` do
> checker e a defesa para um valor marcado/tainted.
