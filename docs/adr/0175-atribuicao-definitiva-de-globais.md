# ADR-0175 — Atribuição definitiva para globais

- **Status:** accepted
- **Data:** 2026-12-11
- **Decisores:** Cássio Dalla (dono do projeto) e agente (DSH)
- **Relacionados:** [ADR-0174](0174-atribuicao-definitiva-de-locais.md) (fatia dos
  locais), [ADR-0023](0023-soundness-do-checker.md) (soundness e inicialização de
  campos), [ADR-0141](0141-soundness-de-fluxo-do-checker.md) (fluxo e ratchet
  `E3029`), [ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md)
  (congelamento e exceção de soundness), [ADR-0045](0045-narrowing-representacao.md)
  (slot `Any` de armazenamento)
- **Implementação:** [#512](https://github.com/loxia-lang/loxia/issues/512) (CHK-P0.2,
  [`plano_checker.md`](../../plano_checker.md) §5), `loxia_core/semantics/definite_assignment.py`;
  casos `tests/cases/errors/any_slot_*.lx`, `fn_uninitialized*`,
  `global_redeclare_*`, `var_uninitialized_int.lx`, `fn_optional_call.lx`

## Contexto

A fatia dos locais ([ADR-0174](0174-atribuicao-definitiva-de-locais.md)) fechou a
leitura de um `var x: Int` local antes da atribuição, mas deixou **globais e
statements de topo** com o comportamento antigo: `var s: String; print(len(s))`
passa no `--check` e morre com `R1000` no oráculo porque o slot `Any` guarda
`nil`. O ratchet de soundness ([ADR-0141](0141-soundness-de-fluxo-do-checker.md))
ainda tolerava quatro desses caminhos em
[`tests/checker_soundness_allow.toml`](../../tests/checker_soundness_allow.toml)
(`any_slot_len`, `any_slot_index`, `any_slot_index_set`, `fn_uninitialized_call`),
o que é exatamente o buraco que a P0.2 existe para fechar.

A decisão de produto é a mesma da fatia dos locais: **recusar** a leitura (I2:
nada implícito), não tipar o slot como `T | Nil`. A sentinela `nil` de um global
`fn` (`var f: fn(Int) -> Int` usado como `nil`) também desaparece: o valor
opcional passa a ser escrito com `T?`, que mantém `nil` como valor e exige
narrowing no uso.

## Decisão

**Um global `var g: T` sem inicializador nasce não atribuído; uma leitura antes
de uma atribuição que domine o uso é `E3029` (`Variable 'g' is used before it is
assigned.`, exit 65), tanto no fluxo de topo quanto dentro de
função/método/lambda. Um global com inicializador, ou anotado `T?`, é legível
pelo seu tipo.**

O passe dedicado de [ADR-0174](0174-atribuicao-definitiva-de-locais.md) passa a
ser um passe de módulo:

- o escopo 0 é o módulo e nunca é descartado; o escopo de locais continua
  entrando/saindo por bloco/corpo. Uma declaração de topo (`var`, `val`, `fn`,
  `class`, `enum`, `Destructure`) marca o binding global; redeclarar o mesmo
  nome reusa o id e, sem inicializador, reseta o binding para não atribuído,
  como o slot único do runtime;
- `var g: T` sem inicializador é não atribuído; `var g: T?` (nilable) é
  atribuído, porque o próprio tipo admite `nil`; `var a: Any` idem;
- um corpo de função/método/lambda (e um inicializador de campo, que roda na
  construção) é **deferido**: ele pode rodar antes de uma declaração sem
  inicializador que ainda está por vir, então a leitura de um global com uma
  dessas declarações ainda no fluxo de topo é `E3029`; o binding não atribuído
  no ponto de criação também é recusado. Um global já atribuído e sem
  declaração sem inicializador pela frente é legível;
- a regra é conservadora de propósito: uma função criada antes da atribuição e
  só chamada depois dela é recusada, e uma função criada depois da atribuição
  continua recusada se uma redeclaração sem inicializador ainda puder resetar o
  slot. Um falso positivo é preferível a um check limpo que morre em runtime;
