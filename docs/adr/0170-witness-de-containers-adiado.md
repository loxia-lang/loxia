# ADR-0170 — Witness de containers adiado para o pós-freeze (#386)

- **Status:** accepted
- **Data:** 2026-12-02
- **Decisores:** Cassio Dalla (dono do projeto) e agente (DSH)
- **Relacionados:** [ADR-0014](0014-identidade-e-invariantes.md) (I1–I4),
  [ADR-0066](0066-orcamento-e-gate-sintatico.md) (orçamento e gate sintático),
  [ADR-0144](0144-any-dinamico-exige-estreitamento.md) (`Any` e narrowing),
  [ADR-0149](0149-motores-primarios-thir-e-congelamento.md) (motores e congelamento por
  módulo), [ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md) (freeze 1.4 e
  emenda de 2026-12-02), [ADR-0169](0169-diagnosticos-estruturados-nos-tres-motores.md)
  (diagnósticos nos três motores); issues
  [#386](https://github.com/loxia-lang/loxia/issues/386) e
  [#394](https://github.com/loxia-lang/loxia/issues/394) (triagem), e
  [#216](https://github.com/loxia-lang/loxia/issues/216) (aliasing/efeitos).
- **Implementação:** [`../plano-de-motores.md`](../plano-de-motores.md) (tabela de triagem),
  [`../decisoes.md`](../decisoes.md) e a issue #386 com a label `post-freeze`. Sem código na
  1.4.

## Contexto

A #386 mostra que um cast de `Any` para um container parametrizado confia no tipo estático na
leitura e ignora a tag do `LoxValue`:

```lox
val m: Map[String, Int] = {}
val a: Any = m
val m2 = a as Map[String, Any]
m2["k"] = "s"
print(m["k"])
print(m["k"] + 1)
```

- `--check`: 0
- tree: `s` e `R1006` (`Operands must be two numbers or two strings.`), rc 70
- native: dois inteiros grandes, diferentes a cada execução (endereços), rc 0

Há um irmão do mesmo furo, em que o cast é de **estreitamento** e a escrita é pela alias
larga original:

```lox
val xs: List[Any] = [1]
val a: Any = xs
val ys = a as List[Int]      # passa: no momento, todos são Int
xs.push("s")                 # a alias larga invalida a view
print(ys[1] + 1)
```

- tree: `R1006`, rc 70
- native: um inteiro grande (endereço), rc 0

A causa não é "faltou comparar a tag no `_unbox_value`". É um furo de **variância**:

1. O checker já declara `List`/`Map` **invariantes**
   ([`../spec/semantica.md`](../spec/semantica.md): `Map[String, Int]` não é
   `Map[String, Any]`).
2. `Any as Map[String, Any]` não tem como ser verificado: o runtime apaga o tipo dos
   elementos e `lox_type_matches_desc` trata `Any` como **curinga**. O cast é *covariante
   para leitura* (um `Map[String, Int]` é legível como `Map[String, Any]`) e *inseguro para
   escrita* (nada impede gravar um `String` na view larga).
3. O backend tipado lê `m["k"]` como `Int` e reinterpreta o payload (um ponteiro para
   string) como `i64`. A tree lê o valor dinâmico, imprime `s` e só falha no `+`.

Um conserto só no nativo não fecha o buraco: para imprimir `s` de uma leitura tipada `Int`, o
backend teria que tornar **toda leitura de container dinâmica** (box + tag em toda operação),
que é outro backend; um check de tag na leitura apenas antecipa o erro para um ponto onde a
tree ainda imprime `s` (violação de I1). As saídas reais são um **witness de elementos** no
runtime (A) ou uma **recusa no checker** (B).

### As opções

- **A — witness de elementos.** Cada container guarda o tipo de criação; `is`/`as` comparam
  esse tipo (covariante para leitura: `witness ⊆ alvo`); **toda escrita checa contra o
  witness** (um `String` não entra num `Map[String, Int]`); `Any` só é curinga quando o
  witness é `Any`; o erro vira `R1017`. Fecha as duas direções (a da #386 e a do irmão),
  preserva a árvore dinâmica de `std/json` e `tests/lox/toml` sem reescrita e torna
  `is`/`as` de container O(1) em vez de percorrer elementos. Custo: o checker precisa
  publicar o tipo dos literais contextuais, o runtime C ganha campos e checagem de escrita,
  a tree precisa do witness (tipos do checker), o avaliador THIR (self-hosted em Loxia)
  precisa da mesma semântica, e os snapshots de `.ll`/THIR mudam. É **L+/XL** e atravessa
  três motores.
- **B — regra no checker.** Proibir mutação através de container obtido por `as`/`is` de
  `Any` (e, para o irmão, proibir o cast de estreitamento). Para ser *sound*, a proibição
  não pode ser sintática: ela precisa de um tipo de **visão read-only** que propague por
  `val`, parâmetro e retorno (senão vaza por alias/fronteira de função). Isso é mudança de
  **aceitação** — e a emenda do ADR-0167 manda mudança de aceitação esperar o F6, porque o
  portão de paridade do checker Loxia não pode divergir. B-lite (só a forma direta) fecha o
  caso da issue, mas vaza por `val m3 = m2`/parâmetro e **não pega o irmão**, porque a
  escrita é pela alias original.

O `--engine=thir` não reusa o runtime da tree: é um avaliador self-hosted em
[`../../loxia_core/thir_eval/main.lx`](../../loxia_core/thir_eval/main.lx), com `ListValue`/`MapValue` e
`matchesTy` próprios. Qualquer mudança de semântica de runtime precisa entrar lá também, ou
o diferencial de três canais e a paridade G1/G2 quebram. Foi esse fato que estourou a
estimativa `size:M` original da issue.

### O freeze

O [ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md) §2 congela na 1.4 o
interpretador e o resolver Python (e o checker que os alimenta): só correção de regressão que
mantenha o corpus byte a byte igual e endurecimento sem mudança observável; feature nova é
código Loxia (F5+). A emenda de 2026-12-02 permite exceção **só para soundness** — programa
com `--check` limpo que morre em runtime — mas mantém a regra de que mudança de aceitação do
checker espera o F6 ("F6 é paridade, não melhoria"). O painel do
[`../plano-de-motores.md`](../plano-de-motores.md) marca o avaliador THIR como 🟢 congelado
na paridade.

O A+ é uma **representação nova de runtime** (feature-level), mesmo nascendo de um bug de
soundness: implementá-lo agora no Python duplicaria o trabalho que o F5/F6 vão portar para
Loxia, e implementá-lo em três motores na véspera da 1.4 põe em risco a release, o soak e a
própria paridade. A exceção de soundness **autoriza**, não obriga, e o custo/tamanho é
critério de decisão.

## Decisão

1. **A #386 é dispositionada `post-freeze`; não entra na 1.4.** O alvo é a opção **A
   (witness de elementos)**, a ser desenhada e implementada depois da paridade (F5/F6), em
   Loxia, nos três motores. O desenho detalhado (fonte do witness na tree, `R1017`, ABI do
   runtime C, publicação do tipo dos literais, `is`/`as` nominal, casos do corpus) ganha
   ADR/emenda própria quando começar.
2. **B não é o conserto da 1.4.** É mudança de aceitação (pós-F6); B-strict exige visão
   read-only e reescrita de `std/json`/`tests/lox/toml`; B-lite vaza por alias/parâmetro e
   deixa o irmão aberto. B continua sendo uma alternativa **do desenho pós-freeze**, se a
   linguagem caminhar para containers read-only/mutable, mas não é o caminho escolhido agora.
3. **O comportamento da 1.4 não muda.** A tree e o THIR continuam dinâmicos (`s` + `R1006`);
   o nativo continua confiando no tipo estático e **pode imprimir endereço** nesse padrão.
   Isso é uma **limitação conhecida de I1/I3 na 1.4**, registrada aqui e na issue. Não há
   mudança de spec nem de teste agora: o corpus congelado não carrega o padrão, e um caso
   novo que falha (ou `xfail`) mudaria o corpus congelado.
4. **Gatilho de revisita.** Depois da paridade do F6, ou antes se o vazamento aparecer em
   programa publicado/relato de campo. Nesse momento começa o desenho do witness; o aceite da
   #386 é emendado para "erro de runtime na escrita nos dois motores" (ou "erro de `--check`
   nos dois"), conforme a decisão de então.
5. **Gap nativo declarado não faz parte desta decisão.** Se o vazamento não puder esperar, é
   uma issue/decisão separada: recusar no lowering o padrão (`not supported by the backend
   yet`) preserva I1/I3 (não executa), mas reduz a cobertura nativa, exige refatorar o
   `_finish` do `std/json` e **não** fecha o irmão por alias. É mitigação, não conserto.

## Consequências

### Positivas

- O freeze é respeitado: nenhum motor congelado recebe uma representação nova na 1.4.
- Não há trabalho duplicado: o witness nasce uma vez, em Loxia, no lugar que sobrevive ao
  F5/F6.
- O desenho futuro começa com a análise pronta (variância, três motores, custo de B, R1017),
  em vez de redescobrir o problema.
- A issue fica honesta: aberta, com disposição, em vez de fechada como `wontfix` ou de
  prometer um conserto que a 1.4 não entrega.

### Negativas / custos

- A 1.4 sai com um furo conhecido de soundness: um programa check-limpo pode imprimir
  endereço no motor nativo (default do `run`). Quem só lê a spec não descobre isso; a
  limitação vive no ADR e na issue.
- A #386 deixa de ser "P1, próxima da fila" e passa a `post-freeze`; o dono perde o sinal de
  prioridade imediata.
- O irmão (estreitamento + escrita pela alias) continua reproduzível e só será fechado junto
  com o witness.
- Se o vazamento for explorado antes do pós-freeze, a mitigação (gap nativo) é uma fatia
  separada, com custo de cobertura e de stdlib.

### Neutras

- Label `post-freeze` na issue, linha na tabela de triagem do plano e resumo em
  `decisoes.md`; sem código, teste ou mudança de comportamento.
- O corpus congelado permanece a especificação executável; a limitação é uma exceção
  declarada, não um caso do corpus.
- O `size:M` original é substituído por `size:XL` na triagem.

## Alternativas consideradas

| Alternativa | Por que não |
| --- | --- |
| A+ agora, com a exceção de soundness | É representação nova em três motores (tree, native, THIR eval), L+/XL, com mudança de snapshots de `.ll`/THIR e duplicação do Python que o F5/F6 substitui; risco alto para a 1.4. |
| B agora no checker | É mudança de aceitação, que a emenda do ADR-0167 manda esperar o F6; B-strict exige visão read-only e reescrita de `std/json`/toml; B-lite vaza e não pega o irmão. |
| Check de tag no `_unbox_value` | Antecipa o erro no nativo onde a tree imprime `s` (viola I1) e não muda a raiz; o endereço some, mas o programa check-limpo passa a divergir. |
| Gap nativo declarado agora | Reduz a cobertura nativa, exige refatorar `std/json` e não fecha o irmão por alias; é mitigação, não conserto, e merece decisão própria. |
| Fechar a #386 como `wontfix` | O bug é real e o conserto está desenhado; fechar esconderia a limitação e perderia o rastro do irmão. |

## Como verificar

- `uv run pytest tests/test_docs_index.py tests/test_docs_consistency.py -q` verde.
- [`README.md`](README.md) indexa o 0170; [`../decisoes.md`](../decisoes.md) tem o resumo;
  [`../plano-de-motores.md`](../plano-de-motores.md) tem a linha da #386 na triagem; a issue
  #386 tem a label `post-freeze` e o comentário de disposição.
- Critério para revisitar: paridade do F6 concluída, ou vazamento observado em programa
  publicado/relato de campo. A implementação futura usa o aceite emendado da #386 e o
  desenho de A descrito acima; o `R1017` e a semântica de `is`/`as` entram no ADR/emenda da
  implementação.

## Referências

- Issue [#386](https://github.com/loxia-lang/loxia/issues/386) — sintoma, causa e aceite.
- Issue [#394](https://github.com/loxia-lang/loxia/issues/394) — triagem contra o freeze.
- [ADR-0014](0014-identidade-e-invariantes.md) — I1–I4.
- [ADR-0144](0144-any-dinamico-exige-estreitamento.md) — `Any` e narrowing.
- [ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md) — freeze e emenda.
- [ADR-0169](0169-diagnosticos-estruturados-nos-tres-motores.md) — os três motores.
- [`../spec/semantica.md`](../spec/semantica.md) — invariância de `List`/`Map` e `is`/`as`.
- [`../plano-de-motores.md`](../plano-de-motores.md) — triagem e fases F5/F6.
