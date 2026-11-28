# ADR-0161 — Parênteses opcionais em `if`/`while` (decisão da #291)

- **Status:** accepted (implementado em 2026-11-28)

> **Emenda de implementação (2026-11-28):** o parser desembrulha **um** `Grouping` externo
> (`if (a)` mantém a AST antiga e `if ((a))` mantém `(group a)`), e o formatter também canoniza
> o scrutinee do `match` (`match (x)` → `match x`). Nenhum nó novo no THIR; ver #291. O formatter
> põe corpo sem bloco na linha seguinte (nunca achata, para não transformar `(1)` em chamada) e
> mantém o grupo externo quando a condição consome comentário; corpo same-line começando por um
> token que continua a expressão é ambíguo (ver Consequências).
- **Data:** 2026-11-28
- **Decisores:** Cássio Dalla (dono do projeto; aprovou no gate sintático) e agente (DSH)
- **Relacionados:** [ADR-0066](0066-orcamento-e-gate-sintatico.md) (gate),
  [ADR-0011](0011-fn-elif-ponto-e-virgula.md) (sintaxe sem C),
  [ADR-0138](0138-remocao-for-c-style.md) (precedente de remoção),
  [ADR-0136](0136-formatter-2-doc-ir.md) (formatter 2.0),
  [ADR-0160](0160-escopo-e-janela-da-2-0-adiada-para-o-lts.md) (janela/1.4), #291
- **Implementação:** `loxia_core/frontend/parser.py`, `loxia/formatter/printer.py`,
  corpus/snapshots, [`../spec/sintaxe.md`](../spec/sintaxe.md), `editors/grammar`, #291

## Contexto

Hoje o parser **exige** `(` depois de `if`/`elif`/`while` e fecha com `)` antes do corpo
(`if (cond) {}`); `if cond {}` falha com `Expect '(' after 'if'.`. O `match` já aceita as duas
formas, e `for-in`, `return` e atribuição não usam parênteses. A proposta da #291 é remover a
exigência, mantendo `()` apenas para agrupamento.

O dono aprovou a mudança no gate sintático (a dor é legibilidade: menos C-like), e o
[ADR-0160](0160-escopo-e-janela-da-2-0-adiada-para-o-lts.md) fixou a janela: entra na **1.4**,
antes do congelamento do corpus/goldens do G1/G2, e não na 2.0 (adiada para o LTS).

## As quatro perguntas do gate

1. **Substituição.** A forma canônica passa a ser `if expr` / `while expr`; `if (expr)`
   continua válido como **expressão agrupada**, não como uma segunda sintaxe de statement. O
   formatter garante a forma única (sem parênteses externos). Passa com essa ressalva: o
   parser nunca vai *recusar* `if (a)` (seria recusar agrupamento), então o que se substitui é
   a **grafia canônica**, não a validade da grafia antiga.
2. **Decidibilidade local.** Sim: a condição é a expressão existente e termina no statement
   ou bloco (`{`); não há lookahead arbitrário nem dependência de newline. Casos negativos:
   `if (a) { }` é a condição `(a)`; `if (a or b) and c { }` mantém o grupo interno;
   `if (a) and b { }` é a condição `(a) and b`; `if () { }` é `Expect expression.`.
3. **Precedência.** Nenhum nível novo; a condição usa a expressão de precedência já existente.
4. **Forma canônica.** Uma só: **sem** parênteses externos. O formatter remove o grupo
   externo da condição e os grupos em torno de **primárias** (variável, literal, chamada,
   acesso a propriedade, `this`/`super`, literal de lista/mapa), que são sempre redundantes;
   grupos em torno de operadores são preservados (`if (a or b) and c` fica). `if (a) and b` vira
   `if a and b`. O formatter é idempotente e não altera agrupamento fora de condições
   (`print((1))` continua `print((1))`).

Some-se: **dor real** (legibilidade, aprovada pelo dono no gate), **teste que policia** (golden
+ parser + formatter + corpus) e **impacto no LLVM** (nenhum nó novo; só colunas/spans).

## Decisão

1. **Aceitar** `if expr` / `while expr` (e `elif expr`) como forma canônica; `if (expr)`
   continua válido como agrupamento.
2. **Parser:** `_if_statement`/`_while_statement` passam a parsear a expressão diretamente,
   sem consumir `(`/`)` sintáticos; a mensagem `Expect '(' after ...` desaparece; condição
   vazia vira `Expect expression.` (via o parser de expressão); `elif` usa o mesmo caminho. O
   shape antigo de chamada agrupada com um argumento (`if (a) (b)`, que vira `(a)(b)`) recebe
   diagnóstico dirigido: use um bloco, quebre a linha ou remova o agrupamento do callee.
   `if {}` é um mapa literal, não condição vazia; a condição vazia é `if ()`.
3. **Formatter:** o cabeçalho vira `if ` + condição sem o grupo externo; remove grupos em
   torno de primárias; preserva os demais; idempotente. O mesmo vale para o scrutinee do
   `match` (`match (x)` → `match x`, sem tocar no parser dele). Corpo sem bloco vai sempre
   para a linha seguinte (hardline); a condição que consome comentário mantém o grupo externo
   (dentro de `()` o operador pode iniciar a linha, fora não). O `print((1))` não muda.