- o fluxo de locais (#512a) fica inalterado; a análise continua determinística e
  roda depois do type check, só com a árvore limpa.

A sentinela `nil` some para globais tipados. O substituto explícito é `T?`:
`var f: (fn(Int) -> Int)? = nil` (ou sem inicializador, que já é `nil`), com
narrowing (`if f != nil`, `??`, `is`/`as`) antes de chamar. As quatro entradas
de leitura de global da allow-list do ratchet saem; as cinco entradas
dependentes de valor ([#511](https://github.com/loxia-lang/loxia/issues/511))
ficam.

## Consequências

### Positivas

- `var s: String; print(len(s))`, indexação, `for-in`, método, `match` e chamada
  de `fn` sobre um global sem inicializador deixam de passar no `--check` e
  morrer em runtime: o checker recusa antes.
- Os quatro `ALLOWED` de [#388](https://github.com/loxia-lang/loxia/issues/388)
  saem do ratchet; a lista fica só com os casos dependentes de valor.
- A distinção entre "slot `Any` implícito" e "opcional explícito" fica na
  superfície: `T?` é a única forma de guardar `nil` num nome tipado.

### Negativas / custos

- Programas que usavam a sentinela `nil` precisam migrar para `T?` e narrowing;
  o corpus foi migrado (`fn_uninitialized`, `global_redeclare_no_init`,
  `var_uninitialized_int`, `for_in_capture`, `fn_uninitialized_cast`).
- A regra de função é conservadora: uma função criada antes da atribuição
  (mesmo chamada só depois) e uma função criada depois de uma futura
  redeclaração sem inicializador ainda são recusadas.
- O backend congelado ainda pode recusar uma leitura tipada do slot `Any` com
  `E4001` até a fatia [#411](https://github.com/loxia-lang/loxia/issues/411);
  o checker já garante a inicialização, mas o lowering só passa a confiar nela
  lá.
- `cases_emitted` do F4 muda: os casos que viraram erro de checker saem do
  corpus emitido e `fn_optional_call.lx` entra como caso emitido de substituição;
  o manifesto de digest é remedido no `c-measure` seguinte.

### Neutras

- Sem código de diagnóstico novo (reusa `E3029`), sem sintaxe nova, sem
  dependência e sem tocar `loxia_core/backend/**`.

## Alternativas consideradas

| Alternativa | Por que não |
| --- | --- |
| Estender `T | Nil` ao slot do global | Reescreve a semântica da anotação, espalha `nil` e contraria I2; o valor já é `nil` no runtime. |
| Manter a sentinela `nil` para `fn` | É o padrão que produz o `R1001` original; `T?` é explícito e verificável. |
| Analisar só o fluxo de topo e ignorar corpos | Deixa a função que roda antes da atribuição passar no check e morrer em runtime. |
| Recusar só a leitura tipada (`E4001`) | Não pega `print`, `len`, indexação, `for-in` nem `match`, que são o buraco original. |
| Reusar `E3016` (`MISSING_INITIALIZATION`) | `E3016` é campo faltando no fim do `init`; a família é outra e o catálogo não reaproveita códigos. |

## Como verificar

- `tests/test_checker_definite_assignment.py`: topo antes da atribuição,
  função lendo global sem inicializador, global com inicializador, `T?` e a
  substituição aceita de `fn_optional_call`.
- `tests/cases/errors/any_slot_{len,index,index_set,for,method,match_enum}.lx`,
  `any_slot_match_literal.lx`, `fn_uninitialized_call.lx` e
  `global_redeclare_typed_use.lx`: `# expect error: ...` (exit 65) e presença em
  `COMPILE_ERRORS`.
- `tests/cases/fn_optional_call.lx`, `fn_uninitialized.lx`,
  `fn_uninitialized_cast.lx`, `global_redeclare_{annotation,no_init}.lx`,
  `var_uninitialized_int.lx` e `for_in_capture.lx`: comportamento aceito,
  migrado para `T?`, nos três canais do corpus `LEVELS`.
- `tests/test_checker_sweep.py`: a allow-list fica com cinco entradas e o
  sweep continua monotônico.
- Revisitar se a regra conservadora de função gerar falsos positivos
  sistemáticos (chamadas só depois da atribuição); a mudança exige um ADR novo.

## Referências

- [ADR-0174](0174-atribuicao-definitiva-de-locais.md) — fatia dos locais.
- [ADR-0141](0141-soundness-de-fluxo-do-checker.md) — ratchet de soundness.
- [ADR-0023](0023-soundness-do-checker.md) — inicialização de campos.
- [`docs/spec/semantica.md`](../spec/semantica.md) — parágrafo de globais.
- [#512](https://github.com/loxia-lang/loxia/issues/512),
  [#388](https://github.com/loxia-lang/loxia/issues/388),
  [#411](https://github.com/loxia-lang/loxia/issues/411).

> **Emenda (2026-12-12):** aliases de tipo são resolvidos antes da isenção `T?`/`Any`
> (global e local), blocos de topo são escopos locais analisados pelo passe e métodos
> default de interface são corpos deferidos. O lowering confia na leitura tipada
> comprovada nesses escopos; o `E4001` de #411 permanece só como defesa para um valor
> capturado/tainted.

> **Emenda (#564, 2026-12-13):** um corpo default de interface só enxerga `val`/`var` de
> topo declarados **antes** da interface. Um global declarado depois é `E3003` **fatal**
> (exit 65), porque o default pode executar antes da declaração — o erro rebaixável
> anterior compilava um `R1003` no `run` e divergia do `--check`. Aceitar a leitura exige
> análise de ordem de chamada/efeitos (CHK-P1.1), não uma isenção.

> **Emenda (#574, 2026-12-15):** a mesma regra vale para **todo corpo diferido**: função
> de topo ou aninhada, método, lambda e default de interface só enxergam `val`/`var` de
> topo (incluindo bindings de destructuring) declarados **antes** da declaração que contém
> o corpo. Um global declarado depois — ou pela própria declaração que contém o corpo,
> como `val f = fn() => f` e um destructuring cuja lambda lê um irmão — é `E3003`
> **fatal** (exit 65), para leitura ou atribuição no corpo, porque o corpo pode executar
> depois da declaração e os canais divergiam (`--check` 65, tree 0, nativo/THIR panic
> `R1003` no `UNRESOLVED`). A recusa é conservadora como a do #564: uma função criada
> antes do global é recusada mesmo que só seja chamada depois; no caso da própria
> declaração, a mensagem fala em binding não visível, não em declaração posterior.
> Aceitar continua exigindo análise de ordem de chamada/efeitos (CHK-P1.1), não uma
> isenção. A leitura direta no topo antes da declaração permanece rebaixável (`--check`
> 65, engines `R1003`).
