# ADR-0179 — View provisória para cast de `Any` em container mutável

- **Status:** accepted
- **Data:** 2026-12-14
- **Decisores:** Cássio Dalla (dono do projeto) e agente (DSH)
- **Relacionados:** [ADR-0014](0014-identidade-e-invariantes.md),
  [ADR-0059](0059-i4-check-limpo-compila.md),
  [ADR-0107](0107-adiados-e-nao-objetivos.md),
  [ADR-0141](0141-soundness-de-fluxo-do-checker.md),
  [ADR-0142](0142-check-por-fases.md),
  [ADR-0144](0144-any-dinamico-exige-estreitamento.md),
  [ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md),
  [ADR-0170](0170-witness-de-containers-adiado.md),
  [ADR-0178](0178-variance-readonly.md),
  [`../spec/semantica.md`](../spec/semantica.md),
  [`../../plano_checker.md`](../../plano_checker.md) §2.3/§8
- **Implementação:** [`loxia_core/frontend/ty.py`](../../loxia_core/frontend/ty.py)
  (`CastViewTy` interno), [`loxia_core/semantics/flow.py`](../../loxia_core/semantics/flow.py)
  (`join_states`/`Invalidation`), [`loxia_core/semantics/checker/`](../../loxia_core/semantics/checker/)
  (view de cast, invalidação e resumo de efeitos),
  [`std/json.lx`](../../std/json.lx) (guard positivo em `_finish`),
  [`tests/test_checker.py`](../../tests/test_checker.py),
  [`tests/cases/errors/any_cast_alias_mutation.lx`](../../tests/cases/errors/any_cast_alias_mutation.lx),
  [`tests/cases/kernel_strings_errors.lx`](../../tests/cases/kernel_strings_errors.lx),
  [`tests/corpus_manifest.py`](../../tests/corpus_manifest.py)
