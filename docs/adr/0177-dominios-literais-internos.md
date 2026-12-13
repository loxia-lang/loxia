# ADR-0177 — Domínios literais internos para `match` e narrowing por igualdade

- **Status:** accepted
- **Data:** 2026-12-13
- **Decisores:** Cássio Dalla (dono do projeto) e agente (DSH)
- **Relacionados:** [ADR-0018](0018-narrowing.md), [ADR-0025](0025-is-e-narrowing.md),
  [ADR-0045](0045-narrowing-representacao.md),
  [ADR-0140](0140-match-literais.md),
  [ADR-0141](0141-soundness-de-fluxo-do-checker.md),
  [ADR-0154](0154-fronteira-do-thir.md),
  [ADR-0174](0174-atribuicao-definitiva-de-locais.md),
  [ADR-0175](0175-atribuicao-definitiva-de-globais.md),
  [`../../plano_checker.md`](../../plano_checker.md) §6 CHK-P1.2,
  [`../spec/semantica.md`](../spec/semantica.md)
- **Implementação:** [`loxia_core/frontend/ty.py`](../../loxia_core/frontend/ty.py)
  (`LiteralSetTy`, `literal_set`, `erase_literals`, `INTERNAL_TY_NAMES`),
  [`loxia_core/semantics/checker.py`](../../loxia_core/semantics/checker.py),
  [`loxia_core/semantics/flow.py`](../../loxia_core/semantics/flow.py),
  [`loxia_core/semantics/type_ops.py`](../../loxia_core/semantics/type_ops.py),
  [`tests/test_checker_literal_domains.py`](../../tests/test_checker_literal_domains.py),
  [`tests/test_checker.py`](../../tests/test_checker.py),
  `tests/cases/match_literal_domains.lx`,
  `tests/cases/errors/match_literal_missing.lx`,
  `tests/cases/errors/match_literal_narrowing_missing.lx`

## Contexto

A exaustividade de `match` era puramente sintática: todo `match` literal exigia `_`, mesmo
quando o valor cobria todos os casos possíveis. Isso rejeitava programas válidos e baratos
de reconhecer:

```lox
fn f(b: Bool) -> Int {
  return match b {
    true => 1
    false => 0
  }
}
```

Também não havia como estreitar o resultado de um teste de igualdade literal: depois de
`if (x == 1)`, o checker continuava vendo `x: Int` e o `match x { 1 => ... }` interno exigia
`_`.

