# ADR-0171 — F4 emite C11, não LLVM IR textual

- **Status:** accepted (implementação na F4; nada observável muda nesta decisão)
- **Data:** 2026-12-02
- **Decisores:** Cássio Dalla (dono do projeto) e agente (DSH)
- **Relacionados:** [ADR-0149](0149-motores-primarios-thir-e-congelamento.md) (motores e
  congelamento), [ADR-0031](0031-backend-nativo.md) (backend nativo), [ADR-0059](0059-i4-check-limpo-compila.md)
  (I4), [ADR-0153](0153-ir-de-controle-desenho.md) (IR de controle), [ADR-0154](0154-fronteira-do-thir.md)
  (THIR), [ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md) (congelamento 1.4),
  [ADR-0107](0107-adiados-e-nao-objetivos.md) (o que não copiar), [ADR-0074](0074-gc-boehm-e-contrato-de-memoria.md)
  (GC), [ADR-0077](0077-limite-de-pilha.md) (pilha), [ADR-0087](0087-heap-cap-e-self-hosting.md)
  (heap), [ADR-0066](0066-orcamento-e-gate-sintatico.md) (gate sintático)
- **Implementação:** [#338](https://github.com/loxia-lang/loxia/issues/338) (F4, fatias S1–S9),
  [`docs/plano-de-motores.md`](../plano-de-motores.md), futuro emissor em Loxia; a ABI vive em
  [`runtime/lox_runtime.h`](../../runtime/lox_runtime.h) e
  [`runtime/kernel_gen.h`](../../runtime/kernel_gen.h)

## Contexto

A F4 estava definida como **"compilador Loxia (THIR → `.ll` → `cc`)"**
([`plano-de-motores.md`](../plano-de-motores.md) e [#338](https://github.com/loxia-lang/loxia/issues/338)).
A premissa era que o compilador escrito em Loxia produziria IR textual e entregaria ao `cc`.

Três fatos, verificados em 2026-12-02, quebram essa premissa:

1. **O `cc` nunca leu IR neste projeto.** Quem emite o `.o` hoje é o `llvmlite`; `cc`, `clang`
   e `gcc` só fazem o *link* ([`driver.py`](../../loxia_core/backend/driver.py), e a mensagem
   de instalação promete exatamente esses três). Um compilador escrito em Loxia não pode usar
   `llvmlite`: ele é Python. Restaria emitir texto — e **texto `.ll` só é lido por `clang`**
   (ou `llvm-as`), não por `gcc`. A F4 como planejada estreitaria o toolchain prometido para
   um único compilador.
2. **"Rodar onde o LLVM roda" nunca esteve disponível.** O wheel do `llvmlite` em uso
   (0.50, LLVM 22.1) traz **só o alvo nativo**: `wasm32-unknown-unknown`,
   `aarch64-unknown-linux-gnu` e `riscv64-unknown-linux-gnu` falham com *"No available targets
   are compatible with triple"*. O backend Python é, de fato, nativo-only.
3. **O alvo C é mensurável e pequeno.** Medição sobre os 288 casos do corpus (IR textual de
   `--emit=ll`, 3.663 funções, 420.497 linhas de IR):
   - **31 construtos** de IR usados; os **12 primeiros aparecem em 100% dos casos**;
     a cobertura acumulada é 17 → 30%, 21 → 58%, 26 → 90%, 31 → 100% dos casos;
   - **36.215 `bitcast`**, dos quais **36.127 (99,76%) são ponteiro→ponteiro** — gratuitos em
     C; só **88** são reinterpretação de bits (`i64`↔`double`), localizadas em 38 casos;
   - **5.048 `inttoptr`/`ptrtoint`**, todos `i64`↔`i8*` (tag/boxing) — `(intptr_t)`;
   - **157 símbolos de runtime chamados, 0 ausentes** de `lox_runtime.h`/`kernel_gen.h`: o C
     gerado inclui o header e o compilador checa cada assinatura contra a **definição**;
   - **20 formas de struct**, todas POD (`i8*`, `i64`, `i1`, `double`);
   - **nenhum `icmp` unsigned** no corpus (só `eq`, `ne`, `slt`, `sle`, `sgt`, `sge`);
   - 6.177 `alloca`, dos quais **2.177 fora do bloco `entry`**; 1.067 `phi` em 105 arquivos.

Um protótipo de emissor (em Python, sobre o IR textual) reproduziu **4 de 4 casos escolhidos
para os riscos** — um com `phi`, um com `alloca` em laço, um com `inttoptr` e um de erro de
runtime — com stdout, stderr e exit code **byte a byte** iguais ao tree-walk. No lote
inteiro, com um emissor deliberadamente ingênuo, **93 de 288** casos saíram idênticos e **11
divergiram**: as divergências (por exemplo `2.5` impresso como `1e-323`) **não foram pegas
por nenhum compilador C**, só pelo diferencial contra o oráculo. Isso localiza o custo real:
não está em traduzir, está em **verificar**.

Decidir sem resolver isso deixa a F4 com um alvo que estreita o toolchain, não entrega a
portabilidade que promete e não tem plano de verificação.

## Decisão

**A F4 emite C11 textual e usa o compilador C do sistema (`$CC`) para objeto e binário.**

Os detalhes que tornam a decisão implementável sem ambiguidade:

1. **Sem SSA e sem `phi`.** O compilador constrói um modelo tipado de valores e blocos e
   imprime C com rótulos e `goto`. Alocação de registrador é do `cc`. A IR de controle da
   F1/ADR-0153 permanece artefato do backend Python; a F4 não a reproduz.
2. **O header é a fonte única do ABI.** O C gerado inclui `runtime/lox_runtime.h`
   (e `kernel_gen.h`) e emite `_Static_assert` de `sizeof`/`offsetof` para as 20 formas de
   struct. O emissor **nomeia** tipos, nunca calcula offsets à mão.
3. **O emissor não infere tipo (I4).** Tipos vêm do THIR/modelo. Um nó não representável é
   `not supported by the backend yet`, nunca código "quase certo".
4. **Flags que viram semântica:** `-std=c11` fixo, na chave de cache da F0. **Não** usar
   `-fwrapv`: a aritmética é sempre chamada de runtime (`lox_int_*_checked`), que já é
   UB-clean (`uint64_t`). **Não** usar `-fno-optimize-sibling-calls`: medido, a chamada a
   `lox_stack_leave` vem **depois** da chamada e impede a otimização de cauda (contador
   equilibrado em `n = 100.000` com `-O0`, `-O2` e `-O2 -flto`).
5. **Política de shift:** `lshr` é `(uint64_t)`, `ashr` é signed. Divergência silenciosa
   medida no protótipo; vira regra com caso de teste.
6. **`alloca` fora do `entry`:** hoisting para o topo da função + checagem de escape. Se o
   endereço escapar, recusa explícita (não reutilizar slot como se fosse equivalente).
7. **Chamada indireta:** a assinatura vem do modelo tipado, nunca do texto do IR (o texto
   perde o tipo do callee).
8. **Verificação obrigatória, como entregável do S2** (é o substituto do verificador do LLVM):
   invariantes no modelo (tipo de operando, definido-antes-de-uso, terminador); `_Static_assert`
   de layout; `-fsyntax-only -Wall -Wextra -Wconversion -Werror` no C gerado; **UBSan**; 
   diferencial **`-O0` vs `-O2`** sobre o corpus; e digest do `.c` gerado (determinismo).
9. **CLI (a implementar no S2, não nesta decisão):** `--emit=c` nasce no caminho novo;
   `--emit=ll` fica no backend Python e é aposentado no G5. Nada muda hoje; por isso este ADR
   não altera o contrato de CLI descrito hoje em
   [`docs/tech/arquitetura.md`](../tech/arquitetura.md).
10. **Bootstrap comportamental:** stage1 ≡ stage2 por comportamento, não bit-a-bit. Bit-a-bit
    exigiria pinar versão de `cc` e não é o que o Nível 3 do self-host promete.
11. **Isto não é a VM em C do [ADR-0107](0107-adiados-e-nao-objetivos.md).** Não há bytecode
    nem laço de dispatch: continua compilador estático, dirigido pelo THIR, com tipos do
    checker.

## Consequências

### Positivas

- **Nenhuma dependência nova.** A linguagem de saída é a mesma do *link*: `cc`. O compilador
  Loxia invoca um processo ([`std/proc.lx`](../../std/proc.lx) já faz isso) e não precisa de
  FFI, de `libllvm` nem de `llvm-as`.
- **Layout deixa de ser espelho.** Hoje o ABI é replicado à mão em `lower_model.py`,
  `llvm_ir.py` e mais quatro módulos ([#390](https://github.com/loxia-lang/loxia/issues/390)).
  Em C, o gerado e o runtime concordam pelo mesmo header, e o `cc` acusa a divergência.
- **Uma língua estranha a menos.** O runtime já é C; emitir C não acrescenta SSA, `phi`,
  `GEP` tipado, `poison` ou alinhamento à lista do que é preciso saber.
- **O `phi` sai do escopo** — a parte mais propensa a erro do lowerer não é reimplementada.
- **Debug melhor:** `#line N "prog.lx"` no C gerado faz o `gdb` cair na linha Loxia.
- **Verificação de assinatura de graça:** 157 chamadas de runtime checadas contra a definição
  real, não contra uma declaração escrita à mão no `.ll`.
- **Portabilidade de compilação melhor:** `CC=aarch64-linux-gnu-gcc` é workflow padrão; o
  `llvmlite` não constrói `TargetMachine` para outro alvo.

### Negativas / custos

- **Perde-se o verificador do LLVM.** Ele pega IR estruturalmente inválido antes de emitir
  (foi o que diagnosticou o `E4002` da
  [#385](https://github.com/loxia-lang/loxia/issues/385)). Em C, o análogo pode **compilar e
  errar em silêncio**: o substituto é o item 8, que passa a ser obrigatório e testado.
- **Perde-se o controle fino de otimização:** sem escolha de passes, sem atributos (`nsw`,
  `noalias`). Ganha-se LTO entre módulos, que hoje não existe — e LTO + Boehm é justamente
  onde coleta prematura aparece.
- **UB passa a ser possível no código gerado.** O C gerado é UB-clean por construção
  (aritmética via runtime, sem aritmética de ponteiro, sem type-punning), mas isso é
  disciplina, não garantia do compilador.
- **31 construtos, não 25.** Não existe MVP parcial: os 12 universais aparecem em 100% dos
  casos. A escada de cobertura é o quadro de progresso, não "semanas".
- **O `cc` vira parte da semântica.** Versões mínimas de `gcc`/`clang` entram na matriz de
  suporte; flag esquecida é bug de comportamento, não de build.
- **Diagnóstico do `cc` precisa de sanitização.** Caminho absoluto e PID do diretório de build
  não podem vazar (I3), como já acontece no `driver.py`.
- **Performance é hipótese.** O ganho de LTO não foi medido. Medir no S2, não no fim.
- **Não resolve WASM nem Windows.** Ambos dependem do runtime (Boehm em wasm32; host POSIX
  em Windows), não do alvo de emissão — seguem fora, como já declara o
  [ADR-0123](0123-orcamento-do-kernel-por-grupo.md).

### Neutras

- O runtime C não muda, e continua sem congelar (é o produto).
- `--emit=ll` continua existindo, servido pelo backend Python, até o G5.
- O backend Python continua sendo a referência e o oráculo do corpus até o G4.

## Alternativas consideradas

| Alternativa | Por que não |
| --- | --- |
| **`.ll` textual escrito em Loxia** | Exige `clang` (o `gcc` não lê IR), estreitando o toolchain prometido; obriga o emissor a calcular `triple`/`data_layout` e layout por alvo, que hoje vêm de graça do `llvmlite`; e mantém `phi`/SSA no escopo |
| **Bindings da C API do LLVM (`LLVM-C`)** | Exige FFI genérica, recusada no [ADR-0071](0071-primitivas-de-runtime.md) §4 por ABI/ownership/portabilidade — e a razão (c) vale aqui: o oráculo deixaria de ser independente do código que policia. Acopla à versão de LLVM do sistema, que hoje é embarcada pelo `llvmlite` |
| **Cranelift via `staticlib` Rust (como o regex)** | Precedente existe ([ADR-0131](0131-regex-motor-rust-dois-modos.md)), mas codegen é o produto, não uma capacidade atrás de um builtin; sem FFI teria de virar centenas de primitivas monomórficas; e **não remove o `cc`**, que ainda linka. Fica como backend alternativo *fora de processo*, atrás da mesma fronteira textual, depois do MVP |
| **`C` → `clang -emit-llvm` → `opt` → binário** | Como caminho padrão é um passo sem ganho (o `clang` já compila C) e piora o requisito de instalação. Como etapa opcional de otimização é legítimo; como técnica de construção ("copio o IR do clang") é acoplamento invisível a versão |
| **Manter `.ll` e exigir `clang`** | Uma linha de decisão, mas troca uma promessa já publicada ("cc, clang ou gcc") por uma regressão de instalação |

## Como verificar

- **Paridade (G1):** o binário produzido pelo caminho C bate com o tree-walk nos três canais
  em 100% do corpus congelado, incluindo os quatro casos hostis usados na medição (`phi`,
  `alloca` em laço, `inttoptr`, erro de runtime com `R1011`).
- **Layout (S2):** `_Static_assert` no C gerado falha quando `sizeof`/`offsetof` divergem do
  header. Isto materializa o critério de aceite da
  [#390](https://github.com/loxia-lang/loxia/issues/390).
- **UB (S2):** UBSan e o diferencial `-O0`/`-O2` sobre o corpus ficam verdes; um caso que
  aloque, descarte e force coleta policia o rooting (`lox_keep`).
- **Determinismo:** mesmo THIR ⇒ mesmos bytes de `.c` (digest versionado).
- **I4:** `test_i4_check_limpo_nunca_vira_erro_de_tipo_no_lowering` continua verde; o emissor
  novo só recusa com `not supported by the backend yet`.
- **Progresso:** a cobertura de construtos medida (12 → 17 → 21 → 26 → 31) é o indicador da
  fatia, publicada na issue da F4.

**Critério para revisitar:** (a) o diff de performance do caminho C ficar pior que o `.ll` em
mais de ~15% em casos não dominados por chamada de runtime; (b) o `cc` se mostrar incapaz de
algum construto do THIR sem UB; (c) surgir alvo que exija IR (por exemplo, um wasm que não
aceite C) — nesse caso a fronteira textual permitiria um backend alternativo, que é
exatamente o que esta decisão preserva.

## Emendas

- **2026-12-04 — `--emit=c` nasce na S1.** O item 9 dizia "CLI a implementar no S2". A S1
  ([#417](https://github.com/loxia-lang/loxia/issues/417)) precisava de uma superfície
  observável para o pipe (payload, invocação, cache, canal de diagnóstico), então `--emit=c`
  nasce lá como **recusa** (`E4001` universal) e a emissão continua no S2: nenhum item desta
  decisão muda, só a fatia em que o flag aparece. `-o` e `--debug` com `--emit=c` são
  recusados por nome até o caminho C honrá-los, para a flag documentada não ficar sem efeito.
- **2026-12-04 — S2: escopo, métrica e protocolo.** A S2 ([#418](https://github.com/loxia-lang/loxia/issues/418))
  emite C11 para um **subset declarado** e entrega o harness inteiro. Quatro precisões:
  1. **Saída.** O compilador recebe `--out PATH` e escreve o C só depois do módulo inteiro
     (recusa não cria arquivo). O CLI mantém a convenção do `--emit=ll`: sem `-o`, o C vai
     ao stdout; com `-o`, ao arquivo. `--debug` passa a ser honrado: release usa wrap
     `uint64_t` (UB-clean) em add/sub/mul, `--debug` usa `lox_int_*_checked`.
  2. **Métrica.** "17 construtos ⇒ ~30% do corpus" foi medido sobre o **IR textual** de 288
     casos com um emissor ingênuo sobre IR já rebaixado (e `phi`/`alloca` inclusive). O
     compilador THIR→C reconstrói o lowering de classes, closures e containers: o perfil de
     esforço é outro. O denominador de 31 construtos continua; a S2 cobre 17 e a cobertura
     é **medida** (38 casos emitidos no corpus total: 36 dos 305 diferenciais + 2
     `PENDING` que o emissor C aceita; 142/430 idênticos contando os 104 de front-end). O alvo de 30% **emitido** migra para S3/S4; a #418 e este ADR
     registram a re-baseline.
  3. **ABI.** A tabela de `sizeof`/`offsetof` é gerada por `tools/c_abi.py` a partir do
     header e versionada em `abi_gen.lx`; o C gerado emite os `_Static_assert` e o emissor
     nunca calcula offset. Um teste perturba uma cópia isolada do header e exige que o C
     deixe de compilar.
  4. **Verificação.** O harness classifica o corpus inteiro com as três categorias
     (`identical`/`refusal`/`front-end`), roda `-fsyntax-only -Wall -Wextra -Wconversion
     -Werror`, UBSan, `-O0` vs `-O2` e digest; o ledger `tests/c_backend/coverage.json` ganha
     `cases_emitted`/`front_end`, e a matriz `c-surface` roda o harness em gcc 11/clang 14.

- **2026-12-04 — S3: representação, `Bytes` e a escada.** A S3 ([#425](https://github.com/loxia-lang/loxia/issues/425))
  sobe a **21/31** com quatro construtos — interpolação (`TInterp`), ternário
  (`TConditional`), optionais/união/`Any` e `Bytes`. Cinco decisões, sem sintaxe nova:
  1. **Representação.** `T?` de `Int`/`Float`/`Bool` é `LoxOptInt`/`LoxOptFloat`/`LoxOptBool`
     `{present, value}`, typedef **emitido pelo writer** (o runtime não conhece o layout, então
     não há ABI nova nem `_Static_assert`); `String?`/`Bytes?` são o ponteiro com `NULL`;
     união de ≥2 escalares e `Any`/`Any?` usam o `LoxValue` do runtime
     (`lox_print_any`/`lox_str_from_any`/`lox_any_equal`). O emissor só escolhe a
     representação a partir do `ty`/`storage_ty` publicado pelo checker (I4).
  2. **`Bytes` sem literal.** O ADR-0125 exclui `b"..."`; a S3 aceita o caminho estreito
     `Bytes.empty()`/`Bytes.fromText(...)` (namespace nativo já presente no THIR) e
     print/`str`/`len`/`==`/`!=`/interpolação/`Bytes?`. Método de valor (`.toHex()`), outros
     namespaces e `TGet` genérico continuam `E4001` (S4/S5).
  3. **Curto-circuito com tipo largo.** `and`/`or` avaliam a veracidade na representação de
     origem e só então convertem o ramo escolhido; `a or 3` com `a: Int?` devolve `3` sem
     unwrap, e um resultado cujo tipo estático é estreito pode manter a representação
     opcional — o consumidor coage. `??` checa a presença (`present`/`NULL`/tag `nil`).
  4. **`R1009` no C.** Atribuição a `val` e redeclaração de `val` viram `lox_panic` com o
     `code`/mensagem/site do nome iguais ao tree, em vez de recusa genérica.
  5. **Métrica.** Medição: **156/434 idênticos = 52 emitidos (50 dos 309 diferenciais + 2
     `PENDING`) + 104 de front-end**, 278 recusas, **21/31**, 0 divergências. Os casos S3 que
     também usam S4/S5 (funções, classes, containers, métodos de valor) ficam **bloqueados**
     na issue, não contados como recusa acidental. O denominador de 31 construtos continua; o
     alvo de 30% **emitido** segue em S4.

- **2026-12-07 — S4 dividida em S4a/S4b/S4c; containers, index, métodos e `for-in` na S4a.**
  A S4 ([#427](https://github.com/loxia-lang/loxia/issues/427)) não cabia num review
  convergente: containers, controle, closures e genéricos no mesmo PR. A fatia foi dividida
  em três PRs sequenciais, cada um com ledger e converge próprios: **S4a**
  ([#433](https://github.com/loxia-lang/loxia/issues/433), 21 → 25/31), **S4b**
  ([#434](https://github.com/loxia-lang/loxia/issues/434), 25 → 26/31) e **S4c**
  ([#435](https://github.com/loxia-lang/loxia/issues/435), genéricos/variádicos, sem
  marcador novo). Decisões da S4a:
  1. **Containers sempre boxeados.** `TList`/`TMap`/`TTuple`/`TRange` são ponteiros do
     runtime (`LoxList *` etc.) e cada elemento é um `LoxValue`; `T?` de container é o
     mesmo ponteiro com `NULL` e união com container usa o box do runtime. Listas tipadas
     (`lox_list_new_typed`) ficam como otimização posterior, sem mudança observável.
  2. **Index e métodos.** `TIndex`/`TIndexSet` usam os acessores do runtime com o site do
     `[` (`R1007`/`R1008`); `TIndex` de mapa usa `lox_map_get_checked` (`map.get` continua
     não checado). `TCall(TGet(...))` cobre List/Map/Bytes e `Int.parse`/`Float.parse`/
     `math.*`; `TGet` como valor continua `E4001` (method values são `PENDING`).
  3. **`for-in`.** Range/List/Map/Tuple/String/Bytes; List/Map guardam a versão no início e
     emitem `R1012` na mutação; `break`/`continue` usam labels/`goto`, sem `phi`.
  4. **`is`/`as`.** O tipo do THIR é serializado no texto compacto do runtime
     (`A/X/N/B/I/F/S/Y/R/L<>/M<>/T<>/U<>`) e `lox_type_matches_str` faz a checagem
     recursiva; `as` falho é `R1011` no site. `fn`/class/enum ficam para S4b/S5.
  5. **Destructuring.** `TDestructureStmt` cobre `TNamePattern`/`TTuplePattern` (aninhado).
     O THIR v1 **não** tem padrão de `List`/`Map`; a issue #427 foi corrigida nesse ponto.
  6. **Medição.** **209/434 idênticos = 105 emitidos (103 diferenciais + 2 `PENDING`) + 104
     de front-end**, 225 recusas, **25/31**, 0 divergências. Os casos que também usam
     S4b/S5/S6/S7/#388 ficam declarados bloqueados em #433 (funções, `match`, classes,
     method values, `var x: Int`, host/std), não como recusa acidental.
  7. **Bloqueados por decisão.** `#388` fica para S5 (slot tipado que começa `nil` e
     redeclaração global); method values continuam `PENDING`; genéricos/variádicos e
     spread vão para S4c; classes/enums/interfaces/`try`/`Result` são S5/S6. Nada disso
     muda o contrato de I4: a recusa é sempre `E4001` explícita, nunca C aproximado.

- **2026-12-07 — S4b: funções, closures, células, `return` e `match`.**
  A S4b ([#434](https://github.com/loxia-lang/loxia/issues/434)) sobe a **26/31**
  construtos. Decisões (as que o C precisa fixar, não a sintaxe):
  1. **ABI de chamada tipada.** Cada `TFunction` vira uma função `static` C
     `ret nome(void *env, <params tipados>)`; `Nil` é `void` e `env` vem sempre primeiro
     (mesmo sem capturas). A closure é o `LoxClosure` do header e a chamada usa
     `((ret (*)(void *, ...))closure->fn)(closure->env, ...)` com a assinatura derivada do
     `FnTy` estático — sem `typedef` novo e sem ABI nova. `display` é `<fn nome>`/
     `<lambda>`; `min_arity`/`max_arity` e `signature` (`K<min,variadic,n,params...,ret>`
     via `lox_fn_sig_cached`) vêm dos parâmetros, então `fn(Int, Int = 1)` não satisfaz
     `fn(Int) -> Int` no `is`/`as` (`R1011`).
  2. **Células e ambiente.** `Decl.cell` vira uma célula de `lox_alloc_cell()` (16 bytes)
     e o `lox_alloc_env(n)` guarda ponteiros de célula na ordem canônica de
     `TFunction.captures`; a captura transitiva compartilha a célula e o `for-in` aloca
     célula nova por iteração. Nenhum offset é calculado à mão: os campos vêm do header.
  3. **Sentinela de função.** Variável `fn` não inicializada carrega
     `lox_uninitialized_function` (imprime/compara como `nil`; chamar é `R1001`); `fn?` usa
     `NULL`. Funções de topo são pré-declaradas com slot `NULL` (ler antes da declaração
     executar é `R1003`, como no tree) e o `env` de captura normaliza a sentinela ao box
     `nil` (ADR-0147). Igualdade de função é identidade **com a sentinela normalizada dos
     dois lados** (`fn?` com `NULL` e `fn?` com a sentinela são ambos `nil`), como no tree.
  4. **Defaults no call site.** Só a chamada **direta** preenche defaults (o default é
     expressão constante por contrato do checker), e a assinatura real da `TFunction`
     vence um `FnTy` estreitado (`val f: fn(Int) -> Int = soma` continua passando o
     default, porque a anotação não converte em runtime, L2); a chamada indireta sem
     metadados é `E4001`, como no lowering Python. Metadados de função atravessam
     atribuição, condicional, `??`, `and`/`or` e slot (o mesmo `merge_callable_metadata`).
     Uma coerção que apagaria defaults (um `fn` com mais parâmetros convertido para um
     `fn` mais estreito em argumento/retorno) é a mesma recusa de variância `E4001` do
     backend Python — nunca uma chamada C com argumento faltando (UB).
  5. **Um epílogo por função.** Todo `TReturn` (inclusive dentro de `if`/`for`/`match`) dá
     `goto` a um epílogo único com `lox_stack_leave` e o `ret`; `lox_stack_enter` no entry
     usa o `decl_span` (o `R1015` aponta o site do tree) e o call site
     (`lox_call_file`/`line`/`column`) vem do `paren_span` da chamada.
  6. **`match` literal/wildcard.** Scrutinee avaliado uma vez e boxado; a comparação é
     **estrita por tag** (o `literalMatches` do tree não promove `Int`/`Float`); o
     resultado vai a um temp e cada braço dá `goto` ao join (sem `phi`). Padrões de
     enum/classe são S5.
  7. **Aliases e entry.** O THIR guarda a referência bruta do alias e a tabela
     `type_aliases`; o compilador expande num passe determinístico antes de mapear tipos
     (`F?`, `List[F]`, `as F`). `root.entry != nil` (`main -> Result`, ADR-0148) é `E4001`
     (S6), nunca um `main` C implícito.
  8. **Medição.** **250/434 idênticos = 146 emitidos (142 dos 309 diferenciais, 46,0%,
     + 2 `PENDING` + 2 de erro de compilação) + 104 de front-end**, 184 recusas, **26/31**,
     0 divergências. Os casos que também usam S4c/S5/S6/S7/#388 ficam declarados bloqueados
     em #434 (genéricos/variádicos, classes/enums, method values, `try`/`Result`,
     host/std, `#388`).

- **2026-12-07 — S4c: genéricos, variádicos e spread; `and`/`or` heterogêneo.**
  A S4c ([#435](https://github.com/loxia-lang/loxia/issues/435)) fecha os casos S4 que
  dependem de chamada polimórfica **sem marcador novo** (26/31 continua). Decisões:
  1. **Monomorfização como worklist implícita.** A instanciação concreta vem só do
     `TCall.instance` publicado pelo checker (nome + `type_args`); o emissor não
     re-infere tipo (I4). Cada chave `(FnId, tipos)` vira um símbolo C
     `g<FnId>_<tipos sanitizados>` determinístico e é registrada **antes** do corpo, o
     que cobre recursão direta e mútua. `TFunction.type_params` dá os nomes; a
     substituição é por nome no `Ty` (o `var` do corpo e o `class` da anotação), e o
     tipo pode vir de outro corpo genérico já substituído. O orçamento é o do
     [ADR-0063](0063-orcamento-monomorfizacao.md) espelhado: 256 instâncias, profundidade
     8 e nome mangleado ≤ 1024 bytes; além disso é `E4001` com o site, nunca C
     aproximado.
  2. **Lambdas genéricas.** O `TLambda` genérico não tem valor em runtime: o `val f =
     fn(x) => x` registra o nó no escopo (sem slot) e cada `f(...)` instancia o corpo.
     Os tipos dos parâmetros/retorno saem do `FnTy` de `TLambda.storage_ty` (o
     `TParam.ty` é `nil`); a lambda com capturas monta a closure **no call site**, como o
     `_call_generic_lambda` do lowering de referência. Função genérica **nomeada** que
     captura variável externa continua `E4001` (a mesma recusa do backend Python).
  3. **Variádicos no ABI.** O último parâmetro C é `LoxList *` (o tipo declarado do
     `TParam` é o elemento) e `max_arity` da closure é `INT64_MAX`; a assinatura
     `K<min,variadic,n,...>` mantém o elemento. A chamada monta a lista: fixos coagidos,
     extras boxeados e `lox_list_push`. O `spread` final (`f(...lista)`) copia os
     elementos para uma lista **nova**, porque o tree passa `LoxList(arguments[index:])`
     e mutar o resto na função não pode vazar para a lista do chamador; os panics
     (`R1005`/`R1006`) e a aridade mínima mantêm as mensagens do tree. Um `spread` só
     preenche o variádico com todos os fixos explícitos (o checker já garante a forma, o
     emissor mantém o panic). O lowering Python de referência ganhou a mesma cópia
     (regressão de I1 pré-existente, [#439](https://github.com/loxia-lang/loxia/issues/439)),
     então `--engine=native`/`--emit=ll` e o caminho C concordam com o tree.
  4. **`and`/`or` heterogêneo (#438).** Quando o esquerdo é de um tipo que nunca é falso
     (`Int`/`Float`/`String`/`Bytes`/containers), o checker tipa o nó como o tipo do
     direito e o `and` devolve sempre o direito: coagir o esquerdo à representação do
     resultado seria uma conversão que o tree não faz. Um esquerdo opcional cujo ramo
     falso é `nil` escreve o `nil` da representação (`Bool?`), em vez de coagir o
     payload. O lowering Python de referência ganhou o mesmo atalho de
     `_never_falsy` nos dois operadores (`and` devolve o direito, `or` devolve o
     esquerdo; correção de regressão: programa check-limpo que o tree executa).
  5. **Bloqueios declarados.** Classes/enums/interfaces (`generic_class`,
     `generic_constraints`, `local_generic_class`, construção `Box[Int](...)`, `match`
     de enum), `try`/`Result`, host/std e `#388` continuam `E4001` com o site; a função
     genérica que captura e a lambda genérica usada como valor também. O `variadic.lx`
     completo depende do método variádico da classe `Junta` (S5); a superfície sem classe
     vira o caso `variadic_core.lx`, e a medição cobre os dois (o primeiro como recusa
     declarada).
  6. **Medição.** **262/436 idênticos = 158 emitidos (154 dos 311 diferenciais + 2 `PENDING` + 2 de erro de compilação) + 104 de front-end**, 174 recusas, **26/31**, 0 divergências. A S4c adicionou 12 emitidos: sete casos de genéricos/lambda/local, `variadic_core` e `logical_truthy_left` (novos) e três casos que só precisavam de lambda com parâmetro inferido (`nested_destructure`, `std_lists`, `std_maps`).

- **2026-12-08 — S5a: classes núcleo (descritor, vtable, campos, `init`, `this` e bound
  method).** A S5a ([#443](https://github.com/loxia-lang/loxia/issues/443)) é a primeira
  das seis partes da S5 ([#441](https://github.com/loxia-lang/loxia/issues/441)) e sobe a
  **27/31** construtos. Decisões:
  1. **Representação.** Cada classe de topo ganha um struct C gerado
     `{ void *klass; int64_t bitmap; <campos tipados>; }`, com os campos na ordem de
     declaração e o campo `Any` inline como `LoxValue` (duas palavras, ADR-0145). O valor
     de instância é `void *` na representação comum; o cast para o struct acontece só no
     acesso ao campo, então o emissor **nunca calcula offset à mão**. O runtime continua
     lendo só `klass`/`bitmap` do header (print/str de instância).
  2. **Descritor, vtable e ctor.** O descritor `LoxClassDescRuntime` (10 campos), a vtable
     de `LoxClosure *` (ordem de declaração, `init` fora dela) e a closure de `init` são
     construídos **no statement da classe** e registrados com `lox_register_class`, como
     o lowering Python (ADR-0048); o slot global da classe começa `NULL` e a leitura antes
     da declaração é `R1003`. O ctor aloca `sizeof(struct)` com `lox_alloc_bytes`, grava o
     descritor, roda os inicializadores constantes na ordem, chama `init` pela closure e
     confere o bitmap de todo campo sem inicializador (`R1013` no site do campo).
  3. **Campos e `this`.** Leitura/escrita usam o bitmap e os panics do tree no site do
     nome (`R1004` undefined, `R1009` imutável, `R1014` não-instância); `val` pode ser
     escrito uma vez dentro de `init` (bitmap) e nunca fora. `this` é o segundo parâmetro C
     de `ret nome(void *env, void *this, <params>)`; uma lambda/método aninhado captura
     `this` pela célula normal. Bound method é uma `LoxClosure` com
     `env = {method_closure, instance}` e um thunk por método (ADR-0048), então
     `class_bound_method`/`print_bound_method` são idênticos ao tree.
  4. **Valor de classe e `is`/`as`.** Classe é valor de primeira classe (slot/descritor,
     `print`/`str` = nome, `==` = identidade); `is`/`as` de classe usam o texto `C<id>` do
     runtime e `as` falho é `R1011` no site. Uma classe sem `init` chamada com argumentos
     emite o `R1005` do tree no parêntese; defaults em `init` são preenchidos no call site
     direto e defaults em método não-`init` são `E4001`, a mesma lacuna declarada do
     lowering Python. `ClassObjectTy`, `ClassTy` e `Instance`
     viajam no `c_type` como `void *` nominal; o `ty`/`storage_ty` do checker continua
     sendo a única fonte (I4).
  5. **Bloqueios declarados.** Herança/`super`/classes locais (S5b), enums/`Result`/
     `match` de variante (S5c), interfaces (S5d), classes genéricas (S5e) e `#388` (S5f)
     continuam `E4001` com o site; `bytes_method_value` continua `PENDING` (S7); sem
     sintaxe nova, sem THIR v2, sem ABI nova.
  6. **Medição.** **292/436 idênticos = 188 emitidos (184 dos 311 diferenciais + 2
     `PENDING` + 2 de erro de compilação) + 104 de front-end**, 144 recusas, **27/31**, 0
     divergências. A S5a adicionou **30 emitidos** sobre a S4c (casos class-only sem
     herança/local/enum/interface, `Any`/narrowing, `variadic`, `nil_aware`,
     `optional_receiver` e bound methods); `class_identity`/`class_object_value`/
     `default_params`/inheritance/local ficam para a S5b.

- **2026-12-08 — S5b: herança, `super` e classes locais.** A S5b
  ([#444](https://github.com/loxia-lang/loxia/issues/444)) é a segunda das seis partes da
  S5 ([#441](https://github.com/loxia-lang/loxia/issues/441)); não acrescenta construto
  (`classes` segue 27/31) e parte da medição da S5a. Decisões:
  1. **Prefixo base→derivada.** O struct C da derivada repete os campos da base com os
     mesmos membros/índices (`f0`, `f1`, ...) antes dos campos próprios, então o offset de
     um campo da base é idêntico na derivada e o acesso nunca calcula offset à mão.
     `FieldInfo.index` passa a ser o ordinal **global** do bitmap (base primeiro) e
     `field_count` soma base+derivada; `Any` da base continua duas palavras na derivada.
  2. **Descritor e vtable.** O ponteiro `super` do descritor aponta para o descritor da
     base; a vtable aloca `base.vtable_size + novos`, copia os slots da base pelo descritor
     dela e sobrescreve um override no **mesmo índice**, anexando métodos novos na ordem de
     declaração. `init` continua fora da vtable; `initMethod` é o **efetivo** (próprio ou
     herdado) e `init_min`/`init_max` vêm dele. Um `init` herdado reusa a closure do
     descritor da base.
  3. **Ctor.** O ctor recebe o **descritor do callee** como `env` (nunca relê um slot
     global fixo; uma classe local/capturada passa o descritor certo), grava-o no header da
     instância, roda os inicializadores de **todos** os campos base→derivada, chama a
     `init` efetiva pela closure do descritor (com o `env` dela, então a `init` de uma
     classe local pode capturar) e confere o bitmap de todos os campos (`R1013` no site).
  4. **`super`.** `super.m()` carrega a implementação da base **direto** da vtable/descritor
     da base, sem dispatch, e a chama com o `this` corrente; `super.init(...)` carrega a
     closure de `init` efetiva do descritor da base. O `this`/`super` de lambda ou função
     local continua o receptor léxico (o `currentLayout` atravessa o corpo aninhado). A
     chamada reusa os metadados da `TFunction` do método, então defaults/aridade são os do
     `init` efetivo. `super` sem superclasse (ou fora de método) é `E4001`; método/`init`
     inexistente é recusado antes pelo checker (`E3003`, exit 65), então o poison `R1004`
     do emissor é só defensivo para payloads sintéticos.
  5. **Classes locais.** O layout é construído no **statement** da classe (não na
     pré-declaração): descritor/vtable/`init` em runtime, id determinístico
     `len(classes)+1`, binding no slot lexical (célula quando capturado) e registro com
     `lox_register_class`. O `init` e os métodos podem capturar variáveis externas pelo
     `env` da closure; o ctor passa o descritor como `env`. A resolução de tipo/layout é
     lexical (escopos de bloco/função; o mais interno vence) e a classe homônima local vira
     outro descritor — `class_identity`/`class_identity_as` distinguem descritores. `is`/`as`
     de uma classe local comparam o **objeto de classe em escopo** (o descritor), não o id
     estático do codegen: duas execuções do mesmo `class` local são classes diferentes, como
     no tree, e um `as` da instância de outra execução é `R1011`; uma união/opcional é
     decomposta membro a membro (um teste com a classe local dentro de `List`/`Map`/
     tupla/`fn` é `E4001`). Vale a
     mesma recusa do lowering Python: classe local homônima com campos/métodos é `E4001`;
     herança local, classe local genérica e interface em classe local seguem `E4001`
     (S5d/S5e).
  6. **Bloqueios declarados.** Enums/`Result`/`match` de variante (S5c), interfaces (S5d),
     classes genéricas (S5e), `#388` (S5f), `try`/entry `Result` (S6), host/std (S7) e
     `bytes_method_value` (`PENDING`, S7) continuam `E4001` com o site; sem sintaxe nova,
     sem THIR v2, sem ABI nova.
  7. **Medição.** **309/436 idênticos = 205 emitidos (201 dos 311 diferenciais + 2
     `PENDING` + 2 de erro de compilação) + 104 de front-end**, 127 recusas, **27/31**, 0
     divergências. A S5b adicionou **17 emitidos** sobre a S5a: `inheritance*` (4),
     `super`/`super_with_this`/`super_in_closure`, `fields_inheritance`, `class_identity*`,
     `class_object_value`, `default_params` e `local_class_*` (5).

- **2026-12-08 — S5c: enums, `Result` e `match` de variante.** A S5c
  ([#445](https://github.com/loxia-lang/loxia/issues/445)) é a terceira das seis partes da
  S5 ([#441](https://github.com/loxia-lang/loxia/issues/441)), depois da S5a/S5b, e sobe a
  **28/31** com o construto `enums`. Decisões:
  1. **Registro e ids.** `Result` é embutido e **sempre id 0**, `BytesError` é **-1**; o
     enum de usuário ganha id **1..** na ordem de fonte (inclusive o genérico: o runtime
     apaga os argumentos de tipo, então todas as instanciações compartilham a identidade,
     como o `key` do tree). `nominalIds["E:Nome"]` alimenta o texto `E<id>` de `is`/`as`;
     o id de enum nunca reusa o `C<id>` de classe.
  2. **Declaração e objeto.** `TEnumDecl` é **no-op** em runtime, como o `_enum_decl` do
     lowering Python: o enum object não tem valor e `Enum.Variante` é resolvido pelo nome.
     O enum object como valor (`val e = Cor`) é `E4001`, a mesma recusa da referência —
     não há ABI nova para um objeto que a lista de aceite não pede.
  3. **Construção.** `TCall(TGet)` com receptor `enum_object` é interceptado antes do
     dispatch de método: os argumentos são avaliados da esquerda para a direita e
     coagidos/boxeados pelo payload resolvido do **uso** (`Result[Int, String]` => `Int`);
     um `TyVar` ainda não resolvido — inclusive o payload serializado como `class` com o
     nome de um parâmetro do enum — vira caixa `Any` (sem representação inventada) e `Nil`
     boxa a tag nil. A lista de argumentos é avaliada **antes** da checagem de aridade (o
     tree avalia os argumentos antes de `LoxEnumVariant.call`); assim o R1005 não engole
     efeitos colaterais dos argumentos, e o lowering Python de referência recebeu a mesma
     correção de regressão. A aridade é a da variante (`R1005` no parêntese) e o valor é
     `lox_enum_new(enum_id, display_name, variant_name, count)` + `lox_enum_set` por
     payload. `Enum.Variante` sem payload constrói `count = 0` no ponto do uso; com payload
     como valor é `E4001` (a recusa da referência).
  4. **Anotação.** O THIR publica a anotação `Enum` como `class` (o parser não distingue
     nome de classe de enum); o mapeamento de representação reescreve esse nó para `enum`
     (recursivamente em `List`/`Map`/tupla/união/`fn`), então parâmetro, campo, `val` e
     `is`/`as` chegam à mesma representação `void *`/`E<id>`.
  5. **`match` de variante.** O scrutinee é avaliado uma vez (boxado só quando um braço lê
     a caixa) e o braço casa o **id do enum** mais o **nome estável da variante**, estrito
     por tag (sem promoção); o checker já garante que o padrão pertence ao enum e que o
     `match` é exaustivo (`E3023`). Os bindings do payload são declarados no início do
     bloco do braço — célula quando um aninhado captura, slot dummy para `Nil`, caixa
     `Any` para payload sem tipo concreto — e lidos com `lox_enum_payload`; braços não
     escolhidos não avaliam; o resultado vai a um temp e cada braço faz `goto` para o join
     (sem `phi`).
  6. **Valor.** `LoxEnumValue *`; `print`/`str`/interpolação por `lox_print_enum`/
     `lox_str_from_enum`, igualdade por `lox_enum_equal` (identidade de enum + variante +
     payload, nunca identidade de objeto) e `is`/`as` por `lox_type_matches_str` com
     `R1011` no site do `as`. O ramo presente de um `T?` nominal (`E?`, classe/instância)
     preserva kind/nome no `print`/`str`/`??` — `plainType` só não bastava e estourava o
     emissor num programa check-limpo. `Bytes.fromHex`/`fromBase64`/`toText` devolvem o
     `Result` embutido (`Bytes.concat` também passa a emitir).
  7. **Bloqueios declarados.** `bytes_result` depende de `is Exception` (classes
     `Exception`/`RuntimeError` são S6) e `any_slot_match_enum` de `var e: E` começando
     `nil` (#388, S5f); interfaces (S5d), classes genéricas (S5e), `try`/entry `Result`
     (S6) e host/std (S7) continuam `E4001` com o site. Sem sintaxe nova, sem THIR v2, sem
     ABI nova; o runtime só ganhou o guard de `memcpy` com fonte NULL e comprimento zero
     (string vazia de `Bytes` vazio), sem mudança de layout.
  8. **Medição.** **322/436 idênticos = 218 emitidos (214 dos 311 diferenciais + 2
     `PENDING` + 2 de erro de compilação) + 104 de front-end**, 114 recusas, **28/31**, 0
     divergências. A S5c adicionou **13 emitidos** sobre a S5b: `enums`, `result*` (4),
     `match_capture`/`match_literals`, `bytes_core`/`bytes_empty`,
     `selfhost_ast_enum`/`selfhost_ast_generic_enum`, `any_field_assign` e `std_results`.

- **2026-12-08 — S5d: interfaces (itab, defaults e `is`/`as` `J<id>`).** A S5d
  ([#446](https://github.com/loxia-lang/loxia/issues/446)) é a quarta das seis partes da S5
  ([#441](https://github.com/loxia-lang/loxia/issues/441)), depois da S5a–S5c, e sobe a
  **29/31** com o construto `interfaces`. Decisões:
  1. **Registro e ids.** A interface ganha id **1..** na ordem de fonte (a mesma do
     lowering Python), os nomes dos métodos na ordem da interface e
     `nominalIds["J:Nome"]` alimentando o texto `J<id>` de `is`/`as`/`fn`. Os ids são
     atribuídos **antes** das classes (um `implements`/campo/assinatura cita a interface
     declarada depois) e as assinaturas `K<...>` só são montadas **depois** dos ids das
     classes, porque citam `C<id>`.
  2. **Declaração.** `TInterfaceDecl` é **no-op** em runtime, como o `TEnumDecl` da S5c:
     interface não é valor (usar como expressão é erro do checker) e a representação é o
     ponteiro da instância (tipo apagado), sem wrapper. A anotação nominal que o THIR
     publica como `class` é reescrita para `interface` no mesmo passe recursivo que já
     reescrevia enum (S5c).
  3. **Defaults.** Cada método não-abstrato (inclusive o default de corpo vazio
     `fn m() {}`) vira uma closure numa global C, emitida **antes das statements de topo**
     com `this: InterfaceTy(I)`, como o `_emit_interface_defaults` da referência. `this`
     só vê métodos da interface (sem campos/`super`/`init`); chamar um método abstrato
     dentro do default despacha por `lox_interface_method(instância, interface_id,
     índice)` na implementação concreta, nunca por uma chamada estática à interface. O
     método abstrato não ganha `CFunction` no módulo (só metadados de assinatura).
  4. **Itab.** Cada classe que `implements` (topo, derivada ou local) monta no statement
     da classe um `LoxInterfaceEntryRuntime[interface_count]` com as interfaces
     **efetivas** (próprias primeiro, depois as da base, sem duplicata — a mesma regra de
     `ClassLayout.effective_interfaces`) e um array de `LoxClosure *` por interface na
     ordem dos métodos: método da classe (próprio ou herdado) vence pelo slot da vtable;
     sem override, a closure default da interface. Tudo em `lox_alloc_bytes` (GC) e a
     ordem nunca depende de hash. O descritor grava `interface_count`/`interfaces` no
     lugar do `0`/`NULL` da S5c.
  5. **Dispatch e valor.** Chamada com tipo estático de interface (e o fallback de um
     default visível pelo tipo estático da classe) carrega a closure do itab e a chama
     com a instância no `this`; `obj.m` como valor é o bound method de interface
     (`lox_interface_method` + thunk). `is`/`as` usam `J<id>` pelo matcher do runtime,
     com `R1011` no site do `as`; `as` de `Any` que não implementa é o mesmo `R1011` do
     tree. Nenhuma ABI nova: o descritor/itab e o matcher `J<id>` já existiam.
  6. **Bloqueios declarados.** Classe genérica que `implements` interface continua
     `E4001` (S5e). `interfaces.lx` (63:1) fica bloqueado por essa classe **e** por um
     condicional cujo tipo é a união de duas classes (`A() if p else B()`, `A | B`): o
     emissor não tem representação para união de instâncias (o lowering Python funde os
     dois ramos num ponteiro de instância dinâmico e coage o retorno). `user_iterator.lx`
     (34:1) fica bloqueado por `for-in` sobre iterável de usuário (`iter()`/`next()`, fora
     do subset declarado de `for-in`) e pelas classes genéricas `BoxIter[T]`/`Box[T]`
     (S5e); `RangeIter implements IntIter` já é S5d, mas o primeiro refusal é o `for-in`.
     Interface genérica (v1 não existe), interface como valor, `init`/campos em interface
     (checker) e exceções/host/std (S6/S7) seguem `E4001` com o site. Sem sintaxe nova,
     sem THIR v2, sem ABI nova.
  7. **Medição.** **330/436 idênticos = 226 emitidos (222 dos 311 diferenciais + 2
     `PENDING` + 2 de erro de compilação) + 104 de front-end**, 106 recusas, **29/31**, 0
     divergências. A S5d adicionou **8 emitidos** sobre a S5c: `interface_decl`,
     `interface_instance_print`, `interface_union_optional`, `any_interface`, `fn_any`,
     `generic_constraints`, `selfhost_ast_interface` e `errors/any_interface_cast`.

- **2026-12-09 — S5e: classes genéricas monomorfizadas por instância.** A S5e
  ([#447](https://github.com/loxia-lang/loxia/issues/447)) é a quinta das seis partes da S5
  ([#441](https://github.com/loxia-lang/loxia/issues/441)), depois da S5a–S5d, e mantém
  **29/31** (sem marcador novo, como os genéricos de função na S4c). Decisões:
  1. **Fonte.** `TModule.instances` é a única descoberta de instâncias (funções e classes),
     mais o `TCall.class_instance`/`storage_ty` já substituído no ponto de emissão, como a
     referência congelada (`_prepare_generic_classes`/`_call_generic_class`,
     [ADR-0050](0050-monomorfizacao-t7.md)/[ADR-0063](0063-orcamento-monomorfizacao.md)).
     O emissor não varre tipos nem re-infere (I4); `TyVar`, `FnTy` como argumento e
     aridade errada não geram layout.
  2. **Chave e símbolos.** A chave lógica é `<Classe>$<tipo>$<tipo>` (texto de tipo
     determinístico, sem `$` nos textos: `Box$Int`, `Box$Box<Int>`), só para deduplicar e
     para `nominalIds["C:<chave>"]`. Os símbolos C usam o id determinístico (o próximo
     `classCount`, como a classe local): struct `LoxInst<id>`, `ctor<id>`, `m<id>_<método>`,
     global `gcls<id>` e getter `gdesc<id>`. Não há mangle de tipos no C, então não existe
     colisão de sanitização; o orçamento mede a chave lógica (256 instâncias, profundidade
     8, ≤ 1024 bytes, ADR-0063) e acima do teto é `E4001` no site do template.
  3. **Layout por instância.** `buildGenericClassLayout` ativa a substituição dos
     `type_params` no `typeSubst` corrente e monta campos/métodos/`init`/vtable/ctor com
     `buildClassLayout(..., genericKey)`: `Box[Int]` e `Box[String]` têm structs distintos e
     o campo `Any` continua inline (`LoxValue`, duas palavras). O `TClassDecl` genérico é
     **no-op** em runtime (como enum/interface) e a classe genérica como valor é `E4001`.
  4. **Descritor.** Ele precisa existir antes de a instância ser construída, e a descoberta
     pode acontecer dentro de um corpo já em emissão (método que instancia outra classe
     genérica, função genérica instanciada). Por isso o descritor/vtable/itab/`init` são
     construídos por um **getter idempotente** (`gdesc<id>`) na primeira construção,
     guardado na global `gcls<id>` e registrado uma vez; a worklist drena até estabilizar e
     a ordem de execução do `main` não importa. O getter e o ctor são
     `__attribute__((unused))`, então uma instância só anotada não quebra `-Werror`.
  5. **Interfaces e base.** `class G[T] implements I` reaproveita o itab da S5d **por
     instância** (métodos com símbolos por id). Herdar **de** uma classe genérica
     (`class B[T](A[T])`/`class B[T](A[Int])`) continua recusado pelo checker (`E1005`),
     mas uma classe genérica pode herdar de uma classe **não-genérica**
     (`class Box[T](Base)`): o layout recebe a base (prefixo de campos, vtable
     copiada/override, interfaces efetivas e `super`) e o descritor aponta `super` para o
     descritor da base, então `b.x`, `b.hello()`, `super.init`/`super.m` e `is Base` batem
     com o tree. O lowering Python congelado recebeu a mesma correção (#457) e `coerce`
     passou a aceitar `void -> Nil` no resultado descartado de um `match` (#456); os casos
     `generic_class_inherit` e `match_statement_void` entram no corpus.
  6. **Recusas declaradas.** Classe genérica local (a referência também recusa, 4:3),
     método/`init` genérico, construção com tipo ainda variável e classe genérica como
     valor são `E4001` com site. `interfaces.lx` passa da classe genérica (63:1) e para no
     condicional de união de classes retornando interface (144:10), fora da S5e;
     `user_iterator.lx` continua no `for-in` sobre iterável de usuário (34:1);
     `local_generic_class.lx` segue `PENDING`. Sem sintaxe nova, sem THIR v2, sem ABI nova.
  7. **Medição.** **334/438 idênticos = 230 emitidos (226 dos 313 diferenciais + 2
     `PENDING` + 2 de erro de compilação) + 104 de front-end**, 104 recusas, **29/31**,
     0 divergências. A S5e adicionou `generic_class`, `any_field_layout`,
     `match_statement_void` e `generic_class_inherit` à cobertura (dois casos novos no
     corpus: `match_statement_void` e `generic_class_inherit`); `local_generic_class`
     segue `PENDING`, `interfaces.lx` para no condicional de união de classes (144:10) e
     `user_iterator.lx` no `for-in` de usuário (34:1). O ledger tem três entradas S5e
     (antes e depois das correções do converge e a final com os casos #456/#457), todas
     monotônicas; os manifestos de digest voltaram a ser medidos no corpus de 438.

- **2026-12-09 — S5f: slot tipado que começa `nil` e redeclaração global.** A S5f
  ([#448](https://github.com/loxia-lang/loxia/issues/448)) é a sexta e última parte da S5
  ([#441](https://github.com/loxia-lang/loxia/issues/441)), depois de S5a–S5e, e mantém
  **29/31** (sem marcador novo). Decisões:
  1. **Slot sem inicializador.** `var x: T` sem inicializador (T não-opcional e não-`fn`)
     vira um slot `Any` com a flag `uninitializedAny` no `Slot`/`CValue`, a mesma
     `uninitialized_any` do lowering Python congelado (#388, #403/#413). O zero do
     `LoxValue` é o nil; `print`/`==`/truthiness/interpolação/`match` literal/atribuição
     são dinâmicos e `a = 1` boxa no mesmo slot. O zero do tipo é gravado no site da
     declaração, então um local reexecutado em loop/bloco começa nil de novo. A flag
     viaja pela captura (o slot do corpo é reconstruído da célula) e `var b = a` a
     copia (o `storage_ty` do `TVar` não carrega a flag; o alvo vira `Any`). `coerce` recusa a leitura em
     posição tipada com `E4001` no site, como a referência: o tree deixa o nil fluir para
     argumento/retorno tipado e o binário não representa isso.
  2. **Redeclaração global.** O interpretador tem **um** binding por nome global, então o
     emissor reusa o mesmo `CGlobal` em vez de criar outro: código já emitido (função,
     lambda, método) lê o slot antigo e um slot novo divergiria (I1). `var g: Int; var
     g: Int` reseta o slot `Any` para nil; `var x = 1; var x = 2` reusa o slot `Int`; um
     slot `Any` existente recebe o valor boxeado (`var g: Int; var g = 5`). Onde o escopo
     cria outro binding (local) o slot novo continua. Trocar a representação de um global
     já tocado por código emitido é `E4001` declarado; se nada o leu/escreveu/capturou, o
     slot novo é invisível para o código antigo e bate com o tree (`var x = 1; var x = 2.5`,
     `global_redeclare_retype`, segue emitindo). Os `var` de topo são pré-declarados
     antes dos defaults de interface: um default que lê um global encontra o slot e o
     valor é gravado na ordem das statements (antes o caminho caía em `E4002` interno,
     #459).
  3. **Recusas mantidas.** `global_redeclare_typed_use`, `local_any_slot_*` e
     `errors/any_slot_{len,index,index_set,method,for}` seguem `E4001` (leitura/operação
     tipada do slot que começou nil; #403/#413, sem reabrir a decisão pós-freeze).
     `any_slot_match_enum` continua `E4001`: o tree panicaria `R1014` no `match` de
     variante sobre o nil e o emissor não tem essa checagem dinâmica; o braço wildcard
     silencioso seria divergência. Sem THIR v2 (a anotação, o `Decl` compartilhado e o
     `storage_ty` já chegam no payload v1), sem ABI nova, sem sintaxe nova.
  4. **Medição.** **340/439 idênticos = 236 emitidos (232 dos 314 diferenciais + 2
     `PENDING` + 2 de erro de compilação) + 104 de front-end**, 99 recusas, **29/31**, 0
     divergências. A S5f adicionou 6 emitidos: `var_uninitialized_int`,
     `local_var_uninitialized_int`, `global_redeclare_annotation`,
     `global_redeclare_no_init`, `any_slot_match_literal` e o caso novo
     `global_redeclare_visible` (visibilidade da redeclaração por função/lambda/método
     emitidos antes dela); `global_redeclare_any_chain` já emitia e
     `global_redeclare_any` segue `PENDING` pelo backend nativo.

- **2026-12-09 — S5g: união de instâncias (#462, primeira metade).** A S5g é um
  seguimento pós-S5 para a união de instâncias; a S5 fechou sem ela (#441) e a #462
  rastreava as duas recusas restantes. Decisões:
  1. **Representação.** `UnionTy` cujos membros não-`nil` são todos `instance`/`interface`
     vira `instanceType("")` (`void *`); com `nil` na união o zero é `NULL`
     (`optionalType(instanceType(""))`). O tipo dinâmico não carrega layout, então
     `print`/`==`/truthiness e a passagem para interface funcionam no ponteiro; `is`/`as`
     para uma classe/interface concreta usam o matcher do runtime (`as (A \| B)` é E3013
     do checker), dispatch direto no ponteiro é `E4001`, e uniões de objetos de classe ou
     mistas (nominal+escalar/container) continuam `E4001` declaradas.
  2. **Coerção.** Instância/interface → ponteiro dinâmico é o mesmo ponteiro, sem box;
     dinâmico → interface é a regra de tipo apagado já existente. É o que faz
     `A() if p else B()` retornar `Forma` como no lowering Python congelado, sem inventar
     vtable para a união.
  3. **Medição.** **341/439 idênticos = 237 emitidos (233 dos 314 diferenciais + 2
     `PENDING` + 2 de erro de compilação) + 104 de front-end**, 98 recusas, **29/31**, 0
     divergências. `interfaces.lx` (144:10) passa a emitir e sai da tabela de bloqueados;
     `user_iterator.lx` (34:1) segue `E4001` (segunda metade da #462). Sem THIR v2, sem
     ABI nova, sem sintaxe nova; o lowering Python congelado só documenta a referência.

- **2026-12-09 — S6a: entry `main -> Result` (#466).** A S6a emite o entry (substitui o
  item 7 da decisão original no que toca o entry); `try`/`raise`
  e as classes sintéticas `Exception`/`RuntimeError` seguem `E4001` até S6b/S6c.
  1. **Chamada pela declaração, não pelo binding.** O `main` de topo é chamado depois de
     **todas** as statements de topo pela closure guardada no ponto em que o `TFnDecl`
     executa, numa global dedicada (`gEntry`) — nunca pelo slot mutável: `main = outro` é
     check-limpo e o tree continua chamando a função declarada, como o `_call_entry` do
     lowering congelado (que chama o IR direto). O call site da ativação é o span da
     declaração, como em `_call_entry`.
  2. **Resultado.** `Ok` retorna 0; `Err(msg)` delega a `lox_unhandled_result`
     (`error[R1016]: msg` no stderr, exit 70). `main -> Nil` continua função comum;
     módulo/REPL não têm entry. O tipo vem do `fn.ret_ty` do THIR (alias expandido), sem
     re-inferência (I4); um programa check-limpo de entry nunca vira `E4002`.
  3. **Medição.** **345/439 idênticos = 241 emitidos (237 dos 314 diferenciais + 2
     `PENDING` + 2 de erro de compilação) + 104 de front-end**, 94 recusas, **29/31**, 0
     divergências. `entry_main_{ok,err,order,alias}` passam a emitir; `entry_main_try`
     segue `E4001` no `try` (S6c). Sem THIR v2, sem ABI nova, sem sintaxe nova.

- **2026-12-10 — S6b: classes sintéticas `Exception`/`RuntimeError` (#467).** A S6b
  materializa as classes nativas que o THIR nunca declara; `try`/`raise` continuam S6c.
  1. **Contrato do runtime, não escolha nova.** `Exception` id **900** e `RuntimeError` id
     **901** com o layout que `runtime/strings.c::instance_display` já lê (id 900,
     `bitmap` bit 0, palavra 2 para `message`) e que `runtime/core.c::
     lox_exception_matches` percorre nos descritores. Campos `message` (String, sem
     inicializador) e `site` (String, inicializador `""`, ADR-0120); `klass`/`bitmap` no
     header; structs `LoxInst900`/`LoxInst901`; descritores com `vtable=NULL`,
     `field_count=2`, `init=NULL` e `init_min/max=0`, registrados em `lox_register_class`
     em `Exception` → `RuntimeError` e emitidos depois de `lox_init`, antes das
     statements — o mesmo ponto de `_prepare_exception_classes`/`_emit_exception_classes`.
  2. **Ctor sintético e ligação com o THIR.** `Exception("x")`/`RuntimeError("x")` têm
     ctor próprio de 1 `String` (aloca o struct, grava `message`, `site =
     lox_exception_site(0, 0)`, marca os bits) **sem `lox_stack_enter`**, porque as
     nativas não entram na trace. No topo o tree não tem frame e `.site` é `""`; dentro de
     uma chamada vale o site do frame, como `current_site()`. O ctor compartilhado não
     herda o call site **pendente** da última chamada: a [#476](https://github.com/loxia-lang/loxia/issues/476)
     mostrou que o fallback de `lox_exception_site` divergia no topo e o follow-up o
     removeu do runtime (os dois emissores passam a bater com o tree). Como essas classes **não têm `init`** no tree, o ctor
     não passa pelo caminho de aridade das classes do usuário (aridade diferente de 1 é
     `R1005` no parêntese) e `super.init(...)` numa base sintética continua `R1004` no
     site do método. Os ids 900/901 são reservados: o contador de classes do usuário
     pula os dois (`nextClassId` no emissor C e `_class_index` no lowering), então a 900ª
     classe vira 902 e não casa `is Exception` por id ([#477](https://github.com/loxia-lang/loxia/issues/477)). O THIR as
     cita só como `TVar` `BUILTIN` com `decl: null`; o emissor
     mapeia os dois nomes para o slot de classe e publica `C:Exception = 900`/
     `C:RuntimeError = 901` para `is`/`as`/`fn`. Sem ABI nova, sem THIR v2, sem tocar o
     lowering congelado; classes do usuário seguem 1.. e não entram no contador sintético.
  3. **Medição.** **346/439 idênticos = 242 emitidos (238 dos 314 diferenciais + 2
     `PENDING` + 2 de erro de compilação) + 104 de front-end**, 93 recusas, **29/31**, 0
     divergências. `bytes_result.lx` (`error is Exception` sobre o enum `BytesError`)
     passa a emitir e sai da lista de recusas declaradas; `exception_*`/`try_*`/`stack_*`
     e `entry_main_try` seguem `E4001` no `try` (S6c).

- **2026-12-10 — S6c: `try`/`raise`/`finally` e `R1000–R1016` capturáveis (#468).** A
  S6c liga o emissor C ao runtime de unwinding que já era ABI (ADR-0062/0077/0120) e
  reconstrói `lower_exceptions.py` sem tocar o lowering congelado.
  1. **Frame e dispatch.** `TTry` empilha um `LoxTryFrame` no heap (`lox_try_push`) e usa
     `if (_setjmp((void *)lox_try_buffer(frame)) == 0) goto normal; goto caught;` — o
     retorno do `setjmp` nunca vai para um local, porque ele retorna duas vezes. O caminho
     normal roda o corpo, `lox_try_pop`, o `finally` e vai ao fim; o de exceção popa antes
     do dispatch, lê `lox_try_exception` e testa cada handler com
     `lox_exception_matches(exception, descriptor, type_name)` (descritor da classe visível,
     sintéticas 900/901 incluídas; nome qualificado `mod$E` cai no último segmento; `NULL`
     usa o nome). O binding `INSTANCE` pode ser célula; um panic sem instância materializa
     `RuntimeError` (`ctor901` + `lox_exception_message`/`lox_exception_site_at`) e um
     `raise;` sobrescreve o `site` com `lox_exception_rethrow_site`.
  2. **`raise` e `finally`.** `raise valor` só aceita instância (`R1004` catchable no site),
     grava o `site` da instrução com `lox_exception_site(line, column)` e chama
     `lox_throw(instance, display, message, line, column)`; a mensagem é lida **com o
     bitmap**: um `message` não inicializado passa `NULL` e não o campo indeterminado
     (o native segfaultava), o que mantém o caminho capturado igual ao tree. `raise;` usa
     `lox_raise_value` com o ponteiro do handler corrente (ou `lox_raise_current` num corpo
     aninhado, cujo estado é salvo/limpo/restaurado). `return`/`break`/`continue`
     desenrolam a pilha de `Cleanup` (frames/handlers + `finally` inline, duplicação
     aprovada), `emitting` evita reentrância e `return` no `finally` vence o pendente; cada
     cópia do `finally` isola os mapas de declaração para não confundir um `val` local com
     redeclaração.
  3. **`volatile` e panics.** Toda função que contém `TTry`/`TRaise` (sem descer em
     `TFunction`/`TLambda` aninhados) emite **todos** os `CDecl` e parâmetros como
     `T volatile nome` — qualificando o ponteiro (`LoxStr * volatile p`), nunca o pointee
     —, então um `longjmp` de volta ao `_setjmp` não lê local indeterminado (`-Wclobbered`
     é o detector). Os sítios de panic não mudam: `lox_panic` já longjmpa quando há frame,
     então divisão/`%`/`**`/shift/índice/`as`/aridade/`R1015` ficam capturáveis dentro do
     `try` e exit 70 fora; o `lox_try_pop` restaura `lox_call_depth` para a pilha
     (`stack_overflow_caught`). O converge encontrou duas correções: `lox_throw_at` copia
     a mensagem de panic formatada em buffer de pilha para memória GC
     (`stable_panic_message`) antes de guardá-la no frame, senão um `except` lia bytes
     mortos depois do `longjmp`; e um `raise` cujo tipo estático é a união de instâncias
     (`A | B`, `void *` dinâmico) lê nome/message/site do descritor da instância (cadeia
     até o id 900), em vez de cair no fallback `Exception` sem mensagem. Sem ABI nova,
     sem THIR v2 e sem sintaxe; a correção de runtime é bug fix do contrato existente.
  4. **Medição.** **379/439 idênticos = 275 emitidos + 104 de front-end**, 60 recusas,
     **29/31**, 0 divergências. Os 26 casos do corpus que paravam no `try` passam a emitir
     e mais 7 wrappers `std_*` cujo próprio fonte em Loxia usava `try`/`raise`/`Result`
     (`std_asserts`, `std_bytes`, `std_bytes_errors`, `std_contracts`, `std_rand`,
     `std_timex`, `std_timex_invalid`) também passam; `native_edges.lx` continua bloqueado,
     agora no host/std (`io.readUtf8`/`time.sleep`/`os.exit`, S7). O caminho **não capturado** de `raise this` com
     `message` unset ainda imprime `Unhandled exception: E` em vez de `E instance`
     (divergência do `lox_diag_unhandled`, registrada na
     [#480](https://github.com/loxia-lang/loxia/issues/480), fora do escopo “sem mudança
     no runtime”; corrigida depois na [#482](https://github.com/loxia-lang/loxia/pull/482)).
  5. **Testes.** `make c-harness` (gcc e clang), `make test-backend`, `make check-fast`,
     `CC=/bin/false` e `make check` verdes; o harness removeu `entry_main_try`,
     `super_exception_init`, `exception_string` e `exception_site` das recusas declaradas
     e a lacuna canônica dos testes de recusa virou o `for-in` sobre iterável de usuário.

- **2026-12-10 — S6d: fixture 31/31 e medição S6 (#469).** A S6d fecha a #463 como fatia
  de evidência, sem código novo de emissor: `tests/c_backend/constructs.lx` passa a marcar
  `exceptions` e `entry`, indo de 29 para **31 construtos** e continuando idêntico ao tree
  nos três canais. O fixture exercita `try`/`except`/`finally`, uma classe `Exception` do
  usuário, `is Exception`, um panic capturado e um `raise;` aninhado; o entry
  `fn main() -> Result[Int, String]` retorna `Ok` e roda depois das statements de topo,
  mantendo exit 0. A lacuna canônica dos testes de recusa deixa de ser o iterável de
  usuário e passa a ser o módulo nativo como valor (`val d = digest`, `E4001` em 1:9,
  dono S7); `native_module_value.lx` permanece `PENDING`, com o comentário S7 e a linha da
  tabela de bloqueados. As decisões de `setjmp`/`longjmp`, classes sintéticas, entry e
  `volatile`/duplicação inline do `finally` já estão nas emendas S6a–S6c; a S6d consolida a
  evidência. Medição única: **379/439 idênticos = 275 emitidos + 104 de front-end**, 60
  recusas, **31/31**, 0 divergências; `corpus_hash` inalterado
  (`f601ea3503624bfa2f9ab0382549c6621a2afcb60356b8d3c98fdd993588d7cf`) e manifesto de
  digest byte a byte. Sem THIR v2, sem ABI nova, sem sintaxe nova.

- **2026-12-10 — S7c: campos chamáveis, módulo nativo como valor e method values (#491).**
  A S7c fecha três lacunas de representação da S7 e sobe o que o `std/` já usava. Decisões:
  1. **Campo chamável.** `TCall(TGet(this, campo))` com campo de tipo `fn` lê o campo **uma
     vez** (bitmap/`R1004` no site do nome) e chama a closure armazenada pela assinatura
     publicada no `ty` do `TGet` (I4), com o site do parêntese; sem dispatch dinâmico e sem
     re-inferência. `emitFunctionCall` ganhou o núcleo `emitClosureCall(node, calleeNode,
     callee)`, reusado pelo `TVar`/lambda e pelo campo, para não duplicar aridade/defaults.
     Chamar um campo que não é `fn` continua `E4001` (leitura tipada de slot `Any`,
     #388/#403). `std_collections.lx` (campo `less`, 298:31) passa a emitir.
  2. **Módulo nativo como valor: nome estável, não objeto.** A representação mínima é o
     **nome do módulo** (`const char *`, o `ty.name` que o THIR publica para um `TVar`
     `BUILTIN`): não há struct, alocação, tabela de métodos nem campo novo em `LoxValue`.
     O nome é a identidade (`lox_native_module_equal` compara por `strcmp`) e o display é
     fixo — `<native module digest>` — em `print`/`str`/`repr`/interpolação/containers,
     sem endereço (I3). Truthiness é explícita: só `nil`/`false` são falsos, então o módulo
     é sempre verdadeiro. **Emenda de ABI:** `LOX_TAG_NATIVE_MODULE = 14` no
     `runtime/lox_runtime.h`, com o payload sendo o mesmo ponteiro de nome; é o que faz
     `Any` e containers (box/unbox, `==`, `format_value`) funcionarem sem representação
     paralela. Superfície nova do runtime: `lox_print_native_module`,
     `lox_str_from_native_module` e `lox_native_module_equal`; `LoxValue`/structs não
     mudam e `abi_gen.lx` (só `sizeof`/`offsetof`) não muda. O espelho Python
     (`ANY_TAG_*` em `lower_model.py`) não ganha o 14 porque o lowering congelado continua
     recusando módulo nativo como valor (ADR-0173) e não o emite; a tag é do caminho
     C/runtime. `errors/native_module_redeclare_*` continuam `E3014` do checker, com a
     mesma mensagem/site. `native_module_value.lx` sai da lacuna do emissor C.
  3. **Method value de `Bytes`.** `val hex = data.toHex` materializa o **mesmo bound
     method do ADR-0048**: `env` de duas palavras `{NULL, receptor}` (célula varrida pelo
     GC, então o receptor continua alcançável) e um thunk por `(tipo, método)` com a
     assinatura publicada no `TGet.ty`; `display` é o `<native fn>` do tree e `signature`
     fica `NULL`, o que reproduz o `is fn(...)` **falso** do tree; a igualdade é a
     identidade da closure (dois `.get` → `false`), como no tree. `slice` carrega no thunk
     o site do **token do método** (o tree ancora o panic ali, não no parêntese da chamada
     que passa pelo valor). List/Map method values e membro de módulo nativo como valor
     continuam `E4001` declarados (fora do corpus desta fatia). `bytes_method_value.lx`
     sai da lacuna do emissor C.
  4. **Determinismo.** Nenhum endereço/PID/timestamp no display dos três valores;
     `native_module_value.lx` cobre `print`/`str`/`repr`/interpolação/igualdade/truthiness,
     `Any` e container; `bytes_method_value.lx` cobre display/identidade e a chamada.
  5. **Testes.** `native_module_value` e `bytes_method_value` saem da lacuna do **emissor
     C** (o harness os classifica como emitidos e idênticos ao tree); os dois continuam no
     `PENDING` do corpus apenas porque `run` ainda compila com o lowering Python congelado,
     que recusa módulo nativo como valor e method value — a promoção a `LEVELS` segue o G3.
     `callable_field.lx` é o caso focado novo do campo `fn` (lambda com captura e classe
     genérica `Gen[T]`, a forma de `std.property`). `std_collections` fica idêntico;
     `std_property`/`std_contracts_property` seguem bloqueados por `substr`
     (`std/strings.lx:38`) e `std_contracts_pilot` por `fromCodePoint` (`std/convert.lx:99`)
     — S7a, não esta fatia. Sem sintaxe nova, sem THIR v2; a emenda de ABI é só a tag 14
     (runtime-only, sem struct/`LoxValue` novo e sem espelho em `lower_model.py`).

- **2026-12-11 — S7b: host/std direto no C e unidades de runtime (#490).** A S7b
  ([#490](https://github.com/loxia-lang/loxia/issues/490)) emite as chamadas de host/std
  que o corpus e o `std/` já usam (`io`, `fs`, `term`, `time`, `os`, `process`, `args()` e
  `digest`), sem sintaxe nova, sem THIR v2 e sem ABI nova. Decisões:
  1. **Chamada direta com a assinatura do THIR.** `TCall(TGet(BUILTIN ns, m))` e o `core`
     `args()` viram o símbolo `lox_*` da tabela única de
     [`primitives.py`](../../loxia_core/execution/primitives.py), com parâmetros e retorno
     do `callee.ty`/`node.ty` publicados pelo checker (I4). O mapeamento nome→símbolo, o
     conjunto `site: true` e o conjunto negado pelo sandbox moram em
     [`emit_host.lx`](../../loxia_core/c_backend/emit_host.lx) e
     [`tests/test_c_backend.py`](../../tests/test_c_backend.py) confere cada primitiva do
     kernel contra a tabela (símbolo e par `(line, column)`); um nome fora da tabela é
     `E4001` no site — nunca um `lox_*` inventado. `regex_engine.*` fica para a S7d.
  2. **Ordem do tree e site do parêntese.** Os argumentos são avaliados na ordem do
     fonte **antes** do `R1005` de aridade (o tree avalia a lista e só então chama), e as
     primitivas `site: true` recebem `(line, column)` do **parêntese de fechamento**
     (`expr.paren`), o mesmo ponto do `LoxRuntimeError`/`lox_panic`. Uma falha de host
     dentro de `try` atravessa o `longjmp` e é `RuntimeError` no mesmo site; só `0` bytes
     é EOF e `ENOENT`/`EISDIR`/`EACCES` mantêm a mensagem estável do kernel.
  3. **Retorno do THIR, sem representação nova.** `Nil` é statement; `Bool` compara o
     `int32_t` do kernel com zero; `String`/`Bytes`/`List`/`Tuple`/opcionais são o ponteiro
     com o cast do `CType` (nil = `NULL`), então `io.readFile`/`fs.listDir`/`fs.stat`/
     `term.size` não precisam de struct. O `repr` de `Any` passa a usar o
     `lox_repr_from_any` que o lowering congelado já usava: a S7b desbloqueou
     `std_test_any.lx` e a ausência do caso `Any` citava a String sem aspas (divergência
     I1 de emissor, corrigida nesta fatia). Valores devolvidos pelo host são alocados no
     heap coletado pelo próprio kernel, como antes.
  4. **Sandbox é perfil de build, também no `--emit=c`.** O compilador aceita `--sandbox`
     e baixa cada capacidade negada (`io.readFile`/`io.writeFile`, `fs.*`, `process.*`,
     `term.*`) para `lox_panic` no parêntese com `R1000` e a mensagem do tree
     (`<nome>() is not available in sandbox mode.`), capturável em `try`; o perfil entra
     pelo novo `build --sandbox` (e pelo caminho legado) e é encaminhado ao compilador e ao
     `Loxia.build`. Nenhum host silencioso: sob o perfil, a chamada emitida recusa em
     runtime exatamente como o tree/THIR. `os.exit` deixou de sair no ponto da chamada: o
     runtime lança um sinal reservado e não capturável (`E_EXIT`) pelo mesmo `longjmp` das
     exceções, de modo que os `finally` ativos de todos os frames rodam antes da saída; um
     `return`/`raise` no `finally` vence o exit, como o `SystemExit` do tree, e um `except
     Exception` não o captura. O lowering congelado e o avaliador THIR (que levanta
     `ExitSignal` e só chama o `os.exit` do host no entry) seguem o mesmo contrato; nenhuma
     ABI muda — o código pendente vive num global do runtime, não no `LoxException`
     ([#499](https://github.com/loxia-lang/loxia/issues/499)). As leituras de
     host validam UTF-8 estrito como o tree onde o panic/saída tem site: `io.readFile`
     devolve `nil` para bytes inválidos ou diretório (um diretório é erro, não arquivo
     vazio), e `io.readUtf8`/`fs.read`/`io.readLine`/`io.readAll` fazem `R1000` no
     parêntese. As duas leituras de stdin ganharam `site: true` na tabela, então o `.c`
     emitido dos casos que incluem `std/io.lx` passa a mandar o par do parêntese — a
     mudança de digest foi medida na fatia S7-followups
     ([#500](https://github.com/loxia-lang/loxia/issues/500)).
  5. **Unidades de runtime: só `regex.c` é condicional.** O “link por uso” do texto da
     [#484](https://github.com/loxia-lang/loxia/issues/484) não vira mapa capacidade→unidade:
     as unidades base (`core`, `objects`, `strings`, `containers`, `numeric`, `kernel`,
     `term`, `proc`, `digest`, `bytes`) entram sempre, no harness (`runtime_sources(regex=False)`) e no
     `build --emit=exe`; `regex.c` continua a única unidade condicional
     (ADR-0126/ADR-0131) e o C gerado já inclui `kernel_gen.h` com as declarações. A
     chave do cache de runtime hasheia todas as unidades e headers, então a decisão não
     deixa “por uso” sem dono nem muda o cache.
  6. **Medição e testes.** `make c-harness` (gcc e clang), `make test-backend`,
     `make check-fast`, `CC=/bin/false` e o teste de tabela (símbolo, site e sandbox de
     cada primitiva do kernel contra `primitives.py`) ficam verdes; `host_io.lx` é o caso
     focado e entra em `k0`. A passada única do corpus (`SLICE=S7b`, commit `ba7be3d`)
     registra **425/442 idênticos = 312 emitidos + 113 de front-end, 17 recusas, 31/31,
     0 divergências**: os 14 casos cujo primeiro `E4001` era host/std passam a emitir
     (digest_local_shadow, kernel_io, native_edges, property_failure_trace,
     std_contracts_pilot, std_contracts_property, std_framing, std_hash,
     std_hash_bytes, std_hash_sha256, std_property, std_test, std_test_any and
     std_test_hooks) e `host_io.lx` entra no total. (`std_cli`/`std_timex*` já emitiam
     desde a S7c; a lista acima é o diff de digests de `dev` para a S7b.) Cobertura
     monotônica (297 → 312 emitidos; 31 → 17 recusas). O manifesto de
     digest cobre os 312 emitidos; a correção de `io.readFile` vinda do converge é
     runtime-only e não muda o `.c` emitido (o manifesto foi reemitido e comparado:
     0/312 digests alterados), então a medição continua sendo a evidência da fatia.

- **2026-12-11 — S7d: `regex_engine.*` e a unidade Rust no emissor C (#492).** A S7d
  ([#492](https://github.com/loxia-lang/loxia/issues/492)) fecha o último construto de
  capacidade da cadeia S7 no caminho C, sem sintaxe nova, THIR v2 ou ABI nova. Decisões:
  1. **Quatro chamadas no mesmo despacho do S7b.** `regex_engine.compile(pattern, flags,
     mode)`, `find(handle, subject, start)`, `groupNames(handle)` e `free(handle)` entram
     em [`emit_host.lx`](../../loxia_core/c_backend/emit_host.lx) (símbolo
     `lox_regex_engine_*`, os quatro `site: true`), com aridade/`R1005` no parêntese depois
     de avaliar os argumentos, mensagens de validação da tabela única e retorno do THIR
     (`List[Int]`, `List[Int]?`, `List[String]`, `Nil`). `regex_engine` não é capacidade
     negada pelo sandbox (ADR-0128), então não entra em `hostSandboxDenied`.
  2. **Detecção pelo uso nomeado, nunca por texto.** O `TCall(TGet(TVar(BUILTIN
     "regex_engine"), m))` só chega ao símbolo pelo `emitGetCall`/`emitHostCall`; um
     programa sem o namespace não emite nenhum `lox_regex_engine_*`, não contém o marker e
     não paga a unidade nem o archive. O teste de tabela confere as quatro entradas contra
     `primitives.py` (símbolo, site e ausência de negação no sandbox).
  3. **Link condicional espelhando o driver congelado.** O harness F4 acrescenta `regex`
     à chave e ao diretório do cache de runtime (`runtime-<opt>[-ubsan][-regex]`), usa
     `runtime_sources(regex=True)` (base + `regex.c`) e linka
     `native_build.static_library()` (archive Rust + libs nativas) antes de `-lgc -lm`,
     como `driver._link` já fazia. `build --emit=exe` continua usando a mesma regra; o
     `build --emit=c` só emite texto, então a página
     [`docs/tech/f4-emissor.md`](../tech/f4-emissor.md) documenta o link manual (unidades,
     archive e libs). O cache de runtime hasheia as fontes/headers e, com regex, o
     `lox_regex.h`/`Cargo.lock`, então a chave não colide entre builds com e sem o motor.
  4. **Handles e determinismo (#239).** `free` é idempotente nos dois motores; handle
     fechado/desconhecido vira `R1000` no parêntese, capturável em `try`. Cada caso do
     corpus roda em processo separado (o binário C e o tree `# requires: rust` em
     subprocesso), então nenhum handle atravessa casos; o teste focado repete a execução
     no mesmo binário e compara os três canais. O orçamento do motor (10 MiB por programa,
     `max_prog_size` 100.000, `delegate_dfa_size_limit` 2 MiB em `Mode.Full`) não muda:
     `limits.lx` continua vendo `regex match limit exceeded.` como erro estável.
  5. **Medição.** A passada única (`SLICE=S7d`, código em `1afeb39`) registra
     **428/442 idênticos = 315 emitidos + 113 de front-end, 14 recusas, 31/31, 0
     divergências** — os três `std_regex/*` de `t4` saem da recusa e passam a emitir
     (`basic.lx`, `errors.lx`, `limits.lx`), então `cases_emitted` vai 312 → 315 e as
     recusas 17 → 14. O manifesto cobre os 315 emitidos. `make c-harness` roda com gcc e
     clang; as três unidades de regex são as únicas condicionais e o resto das unidades
     base continua sempre presente.

- **2026-12-11 — S7 follow-ups (#498/#499/#500).** Três lacunas declaradas no converge da
  S7b/S7c fecham juntas, sem sintaxe nova, THIR v2 ou ABI nova. Decisões:
  1. **Method value de List/Map (#498) usa o mesmo bound nativo de `Bytes`.** O emissor
     materializa um thunk por `(tipo, método)` e por site quando o panic depende do
     binding (como `slice`), com `env = {NULL, receptor}` numa célula varrida pelo GC. A
     assinatura vem do `TGet.ty` publicado pelo checker (I4): o parâmetro é boxado com
     `boxToTemp` e o `LoxValue` de retorno é desboxado com `unboxValue`, cobrindo `V?`,
     `Float` e `Any`; um retorno `Nil` vira `void`, a mesma convenção do ABI de funções.
     `pop`/`remove` ancoram o panic no token do método (o site do binding), como o tree.
     Ficam fora: `val f = Bytes.fromText` (membro de módulo nativo como valor, `E4001`) e
     a chamada de um method value com aridade diferente da publicada (o thunk não tem
     defaults; `E4001`, como em `Bytes`). O caso `container_method_values.lx` entra no
     corpus `PENDING` só por causa do `run` Python congelado, que recusa o method value
     com `E4001` (a lacuna deixa de ser um panic `R1014` em runtime), e é pinado no
     harness C.
  2. **`os.exit` desenrola os `finally` (#499).** `lox_os_exit` lança um sinal reservado e
     não capturável (`E_EXIT`) pelo mesmo `longjmp` das exceções; o desenrolar existente
     executa os `finally` de todos os frames, `return`/`raise` neles vencem o exit e o
     topo faz `fflush` + `exit(código)`. O código pendente vive num global do runtime (o
     `LoxException` não muda) e o avaliador THIR levanta `ExitSignal`, chamando o
     `os.exit` do host só no entry. `except Exception` não captura o exit.
  3. **UTF-8 estrito nas leituras de stdin (#500).** `io.readLine`/`io.readAll` ganham
     `site: true` na tabela única (o `kernel_gen.h` é regenerado), validam com
     `utf8_valid` e fazem `lox_panic` `R1000` no parêntese com a mensagem do tree. O `.c`
     emitido dos casos que incluem `std/io.lx` muda; o digest é remedido na fatia.
  4. **Medição.** A passada `SLICE=S7-followups` (código em `da3ebdc`) registra
     **432/446 idênticos = 319 emitidos + 113 de front-end, 14 recusas, 31/31, 0
     divergências**; o total vai 442 → 446 (+3 `os_exit_finally*` em `k0` e
     `container_method_values` `PENDING`) e `cases_emitted` 315 → 319. O manifesto cobre
     os 319 emitidos, incluindo o caso novo; os digests dos casos com `std/io.lx` mudaram
     com o `site: true` do #500.

- **2026-12-18 — S7e: verificação dos contratos de runtime/GC no C e fechamento da S7
  (#493).** A S7e fecha a
  [#484](https://github.com/loxia-lang/loxia/issues/484) como fatia de evidência, sem
  sintaxe, THIR v2, ABI ou mudança no C emitido; consolida o que S7b/S7c/S7d e os
  follow-ups #498/#499/#500 decidiram. Decisões:
  1. **Contratos de heap/GC no caminho C.** O harness ganha os cinco equivalentes dos
     testes do backend nativo (`128 MiB` hard cap com canal/mensagem/exit determinísticos,
     default `512 MiB` permitindo ~`140 MiB` vivos, reciclagem de strings, roots
     estáticos/objetos/fechos por ciclo e `try`/exceção), via o hook de teste
     `runtime_flags(heap_bytes=...)`; o plumbing de produto de `--max-heap` permanece na
     [#488](https://github.com/loxia-lang/loxia/issues/488) e a chave do cache de runtime
     do harness inclui `heap_bytes`. Nenhum número de política muda.
  2. **Pilha.** Os nove casos de contrato (`stack_depth_ok`, `stack_overflow`,
     `stack_overflow_caught`, `stack_overflow_finally`, `stack_methods`, `stack_ctor`,
     `stack_exception`, `stack_exception_user`, `stack_trace`) são pinados no harness C:
     10.000 ativações ok, a 10.001 é `R1015` no mesmo site/trace do tree, capturável, e o
     contador restaura no `longjmp`.
  3. **Rooting em `-O2`.** Um valor vivo (objeto, closure, containers e ciclo) atravessa
     chamadas de host que alocam e forçam GC (`io.readUtf8(0)` em laço e `time.sleep(0)`)
     e sobrevive; a varredura conservadora do Boehm basta, então `lox_keep`/
     `GC_reachable_here` **não** foi adicionado e a ausência da API interna fica
     declarada. Determinismo: `tests/test_determinism.py` passa a cobrir a emissão C, o
     display de módulo nativo/method value sem endereço e a independência de
     `PYTHONHASHSEED` do binário.
  4. **Representação e link consolidados.** O módulo nativo como valor continua o nome
     estável `const char *` com a tag `LOX_TAG_NATIVE_MODULE = 14`, display fixo
     `<native module NAME>`, igualdade por nome e truthiness explícita; o method value de
     `Bytes`/`List`/`Map` é o bound thunk com `env = {NULL, receptor}` numa célula varrida
     pelo GC, assinatura do `TGet.ty` (I4), display `<native fn>`, `signature = NULL` e
     panic no token do binding. As unidades base de runtime entram sempre; só `regex.c` é
     condicional e, com ela, entram a staticlib Rust e as libs nativas antes de `-lgc
     -lm` (ADR-0126/ADR-0131).
  5. **Contagem e bloqueados.** A lacuna canônica dos testes de recusa passa a ser o
     `for-in` de iterável de usuário (`#462`); a reclassificação do `#485` continua
     valendo. As 7 recusas declaradas restantes têm dono na tabela de bloqueados
     (`user_iterator`/`std_iter` #462; `local_any_slot_assigned_typed_use`/
     `definite_assignment_block_interface` #388/#403/#413; `local_generic_class` e
     `generic_local_function_capture_outer` sem fatia atribuída; `never_raise` pelo
     `Never` ainda não representado no backend, #513/G3). Medição única: **468/475
     idênticos = 324 emitidos + 144 de front-end, 7 recusas, 31/31, 0 divergências**; o
     manifesto de digest cobre os 324 emitidos e não mudou em relação a FIX618.

- **2026-12-18 — S8a: bootstrap stage0 → C0 → stage1 (#627).** A primeira parte da S8
  fecha o caminho de self-compile sem parser no compilador, THIR v2 ou ABI nova:
  1. **Payload compacto.** O bootstrap usa o mesmo `serialize.canonical` do
     `build --emit=c` (não o `--emit=thir` pretty): THIR v2 estrito com `source_path`
     relativo, 3.896 decls, 518 statements e 33 arquivos (~15,9 MB). O payload é temporário
     e a identidade é o digest do payload/fontes.
  2. **Cache e estágios.** `c_backend.Compiler` aceita `max_heap`, `cache_kind` e flags
     extras de identidade sem mudar o default do produto; o bootstrap usa o kind
     `c-bootstrap` com estágio, payload/fontes, heap, flags, toolchain/`cc`, unidades de
     runtime e identidade do harness na chave. O stage1 é cacheado por conteúdo (inclui o
     digest do C0) e nunca compartilha entrada com o stage0. `tools/c_bootstrap.py`
     executa o fluxo e
     `tests/test_c_bootstrap.py`/`tests/c_bootstrap_harness.py` o policiam pelo marcador
     `c_bootstrap` (serial, fora de `make check`/CI).
  3. **Heap só do bootstrap.** A medição de 2026-12-18 mostrou que 512 MiB falha no parse
     do JSON compacto; 577 MiB ainda falha e 578 MiB completa localmente. O bootstrap usa
     1 GiB como override embutido no stage0 e no runtime linkado do stage1/stage2; o
     default continua 512 MiB e a política de produto fica na #488. O ponto exato do OOM
     do Boehm não é determinístico; os números são evidência.
  4. **Verificação.** C0 passa `-fsyntax-only -Wall -Wextra -Wconversion -Werror` em gcc e
     clang, UBSan e o diferencial `-O0`/`-O2`; stage1 executa o payload duas vezes e emite
     o mesmo C (digest do C0). O self-compile não expôs `E4001`/`E4002` acidental nem C
     inválido, e o emissor/runtime/backend Python não mudaram; por isso não há
     `make c-measure` da S8a. O clang 23 local tem um `unused-but-set-global` novo para
     slots de função de módulo não usados; o CI usa clang 14 e o C0 continua C11 válido.
     S8b ainda deve produzir o stage2 e provar a equivalência sobre o corpus.

- **2026-12-18 — S8b: stage2 e equivalência comportamental (#629).** A segunda parte da S8
  fecha o bootstrap de três estágios sem decisão nova de linguagem, parser, THIR v2 ou ABI:
  1. **stage2.** O stage1 compila o payload canônico do compilador e emite C1 (mesmo digest
     do C0); o stage2 é C1 compilado/linkado com o runtime e o teto de 1 GiB, cacheado por
     conteúdo com `stage=stage2` (digest do C1, payload/fontes, heap, flags, toolchain/`cc`,
     runtime, harness e regex). stage1 e stage2 usam chaves/diretórios distintos e cada um
     emite o digest do C0 duas vezes; o kind do produto e o default de 512 MiB não mudam.
  2. **Equivalência.** O harness gera o THIR v2 estrito de cada caso do corpus pelo mesmo
     caminho de `build --emit=c` (path relativo, módulo raiz do caso) e classifica os 144
     casos de front-end como `front_end`: 135 são barrados pelo front estrito sem payload e
     9 são `COMPILE_ERRORS` lowerable que chegam ao emissor e recusam com `E4001` (nunca
     contam como recusa declarada). Para os 331 casos emitidos/recusa (340 payloads com os
     9 de front-end), compara stage0/stage1/stage2 nos três canais (C emitido/ausência,
     stdout, stderr, exit): 324 emitidos com o digest do manifesto + as 7 recusas
     declaradas (com dono), sem `E4001`/`E4002` acidental. Um bloco fixo de 10 payloads de
     recusa/erro (`E4001`/`E4002`, `--diagnostics short` passado ao compilador e arquivo
     ausente) também é comparado nos três estágios. Os binários gerados pelo C do stage1 e
     do stage2 (648) são compilados com o heap default do produto, `-O2`, e comparados ao
     tree-walk nos três canais (I1).
  3. **Evidência.** A medição local de 2026-12-18: 475 casos = 324 emitidos + 144 de
     front-end + 7 recusas declaradas, 10 payloads de protocolo, 648 binários, 0
     divergências, 31/31 construtos; `corpus_hash=2bde6100…`, digest de equivalência
     `08ca5737…`; stage2 ~2,63 s / `peak_rss_kb=535512`, passada de equivalência ~125,8 s
     e `peak_rss_kb=115016` nas invocações por caso. O resumo do gate imprime só contagens/digests;
   RSS/tempo ficam em `--measure`. Nenhum arquivo de emissor, runtime, THIR, ABI ou
   backend Python mudou; o ledger/manifesto da S7 continuam sendo a medição vigente e não
   há `c-measure` da S8b. O fechamento documental e o status final ficam para a S8c.

- **2026-12-18 — S8c: fechamento da S8 e status final (#631).** A terceira parte da S8
  consolida a evidência no estado merged de S8a/S8b e não toma decisão nova de linguagem:
  `uv run python tools/c_bootstrap.py --measure` e `make c-bootstrap` reproduzem o payload
  `2f484ba0…` (3.896 decls, 518 statements, 33 arquivos), C0/C1/stage1/stage2
  `36eec694…` (6.130.202 bytes), os três estágios com `stage1 stage1-repeat stage2
  stage2-repeat O0 ubsan` emitindo o mesmo C, e a suíte de equivalência classificando **475
  casos = 324 emitidos + 144 front-end + 7 recusas declaradas** (os estágios são comparados
  nos 331 emitidos/recusa, 340 payloads, e nos 10 payloads de protocolo `E4001`/`E4002`),
  648 binários contra o tree (I1), 31/31 construtos, 0 divergências (`corpus_hash=2bde6100…`,
  digest `08ca5737…`). A medição volátil local ficou em stage0 ~10,19 s /
  `peak_rss_kb=710828`, stage1 ~2,90 s / `542648`, stage2 ~2,77 s / `534400`, `-O0` ~4,70 s
  / `624252`, UBSan ~3,40 s / `528848` e equivalência ~129,49 s /
  `peak_rss_kb=115092`; o resumo determinístico imprime só contagens/digests. Nenhum
  arquivo de emissor, runtime, THIR, ABI, backend Python ou ferramenta de bootstrap mudou;
  o gate `make c-bootstrap` passou 18 testes em 236,38 s locais (duração volátil).
  O ledger/manifesto da S7 permanecem a medição vigente (468/475 = 324 emitidos + 144
  front-end, 7 recusas declaradas com dono, 31/31 construtos) e não há
  `c-measure`/`c-harness` da S8c. O default do produto continua 512 MiB, o teto de 1 GiB é
  só do bootstrap e a [#488](https://github.com/loxia-lang/loxia/issues/488) segue dona da
  política/perfis/`off`/plumbing de `--max-heap`. A S8 fecha a
  [#626](https://github.com/loxia-lang/loxia/issues/626); a S9
  ([#632](https://github.com/loxia-lang/loxia/issues/632)) assume G1–G4/G5, o default no
  G3, o ledger/status final, os docs de freeze e a remoção do G5, mantendo a
  [#338](https://github.com/loxia-lang/loxia/issues/338) aberta até o G5. Não há mudança
  observável de linguagem: `docs/spec/` fica **no-change**.

- **2026-12-18 — S9-634: slot `Any` com atribuição definitiva no emissor C (#634).** O
  emissor C alinha-se ao lowering de referência depois de #512: `var x: T` sem
  inicializador continua um slot `Any` (o zero é `nil`), mas não nasce mais com a marca
  `uninitializedAny`; o checker prova a atribuição definitiva (`E3029`,
  ADR-0174/ADR-0175) em todos os escopos, então a leitura tipada desembala o slot pelo
  `ty` de fluxo publicado pelo checker (I4) sem `E4001`. A marca defensiva só escala em
  cópia/atribuição de um valor que já a carregue e nunca limpa (um clear léxico seria
  unsound, #412); `T?`/`Any` sem inicializador continuam lendo `nil` dinamicamente. Sem
  THIR v2, ABI, sintaxe ou regra de tipo nova no backend.
  `local_any_slot_assigned_typed_use.lx` e `definite_assignment_block_interface.lx`
  saem de `DECLARED_REFUSALS` e emitem idênticos ao tree nos três canais (C do
  stage1/stage2, `-O0`/`-O2`/UBSan); o mesmo vale para globais de topo atribuídos
  (`var g: Int; g = 5; take(g)`) e para a redeclaração global, com regressão no C
  harness; as recusas declaradas caem de 7 para 5. Medição
  única: **470/475 idênticos = 326 emitidos + 144 de front-end, 5 recusas, 31/31, 0
  divergências** (`corpus_hash=2bde6100…`); o manifesto ganha os dois digests novos e
  muda quatro casos emitidos cuja leitura tipada passou a desembalar
  (`local_definite_assignment`, `local_var_uninitialized_int`,
  `global_redeclare_annotation`, `global_redeclare_no_init`). O bootstrap reproduz
  payload `bab9a4b3…` (3.896 decls, 518 statements, 33 arquivos), C0/C1/stage1/stage2
  `ed755255…` (6.130.623 bytes), 475 casos = 326 emitidos + 144 front-end + 5 recusas,
  652 binários, 10 payloads de protocolo, digest de equivalência `5cddcf13…`.

- **2026-12-19 — S9-462: `for-in` de iterável de usuário no emissor C (#462).** Fecha a
  segunda metade da #462 sem THIR v2, ABI, sintaxe ou regra de tipo nova no backend:
  `emitForInstance` resolve `iter()` pelo tipo estático publicado (classe, interface,
  default ou instância genérica já monomorfizada), executa `next() -> T?` na condição do
  laço, encerra no `nil` sem panic e desembala o payload opcional por
  `optionalPlainValue` preservando o tipo presente; o binding ganha slot ou célula nova
  por iteração, `break`/`continue` usam os labels do laço com a mesma profundidade de
  cleanup dos outros `for-in`, e o call site de `iter()`/`next()` é o token do binding,
  como no tree. O lowering Python de referência recebeu a pilha de laço que faltava em
  `_for_instance` (correção de regressão: `break`/`continue` em iterador de usuário não
  rebaixavam). Uma união escalar nilável em `next()` (`Int | String | Nil`) colapsa para a
  caixa `Any`: o `nil` é checado pela tag `LOX_TAG_NIL` e o payload segue na caixa, sem
  `E4002` (achado do converge). `user_iterator.lx` e `std_iter.lx` saem de `DECLARED_REFUSALS` e emitem
  idênticos ao tree nos três canais (C do stage1/stage2, `-O0`/`-O2`/UBSan); o caso focado
  `tests/c_backend/user_iterable_control.lx` pina `break`/`continue`, laços aninhados e
  captura por iteração; a lacuna canônica dos testes de recusa passa a ser a classe
  genérica local (`local_generic_class.lx`, #636). As recusas declaradas caem de 5 para 3.
  Medição única: **472/475 idênticos = 328 emitidos + 144 de front-end, 3 recusas, 31/31,
  0 divergências** (`corpus_hash=2bde6100…`); o manifesto ganha os digests novos de
  `std_iter.lx`/`user_iterator.lx`. O bootstrap reproduz payload `7a000f39…` (3.913 decls,
  519 statements, 33 arquivos), C0/C1/stage1/stage2 `98583304…` (6.171.609 bytes), 475
  casos = 328 emitidos + 144 front-end + 3 recusas, 656 binários, 10 payloads de protocolo,
  digest de equivalência `223b7fe1…`.
- **2026-12-19 — S9-635: `Never` representado no emissor C (#635).** Fecha a última recusa
  de tipo sem THIR v2, ABI, sintaxe ou regra de tipo nova no backend: o tipo bottom
  `Never` (contrato raise-only, #513) ganha `neverType()` em `c_type.lx` — `void` com kind
  distinto `never` — mapeado por `cTypeOf`; `emitClosureCall` termina o bloco com
  `/* never returns */` depois de uma chamada `-> Never` (sem valor de retorno nem fluxo
  posterior, impedindo código inalcançável e valor inventado no call site), `emitVarStmt`
  pula a escrita do slot quando o inicializador é `Never` e emite uma referência `(void)` ao
  slot (o `uses` do corpo cobre só locais; um global sem leitura cairia em
  `-Werror=unused-variable`) e `coerce` devolve o zero da representação alvo para `Never`. O tipo `Never` usa a caixa dinâmica como placeholder inerte de armazenamento em slots/parâmetros/campos genéricos; todos os emissores de chamada (closure, método, interface, genérico e opcional) terminam o bloco e devolvem `never`, `coerce` devolve o zero da representação alvo e os consumidores (atribuição/retorno/argumento/campo, builtins, controle, match e indexação) propagam a divergência sem inventar valor nem emitir C inválido. Os caminhos ficam pinados por `never_edges.lx` (45 cenários capturados, incluindo método/interface/genérico/lambda, parâmetros/campos `Never`, `Box[Never]`, builtins e controle), `never_global_inferred.lx` e `never_global_annotated.lx`; `never_nested_call.lx` pina a divergência aninhada.  O call site do
  `raise` é preservado (R1010 no sítio do `raise`, trace `at boom`). `never_raise.lx` sai de
  `DECLARED_REFUSALS` e emite idêntico ao tree nos três canais (C do stage1/stage2,
  `-O0`/`-O2`/UBSan); o fixture focado `tests/c_backend/never_nested_call.lx` pina a
  divergência aninhada (`boom` chamada de `useIt`). A aresta `Never?`/callee opcional é coberta em `never_edges.lx`. As recusas
  declaradas caem de 3 para 2 (classe genérica local #636 e captura de função genérica
  local #637). Medição única: **473/475 idênticos = 329 emitidos + 144 de front-end, 2
  recusas, 31/31, 0 divergências** (`corpus_hash=2bde6100…` — o fixture fica em
  `tests/c_backend/`, fora do hash do corpus). O bootstrap reproduz payload `adfcd056…`
  (3.955 decls, 527 statements, 33 arquivos), C0/C1/stage1/stage2 `6e989f4d…` (6.386.927
  bytes), 475 casos = 329 emitidos + 144 front-end + 2 recusas, 658 binários, 10 payloads de
  protocolo, digest de equivalência `5a62e7fa…`. O backend Python congelado de `run`
  continua recusando o tipo com `E4001` até o G3 (ADR-0173); `never_raise.lx` segue
  `PENDING`.

## Referências

- [#338](https://github.com/loxia-lang/loxia/issues/338) — F4 e as fatias S1–S9.
- [#390](https://github.com/loxia-lang/loxia/issues/390) — ABI sem fonte única (vira entregável do S2).
- [#389](https://github.com/loxia-lang/loxia/issues/389) — THIR v1 sem bump (contrato de entrada).
- [#387](https://github.com/loxia-lang/loxia/issues/387), [#388](https://github.com/loxia-lang/loxia/issues/388),
  [#386](https://github.com/loxia-lang/loxia/issues/386), [#384](https://github.com/loxia-lang/loxia/issues/384),
  [#385](https://github.com/loxia-lang/loxia/issues/385) — divergências anteriores ao congelamento.
- [#393](https://github.com/loxia-lang/loxia/issues/393) — auditoria estrutural (lente F4).
- [`docs/plano-de-motores.md`](../plano-de-motores.md), [ADR-0149](0149-motores-primarios-thir-e-congelamento.md).
