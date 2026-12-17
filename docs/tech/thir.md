---
sources:
  - loxia_core/thir/**
  - loxia_core/semantics/thir_build.py
  - loxia_core/frontend/spans.py
  - loxia/engine.py
  - loxia/cli_args.py
  - schema/thir-v[0-9]*.json
  - schema/thir-versions.json
  - tools/thir_schema.py
  - tools/thir_snapshot.py
  - tests/thir/manifest.json
  - tests/thir_support.py
  - tests/test_thir.py
  - tests/test_thir_docs.py
  - tests/test_thir_serialization.py
  - tests/test_thir_schema.py
  - tests/test_thir_snapshot.py
  - tests/test_thir_verify.py
  - tests/test_lowering_ll.py
  - tests/ll/manifest.json
  - tools/lowering_snapshot.py
---

# THIR — a árvore tipada entre o checker e os motores

O THIR é o eixo do programa de motores ([ADR-0149](../adr/0149-motores-primarios-thir-e-congelamento.md) §2):
uma árvore **tipada e resolvida** que carrega a decisão semântica uma vez só (sem `Grouping`;
o açúcar de controle fica explícito por decisão, não por adiamento
([ADR-0156](../adr/0156-sem-desugaring-no-thir.md)), ver §O que o THIR não carrega). O AST
continua existindo para tooling (formatter, LSP, `ast_json`); o THIR é o que o lowering (F2) e
o THIR eval (F3) consomem.

```
source .lx
   │ front
   ▼
AST ─────────────► ast_json (tooling/LSP/formatter)
   │ checker (dona dos tipos)
   ▼
THIR ────────────► JSON v2 (snapshot/contrato entre build-time e runtime)
   ├─ lowering   → control IR → LLVM → binário
   └─ THIR eval  → efeitos (--interpret, --engine=thir)       [F3]
```

O THIR **não** é CFG nem SSA. Se um construto precisar de fluxo (phi, blocos, cleanup),
ele desce para a [IR de controle](control-ir.md) — esse é o sinal de que o THIR está no
lugar certo.

## O que o modelo carrega

| Campo | Onde | Por quê |
| --- | --- | --- |
| `ty` (fluxo) | todo `TExpr` | narrowings: `if (x != nil)` estreita o **uso**, não a declaração |
| `storage_ty` | todo `TExpr` | tipo declarado/sem narrowing (ADR-0045) |
| `span` | todo nó de expressão/statement/padrão/declaração | diagnóstico e stack trace no ponto certo (ADR-0075/0089); `TModule` e `TInstance` não têm site próprio |
| `op_span` | todo operador (`TUnary`/`TBinary`/`TLogical`/`TIs`/`TAs`/`TRange`) | span **do token do operador** (não do operando): é o site de erro/panic que o motor emite; sem ele o `.ll` mudaria de byte |
| `Ref` | `TVar`/`TAssign`/`TThis`/`TSuper` | binding resolvido; nada de busca por nome no motor |
| `Decl.cell` | `Decl` | o binding é célula compartilhada (ADR-0046) |
| `TFunction.captures` | função/lambda | o `env` que o motor monta, em ordem canônica |
| `TInstance` | `TCall`/módulo | site genérico já inferido; monomorfização é do backend |
| `type_params` | `TFunction`/`TClass`/`TEnum`/`GenericFnTy` | testemunhas `TyVar` (nome/id/bounds) que o checker ligou aos parâmetros de tipo da declaração; o verificador confere a identidade (#601) |

### Bindings

Um `Ref` responde “onde este nome vive”, e só isso:

| `Storage` | Significado | Como o motor acha |
| --- | --- | --- |
| `LOCAL` | frame da função corrente | slot do `Decl` no frame |
| `CAPTURE` | célula carregada no `env` | índice do `Decl` em `TFunction.captures` |
| `GLOBAL` | escopo de topo | slot global do `Decl` |
| `BUILTIN` | nome pré-declarado sem declaração no fonte | pelo nome (kernel, namespace nativo, enum/classe de prelude) |
| `UNRESOLVED` | nome inexistente | o `--check` já reportou; vira panic site |

`BUILTIN` cobre `print`, `len`, `Int`, `math`, `Result`, `Exception` e afins: o checker os
declara no escopo global (`Checker.global_scope`), não há `Decl` no programa. Confundir
`BUILTIN` com `UNRESOLVED` seria transformar `print(1)` em panic site — foi assim que a
revisão da fatia 1 pegou o bug.

O lowering materializa o contrato: `_scopes`/`_captures` são `dict[DeclId, Binding]` e
`_globals` é `dict[DeclId | SyntheticKey, Binding]`; `_lookup`/`_replace_binding` usam
`Ref.decl`, nunca o nome. `SyntheticKey` cobre classe de prelude (`Exception`/`RuntimeError`)
e instanciação genérica, que não têm `Decl` de fonte. Nome `BUILTIN` de função/native não
ganha slot de variável; classe `BUILTIN` entra em `_class_keys` só para achar o
`SyntheticKey`. `tests/test_thir_boundary.py` policia os tipos dos frames e as duas funções.

Redeclaração top-level de `val`/`var` reusa o `Decl` (um slot só, como no interpretador) e o
`Decl.span` acompanha a **última** declaração; por isso o manifesto THIR muda para os dois
casos de redeclaração, não só para o `val` que falha com R1009.

A ordem de `captures` é **canônica: por nome**. Dois produtores independentes (o Python de
hoje e o checker em Loxia da F6) chegam ao mesmo índice, e o snapshot não muda por causa de
ordem de travessia. Nome repetido na mesma função é ambiguidade de `env`: o produtor falha em
vez de escolher.

Função genérica **não é valor** em runtime (o checker recusa usá-la como valor): o nome dela
não entra em `captures`; a chamada é monomorfizada pelo `Decl` (inclusive quando a função é
local e a chamada está dentro de uma closure).

Função genérica que **captura variável externa** ainda é gap declarado do backend: a chamada
é recusada com `E4001 ... not supported by the backend yet` e o caso vive em `PENDING`.

Refs a função genérica — inclusive local, para não virar captura — usam `Storage.GLOBAL`:
é exceção deliberada, porque não existe slot global; o consumidor resolve a chamada pelo
`Decl`. No THIR eval o valor da declaração fica no frame da ativação e o `Ref.decl` sobe a
cadeia lexical de frames (o `Ref` não carrega `depth`); a função genérica local que captura
variável externa continua sendo lacuna declarada do **backend**, mas o avaliador a executa.

`Ref` não carrega `depth`. O `depth` do resolver existia para o motor caminhar o encadeamento
de escopos; com captura explícita por função, o encadeamento já está resolvido na lista.

### Declarações e IDs

Toda declaração ganha um `DeclId` inteiro. A ordem é determinística mas não é
simplesmente a ordem do fonte: primeiro vêm as declarações de **topo** que o checker
pré-declara (`fn`, `class`, `interface`, `enum`, na ordem do arquivo), depois o restante na
ordem de visita (parâmetros, `val`/`var`, lambdas, padrões, `this`, métodos). Os ids
identificam bindings, funções, classes, interfaces, enums, lambdas e `this` — é o que
substitui `dict[Expr, Ty]` e `id(statement)`. Ids são estáveis **entre execuções** (mesma
entrada ⇒ mesmos ids), não entre edições: mudar a ordem de declaração renumera, e isso
aparece no diff do snapshot — que é o comportamento desejado para um contrato revisável.

## Nós

### Expressões

| Nó | Substitui | Observação |
| --- | --- | --- |
| `TConst` | `Literal` | valor + tipo; `nil` é `None` |
| `TInterp` | `InterpolatedString` | partes literais e expressões |
| `TList` / `TMap` / `TTuple` | literais de container | ordem do fonte preservada |
| `TRange` | `Range` | `a..b` meio-aberto (ADR-0007); `op_span` do `..` |
| `TUnary` / `TBinary` / `TLogical` | operadores | `op` + `op_span` (site do panic) |
| `TConditional` | ternário | explícito na v2 |
| `TVar` / `TAssign` | `Variable` / `Assign` | `Ref` resolvido |
| `TCall` | `Call` | `paren_span` é o site de erro; `instance`/`class_instance` |
| `TGet` / `TSet` | acesso a campo | `optional` preservado |
| `TIndex` / `TIndexSet` | indexação | |
| `TThis` / `TSuper` | receptor | `super` leva o `Ref` do `this` léxico |
| `TIs` / `TAs` | teste/conversão | `op_span` do `is`/`as` (site do `R1011`) |
| `TMatch` | `Match` | arms com bindings próprios |
| `TMatchArm` | arm | `pattern` + `body` + `span` |
| `TPattern` | padrão | base de `TVariantPattern`, `TWildcardPattern`, `TLiteralPattern` |
| `TLambda` | lambda | `TFunction` aninhada |

`Grouping` **não** sobrevive: parênteses são sintaxe. `ErrorExpr`/`ErrorStmt` também não —
árvore recuperada não compila.

### Statements

`TStmt` é a base (só `span`). `TExprStmt`, `TVarStmt`, `TDestructureStmt`, `TBlock`, `TIf`, `TWhile`, `TForIn`, `TFnDecl`,
`TReturn`, `TBreak`, `TContinue`, `TClassDecl`, `TInterfaceDecl`, `TEnumDecl`, `TTry`,
`TRaise`, `TTypeAlias`.

`TDestructureStmt` carrega o **padrão**, não uma lista achatada: `TDestructurePattern` é a
base de `TNamePattern` (um nome) e `TTuplePattern` (grupo), e o aninhamento de
`val (a, (b, c))` é significativo — o motor desestrutura por posição. O tipo de cada nome é o
do **elemento**, distribuído a partir da anotação ou do tipo do inicializador; copiar a
anotação da tupla para todos os nomes daria representação errada.

O `Decl` do `TForIn` é um só: a declaração é estática. O ambiente novo por iteração (para a
closure ver o valor daquela volta) é decisão do motor, não do contrato.

`Import` não aparece: o loader o resolve antes do checkout.

### Módulo e declarações

`TModule` é a raiz: `statements`, `decls`, `instances`, `type_aliases`, `entry` e
`schema_version`. `TFunction` (função, método ou lambda; `abstract` distingue assinatura de
interface de default de corpo vazio), `TParam`, `TCapture`, `TField`, `TClass`,
`TInterface`, `TEnum`, `TEnumVariant`, `THandler`, `Decl`.

## O que o THIR **não** carrega

Estas são decisões explícitas, não esquecimentos:

- **nada de alvo**: nem valor de LLVM, nem offset, nem slot, nem bitmap. O layout de classe e
  de frame é derivado pelo motor a partir dos `Decl`/`TClass` (emenda da F2 ao ADR-0149 §2).
- **nada de desugaring de controle**: `for-in`, `match` (e os padrões), `?:`, `??`, `?.` e
  interpolação continuam explícitos — **decisão final, não adiamento**
  ([ADR-0156](../adr/0156-sem-desugaring-no-thir.md)). Desugar fixaria uma estratégia de
  lowering para todos os motores e exigiria tipos/builtins que a linguagem não tem (iterador,
  teste de variante, `stringify` de linguagem): `match` não tem expressão “é a variante V”
  (o payload só existe como binding), `for-in` usaria `nil` como sentinela e perderia os
  *version checks* de `List`/`Map`, e o backend deixaria de especializar o loop por tipo
  (`for i in 0..n` viraria iterador alocado). O THIR eval avalia o nó; o lowering especializa.
- **nada de resolução de alvo de chamada**: `kernel`, método de classe, closure e classe
  continuam sendo distinguidos pelo lowering. Isso é dívida declarada da v2, não contrato.
- **nada de CFG**: sem blocos, phi ou cleanup. Quem precisa disso é a IR de controle.

## Produtor

`loxia_core/semantics/thir_build.py::build_thir(statements, artifacts, ...)` é o **único**
leitor de `CheckArtifacts`, o objeto congelado que o checker publica com as tabelas por
identidade de nó (`types`, `flow_types`, instanciações genéricas, aliases, tipos de função
e entry). A engine o entrega como `result.artifacts` do `CheckResult` (CHK-ARQ.3/#526).
Ele não infere tipo: copia a decisão do checker (I4). Lacuna de entrada vira
`ty is None`, nunca um tipo inventado. O contrato é um objeto só (CHK-ARQ.1): antes eram
nove `kwargs` soltos e nada impedia outro consumidor de ler uma tabela do checker.

Nomes que o checker pré-declara sem `Decl` no fonte (builtins, namespaces nativos) viram
`BUILTIN`; referências para frente de topo (`fn a` que chama `fn b` declarada depois) são
resolvidas por uma pré-declaração de top-level que espelha o checker — sem ela, um programa
check-limpo nasceria cheio de `UNRESOLVED` e o motor emitiria panic sites falsos.
`tests/test_thir.py` policia os dois casos e exige **zero** `UNRESOLVED` no corpus declarado.

As declarações genéricas também publicam as **testemunhas** dos parâmetros de tipo: o
checker registra em `CheckArtifacts.type_param_witnesses` os `TyVar` (nome/id/bounds) que
`_declare_type_params` criou para cada `fn`/`class`/`enum`, e o produtor os copia para
`TFunction`/`TClass`/`TEnum.type_params`. Uma instanciação de chamada publica o argumento
de tipo já substituído até a testemunha canônica (nunca o id transitório da inferência),
para que a tabela de instâncias e as chamadas casem por identidade com a declaração.

Escopo e captura seguem a mesma regra do antigo `captures` do backend (ADR-0046), agora num
lugar só: declaração no escopo de topo é `GLOBAL`, declaração interna é `LOCAL` da unidade
dona, uso de fora é `CAPTURE`, e binding capturado vira `cell`. Com o lowering já consumindo o
THIR, não há segunda implementação a comparar: a equivalência é policiada pelo gate `.ll`
byte a byte e por `tests/test_captures.py`, que fixa captura/célula no produtor.

## Verificador (CHK-HRD.4)

`loxia_core/thir/verify.py` é o passe de verificação do contrato, **fora do caminho de
produção**: `verify_thir(module)` levanta `ThirVerificationError` com todos os
`ThirProblem` (código, nó/campo e mensagem) e `collect_problems(module)` devolve a
tupla sem levantar. É diagnóstico interno de teste/debug — nunca um erro de tipo do
usuário nem uma recusa silenciosa. Nenhum comando, o lowering ou o avaliador o chama;
os testes (`tests/test_thir_verify.py`) o invocam explicitamente sobre o corpus aceito
(`LEVELS`), os módulos `std/` e `examples/`.

O que o passe prova:

- **totalidade das tabelas**: `schema_version`; ids de `Decl` únicos e sequenciais; todo
  `DeclId`/`FnId` referenciado (`Decl`, `Ref`, parâmetros, campos, capturas, handlers,
  padrões, `entry` e `TFunction.id`) existe e tem o `DeclKind` esperado; toda declaração
  de função/lambda tem `TFunction` e todo `FnId` é único; o `entry` aponta para o `main`
  de topo quando existe;
- **capturas**: `TFunction.captures` em ordem canônica (nome), sem duplicata, com
  declaração existente, mesmo nome e `Decl.cell`; todo `Ref` `CAPTURE` está nas capturas
  da função onde aparece; toda declaração `cell` é capturada por alguém; e a cadeia de
  capturas é fechada — toda unidade intermediária entre a dona do `Decl` e o uso também
  carrega a captura;
- **tipos**: nenhum `LiteralSetTy`/`CastViewTy` (internos do checker), nenhum
  `Prim("<error>")` e nenhum primitivo desconhecido; `Decl.ty` (exceto bindings `PATTERN`
  dentro de função genérica, conferidos no escopo), `TIs.test_type`, `TAs.target_type` e
  `type_aliases` são fechados (sem `TyVar`); `TParam.ty`, `TField.ty`, `TFunction.ret_ty`
  e `TEnumVariant.payload` aceitam `TyVar` só quando a identidade casa com uma testemunha
  do escopo;
- **testemunhas de tipo e escopo de `TyVar`**: `TFunction`/`TClass`/`TEnum`/`GenericFnTy`
  carregam `type_params: tuple[TyVar, ...]`; o escopo mapeia nome → testemunha e um `TyVar`
  com o mesmo nome e id/bounds diferentes falha com `type-param-mismatch` (id/bounds
  esperados e encontrados na mensagem). O escopo flui para corpo/assinatura de
  `TFunction`, campos/métodos de `TClass`, payloads de `TEnum` e lambdas (`TLambda` cujo
  tipo é `GenericFnTy` usa as testemunhas do próprio esquema). `GenericFnTy.fn` é conferido
  no escopo dos próprios `type_params`; uma chamada cujo `GenericFnTy` aponta para uma
  declaração de função/enum tem as testemunhas confrontadas com as da declaração (inclusive
  referências para frente, validadas no fim da travessia);
- **forma**: campos `Ty` obrigatórios não aceitam `None`, `Ref.storage` é um `Storage`,
  `type_params` são tuplas de `TyVar` bem formados (nome não vazio, id inteiro não-bool,
  bounds tupla de strings não vazias) com nomes únicos; um `TyVar` malformado no corpo vira
  `malformed-type-var`, e um THIR malformado vira `ThirProblem` em vez de traceback;
- **instanciações**: todo `TInstance` de chamada está em `module.instances`; em contexto
  concreto os argumentos são ground; a tabela global não tem duplicata, está na ordem
  canônica e um `TyVar` ali só passa se casar por igualdade exata (nome/id/bounds) com uma
  testemunha de declaração genérica (ou de esquema `GenericFnTy`) do módulo e a instância
  for referenciada por uma `TCall`.

`KNOWN_TY_CLASSES` é o registro exaustivo de variantes de `Ty` que o verificador
classifica; `tests/test_thir_verify.py` confronta-o com todas as subclasses concretas em
`frontend/ty.py`, então um tipo novo não pode ficar sem tratamento. O mesmo teste recusa
imports (estáticos absolutos/relativos e dinâmicos reconhecidos) de
`loxia_core.thir.verify` por `loxia_core/` ou `loxia/` (produção), garantindo o custo zero
fora dos testes.

## Determinismo (I3)

- ids atribuídos na pré-declaração de topo e depois na ordem de visita do fonte; nenhuma
  ordem de `set`/`dict` vaza — `TModule.instances` é ordenada por `(nome, display dos argumentos)`
  porque o checker entrega as classes genéricas num `set`;
- capturas em ordem canônica por nome;
- `type_aliases` ordenados por nome;
- spans vêm dos tokens, sem caminho absoluto inventado (o arquivo é o de exibição);
- construir duas vezes a partir da mesma árvore produz módulos **iguais**.

## Serialização (JSON v2)

`loxia_core/thir/serialize.py` é a única implementação do formato: `to_payload`/`from_payload`,
`dumps` (legível, para revisão) e `canonical` (compacto e ordenado, para hash).

```text
{"k":"TModule","schema_version":2,"source_path":"tests/cases/x.lx","entry":3,
 "decls":[{"k":"Decl","id":1,"name":"x","ty":{"k":"prim","name":"Int"}, ...}],
 "instances":[{"k":"TInstance","name":"Box","type_args":[...]}],
 "type_aliases":[],
 "statements":[{"k":"TFnDecl","fn":{...}}]}
```

- **Todo registro tem `k`** com o nome da classe (`TBinary`, `Decl`, `Ref`), e campos com o
  nome do dataclass. Enums (`Storage`, `DeclKind`, `TokenType`) viram o nome
  (`"CAPTURE"`, `"MINUS"`).
- **`Ty` é estruturado, não `display()`**: `{"k":"list","element":{"k":"prim","name":"Int"}}`.
  Um motor não deve precisar de um parser de tipo para ler o contrato; `display()` continua
  sendo a forma de diagnóstico (ADR-0129), não a de máquina.
- **`TClass`/`TField` não carregam layout** (ADR-0154); `ClassTy.token` (posição no fonte)
  não é serializado — não é semântica.
- **Versão**: `schema_version` viaja no topo e só muda em quebra; `from_payload` recusa
  versão desconhecida. O schema versionado é `schema/thir-v{versão}.json`, gerado do modelo
  por `tools/thir_schema.py` (`make thir-schema`) e validado com `jsonschema` nos casos de
  contrato — o campo é `const` da versão, então o próprio schema recusa outra versão.
- **Lock por versão** (#389): `schema/thir-versions.json` guarda o sha256 de cada
  `schema/thir-vN.json`. `make thir-schema` recusa regravar uma versão já travada e manda
  incrementar `THIR_SCHEMA_VERSION`; também recusa re-travar uma versão cujo arquivo já
  existe — apagar o lock não é bump. `tools/thir_schema.py --check` e
  `tests/test_thir_schema.py` falham se o schema gerado divergir do lock, se um arquivo
  congelado for alterado, se houver versão futura/órfã ou se o lock estiver ausente/ilegível.
  É o gate que faltava quando a v1 foi declarada congelada.
- **v1 re-congelada em 2026-12-02** (#389): o congelamento de 2026-11-28 (`274a9eb`) foi
  declarativo — `TVarStmt.name_span` (#352) e `TVarStmt.mutable` (#355) entraram depois sem
  bump, porque não existia gate. A v1 nunca teve consumidor persistido: `--emit=thir` escreve
  em stdout e `run --engine=thir` lê um arquivo temporário da mesma invocação
  ([ADR-0157](../adr/0157-invocacao-e-distribuicao-do-thir-eval.md)), sem artefato entre
  execuções. Por isso a v1 é re-congelada **com** esses campos como o formato canônico a
  partir daqui, em vez de virar v2 para uma forma que ninguém leu
  ([ADR-0154](../adr/0154-fronteira-do-thir.md), emenda de 2026-12-02). Qualquer mudança no
  documento do schema — campo, tipo ou nó — é **v2+**; o schema tem
  `additionalProperties: false` e o decoder recusa campo desconhecido, então não existe
  extensão compatível dentro da mesma versão. O bump não é só o número:
  `loxia_core/thir_eval/main.lx` fixa a versão que o avaliador aceita e os testes que pinam
  a versão corrente precisam acompanhar; `test_thir_eval_supported_version_matches_the_model` e
  `test_every_published_version_is_locked_and_frozen` falham no CI se um dos dois lados
  ficar para trás. **v2 é evolução de schema, não desugaring**
  ([ADR-0156](../adr/0156-sem-desugaring-no-thir.md)).
- **v2 (2026-12-17, #601)**: `TFunction.type_params`, `TClass.type_params` e
  `TEnum.type_params` deixam de ser `tuple[str, ...]` e passam a `tuple[TyVar, ...]`, com
  as testemunhas (nome/id/bounds) que o checker ligou a cada parâmetro; `GenericFnTy.type_params`
  já carregava `TyVar`. O verificador confere a identidade em corpo, assinatura, tabela de
  instâncias e chamadas; `schema/thir-v2.json` é a nova forma congelada e a v1 permanece
  intacta em `schema/thir-v1.json`. O avaliador THIR e o compilador C aceitam
  `schema_version == 2`; `tests/thir/manifest.json` foi regerado.
- **Determinismo**: `sort_keys` em todo objeto, listas na ordem canônica do modelo, nada de
  `set`/`dict` derivado. O mesmo programa produz os mesmos bytes, inclusive entre processos
  com `PYTHONHASHSEED` diferentes (`tests/test_thir_serialization.py`).
- **Caminhos**: `source_path` e `span.file` são o caminho de exibição (o que o CLI recebeu).
  O consumidor não deve passar caminho absoluto: o snapshot e o I3 vivem de caminho relativo.

### Snapshot

`tests/thir/manifest.json` guarda o sha256 da forma canônica do THIR de cada caso do corpus
declarado; `tools/thir_snapshot.py --check` (e o teste de corpus) recusam divergência.
Atualizar é revisão consciente: `make thir-snapshot` regrava e o diff de hashes diz
exatamente quais casos o contrato mudou — "consertar para passar" é proibido. Para ler o
contrato de um caso, `loxia build <caso> --emit=thir` imprime o JSON (o THIR é verboso por
causa dos spans, então goldens completos versionados seriam ruído, não revisão).
O snapshot `.ll` (`tests/ll/manifest.json`, `make ll-snapshot`) é outro contrato: uma
mudança de ABI intencional, como `lox_list_push` passar a devolver `void`, aparece como
diff de hash e **não** altera o schema THIR.

## O lowering consome o THIR (fatia 3, concluída)

O lowering recebe o `TModule`, não a AST. O contrato foi **só a fronteira**: mesmo
programa, mesmo `.ll` byte a byte, congelado em `tests/ll/manifest.json`
(`make ll-snapshot`) e policiado por `tests/test_lowering_ll.py`; o backend não importa
`loxia_core.frontend.expr`/`stmt` (`tests/test_thir_boundary.py`).

### Por que foi atômico

A árvore é uma só. No instante em que `Lowerer` recebe `TModule`, todo handler recebe nós
THIR; não existe nó híbrido e um dispatch duplo (AST **ou** THIR) reintroduziria as duas
rotas que o [ADR-0154](../adr/0154-fronteira-do-thir.md) elimina. Por isso o port é **um
commit** (mais um de triagem de docs): o gate `.ll` byte a byte cobre a árvore inteira.

### Métrica de complexidade (A9), com a receita

Medido em `7561f36` (pré-port) e no HEAD, com o comando ao lado — número sem comando não
conta:

| métrica | antes | depois | comando |
| --- | --- | --- | --- |
| leituras de side table no backend (`self.` nas 6 tabelas) | 46 | **0** | `git grep -E "self\.(types\|flow_types\|depths\|generic_instances\|generic_class_sites\|generic_classes)\b" <rev> -- loxia_core/backend \| wc -l` |
| arquivos do backend que importam `frontend.expr`/`frontend.stmt` | 21 | **0** | `git grep -l -E "from loxia_core\.frontend\.(expr\|stmt)" <rev> -- loxia_core/backend \| wc -l` |
| `backend/captures.py` | 402 linhas | apagado | `git show 7561f36:loxia_core/backend/captures.py \| wc -l` |
| diff do port | — | +1883/−1695 em 35 arquivos | `git diff --shortstat 7561f36..0c04be3` |
| diff da fatia (port + triagem + converge) | — | +2112/−1802 em 36 arquivos | `git diff --shortstat 7561f36..HEAD` |

O dispatch continua sendo `isinstance` (40 sítios em `_expr`/`_stmt`), agora sobre nós `T*`;
o ganho não é "menos branches", é **uma** árvore e nenhuma tabela por identidade de nó.

Renomes mecânicos:

| AST | THIR |
| --- | --- |
| `expr.operator` (`.type`, `.line`) | `op` + `op_span` |
| `expr.paren.line` | `paren_span.start.line` |
| `expr.bracket.line` | `bracket_span.start.line` |
| `expr.keyword.line`, `stmt.keyword.line` | `span.start.line` |
| `expr.name.lexeme` (variável/atribuição) | `Ref.name` (+ `Ref.storage`) |
| `expr.name.lexeme` (campo) | `TGet`/`TSet.name` + `name_span` |
| `stmt.name.lexeme` | `Decl` do id (`decl_table(module)`) |
| `stmt.type_annotation` | `Decl.ty` / `TParam.ty` / `TField.ty` |
| `param.default` | `TParam.default` (template avaliado no call site) |
| `self.types[expr]` | `TExpr.storage_ty` |
| `self.flow_types[expr]` | `TExpr.ty` |
| `self.depths.get(expr)` | `Ref.storage` + índice em `TFunction.captures` |
| `Function.abstract` | `TFunction.abstract` (assinatura de interface × default de corpo vazio) |
| `Function.doc`, `fn_token`, `params_end`, `arrow` | não usados no backend |

### O que morreu

- `self.types`, `self.flow_types`, `self.depths` e as tabelas por identidade de nó;
- `loxia_core/backend/captures.py` (a decisão vira `Decl.cell` + `captures`), coberto por
  `tests/test_captures.py` no produtor;
- a pilha `_scopes` por **nome** continua existindo no lowering (o layout de frame é dele,
  não do THIR): a **classe** do binding vem de `Ref.storage`, e o slot é achado pelo nome no
  escopo — o resolver garante unicidade por escopo (`E2001`), então nome e `DeclId` coincidem
  na prática. Um `Ref` que aponte para fora do escopo vivo é captura (`CAPTURE`), não `LOCAL`.

### `op_span` em todos os operadores

O port revelou uma lacuna do modelo: o lowering emitia a posição do **operador** em
constantes do `.ll` (`lox_range_new`, `lox_float_to_int`, `lox_panic`). `TUnary`/`TBinary`
já tinham `op_span`; `TLogical`, `TIs`, `TAs` e `TRange` ganharam o mesmo campo, preenchido
pelo produtor com o token do operador. Sem ele o gate byte a byte não fecha (e o `R1011`
do `as` mudaria de coluna no stderr). O snapshot do THIR (`tests/thir/manifest.json`) e o
schema (`schema/thir-v1.json`) mudaram de propósito nessa fatia.

### Fidelidade de diagnóstico

`TClass.superclass_span` carrega o site do nome da superclasse, que é a linha usada pelo
refusal `Inheritance from 'X' is not supported by the backend yet`
(`lower_class_layout.py`). Com isso o port não perde nenhum site de erro que o lowering
usa hoje; não há outra lacuna conhecida de span. O `op_span` dos operadores (acima) é o
mesmo contrato: o site do erro é o token do operador.

### Ordem dos commits do port

1. `lower.py` — entrada `lower(module)`, dispatch de statements/expressões, aritmética;
2. `lower_variables` — slots/células por `DeclId`;
3. `lower_functions` — ABI de closure, `TFunction`, defaults;
4. `lower_calls` — kernel × closure × método × classe, `TInstance`;
5. optionais/`Any` (`lower_optionals`);
6. containers/strings/bytes/tuplas/range/math;
7. classes/instâncias/generics (`lower_class_codegen`, `lower_instances`, `lower_generics`);
8. exceções/enums/`match` (`lower_exceptions`, `lower_enums`), remoção de `captures.py` e
   das assinaturas antigas (`driver`, `engine`).


## Sítios de erro do runtime (F3, [ADR-0163](../adr/0163-orcamento-de-pilha-sitios-de-erro-e-g3.md))

O tree-walk levanta cada erro de runtime com um **token** específico; o avaliador precisa do
mesmo `file:line:col` para o stderr bater byte a byte (I1). O THIR não tem um campo
`error_span` por nó: o mapa abaixo diz qual span o avaliador usa. Erros fora desta tabela são
garantidos pelo checker (não aparecem num payload check-limpo: `except` de tipo inválido,
interface desconhecida, campo duplicado, `raise` de não-exceção) ou pertencem à robustez de
payload (`E4002`).

A tabela é o **contrato de mapeamento do modelo**: cada linha fixa o span que o avaliador (e
qualquer motor THIR futuro) usa quando aquele nó é avaliado. Cobertura da F3 hoje: escalares e
operadores, `TVar`/`TAssign`, `TCall`, `TRange`, `TForIn`, `TFnDecl`/`TReturn` e `TThis`. Nós de
classes, containers, `match`, `is`/`as`, `raise`/`try` e o `entry` ainda saem como `E4001` (gap
declarado, não divergência) e passam a usar a linha correspondente quando a fatia chega. O G1
mede a paridade por caso; a tabela não é um checklist de implementação.

| Erro | Nó | Span |
| --- | --- | --- |
| `R1003` variável indefinida | `TVar` | `span` (o nó só carrega o nome) |
| `R1009` atribuição a imutável | `TAssign` | `name_span` |
| `R1006` operandos/operadores, `R1002` divisão/módulo por zero, `R1014` overflow de `Int`/expoente, `R1011` cast, limites de range | `TUnary`, `TBinary`, `TRange`, `TIs`, `TAs` | `op_span` |
| `R1001` valor não chamável, `R1005` aridade, `R1006` de conversão (`Int()`/`Float()`), spread inválido | `TCall` | `paren_span` |
| `R1004` propriedade/variante indefinida, "only instances have properties/fields" | `TGet`, `TSet` | `name_span` |
| `R1007` índice fora dos limites, `R1006` tipo do índice, "only lists and maps can be indexed" | `TIndex`, `TIndexSet` | `bracket_span` |
| `R1004` de `super.m` | `TSuper` | `method_span` |
| `R1006`/`R1014` de `match` (scrutinee, variante, sem braço) | `TMatch` | `span` (começa no `match`) |
| `R1012` iteração de `for-in` (não iterável, protocolo `iter`/`next`) | `TForIn` | `Decl.span` do `decl` (nome da variável) |
| `R1013` campo não inicializado | `TField` | `Decl.span` do `decl` (nome do campo) — **não** `TField.span` |
| `R1014` superclasse não é classe | `TClass` | `superclass_span` |
| `R1015` estouro de pilha | `TFunction`/`TClass` | `Decl.span` do chamado nomeado; `TFunction.decl_span` para lambda (começa no `fn`) |
| `R1010` exceção não tratada / re-raise | `TRaise` | `span` (começa no `raise`) |
| `R1016` `Err` do entry | — | sem posição (a mensagem vem do valor) |
| `R1014` de destructuring ("only a tuple", aridade) | `TDestructureStmt` | `Decl.span` do primeiro `TNamePattern` do padrão |

`Decl.span` é o token do **nome** (não o span mesclado da declaração); é o mesmo site que o
tree-walk usa em `_iterate`, `_bind_pattern` e na checagem de campo inicializado. `TFunction.id`
é o `Decl` da função nomeada, então o `R1015` do chamado sai por ele; `decl_span` (mesclado,
começando no `fn`) só serve para lambda.