A fatia CHK-P1.2 ([#520](https://github.com/loxia-lang/loxia/issues/520)) pede os dois ganhos
**sem sintaxe nova** e sem tipo literal na superfície: `1`, `"a"` e `true` não são tipos que o
usuário escreve, não aparecem em diagnóstico nem no tipo exibido e não chegam ao THIR.

O obstáculo é arquitetural: `Ty` é o contrato entre checker, THIR e backend
([ADR-0154](0154-fronteira-do-thir.md)). Um `Ty` literal vazando para `types`/`storage_types`
viraria um tipo de expressão que o serializador do THIR não conhece, o lowering não
representaria e o backend passaria a precisar de uma regra que é do checker (I4). A decisão
precisa manter o literal **dentro** do checker.

## Decisão

**O domínio literal é um tipo interno do checker (`LiteralSetTy(base, values)`), guardado
apenas no mapa de narrowing; toda fronteira de expressão o amplia para o tipo base.**

### Representação

`LiteralSetTy` vive em `loxia_core/frontend/ty.py` com `base: Ty` e `values: tuple[object, ...]`
canonicalizado por `literal_set` (sem duplicatas, ordem determinística por tipo e valor — I3).
Ele é criado só pelo checker e não tem `kind` no schema do THIR.

`erase_literals(ty)` devolve `base` para um literal e o próprio `ty` para qualquer outro tipo.
Ele é aplicado em **todas** as fronteiras:

- `Checker._lookup` e `Checker._publish`: tipo de expressão publicado;
- `Checker._narrowed_at`: leitura de `Get`/`Index` refinado;
- `display`: o tipo exibido é sempre o base (`display(literal) == display(base)`);
- `union` e `TypeOps.intersect_types`: nenhuma álgebra de tipos vê o literal;
- `flow.join_states`: o merge amplia antes de comparar/unir, então o estado de saída de um
  `if`/laço/`match` não carrega literal.

O serializador do THIR continua recusando `Ty` desconhecido (`unsupported Ty in THIR`), o que
funciona como rede de segurança: um vazamento é erro de contrato, não um tipo silencioso.
`INTERNAL_TY_NAMES` declara ao teste do schema que `LiteralSetTy` é interno de propósito.

### Domínio de um scrutinee

`_match_literal` consulta o domínio cru antes de decidir a exaustividade:

- `Literal` de `Int`/`String`/`nil` → `{valor}` (um `match 1 { 1 => ... }` é exaustivo);
- `Literal` de `Bool` → `{true, false}`: `Bool` tem exatamente dois valores, e o aceite da
  fatia mantém `match true { true => 1 }` como não exaustivo (falta `false`);
- `Variable` (ou caminho refinável) com narrowing literal no caminho → o conjunto guardado;
- qualquer expressão cujo tipo base seja `Bool` → `{true, false}`; `Nil` → `{nil}`;
- qualquer outro caso (um `Int`/`String` sem valor conhecido) → domínio **desconhecido**
  (infinito), preservando o `_` obrigatório.

### Narrowing por igualdade literal

Em `x == <literal>` no ramo verdadeiro e `x != <literal>` no ramo falso, o checker grava
`{valor}` para `x` quando o tipo base do alvo é o mesmo do literal (`Int` com `Int`, `String`
com `String`, `Bool` com `Bool`). Não há promoção: `Int` x `Float` fica de fora. O complemento
(`x != 1` verdadeiro, `x == 1` falso) não é um conjunto finito representável e não produz
refino — a direção conservadora.

`val` inicializado por um literal (ou por `grouping`/ternário de literais do mesmo base) pode
registrar o domínio; `var` não, porque o valor pode mudar depois da declaração. O domínio só é
registrado quando o base do valor é exatamente o tipo declarado/inferido.

### Mensagens de exaustividade

Domínio finito: lista os valores que faltam, em ordem determinística, no formato-fonte
(`Non-exhaustive match; missing false.`, `Non-exhaustive match; missing 1.`,
`Non-exhaustive match; missing "a".`). Domínio desconhecido: mantém
`Non-exhaustive match; add a '_' arm.`. A mensagem de variante de enum não muda
(`missing Shape.Rect.`).

A mudança de mensagem é intencional e restrita: o código continua `E3023`, sem `E4xxx` novo.

## Consequências

### Positivas

- `match` sobre `Bool`, sobre um literal de `Int`/`String`/`nil`, sobre um `val` inicializado
  por literal e sobre uma variável estreitada por igualdade literal passa sem `_`.
- A mensagem de exaustividade finita diz **qual** valor falta, em vez de mandar adicionar `_`
  a um `match` que já cobria o domínio.
- Nenhum tipo literal aparece em `--check` nem no THIR/`--emit=json`: `display`, `_publish`,
  `_lookup` e `union` erradicam, e o teste `test_thir_never_sees_a_literal_domain` caminha o
  THIR serializado. Sem layout, ABI, backend ou C code.
- A precisão é ganha sem sintaxe e sem código de diagnóstico novo.

### Negativas / custos

- `Bool` não usa singleton: `match true { true => 1 }` continua exigindo `false`, por decisão
  explícita do aceite; o ganho em `Bool` é a lista de valores faltantes, não a dispensa do
  braço.
- Um `Int`/`String` sem domínio finito continua exigindo `_`: o checker não enumera valores.
- O domínio de um `val` é ampliado ao base no primeiro `join` (`if`, laço, `match`), então a
  exaustividade de um `match` depois de um fork pode voltar a exigir `_`. É a direção
  conservadora: nenhum refino é inventado.
- `match -1 { -1 => ... }` não ganha domínio singleton (o negativo é uma expressão unária, não
  um `Literal`); continua exigindo `_`.
- O conjunto de tipos internos passa a ser uma categoria declarada (`INTERNAL_TY_NAMES`); um
  `Ty` novo que seja interno precisa entrar nela, e o teste do schema policia o resto.

### Neutras

- Sem sintaxe nova, sem `E4xxx`, sem tocar `loxia_core/backend/**`, `runtime/**` ou
  `loxia_core/c_backend/**`.
- O corpus ganha um caso diferencial aceito e dois `COMPILE_ERRORS`; o snapshot de
  diagnósticos, o manifesto do THIR e o do `.ll` são regravados com esses casos.

## Alternativas consideradas

| Alternativa | Por que não |
| --- | --- |
| Tipos literais de superfície (`1`, `"a"`, `true` como `Ty` do usuário) | Exige sintaxe e gate (ADR-0066), vira tipo exibido e precisa de layout/lowering; a fatia é explicitamente sem sintaxe e com erasure. |
| Exaustividade só pelo literal AST (sem narrowing) | Não cobre `if (x == 1) { match x { 1 => ... } }`, que é o segundo ganho pedido, e mantém falsos positivos. |
| Guardar o literal em `types`/`storage_types` e apagar no THIR | Duas autoridades de tipo e um vazamento provável em qualquer consumidor; o contrato do THIR é a fronteira (ADR-0154). |
| `Bool` literal como singleton (aceitar `match true { true => ... }`) | Contraria o aceite explícito da #520, que exige o erro de `false` faltando. |
| Tratar a exaustividade no lowering/backend | Viola I4: o checker é a fonte única do veredito; o backend só consome o THIR. |
| Deduzir o complemento (`x != 1`) | Um complemento não é um conjunto finito; representá-lo exigiria um tipo de negação e mais superfície sem dor medida. |

## Como verificar

- `uv run pytest tests/test_checker_literal_domains.py -q` cobre domínio canônico, `Bool`
  exaustivo, literal `Int`/`String`/`nil`, narrowing por igualdade, os negativos
  (`match true { true => ... }`, `match 1 { 2 => ... }`, narrowing contraditório, `var`),
  a mensagem sem tipo literal e o THIR sem `LiteralSet`.
- `uv run pytest tests/test_checker.py -q` cobre o restante do `match` literal e de enums.
- `uv run python -m tests.runner match_literal_domains` roda o caso aceito no oráculo;
  `match_literal_missing` e `match_literal_narrowing_missing` fixam os diagnósticos.
- `make oracle`, `make thir-snapshot` e `make ll-snapshot` regeneram os manifestos (só os
  casos novos mudam).
- `make check-fast` (ruff + mypy + suite) e `make type` mantêm o contrato.
