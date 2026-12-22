# Changelog

Todas as mudanças relevantes da linguagem/interpretador. Decisões fechadas em
[`docs/decisoes.md`](docs/decisoes.md).

## [Unreleased]

> **Política de versão:** a 2.0 fica adiada para o LTS
> ([ADR-0160](docs/adr/0160-escopo-e-janela-da-2-0-adiada-para-o-lts.md)); a próxima 1.x (1.5)
> leva o compilador em Loxia (F4, THIR → C11 → `cc`,
> [ADR-0171](docs/adr/0171-f4-emite-c.md)) e a 1.4 congelou a linguagem e o interpretador
> ([ADR-0167](docs/adr/0167-congelamento-do-interpretador-e-cobertura-1-4.md)). As quebras da
> 1.3.0 continuam documentadas na seção dela.

### Adicionado

- **Bootstrap do compilador F4 (S8a)** ([#627](https://github.com/loxia-lang/loxia/issues/627)):
  `tools/c_bootstrap.py` e `make c-bootstrap` produzem stage0 → C0 → stage1 a partir do
  THIR v2 canônico do compilador, com cache por conteúdo (`c-bootstrap`), validação estrita
  em gcc/clang, UBSan, `-O0`/`-O2` e smoke determinístico. O override de heap de 1 GiB é
  só do bootstrap (512 MiB continua o default do produto; a medição vai para #488).
- **Stage2 e equivalência comportamental do bootstrap F4 (S8b)**
  ([#629](https://github.com/loxia-lang/loxia/issues/629)): `make c-bootstrap` agora
  produz também o stage2 a partir do C emitido pelo stage1, com chave de cache `stage=stage2`
  e sem reusar o stage1, e prova `stage0 ≡ stage1 ≡ stage2` no corpus congelado e no bloco
  de recusa/erro (C/stdout/stderr/exit), além de comparar os 648 binários gerados pelos
  estágios ao tree-walk nos três canais (I1). O resumo do gate é determinístico
  (contagens/digests); RSS/tempo só com `--measure`.
- **Fechamento documental da S8 (S8c)** ([#631](https://github.com/loxia-lang/loxia/issues/631)):
  consolida a evidência re-verificada do bootstrap stage0 → C0 → stage1 → stage2 no estado
  merged de S8a/S8b (a suíte classifica 475 casos = 324 emitidos + 144 front-end + 7
  recusas declaradas; os estágios são comparados nos 331 emitidos/recusa, 340 payloads, e
  em 10 payloads de protocolo; 648 binários, 31/31 construtos, 0 divergências), registra comandos,
  digests, RSS e tempo como evidência e mantém o default de 512 MiB (teto de 1 GiB só do
  bootstrap; a política de heap/`--max-heap` fica na
  [#488](https://github.com/loxia-lang/loxia/issues/488)). Nenhum comportamento observável
  muda; o G3/G4/G5 e a S9 ([#632](https://github.com/loxia-lang/loxia/issues/632)) seguem
  abertos, com a [#338](https://github.com/loxia-lang/loxia/issues/338) até o G5.
- **Fuzz do checker** ([#533](https://github.com/loxia-lang/loxia/issues/533),
  CHK-HRD.7): `fuzz/fuzz_checker.py` é um alvo Atheris coverage-guided que usa
  `FuzzedDataProvider` para gerar programas bem tipados (aceitos pelo `--check` estrito)
  e mutar tokens de programas-semente; `tests/test_fuzz_checker.py` roda as mesmas
  entradas com Hypothesis, executa os gerados no tree-walk com
  `LOX_TYPE_INSTRUMENT=1` e exige zero falhas de instrumentação, e a mutação nunca pode
  levantar exceção. Integrado em `make fuzz-checker` e no job `atheris-checker` do
  workflow de fuzz.
- **Fuzz de casts, efeitos e iteradores no checker** ([#619](https://github.com/loxia-lang/loxia/issues/619)):
  `fuzz/cast_cases.py` gera com seed determinística casts genéricos `Any`/união/concreto → `T`,
  casts `Any → List/Map` com aliases por variável/campo/container/tupla/opcional/retorno/
  iterador, `for-in` sobre iterador de usuário com escrita, campos/métodos com nomes de
  membros de módulo nativo e chamadas puras de módulo nativo dentro de guardas de refino;
  `fuzz/fuzz_checker.py` e `tests/test_fuzz_checker.py` integram as famílias e
  `tests/test_checker_fuzz_regressions.py` fixa os repros de #615–#618. A instrumentação
  ganha os pontos `cast` (valor produzido por `as`) e `view` (leitura de view de cast de
  `Any`), cobrindo view stale mesmo quando o checker não invalida. Sem sintaxe, ABI ou
  mudança de backend/THIR; sem allow-list nova.
- **Resumos conservadores de efeito de escrita** ([#519](https://github.com/loxia-lang/loxia/issues/519),
  CHK-P1.1, [ADR-0180](docs/adr/0180-resumos-de-efeito-de-escrita.md)): o checker acumula
  `escreve_heap` no passe do corpo de cada função/método/lambda e o publica em
  `CheckArtifacts.write_effects` (`dict[Function | Lambda, bool]`, campo do objeto
  `frozen`; o THIR não o consome). `_call_may_run_user_code` passa a consultar o resumo:
  uma chamada de usuário provadamente pura (só lê/calcula e chama alvos diretos já
  checados e puros ou nativas puras atuais) preserva refinos de campo/índice e de `var`
  capturado/global — limpando o falso positivo do [ADR-0142](docs/adr/0142-check-por-fases.md)
  (`if (p.nome != nil) { p.registrar(); print(len(p.nome)) }`). O resumo nunca é otimista:
  escrita em campo/índice, `push`/`pop`/`remove`, escrita em capturada/global, iteração de
  tipo de usuário, chamada a escritor/construtor/valor de função/lambda/callback/
  desconhecido/override/`Any` e função declarada depois/ainda não checada continuam
  invalidando. Nativas puras atuais e métodos de `List`/`Map` mantêm o comportamento; o
  resumo sintático de containers do [#579](https://github.com/loxia-lang/loxia/issues/579)
  continua sendo o das views de cast. Sem sintaxe, ABI, backend/runtime, THIR ou
  diagnóstico novo; o corpus ganha o caso aceito `pure_method_field_refinement.lx` (`l6`)
  e o `--check` segue dentro do ratchet de 1,35× (~1,25× do baseline).
- **Benchmark local de `--check`** ([#522](https://github.com/loxia-lang/loxia/issues/522),
  CHK-HRD.8): `bench/check.py` (`make bench-check`) mede o `--check` real do CLI em um caso
  sintético determinístico de 1500 funções gerado em runtime (fluxo, `val`/`var`,
  união/narrowing, opcional, listas/mapas e classes), com aquecimento + mediana de
  `--repeat` amostras e baseline versionado em
  [`bench/check_baseline.json`](bench/check_baseline.json) (mediana inicial de ~2,09 s nesta
  máquina). O ratchet é 1,35× e só `make bench-check-baseline` regrava o baseline; é um alvo
  local avulso como `make bench`, fora do `check-fast` e do CI.
- **Instrumentação transiente de tipos atrás de `LOX_TYPE_INSTRUMENT=1`**
  ([#518](https://github.com/loxia-lang/loxia/issues/518), CHK-HRD.3): o checker registra o
  tipo esperado em binding, argumento de chamada, retorno, escrita de campo e escrita de
  índice; o tree-walk compara o valor dinâmico via `matches_type` e acumula um relatório
  determinístico (`file:line:column: site: expected X, found Y`) sem diagnóstico público, sem
  mudar stdout/stderr/exit code nem o veredito; só o `run` gradual do tree-walk (`--engine=tree`)
  observa (strict `--check` não executa e o REPL não anexa/observa a instrumentação). Com a env
  var desligada (default) nada muda.
  A varredura in-process cobre 275 golden aceitos, 30 módulos `std/` e 10 exemplos,
  e é policiada pelo ratchet monotônico
  [`tests/checker_type_instrumentation_allow.toml`](tests/checker_type_instrumentation_allow.toml);
  o achado real de alias/cast `Any -> List[T]` está registrado com a issue
  [#579](https://github.com/loxia-lang/loxia/issues/579) (o ratchet de soundness antigo
  continua com cinco entradas). Sem flag nova na CLI, sem código `E4xxx` e sem ADR.

### Corrigido

- **`-> Never` representado no emissor C** ([#635](https://github.com/loxia-lang/loxia/issues/635)):
  o emissor C passa a representar o tipo bottom `Never` (contrato raise-only, #513) sem
  THIR v2, ABI, sintaxe ou regra de tipo nova: `cTypeOf` o mapeia para `neverType()`
  (`void` com kind distinto `never`), a chamada a uma função `-> Never` termina o bloco
  (sem valor de retorno nem fluxo posterior, com o call site do `raise` preservado), a
  declaração com inicializador `Never` emite uma referência `(void)` ao slot em vez da
  escrita (a referência silencia `-Wunused-variable` no binding morto) e a coerção de
  `Never` devolve o zero da representação alvo. O tipo `Never` usa a caixa dinâmica como placeholder inerte de armazenamento em slots/parâmetros/campos genéricos; todos os emissores de chamada (closure, método, interface, genérico e opcional) terminam o bloco e devolvem `never`, `coerce` devolve o zero da representação alvo e os consumidores (atribuição/retorno/argumento/campo, builtins, controle, match e indexação) propagam a divergência sem inventar valor nem emitir C inválido. Os caminhos ficam pinados por `never_edges.lx` (45 cenários capturados, incluindo método/interface/genérico/lambda, parâmetros/campos `Never`, `Box[Never]`, builtins e controle), `never_global_inferred.lx` e `never_global_annotated.lx`; `never_nested_call.lx` pina a divergência aninhada. `never_raise.lx` sai de
  `DECLARED_REFUSALS` e emite idêntico ao tree nos três canais (exit 70, `R1010` no
  sítio do `raise`); o fixture focado `tests/c_backend/never_nested_call.lx` pina a
  divergência aninhada. Medição
  única **473/475 idênticos = 329 emitidos + 144 front-end, 2 recusas, 31/31, 0
  divergências**; bootstrap com payload `adfcd056…` (3.955 decls, 527 statements, 33 arquivos), C0
  `6e989f4d…` (6.386.927 bytes), 658 binários e 0 divergências. O backend Python
  congelado de `run` continua recusando o tipo com `E4001` até o G3 (ADR-0173); o caso
  segue `PENDING`.
- **`for-in` sobre iterável de usuário no emissor C** ([#462](https://github.com/loxia-lang/loxia/issues/462)):
  o emissor C passa a emitir `iter()`/`next() -> T?` pelo tipo estático publicado
  (classe, interface, default ou instância genérica), encerrando no `nil` sem panic e
  desembalando o payload opcional; união escalar nilável em `next()` usa a caixa `Any`
  com checagem da tag `LOX_TAG_NIL`; o binding ganha slot ou célula nova por iteração e
  `break`/`continue` usam os labels do laço com o mesmo cleanup dos outros `for-in`.
  O lowering Python de referência recebeu a pilha de laço que faltava em
  `_for_instance` (correção de regressão para `break`/`continue`). `user_iterator.lx` e
  `std_iter.lx` saem de `DECLARED_REFUSALS`; medição única **472/475 idênticos = 328
  emitidos + 144 front-end, 3 recusas, 31/31, 0 divergências**; bootstrap com payload
  `7a000f39…`, C0 `98583304…` (6.171.609 bytes), 656 binários e digest de equivalência
  `223b7fe1…`. Sem THIR v2, ABI, sintaxe ou regra de tipo nova.
- **Slots locais `Any` com atribuição definitiva no emissor C** ([#634](https://github.com/loxia-lang/loxia/issues/634)):
  o emissor C alinha-se ao lowering de referência após a atribuição definitiva (#512):
  `var x: T` sem inicializador continua um slot `Any` (zero `nil`), mas a leitura tipada
  desembala sem `E4001` quando o checker prova a atribuição (`E3029`), e a marca
  defensiva só escala em cópia/atribuição, nunca limpa (#412). `T?`/`Any` seguem
  dinâmicos. `local_any_slot_assigned_typed_use.lx` e
  `definite_assignment_block_interface.lx` saem de `DECLARED_REFUSALS`; medição única
  **470/475 idênticos = 326 emitidos + 144 front-end, 5 recusas, 31/31, 0 divergências**;
  bootstrap com 652 binários e 0 divergências. Sem THIR v2, ABI, sintaxe ou regra de
  tipo nova.
- **Cast para parâmetro de tipo sem witness é recusado** ([#615](https://github.com/loxia-lang/loxia/issues/615)):
  `Any as T`, união/opcional → `T` e concreto → `T` com `T` parâmetro de tipo passam a ser
  `E3013` no checker (o tree-walk tratava como identidade e o backend checava o tipo
  monomorfizado, divergindo I1 e permitindo type confusion/SIGSEGV por alias); `T as T`
  continua identidade e executa. `std/sets.lx` perde `key as T`: `Set[T]` mantém os campos
  privados `_items: Map[Any, Bool]` para pertencimento e `_ordered: List[T]` para a ordem
  de inserção, preservando a API de métodos e o erro de chave do `Map` para
  `Set[Float].add`. ADR-0167/ADR-0079 emendados (exceção de
  soundness) e spec atualizada; regressões para os dois repros e para união→`T`.
- **Um único resumo checado de efeitos para refinamentos e views** ([#616](https://github.com/loxia-lang/loxia/issues/616)):
  o resumo sintático paralelo (`_write_effects`/`_compute_write_effects`) foi removido; o
  passe do corpo publica `_EffectSummary(heap, containers)`, e as views de cast consultam
  a projeção `containers`. Isso fecha os falsos negativos de `for-in` de iterador de
  usuário com escrita e de campo de função chamado `write` (homônimo de membro de módulo
  nativo) e de campo chamável com nome `get`/`has`/`keys`/`values`, agora `E3025`; um
  construtor com `init` que só inicializa campos e um método puro já checado não invalidam
  views. Dependência para frente (função pura declarada depois do chamador) e recursão
  pura são conservadoras e podem gerar `E3025` falso — custo declarado no ADR-0180 para
  manter uma única autoridade checada. ADR-0180/ADR-0179 emendados e spec atualizada.
- **Sem diagnóstico derivado depois de erro de operando** ([#618](https://github.com/loxia-lang/loxia/issues/618)): um operando que já falhou (por exemplo uma view de cast stale com `E3025`) devolve o tipo interno `<error>` e a expressão pai (binário, unário, alcance, condicional, lógico, `match`, atribuição, campo/escrita de campo, `as` e `for-in`) não emite mais um diagnóstico em cascata; erros independentes em outros operandos, argumentos (inclusive genéricos), braços de `match` ou statements continuam sendo reportados. Regressão para o repro da issue (só `E3025`) e para erros independentes.
- **Chamadas a módulos nativos preservam refinamentos** ([#617](https://github.com/loxia-lang/loxia/issues/617)):
  `_call_writes_heap` passa a tratar membros de `NativeModuleTy` (`math.sqrt`,
  `Int.parse`, `fs.*`, ...) como não escritores de heap Loxia, alinhando-os ao resumo
  já usado pelas views. O falso positivo que derrubava refinamentos de campo/índice
  depois de uma chamada nativa (ex.: `math.sqrt` dentro de `if (c.v != nil)`) deixa
  de ocorrer, sem mudar a aceitação de soundness; ADR-0180 emendado e spec atualizada.
- **Objeto de classe em assinatura de função (`is`/`as fn`)** (`#528`, `#597`): o backend
  nativo serializava `ClassObjectTy` como `Never` (representação 0), fazendo
  `f is fn() -> Any` divergir do tree-walk (representação 5, ponteiro). O runtime ganha o
  kind interno `O<id>` (`-6`, distinto de instância `C<id>`) emitido pelo backend Python e
  pelo emissor C, com `lox_rep_code` gerado mapeando `-6` → 5; regressão diferencial em
  `tests/cases/fn_class_object_return.lx`. A desserialização THIR também canonicaliza
  `<error>` e o lint de identidade de `Ty` cobre atributos/subscritos.
- **Views de cast de `Any` deixam de escapar por campos/objetos, `is` e agregados opcionais**
  ([#583](https://github.com/loxia-lang/loxia/issues/583)): o follow-up do
  [ADR-0179](docs/adr/0179-view-de-cast-de-any.md) fecha os três canais que ainda
  sobreviviam à invalidação da view. Views aninhadas em agregados frescos devolvidos como
  união/opcional — como `(List[String], Int)?` e `List[List[String]]?` — agora são
  materializadas no binding e valem para índice/destructuring; a leitura antes da mutação
  continua aceita e a posterior é `E3025`; views guardadas em campos são rastreadas pela
  declaração do campo (valendo para cópias, instâncias e métodos) e invalidadas por
  escritas/chamadas alcançáveis; e um objeto cujo binding/campo recebeu view/alias, ou
  devolvido por chamada com argumento view/alias, passa a contar como possível portador de
  alias. `--check` e `run` recusam com `E3025` o mínimo da issue
  (inclusive o programa com narrowing `is` que antes morria `R1000`), com leitura ainda
  aceita antes da mutação. Sem sintaxe, runtime/backend/THIR/ABI ou código diagnóstico
  novo; regressões em `tests/test_checker.py`.
- **Método duplicado com aridades diferentes não derruba o checker**
  ([#533](https://github.com/loxia-lang/loxia/issues/533)): o checker associava cada
  corpo de método à última assinatura com o mesmo nome, então métodos duplicados com
  aridades diferentes levantavam `ValueError` (`zip()` com tamanhos distintos). Para
  aridade divergente o corpo usa a própria assinatura; aridade igual mantém o caminho
  anterior, preservando a aceitação e a semântica de o último método vencer. O caso
  virou regressão em `tests/cases/errors/duplicate_method.lx` e no teste unitário de
  aceitação.
- **Corpo diferido lendo global de topo declarado depois é `E3003` fatal**
  ([#574](https://github.com/loxia-lang/loxia/issues/574)): o caso que o [#564](https://github.com/loxia-lang/loxia/issues/564)
  fechou para default de interface valia só ali; em `fn` de topo, método, lambda,
  função aninhada e leitura/atribuição dentro do corpo, o checker ainda rebaixava o
  diagnóstico. `--check` dava 65, o tree executava (0) e o nativo/THIR compilavam um
  panic `R1003` no `UNRESOLVED` (70). A regra do [ADR-0175](docs/adr/0175-atribuicao-definitiva-de-globais.md)
  agora cobre todo corpo diferido, incluindo bindings de destructuring: um global
  declarado depois da declaração que contém o corpo — ou pela própria declaração, como
  `val f = fn() => f` — é `E3003` fatal (65) nos quatro canais, mesmo que o corpo só
  seja chamado depois. A leitura direta no topo antes da declaração continua
  rebaixável (`--check` 65, engines `R1003`); aceitar a leitura antecipada segue
  exigindo análise de ordem de chamada/efeitos (CHK-P1.1). Sem sintaxe, THIR, backend,
  runtime ou código de diagnóstico novo.
- **Cast de `Any` para container mutável deixa de sobreviver à mutação por alias**
  ([#579](https://github.com/loxia-lang/loxia/issues/579), achado da instrumentação de
  [#518](https://github.com/loxia-lang/loxia/issues/518)): `val boxed: Any = ["a"]; val
  strings = boxed as List[String]; val anys = boxed as List[Any]; anys.push(1);
  join(strings, ",")` passava no `--check` e morria com `R1000` no oráculo. O cast
  explícito de `Any` para `List`/`Map` vira uma view provisória do checker: mutar por ela
  é `E3025`, e qualquer escrita/chamada que possa alcançá-la invalida a view — inclusive
  por dispatch virtual (subclasse/interface), callback/closure, alias de container não-view
  passado a função, sombreamento de função/builtin, retorno de função/callback que carrega
  view/alias, braço de `match`, destructuring ou índice de tupla; a leitura posterior
  também é `E3025` e exige novo `as` (no `--check` e no `run` gradual, nos três canais;
  o novo `as` revalida em runtime e falha `R1011` se o container ficou errado). A leitura
  pura continua aceita (`std_jsonrpc_data.lx`), `std/json.lx` estreita
  com `is` antes do cast, `kernel_strings_errors.lx` perde o bloco do padrão e ganha o
  caso de erro `errors/any_cast_alias_mutation.lx`. Mutar diretamente por um cast de `Any`
  mesmo com tipo compatível passa a ser recusado (sem witness de runtime, o custo é
  conservador). Sem mudança de runtime/backend/THIR; ver a
  [ADR-0179](docs/adr/0179-view-de-cast-de-any.md); o follow-up
  [#583](https://github.com/loxia-lang/loxia/issues/583) estendeu o rastreamento para
  alias por campo/objeto, narrowing `is` e retorno de agregado fresco em união/opcional.
  O rastreamento cobre também agregados: tupla, união/opcional, `List`/`Map` aninhados e
  literais de container/tupla em argumentos e retornos diretos (inclusive `return [xs]`)
  propagam o alias e invalidam a view no chamador.

- **Default de interface que lê um global declarado depois é recusado de forma fatal**
  ([#564](https://github.com/loxia-lang/loxia/issues/564)): o `E3003` era rebaixável, então
  `--check` saía 65, o `run` nativo compilava e emitia um `R1003` no ponto e o tree
  executava. O diagnóstico agora nomeia a declaração posterior
  (`Variable 'g' is declared after interface 'I'; ...`), é fatal e os três canais saem 65
  com a mesma mensagem. Aceitar a leitura exige ordem de chamada/efeitos (CHK-P1.1). Ver a
  emenda na [ADR-0175](docs/adr/0175-atribuicao-definitiva-de-globais.md).
- **Default de interface lê globais do módulo** ([#558](https://github.com/loxia-lang/loxia/issues/558)):
  o corpo do default era emitido no bootstrap, antes dos `var` de topo, e a leitura
  de um global morria com `E4002 internal lowering error: Undefined variable` embora
  o tree/THIR executassem. O lowering agora materializa as closures no bootstrap e
  emite os corpos depois dos statements de topo; o `.ll` dos casos com interface muda
  apenas a ordem das definições.
- **Leitura de local antes da atribuição é erro de checker** ([#512](https://github.com/loxia-lang/loxia/issues/512),
  CHK-P0.2): `var x: Int; print(x + 1)` numa função passava no `--check` e morria
  com `R1006` no oráculo porque o slot `Any` guarda `nil`. O checker agora exige
  atribuição definitiva: a leitura antes de uma atribuição que domina o uso em todos
  os caminhos é `E3029` (`Variable 'x' is used before it is assigned.`, exit 65).
  O dataflow dedicado intersecta `if`/`else`, ternário, `match`, `and`/`or` e `try`,
  trata corpo de laço como zero-ou-mais, faz `return`/`raise`/`break`/`continue`
  encerrarem o caminho e usa a captura do ponto de criação para lambdas/funções
  aninhadas. Globais/topo mantêm o comportamento atual até a #512b; a leitura tipada
  do slot já atribuído passa a compilar com a #411 (abaixo). Ver a
  [ADR-0174](docs/adr/0174-atribuicao-definitiva-de-locais.md).
- **Leitura tipada de slot `Any` local definitivamente atribuído compila**
  ([#411](https://github.com/loxia-lang/loxia/issues/411)): o backend Python congelado
  recusava com `E4001` qualquer leitura tipada de `var g: Int` sem inicializador,
  inclusive depois de `g = 5`, que o tree/THIR executam. Com a garantia de atribuição
  definitiva da [#512](https://github.com/loxia-lang/loxia/issues/512)/ADR-0174, o
  lowering desembala o slot normalmente nos três canais; naquele commit, a recusa
  conservadora ficava só para globais, locais de bloco de topo e defaults de interface
  (fora do passe, até a #512b e a correção abaixo), e um `Any` ainda não confiável
  copiado de lá mantinha a leitura tipada recusada
  (inclusive quando atribuído a um local capturado, que não propaga a contaminação de
  volta ao corpo que criou a closure).
  `local_any_slot_assigned_typed_use` sai de `PENDING` para `LEVELS` (l2).
- **Leitura de global antes da atribuição é erro de checker** ([#512](https://github.com/loxia-lang/loxia/issues/512),
  CHK-P0.2): `var s: String; print(len(s))` passava no `--check` e morria com `R1000`
  porque o slot `Any` guarda `nil`. O passe de atribuição definitiva agora cobre o
  escopo de módulo: a leitura de um global tipado sem inicializador antes de uma
  atribuição que domine o uso é `E3029`, e dentro de função/método/lambda (ou
  inicializador de campo) a leitura é recusada enquanto uma declaração sem
  inicializador ainda puder rodar — a função pode executar antes da atribuição de
  topo. A redeclaração reusa o binding e, sem inicializador, reseta o slot para
  `nil`; um global com inicializador, ou `T?`/`Any`, é legível. A sentinela `nil` de
  `fn` tipado some para globais: o substituto é `T?` explícito com narrowing
  (`fn_optional_call.lx`), e os quatro `ALLOWED` de leitura de global saem do
  ratchet, que fica só com os cinco casos dependentes de valor. O `E4001` do slot
  `Any` tipado segue até a #411. Ver a
  [ADR-0175](docs/adr/0175-atribuicao-definitiva-de-globais.md).
- **Atribuição definitiva cobre blocos, defaults de interface e aliases** ([#512](https://github.com/loxia-lang/loxia/issues/512),
  CHK-P0.2): locais de um bloco de topo e de um método default de interface passam
  pelo passe (antes um `var x: Int; print(x + 1)` nesses escopos passava no `--check`
  e morria com `R1006`). Aliases de tipo são resolvidos antes da isenção `T?`/`Any`,
  então `type MaybeInt = Int?; var g: MaybeInt; print(g)` e o equivalente local leem
  `nil` legitimamente, enquanto um alias de tipo não-nilable sem inicializador
  continua `E3029`. O lowering passou a confiar na leitura tipada desses escopos
  (#411), então o `--check` limpo compila nos três motores. Ver as emendas na
  [ADR-0174](docs/adr/0174-atribuicao-definitiva-de-locais.md) e na
  [ADR-0175](docs/adr/0175-atribuicao-definitiva-de-globais.md).
- **`Never` deixa de ser confiável no `--check`** ([#513](https://github.com/loxia-lang/loxia/issues/513)):
  função, método e lambda anotados `-> Never` passam a ser **raise-only** — todo caminho
  precisa terminar em `raise` (`E3018`) e `return`/`return expr` é erro. A chamada
  divergente continua atribuível a qualquer tipo. Fecha o caso que passava no check e
  devolvia `nil` no oráculo; o backend Python congelado segue recusando o tipo com
  `E4001`. Ver a emenda no
  [ADR-0039](docs/adr/0039-decisoes-tipos-pendentes.md).
- **Method values de `List`/`Map` no compilador C** ([#498](https://github.com/loxia-lang/loxia/issues/498)):
  `val f = xs.push`/`xs.pop` e `m.get`/`has`/`remove`/`keys`/`values` deixam de ser
  `E4001`: o emissor materializa o bound native no mesmo padrão de `Bytes` (env com o
  receptor + thunk), boxando os parâmetros e desboxando o retorno com a coerção de
  elemento publicada no `TGet.ty` (I4); `pop`/`remove` ancoram o panic no token do
  binding, como o tree. O caso `container_method_values` entra no corpus em `PENDING`
  (o `run` ainda usa o lowering Python congelado) e o C o verifica nos três canais.
- **`io.readLine`/`io.readAll` validam UTF-8 estrito nos três motores** ([#500](https://github.com/loxia-lang/loxia/issues/500)):
  o runtime C agora faz `R1000` no parêntese com a mensagem do tree em vez de devolver
  os bytes inválidos; `site: true` na tabela move o `.c` emitido dos casos com
  `std/io.lx` (digests remedidos em S7-followups). `--engine=native`, `--engine=thir` e
  o C batem com o tree em stdin binário inválido.
- **`os.exit` roda os `finally` ativos nos três motores** ([#499](https://github.com/loxia-lang/loxia/issues/499)):
  o runtime passou a lançar um sinal reservado e não capturável em vez de chamar
  `exit()` no ponto da chamada; o desenrolar existente de `try` executa os `finally`
  (um `return`/`raise` neles vence o exit, como no tree) e só o topo faz `fflush` +
  `exit(code)`. O avaliador THIR levanta `ExitSignal` e só chama o `os.exit` do host
  depois que os `finally` interpretados rodaram. `except Exception` não captura o exit;
  sem ABI nova.
- **Exceção não capturada sem `message` mostra `Name instance`** ([#480](https://github.com/loxia-lang/loxia/issues/480)):
  o diagnóstico de exceção não capturada (`R1010`) usava só o nome da classe quando o
  campo `message` não estava inicializado (`raise this` dentro de `init`), enquanto o
  tree-walk e a spec ([`docs/spec/semantica.md`](docs/spec/semantica.md)) mostram o
  display da instância (`E instance`). O runtime agora usa
  `lox_str_from_instance` nesse caminho, e `lox_str_data(NULL)` devolve `NULL` para o
  lowering congelado não desreferenciar o campo ausente (antes o motor nativo saía 245
  com o mesmo programa). Capturado e não capturado, C e nativo, batem com o tree; sem
  ABI nova, THIR ou mudança de sintaxe.

### Mudado

- **Ponto fixo de laço medido e recusado** ([#523](https://github.com/loxia-lang/loxia/issues/523),
  CHK-P1.4, docs-only, [ADR-0181](docs/adr/0181-ponto-fixo-de-laco.md)): a limitação
  declarada do [ADR-0141](docs/adr/0141-soundness-de-fluxo-do-checker.md) (corpo de
  `while`/`for-in` checado uma vez, sem CFG nem fixpoint) permanece. A medição estrita
  em 348 arquivos válidos (271 entradas de `LEVELS` sem expectativa de erro = 268
  aceitos + 2 `requires: rust` limpos + 1 `expect exit: 3`; 30/31 de `std/` — só
  `std/bytes.lx` isolado por mangling —; 10 exemplos; 2 `tests/lox/` e 34
  self-hosted/bundled) teve **0 erros `E3007`/`E3002` ou refino perdido atribuível a
  laço**; os 7 aceitos PENDING fora de `LEVELS` também são check-clean (268 + 7 = 275
  aceitos), e a instrumentação #518 rodou 315 execuções (275 goldens + 30 `std/` + 10
  exemplos) com 0 falhas/`allow = []`, e o sweep de soundness passou com 49 casos
  check-clean e 5 entradas de valor. Seis sondas construídas em `/tmp` (refino carregado por
  `while`/`for-in`/`elif`/`break`/`finally`) ainda recebem `E3007`; três padrões de
  contador/refino invariante/saída por condição são aceitos. O lower bound de uma
  segunda passada no `synthetic_1500` (300 `while` + 300 `for-in`) foi ~26,6 ms (~1% do
  check in-process), mas sem ganho real o custo/risco de reescrever fluxo congelado
  (ordem de diagnósticos/I3) não se justifica; `make bench-check` local mediu 1,36×
  contra baseline de 2087,55 ms (baseline intocado; variação de ambiente). Sem mudança
  de código, teste, snapshot ou corpus.
- **Exaustividade de `match` por domínio literal** ([#520](https://github.com/loxia-lang/loxia/issues/520),
  CHK-P1.2, emenda): `match` sobre `Bool` com `true` e `false`, sobre um literal de
  `Int`/`String`/`nil`, sobre um `val` inicializado por literal e sobre `x == <literal>`
  não exige mais `_`; a mensagem finita lista o valor que falta
  (`Non-exhaustive match; missing false.`). O domínio é interno ao checker e é apagado
  antes do THIR (`erase_literals`), então nenhum tipo literal aparece em diagnóstico ou
  no THIR. Limitações declaradas: `match -1` (unário), domínio ampliado no primeiro join
  e `Bool` literal mantendo os dois valores. Ver a
  [ADR-0177](docs/adr/0177-dominios-literais-internos.md).
- **`CheckArtifacts` como contrato único checker→THIR** ([#517](https://github.com/loxia-lang/loxia/issues/517),
  CHK-ARQ.1, interno): `build_thir(statements, artifacts, *, source_path)` recebe um
  dataclass congelado com as tabelas do checker em vez de nove `kwargs` soltos; sem
  mudança de comportamento (THIR, `.ll` e oráculo idênticos). Ver
  [`docs/tech/arquitetura.md`](docs/tech/arquitetura.md).
- **F4/S6 — fechamento 31/31** ([#469](https://github.com/loxia-lang/loxia/issues/469),
  emenda do [ADR-0171](docs/adr/0171-f4-emite-c.md)): a fatia de evidência que fecha a
  [#463](https://github.com/loxia-lang/loxia/issues/463) leva o fixture de construtos a
  **31/31** com `exceptions` (`try`/`except`/`finally`, `raise`, classe `Exception` do
  usuário, `is Exception`, panic capturado e `raise;` aninhado) e `entry`
  (`fn main() -> Result` retornando `Ok`, exit 0). A lacuna canônica dos testes de recusa
  passa a ser o módulo nativo como valor (`val d = digest`, `E4001` em 1:9, dono S7), com
  `native_module_value.lx` ainda `PENDING`. Sem código novo de emissor: medição única
  **379/439 idênticos = 275 emitidos + 104 de front-end**, 60 recusas, **31/31**, 0
  divergências; `corpus_hash` e manifesto de digest inalterados. Sem sintaxe nova, sem
  THIR v2, sem ABI nova.

- **F4/S6c — `try`/`raise`/`finally` no emissor C** ([#468](https://github.com/loxia-lang/loxia/issues/468),
  emenda do [ADR-0171](docs/adr/0171-f4-emite-c.md)): `--emit=c` passa a emitir
  `TTry`/`TRaise` sobre o runtime de unwinding que já era ABI (`LoxTryFrame`,
  `_setjmp`/`longjmp`). O frame é popado antes do dispatch/finally, cada `except` casa com
  `lox_exception_matches` sobre o descritor da classe e o binding tipado materializa
  `RuntimeError` para panics; `raise` grava o `site` da instrução e `raise;` reusa o
  handler corrente. `return`/`break`/`continue` desenrolam os `finally` ativos inline
  (uma vez, com `emitting`) e `return` dentro do `finally` vence o pendente; toda função
  com `try`/`raise` emite locais/parâmetros `volatile` para atravessar o `longjmp`. Panics
  `R1000–R1016` (divisão, `%`, `**`, shift, índice, `as`, aridade, `R1015`) ficam
  capturáveis dentro do `try` e exit 70 fora, com a mensagem de panic copiada para memória
  GC antes do `longjmp` (um `except` lia o buffer de pilha morto); `entry main -> Result`
  com `try` emite e um `raise` de união de instâncias lê o tipo/message dinâmicos do
  descritor.
  Medição: **379/439 idênticos = 275 emitidos + 104 de front-end**, 60 recusas, **29/31**,
  0 divergências; `native_edges.lx` segue declarado no host/std (S7) e 7 wrappers `std_*`
  cujo fonte em Loxia usava `try`/`raise`/`Result` também passam a emitir. O `raise this` não
  capturado com `message` unset ainda diverge do tree no `lox_diag_unhandled`
  ([#480](https://github.com/loxia-lang/loxia/issues/480)). Sem ABI nova, sem THIR v2,
  sem sintaxe nova.

- **F4/S6b — classes sintéticas `Exception` e `RuntimeError`** ([#467](https://github.com/loxia-lang/loxia/issues/467),
  emenda do [ADR-0171](docs/adr/0171-f4-emite-c.md)): `--emit=c` passa a materializar as
  duas classes nativas que o THIR nunca declara (`TVar` `BUILTIN` com `decl: null`), com o
  layout que o runtime já fixa — ids **900**/`901`, campos `message`/`site` na palavra 2/3
  do struct, descritores registrados base→derivada, slots globais de classe e ctors
  sintéticos de 1 `String` sem `lox_stack_enter`. `Exception("x")`/`RuntimeError("y")`
  imprimem `Name: message`, leem `e.message`/`e.site`, comparam por identidade e
  funcionam em `is`/`as` (`C<900>`/`C<901>`); `class E(Exception)` herda o prefixo e
  `super.init(...)` numa base sintética continua `R1004` no site, como no tree; o
  ids 900/901 ficam reservados e a alocação de classes do usuário os pula (a 900ª
  classe vira 902); o `site` de uma construção direta bate com o tree (`""` no topo, call site do frame dentro
  de uma chamada) e a [#476](https://github.com/loxia-lang/loxia/issues/476) registra a
  divergência pré-existente do lowering congelado no topo.
  `bytes_result.lx` (`error is Exception` sobre o enum `BytesError`) passa a emitir
  idêntico ao tree. `try`/`raise`/`finally` seguem S6c. Medição: **346/439 idênticos = 242
  emitidos + 104 de front-end**, 93 recusas, **29/31**, 0 divergências. Sem THIR v2, sem
  ABI nova, sem sintaxe nova.

- **F4/S5g — união de instâncias** ([#462](https://github.com/loxia-lang/loxia/issues/462),
  emenda do [ADR-0171](docs/adr/0171-f4-emite-c.md)): `--emit=c` passa a representar uma
  união cujos membros não-`nil` são todos `instance`/`interface` como o
  ponteiro de instância dinâmico `instanceType("")` (`void *`), com `nil` como `NULL`; a
  coerção instância/interface→ponteiro dinâmico é o mesmo ponteiro e o dispatch de método
  só existe depois da coerção para interface (tipo apagado). É o caso de
  `A() if p else B()` retornando interface, que o lowering Python congelado já executava;
  `interfaces.lx` (144:10) passa a emitir idêntico ao tree e sai da tabela de bloqueados.
  `is`/`as` para classe/interface concreta usam o matcher do runtime (`as (A | B)` é E3013
  do checker); uniões de objetos de classe, uniões mistas (nominal+escalar/container) e
  dispatch direto no ponteiro dinâmico continuam `E4001` declarados. Medição: **341/439 idênticos = 237 emitidos (233
  dos 314 diferenciais + 2 `PENDING` + 2 de erro de compilação) + 104 de front-end**, 98
  recusas, **29/31**, 0 divergências. `user_iterator.lx` (34:1) segue na segunda metade
  da #462. Sem THIR v2, sem ABI nova, sem sintaxe nova.

- **F4/S5f — slot tipado que começa nil e redeclaração global** ([#448](https://github.com/loxia-lang/loxia/issues/448),
  emenda do [ADR-0171](docs/adr/0171-f4-emite-c.md)): `--emit=c` passa a representar
  `var x: Int` sem inicializador como slot `Any` com a flag `uninitializedAny`, a mesma
  `uninitialized_any` do lowering Python congelado (#388, #403/#413). O slot começa no
  nil do `LoxValue`; `print`/`==`/truthiness/interpolação/`match` literal/atribuição são
  dinâmicos e `a = 1` boxa o valor no mesmo slot, enquanto a leitura em posição tipada
  (argumento/retorno) continua o `E4001` declarado. O store do zero fica no site da
  declaração, então um local reexecutado em `for`/`while`/bloco começa nil de novo; a
  flag viaja pela captura e `var b = a` a copia (o alvo vira `Any`). A redeclaração global reusa o **mesmo** `CGlobal`, porque o
  interpretador tem binding único: função, lambda e método já emitidos leem o valor novo
  (antes o C criava um slot novo e divergia, I1); `var g: Int; var g: Int` reseta o slot
  para nil, `var x = 1; var x = 2` reusa o slot `Int` e um slot `Any` recebe o valor
  boxeado. Trocar a representação de um global já tocado por código emitido continua
  `E4001`; sem toque, o slot novo é seguro e `global_redeclare_retype` segue emitindo.
  `match` de variante sobre o nil de um slot `Any` (`any_slot_match_enum`) continua
  `E4001` declarado. `var` de topo são pré-declarados antes dos defaults de interface,
  então um default que lê um global compila e bate com o tree (#459). Caso novo
  `global_redeclare_visible` policia a visibilidade da redeclaração. Medição: **340/439 idênticos = 236 emitidos (232 dos 314 diferenciais +
  2 `PENDING` + 2 de erro de compilação) + 104 de front-end**, 99 recusas, **29/31**, 0
  divergências. Sem THIR v2, sem ABI nova, sem sintaxe nova.

- **F4/S5e — classes genéricas monomorfizadas** ([#447](https://github.com/loxia-lang/loxia/issues/447),
  emenda do [ADR-0171](docs/adr/0171-f4-emite-c.md)): `--emit=c` passa a emitir classes
  genéricas, uma instância por `(Classe, tipos)` descoberta em `TModule.instances` e no
  `TCall.class_instance` já substituído (sem re-inferência, I4). Cada instância tem chave
  lógica e id determinísticos e símbolos C por id (`LoxInst<id>`, `ctor<id>`,
  `m<id>_<método>`, `gcls<id>`/`gdesc<id>`), então não há colisão de sanitização; o layout
  (campos/métodos/`init`/vtable/ctor) é por instância, com os `type_params` substituídos:
  `Box[Int]` e `Box[String]` não compartilham struct. O descritor é construído por um
  getter idempotente na primeira construção, então uma instância descoberta dentro de um
  corpo já em emissão (método ou função genérica que instancia outra classe) continua
  correta. `class G[T] implements I` monta o itab por instância e uma classe genérica
  pode herdar de uma base **não-genérica** (`class Box[T](Base)`: campos/vtable/`super` e
  `is Base`), enquanto herdar de uma classe genérica segue `E1005`; payload de enum com
  classe genérica (`Maybe[Box[Int]]`) resolve para a chave da instância. `Box[Box[Int]]`,
  `Pair[Box[Int], String]`, `No[T]` autorreferente, `Range`/`Any`/`Nil` como argumento e
  `init` com default emitem igual ao tree. Orçamento do ADR-0063 (256/8/1024) com `E4001`
  no site do template; classe genérica local, método/`init` genérico, tipo ainda variável
  e classe genérica como valor seguem `E4001` declarados. Medição: **334/438 idênticos = 230 emitidos (226 dos 313 diferenciais + 2 `PENDING` + 2 de erro de compilação) + 104 de front-end**, 104 recusas, **29/31**, 0 divergências. A S5e adicionou `generic_class`, `any_field_layout`, `match_statement_void` e `generic_class_inherit` à cobertura (dois casos novos no corpus).

- **F4/S5d — interfaces, itab e defaults** ([#446](https://github.com/loxia-lang/loxia/issues/446),
  emenda do [ADR-0171](docs/adr/0171-f4-emite-c.md)): `--emit=c` passa a emitir interfaces.
  Os ids são 1-based na ordem de fonte e `nominalIds["J:Nome"]` alimenta o texto `J<id>` de
  `is`/`as`/`fn`; `TInterfaceDecl` é no-op em runtime (interface não é valor) e a
  representação é o ponteiro da instância (tipo apagado, sem wrapper). Cada método
  não-abstrato (inclusive o default de corpo vazio `fn m() {}`) vira uma closure numa
  global C, emitida antes das statements de topo com `this: InterfaceTy(I)`; um default que
  chama um método abstrato despacha pelo itab da implementação concreta, nunca por chamada
  estática à interface. Cada classe que `implements` (topo, derivada ou local) monta um
  `LoxInterfaceEntryRuntime[interface_count]` com as interfaces efetivas (próprias +
  herdadas sem duplicata) e um itab de closures na ordem dos métodos: método da classe vence
  pelo slot da vtable, senão a closure default; o descritor grava `interface_count`/
  `interfaces` no lugar de `0`/`NULL`. Dispatch por tipo estático de interface (e o fallback
  de um default visível pelo tipo da classe) chama a closure com a instância no `this`;
  `obj.m` como valor é o bound method de interface. `is`/`as` usam `J<id>` com `R1011` no
  site do `as`; a anotação nominal publicada como `class` no THIR é reescrita para
  `interface`. Medição: **330/436 idênticos (226 emitidos + 104 de front-end), 106 recusas,
  29/31 construtos, 0 divergências**. `interfaces.lx` segue bloqueado pela classe genérica
  que `implements` (S5e) e por um condicional com tipo união de classes retornando
  interface; `user_iterator.lx` por `for-in` sobre iterável de usuário e pelas classes
  genéricas `BoxIter[T]`/`Box[T]` (S5e). Classes genéricas (S5e), `try`/entry (S6) e
  host/std (S7) continuam `E4001` com o site. Também corrige `super.m()` quando `m` só
  existe como default de interface da base: o emissor C e o lowering Python acham o
  default e o ligam ao `this` derivado, como o tree; `tests/c_backend/super_interface_default.lx`
  e um caso inline de `tests/test_backend.py` policiam os dois caminhos.
- **F4/S5c — enums, `Result` e `match` de variante** ([#445](https://github.com/loxia-lang/loxia/issues/445),
  emenda do [ADR-0171](docs/adr/0171-f4-emite-c.md)): `--emit=c` passa a emitir enums de
  usuário e os embutidos `Result` (id 0) e `BytesError` (id -1) como `LoxEnumValue`.
  `TEnumDecl` é no-op em runtime (o enum object não tem valor; `Cor.Verde` resolve pelo
  nome) e o enum object como valor é `E4001`, como no lowering Python. `Enum.Variante(args)`
  avalia os argumentos da esquerda para a direita, coage/boxa pelo payload resolvido do uso,
  tem aridade exata (`R1005` no parêntese) e constrói com `lox_enum_new`/`lox_enum_set`;
  variante sem payload constrói `count = 0` e variante com payload como valor é `E4001`.
  `match` de variante compara o id do enum + o nome da variante (estrito por tag), liga os
  bindings do payload no braço (célula quando capturados, `Nil` sem representação, `Any`
  para payload sem tipo concreto) e não avalia braços não escolhidos. `print`/`str`/
  interpolação/igualdade usam o runtime e `is`/`as` usam `E<id>` com `R1011` no site; a
  anotação `Enum` publicada como `class` no THIR chega à representação de enum.
  `Bytes.fromHex`/`fromBase64`/`toText` devolvem o `Result` embutido e `Bytes.concat` passa
  a emitir. A aridade errada de uma variante avalia os argumentos antes do `R1005`, como
  o tree; o lowering Python de referência recebeu a mesma correção. Medição: **322/436
  idênticos (218 emitidos + 104 de front-end), 114 recusas, 28/31 construtos, 0
  divergências**. `bytes_result` (`is Exception`, S6) e
  `any_slot_match_enum` (#388, S5f) seguem declarados; interfaces (S5d), classes genéricas
  (S5e), `try`/entry (S6) e host/std (S7) continuam `E4001` com o site.
- **F4/S5b — herança, `super` e classes locais** ([#444](https://github.com/loxia-lang/loxia/issues/444),
  emenda do [ADR-0171](docs/adr/0171-f4-emite-c.md)): `--emit=c` passa a emitir herança
  com prefixo base→derivada no struct (o offset de um campo da base é o mesmo na
  derivada), descritor com ponteiro `super`, vtable copiada da base com override no mesmo
  índice (métodos novos anexados), `init` efetivo (próprio ou herdado) e ctor com
  inicializadores base→derivada. `super.m()`/`super.init()` chamam a base direto, com o
  `this` corrente e os defaults do `init` efetivo; classes locais constroem descritor/
  vtable no statement, têm id determinístico, binding local/célula e `init`/métodos que
  capturam variáveis externas; `is`/`as` de classe local comparam o descritor da execução
  (duas execuções do mesmo `class` são classes diferentes, como no tree). `class_identity*`, `class_object_value`,
  `default_params`, `inheritance*`, `super*`, `fields_inheritance` e `local_class_*`
  passam a emitir. Medição: **309/436 idênticos (205 emitidos + 104 de front-end), 127
  recusas, 27/31 construtos, 0 divergências**. Enums/`Result` (S5c), interfaces (S5d),
  classes genéricas (S5e), `#388` (S5f), `try`/entry (S6) e host/std (S7) continuam
  `E4001` com o site.
- **F4/S5a — classes núcleo** ([#443](https://github.com/loxia-lang/loxia/issues/443),
  emenda do [ADR-0171](docs/adr/0171-f4-emite-c.md)): `--emit=c` passa a emitir classes
  de topo — struct de instância por classe (campo `Any` inline), descritor/vtable/closure
  de `init` construídos no statement e registrados, ctor com inicializadores constantes e
  bitmap (`R1013` no site do campo), `this`, campos `val`/`var` (`R1004`/`R1009`/`R1014`
  no site do nome), classe como valor (`R1003` antes da declaração), `is`/`as` `C<id>`
  (`R1011` no site), `print`/`str`/`==` e bound method (closure com
  `{method_closure, instance}` e thunk por método). Medição: **292/436 idênticos (188
  emitidos + 104 de front-end), 144 recusas, 27/31 construtos, 0 divergências**. Herança/
  `super`/classes locais (S5b), enums/`Result` (S5c), interfaces (S5d), classes genéricas
  (S5e), `#388` (S5f) e o resto de S6/S7 continuam `E4001` com o site.
- **F4/S4c — genéricos, variádicos e spread** ([#435](https://github.com/loxia-lang/loxia/issues/435),
  emenda do [ADR-0171](docs/adr/0171-f4-emite-c.md)): `--emit=c` passa a monomorfizar
  funções e lambdas genéricas a partir do `TCall.instance` do checker (símbolo C
  determinístico por `(FnId, tipos)`, worklist que cobre recursão/mútua, orçamento do
  ADR-0063 com `E4001` acima do teto), a aceitar variádicos (`...xs` vira `List` no ABI,
  `max_arity` `INT64_MAX`) e spread final (lista nova por cópia, como o tree; mesmos
  `R1005`/`R1006`), e a emitir `and`/`or` heterogêneo cujo resultado é `Bool`
  (`1 and true`, `"x" or false`, `x: Int? and true`), fechando a
  [#438](https://github.com/loxia-lang/loxia/issues/438). O lowering Python de referência
  ganhou o mesmo atalho de operando esquerdo sempre verdadeiro (regressão de I4/I1: o
  programa check-limpo já executava no tree), e o spread final passou a copiar a lista
  também no lowering de referência
  ([#439](https://github.com/loxia-lang/loxia/issues/439)). Medição: **262/436 idênticos (158 emitidos + 104 de front-end), 174 recusas, 26/31 construtos, 0 divergências**. Classes/enums,
  genéricos que capturam, `try`/`Result` e host/std continuam `E4001` com o site.
- **F4/S4b — funções, closures, células, `return` e `match`**
  ([#434](https://github.com/loxia-lang/loxia/issues/434), emenda do
  [ADR-0171](docs/adr/0171-f4-emite-c.md)): `--emit=c` passa a emitir funções de topo e
  aninhadas, lambdas, closures com células de captura (célula nova por iteração no
  `for-in`), `return` com epílogo único e `lox_stack_enter`/`lox_stack_leave`
  (`R1015`/`R1003` no site do tree), chamadas diretas/indiretas com a assinatura estática
  do `FnTy`, defaults preenchidos no call site direto, valores de função
  (print/`str`/igualdade/truthiness/sentinela/`is`/`as`), `match` literal/wildcard e
  expansão de aliases de tipo. Os defaults atravessam uma anotação mais estreita
  (`val f: fn(Int) -> Int = soma` preenche o default no call site, porque a anotação não
  converte em runtime) e a coerção que apagaria defaults num argumento/retorno é `E4001`,
  como no lowering Python; a igualdade de `fn?` normaliza a sentinela a `nil`. A medição
  vai a **250/434 idênticos (146 emitidos + 104 de front-end), 184 recusas, 26/31
  construtos, 0 divergências**. Genéricos/variádicos
  (S4c), classes/enums, `try`/`Result` e host/std continuam `E4001` com o site e
  bloqueados nas fatias seguintes.
- **F4/S4a — containers, indexação, métodos, `for-in` e `is`/`as`**
  ([#433](https://github.com/loxia-lang/loxia/issues/433), emenda do
  [ADR-0171](docs/adr/0171-f4-emite-c.md)): `--emit=c` passa a emitir `List`/`Map`/
  `Tuple`/`Range` (elementos boxeados no `LoxValue` do runtime), indexação com
  `R1007`/`R1008`, métodos de valor de List/Map/Bytes e `Int.parse`/`Float.parse`/
  `math.*`, `for-in` sobre Range/List/Map/Tuple/String/Bytes com `R1012`, `break`/
  `continue`, `is`/`as` (`R1011`) e destructuring de tupla. A S4 foi dividida em
  S4a/S4b/S4c; a medição vai a **209/434 idênticos (105 emitidos + 104 de front-end),
  225 recusas, 25/31 construtos, 0 divergências**. Funções/closures/`match`, classes,
  `#388` e host/std continuam `E4001` com o site e bloqueados nas fatias seguintes.
- **F4/S3 — interpolação, ternário, optionais/`Any` e `Bytes`**
  ([#425](https://github.com/loxia-lang/loxia/issues/425), emenda do
  [ADR-0171](docs/adr/0171-f4-emite-c.md)): `--emit=c` passa a emitir `"Oi, ${nome}"`
  (incluindo strings multilinha), `a if c else b`, `T?` escalares, uniões de escalares e
  `Any` (box `LoxValue` do runtime) e o namespace estreito de `Bytes`
  (`Bytes.empty`/`Bytes.fromText`) com `print`, `str`, `len`, igualdade e interpolação;
  atribuição e redeclaração de `val` viram `R1009` com o site do tree. O harness cobre
  **21/31** construtos e a medição vai a **156/434 idênticos (52 emitidos + 104 de
  front-end), 278 recusas, 0 divergências**; o que depende de S4/S5 (funções, classes,
  containers, métodos de valor) continua `E4001` com o site.
- **F4/S2 — ABI, emissor C11 e harness** ([#418](https://github.com/loxia-lang/loxia/issues/418),
  [ADR-0171](docs/adr/0171-f4-emite-c.md)): `loxia build --emit=c` passa a emitir C11 do
  compilador em Loxia para o subset declarado (escalares, strings, variáveis, `if`/`while`,
  operadores e `print`/`len`/`str`); `-o` grava o arquivo e `--debug` usa a aritmética
  checada. O C inclui o header do runtime com `_Static_assert` de `sizeof`/`offsetof`
  gerados do header, e o harness cobre flags estritas, UBSan, `-O0`/`-O2` e digest. O que
  está fora do subset continua recusado com `E4001` e o site do nó, sem fallback.

### Corrigido

- **Exceções: `site` no topo e ids reservados** ([#476](https://github.com/loxia-lang/loxia/issues/476),
  [#477](https://github.com/loxia-lang/loxia/issues/477)): uma `Exception("x")` construída
  no topo e nunca lançada grava `site = ""`, como o `current_site()` do tree, mesmo depois
  de uma chamada; dentro de uma chamada continua valendo o call site do frame. O fallback
  para o call site *pendente* saiu de `lox_exception_site` (`runtime/core.c`), então
  native, `--emit=ll`, THIR e C batem com o oráculo. Os ids 900/901 ficam reservados
  também no lowering congelado (`_class_index`): a 900ª classe do usuário vira 902 e não
  casa `is Exception` por id. Nenhum caso do corpus muda (as duas situações estão fora
  dele); o emissor C mantém o `nextClassId` e o teste de 900 classes.

### Verificação

- **F4/S7e — contratos de runtime/GC no caminho C** ([#493](https://github.com/loxia-lang/loxia/issues/493)):
  o harness F4 passa a pinar o equivalente no caminho C dos contratos de heap/GC do
  backend nativo (cap de 128 MiB, default de 512 MiB/~140 MiB, reciclagem, roots
  estáticos/objetos e `try`/exceção), os nove casos de pilha, o rooting em `-O2` com
  valor vivo atravessando `io.readUtf8`/`time.sleep` (a varredura conservadora do Boehm
  basta; `lox_keep` não foi adicionado) e o determinismo da emissão C e do display de
  módulo nativo/method value. O plumbing de produto de `--max-heap` continua na
  [#488](https://github.com/loxia-lang/loxia/issues/488); a lacuna canônica dos testes
  de recusa passa a ser o `for-in` de iterável de usuário (#462). A medição única S7
  registra **468/475 idênticos = 324 emitidos + 144 front-end, 7 recusas, 31/31, 0
  divergências**; sem sintaxe, semântica, THIR v2 ou ABI nova (emenda no
  [ADR-0171](docs/adr/0171-f4-emite-c.md)).

## [1.4.0] - 2026-12-03

Loxia 1.4.0 é a release do congelamento. A linguagem e o interpretador param na cobertura
1.4 ([ADR-0167](docs/adr/0167-congelamento-do-interpretador-e-cobertura-1-4.md)) e o
segundo motor — o avaliador THIR escrito em Loxia — assume `--interpret` no G3, com o
tree-walk congelado em `--engine=tree` como oráculo
([ADR-0168](docs/adr/0168-g3-interpretar-e-o-avaliador-thir.md)). Os diagnósticos
estruturados chegam aos três motores (envelope v2, `--json-out`/`--json-lines`, `--sandbox`
de build e `--stdin`, [ADR-0169](docs/adr/0169-diagnosticos-estruturados-nos-tres-motores.md)),
a ABI do runtime ganha fonte única e gate mecânico ([ADR-0171](docs/adr/0171-f4-emite-c.md) §2),
os parênteses de `if`/`while` viram opcionais
([#291](https://github.com/loxia-lang/loxia/issues/291),
[ADR-0161](docs/adr/0161-parenteses-opcionais-em-if-while.md)) e as divergências de I1
abertas na véspera do freeze (#384–#388 e
[#403](https://github.com/loxia-lang/loxia/issues/403)) são fechadas. A 1.4 sai com duas
limitações declaradas: o cast `Any` → container parametrizado
([ADR-0170](docs/adr/0170-witness-de-containers-adiado.md)) e a recusa conservadora do slot
`Any` local ([#413](https://github.com/loxia-lang/loxia/issues/413)). A 1.5 leva o
compilador em Loxia (F4, THIR → C11 → `cc`).

### Mudado

- **Diagnósticos no runtime nativo, sandbox de build e `--stdin`** ([#376](https://github.com/loxia-lang/loxia/issues/376),
  [ADR-0169](docs/adr/0169-diagnosticos-estruturados-nos-tres-motores.md)): o runtime C
  implementa `--json`/`--json-lines` e `--error-format` (registros JSONL no arquivo privado
  via `LOX_DIAGNOSTICS*`, envelope montado pelo CLI), com trace `head`/`omitted` e `R1010`/
  `R1016`/`R1000`/`R1015`. `run --json`/`--sandbox`/`--stdin` passam a compilar no motor
  nativo (default); o sandbox vira perfil de build (`sandbox=1` na chave; as primitivas
  negadas viram o mesmo `R1000` no sítio da chamada) e o `--stdin` cria um entry virtual com
  `--file-name`/`<stdin>`. `_native_requested` não desvia mais para o THIR. O runtime não
  colore (I1); o `--color` segue no front end. Restam recusados por significado só
  `--max-heap`/`--no-cache` fora do nativo e `--keep-thir` fora do THIR.
- **Envelope de diagnóstico v2 e `run --json` sempre** ([#374](https://github.com/loxia-lang/loxia/issues/374),
  [ADR-0169](docs/adr/0169-diagnosticos-estruturados-nos-tres-motores.md)): o envelope JSON
  passa a `schema_version: 2`, com `engine` em `run` e `end`/`offset` **opcionais** para
  diagnóstico de runtime produzido pelo motor (que só conhece a posição inicial). `run
  --json`/`--json-lines` passam a emitir **sempre** (sucesso incluso) no tree-walk e no
  avaliador THIR; o nativo entra em #376. O `run` ganha `--json-out=PATH`, que grava o
  envelope num arquivo e deixa o stdout/stderr do programa intactos; em `--json-lines`, o
  evento `start` sai **antes** de executar (sobrevive a timeout/kill). O `loxia_run` do MCP
  passa a consumir o envelope por `--json-out` e a devolvê-lo em
  `structuredContent.result` (o conteúdo da tool fica só com o stdout/stderr do programa).
- **THIR com diagnósticos estruturados e MCP no avaliador** ([#375](https://github.com/loxia-lang/loxia/issues/375),
  [ADR-0169](docs/adr/0169-diagnosticos-estruturados-nos-tres-motores.md)): o avaliador
  implementa `--json`/`--json-lines` e `--error-format`; o `--color` segue sendo do front
  end e o runtime não colore, como no tree (I1). Os registros vão por um
  arquivo privado `0600`, lido e validado pelo CLI; registro inválido vira `E4002`, nunca
  silêncio) e `--sandbox`/`--stdin` continuam valendo. `run --engine=thir` aceita os mesmos
  programas graduais do tree-walk (o `build --emit=thir` continua estrito) e recusa só
  `--debug` por significado (aritmética checada é dos motores compilados). O `loxia_run` do
  MCP passa a rodar no THIR (`--engine=thir`), constrói o avaliador fora dos rlimits do
  filho e exige o extra `llvm` (`E4004` sem ele); o `structuredContent.result` é o envelope
  v2 com `engine: "thir"`. `run --json` passa a cobrir também `os.exit` nos dois
  motores: o tree captura o `SystemExit` (sem duplicar o envelope do timeout) e o avaliador
  grava um marcador `start`, então `os.exit(65)` é um envelope vazio e não um `E4002`.
- **G3: `--interpret` é o avaliador THIR** ([#284](https://github.com/loxia-lang/loxia/issues/284),
  [ADR-0168](docs/adr/0168-g3-interpretar-e-o-avaliador-thir.md)): `--interpret` virou alias
  de `--engine=thir`; o tree-walk congelado só roda com `--engine=tree` (oráculo) e o REPL
  fica nele até a F5. As flags que implicam interpretação passam pelo avaliador e são
  **recusadas pelo nome** enquanto ele não as implementa — `--json`, `--json-lines`,
  `--error-format` ≠ `human`, `--color=always` e `--debug` exigem `--engine=tree`; `--sandbox`
  e `--stdin` funcionam no THIR. **Quebra:** a superfície interpretada passa a depender do
  extra `llvm` (sem ele, `E4004` + dica `--engine=tree`) e um programa sem anotações que rodava
  com `--interpret` agora sai 65 (anote ou use `--engine=tree`). `loxia test` e o `run` do MCP
  ficam no oráculo congelado até a F5 (testes não exigem anotação; o MCP precisa de `--json`).


- **Congelamento do interpretador Python na 1.4** ([#284](https://github.com/loxia-lang/loxia/issues/284),
  [ADR-0167](docs/adr/0167-congelamento-do-interpretador-e-cobertura-1-4.md)): a linguagem
  congela em **1.4** (`language ≤ 1.4`); `loxia_core/execution/interpreter.py`,
  `loxia_core/semantics/resolver.py` e o checker que os alimenta **não recebem feature nova** —
  só correção de regressão que mantenha o corpus byte a byte igual e endurecimento sem
  mudança observável. O corpus congelado (`tests/cases/`, `tests/official/`, snapshots e a
  suíte diferencial) passa a ser a especificação executável. O G3 (mover `--interpret` e
  `loxia test` para o avaliador THIR) segue pendente e é a única mudança de comportamento
  prevista; até ele, `--interpret` continua sendo o tree-walk.

### Adicionado

- **Ciclos de import entre módulos** ([#284](https://github.com/loxia-lang/loxia/issues/284),
  [ADR-0165](docs/adr/0165-ciclos-de-import.md)): o loader aceita ciclo e achata os módulos em
  DFS pós-ordem determinística (dependências antes dos importadores, entry por último).
  `class X(Y)`/`implements I` com `Y`/`I` declarado depois vira `E3028` (exit 65) em vez de
  `--check` limpo seguido de `R1003`, e campo de classe declarada depois (tipo que cruza
  ciclo) mantém `E3003` com nota apontando a regra do módulo folha. Sem sintaxe, THIR, ABI ou
  runtime novos; o split do THIR eval pode manter `EvalState` e os valores no folha e as
  funções em módulos mutuamente recursivos. O checker em duas fases
  ([#322](https://github.com/loxia-lang/loxia/issues/322)) e `mod.Type`
  ([#320](https://github.com/loxia-lang/loxia/issues/320)) seguem fora.

- **`--engine=native|thir|tree` e `--keep-thir` no `run`** ([#284](https://github.com/loxia-lang/loxia/issues/284),
  [ADR-0157](docs/adr/0157-invocacao-e-distribuicao-do-thir-eval.md)): a rota `thir`
  serializa o THIR do checker Python na forma `canonical` num arquivo `0600` de vida curta e
  o entrega ao avaliador em Loxia (`loxia_core/thir_eval/`), compilado na primeira execução e
  cacheado por conteúdo (nunca por programa). `--keep-thir PATH` preserva o payload para
  debug. O default continua `native`; `tree` é o `--interpret` de hoje. O avaliador ainda
  cobre o subconjunto de S1 (print/const/unária/binária) e recusa o resto com `E4001` (gap
  declarado); as flags que ele ainda não implementa (`--json`, `--json-lines`, `--sandbox`,
  `--stdin`, `--debug`, `--error-format` não-human e `--color=always`) são recusadas por
  nome, nunca redirecionadas para outro motor.
- **E3016 com reparo de wiring** ([#281](https://github.com/loxia-lang/loxia/issues/281),
  [ADR-0162](docs/adr/0162-reparos-de-e3016-wiring-e-geracao.md)): o diagnóstico de campo não
  inicializado agora oferece um fix `safe` que liga um parâmetro existente de `init`
  (`this.<campo> = <param>`) e um fix `unsafe` que gera o parâmetro e a ligação (ou o `init`
  inteiro quando ele não existe). O `loxia fix` aplica só o `safe`; o editor mostra os dois; o
  `= <default>` continua `unsafe` e só aparece quando o tipo tem default. O caso com `return`
  que deixa o campo faltando não ganha wiring (o append no fim não cobre esse caminho).


- **`run` compila com cache e `--interpret` mantém o tree-walk**
  ([#244](https://github.com/loxia-lang/loxia/issues/244),
  [ADR-0149](docs/adr/0149-motores-primarios-thir-e-congelamento.md),
  [ADR-0152](docs/adr/0152-run-aot-aceitacao-flags-e-cache.md)): `loxia run prog.lx`
  compila com o backend e executa o binário, com cache content-addressed por closure +
  manifesto/lock + flags + identidade da toolchain. Binário de runtime e de programa são
  reaproveitados por conteúdo; `--no-cache` força o build e `--max-heap` escolhe o teto do
  binário. Medição (8 núcleos, N=15): hit P50 **~100 ms** (vs 94 ms do interpretado em
  programa minúsculo) e **581 ms → 100 ms** no `bench/cases/loop_sum.lx`; primeira execução
  da máquina ~1,27 s (compila as unidades de runtime uma vez).
- **`loxia cache path` / `loxia cache prune`**: inspeciona a raiz do cache e remove os
  binários mais antigos por `mtime` até o limite (`--max-size`, default 1 GiB ou
  `LOX_BUILD_CACHE_MAX`), com `--dry-run` e `--json`; o limite também é aplicado depois de
  cada build do `run` (melhor esforço, sem afetar o resultado).
- **`E4004` (toolchain nativa indisponível)**: sem `llvmlite`/`libgc`/`cc`, o `run` AOT
  recusa com exit 65, instrução de instalação e a alternativa `--interpret` — em vez de
  traceback ou "internal lowering error".

### Mudado (quebra)

- **Superclasse/interface declarada depois**: agora é `E3028` no `--check`. Antes o programa
  passava no check e morria em `R1003` no runtime; classes declaradas dentro de função ficam
  fora da regra de superclasse (são criadas na chamada)
  ([ADR-0165](docs/adr/0165-ciclos-de-import.md)).

- **Parênteses opcionais em `if`/`elif`/`while`** ([#291](https://github.com/loxia-lang/loxia/issues/291),
  [ADR-0161](docs/adr/0161-parenteses-opcionais-em-if-while.md)): a forma canônica passa a ser
  `if expr` / `while expr` (e `elif expr`); `if (expr)` continua válido como expressão
  agrupada. Uma exceção: corpo na mesma linha começando por um token que continua a expressão
  (`(`, `[`, `-`, `+`, ...) é lido como parte da condição; o shape antigo de chamada agrupada
  com um argumento (`if (a) (b)`) recebe diagnóstico dirigido — use um bloco, quebre a linha ou
  remova o agrupamento do callee. O formatter remove o
  grupo externo e os grupos em torno de primárias (`if (a) and b` → `if a and b`), preserva
  grupos de operadores (`if (a or b) and c`), canoniza o scrutinee do `match` (`match (x)` →
  `match x`), põe corpo sem bloco na linha seguinte e mantém o grupo quando a condição tem
  comentário; fora de condições nada muda (`print((1))` fica). O parser desembrulha o grupo
  externo, então a AST de `if (a)` continua a mesma e o THIR não ganha nó; o corpus inteiro e
  os snapshots `.ll`/THIR/oracle foram regenerados.
- **`std.json` sem cap de aninhamento** ([ADR-0158](docs/adr/0158-json-sem-cap-de-aninhamento.md)):
  o leitor virou iterativo (pilha explícita) e `parse`/`parseResult` aceitam qualquer
  profundidade que caiba na memória; o erro `Invalid JSON: nesting is too deep.` deixa de
  existir. `stringify`/`pretty` continuam recursivos e limitados pela profundidade de
  chamadas (10.000, `R1015`): um valor pode ser lido e não escrito, e isso é documentado.
  Um documento de 17+ níveis que antes virava `nil` agora parseia.
- **`loxia run` compila por padrão**: usa o check **estrito** do `build`, então programa sem
  anotação (`E3004`) deixa de rodar e recebe uma dica apontando `--interpret`; o
  interpretador (gradual) continua disponível em `run --interpret`, no REPL e como oráculo.
  `--json`, `--json-lines`, `--error-format` diferente de `human`, `--sandbox`, `--stdin` e
  `--color=always` também executam no tree-walk enquanto o binário não tiver esses contratos
  ([#261](https://github.com/loxia-lang/loxia/issues/261)). Capacidade native-only passa a
  rodar no `run` (o `--interpret` continua recusando com `E3021`). O `loxia test` sem
  `--native` e o `make bench` continuam medindo o interpretador.

### Corrigido

- **Nomes de módulo nativo reservados no escopo global** ([#403](https://github.com/loxia-lang/loxia/issues/403),
  [ADR-0172](docs/adr/0172-nomes-de-modulo-nativo-reservados.md)): `digest`, `process`,
  `term` e `regex_engine` entram em `BUILTIN_NAMES` junto de `fs`/`io`/`os`/`time`;
  `val`/`var`/`fn`/`class`/`enum` com um desses nomes no escopo global passa a ser `E3014`
  (`Can't redefine builtin 'x'.`, exit 65) **nos três motores**, e locais/parâmetros
  continuam podendo sombreá-los. A opção de rebaixar só o backend deixaria o THIR
  divergente; a regra fica no checker. **Quebra:** o tree deixa de sair 70 (R1009) e passa a
  sair 65 nesse caso; o caminho de runtime continua testado com `check_on_run=False`. No
  backend, a leitura de um slot `Any` **local** possivelmente `nil` em posição tipada
  (inclusive capturado por closure) passa a ser recusada com `E4001` (lacuna declarada,
  `PENDING`); a recusa é conservadora — `var g: Int; g = 5; take(g)` também é recusada até a
  análise de atribuição definitiva. O `std` foi migrado para `return` direto dentro de
  `try`/`except`.
- **Rename/references do LSP pulavam importadores**: quando a declaração top-level era usada
  no próprio módulo, ou estava num ciclo de import, o caminho rápido montava edições só com o
  documento atual. Declarações top-level agora passam pelo workspace semântico; locais e
  parâmetros mantêm o caminho rápido ([ADR-0165](docs/adr/0165-ciclos-de-import.md)).

- **Payload do THIR eval: contrato e higiene** ([#284](https://github.com/loxia-lang/loxia/issues/284)):
  um payload corrompido/legado sem `k`/`schema_version`/`statements` agora é `E4002` (exit 65),
  nunca `R1008` com traceback do avaliador; a mensagem de falha de escrita é estável (sem o
  caminho do temporário, I3) e um Ctrl-C no meio da escrita remove o arquivo. O `args()` do
  programa avaliado continua vendo só os argumentos do programa (ADR-0157 §5).
- **Campo herdado de classe nativa entra no E2007**: o resolver só conhecia as classes
  declaradas no fonte, então `val message` numa subclasse de `Exception` passava no
  `--check` e os motores divergiam — a árvore dava `R1014` na declaração, o binário dava
  `R1013` na construção (e, dentro de um `try`, imprimia a mensagem no stdout com exit 0).
  A tabela de campos nativos agora vem do prelúdio (`Interpreter.known_class_fields()`),
  a herança é transitiva e o caso é `E2007` estático, como a spec já prometia para "a mesma
  classe ou a subclasse".
- **`return` de valor lido no `except` atravessa o `finally` no backend**
  ([#308](https://github.com/loxia-lang/loxia/issues/308)): o valor era gerado no bloco do
  handler (profundidade de cleanup > 0) e o `ret` saía em profundidade 0 depois de rodar o
  `finally`, violando o C6 do control IR (erro interno `E4002`). O lowering agora derrama o
  valor num `alloca` antes dos cleanups e recarrega depois; nenhum programa muda de saída, e
  a regressão está em `tests/cases/try_handler_value_return.lx`.
- **`std.json.pretty` falha rápido em valores profundos** ([#297](https://github.com/loxia-lang/loxia/issues/297)):
  a indentação de cada nível era montada antes da chamada recursiva, então um valor acima do
  contrato de profundidade de chamadas gastava tempo (e memória) antes de chegar ao
  `Stack overflow.`. A recursão agora vem primeiro e o erro `R1015` é imediato; a saída para
  valores normais não muda.
- **`run` não imprime warnings e o stderr bate com o interpretador**: o caminho AOT roda o
  resolver com `warn_unused=False` (antes o build check vazava `W1001` no stderr do `run`, e
  `--interpret` era silencioso — violação do I1). `build` continua reportando os avisos e
  `-Werror` vale para `check`/`build`, não muda a aceitação do `run`.
- **`$CC` passa a ser respeitado pelo backend**: antes o driver sempre escolhia
  `cc`/`clang`/`gcc`, embora a identidade do cache já considerasse `CC`; agora o compilador
  configurado é usado e um `CC` inválido vira `E4004` acionável, não erro interno.
- **Chave do cache cobre `CPATH`/`LIBRARY_PATH`**: eles mudam headers/bibliotecas que o `cc`
  enxerga (outra `libgc`, por exemplo) e podem mudar o binário; com um hit a toolchain não é
  consultada (o binário guardado é autossuficiente).
- **Ctrl-C sai 130 nos dois motores, sem traceback**: o interpretador imprimia
  `KeyboardInterrupt` do Python; o CLI agora trata a interrupção e o binário é encerrado com
  130, como o `--timeout` já fazia com 124.
- **Erro estático adiado em fronteira tipada vira panic site, não erro interno**: um valor
  `<error>` (ex.: variável indefinida) chegando a retorno/argumento/atribuição de tipo
  `String`/`Enum` estourava `E4002 internal lowering error` e o binário recusava um programa
  que o interpretador executa. Agora a coerção devolve um zero do tipo esperado no bloco
  inalcançável e o runtime produz o mesmo `Rxxxx`/exit 70 do tree-walk (regressão em
  `tests/test_backend.py`, quatro casos).

## [1.3.0] - 2026-11-27

Loxia 1.3.0 fecha o ciclo aberto depois da 1.2.0. O destaque de linguagem é o ponto de
entrada `fn main() -> Result[T, String]` ([ADR-0148](docs/adr/0148-ponto-de-entrada-main-result.md)),
que transforma o retorno em exit 0/70 nos dois motores. O runtime ganhou valores de função
com assinatura em runtime (`is`/`as fn(...)`), campos `Any` no backend, `break`/`continue`,
`match` com padrões literais, `Bytes` e o módulo nativo `regex`. O checker fechou as
violações de I1/I4 no acesso dinâmico a `Any`; o LSP ficou várias vezes mais rápido no
build frio do workspace e no recheck por edição. As entradas de **Mudado (quebra)** mudam
programas existentes — inclusive o formatter 2.0 e o AST JSON v2 — e a próxima major
continua sendo a 2.0.

- **LSP: análise do workspace sem checker e arquivo inválido não bloqueia**
  ([#249](https://github.com/loxia-lang/loxia/issues/249),
  [#250](https://github.com/loxia-lang/loxia/issues/250), emenda ao
  [ADR-0151](docs/adr/0151-cache-de-analise-por-arquivo-no-lsp.md)): o build frio do
  workspace deixou de rodar resolver/checker e `SymbolIndex` por arquivo (o caminho agora é
  loader-only, uma engine por build, declarações por varredura sintática e sem
  `Path.resolve()` por token). Build frio 2,45 s → **0,40 s** em 50 arquivos e 24,5 s →
  **3,75 s** em 500; rebuild 55/160 ms → **14/136 ms**; `bench/lsp.py`: `references_cold`
  2314 → **321 ms** e `references_after_change` 83 → **42,5 ms**. Um `.lx` que não parseia
  é pulado em vez de abortar references/rename do workspace inteiro (usos nele ficam de
  fora); erro de módulo também pula, mas não é memoizado (a causa pode estar fora do root).
### Adicionado
- **Ponto de entrada `main -> Result` e a borda de exit 70** ([ADR-0148](docs/adr/0148-ponto-de-entrada-main-result.md),
  [#142](https://github.com/loxia-lang/loxia/issues/142)): o `fn main` de topo do arquivo de
  entrada com retorno `Result[T, String]` (sem parâmetros nem genéricos; alias vale) roda uma
  vez **depois** dos statements de topo. `Ok(...)` sai 0 sem imprimir o payload; `Err(msg)`
  imprime `error[R1016]: <msg>` em stderr e sai 70, com os mesmos bytes no tree-walk e no
  binário. Só o retorno do `main` conta (um `Err` descartado continua valor comum); `try` não
  captura a borda e exceção que escapa mantém `R1010`/70. Módulos importados e o REPL nunca
  têm entry; `main` sem `Result` (ex.: `fn main() -> Nil` + `main()`) segue função comum.
  Assinatura quase-Result é `E3026` e declaração de topo com valor (função, classe ou enum)
  duplicada — `main` incluída — é `E3027` (exit 65). Casos
  `entry_main_{ok,err,order,try,alias,nil}.lx` (L6, três canais),
  `tests/cases/errors/entry_main_*.lx`, `duplicate_function.lx`,
  `duplicate_class_function.lx` e `tests/test_entry_point.py`.
- **Valores de função com assinatura em runtime** ([ADR-0147](docs/adr/0147-valores-de-funcao-assinatura-runtime.md)): `is fn(D) -> R`/`as fn(D) -> R` comparam a assinatura real do closure com a alvo (aridade, variádico, parâmetros/retorno) pela subtipagem do checker **e** por representação de máquina igual (ABI-compatible); `fn(Any) -> Int` não passa como `fn(Int) -> Int`, `fn(I) -> Int` passa como `fn(C) -> Int`. `if (x is fn(...))` estreita; falha em runtime é `R1011` nos dois motores; chamadas estáticas sem custo. Caso diferencial `fn_any.lx` (funções, lambdas, bound methods, defaults, containers, variádicos, tipos aninhados, enums, default de interface, classes/interfaces e opcionais) e testes unitários de cast estático incompatível, representação/ABI recursiva e REPL. Valores nativos, objetos de classe (#219) e funções genéricas ficam fora. `??` de função opcional presente funciona (#225); nil explícito em variável global de função opcional é o [#226](https://github.com/loxia-lang/loxia/issues/226).
- **Follow-up do converge**: default em chamada dinâmica deixa de gerar lixo (`fn(Int, Int = ...)` não passa como `fn(Int)`; `is` false/`as` `R1011`), a assinatura real do closure usa o `FnTy` do checker (containers/variádicos/aninhados/enums), a ABI de funções aninhadas é recursiva no tree-walk, enum em `FnTy` funciona no tree-walk e o REPL publica `function_types`. Casos `fn_defaults_cast.lx`, `fn_signature_cast.lx`, testes em `test_type_test.py`/`test_cli.py`/`test_checker.py` (lambda publica o `FnTy` nos caminhos `_lambda_type`/T4); `make check` e o ratchet de cobertura verdes.
- **Payload `Any` na stdlib** ([ADR-0145](docs/adr/0145-campo-any-slot-largo.md),
  [#215](https://github.com/loxia-lang/loxia/issues/215)): `std.jsonrpc.RpcFailure` guarda
  `data: Any` e `errorOf(message)` devolve a falha tipada; `failure(id, code, message, data = nil)`
  inclui `data` no envelope quando não é `nil`, preservando código/mensagem e a ordem de
  inserção. `errorOf` devolve `nil` para `error` ausente/malformado (e `data` ausente e
  `null` são indistinguíveis). `std.test.Expectation` deixou de ser genérico e guarda `Any`,
  então `expect(x)` aceita valor dinâmico e as mensagens usam `repr`. Casos diferenciais
  `std_jsonrpc_data.lx` e `std_test_any.lx` (`L6`).

### Mudado (quebra)
- **Objeto de classe deixa de ser valor de função** ([ADR-0150](docs/adr/0150-objeto-de-classe-nao-e-valor-de-funcao.md),
  [#219](https://github.com/loxia-lang/loxia/issues/219)): `ClassObjectTy` não é mais
  atribuível a `fn(...)` em nenhuma posição. `val f: fn(String) -> Animal = Animal`, um
  objeto de classe num `Map[String, fn(...)]` e um objeto de classe passado como argumento
  de tipo `fn(...)` viram erro de check com remediação — antes o binário lia o descritor
  como closure (segfault com `--check` limpo) e `f is fn(...)` respondia `false`. O que
  funciona continua: `val f = Animal; f(...)`, `Animal == Animal`, `print(Animal)` e a
  fábrica explícita `fn(args) -> Animal { return Animal(args) }`; identidade entre classes
  é `==`. `Type[C]`, `is`/`as fn` para objeto de classe e construção dinâmica ficam
  adiados com gatilho ([ADR-0107](docs/adr/0107-adiados-e-nao-objetivos.md)). O rebinding
  `Base = OtherBase as Any` continua, mas só a partir de um objeto de classe convertido
  explicitamente: um `Any` arbitrário num slot de classe vira erro de check
  ([#247](https://github.com/loxia-lang/loxia/issues/247)) — antes o binário guardava o
  payload (que não era descritor) e os motores divergiam. Casos
  `class_object_value.lx` (L6), `errors/class_object_to_fn.lx`,
  `errors/class_object_in_fn_map.lx`, `errors/class_object_from_any.lx` e
  `tests/test_checker.py`.
- **`fn main() -> Result[T, String]` vira o ponto de entrada** ([ADR-0148](docs/adr/0148-ponto-de-entrada-main-result.md)):
  antes era uma função comum; agora roda automaticamente depois dos statements de topo e o
  `Err` devolvido vira `error[R1016]` + exit 70. Um `main` quase-Result (parâmetros, genérico
  ou `E ≠ String`) passa a ser erro de check `E3026`; uma declaração de topo com valor
  (função, classe ou enum) duplicada — `main` incluída — passa a `E3027` (antes o tree-walk
  a executava e o `--emit` morria em `E4002`). Um programa que já tinha esse `main` e o chamava explicitamente passa a rodá-lo
  duas vezes; `fn main() -> Nil` e o idioma `main()` explícito **não** mudam.
- **`std.test` e `std.jsonrpc` deixam o genérico/`Map` cru**: `Expectation[T]` virou
  `Expectation` (campo `Any`) e `errorOf` passou de `Map[String, Any]?` para `RpcFailure?`.
  As chamadas `expect(x).toBe(y)` continuam iguais; quebra quem anotava `Expectation[Int]` ou
  consumia o `Map` cru de `errorOf`. `decode` continua `Ok` para resposta de erro válida.
- **Acesso dinâmico em `Any` exige estreitamento** ([ADR-0144](docs/adr/0144-any-dinamico-exige-estreitamento.md)): membro (`a.x`, `a.m()`), escrita (`a.x = v`), chamada (`a()`) e índice (`a[i]`) em um valor `Any` agora são erro `E3025`; estreite com `if (a is C)` ou `(a as C)`. Antes o checker aceitava e o binário divergia (`R1014`/`R1001`/`R1000`) ou morria em `E4002` — violação de I1/I4. O backend passa a desembrulhar o box no uso estreitado. Operações de valor (aritmética, comparação, igualdade, `is`/`as`, `print`/`str`, `??` e `and`/`or`) seguem dinâmicas. Breaking: programas check-limpos que acessavam `Any` assim passam a sair 65.
- **`loxia run` checa antes de executar** ([ADR-0142](docs/adr/0142-check-por-fases.md),
  fase 2): `run` agora checa os tipos no modo gradual e bloqueia erro de tipo (exit 65);
  anotação ausente é silenciosa (`Any`) e erro que o interpretador levantaria (ex.:
  `1 + true`) continua saindo 70. 22 casos golden e 26 da suíte oficial passam a erro de
  compilação. Não há escape: `--no-check` (run e test) foi removido e agora é erro de
  argumento. O REPL checa por snippet e só avisa. Breaking: programas que hoje executam
  podem ser recusados.
- **`for` C-style removido** ([ADR-0138](docs/adr/0138-remocao-for-c-style.md)): o
  `for (init; cond; incr)` foi removido; use `for x in 0..n`/`for x in range(a, b, passo)`
  ou `while`. O erro é dirigido (`C-style 'for' was removed; ...`) e o `for` continua
  existindo apenas para `for-in`. É uma mudança breaking: a próxima major é 2.0.
- **Formatter 2.0** ([ADR-0136](docs/adr/0136-formatter-2-doc-ir.md),
  [#109](https://github.com/loxia-lang/loxia/issues/109)): `loxia fmt` agora reflowa
  chamadas, coleções, params e cadeias binárias na largura de 100 colunas
  (`--max-width` 20..1000), decide linhas em branco e normaliza/alinhamento comentários
  trailing. Comentários continuam preservados (`#`, `///`,
  `/* */`), agora por nó e não por heurística de linha. É uma mudança de saída: o
  `chore/reformat` aplica o estilo ao repositório em PR separado.

- **AST JSON v2** ([ADR-0129](docs/adr/0129-oraculo-do-front-end.md),
  [#107](https://github.com/loxia-lang/loxia/issues/107)): o envelope agora separa
  `syntax` (statements, tokens e trivia) de `typed` (opcional, com `--typed`), tem
  `$defs` por kind e rejeita campos desconhecidos. `schema/ast-v1.json` foi removido;
  não há camada de compatibilidade.

- **`std.timex` em milissegundos** ([ADR-0122](docs/adr/0122-contrato-de-data-e-instante.md),
  [#78](https://github.com/loxia-lang/loxia/issues/78)): `iso`, `parts`, `parseIso` e `addDays`
  passam a receber/devolver ms, a mesma unidade de `time.now()`. A migração é `x * 1000`; não
  há aliases em segundos. A formatação continua truncando para o segundo (`iso`) ou expondo
  `.mmm` (`isoMillis`).

### Mudado
- **LSP: recheck por edição** ([ADR-0143](docs/adr/0143-lsp-didchange-coalescing-e-reuso.md),
  [#191](https://github.com/loxia-lang/loxia/issues/191)): `didChange` coalesce a rajada de
  teclas (uma análise por lote, publica só a última versão), reusa o parse dos módulos
  importados por conteúdo (LRU de 256 entradas/8 MiB; falha nunca é cacheada) e constrói o
  `SymbolIndex` só na primeira navegação. `didChange` 34,2 → 10,1 ms; rajada de 5 changes
  172,9 → 10,1 ms; arquivo de ~650 linhas 75,5 → 48,5 ms. O diagnóstico de documento
  assentado não muda (conteúdo nem ordem) e toda request enxerga o texto atual; o
  `textDocumentSync` continua full (`1`). Orçamento medido: `didChange` ≤12 ms no workspace
  do bench (~0,06 ms/linha); acima de ~1000 linhas fica para o parse incremental (#113).

- **LSP: cache de análise por arquivo e módulos fora do root**
  ([ADR-0151](docs/adr/0151-cache-de-analise-por-arquivo-no-lsp.md),
  [#195](https://github.com/loxia-lang/loxia/issues/195)): `references`/`rename` num
  símbolo de `std` ou de `[modules].paths` deixam de derrubar o servidor (`KeyError` →
  exit 1); as referências incluem módulos fora do root e o rename recusa editá-los
  (`prepareRename` devolve `null`). O fingerprint do workspace passa a cobrir módulos
  externos, `loxia.toml` e lock. A análise do workspace é cacheada em três camadas
  (workspace, arquivo e módulo compartilhado entre importadores) e editar um arquivo
  refaz só a análise dele: rebuild de ~50 arquivos 2,45 s → **55 ms** e de 500 arquivos
  24,5 s → **160 ms**, retendo 4,1 MB e 33,8 MB. O fixture do `bench/lsp.py` agora importa
  `std.lists` (references frio ~2,3 s) e reporta `references_std`, `workspace_scan` e
  `workspace_build`, com baseline regravado.

### Adicionado
- **`??` em união de interface/container com `Nil`** ([#221](https://github.com/loxia-lang/loxia/issues/221)):
  o checker usa o tipo comum entre o lado não-nulo e o direito (`I | Nil ?? C` → `I`), e o
  lowering preserva o tipo de interface no phi; antes o `--emit` recusava a união
  (`E4001`) e o uso direto `(y ?? C()).m()` perdia o despacho. Caso
  `tests/cases/interface_union_optional.lx` (L6, diferencial).
- **`is`/`as` para interface** ([ADR-0146](docs/adr/0146-is-as-interface.md), issue
  [#213](https://github.com/loxia-lang/loxia/issues/213)): um `Any` que guarda uma instância
  que implementa uma interface agora estreita para a interface (`if (x is I)`,
  `(x as I).m()`), inclusive método default, interface herdada, `List[I]`/`Map[K, I]` e
  interface importada de módulo. A checagem em runtime usa a
  tabela de interfaces do descritor de classe (a mesma do despacho), sem tag ou ABI nova;
  `as` de uma classe que não implementa `I` é erro de checker e `Any`/união são checados em
  runtime. Casos `tests/cases/any_interface.lx` (L6, diferencial),
  `errors/any_interface_cast.lx` e `errors/interface_cast_static.lx`.
- **Campo `Any` no backend** ([ADR-0145](docs/adr/0145-campo-any-slot-largo.md), issue [#196](https://github.com/loxia-lang/loxia/issues/196)): um campo `Any` (ou união de escalares) ocupa duas palavras inline (`{tag, payload}`) e aceita qualquer valor — incluindo containers, instância, enum e função — com `is`/`as`/`==`/`??`/`print`. O layout usa dois contadores (`index` do bitmap e `slot` absoluto em palavras), herança preserva o prefixo e classes sem `Any` mantêm o layout antigo. Acesso continua exigindo narrowing (`E3025`). Casos `tests/cases/any_field_*.lx` (L6, diferencial).
- **`break`/`continue`** ([ADR-0139](docs/adr/0139-break-continue.md)): `break` sai do laço
  mais interno e `continue` vai para a próxima iteração, em `while` e `for-in`, com
  `finally` executado antes do salto e sem atravessar função/lambda. `break`/`continue`
  fora de laço é `E2010`. As duas palavras passam a ser reservadas (orçamento de keywords
  27→29); código que as usava como identificador precisa renomear.
- **`match` com padrões literais** ([ADR-0140](docs/adr/0140-match-literais.md)): `match`
  aceita `Int` (inclusive negativo), `String`, `Bool` e `nil`, além de variantes de enum;
  fora de enum o `_` é obrigatório. `Float`, guards, `|`, ranges e match estrutural
  continuam fora. Sem keyword nova; o orçamento não muda.
- **`loxia_format` no MCP** ([#110](https://github.com/loxia-lang/loxia/issues/110)):
  tool read-only que aceita `source` ou `path` `.lx`, `max_width`, `check`, `diff` e
  `range`/`lines`; devolve o texto formatado + `TextEdit[]` exatos (aplicar os edits
  reproduz o texto), com range por linhas expandindo hunks. O envelope
  `fmt --check --edits=json` ganhou o campo `text`.
- **Bench do LSP** (`bench/lsp.py`, `make bench-lsp`): mede o servidor real sobre stdio —
  startup, didOpen, hover, definition, references, highlight, rename, completion,
  documentSymbol e didChange — com baseline em `bench/lsp_baseline.json`. Roda local, não
  no CI; a tolerância é 1,5×.
- **Navegação LSP por `NodeSpan`** ([#130](https://github.com/loxia-lang/loxia/issues/130)):
  `documentHighlight`, `references` e `rename` passam a usar o span exato de nome de
  declaração e de tipo **já resolvido** no mesmo arquivo (inclusive o `Foo` dentro de
  `List[Foo]`); o `semantic_*` continua valendo para cross-file. A resolução não muda:
  uma anotação de tipo declarada no próprio arquivo segue sem target de rename/references
  (#130 é autoridade de range, não novo rename). Os nomes de tipo são uma side table do
  parser (`Parser.type_spans` → `Loxia.last_type_spans` → `SourceIndex(extra_spans=...)`),
  então o AST e o JSON v2 não mudam. `bench/source_index.py` mede o índice no corpus e
  `tests/test_source_index_budget.py` guarda o inventário sem timing.
- **Formatter mais barato** ([#152](https://github.com/loxia-lang/loxia/issues/152)):
  o formatter deriva offsets de início com uma caminhada memoizada de primeiro token em
  vez de construir o `SourceIndex` completo; no corpus, `format_source` caiu de ~1,27 s
  para ~0,97 s e o pico de memória de ~3,7 MiB para ~3,1 MiB, sem mudar um byte da saída.
- **`fmt` com múltiplos alvos** ([#151](https://github.com/loxia-lang/loxia/issues/151)):
  `loxia fmt PATH...` aceita arquivos e diretórios recursivos (ordem determinística,
  diretórios ocultos/caches ignorados por padrão) e `--exclude GLOB` repetível para
  fixtures inválidas. Com vários alvos, um erro de sintaxe não escreve nenhum arquivo
  (exit 65, diagnóstico com o path), nenhum alvo é exit 2, path inexistente é 66 e
  `--json`/`--json-lines` agregam um único `start`/`summary`; `--edits=json` exige um
  único arquivo resolvido.
- **Edits estruturados do `fmt`** ([ADR-0136](docs/adr/0136-formatter-2-doc-ir.md),
  [#109](https://github.com/loxia-lang/loxia/issues/109)): `loxia fmt --diff` mostra um
  diff unificado sem escrever e `loxia fmt --check --edits=json` devolve `TextEdit[]` com
  intervalos exatos (line/column 1-based, offset 0-based em bytes UTF-8), prontos para
  aplicar sem reler o arquivo. O LSP `textDocument/formatting` passa a devolver hunks
  UTF-16 em vez do arquivo inteiro, e honra `loxia.formatter.maxWidth`
  (`initializationOptions`/`didChangeConfiguration`, 20..1000, default 100).

- **Trivia do front-end** ([ADR-0134](docs/adr/0134-trivia-side-table.md),
  [#108](https://github.com/loxia-lang/loxia/issues/108)): o scanner passa a gravar
  comentários e espaços numa side table sem alterar tokens/AST; `render` prova round-trip
  do texto normalizado e `TriviaTable` define attachment para o formatter/LSP.

- **`regex` nativo** ([ADR-0131](docs/adr/0131-regex-motor-rust-dois-modos.md),
  [#118](https://github.com/loxia-lang/loxia/issues/118)): módulo embutido `regex`
  (`import regex`) com motor Rust — linear por padrão (`compile`) e `Mode.Full`
  (`compileFull`, backrefs/lookaround com limite de backtracking). `Regex`, `Match`,
  `RegexError`, `tryCompile`/`tryCompileFull`, `find`/`findFrom`/`findAll`,
  `replace`/`replaceAll`/`split`, offsets em code points e substituição `$0`..`$9`/`$name`.
  Roda nos dois motores; exige o toolchain Rust (`E3022` sem `cargo`; `check` não
  exige). `tools/check_pr_title.lx` passa a ser o primeiro check de CI escrito em Loxia.

- **`loxia new --lib`**: scaffold de biblioteca com o módulo `<nome>.lx` na raiz (sem
  `src/main.lx`), `loxia.toml`, lock e `.gitignore`; `init --lib` funciona em diretório
  existente e não sobrescreve o módulo. Fecha a lacuna do
  [ADR-0124](docs/adr/0124-fmt-self-host-e-pacotes-por-repo.md).

- **Oráculo do front-end** ([ADR-0129](docs/adr/0129-oraculo-do-front-end.md)): `loxia ast
  --file-only` transforma um único arquivo, sem loader nem mangling; `--format=json`
  (obrigatoriamente com `--file-only`) emite o contrato v1 com tokens, spans half-open e
  campos de fonte. `tests/oracle/frontend.json` congela AST, bytes do formatter e
  diagnósticos do corpus; `make oracle`/`make oracle-update`.

- **`Bytes` (fase 79a)** ([ADR-0125](docs/adr/0125-bytes-tipo-binario.md),
  [#79](https://github.com/loxia-lang/loxia/issues/79)): tipo de valor imutável para dados
  binários, distinto de `String`; `len` em bytes, `b[i] -> Int`, igualdade estrutural,
  `str`/`repr` em `0x<hex>`, `is`/`as`, `Any`, `List` e `Bytes?`. Namespace `Bytes`
  (`empty`, `fromList`, `fromText`, `fromHex`, `fromBase64`) e métodos (`slice`, `concat`,
  `toList`, `toText`, `toHex`, `toBase64`), com `BytesError` global
  (`InvalidHex`/`InvalidBase64`/`InvalidUtf8`). Hex aceita ambas as
  caixas; base64 é canônico; `toText` é UTF-8 estrito. Backend com tag 13
  (`runtime/bytes.c`), boxe em `Any`/`List`, `Bytes?`, `is`/`as` e `for byte in b`
  produzindo `Int`. Referência de método permanece lacuna declarada no backend (PENDING).

- **`Bytes` (fase 79c)**: `std.bytes` (`Builder` incremental sobre `List[Int]`,
  `ChunkBuilder` para blocos, `compare` lexicográfico, encoders `u16be/le`, `u32be/le`,
  `u64be/le` e decoders `readU16/32/64be/le` com `Int?`), `fs.readBytes`/`File.readBytes`
  (binário cru, grupo `fs` 11) e `digest.sha256Bytes`/`std.hash.sha256Bytes` (32 bytes
  crus, grupo `digest` 2). O kernel fecha em **40** primitivas.

- **`std.timex` v2**: `date` com validação (`Result[(Int, Int, Int), TimeError]`),
  `isLeapYear`, `daysInMonth`, `weekday` (ISO 1..7), `dayOfYear`, `addMonths`/`addYears` com
  clamp de calendário, `diffDays` (dias civis), `isoMillis`, `isoDate`, `isoIn`/`partsIn`
  (offset explícito `-720..840`) e parse de `YYYY-MM-DD`, fração de 1–3 dígitos, offset
  `±HH:MM` e `t`/`z` minúsculos (RFC 3339). `TimeError.kind` ganha `invalidDate`.

### Corrigido
- **Função opcional global, sentinela de função nil e metadados de `??` no backend** ([#226](https://github.com/loxia-lang/loxia/issues/226), [#225](https://github.com/loxia-lang/loxia/issues/225)): ler uma função opcional global nil deixava de ser `nil` e virava `R1003 Undefined variable` (o guard de closure tratava o ponteiro nulo como slot indefinido); o guard agora só vale para slots obrigatórios. `??`, condicional e `and`/`or` passam a preservar `function`/`generic`/`generic_node` quando o ramo não-nulo é a mesma função, então defaults de parâmetro continuam funcionando nesse caminho. Chamada indireta que omite default com callees distintos é recusada com a lacuna declarada (não com erro interno `zip`/E4002). Um slot `fn` não-opcional sem inicializador passa a usar a sentinela `lox_uninitialized_function`: imprime/compara como `nil`, boxa como nil em `Any` e falha em chamada/`as` com `R1001`/`R1011` no site, igual ao tree-walk (antes o binário dava `R1003`/`R1000` e o `as` de função opcional nil errava o código e a coluna). Casos `tests/cases/fn_optional_global.lx`, `fn_uninitialized.lx`, `errors/fn_uninitialized_{call,cast}.lx`, `errors/fn_optional_cast_nil.lx`, `errors/optional_class_cast_nil.lx` e `errors/fn_defaults_optional_cast.lx` (L6, diferenciais), mais `test_i4_lacunas_declaradas`.
- **Nome concreto de instância guardada como interface** (achado no raio do [ADR-0080](docs/adr/0080-interfaces-nominais-implementacao.md)): `print`, `str` e interpolação de um valor de interface liam `? instance` no binário (o tipo estático de interface não carrega o nome da classe); agora o nome vem do descritor, então `Impl`/`Sub` batem com o tree-walk. Caso `tests/cases/interface_instance_print.lx` (L6, diferencial).
- **`loxia_explain` enxerga códigos novos sem reiniciar o servidor** ([#218](https://github.com/loxia-lang/loxia/issues/218)): o catálogo de diagnóstico agora é gerado no índice do pacote (`loxia/_spec/index.json`, campo `codes`) e resolvido a cada chamada, com o enum do processo como fallback. Antes, o enum importado no start do MCP ficava congelado e um código recém-adicionado respondia `unknown diagnostic code` até reiniciar. O índice também deixou de ser cacheado, então `loxia_version` reporta a versão de docs em disco; código realmente desconhecido passa a informar a versão do servidor e pedir restart.
- **Acesso a membro/índice em `Any` no backend** ([ADR-0144](docs/adr/0144-any-dinamico-exige-estreitamento.md)): `if (a is C) { a.m() }` e `a[i]` com `List`/`Map` deixam de divergir (o binário emitia `R1014`/`R1000`); `a.m()` sem estreitamento deixa de passar no check. Casos `tests/cases/any_narrowing.lx` e `tests/cases/errors/any_*.lx`.

- **`??`, `and` e `or` sobre `Any`** (achado no raio de explosão do
  [#196](https://github.com/loxia-lang/loxia/issues/196)): `a ?? 0` com `Any` nil devolvia o
  próprio `nil` no binário — o lowering tratava "não-opcional" como "nunca nil", mas o box de
  `Any` carrega a tag `NIL`. `a and b`/`a or b` com `Any` morriam em `E4002` (violação de I4).
  Agora `??` checa a tag e o curto-circuito encaixa o lado direito no box; casos
  `tests/cases/any_coalesce_nil.lx` e `tests/cases/any_logical.lx`.
- **Campo `Any`/união no backend** ([#196](https://github.com/loxia-lang/loxia/issues/196)):
  o layout do campo passa a vir da anotação, não do tipo do inicializador. `var x: Any = 1`
  deixava de ser `Any`: o campo virava um slot `Int`, o checker publicava `Any` e aceitava
  `c.x = "s"`, então o `--emit` morria em `E4002` (`Can't use STRING where INT is expected`).
  Com o [ADR-0145](docs/adr/0145-campo-any-slot-largo.md), o campo `Any` passou a ser
  suportado (ver **Adicionado**); o tree-walk e o binário agora imprimem o mesmo valor.
  Regressão em `tests/test_backend.py` (união) e casos `tests/cases/any_field_*.lx`.
- **Diagnóstico de tipo importado** ([#222](https://github.com/loxia-lang/loxia/issues/222)):
  mensagens de cast (`E3013`/`R1011`) e `display` de tipos mostram o nome local
  (`Named`) em vez do nome canônico do loader (`mod$lib$Named`). O tree-walk e o binário
  já concordavam; era só a mensagem. Teste em `tests/test_modules.py`.
- **Refino de campo após nativa pura**: `print`/`len`/`str`/`repr`/`chars`/`range` e métodos
  de `List`/`Map` não derrubam mais o narrowing de campo/índice. Antes, um `if (c.x is T)`
  seguido de `print(...)` fazia o uso seguinte de `c.x` cair em `E3025` sem motivo; chamadas
  de usuário e escritas continuam invalidando (som, sem análise de aliasing). Caso em
  `tests/cases/any_narrowing.lx` ([#216](https://github.com/loxia-lang/loxia/issues/216)
  cobre a precisão restante).
- **`match` com variável local/parâmetro**: o resolver abria escopo para todo braço, mas o
  interpretador só cria ambiente para braços de variante; um braço wildcard/literal que
  referenciasse um local caía com `KeyError` (violação de I1). O resolver agora espelha o
  interpretador (`tests/cases/match_arm_local.lx`).
- **`Any` e inferência em `match`**: `Expected T, found Any` agora sugere o `as` explícito;
  o tipo esperado é propagado aos braços de `match`, então `Result.Ok(1)` infere `E` no
  contexto (`tests/cases/result_match_inference.lx`). O construtor de enum em argumento de
  chamada também infere do parâmetro (`tests/cases/result_call_arg_inference.lx`).
- **Códigos de diagnóstico do checker** ([#111](https://github.com/loxia-lang/loxia/issues/111),
  [#100](https://github.com/loxia-lang/loxia/issues/100)): todo erro do checker passa a emitir
  um código estável; `E3000` deixa de ser fallback para argumento, propriedade, índice, match,
  destructuring e `raise`. `E3023`/`E3024` cobrem match não exaustivo e braço inalcançável;
  `E3002` passa a descrever aridade de chamada, destructuring e pattern. Um teste novo garante
  que o checker não volte a usar `E3000`.
- **`build_edits` em linhas repetidas** ([#158](https://github.com/loxia-lang/loxia/issues/158)):
  o diff por linhas deixou de ser quadrático em fontes com muitas blank lines; usa
  `SequenceMatcher(autojunk=True)` e refina blocos de tamanho igual até 2048 linhas.
  O padrão de 65 KB caiu de >75 s para ~4 ms (1 MB ~68 ms), com edits determinísticos e
  `apply_edits(source, edits) == formatted` coberto por teste.
- **Build sem cargo e erro rebaixável**: um erro que vira panic site (`print(1 + true)`,
  `print(f())` antes da declaração) bloqueava o `--emit` com exit 65 e **sem diagnóstico**
  quando o toolchain Rust não estava instalado; o gate do regex consultava `had_error`, que
  já estava verdadeiro pelo erro deferido. Agora o build só recusa sem cargo se houver uso
  real de `regex` (`E3022`); os demais casos compilam e o panic fica no ponto. Regressão em
  `tests/test_layers.py`.
- **`RegexError.offset`** ([#121](https://github.com/loxia-lang/loxia/issues/121)): o erro de
  sintaxe reporta o byte do primeiro erro nos dois modos (`"("` → `0`, `"a(b"` → `1`) em vez
  de `-1`, inclusive quando o `fancy-regex` compila um fragmento delegado. Padrão que estoura
  o limite por programa vira o kind estável `size`; erro de análise (recursão à esquerda,
  lookbehind não constante) vira `engine`, não `syntax`.
- **Memória do regex no modo Full** ([#122](https://github.com/loxia-lang/loxia/issues/122)):
  `compileFull` passa a explicitar os limites de sub-regex/cache e ganha um teto de instruções
  (`max_prog_size`), que rejeita a expansão de subrotinas recursivas e o cache estrito de
  lookbehind variável com o kind `size`. A decisão registrada é que a memória do motor Rust
  fica fora do heap Boehm: o limite é por programa, não um orçamento total.
- **`Bytes` é truthy no backend**: `if (b)`, `not b` e `and`/`or` sobre `Bytes` deixam de
  falhar no lowering; só `nil`/`false` são falsy, como no tree-walk.
- **Namespace nativo sombreado**: `val Bytes = ...`, `val fs = ...`, `val Int = ...` e
  equivalentes locais não são mais despachados como namespace global no backend.
- **Localização de panic de `Bytes`**: erros de `Bytes.fromList` apontam para o `(` da
  chamada (como o `NativeError` do tree-walk) e erros de método (`slice`, `concat`) usam o
  token do nome, em vez de linha/coluna 0.

### Corrigido
- **Precisão de escrita, `this.campo` e proveniência do refino** ([#216](https://github.com/loxia-lang/loxia/issues/216), emenda ao [ADR-0141](docs/adr/0141-soundness-de-fluxo-do-checker.md)): escrever num sub-caminho (`h.x.n = 5`) deixou de derrubar o refino de tipo do pai (`h.x: C`) — atribuir um campo não troca a classe do objeto — e escrever num caminho com outro campo no fim não derruba o refino (`p.outro`/`q.outro` × `p.nome`); o mesmo slot (campo ou índice literal) atingido por outra raiz e uma raiz que é objeto do caminho escrito (`val q = p.a` + `p.a.n = ...`) continuam caindo, por alias, e índice dinâmico cai inteiro. `this.campo` passou a estreitar como qualquer campo (com a invalidação conservadora em chamada). Quando um refino derrubado é usado, `E3025`/`E3007` agora citam quem o derrubou (chamada, escrita, atribuição, captura ou iteração), a linha e o tipo anterior, com a saída `is`/`as` ou local. De quebra, chamada de nativa pura em contexto esperado (`val n: Int = len(...)`) deixou de invalidar como chamada de usuário. Casos `tests/cases/narrowing_write_shape.lx` e `this_field_narrowing.lx` (L6, três canais) e `errors/any_narrowing_lost.lx`; escrita com `String?`/`Int?` como campo segue sem backend (`E4001`, lacuna declarada).
- **Leitura de índice depois de estreitar o mesmo caminho** ([#236](https://github.com/loxia-lang/loxia/issues/236)):
  `if (m["k"] is Int) { print(m["k"] as Int) }` era check-limpo mas o lowering recusava com
  `E4001: Map key/value type`/`List element type is not supported by the backend yet`,
  porque o caminho estreitado devolvia o tipo refinado sem publicar o receptor. O checker
  agora infere o objeto e o índice e publica `storage_types` do nó; `Map`, `List`, `Map`
  aninhado e tupla batem com o tree-walk. Caso `tests/cases/narrowed_index.lx` (`L6`).

## [1.2.0] - 2026-11-20

### Adicionado

- **Empacotamento MCP:** `server.json` para o MCP Registry (`io.github.loxia-lang/loxia`,
  pacote PyPI `loxia`, transporte stdio), `mcp-name` no README e instruções `uvx`/Inspector
  em [`docs/tech/mcp.md`](docs/tech/mcp.md). A 1.2.0 é a primeira versão de PyPI com o
  servidor MCP; a 1.1.0 foi publicada antes dele.

- **Localização de falha em exceções capturadas** ([ADR-0120](docs/adr/0120-localizacao-de-falha-em-excecoes.md),
  issue [#11](https://github.com/loxia-lang/loxia/issues/11)): `e.site` expõe
  `arquivo:linha:coluna` (relativo) da chamada que lançou a exceção, nos dois motores.
  `std.test` reporta a linha do `expect` no TAP (`# at ...`) e em `tests[].location` no
  JSON. Sem mudança de sintaxe.

- **Protocolo v2 do `loxia test`** ([ADR-0096](docs/adr/0096-testes-biblioteca-e-runner.md)):
  `std.test` emite eventos JSON com nonce (`start`/`result`/`discover`/`end`); o runner
  renderiza TAP/JSON e não confunde `print` do teste com resultado. `--require-tests`
  (exit 5) evita falso verde, `--capture` inclui o stdout da falha, e o relatório ganhou
  `command`, `success`, `exit_code`, `kind`, `location` e `output`
  ([`docs/tech/test-report.md`](docs/tech/test-report.md),
  [`schema/test-report-v1.json`](schema/test-report-v1.json)).

- **Matriz de cobertura por feature** ([ADR-0121](docs/adr/0121-matriz-de-cobertura-de-features.md)):
  `tests/features.toml` mapeia feature → goldens + nível diferencial, com snapshot
  congelado e página gerada em [`docs/tech/test-coverage.md`](docs/tech/test-coverage.md).

### Mudado

- `loxia test` exibe caminhos relativos ao CWD (não à raiz do pacote) e mata o process
  group no timeout. A suíte local ganhou `pytest-timeout`/`pytest-xdist`, o pytest foi
  para o pre-push e o teste de âncoras do site ignora `site/dist` defasado.
- **Performance e relatório do `loxia test`:** `--jobs` passa a default `min(4, CPUs)`,
  builds nativos rodam em paralelo, e o runner ganhou `--json-lines`, `--junit PATH` e
  escape de `#`/newline no TAP humano.

### Ferramentas

- **Piloto de `std.contracts`:** pós-condições de custo O(1) em `paths.normalize` e
  `convert.base64Encode`; `numeric.gcd`/`powMod` e `lists.sort` foram avaliados e
  revertidos por custo acima de 5% no interpretador. As propriedades continuam em
  `std_contracts_pilot.lx` nos dois motores. Entradas inválidas continuam `RuntimeError`.

- **CI macOS/Windows:** macOS roda a suíte não-backend como gate; Windows roda a mesma
  suíte em modo experimental (falhas de plataforma conhecidas). O backend nativo continua
  Linux-only.

- `loxia test --junit` emite JUnit XML com `time="0"`; `--json-lines` emite um evento por
  teste e um `summary` final.
- **`make coverage`**: medição de cobertura Python por branch, com `patch = ["subprocess"]`
  para incluir o CLI em subprocessos. Primeira medição local: 65%; guia em
  [`docs/tech/python-coverage.md`](docs/tech/python-coverage.md).
- **Ratchet de cobertura:** `coverage-baseline.toml` fixa pisos por módulo crítico,
  `make coverage-ratchet` falha abaixo deles (job "Coverage ratchet" no CI) e
  `make coverage-update` só sobe os pisos.
- **Ratchet expandido:** loader, primitivas de host, `source_index` e mais objetos de valor
  entraram no `coverage-baseline.toml`.
- **Fuzz do runner:** property tests para TAP, protocolo v2, JSON/JSONL e JUnit. O fuzz
  revelou que `--json-lines` com U+0085 quebrava o record em duas linhas; a saída agora usa
  escapes ASCII.
- **`loxia test --changed[=REF]`:** seleciona testes pelo grafo de imports desde `REF`
  (default `HEAD`), incluindo worktree e untracked; mudanças não-Lox/deletadas rodam tudo.
- **`loxia test --shard=INDEX/TOTAL`:** particiona a lista final de arquivos para CI.
- **Ratchet do backend Python:** `coverage-baseline-backend.toml` cobre o lowering; o job
  "Native backend" roda `make coverage-ratchet-backend` (exige libgc/llvmlite).
- **TIPOS.md atualizado:** remove as lacunas de L5/L6/T7 já fechadas e deixa só generics
  além do MVP, gaps de checker e L7. Issue #11 fechada.
- **CI de coverage:** a medição virou parte do job Unit 3.13 (com `-n 4`), removendo o job
  separado que duplicava a suíte.
- **Cache de binário nativo:** `loxia test --native` reusa executáveis por hash de conteúdo
  (projeto, implementação, compilador e flags); `--no-cache` desliga. O cache do runtime
  continua separado.
- Triagem de frescor de 2026-11-20 registrada em [`docs/log.md`](docs/log.md); o teste de
  âncoras do site ignora `site/dist` defasado.

- **`fs.open` com handles e erro de host em `Result`** ([ADR-0119](docs/adr/0119-fs-open-handles-e-erro-de-host.md),
  issue [#16](https://github.com/loxia-lang/loxia/issues/16)): `fs.open/read/write/close`
  no kernel (4 primitivas), `std.fs.File` + `withOpen[T]` com `FileError.kind` estável,
  modos `r`/`w`/`a`, leitura em fronteira UTF-8 e `close` idempotente. `appendText` deixa
  de reler o arquivo. **Breaking:** `readText`/`readLines`/`writeText`/`appendText`/
  `listDir` agora devolvem `Result[T, FileError]` (sem bump de major; não há consumidor
  externo). `seek`/`tell`/`+modos`/binário ficam adiados com gatilhos.

- **`std.proc` em `Result`** ([ADR-0119](docs/adr/0119-fs-open-handles-e-erro-de-host.md)):
  `spawn`/`run`/`Stream.read`/`Stream.write`/`close` e `Process.wait`/`close` devolvem
  `Result[T, ProcError]` (`spawnFailed`, `pipeClosed`, `closed`, `timeout`, `io`); timeout
  deixa de ser `nil` e `close` fica idempotente. **Breaking:** chamadas antigas precisam
  de `match`/`std.results`.

- **`csv.parseResult` e `timex.parseIsoResult`** ([ADR-0119](docs/adr/0119-fs-open-handles-e-erro-de-host.md)):
  erros de parse ganham `CsvError`/`TimeError` com `kind` estável; `parse`/`parseIso`
  continuam devolvendo `T?` como atalho legado.

- **LSP: navegação, robustez e hierarquia de tipos** ([ADR-0090](docs/adr/0090-lsp-escopo-e-hospedagem.md),
  [ADR-0114](docs/adr/0114-ast-recuperada-para-tooling.md); issue
  [#46](https://github.com/loxia-lang/loxia/issues/46)): `textDocument/references` e
  `documentHighlight` reusam as referências do resolver e o índice do rename;
  `typeDefinition`/`implementation` e `typeHierarchy/*` cobrem classes e interfaces;
  W1001/W1002 ganham `DiagnosticTag.Unnecessary`; `source.fixAll.loxia` aplica os fixes
  `safe`; a AST recuperada do parser mantém hover/definition no prefixo de um arquivo com
  erro de sintaxe; buffers não salvos alimentam o loader (importadores rechecados);
  `workspace/willRenameFiles` reescreve imports; e o `diagnosticProvider` anunciado sem
  handler de pull foi removido, com teste de drift capability↔handler. Testes em
  `tests/test_lsp_navigation.py`.

- **Protocolo stdio em Lox puro** ([ADR-0113](docs/adr/0113-protocolo-stdio-jsonrpc-framing-documents.md)):
  `std.jsonrpc` valida e constrói envelopes JSON-RPC 2.0; `std.framing` lê e escreve
  `Content-Length` sobre um reader injetado, contando bytes UTF-8 e com caps de 8 KiB/16 MiB;
  `std.documents` guarda documentos full sync com URI opaca e versão crescente. `std.json`
  ganhou `parseResult`/`JsonResult` (separa `null` de JSON malformado) e o harness
  `tests/test_protocol_lox.py` fala o protocolo com stdin binário real; os três módulos
  entram no diferencial (t3).

- **Servidor MCP** ([ADR-0112](docs/adr/0112-mcp-servidor-stdio.md)): `loxia mcp` e
  `loxia-mcp` falam MCP 2026-07-28 modern-only em stdio, sem dependência; tools
  `loxia_check`, `loxia_run`, `loxia_ast`, `loxia_spec`, `loxia_explain` e
  `loxia_version`, com paridade CLI×MCP. `loxia run --sandbox` nega fs/process e o
  servidor aplica timeout, process group e limites de processo; testes em
  `tests/test_mcp.py` e `tests/test_cli.py`.

- **Índice determinístico da documentação** ([ADR-0111](docs/adr/0111-indice-de-documentacao.md)):
  `make docs-index` gera `loxia/_spec/index.json` (spec + stdlib, 33 páginas/542 seções) e
  `site/public/llms.txt`; IDs, âncoras e URLs são os mesmos do Starlight, os links viram
  URLs canônicas e não há timestamp/caminho absoluto. O índice viaja no wheel, é validado
  por `loxia/docs_index.py` (`section`/`find_page`/`search`) e tem gate de sincronia em
  `tests/test_docs_index.py`; o site compartilha `tools/docs_common.py` com o gerador.

- **LSP: completion herdada, signature importado e inlay hints** (ADR-0090): completion
  inclui campos/métodos de superclasse e de interfaces implementadas; `signatureHelp`
  resolve funções, métodos e construtores importados/herdados sem vazar nomes mangled;
  `textDocument/inlayHint` mostra o tipo inferido de `val`/`var`/campos sem anotação e de
  variáveis de `for`. Duas settings novas (`loxia.inlayHints.enabled` e
  `loxia.completion.inheritedMembers`, default `true`) são negociadas por
  `initializationOptions`/`workspace/didChangeConfiguration`, e o cliente VS Code ganhou
  o provider de inlay hints. O ADR-0090 prometia um teste de paridade que não existia:
  `publishDiagnostics` agora é comparado com `check --error-format=json` em
  `tests/test_lsp.py`.

- **LSP: rename cross-file semântico** (ADR-0090): a AST resolvida pelo `ModuleLoader`
  identifica a declaração top-level e só os usos que pertencem a ela; um `foo` local em
  outro arquivo não é tocado. Imports, aliases e `mod.nome` são editados com precisão;
  colisão de nome ou parse error recusa o rename inteiro. `ClassTy` ganhou um `token`
  opcional de parser (`compare=False`) para atualizar anotações de tipo sem mudar
  igualdade/hash. Cobertura nova em `tests/test_lsp.py` (homônimo, alias, namespace,
  tipo e colisão) e em `tests/test_parser.py` (token sem regressão de igualdade).

- **Contratos como biblioteca** ([ADR-0108](docs/adr/0108-contratos-como-biblioteca.md)):
  `std.contracts` traz `ContractError` (distinto de `RuntimeError`), `require`/`ensure`/
  `checkInvariant`, `check`/`checkMethod` e as variantes `checkVoid`/`checkMethodVoid`;
  `old` é um local capturado e `result` é o parâmetro de `post`. O mesmo predicado serve
  de contrato de runtime e oráculo de property tests; a sintaxe de
  `requires`/`ensures`/`invariant` continua adiada com gatilhos.

### Mudado

- **CLI: help per command and split modules** ([ADR-0110](docs/adr/0110-help-do-cli-e-modulos.md)):
  `loxia --help` lists the commands and global options; each subcommand documents only
  its own flags, grouped, with examples. The compatibility mode (`loxia [flag]
  file.lx`) keeps parsing the legacy flags and is summarized in the epilog.
  `loxia/cli.py` was split into `cli_args.py`, `cli_commands.py` and `engine.py`;
  `Loxia` exposes `use_file`/`sources`/`flush` and the dead `run_file` is gone.

- **Editor: cliente VS Code em repo próprio e grammar como asset** (ADR-0109): o cliente
  saiu de `editors/vscode/` para `loxia-lang/loxia-vscode` (TypeScript + esbuild, testes
  unitários e smoke de integração, CI, VSIX, Marketplace/Open VSX). A grammar gerada
  passou para `editors/grammar/` (`loxia.tmLanguage.json`, `loxia.mjs`, `loxia.ts`) e o
  release do main anexa os três arquivos + `SHA256SUMS`; o repo novo pina a release em
  `grammar.lock.json` (versão + SHA-256) e sincroniza por `npm run grammar:sync`, sem
  submódulo e sem cópia manual. O servidor LSP continua no main (ADR-0090). O cliente
  ganhou play button interpretado/compilado, settings por feature, autodetecção do CLI e
  testes; `editors/README.md` foi reescrito para o contrato de asset.
- **`make grammar-assets`**: `editors/build_grammar.py --assets DIR` grava os três
  artefatos e `SHA256SUMS` para o release; `--check` continua sendo o gate de drift.

### Corrigido

- **`std.timex.parseIso` rejeita sinais em campos ISO**: `_digits` agora valida
  dígitos ASCII de largura fixa em vez de delegar ao `Int.parse` (que aceita `+`/`-`);
  `+123-01-01` e `2024-01-01T-1:00:00Z` voltam a ser `nil`.
- **`std.fs` rejeita caminhos com NUL nos dois motores**: as primitivas de mutação,
  `fs.open`, `fs.exists` e `fs.listDir` não derrubam mais o Python com `ValueError`;
  o C também não trunca silenciosamente o caminho. O `kind` é `io`.
- **`std.fs.rename` mantém o mesmo `kind` no tree-walk e no binário** para
  `ENOTEMPTY`/`EEXIST` (`notEmpty`/`alreadyExists`).

- **Backend: `super` em lambdas/funções locais e bindings de `match` capturados**
  (ADR-0022): o passe de captura agora marca o receptor de `super` e declara os bindings
  de pattern; funções internas herdam a classe léxica e o binding vira célula. Antes o
  `--check` passava e o lowering nativo falhava com `E4002` (`super_in_closure.lx`,
  `match_capture.lx`).
- **fs: `read(n)` respeita o teto de bytes e mantém UTF-8 pendente**: o tree-walk
  devolvia até 4 bytes extras por chamada e descartava `pending`; agora espelha o runtime
  C, e `tests/test_fs_runtime.py` cobre `é` com `read(1)`/`read(2)`.
- **fs/proc: handles não sobrevivem a uma execução**: `Interpreter.interpret` fecha as
  tabelas no `finally`; `FileTable.close_all` existia sem chamador e handles antigos
  continuavam legíveis na execução seguinte.
- **`loxia test --changed` com `loxia.toml`**: a seleção passa a resolver imports na raiz
  do manifest e em `modules.paths`, não no diretório do teste.
- **Cache nativo do `loxia test`**: a chave inclui dependências `path`/cache git e
  manifestos/locks, evitando falso verde depois de mudar uma dependência externa.
- **`std.framing.readFrame`**: um reader que devolve `""` (sequência UTF-8 pendente)
  agora falha com `truncated` em vez de girar para sempre.

- **Backend: payload `Nil` no `match` de `Result`** ([ADR-0113](docs/adr/0113-protocolo-stdio-jsonrpc-framing-documents.md)):
  `Result[Nil, E]` passava no `--check` e o lowering nativo falhava com `E4002` ao ligar o
  payload `nil` do braço. O braço agora usa um slot dummy e carrega `Value(NIL)`; regressão
  em `tests/cases/result_nil.lx` (l6).
- **Backend: `this` lexical em lambdas e funções locais** (ADR-0022): o receptor agora é
  capturado em célula quando uma função interna o usa, cobrindo lambda direto, closure
  retornada e função local (`tests/cases/this_in_lambda.lx`). Antes o `--check` passava e
  o lowering nativo falhava com `E4002`.
- **Backend: `Nil` em parâmetro de tipo de função e em local**: `Nil` ganhou um slot
  `i32` sem payload, permitindo `check[T]` com `T = Nil` e `val x = nil`
  (`tests/cases/nil_value.lx`); parâmetro nomeado `Nil` continua recusado pelo checker.
- **Backend: captura de locais dentro de `try`/`raise`**: o passe de captura percorre
  corpo, handlers e `finally`, então closures dentro de `try` enxergam os locais
  capturados no binário nativo (`tests/cases/std_contracts.lx`).

## [1.1.0] — 2026-11-17

### Adicionado

- **Fuzzing do front-end** (TODO §7/§14.0): `hypothesis` como dependência de dev e
  `tests/test_fuzz.py` com propriedades determinísticas — texto arbitrário e sopa de tokens
  nunca derrubam scanner/parser, posições ficam dentro da fonte e duas execuções produzem
  os mesmos bytes; `make fuzz` roda a suíte. O CI padrão já executa os exemplos fixos.
- **Orçamento de monomorfização (M8)** ([ADR-0063](docs/adr/0063-orcamento-monomorfizacao.md)):
  teto determinístico de 256 funções especializadas, 256 layouts de classe, profundidade 8
  e nome mangled de 1024 bytes, com `E4003`/exit 65 e sem artefato parcial. `make monomorph`
  mede o corpus (máx. 15 funções/4 classes) e o sintético (256 = 1,2 MiB/~0,33 s); o teto
  fica ~17x acima do corpus.

- **Scaffolding `loxia new`/`init`** ([ADR-0106](docs/adr/0106-scaffolding-new-init.md)):
  cria o projeto mínimo e determinístico (`loxia.toml`, `.gitignore`, `src/main.lx` e um
  `loxia.lock` vazio), com `git init` por padrão (`--no-git` desliga, nunca repo aninhado),
  nome normalizado/`--name`, `--json` e erro `C0003` para alvo/estado inválido.

- **Dependências `git`** (fase 2 do §14.7, [ADR-0105](docs/adr/0105-dependencias-git.md)):
  `acme = { git = "...", rev = "..." }` com commit completo ou tag (branch nunca), lock com
  `commit` resolvido (tag móvel não muda o build) e `version` obrigatória no manifest da
  dependência. Mirror bare + checkout limpo (`git archive`, sem `.git`/hooks/submódulos) em
  `.loxia/cache`, `loxia fetch`/`--offline` e `run`/`check`/`build` sem rede; URL e `rev`
  validados (`ext::` e `-x` recusados) e `examples/monorepo/` compila nos dois motores.

- **Lock de dependências (`loxia.lock`) e modo `--frozen`** (fase 1 do §14.7,
  [ADR-0104](docs/adr/0104-lock-e-frozen.md)): `loxia lock` grava o lock canônico (nome,
  `path` relativo, `[package].version` `X.Y.Z` e `sha256` da árvore `.lx`), `lock --check`
  detecta drift (exit 1), `fetch` verifica a árvore e `--frozen` resolve só pelo lock
  (`C0002`, exit 65) em `run`/`check`/`build`/`ast`/`test`. `--offline` proíbe rede,
  `--cache-dir` seleciona o cache (default `.loxia/cache/`) e `loxia test` repassa as
  flags aos subprocessos. `run`/`check`/`build` nunca acessam a rede.

- **`loxia repl` e distribuição verificada** (Fase 0 do §14.7 e item 1 do §14.4):
  o REPL ganhou subcomando próprio (`loxia repl`, com `--debug`, `--module-path` e
  `--json-lines`), e o banner/prompt só aparecem em TTY — pipe e agente recebem apenas a
  saída do programa. `pytest -m install` passa a policiar o layout do artefato (sdist com
  `std/` na raiz, wheel com `loxia_core/std/`, nunca os dois) e o CI roda o teste no job do
  wheel. README documenta o comando instalado (`pip install loxia`/`uv tool install loxia`)
  a partir da 1.1.0.

- **Documentação como site** ([ADR-0103](docs/adr/0103-site-de-documentacao-e-versionamento.md)):
  Astro Starlight em `site/` construído a partir de `docs/` (`tools/docs_site.py`), com
  inglês na raiz, pt-BR em `/pt/`, referência 1.1 em inglês, arquivo congelado da 1.0 e
  deploy no GitHub Pages em <https://loxia-lang.github.io/loxia/>. Inclui
  home/why/learn/cookbook, checagem de links do HTML, `translated_from` e job `site` no CI.
- **`std.property.listOf[T]`** ([ADR-0098](docs/adr/0098-property-based-testing.md)):
  gerador genérico de lista; `listOfInt`/`listOfString` ficam como aliases. O lowering
  agora propaga o `type_subst` do corpo genérico para lambdas aninhadas, fechando o
  `E4001` de `Gen[List[T]]` (`Unbound type parameter 'T'`). Golden `std_property` e
  diferencial nos dois motores.
- **E3004 — fix de anotação ausente**: parâmetro com default literal e `return` com
  literais iguais ganham fix com o tipo exato; `safe` em função local/lambda e `unsafe`
  em API pública. Sem tipo exato (parâmetro sem default, campo sem inicializador,
  `return` não literal ou tipos discordantes) não há fix. `loxia fix` aplica só os
  locais; `docs/tech/fixes.md` atualizado.
- **Módulos e dependências `path`** ([ADR-0100](docs/adr/0100-dependencias-path.md)):
  `loxia.toml` descoberto no ancestral mais próximo, `[dependencies] nome = { path = ... }`
  resolvido pelo nome do pacote, `[modules].paths` para raízes soltas e `--module-path`
  repetível. Dependência importa o próprio pacote (`acme.foo`) e não vê o projeto;
  ambiguidade e raiz inexistente viram erro com caminho relativo. `..` continua proibido
  no `import`; tree-walk e backend usam a mesma resolução.
- **Notes de proveniência** ([ADR-0099](docs/adr/0099-notas-de-proveniencia.md)):
  erros de tipo cujo valor é `Variable`/`Get`/`Index`/`Call` ganham
  `note: the value comes from \`expr\` (line N)`, com o texto vindo do `SourceIndex`
  (agora no core) e do `SourceMap` (módulos incluídos). Literais e expressões compostas
  não ganham nota; `json` expõe `notes[]` e `--error-format=short` continua uma linha.
- **Completion do LSP**: AST original em vez da reescrita — locais/parâmetros do escopo,
  imports (`import`/`from`), membros de módulos std/usuários, `this`/`super`, variantes
  de enum, membros nativos (`Int.`/`math.`) e métodos de lista/mapa; sem nomes mangled.
- **Tooling de editor**: formatter com `fn` canônico em método e trailing comma
  multiline (parser aceita; golden `trailing_comma`); `workspace/symbol` no LSP; cliente
  VS Code sem dependências em `editors/vscode/` (diagnostics, hover, definition,
  completion, signature, formatação, code actions, rename e símbolos).
- **Fixes restantes**: E2001 (rename do binding duplicado + usos), E3016/E3018
  (default primitivo/opcional), E3002 (remoção de argumentos extras) e E3015
  (rename de método), todos `unsafe`.
- **Spans de expressão**: `loxia_core/frontend/source_index.py` (offset → menor
  expressão) e rename cross-file conservador no LSP para declarações top-level.
- **LSP rename**: `textDocument/prepareRename` e `textDocument/rename` para variáveis
  locais/parâmetros (mesmo arquivo, via `SymbolIndex.references`); cross-file/globais
  continuam fora.
- **W1002/E2002/E2009** ([ADR-0093](docs/adr/0093-cli-agent-friendly-e-reparo.md)):
  import não usado (`safe`, remove a linha; pureza estrutural de módulo), `val`→`var`
  local (E2002) e campo (E2009), ambos `unsafe`.
- **Fixes + `loxia fix` + `codeAction`** ([ADR-0093](docs/adr/0093-cli-agent-friendly-e-reparo.md)):
  W1001 (`safe`, renomeia para `_unused_N`) e E3003 (`unsafe`, did-you-mean); o LSP
  publica `data.fixes` e responde `textDocument/codeAction`; `loxia fix` aplica só
  `safe`, com dry-run/`--apply` e reparse/check a cada rodada.
- **Property-based testing** ([ADR-0098](docs/adr/0098-property-based-testing.md)):
  `std.property` com `Gen[T]`, `forAll`, geradores, shrinking e seed determinística.
- **Stdlib T3**: `std.rand` (xorshift64* com semente, `int`/`float`/`bool`/`shuffle`),
  `std.log` (níveis em stderr, sem timestamp), `std.hash` (FNV-1a 32/64 e djb2 sobre
  bytes UTF-8), `std.collections` (Stack/Queue/Deque/PriorityQueue) e `std.timex`
  (datas UTC: `iso`, `parseIso`, `daysFromCivil`, `civilFromDays`, `addDays`, `parts`).
- **Ranges inclusivos `..=`** ([ADR-0097](docs/adr/0097-ranges-inclusivos.md)):
  `a..=b` inclui o fim, com a mesma precedência de `..`, sem passo; `Range` compara e
  imprime `inclusive`, e `INT_MAX..=INT_MAX` roda uma vez sem wrap.
- **`std.iter`**: `enumerate`, `zip`, `sum`/`sumFloat`, `contains`, `any`, `all`,
  `find` e o enum `Step[T]` para iterar elementos `nil` via `next() -> Step[T]?`.
- **Backend**: método que retorna a própria classe (padrão `iter() -> Self`) e cadeia
  de métodos não avaliam o receptor duas vezes; `print("DEBUG match")` removido do
  lowering de enums.
- **Hooks e isolamento por teste** ([ADR-0096](docs/adr/0096-testes-biblioteca-e-runner.md)):
  `std.test` ganhou `beforeEach`/`afterEach` escopados ao `describe` (ordem externa→interna
  e inversa no `after`, mesmo em falha) e `--list` (só nomes); o runner ganhou
  `--isolate=test`, que descobre nomes com `--list` e roda um subprocesso por teste
  (`--only`), com `--jobs` processos em paralelo e timeout por teste.
- **R3 e R4 corrigidos**: a variável do `for-in` preserva a assinatura de função
  (closure em lista chamável no binário) e `except` de classe de módulo compara o
  ponteiro do descritor, casando nos dois motores; golden `closure_in_list.lx` (`l4`)
  e regressão em `tests/test_module_exceptions.py`.
- **Testes** ([ADR-0096](docs/adr/0096-testes-biblioteca-e-runner.md)): `std.test`
  (`Suite` com `describe`/`it`/`skip`/`report`/`done`, matchers híbridos, `Recorder`,
  TAP determinístico) e `loxia test` (descoberta de `tests/**/*_test.lx`, um subprocesso
  por arquivo, `--filter`/`--only`/`--jobs`/`--timeout`/`--json`/`--native`/`--fail-fast`).
  Sem reflection/registry (`R3`); `R4` registrado para exceção de classe de módulo.
- **Processos, streams e `poll`** ([ADR-0095](docs/adr/0095-processos-streams-poll.md)):
  kernel `process.*` (`spawn` sem shell, `stdin`/`stdout`/`stderr`, `read`/`write` em
  pipes com fronteira de UTF-8, `wait`/`kill`/`close` e `poll`) e `std.proc`
  (`Stream`, `Process`, `Output`, `spawn`, `run` com drenagem concorrente e timeout).
  POSIX e ambiente; kernel 19 → 29. `std.utf8` (`byteLen`, `utf16Len`, `utf16Column`)
  fecha as duas unidades de posição que um protocolo precisa.
- **Runtime C em unidades + ABI gerada** ([ADR-0071](docs/adr/0071-primitivas-de-runtime.md)):
  `runtime/runtime.c` virou `core`, `objects`, `strings`, `containers`, `numeric` e
  `kernel` com um header comum (`lox_runtime.h`); o driver compila cada unidade e
  cacheia os `.o` por chave de todas as fontes/headers. Nenhum byte gerado muda.
  `runtime/kernel_gen.h` é gerado de `primitives.py` (`make primitives`) e incluído pelo
  `kernel.c`: a assinatura C de uma primitiva não diverge mais da tabela em silêncio.
- **Kernel de stdio por bytes** ([ADR-0094](docs/adr/0094-kernel-io-flush-e-read-utf8.md)):
  `io.flush()` (força stdout/stderr) e `io.readUtf8(n)` lê exatamente `n` bytes de stdin em
  UTF-8 estrito (`""` para `n == 0`, `nil` só no EOF imediato, `RuntimeError` com a posição
  da chamada para `n < 0`, EOF no meio ou bytes inválidos). Kernel vai de 17 para 19
  primitivas. A tabela ganhou `site`: primitivas falíveis recebem `(line, column)` no
  símbolo C, então o panic do binário aponta a chamada. Habilita framing de protocolo por
  stdio (LSP/JSONL/MCP) em Loxia.

- **Modelo de fix estruturado** ([ADR-0093](docs/adr/0093-cli-agent-friendly-e-reparo.md)):
  `Fix`/`Edit`/`Applicability` no `Diagnostic`, com `fixes[]` no envelope JSON
  (`safe`/`unsafe`, `span` + `new_text`). **Nenhum produtor emite fixes ainda**; a análise
  de quem pode produzir e com qual confiabilidade está em
  [`docs/tech/fixes.md`](docs/tech/fixes.md).
- **Docs da stdlib e builtins** ([ADR-0091](docs/adr/0091-doc-comments-e-geracao-de-docs.md)):
  doc comments `///` em toda a API pública de `std/*.lx`, registry de builtins em
  `loxia/builtins_docs.py` e `docs/stdlib/` gerado (índice, 15 módulos e builtins) por
  `docs/_hooks/stdlib.py`; `make stdlib-docs`/`docs-sync` e teste de cobertura.
- **LSP-0** ([ADR-0090](docs/adr/0090-lsp-escopo-e-hospedagem.md)): `loxia lsp` em Python,
  JSON-RPC sobre stdio sem dependências, `initialize`/`shutdown`/`exit`, full sync
  `didOpen`/`didChange`/`didClose`, `publishDiagnostics` com code/severity/range/
  relatedInformation/help/trace e `documentSymbol` (classes, métodos, campos, enums,
  variantes, interfaces, funções e variáveis). **LSP-1 básico**: `SymbolIndex` +
  `Resolver.references` para `hover` (assinatura/tipo/doc) e `textDocument/definition`
  de variáveis, funções, classes, campos/métodos e variantes. **LSP-2 parcial**:
  completion (global e por membro), signatureHelp, documentFormatting (via `loxia fmt`)
  e semanticTokens/full. Code actions/fixes, rename e spans formais ficam pendentes.
- **Estilo e formatter mínimo** ([ADR-0092](docs/adr/0092-estilo-e-formatter.md)):
  `docs/guia-estilo.md` normativo e `loxia fmt` Python (indentação de bloco, `;` de fim de
  linha, newline final, preservação de strings/comentários), com `fmt --check` (exit 1 se
  mudaria) e `fmt --stdin`. `fn` em método, trailing comma, reflow e dogfood Lox ficam
  pendentes.
- **Doc comments `///` e `loxia doc`** ([ADR-0091](docs/adr/0091-doc-comments-e-geracao-de-docs.md)):
  doc Markdown anexada a funções/métodos, classes, interfaces, enums/variantes, campos,
  type alias e `val`/`var`; `loxia doc arquivo [--json]` gera a referência sem executar o
  programa. A grammar TextMate ganhou o scope de doc; a spec léxica documenta o vínculo
  (linha em branco quebra). Docs obrigatórias da stdlib/builtins e geração do site ficam
  pendentes.
- **CLI agent-friendly (core)** ([ADR-0093](docs/adr/0093-cli-agent-friendly-e-reparo.md)):
  subcomandos `run`/`check`/`build`/`ast`/`explain`/`capabilities` (flags antigas
  preservadas), `--json`/`--json-lines` (`start`/`diagnostic`/`summary`), `--stdin` +
  `--file-name`, `--timeout` em `run`/`check` (exit `124` + `C0001`), `--watch` restrito a
  `check` e `-Werror`/`W1001` (local não lido) em `check`/`build`, nunca em `run`.
  `capabilities --json` publica versão, comandos, códigos e limites; `explain <code>`
  consulta o catálogo. `fixes[]`/`loxia fix`, `W1002`, `fmt`, `doc` e `lsp` ficam pendentes.
- **Diagnósticos com labels e sugestão**: `E2001`/`E2002` apontam a declaração anterior
  (`- first declared here`) e `E3003` ganha `help: did you mean '…'?` com candidatos
  visíveis ordenados. `human` renderiza o segundo trecho, `note:` e `help:`; `short`
  continua uma linha; JSON já expunha os campos.
- **Diagnósticos: fonte do módulo e stack trace de runtime** ([ADR-0089](docs/adr/0089-stack-trace-de-runtime.md)):
  erro de compilação e de runtime em módulo aponta o arquivo do módulo (`Token.file`), e
  todo erro de runtime não capturado imprime frames default-on no formato
  `  at <nome> (<arquivo>:<linha>:<col>)`, com os 5 frames mais internos + 5 mais externos
  e elisão acima de 10. O binário reproduz o mesmo stderr (I1). `R1015` ganhou a posição
  da declaração; `--error-format=json` expõe `trace` e `short` omite os frames.
- **Distribuição**: `pip install loxia` / `uv tool install loxia` entrega o comando `loxia`,
  a stdlib e o `runtime.c` no wheel (hatchling, `force-include`; resolução em
  `loxia_core/bundle.py`). `tests/test_install.py` (`pytest -m install`) prova o layout
  instalado fora do repo; release no PyPI via Trusted Publishing
  ([ADR-0088](docs/adr/0088-distribuicao-e-raizes-de-modulo.md)).

- **Limite de pilha** ([ADR-0077](docs/adr/0077-limite-de-pilha.md)): 10.000 chamadas
  Lox ativas nos dois motores, erro `R1015`/`Stack overflow.` capturável por
  `try`/`except RuntimeError`, restauração da profundidade em `try`/`finally` e reserva de
  pilha no binário via `setrlimit`. Chamadas nativas e construtores de exceção embutida
  não contam; construtor + `init` contam duas ativações.
- **Heap default de 512 MiB + `--max-heap`** ([ADR-0087](docs/adr/0087-heap-cap-e-self-hosting.md)):
  o hard cap do binário subiu de 128 MiB para 512 MiB e `--emit=exe --max-heap=SIZE`
  embute outro teto no runtime (default `512M`, faixa `32M..8G`). I1 continua até 64 MiB
  de memória viva; o teste de OOM usa um build de 128 MiB e um caso novo prova os 512 MiB.
- **Stdlib T2 completa** ([ADR-0079](docs/adr/0079-stdlib-t2.md)): `std.json`
  (`parse`/`stringify`/`pretty`, ordem de inserção e `Int`/`Float` distintos), `std.fmt`
  (`format`/`pad`/`commas`/`fixed`/`percent`/`bytes`), `std.paths` (POSIX lexical),
  `std.fs` (`readText`/`readLines`/`writeText`/`appendText`/`exists`/`listDir`),
  `std.io` (`write`/`writeErr`/`readLine`/`readAll`/`prompt`), `std.cli`
  (`parse`/`flag`/`option`/`positional`/`usage`), `std.sets` (`Set[T]`), `std.csv`
  (RFC 4180) e `std.convert` (base64/hex sobre UTF-8), com golden, `--check` e corpus
  `t2`. Kernel ganhou `io.readAll`, `fs.exists` e `fs.listDir` (teto 15 → 17, todos
  `ambient`); classes passam a aceitar campos `List`/`Map`/tupla/`Range`/enum, `str(Any)`
  funciona no backend e o runtime C valida chave de `Map` (`R1014`) como o interpretador.
  Exemplo novo: [`examples/sales.lx`](examples/sales.lx).
- **Stdlib T1 completa**: `std.maps` (`Map[String, V]`: `entries`, `fromEntries`,
  `merge`, `pick`, `omit`, `mapValues`, `filterKeys`, `filterValues`, `invert`,
  `hasValue`, `getOr`, `toList`), `std.numeric`, `std.asserts` e `std.results`, com
  golden, `--check` e casos no corpus `t1`; `std.strings` e `std.lists` já estavam.
- **Diagnósticos estruturados** ([ADR-0075](docs/adr/0075-diagnosticos-estruturados.md)):
  modelo único de `Diagnostic` (código de família, fase, severidade e span com
  linha/coluna/offset em bytes), renderizadores `human` (cabeçalho + caret), `short` e
  JSON v1, ordenação/dedup/limite determinísticos e caminho de exibição relativo. Flags
  novas: `--error-format`, `--color` e `--max-errors`. Catálogo em
  [`docs/spec/erros.md`](docs/spec/erros.md). O runtime humano continua no formato do livro
  até a paridade nativa.
- **GC Boehm (M7)** ([ADR-0074](docs/adr/0074-gc-boehm-e-contrato-de-memoria.md)): a arena
  de 64 MiB foi substituída por heap coletado (`libgc`), com hard cap de 128 MiB e I1 até
  64 MiB de memória viva; programas que alocam em laço deixam de morrer no teto. O ponto
  exato do `Out of memory.` não é determinístico (coletor conservador), mas canal,
  mensagem e exit code são.
- **Verificação de IR (`mod.verify`)** ([ADR-0074](docs/adr/0074-gc-boehm-e-contrato-de-memoria.md)):
  o driver verifica o módulo LLVM antes de emitir `.ll`, `.o` ou executável; IR inválido
  vira `BackendError` (exit 65) com mensagem determinística, nunca binário quebrado.
- **`not` substitui `!`** ([ADR-0068](docs/adr/0068-not-substitui-bang.md)): negação no
  nível unário com a mesma precedência; `!` sozinho agora é diagnóstico dirigido
  (`use 'not' for negation`) e `!=` continua. Quebra deliberada de quem usava `!`.
- **Destructuring aninhado** ([ADR-0069](docs/adr/0069-destructuring-aninhado.md)):
  `val (a, (b, c)) = t`, com anotação recursiva e erros por nível; corrige também a
  captura por closure de nomes destruturados no backend (furo do I4).
- **Strings `"""` e raw** ([ADR-0070](docs/adr/0070-strings-multilinha-e-raw.md)):
  `"""..."""` é a forma canônica de multilinha (aspas livres, sem dedent/newline mágico);
  `r"..."`/`r"""..."""` desligam escapes e interpolação. `"..."` passa a ser de uma linha.

- **Gate e orçamento sintático** ([ADR-0066](docs/adr/0066-orcamento-e-gate-sintatico.md)):
  toda sintaxe nova passa por quatro perguntas (substituição, decidibilidade local,
  precedência, forma canônica), orçamento de superfície e lista de não-objetivos; o agente
  pergunta ao humano antes de ampliar a gramática. Procedimento na skill `lox-syntax`.
- **Desambiguação sintática** ([ADR-0067](docs/adr/0067-desambiguacao-sintatica.md)):
  `//` onde se espera expressão e mapa no início de statement ganham diagnóstico dirigido;
  operador pode iniciar a linha dentro de `()`, `[]` e `{}` de expressão; `fn` é opcional
  em método; união no lado direito de `is` exige parênteses (`x is (Int | String)`).
- **I4 — `--check` limpo compila** ([ADR-0059](docs/adr/0059-i4-check-limpo-compila.md)):
  o checker é a fonte única dos tipos; um programa aceito no `--check` não pode falhar no
  `--emit` por tipo/coerção, só pela lacuna declarada. Gate novo em `tests/test_backend.py`
  varre o corpus inteiro.
- **Orçamento de memória como contrato** ([ADR-0060](docs/adr/0060-orcamento-de-memoria.md)):
  arena de 64 MiB sem `free` documentada em `docs/spec/garantias.md` e teste que prova a
  falha determinística (`exit 70`, `Out of memory.`) e a assimetria com o interpretador.
- **Gate de documentação** (`tests/test_docs_consistency.py`, `docs/_hooks/`): ADR com
  numeração única/sequencial e no índice, página de spec com `sources:` que casam com
  arquivos reais, flags do CLI cobertas pelo README, bloco de níveis **gerado** do
  manifesto e lista de frases defasadas proibidas. Frescor derivado do git com ledger em
  `docs/log.md` (skill `lox-docs`).

- Backend **generics com lambda contextual**: checker publica o `FnTy` concreto da lambda em argumento genérico; `generics.lox` promovido.
- Backend **`is` com união parentetizada**: `x is (Int | String)` compara tags/classes e fecha `is_union_parens.lox`.
- Stdlib **T1**: `std.lists.sort` estável (comparador de 3 vias), `zip`, `flatten`, `flatMap`, `unique`, `chunk` e `partition` ([ADR-0076](docs/adr/0076-std-lists-sort.md)).
- Stdlib **T1 (base)**: `std.strings` e `std.lists` em Lox sobre as primitivas; casos `t1` no corpus.
- Imports/módulos: arquivo=módulo, pasta=namespace, `_` privado verificado, `from`/`as`, desugar e display preservado.
- Kernel **13.2**: `args`, `io.*`, `os.*`, `time.*` e `main(argc, argv)`; tabela única cobre as 14 primitivas.
- Kernel **13.3/13.4**: cache preguiçoso de code points no `LoxStr`, `substr`/`join`/`charCodeAt`/`fromCodePoint` e tabela única de primitivas ([ADR-0071](docs/adr/0071-primitivas-de-runtime.md)); `bench/cases/string_scan.lox` cai para 9,1 ms no nativo.
- Backend **L7b (parte)**: passes de IR `-O2` antes de emitir objeto e `make bench-native`
  com speedup contra o baseline do interpretador; `returns_twice` no `_setjmp`.
- Backend **L6k — função genérica como valor**: lambda genérica especializada no call site (`val id = fn(x) => x; id(1)`), com cache e unboxed; `generic_lambda_value.lox` promovido.
- Backend **L6j — exceções/unwinding**: frames `setjmp`/`longjmp`, `try`/`except`/`finally`, `raise`, classes sintéticas `Exception`/`LoxRuntimeError` e erros de runtime capturáveis; `exceptions.lox` promovido ([ADR-0062](docs/adr/0062-l6-excecoes-unwinding.md)).
- Backend **L6i — enums/`match`/`Result`**: `LoxEnumValue` com descritor, construtores de variante, `match` por variante, igualdade/print e tag `ENUM`; `enums.lox` e `result.lox` promovidos ([ADR-0061](docs/adr/0061-l6-enums-match.md)).
- Backend **L6h — loop/nil/Any**: captura por iteração, variável que começa `nil` e índice de `Any`-tupla ([ADR-0058](docs/adr/0058-l6-loop-capture-uninit.md)).
- Backend **L6g — defaults como valor**: funções com parâmetros default podem ser passadas como valor; defaults são preenchidos na chamada indireta ([ADR-0057](docs/adr/0057-l6-defaults-as-value.md)).
- Backend **L6f — math e parse**: `math.*`, `Int.parse` e `Float.parse` ([ADR-0056](docs/adr/0056-l6-math-parse.md)).
- Backend **L6e — `Any`**: unbox, `is`/`as`, igualdade dinâmica e `for-in` de tupla; caso `any_casts.lox` promovido ([ADR-0055](docs/adr/0055-l6-any-casts.md)).
- Backend **L6d — tuplas e `chars`**: tuplas boxeadas com destructuring e `chars(s)` sobre code points UTF-8.
- Backend **L6d — tuplas**: runtime boxeado, literal, índice, `len`, igualdade, print e destructuring `val/var (a,b)` ([ADR-0054](docs/adr/0054-l6-tuplas.md)).
- Backend **L6c — mapas**: `Map` com chaves/valores boxeados, `get`/`has`/`remove`/`keys`/`values`, `for-in` de chaves, igualdade independente de ordem, stringify e ciclos ([ADR-0053](docs/adr/0053-l6-mapas.md)).
- Backend **L6b — listas**: `List` com elementos boxeados no runtime, literais,
  índice/atribuição, `push`/`pop`, `len`, `for-in`, igualdade estrutural, `print`/`str`/
  `repr` e ciclos; casos `list_*` promovidos ([ADR-0052](docs/adr/0052-l6-listas.md)).
- Backend **L6a — Range, `for-in` e escalares**: `Range` como valor de runtime,
  `for-in` sobre Range/String, `**`/bits/shifts e `as` numérico; casos `range_value`,
  `for_in`, `bitwise*`, `exponentiation`, `one_line_block` e `optional_semicolons`
  promovidos ([ADR-0051](docs/adr/0051-l6-range-for-in-escalares.md)).
- Backend **T7 — monomorfização de funções e classes genéricas**
  ([ADR-0050](docs/adr/0050-monomorfizacao-t7.md)): o checker publica as instanciações
  (`generic_fn_instances`, `generic_class_sites`) e o lowering gera `id$Int`, `id$String`,
  `Box$Int` etc., sem re-inferência e sem boxing. `generic_functions.lox` e
  `generic_class.lox` promovidos para o nível `t7`; containers e função genérica como valor
  seguem `PENDING`/65.
- Backend **L5c — classes locais com campos/métodos e captura**: construtor local recebe o
  descritor como argumento oculto, com layout/vtable/init próprios; classe local com
  campos, `init`, métodos, `this` e captura de variáveis externas funciona.
- **Spike L6 — `Any` boxeado/união escalar** ([ADR-0049](docs/adr/0049-any-boxeado-spike-l6.md)):
  `{i64 tag, i64 payload}` para `Any` explícito e para uniões escalares/string;
  `??` boxeia o resultado, `print` dinâmico via `lox_print_any`; `any_box.lox` e
  `nil_aware.lox` promovidos ao nível `l6`. Sem unbox/igualdade/casts gerais ainda.
- **Refactor do lowering**: `lower.py` foi dividido em `lower_model`, `lower_base`,
  `lower_functions`, `lower_variables`, `lower_optionals`, `lower_strings`,
  `lower_class_layout`, `lower_class_codegen`, `lower_instances` e `lower_calls`, sem mudança de ABI ou comportamento. A separação
  preserva as representações do ADR-0048 para a futura FFI com C.
- Backend **L5a/L5b — classes e herança** ([ADR-0048](docs/adr/0048-abi-classes-l5.md)):
  métodos `(env, this, params...)`, vtable de closures, descritor de classe, instância
  `{classe, bitmap, slots i64}`, campos `val`/`var` com bitmap de inicialização, bound
  methods, `this`, `init` (defaults no call site), `print`/`str` de classe/instância,
  herança com cópia/override de vtable, `super`/`super.init`, `init` herdado e prefixo de
  campos. `String?`/instância `T?` em campos/parâmetros/retornos usam ponteiro nulo;
  `is`/`as` de classe, classes locais **vazias** e `?.` com receptor opcional também
  funcionam (curto-circuito não avalia argumentos no nil). Classes locais gerais e o
  `nil_aware` completo ficam no L6 (união/`Any`).
- Backend **L2.5 — optionais escalares** ([ADR-0047](docs/adr/0047-optionais-escalares-l2-5.md)):
  `Int?`/`Float?`/`Bool?` como `{i1, T}`, `var x: T?;` nascendo `nil`, `nil` contextual,
  `T?` em parâmetros/retornos/closures, `??`/truthiness/igualdade/`print`/`str`/interpolação
  e **unwrap checado** no uso (sem confiar no narrowing do checker). `var x: Int;` sem
  inicializador continua 65 até o L6.
- Backend **L4 — closures e valores de função** ([ADR-0046](docs/adr/0046-closures-celulas-l4.md)):
  funções locais e lambdas com tipo concreto, captura por **células** só para variáveis
  capturadas (`env` de ponteiros), ABI uniforme `(i8* env, params...)`, closure
  `{fnptr, env, display}`, chamada indireta, reatribuição de função e
  `print`/`str`/`repr`/interpolação de `<fn f>`/`<lambda>`. Ordem de declaração de topo é
  preservada (chamar antes vira panic 70, sem hoisting). Função com defaults como valor
  continua rejeitada com 65 no L4; spans/stack trace ficam para um ADR próprio.
- Exceções ([ADR-0042](docs/adr/0042-excecoes.md)): `Exception`/`LoxRuntimeError`
  embutidos, `class MyError(Exception)`, `raise expr`/`raise;`, `try` com múltiplos
  `except Tipo as e` e `finally`; erros de runtime capturáveis como `LoxRuntimeError`;
  uncaught exit 70. Backend rejeita com 65 até o L6.
- Enums e `match` ([ADR-0041](docs/adr/0041-enums-match.md)): `enum` com variantes e
  payload posicional, genéricos (`Result[T, E]` embutido com `Ok`/`Err`), construtores
  namespaced (`Cor.Verde`, `Shape.Circle(1.0)`), `match` expressão com bindings e `_`,
  exaustividade rígida e arms inalcançáveis; igualdade estrutural e stringify
  `Enum.Variante(...)`. Backend rejeita com 65 (L6).
- Classes genéricas ([ADR-0040](docs/adr/0040-generics-classes-desenho.md)): `class Box[T]`
  com múltiplos parâmetros, `T` em campos/métodos/`init`/`this`, `Box[Int]` como tipo,
  inferência no construtor (`Box(1)` → `Box[Int]`), argumentos invariantes e erasure no
  runtime. Métodos genéricos, herança de `Box[Int]` e `is/as` com argumentos ficam para
  depois; o backend rejeita classes com 65 (L6).
- Decisões de tipos ([ADR-0039](docs/adr/0039-decisoes-tipos-pendentes.md)): sem sufixos
  de literal (`D-2` fechado); `Float` fora das chaves de `Map`; `Option[T]` = `T?`;
  `Result` será enum/ADT com T6c; `type` alias transparente (P3); `throw` segue fatal.
- Tuplas ([ADR-0036](docs/adr/0036-tuplas-implementacao.md)): literal `(a, b)`, tipo
  `(A, B)`, índice `t[i]` (bounds de literal no `--check`; dinâmico vira união), `len`,
  igualdade estrutural, formatação `(1, "a")` e destructuring `val`/`var (a, b) = t` com
  anotação opcional. Covariantes por elemento; `for-in`, `is (A, B)` e `as (A, B)` também
  funcionam; o backend rejeita com 65 (L6).
- Strings: `chars(s)` devolve os code points como `List[String]` (acesso a caractere sem
  `s[i]`, que continua erro) e `< <= > >=` ordenam `String` por code point, no
  interpretador e no backend (`lox_str_compare`). Identificadores continuam ASCII e não há
  normalização ([ADR-0035](docs/adr/0035-strings-texto.md)).
- Checker (T4): `val f = fn(x) => x` infere parâmetros/retorno e generaliza o esquema
  ([ADR-0033](docs/adr/0033-inferencia-t3c-t4.md)); `var` não generaliza. O T3c
  (parâmetro de `fn` sem anotação) foi implementado e **revertido** por conflitar com o
  contrato explícito do ADR-0020 ([ADR-0034](docs/adr/0034-t3c-revertido.md)).
- Checker (T5): narrowing de campos e índices literais (`p.nome`, `xs[0]`, `m["k"]`), com
  invalidação ao mutar o caminho ou a raiz e refino pelo falso na saída de `while`
  ([ADR-0032](docs/adr/0032-narrowing-campos-indices.md)). Continua sem CFG/aliasing.
- Backend nativo **L0** ([ADR-0031](docs/adr/0031-backend-nativo.md)): `--emit=ll|obj|exe`
  compila `print` de `Int`/`Bool`/`nil` com `+ - * // %`, comparações, igualdade e unário
  para binário nativo, usando `llvmlite` como extra opcional (`uv sync --extra llvm`).
- Runtime C (`runtime/runtime.c`): `lox_print_int/bool/nil`, `lox_panic` (exit 70 com o
  mesmo stderr do interpretador) e as guardas de `//`/`%` (zero e `INT_MIN / -1`).
- Teste diferencial (`tests/test_backend.py`): compila cada caso, executa o binário e
  compara stdout, stderr e exit code com o interpretador.
- Erro de compilação explícito (exit 65) para o que o backend ainda não representa
  (`Float`, `String`, variáveis, funções, classes) — nunca lowering silencioso.
- Erro de operando detectado pelo checker (`1 + true`, `-true`, `true // 2`) é rebaixado
  a `lox_panic`: o binário sai com 70 e a mesma mensagem do interpretador, inclusive
  depois de já ter impresso stdout (ADR-0031, decisão 9).
- Backend **L1**: `Float` desboxado (`double`), promoção `Int → Float`, `/` sempre `Float`,
  `%` de `Float`, comparações com semântica de `NaN` e `if`/`while`/blocos.
- Impressão de `Float` pela menor representação que faz round-trip, com as convenções do
  `repr` do Python, validada por fuzz contra `repr()` (400 bit patterns + especiais) e
  independente de locale (`lox_init` fixa `LC_NUMERIC=C`).
- Manifesto do corpus diferencial (`tests/corpus_manifest.py`) com os níveis `l0` e `l1`.
- 15 golden cases de `tests/cases` e 3 de `examples/` anotados (54 de 78 em `tests/cases`
  passam no `--check` agora; antes eram 39).
- Backend L2 (variáveis): `val`/`var` com `alloca` local e global para o topo, atribuição,
  escopo de bloco e sombreamento; o `for` C-style (desaçucarado pelo parser) já compila.
  O tipo do binding é o tipo do valor em runtime — `val f: Float = 2` guarda `Int`, como
  no interpretador (anotação não converte).
- Backend L2 (funções): declaração de topo, chamada direta, `return`, recursão e defaults
  resolvidos no call site; `Nil` vira `void`. Aridade errada e variável indefinida viram
  `lox_panic` com a mensagem do interpretador (stdout e exit code preservados).
- Backend L2b (açúcar): ternário, `and`/`or` e `??` com blocos + `phi`, curto-circuito
  preservado e dobra de literais (`false and x`, `true or x`); `for-in` fica para o L3/L6
  por depender de `Range`/`List`/`String`.
- Backend L3 (strings): `String` como `{byte_len, cp_len, data}` em globais constantes,
  concatenação (`lox_str_concat`), igualdade (`memcmp`), `len` em code points e `print`;
  arena de 64 MiB com panic determinístico.
- Backend L3 (interpolação): `"${expr}"` com `stringify` de `Int`/`Float`/`Bool`/`nil`/
  `String` (`lox_str_from_*`), `str()` e `repr()` com citação e escapes (`lox_str_quote`).

### Mudado

- **Release por workflow:** o `Release` agora é `workflow_dispatch` (inputs `version` e
  `dry_run`, default `true`): valida a versão contra `pyproject.toml`, builda/atesta e só
  então cria a tag `v<versão>` + GitHub Release e publica no PyPI. Tag `v*` manual não
  dispara mais release. O CodeQL passa a analisar também o runtime C (`c-cpp`, build
  manual) além do Python quando o repositório for público.

- **`exemplos/` virou `examples/`**: a pasta, os arquivos em português
  (`primos.lx`→`primes.lx`, `vendas.lx`→`sales.lx`) e os identificadores dos programas
  passaram para inglês; o README foi reescrito e as referências em testes, docs,
  `Makefile` e skills foram atualizadas. Os READMEs de `editors/` também estão em inglês.
- **`std.paths.join` virou `joinPath`**: `join` colidia com o builtin global
  `join(List[String], String)` e o módulo não passava em `--check` sozinho
  (`E3014 — Can't redefine builtin`). Atualize as chamadas para
  `paths.joinPath(base, child)`; o comportamento é o mesmo. Todos os módulos de `std/`
  agora passam em `--check` sem avisos.
- **Documentação da stdlib**: cabeçalhos de módulo em inglês e comentários `///`
  expandidos com contrato, casos de borda e determinismo; `docs/stdlib/` regenerado.
- **Licença dual MIT/Apache-2.0** ([ADR-0101](docs/adr/0101-licenca-dual-e-politica-de-contribuicao.md)):
  o projeto passa a ser distribuído sob `MIT OR Apache-2.0`, com `LICENSE-MIT`,
  `LICENSE-APACHE` e `NOTICE`; o metadado PEP 639 declara a expressão SPDX. Contribuições
  são inbound=outbound com DCO, sem CLA; `tests/official/` permanece MIT.
- **README público em inglês** ([ADR-0102](docs/adr/0102-ingles-na-vitrine-e-docs-pt-br.md)):
  a vitrine (README, CONTRIBUTING, SECURITY, CoC, templates, CI e commits) passa a ser
  em inglês; a spec, os ADRs e o roadmap seguem em pt-BR até a tradução da §14.2.
- **O nome é Loxia e a extensão é `.lx`** ([ADR-0078](docs/adr/0078-nome-loxia-extensao-lx.md)):
  "PyLox" era nome de trabalho desde o [ADR-0014](docs/adr/0014-identidade-e-invariantes.md).
  O pacote virou `loxia/`, o comando `loxia` (`python -m loxia`, `--version` →
  `loxia 1.0.0`), `main.py` mantém `from main import Loxia` e o alias `Lox`, e os fontes
  passaram de `.lox` para `.lx` (373 arquivos; `SOURCE_SUFFIX` no loader). O CLI não valida
  extensão, então scripts antigos continuam rodando; só `import` deixou de resolver `.lox`.
- **`RuntimeError` no lugar de `LoxRuntimeError`** ([ADR-0078](docs/adr/0078-nome-loxia-extensao-lx.md)):
  a classe embutida de erro de runtime perdeu a marca da linguagem — `except RuntimeError
  as e` substitui `except LoxRuntimeError as e` no tree-walk e no backend. A classe Python
  interna (`loxia_core/diagnostics/errors.py::LoxRuntimeError`) mantém o nome de herança do livro,
  e `Exception` continua a base.
- **Erros de compilação e de runtime mudaram de formato**
  ([ADR-0075](docs/adr/0075-diagnosticos-estruturados.md)): `[line N] Error at 'x': …`
  virou `arquivo:linha:col: error[CODIGO]: …` (+ trecho com caret na compilação). O
  binário nativo reproduz o mesmo cabeçalho no erro de runtime, com linha, coluna e
  código. Exit codes não mudaram (`65`/`70`/`66`/`2`). Quem parseava a linha antiga deve
  migrar para `--error-format=json` (`schema_version: 1`) ou `short`.
- **Contrato de memória** ([ADR-0074](docs/adr/0074-gc-boehm-e-contrato-de-memoria.md)):
  GC Boehm, hard cap de 128 MiB e I1 até 64 MiB de memória viva; o ponto exato do
  `Out of memory.` deixa de ser determinístico, mas a mensagem e o exit code continuam.
- **`"..."` não aceita mais quebra de linha**: quem escrevia multilinha com `"` usa
  `"""..."""` (erro dirigido aponta a forma canônica). Ver
  [ADR-0070](docs/adr/0070-strings-multilinha-e-raw.md).
- **Promoção `Int → Float` só na aritmética** ([ADR-0059](docs/adr/0059-i4-check-limpo-compila.md)):
  `val x: Float = 2`, `x = 2`, `f(2)`, defaults e `return 2` em `-> Float` passaram a ser
  erro de tipo (Kotlin-like). Escreva `2.0` ou `2 as Float`. A aritmética não mudou
  (`1 + 2.0`, `4 / 2`, `1 == 1.0`).
- **`--check` e `--emit` deixam de divergir**: o furo `var x: Float = 1.5; x = 2`
  (check limpo, binário recusando) virou erro nos dois caminhos, com a mesma mensagem.


- `docs/spec/garantias.md`: I1 passa a valer para o corpus declarado e cobre stderr.
- `pyproject.toml`: extra `llvm` (`llvmlite>=0.50`); o interpretador continua sem
  dependências.

- **Catálogo de códigos gerado**: `docs/spec/erros.md` agora é gerado a partir de
  `Code`/`CODE_DESCRIPTIONS` (`make codes`, incluso em `make docs-sync`); o teste
  `test_catalogo_de_codigos_esta_atualizado` falha se a tabela defasar.

### Corrigido

- **Avisos de local não usado na stdlib**: `std.csv` e `std.json` capturavam
  `except RuntimeError as error` sem usar o binding; virou `_error`, eliminando o
  `W1001` ao checar os módulos.
- **stdin não-UTF-8 dependia do locale**: `io.readAll`/`io.readLine` agora leem bytes e
  decodificam UTF-8 estrito; no locale C o `surrogateescape` ecoava os bytes inválidos com
  exit 0. Os testes forçam `LC_ALL=C` e cobrem `readLine`.
- **Panic de primitiva sem posição** (`R2`): `substr`, `join`, `charCodeAt`,
  `fromCodePoint`, `os.exit` e `time.sleep` agora usam `R1000` com a mensagem e a
  posição do oráculo; `substr` também passou a rejeitar `end > len`. Teste diferencial
  com erro não capturado cobre os seis casos.
- **`io.write`/`io.writeErr` sem flush no binário** (`R1`, [ADR-0094](docs/adr/0094-kernel-io-flush-e-read-utf8.md)):
  o oráculo flushava por chamada e o binário não, então `std.io.prompt` nunca mostrava a
  mensagem e qualquer consumidor de stdout em pipe (JSONL, MCP, LSP) travava. A comparação
  de bytes no fim do processo não pegava; o novo teste
  `test_io_write_flush_antes_de_bloquear_no_stdin` entrega o stdin só depois de ler a saída.
- **`return` dentro de `try`**: o frame de `try` é desempilhado em toda saída, o valor
  é avaliado antes do `finally`, o `finally` roda uma vez e funções locais/lambdas
  isolam os cleanups. `except ... as e` materializa `LoxRuntimeError` para que
  `e.message` não desreferencie NULL ([commit `c7666fb`]).
- **Igualdade de mapa**: o contador de profundidade não vaza mais em comparações com
  contagens diferentes; `charCodeAt(s, len(s))` vira erro em vez de ler o NUL.
- **`T?` na inferência genérica**: `T?` com `Int?` unifica `T = Int`, não `T = Int?`;
  `assertNotNil` deixa de gerar opcional aninhado no backend.
- **Chamada em contexto esperado publica tipo**: `return math.sqrt(x)` compila; `math.*`
  desembrulha `T?` estreitado antes da chamada nativa.
- **`Any as T` checa a tag no backend**: um `Any` com tipo errado agora vira `R1011`
  (`Can't cast value to T.`) como no tree-walk, em vez de reinterpretar o payload;
  `Int`/`Float` mantêm a promoção numérica. Regressão em `tests/test_backend.py`.
- **Exceções sintéticas com mensagem**: `Exception("x")`/`LoxRuntimeError("x")`
  constroem a instância com `message` (aridade 1), como no tree-walk.
- **Exceção de usuário não capturada**: o binário imprime `Tipo: mensagem`
  (`Unhandled exception: MyError: falhou`), igual ao `stringify` do interpretador.
- **`is`/`as` sobre `Any` agora são recursivos**: listas, mapas, tuplas e enums checam
  elementos, aridade e identidade (enum id / classe id), em vez de só a tag. Corrige
  `["a"] is List[Int]`, `(1, "a") is (Int, Int)`, `Size.Small is Color` e
  `Any as List[Int]`; o `is` de tupla estática com elementos `Any` também deixou de usar
  a comparação estática `same_as`.
- **`is`/`as` estático e opcional**: `5 is Int`, `5 is A` (false, em vez de panic),
  `T?` de escalar/classe/lista (`nil` → false, presente → checagem normal) e classe local
  passam pelo matcher; `T?` é boxeado como `{0,0}`/`{tag,payload}`.
- **Literais aninhados**: `val x: Any = [[1]]`/`{"a": {"b": 1}}` compilam (a checagem de
  tipo morta do literal foi removida; os elementos já eram boxeados).

## [1.0.0] — 2026-11-12

**1.0.0 é a versão de referência da linguagem no tree-walk.** Não há backend nativo
publicado; o LLVM L0–L2 é pós-1.0. A release é local (sem publicação externa).

### Adicionado

- Interpretador tree-walk completo dos caps. 4–13: scanner, parser, resolver, funções,
  closures, classes, `this`, `super` e herança.
- `val`/`var` com imutabilidade de binding, parâmetros imutáveis e `var` explícito.
- `fn`, `elif`, `;` opcional, ternário, `??`, `?.`, interpolação e escapes.
- `Int`/`Float` separados, promoção só `Int → Float`, `//`, `%`, `**` e bits i64.
- Ranges, `for-in`, `List[T]` e `Map[K, V]`.
- Defaults, campos declarados, lambdas e tipos de função.
- Checker gradual `--check`: anotações, inferência local, `T?`, uniões, `is T` e narrowing.
- Generics T3b: funções `fn id[T]`, inferência na chamada, sem constraints.
- Conversões D-8: `as` explícito, `Int.parse`/`Float.parse` → `T?` e `math.*`
  determinístico.
- `--debug` com checagem de overflow de `Int`; release continua wrapping.

### Mudado

- Freeze da 1.0: erro de runtime fatal (exit 70), sem `try`/`Result`.
- `clock` removido do prelúdio; prelúdio determinístico (`len`, `str`, `repr`, `range`,
  `Int`, `Float`, `math`).
- Strings UTF-8 com `len` em code points; identificadores ASCII.
- `print` continua statement; single-file.
- `Any` permanece na linguagem, mas o backend L0–L2 o rejeita.

### Fora da 1.0

Backend LLVM, tuplas, classes/métodos genéricos, constraints/traits, módulos/stdlib,
contratos/JSON, `Result`/`try`, variádicos, trailing closure, `match`/enums, diagnósticos
com spans/caret e transcendentais de `math`. Ver [`docs/roadmap.md`](docs/roadmap.md) e
[ADR-0107](docs/adr/0107-adiados-e-nao-objetivos.md).

### Verificação

- `make check` verde: **678 passed + 8 xfailed**, ruff e mypy strict limpos.
- Suíte oficial adaptada: 112 pass + 8 `xfail` intencionais.
- Benchmarks dentro do limite de regressão do baseline.
- `uv run main.py --version` → `pylox 1.0.0`.