- **Issues:** [#579](https://github.com/loxia-lang/loxia/issues/579) (origem
  [#518](https://github.com/loxia-lang/loxia/issues/518)); o padrão irmão de
  [#386](https://github.com/loxia-lang/loxia/issues/386) com `is`/view declarada continua
  aberto no witness do ADR-0170; [#583](https://github.com/loxia-lang/loxia/issues/583)
  estendeu o rastreamento para alias por campo/objeto, narrowing `is` e view em agregado
  fresco união/opcional.

## Contexto

O cast explícito de `Any` para um container mutável parametrizado confiava no tipo
prometido para sempre:

```lox
val boxed: Any = ["a"]
val strings = boxed as List[String]
val anys = boxed as List[Any]
anys.push(1)
join(strings, ",")   # --check saía 0; o tree morria com R1000
```

`strings` recebia `List[String]` do cast, mas `anys` é uma segunda view do mesmo `LoxList`:
o `push` de `Int` quebra a promessa dos elementos e o kernel de `join` recusa o elemento.
É o limite de alias/efeitos do [ADR-0141](0141-soundness-de-fluxo-do-checker.md), mas um
caso de `--check` limpo que morre em erro de tipo no oráculo — a exceção de soundness do
[ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md).

Sem witness de elementos no runtime ([ADR-0170](0170-witness-de-containers-adiado.md), que
continua o destino pós-freeze), o checker não consegue revalidar a promessa a cada leitura.
Também não pode simplesmente banir `Any as Map[String, Any]`: `std_jsonrpc_data.lx` e
`std/jsonrpc.lx` leem JSON por esse cast, e o próprio `std/json.lx` precisa montar o valor
de entrada. A mutação é o ponto onde a confiança deixa de ser justificável: um container
mutável obtido por `as` de `Any` pode ter outra view invariante (inclusive uma lista vazia,
que satisfaz qualquer cast de elemento por vacuidade).

## Decisão

**O checker acompanha o cast explícito de `Any` para `List`/`Map` como uma view provisória
interna e recusa mutação por essa view; qualquer escrita que possa alcançá-la a invalida e
a leitura posterior exige um novo `as`.**

Regras observáveis:

1. `x as List[T]`/`x as Map[K, V]` com `x` de tipo estático `Any` produz uma view. O tipo
   publicado continua o do cast; nenhum tipo novo cruza o THIR (`CastViewTy` vive só no
   mapa de narrowings e é apagado por `erase_literals`, `display`, `join_states` e
   `_publish`).
2. Mutar o container por essa view — `push`, `pop`, `remove`, `xs[i] = v` ou `m[k] = v` — é
   `E3025` (`Can't mutate a container obtained by casting from \`Any\` to ...`), em todos os
   canais e também no modo gradual. A leitura (`xs[i]`, `m[k]`, `keys`, `for-in`, `join`,
   `len`, `get`/`has`) continua permitida.
3. A view se propaga por alias (`val`/`var`/atribuição), `Grouping`, ternário/lógico,
   índice (inclusive índice de tupla), resultado de método, variável de `for-in`, braços de
   `Match` e destructuring de tupla (literal direto ou variável com proveniência de tupla);
   proveniência de view global/capturada é herdada por corpos de função/lambda, que não
   herdam o resto do fluxo (ADR-0086). Um alias de container em `Any`
   (`val boxed: Any = xs`) também é rastreado por binding (`_alias_sets`), e o cast de
   `boxed` marca `xs` como container aliado (`_view_aliases`). Views aninhadas em
   agregados frescos — inclusive quando o agregado é devolvido como união/opcional — são
   materializadas como chaves internas do binding e valem para índice e destructuring;
   views guardadas em campos são rastreadas pela declaração do campo (com precedência do
   caminho local do binding), valendo para cópias, instâncias e corpos de função, e viram
   stale em escritas/chamadas alcançáveis.
4. Uma escrita em container que não seja por uma view (`xs.push`, `xs[i] = v`,
   `m.remove(k)`) invalida as views do mesmo tipo de container cuja promessa pode mudar;
   views do mesmo tipo estático do receptor sobrevivem porque a escrita é checada contra
   esse tipo (containers são invariantes). Lista e mapa não se invalidam mutuamente.
5. Uma chamada de usuário que pode escrever containers invalida todas as views vivas
   quando pode alcançá-las por alias/closure: chamada de método de classe/interface (o
   dispatch virtual inclui hierarquia e implementações, nunca só o método do tipo
   estático), chamada de closure/valor de função/valor sombreado (inclusive um local que
   sombreia função top-level ou builtin), chamada sem argumentos (pode mutar globais) ou
   com argumento que pode carregar alias (`Any`, container concreto marcado como alias de
   view, view, callback, literal novo contendo um desses, ou agregado — tupla, união/
   opcional, `List`/`Map` aninhados e literais de container/tupla — que contenha o alias).
   Fora disso, invalida as
   views de argumento, globais e capturadas. Para não invalidar em chamadas sabidamente
   puras (como `field`/`nodeList` do compilador em Loxia), o checker pré-calcula um
   resumo sintático conservador de escrita: `IndexSet`, métodos mutadores, chamadas a
   funções/métodos que escrevem e nomes locais sombreados contam como escrita; chamada
   desconhecida/valor de função também conta. O retorno de função também carrega view/alias
   (`_ReturnProvenance`): função que devolve `b as List`/`Map`, parâmetro (inclusive
   callback/closure), global/derivado de cast ou literal de container/tupla contendo um
   desses mantém a view/alias no resultado da chamada;
   chamada que recebe view/alias carrier continua invalidando todas as views quando o
   alvo escreve. Objetos cujo binding/campo recebeu view/alias (ou devolvidos por chamada
   com argumento view/alias) e classes com view em campo contam como possíveis portadores
   de alias; views de campo são rastreadas por declaração e uma chamada em objeto com
   campo-view stale é recusada, além da leitura stale.
6. Depois da invalidação, ler a view é `E3025`
   (`The cast from \`Any\` to ... is stale after a mutation; cast again with \`as\` ...`).
   Um novo `as` revalida os elementos no runtime e volta a ser uma view válida. Isso vale
   no `--check` estrito e no `--run` gradual, para que o `run` não aceite um programa que
   o tree mataria com erro de tipo.
7. Views totalmente dinâmicas (`List[Any]`, `Map[Any, Any]`) não têm promessa de elemento
   para invalidar (ler `Any` é sempre seguro), mas também são recusadas como receptor de
   mutação: a escrita por elas poderia quebrar uma view/declaração estreita do mesmo
   container.

### Freeze e aceitação

Vale a exceção de soundness do [ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md)
e a regra do [`plano_checker.md`](../../plano_checker.md) §2.3: estreitar a aceitação só
para programa que hoje morre no oráculo (o mínimo morre com `R1000`), com migração de golden
e nota no `CHANGELOG.md`. A regra é deliberadamente conservadora: mutar por um cast de `Any`
mesmo quando o tipo escrito é compatível também é recusado, porque sem witness não há como
provar que o container original não tem outra view mais estreita. O corpus foi migrado
(`kernel_strings_errors.lx` perde o bloco do padrão e vira o caso de erro
`errors/any_cast_alias_mutation.lx`); `std/json.lx::_finish` usa um `is` positivo para que
o `as` venha de um tipo já estreitado, sem mudar o comportamento observável.

Não há mudança em `loxia_core/backend/**`, `runtime/**`, `loxia_core/c_backend/**`,
sintaxe, ABI, schema do THIR ou `loxia_core/execution/interpreter.py`. Nenhum código
diagnóstico novo: reutiliza `E3025` (`ANY_ACCESS`), sem `E4xxx`. Programas válidos que só
leem o cast (`std_jsonrpc_data.lx`, o corpus válido e os fontes self-hosted) continuam
aceitos; `std/`, `loxia_core/c_backend/` e `loxia_core/thir_eval/` passam no check estrito.

## Consequências

### Positivas

- O padrão mínimo da #579 e o irmão de cast de estreitamento + escrita pela alias do
  [ADR-0170](0170-witness-de-containers-adiado.md) deixam de passar no `--check` e no
  `run` nos três canais: exit 65 antes da execução, sem `--check` limpo com erro de tipo
  em runtime.
- A leitura dinâmica de JSON (`Map[String, Any]`/`List[Any]`) continua funcionando, e o
  compilador self-hosted (Python de referência e fontes Loxia) continua compilando.
- A decisão mora só no checker e é apagada antes do THIR; snapshots de THIR/LL mudam
  apenas pelos casos do corpus migrados.

### Negativas / custos

- Mutar diretamente um container obtido por cast de `Any` com tipo compatível
  (`val xs = any as List[String]; xs.push("b")`) passa a ser `E3025`, mesmo quando o
  programa rodaria. É o preço de não ter witness; o caminho de correção é copiar para um
  container novo ou estreitar com `is`/tipo declarado.
- O resumo de efeitos é sintático e conservador: chamadas que escrevem em containers mas
  não alcançam a view (ou que apenas alocam containers novos) podem invalidar views demais
  e gerar falso `E3025`. Um falso positivo é preferível a um furo; a precisão fina de
  efeitos/escape continua no CHK-P1.1 ([ADR-0107](0107-adiados-e-nao-objetivos.md)).
- A [#583](https://github.com/loxia-lang/loxia/issues/583) fechou as limitações desta
  fatia: alias por campo/objeto, mutação por narrowing `is` de `Any`
  (`if a is Map[String, Any] { a["k"] = ... }`) e view escondida em agregado fresco
  devolvido como união/opcional usam a mesma invalidação e leitura `E3025`; o witness de
  runtime do [ADR-0170](0170-witness-de-containers-adiado.md) e a
  [#386](https://github.com/loxia-lang/loxia/issues/386) seguem como o fechamento
  completo da invariância de containers.
- Alias por tupla, união/opcional, `List`/`Map` aninhados e literais de container/tupla
  em argumento e retorno direto (`return [xs]`) é coberto pelo rastreamento desta fatia.
  A view escondida em agregado **fresco** devolvido como união/opcional
  (`fn make(b: Any) -> (List[String], Int)? { return (b as List[String], 1) }` ou
  `List[List[String]]?`) também é coberta desde a
  [#583](https://github.com/loxia-lang/loxia/issues/583).
- O `--check` paga um passe sintático extra para o resumo de efeitos (pequeno, mas não
  zero).

### Neutras

- Sem sintaxe, sem mudança de runtime/backend/THIR, sem novo código de diagnóstico.
- `tests/checker_soundness_allow.toml` não muda (os five value-dependent entries ficam);
  a entrada de instrumentação de `kernel_strings_errors.lx` do #518 sai quando o ramo do
  #518 for integrado.

## Alternativas consideradas

| Alternativa | Por que não |
| --- | --- |
| Witness de elementos no runtime (A, ADR-0170) | Representação nova em três motores, pós-freeze/F5-F6; custa ABI, THIR/snapshots e duplicação Python agora. Continua sendo o destino para fechar a invariância geral. |
| Views `readonly` na superfície (ADR-0178) | É feature/sintaxe pós-freeze (#572); não fecha a aceitação da 1.4. |
| Aceitar a mutação e só invalidar a confiança na leitura | Não fecha o caso em que a mutação pela view larga quebra uma **declaração** estreita (`val m: Map[String, Int]; ...; m["k"] + 1`) nem a lista vazia que satisfaz dois casts; e no modo gradual a leitura caindo para `Any` voltaria a passar. |
| Proibir todo `Any as Map/List` | Quebra `std_jsonrpc_data.lx`/`std/jsonrpc.lx` e o compilador self-hosted, que leem JSON por esse cast. |
| B-lite só no receptor sintático | Vaza por alias (`val b = a`), índice/campo, argumento de função e captura; a propagação e o resumo de efeitos fecham esses caminhos sem sintaxe nova. |
| Invariância de containers validada só no backend | Viola I4 (o checker é a fonte única) e o tree continuaria divergindo do nativo. |

## Como verificar

- `tests/test_checker.py`: leitura de cast aceita (`List`, `Map`, aninhado, `Match`,
  destructuring e índice de tupla); mutação direta, por alias, índice `set`, `push`,
  `remove` e container aninhado recusadas com `E3025`; view invalidada por
  `push`/`remove`/índice em container declarado, dispatch virtual (base pura, subclasse
  escrevendo; interface), alias não-view passado a função, callback/closure, closure
  direta, sombreamento de função/builtin (também no resumo de efeitos), retorno de
  função/callback/global view, `Match`, destructuring e índice de tupla, com leitura
  posterior `E3025`; argumentos agregados e retornos diretos (tupla, opcional local,
  `List`/`Map` aninhados e `return [xs]`) também; alias por campo/objeto, mutação por
  narrowing `is` e retorno de agregado fresco em união/opcional também; a leitura antes da
  mutação continua aceita. O recast positivo é aceito e um recast com lista errada falha
  `R1011` no `as` em runtime.
- `tests/cases/errors/any_cast_alias_mutation.lx`: o mínimo da #579 é erro de compilação
  (exit 65) e está em `COMPILE_ERRORS`; `tests/cases/kernel_strings_errors.lx` mantém os
  demais erros de kernel sem o bloco do cast.
- `std_jsonrpc_data.lx`, `std_json.lx`, `std_jsonrpc.lx`, `std/json.lx` e os fontes de
  `loxia_core/c_backend/`/`loxia_core/thir_eval/` passam no `--check` estrito.
- `uv run python main.py --check`, `--engine=tree`, `--engine=native` e `--engine=thir` no
  mínimo saem 65 com a mesma mensagem; `uv run pytest tests/test_checker.py
  tests/test_checker_flow.py tests/test_checker_sweep.py tests/test_frontend_oracle.py
  tests/test_thir_boundary.py tests/test_package_layers.py -q` verde; snapshots do
  oráculo/THIR/LL regenerados.

## Referências

- [#579](https://github.com/loxia-lang/loxia/issues/579) — achado da instrumentação (#518).
- [#386](https://github.com/loxia-lang/loxia/issues/386) — irmão de cast `Any` para container
  parametrizado, lado nativo.
- [ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md) — congelamento e
  exceção de soundness.
- [ADR-0170](0170-witness-de-containers-adiado.md) — witness de containers adiado.
- [`docs/spec/semantica.md`](../spec/semantica.md) — contrato observável de casts e
  invariância.

## Emenda 2026-12-17 — resumo de efeitos único (#616)

O resumo sintático de containers descrito na decisão 5 foi aposentado: a invalidação das
views consulta a projeção `containers` do resumo checado único
([ADR-0180](0180-resumos-de-efeito-de-escrita.md), emenda #616), acumulado no passe do
corpo junto com `heap`. `IndexSet` e `for-in` de iterador de usuário marcam a projeção;
chamadas a módulos nativos (#617), construtores de enum e métodos não mutadores de
`List`/`Map` não; um `init` que só inicializa campos de `this` também não invalida as
views. Os repros de iterador de usuário e de campo `write` colidindo com nome de membro
nativo passam a `E3025`; campo chamável com nome `get`/`has`/`keys`/`values` e receptor de
classe/interface sem método despachado são conservadoramente escritores. Dependência para
frente/recursão pura também é conservadora na projeção `containers` (pode gerar `E3025`
falso em função pura declarada depois do chamador); a regra de leitura/escrita/recast
desta ADR não muda.
