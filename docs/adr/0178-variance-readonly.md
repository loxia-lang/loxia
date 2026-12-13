# ADR-0178 — Variância de coleções: views `readonly`, pós-freeze

- **Status:** accepted (aprovado pelo dono do projeto em 2026-12-13; gate ADR-0066
  cumprido; implementação pós-freeze na #572)
- **Data:** 2026-12-13
- **Decisores:** sessão CHK-P1 (A4); o dono do projeto aprova o desenho
- **Relacionados:** [ADR-0015](0015-listas-tipadas.md), [ADR-0017](0017-mapas-hash.md),
  [ADR-0063](0063-orcamento-monomorfizacao.md),
  [ADR-0066](0066-orcamento-e-gate-sintatico.md),
  [ADR-0107](0107-adiados-e-nao-objetivos.md),
  [ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md),
  [ADR-0173](0173-congelamento-do-backend-no-g3.md), #521, #572
- **Implementação:** nenhuma nesta fatia (pós-freeze); a issue
  [#572](https://github.com/loxia-lang/loxia/issues/572) carrega o plano.

## Contexto

`List[T]` e `Map[K, V]` são **mutáveis** e **invariantes** na atribuição: `assignable`
exige igualdade do elemento/chave/valor (`loxia_core/semantics/type_ops.py`), e o `as`
também exige igualdade (E3013). Isso é sadio: se `List[Dog]` fosse um `List[Animal]`, um
`push(Animal())` pela view larga corromperia a leitura `Dog` do alias original. O preço é
que uma função que só **lê** `List[Animal]` não aceita `List[Dog]`. Tuplas já são
covariantes porque são imutáveis.

O [ADR-0107](0107-adiados-e-nao-objetivos.md) adiou a variância; a
[#521](https://github.com/loxia-lang/loxia/issues/521) pede o desenho pós-freeze, com o
impacto em monomorfização, `is`/`as` e no emissor C. O runtime apaga os tipos (containers
são `LoxValue` boxados), então a variância é uma decisão de **checagem e representação
estática**, não de layout; mas o THIR e o emissor C consomem o tipo do container, e o
`is` testa elementos em runtime.

## Decisão

Adotar **views `readonly`** para coleções, pós-freeze, e **não** adotar variância declarada
(`+T`/`-T`) nesta geração.

- **Sintaxe:** `readonly List[T]` e `readonly Map[K, V]` — um modificador de tipo com uma
  forma canônica; `readonly` aplica-se ao tipo inteiro, nunca a um argumento
  (`List[readonly T]` não existe).
- **Subtipagem:** `List[T] <: readonly List[T]` e `readonly List[Dog] <:
  readonly List[Animal]` (T covariante). `readonly Map[K, V]` é **invariante em K** e
  covariante em V: `get`/`has` usam K em posição contravariante; `keys`/`values`/`len` e a
  iteração são leitura.
- **Sem mutação na view:** `push`/`pop`/`insert`/`remove`/`set`/`xs[i] = v` não existem no
  tipo `readonly`; a conversão de `List[T]` para `readonly List[T]` é implícita e sem
  custo (o mesmo container).
- **`is`/`as`:** `is readonly ...` não existe (a view não é um tipo de runtime; `is List`
  testa o container como hoje). `as` de `List[T]` para `readonly List[T]` é no-op; de
  `readonly` para mutável é recusado (uma cópia explícita seria outro valor).
- **Erasure:** o THIR publica o container subjacente; a view não vira nó nem tipo novo no
  payload. O emissor C trata como o container atual (sem layout/ABI nova).
- **Monomorfização:** a view não cria instância. A chave continua `(nome, args)` do
  container; uma função que recebe `readonly List[T]` monomorfiza em T como hoje, e
  `List[Dog]` num contexto `readonly List[Animal]` usa T=Animal com o mesmo container
  boxado (orçamento do ADR-0063 inalterado).
- **Checker:** um tipo/wrapper interno de view, com o conjunto de métodos restrito e a
  subtipagem acima; a validação de variância declarada em genéricos de usuário **não**
  entra.

### Gate de sintaxe (ADR-0066)

1. **Substitui uma grafia existente ou vem da stdlib?** Não substitui; a alternativa
   stdlib (`ReadonlyList[T]`) seria nominal, não uma view de `List`, e exigiria espelhar a
   API inteira. O modificador é a menor grafia que expressa a view.
2. **É decidível localmente?** Sim: é uma anotação de tipo, resolvida no parser/checker.
3. **Cabe na precedência atual?** Sim: é nível de tipo, não operador.
4. **Tem exatamente uma forma canônica?** Sim: `readonly List[T]`/`readonly Map[K, V]`;
   não há forma pós-fixada nem por argumento.

## Consequências

### Positivas

- O caso de leitura (`List[Dog]` onde só se lê `List[Animal]`) é aceito **sem** abrir mão
  da invariância mutável.
- Sem layout, ABI, runtime ou orçamento de monomorfização novos: a view é estática e o
  container é o mesmo.
- Tuplas já são covariantes; a regra nova cobre só as coleções mutáveis.

### Negativas / custos

- Superfície nova (`readonly`) exige o gate de sintaxe e aprovação humana; não entra antes
  da próxima geração de motores.
- `Map` mantém K invariante por causa de `get`/`has`; a variância em K fica limitada a
  `keys()`/iteração, se um dia for desejada.
- O checker ganha um tipo interno de view e o THIR/emissor precisam apagá-lo; `is`/`as`
  ganham regras próprias.

### Neutras

- Containers mutáveis continuam invariantes; o `as` mutável continua exato (E3013).
- Nenhum programa aceito hoje perde aceitação.

## Alternativas consideradas

| Alternativa | Por que não |
| --- | --- |
| Variância declarada `+T`/`-T` nos genéricos | Exige validar cada posição de T em campos, métodos e herança, mudar a sintaxe de genéricos e o gate; custo alto para a dor medida |
| `ReadonlyList[T]` na stdlib | Nominal; não é view de `List` e exigiria espelhar a API inteira |
| Copiar a lista na conversão | Custo O(n) e semântica diferente (a view deixaria de refletir o original) |
| Aceitar `List[Dog]` em `List[Animal]` | In sound com mutação: um `push(Animal())` corromperia a leitura `Dog` |
| Só documentar a invariância | Mantém o falso positivo em toda função que só lê, sem caminho de correção |

## Como verificar

- A [#572](https://github.com/loxia-lang/loxia/issues/572) só fecha quando:
  `fn f(xs: readonly List[Animal])` aceitar `List[Dog]`; `push`/`pop`/`set` na view forem
  erro; `as` mutável continuar E3013; o THIR/C não tiverem a view; o orçamento de
  monomorfização ficar igual; e todos os testes atuais continuarem verdes.
- Testes negativos: `readonly List[Animal]` não é aceito onde se espera
  `readonly List[Dog]` (direção contravariante), nem onde se espera `List[Animal]`
  (mutável); `Map` continua invariante em K.
- Revisitar se a variância declarada em genéricos de usuário passar a ter dor medida
  própria.

## Referências

- [#521](https://github.com/loxia-lang/loxia/issues/521) — a fatia.
- [#572](https://github.com/loxia-lang/loxia/issues/572) — a implementação pós-freeze.
- [`docs/spec/semantica.md`](../spec/semantica.md) — a invariância atual.
- [`loxia_core/semantics/type_ops.py`](../../loxia_core/semantics/type_ops.py) — a
  subtipagem/atribuição de containers.