4. **AST/THIR:** o parser desembrulha **um** `Grouping` externo da condição: `if (a)` continua
   com a AST `a` e `if ((a))` com `(group a)`, então o AST JSON de código existente não muda de
   forma; só as formas novas carregam o grupo interno (`if (a) and b`). O THIR **descarta**
   `Grouping` por contrato (ver `thir/model.py`), então a árvore THIR não ganha nó; só
   colunas/offsets deslocam.
5. **Migração:** reescrever os `.lx` rastreados com `if (`/`while (`/`match (` (109 arquivos
   alterados nesta implementação; a lista de 28 `std/`, 55 `tests/cases`, 9 `tests/official`,
   17 `bench/`, 6 `examples/` é o universo de partida), regenerar os snapshots
   `.ll`/THIR/oracle, rodar `make grammar` e atualizar a spec; entrada em "Mudado (quebra)" da
   1.4. Não há período de aviso: a forma antiga continua válida como agrupamento; a quebra é a
   saída do formatter.
6. **Janela:** antes do congelamento G1/G2 (ADR-0160); a implementação é a #291; não muda a
   semântica do interpretador (o front end/F5 herda a forma).
7. **Limites:** sem palavra-chave nova, sem nível de precedência, sem forma de statement; o
   orçamento do ADR-0066 não cresce.

## Consequências

### Positivas

- `if cond {}` fica consistente com `match`, `for-in` e `return`.
- Uma forma canônica, imposta pelo formatter; a grafia antiga `if (expr)` continua válida
  (a exceção é o corpo same-line ambíguo, abaixo).
- Nenhum nó novo no AST/THIR; checker/backend não ganham regra.

### Negativas / custos

- Diff mecânico grande: 109 arquivos e todos os snapshots com `if`/`while`/`match` (colunas/offsets).
- A regra de agrupamento do formatter ganha um caso especial (condição); o `print((1))` fica
  como está para não transformar a mudança numa reescrita global de parênteses.
- A AST de `if (a)` **não** muda (o parser desembrulha o grupo externo); só as formas novas
  com grupo interno (`if (a) and b`) aparecem no oracle/JSON.
- **Exceção de compatibilidade:** um corpo na mesma linha começando por um token que continua
  a expressão (`(`, `[`, `-`, `+`, ...) é lido como parte da condição; o shape antigo de chamada
  agrupada com um argumento (`if (a) (b)`) vira `(a)(b)` e recebe diagnóstico dirigido. A
  migração é bloco, quebra de linha ou remover o agrupamento do callee. É a única forma antiga
  que deixa de ser aceita; o CHANGELOG registra.
- O formatter põe corpo sem bloco na linha seguinte e mantém o grupo quando a condição tem
  comentário; são duas exceções de estilo documentadas, não semânticas.

### Neutras

- `if (a)` continua aceito; não há depreciação.
- O THIR não muda de forma (Grouping morre no build).
- A especificação/grammar do editor mudam junto; nenhum token novo.

## Alternativas consideradas

| Alternativa | Por que não |
| --- | --- |
| Recusar a proposta | Mantém a exigência C-like e a inconsistência com `match`; o dono aprovou a dor. |
| Aceitar a entrada sem mudar o formatter | Não entrega a forma canônica; o código formatado continua com parênteses (só a entrada fica mais livre). |
| Recusar `if (a)` no parser | Impossível sem proibir agrupamento; `(a)` é expressão válida. |
| Esperar a 2.0 | A 2.0 foi adiada para o LTS (ADR-0160); a janela barata é antes do G1/G2. |
| Remover **todo** grupo redundante | Vai além da #291 (mudaria `print((1))` e o formatter inteiro); fica para uma decisão própria se doer. |

## Como verificar

- Golden/parser: `if cond`, `elif cond`, `while cond`, `if (cond)` (agrupamento), `if ()` com
  `Expect expression.`, `if (a) and b` e `if (a or b) and c` com o AST esperado; `if (a)`
  mantém a AST `a` e `if ((a))` mantém `(group a)`.
- Formatter: `if (a) {}` → `if a {}`; `if (a) and b {}` → `if a and b {}`; `if (a or b) and c {}`
  preserva o grupo; corpo sem bloco em linha própria; comentário na condição mantém o grupo
  (e reparseia); lambda dentro da condição mantém o agrupamento do corpo; idempotência;
  `print((1))` inalterado; `test_formatter_repo`.
- Corpo same-line ambíguo: `if (true) (1)` → diagnóstico "parsed as a call"; `if {}` é mapa
  (E3009), não condição vazia.
- Corpus: os 109 arquivos reescritos; `.ll`/THIR/oracle regenerados; `make grammar`;
  `docs/spec/sintaxe.md` e `docs/spec/erros.md` (as mensagens `Expect '(' after ...` somem).
- `make check` verde; I1/I3 preservados; o THIR não ganha nó.

## Referências

- #291 (a issue), #292 (escopo/janela), #284 (F3)
- [ADR-0066](0066-orcamento-e-gate-sintatico.md), [ADR-0136](0136-formatter-2-doc-ir.md),
  [ADR-0160](0160-escopo-e-janela-da-2-0-adiada-para-o-lts.md)
- [`../spec/sintaxe.md`](../spec/sintaxe.md), `loxia_core/frontend/parser.py`,
  `loxia/formatter/printer.py`
