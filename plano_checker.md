# Plano do checker — fatias, issues e bloqueios

Artefato de **planejamento** (como [`TIPOS.md`](TIPOS.md) e [`TODO.md`](TODO.md)): define as
issues, o contexto de decisão de cada uma e a ordem de bloqueio. O planejamento fino
(arquivos, funções, casos) pertence à issue, não a este arquivo.

- **Base:** análise teórica de 2026-12-11 (quatro eixos + achados), ADRs do checker
  ([ADR-0010](docs/adr/0010-tipagem-estatica.md), [0018](docs/adr/0018-narrowing.md),
  [0023](docs/adr/0023-soundness-do-checker.md), [0033](docs/adr/0033-inferencia-t3c-t4.md),
  [0034](docs/adr/0034-t3c-revertido.md), [0039](docs/adr/0039-decisoes-tipos-pendentes.md),
  [0141](docs/adr/0141-soundness-de-fluxo-do-checker.md),
  [0142](docs/adr/0142-check-por-fases.md)) e o código de
  [`loxia_core/semantics/`](loxia_core/semantics).
- **Regra de ouro:** nenhuma fatia pode quebrar o lowering atual. Ver §2.

---

## 1. Objetivo e não-objetivo

**Objetivo:** fechar os buracos de correção (P0), ganhar precisão onde há dor real (P1),
reduzir o checker de "agregado de autoridades" a um kernel auditável (ARQ) e criar os gates
que impedem a regressão (HRD), com a metateoria escrita (DOC).

**Não-objetivo deste plano:** features de linguagem (HM, lineares, dependentes, efeitos
algébricos, SMT). Elas estão registradas em `CHK-P2` e continuam em
[ADR-0107](docs/adr/0107-adiados-e-nao-objetivos.md).

---

## 2. Restrições que valem para toda fatia

### 2.1 O que "não quebrar o lowering" significa

| Garantia | Regra da fatia |
| --- | --- |
| **I1** (interpretado ≡ compilado) | stdout/stderr/exit do corpus permanecem byte a byte; nenhuma fatia altera o comportamento de programa válido |
| **I4** (check limpo compila) | nenhum programa que hoje compila passa a ser recusado; recusas só podem *sair* da superfície (`E4001` → `E3xxx`) |
| **Freeze 1.4** ([ADR-0167](docs/adr/0167-congelamento-do-interpretador-e-cobertura-1-4.md)) | cada issue declara `Freeze: permitido / emenda / pós-freeze`; `emenda` exige justificativa de correção no PR |
| **Camadas** | nenhuma fatia importa `loxia/` em `loxia_core/`; `tests/test_package_layers.py` verde |
| **Backend intocado** | fatia de checker não toca `loxia_core/backend/**`, `runtime/**` nem `loxia_core/c_backend/**`; se precisar de campo no THIR, a fatia é dividida e a parte do backend vira issue própria |

### 2.2 Gates por fatia (mínimo)

```bash
make check-fast
CC=/bin/false uv run pytest -m "not backend and not install and not thir_eval and not c_harness" -n auto
make test-backend            # ou make test quando o THIR/corpus for tocado
make coverage-ratchet
uv run pytest tests/test_docs_index.py tests/test_docs_consistency.py -q
```

Mais, conforme a fatia: `make check-snapshot` (nova), `make c-check` (sempre que THIR
mudar), `make c-harness` (só se ABI/emissor mudar — não deve acontecer), `make bench`
(`--check`/CLI).

### 2.3 O que pode mudar de veredito

- **Alargar aceitação** (rejeitar menos) é sempre permitido, desde que o snapshot mostre o
  diff e o lowering não precise de regra nova.
- **Estreitar aceitação** (rejeitar mais) só é permitido para programas que **hoje já não
  rodam**: ou morrem no oráculo (erro de tipo em runtime), ou são recusados pelo backend com
  `E4001`. Exige migração de caso golden + remoção da entrada no ratchet + nota no CHANGELOG.
- **Mudar mensagem** é permitido em qualquer fatia; o snapshot de diagnósticos é o que
  transforma a mudança em diff revisável.

---

## 3. Convenções

**IDs:** `CHK-<TRILHA>.<n>` — `P0`, `P1`, `ARQ`, `HRD`, `DOC`, `P2`.

**Campos de cada subissue:**

- `Mãe` — issue que agrega;
- `Tamanho` — `S` (≤ 1 dia), `M` (2–4 dias), `L` (1–2 semanas);
- `Freeze` — `permitido` (sem mudança de aceitação/I1), `emenda` (correção com mudança
  observável justificada), `pós-freeze` (feature; espera a próxima geração de motores);
- `Bloqueado por` / `Bloqueia` — arestas do grafo (§7);
- `Contexto de decisão` — o **porquê** e o que a issue deliberadamente não faz;
- `Escopo (alto nível)` — o que entra;
- `Aceite` — critérios verificáveis, sem plano de implementação.

**Fatia = um PR squash** (`feat:`/`fix:`/`docs:`/`test:`/`chore:`), conforme
[lox-commits](.dsh/skills/lox-commits/SKILL.md).

---

## 4. Ondas

| Onda | Tema | Issues |
| --- | --- | --- |
| **0** | Fundação: tornar o comportamento observável | HRD.1, HRD.5, HRD.6, HRD.8, HRD.10, DOC.3 |
| **1** | Medir e formalizar o que já existe | HRD.2, HRD.9, HRD.13, ARQ.5, ARQ.7, DOC.1 |
| **2** | Correção (P0) | P0.1, P0.3, P0.4, P0.5 → P0.2 |
| **3** | Instrumentar | HRD.3 → HRD.7 |
| **4** | Arquitetura | ARQ.1, ARQ.2 → ARQ.3 → ARQ.4, HRD.4, HRD.11, HRD.12, DOC.2, DOC.4 |
| **5** | Precisão (P1) | P1.1, P1.2, P1.4, P1.5 → P1.3 |
| **6** | Longo prazo | ARQ.6, P1.3, CHK-P2 |

Uma onda só começa quando as issues das ondas anteriores que a bloqueiam estiverem
fechadas. Dentro da onda, as issues são paralelizáveis salvo aresta explícita.

---

## 5. CHK-P0 — Correção e coerência

**Contexto de decisão.** O checker é, por desenho, *não-sadio*: `Aceito ⊋ Roda`. Isso é
aceitável como contrato de compilação, mas há três casos em que ele aceita um programa que
**morre no oráculo** (local não inicializado, `Never` que cai, e mensagens que escondem a
causa) e um caso em que a relação de equivalência **não é congruência** (união sem forma
canônica). São buracos de confiança, não features: o backend já confia no mapa de tipos.

**Fecha quando:** todas as subs fechadas, o ratchet de soundness menor ou igual ao inicial,
e o snapshot de diagnósticos revisado.

**Fora de escopo:** qualquer mudança de superfície de tipos; qualquer mudança em
`loxia_core/backend/**`.

### CHK-P0.1 — Forma canônica para `UnionTy`

- **Mãe:** CHK-P0 · **Tamanho:** S · **Freeze:** emenda ·
  **Bloqueado por:** CHK-HRD.1 · **Bloqueia:** CHK-HRD.12, CHK-P1.2, CHK-P1.5
- **Contexto de decisão.** `union()` deduplica preservando a ordem de inserção
  ([`ty.py:221`](loxia_core/frontend/ty.py#L221)), mas `List`/`Map` comparam elementos com
  `==` ([`type_ops.py:99`](loxia_core/semantics/type_ops.py#L99)). Resultado: `List[String | Int]`
  não é atribuível a `List[Int | String]`, embora no nível superior a troca funcione. A
  equivalência de tipos precisa ser uma congruência — é a lei mais básica que se espera dela.
  A ordem também vaza para mensagem, `display` e chave de monomorfização.
- **Escopo (alto nível).** Ordem total estável dos membros (com `Nil` por último), achatamento
  e dedupe; um único ponto de normalização usado por `union`, `resolve_type`, `substitute` e
  `intersect`; nada de sintaxe nova.
- **Aceite.** O caso `List[String | Int]` × `List[Int | String]` passa; permutar a ordem dos
  membros de uma anotação produz diagnósticos idênticos; snapshot revisado; nenhum programa
  hoje aceito deixa de ser aceito; nenhum `E4xxx` novo.

### CHK-P0.2 — Definite assignment para locais

- **Mãe:** CHK-P0 · **Tamanho:** M · **Freeze:** emenda ·
  **Bloqueado por:** CHK-HRD.1, CHK-HRD.2 · **Bloqueia:** —
- **Contexto de decisão.** `var x: Int` sem inicializador tem slot `Any` com `nil` no runtime
  ([`semantica.md:173`](docs/spec/semantica.md#L173)); leitura tipada é recusada pelo backend
  com `E4001`, mas leitura **aritmética** não — e o checker a tipa como `Int`. O programa
  passa no `--check` e morre com `R1006` (exit 70) no oráculo. Falta o juízo de
  inicialização definitiva, do mesmo jeito que [ADR-0023](docs/adr/0023-soundness-do-checker.md)
  já fez para campos. A decisão é **recusar** (I2: nada implícito), não tipar como `T | Nil`,
  para não reescrever a semântica da anotação.
- **Escopo (alto nível).** Dataflow de inicialização para locais (incluindo `if`/`while`/
  `for-in`/`try`/`match`/saltos), reusando o padrão de `_check_field_initialization`; erro de
  uso antes da atribuição; remoção do `E4001` de leitura tipada quando o checker já garante a
  inicialização; migração dos goldens e das entradas `any_slot_*`/`fn_uninitialized_call` do
  ratchet.
- **Aceite.** `var x: Int; print(x + 1)` → exit 65; os quatro `ALLOWED` de
  [`test_checker_sweep.py`](tests/test_checker_sweep.py) desaparecem; nenhum programa que hoje
  compila deixa de compilar; os casos que hoje dão `E4001` passam a dar erro de checker.

### CHK-P0.3 — `Never` deixa de ser confiável

- **Mãe:** CHK-P0 · **Tamanho:** S · **Freeze:** emenda ·
  **Bloqueado por:** CHK-HRD.1 · **Bloqueia:** —
- **Contexto de decisão.** `Never` está na gramática de anotações, mas o
  [ADR-0039](docs/adr/0039-decisoes-tipos-pendentes.md) o declara interno. A checagem de
  caminhos isenta `Never` ([`checker.py:2912`](loxia_core/semantics/checker.py#L2912)) e o
  `return;` também ([`checker.py:3841`](loxia_core/semantics/checker.py#L3841)), então
  `fn boom() -> Never { print(1) }` passa no `--check`, devolve `nil` no oráculo e `nil` é
  aceito como `Int`. O backend recusa o tipo com `E4001`, então o buraco é do checker, não do
  lowering.
- **Escopo (alto nível).** Decidir entre (a) exigir que todo caminho termine em `raise`
  (rejeitando `return` em função `Never`) ou (b) remover `Never` da superfície de anotações.
  Preferência: (a), mantendo o tipo útil internamente; incluir diagnóstico dedicado e teste de
  regressão para os dois lados (aceita `raise`, rejeita fallthrough e `return`).
- **Aceite.** `fn boom() -> Never { print(1) }` é erro de checker; `-> Never` com `raise` em
  todos os caminhos continua aceito; nenhum `E4xxx` novo além do `E4001` que já existe para
  `Never`; spec e ADR atualizados no mesmo commit.

### CHK-P0.4 — Mensagem de unificação genérica com proveniência

- **Mãe:** CHK-P0 · **Tamanho:** S · **Freeze:** permitido ·
  **Bloqueado por:** CHK-HRD.1 · **Bloqueia:** —
- **Contexto de decisão.** A unificação é *first-bind-wins*: o primeiro argumento liga `T` e os
  seguintes são checados contra ele ([`checker.py:4658`](loxia_core/semantics/checker.py#L4658)).
  `pair(1, 2.0)` produz `Expected Int, found Float` no argumento 2, sem dizer que `T` já tinha
  sido ligado a `Int` no argumento 1. É o erro mais confuso do checker e o de melhor retorno
  por linha de código.
- **Escopo (alto nível).** Guardar a proveniência de cada vínculo (`TyVar → token/índice`) e
  anexar um `note` ao erro de argumento/retorno; nenhuma mudança semântica.
- **Aceite.** O caso acima ganha nota com a origem do vínculo; snapshot revisado; nenhum
  veredito muda.

### CHK-P0.5 — Totalidade do mapa de tipos e consistência de representação

- **Mãe:** CHK-P0 · **Tamanho:** S · **Freeze:** permitido ·
  **Bloqueado por:** CHK-HRD.6 · **Bloqueia:** —
- **Contexto de decisão.** `types`/`storage_types` são um canal lateral: `_check` publica para
  `Call`, `Match`, `Tuple` e `Lambda`, mas não para `ListLiteral`/`MapLiteral` em posição
  esperada; o THIR lê com `.get()` e transforma ausência em erro interno
  ([`thir_build.py:401`](loxia_core/semantics/thir_build.py#L401)). O invariante "todo nó aceito
  tem tipo" é implícito. Além disso, `_rep_code`/`same_rep`
  ([`type_test.py:46`](loxia_core/execution/type_test.py#L46)) são uma segunda tabela de
  representação ao lado da do backend.
- **Escopo (alto nível).** Ponto único de publicação, assert de totalidade em debug, teste de
  varredura do corpus; teste de consistência entre a representação do checker e a do THIR/C
  (sem tocar no backend).
- **Aceite.** Varredura do corpus sem tipo faltando; um `_check` que esqueça de publicar falha
  em teste; as duas tabelas de representação concordam num conjunto de fixtures.

---

## 6. CHK-P1 — Precisão e expressividade

**Contexto de decisão.** A P0 fecha os buracos; a P1 ataca a *completude*: o checker rejeita
programas válidos por falta de efeitos (chamada derruba refino), por falta de tipos literais
(exaustividade sintática) e por invariância sem escape (variância). Cada item só entra com
dor medida — o custo é sempre falso positivo ou superfície nova.

**Fecha quando:** todas as subs decididas e fechadas (implementadas ou explicitamente
recusadas com justificativa).

### CHK-P1.1 — Resumos de efeito de escrita

- **Mãe:** CHK-P1 · **Tamanho:** M · **Freeze:** emenda ·
  **Bloqueado por:** CHK-ARQ.1, CHK-HRD.3 · **Bloqueia:** —
- **Contexto de decisão.** Qualquer chamada de usuário derruba **todo** refino de campo/índice
  (exemplo do [ADR-0142](docs/adr/0142-check-por-fases.md)), porque não há alias nem efeito. A
  pureza nativa já é uma aproximação sintática usada para preservar refino
  ([ADR-0141](docs/adr/0141-soundness-de-fluxo-do-checker.md) e spec). O passo principiado é um
  resumo conservador de efeito de escrita por função — reticulado de dois pontos, inferido no
  mesmo passe do corpo — publicado no contrato e consultado na invalidação. Sem sintaxe, sem
  ABI, sem mudança no tipo das funções.
- **Escopo (alto nível).** `escreve_heap` conservador (escrita em campo/índice, chamada a
  escritor, externo desconhecido ⇒ `true`); publicação em `CheckArtifacts`; uso em
  `_call_may_run_user_code`; nada de efeito na superfície.
- **Aceite.** O falso positivo do ADR-0142 fica limpo; o resumo nunca é otimista (teste
  negativo: escrever via alias/`Any` continua invalidando); snapshot só com os casos
  intencionais; orçamento de performance do `--check` respeitado.

### CHK-P1.2 — Tipos literais (sem sintaxe)

- **Mãe:** CHK-P1 · **Tamanho:** M · **Freeze:** emenda ·
  **Bloqueado por:** CHK-P0.1, CHK-ARQ.1 · **Bloqueia:** CHK-P1.3
- **Contexto de decisão.** A exaustividade de `match` é sintática
  ([`checker.py:5499`](loxia_core/semantics/checker.py#L5499)); não há como provar que `_` é
  desnecessário nem estreitar o resultado do `match` pelo literal. Tipos literais `1`, `"a"`,
  `true` são erradicados para o tipo base antes do THIR, então não há layout novo — mas mudam
  o conjunto aceito (exaustividade sem `_`) e o tipo exibido, por isso a emenda.
- **Escopo (alto nível).** Tipos singleton para `Int`/`String`/`Bool`, nunca escrevíveis pelo
  usuário e nunca exibidos; exaustividade usando-os; narrowing por igualdade literal;
  apagamento garantido antes de THIR (teste).
- **Aceite.** `match` sobre `Bool` sem `_` passa; `match` com todos os literais de `Int` passa;
  nenhum tipo literal aparece em diagnóstico nem no THIR; nenhum `E4xxx` novo; ADR da regra.

### CHK-P1.3 — Variância declarada / coleções read-only

- **Mãe:** CHK-P1 · **Tamanho:** L · **Freeze:** pós-freeze ·
  **Bloqueado por:** CHK-P1.2 · **Bloqueia:** —
- **Contexto de decisão.** `List`/`Map` são invariantes por igualdade sintática — sadio para
  mutação, mas impede `List[Dog]` onde só se lê `List[Animal]`. Variância é feature de
  superfície (gate [ADR-0066](docs/adr/0066-orcamento-e-gate-sintatico.md)) e o
  [ADR-0107](docs/adr/0107-adiados-e-nao-objetivos.md) já a adiou; a decisão aqui é *não
  entrar antes da próxima geração* e registrar o desenho (anotação `+T`/`-T` ou `readonly`).
- **Escopo (alto nível).** ADR de desenho (não implementação): qual das duas formas, impacto
  em monomorfização, em `is`/`as` e no C. Implementação só pós-freeze.
- **Aceite.** ADR aceito com decisão e plano de lowering; issue de implementação criada e
  marcada pós-freeze.

### CHK-P1.4 — Ponto fixo de laço

- **Mãe:** CHK-P1 · **Tamanho:** M · **Freeze:** emenda ·
  **Bloqueado por:** CHK-HRD.3, CHK-HRD.8 · **Bloqueia:** —
- **Contexto de decisão.** Não há CFG nem ponto fixo; o desenho compensa com dominância e kill
  conservador ([`flow.py:190`](loxia_core/semantics/flow.py#L190)), o que é sadio e barato, mas
  perde refinos carregados pelo laço. Antes de trocar o desenho, é preciso **medir** quantos
  falsos positivos reais existem (HRD.3) e qual o custo (HRD.8).
- **Escopo (alto nível).** Avaliar CFG-lite ou dupla passada no corpo com junção monótona;
  entrar só se a medida mostrar ganho e o orçamento de performance/falsos positivos fechar.
- **Aceite.** Relatório de medida anexado; decisão registrada (implementar ou recusar); se
  implementar, nenhum falso positivo novo no corpus e `--check` ≤ +20%.

### CHK-P1.5 — Interseção de interfaces (refino)

- **Mãe:** CHK-P1 · **Tamanho:** S · **Freeze:** emenda ·
  **Bloqueado por:** CHK-P0.1 · **Bloqueia:** —
- **Contexto de decisão.** `intersect_types` devolve `NEVER` para dois nominais
  incomparáveis ([`type_ops.py:477`](loxia_core/semantics/type_ops.py#L477)), mas `I1 ∧ I2` é
  habitado. Hoje isso só custa precisão (`is A and is B` perde o refino); não é unsound.
  A decisão é entre documentar "meet parcial" ou introduzir uma interseção **interna**, sem
  sintaxe, usada só pelo refino.
- **Escopo (alto nível).** Decisão registrada; se interna, refino de dois `is` no mesmo
  caminho e acesso a métodos de ambas as interfaces; nada de tipo interseção na superfície.
- **Aceite.** `is A and is B` refina para os dois (métodos acessíveis) ou a recusa fica
  documentada com exemplo; nenhum veredito de programa válido piora.

---

## 7. CHK-ARQ — Arquitetura do checker

**Contexto de decisão.** O checker não é um monólito de código (44 `visit_*`, 188 helpers), é
um monólito de **autoridade**: álgebra, ambiente e fluxo já foram extraídos
([ADR-0141](docs/adr/0141-soundness-de-fluxo-do-checker.md)); algoritmo e diagnóstico
continuam no mesmo objeto (224 sítios de `_error`, 44 campos de estado). O objetivo é
**kernel puro + fronteiras explícitas**, não "arquivo menor". O critério de pronto é o teste
de um salto: *"onde está a regra de X?"* com uma resposta só, e *"quem pode decidir um
tipo?"* com um dono só. A reescrita do checker em Loxia (F6,
[ADR-0149](docs/adr/0149-motores-primarios-thir-e-congelamento.md)) é o horizonte: funções
puras e dados explícitos portam; callbacks e estado mutável, não.

**Fecha quando:** todas as subs fechadas, snapshot idêntico ao da onda 0 (prova de refactor
sem mudança) e `docs/tech/arquitetura.md` atualizado.

### CHK-ARQ.1 — `CheckArtifacts`: um contrato, não nove kwargs

- **Mãe:** CHK-ARQ · **Tamanho:** S · **Freeze:** permitido ·
  **Bloqueado por:** CHK-HRD.1 · **Bloqueia:** CHK-HRD.4, CHK-P1.1, CHK-P1.2
- **Contexto de decisão.** `build_thir` recebe nove tabelas laterais
  ([`thir_build.py:1103`](loxia_core/semantics/thir_build.py#L1103)). Nada garante que o
  consumidor leia só o que o checker publicou, e o contrato checker→THIR é convenção, não
  tipo — embora o THIR já seja tratado como contrato
  ([ADR-0154](docs/adr/0154-fronteira-do-thir.md)).
- **Escopo (alto nível).** Um dataclass imutável com as tabelas; `build_thir` e o engine
  passam a receber um objeto; nenhuma mudança de conteúdo.
- **Aceite.** Assinatura única; snapshot e corpus idênticos; `test_package_layers` verde.

### CHK-ARQ.2 — `CheckMode` em vez de três booleanos

- **Mãe:** CHK-ARQ · **Tamanho:** S · **Freeze:** permitido ·
  **Bloqueado por:** CHK-HRD.1 · **Bloqueia:** CHK-ARQ.3
- **Contexto de decisão.** `_gradual`, `_warn_missing` e `_warn_only` são três booleanos que
  interagem; a matriz vive num ADR, não no tipo. Quatro contextos reais (estrito, `run`,
  `check --gradual`, REPL advisory) viram um enum com propriedades.
- **Escopo (alto nível).** `strict` / `run` / `check_gradual` / `advisory`, com as políticas
  (consistência de `Any`, anotação ausente, bloqueio, adiamento de `lowerable`).
- **Aceite.** Nenhum par de booleanos no construtor; matriz de modos coberta por teste
  combinatório; snapshot idêntico.

### CHK-ARQ.3 — Kernel puro + sink de diagnóstico

- **Mãe:** CHK-ARQ · **Tamanho:** M · **Freeze:** permitido ·
  **Bloqueado por:** CHK-ARQ.1, CHK-ARQ.2, CHK-HRD.1, CHK-HRD.6 · **Bloqueia:** CHK-ARQ.4,
  CHK-HRD.11
- **Contexto de decisão.** Decidir e reportar estão entrelaçados: `TypeOps` recebe
  `error=self._error` e o `Checker` chama `_error` 224 vezes. Um kernel que **retorna**
  diagnósticos é mais testável, permite dedupe/ordenação/filtro num só lugar e é o pré-requisito
  para portar a análise para Loxia. O `ErrorReporter` continua sendo a casca que imprime.
- **Escopo (alto nível).** `check(...) -> CheckResult` (artefatos + lista de diagnósticos);
  `_error` vira acumulador; a política de adiamento `lowerable`/`warn_only` sai do kernel.
- **Aceite.** Snapshot byte a byte idêntico (prova de refactor); testes de checker passam a
  asserir sobre a lista; `ErrorReporter` só na borda.

### CHK-ARQ.4 — Módulos por juízo

- **Mãe:** CHK-ARQ · **Tamanho:** M · **Freeze:** permitido ·
  **Bloqueado por:** CHK-ARQ.3 · **Bloqueia:** CHK-DOC.2, CHK-DOC.4, CHK-ARQ.6
- **Contexto de decisão.** As regras estão espalhadas por 188 helpers; a regra de `is`, por
  exemplo, mora em seis lugares (validação, refino, narrowing, teste de runtime, `same_rep`,
  lowering). O desenho é dividir por **juízo** (`program`, `stmt`, `expr`, `call`, `class_`,
  `enum_`, `lambda`), não por feature, com a regra "um nó novo toca exatamente três lugares:
  política de fluxo, módulo do juízo e testes".
- **Escopo (alto nível).** Extração mecânica, sem mudança de regra; a política de fluxo
  continua centralizada em [`flow.py`](loxia_core/semantics/flow.py).
- **Aceite.** Nenhum arquivo de juízo com mais de ~1.500 linhas; snapshot idêntico; teste de
  cobertura de nós continua verde; mapa de módulos publicado (DOC.4).

### CHK-ARQ.5 — Representação num leaf único

- **Mãe:** CHK-ARQ · **Tamanho:** S · **Freeze:** permitido ·
  **Bloqueado por:** CHK-HRD.1 · **Bloqueia:** CHK-ARQ.7
- **Contexto de decisão.** `_rep_code`/`same_rep` vivem em `execution/type_test.py` e são
  usados pelo checker para decidir `as` de função; o backend e o emissor C têm a sua própria
  tabela. Duas tabelas de representação são um miscompile à espera de divergência.
- **Escopo (alto nível).** Mover para um leaf top-level (ex.: `loxia_core/representation.py`,
  **não** `types` — colide com a stdlib) e fazer checker, `type_test`, THIR e C consumirem a
  mesma tabela.
- **Aceite.** Uma única definição; teste de consistência com o THIR; nenhum import novo
  proibido pelo layer test.

### CHK-ARQ.6 — Um ambiente de escopos, não dois

- **Mãe:** CHK-ARQ · **Tamanho:** L · **Freeze:** permitido ·
  **Bloqueado por:** CHK-ARQ.4 · **Bloqueia:** —
- **Contexto de decisão.** O checker mantém `_scopes`/`_find_decl` em paralelo ao resolver, que
  já calculou `locals: Expr → depth`; o invariante "as duas pilhas concordam" é mantido por
  teste. É dívida arquitetural real, mas de baixo retorno imediato — por isso é a última.
- **Escopo (alto nível).** Ambiente único (profundidade do resolver + tipo por sítio de
  declaração), eliminando a caminhada por nome no checker.
- **Aceite.** Uma autoridade de escopo; snapshot idêntico; nenhum teste de escopo removido.

### CHK-ARQ.7 — Primitivos com testemunha única

- **Mãe:** CHK-ARQ · **Tamanho:** S · **Freeze:** permitido ·
  **Bloqueado por:** CHK-ARQ.5 · **Bloqueia:** —
- **Contexto de decisão.** Primitivos são comparados por **identidade** (`ty is INT`) em mais de
  cem pontos do checker e em pelo menos um do backend; a interning é garantida por construção,
  mas `serialize._decode_ty` cria `Prim(name)` novo
  ([`serialize.py:345`](loxia_core/thir/serialize.py#L345)). Hoje o THIR não volta ao
  checker/lowering, então é uma bomba adormecida — mas é o tipo de incoerência (duas
  testemunhas do mesmo tipo atômico) que um sistema de tipos não pode ter.
- **Escopo (alto nível).** Internar na desserialização **ou** banir `is` sobre `Ty` (só `==`)
  com um teste que detecte a prática; documentar a regra no mapa de arquitetura.
- **Aceite.** Nenhuma comparação por identidade fora do módulo de tipos; teste que reprova
  `is` sobre `Ty` num walk da AST do próprio código (ou lint equivalente).

---

## 8. CHK-HRD — Hardening

**Contexto de decisão.** O que separa um checker profissional de um agregado que funciona não é
LOC: são as fronteiras e os gates. Hoje há I1/I3/I4 e o sweep de soundness; faltam o snapshot
de comportamento, o ratchet monotônico, a instrumentação que mede os buracos, o verificador
entre checker e backend, a cobertura de códigos e o fuzz. Nenhuma sub muda regra de tipo: elas
tornam as regras **observáveis e policiadas**.

**Fecha quando:** todas as subs fechadas e o CI tem os novos jobs (snapshot, ratchet, fuzz,
bench de check).

### CHK-HRD.1 — Snapshot de diagnósticos

- **Mãe:** CHK-HRD · **Tamanho:** S · **Freeze:** permitido ·
  **Bloqueado por:** — · **Bloqueia:** P0.1–P0.4, ARQ.1, ARQ.2, ARQ.5, HRD.2, HRD.8, HRD.9, HRD.13
- **Contexto de decisão.** Não existe artefato que prove que um refactor do checker não mudou
  comportamento. Os snapshots existentes (`thir`, `ll`, `ast`) cobrem a árvore e o backend, não
  o `--check`. Sem ele, canonicalização e refactors são apostas, e mensagens mudam por acidente.
- **Escopo (alto nível).** `make check-snapshot` / `check-snapshot-update` gerando um artefato
  determinístico (código, span, notas, ordem) para todo o corpus com diagnóstico; entrada em
  `make regen` e teste de frescor.
- **Aceite.** Snapshot gerado e versionado; rodar duas vezes dá o mesmo byte; um diagnóstico
  alterado sem update falha o teste; `make regen` o regenera (gate
  `test_makefile_regen.py`).

### CHK-HRD.2 — Ratchet de soundness

- **Mãe:** CHK-HRD · **Tamanho:** S · **Freeze:** permitido ·
  **Bloqueado por:** CHK-HRD.1 · **Bloqueia:** CHK-P0.2, CHK-HRD.3
- **Contexto de decisão.** O `ALLOWED` de [`test_checker_sweep.py`](tests/test_checker_sweep.py)
  já é um ratchet embrionário (com issues #388). Falta torná-lo **monotônico e auditável**:
  cada entrada com issue e motivo, e uma entrada que deixou de falhar quebra o teste. É a mesma
  cultura do `c-ledger` e do `coverage-ratchet`.
- **Escopo (alto nível).** `tests/checker_soundness_allow.toml` (issue, motivo, caso), teste de
  monotonicidade e de "entrada ainda falha"; documentação do procedimento para adicionar.
- **Aceite.** Lista migrada; adicionar entrada sem issue falha; entrada resolvida sem remoção
  falha; nada de `ALLOWED` inline no teste.

### CHK-HRD.3 — Instrumentação de tipos (transiente)

- **Mãe:** CHK-HRD · **Tamanho:** M · **Freeze:** permitido ·
  **Bloqueado por:** CHK-HRD.1, CHK-HRD.2 · **Bloqueia:** CHK-P1.1, CHK-P1.4, CHK-HRD.7
- **Contexto de decisão.** A soundness do checker é argumento, não medida. `matches_type` já é a
  ponte estática→dinâmica; um passe que envolve os pontos onde o checker aplica `assignable`
  (binding, argumento, retorno, escrita de campo) com uma checagem transiente e roda o corpus
  transforma "Aceito ⊋ Roda" em **lista de casos**. É a coisa mais "Loxia" que existe: o
  oráculo como juiz, sem dependência nova.
- **Escopo (alto nível).** Passe de instrumentação atrás de env var de debug (não flag
  pública), checagem transiente, execução no corpus (golden + std + examples), relatório de
  falhas.
- **Aceite.** Toda falha vira entrada do ratchet (ou bug corrigido); custo de teste aceitável;
  nenhuma flag nova na CLI pública.

### CHK-HRD.4 — Verificador THIR

- **Mãe:** CHK-HRD · **Tamanho:** M · **Freeze:** permitido ·
  **Bloqueado por:** CHK-ARQ.1, CHK-HRD.6 · **Bloqueia:** —
- **Contexto de decisão.** A fronteira checker→backend é a que sustenta o I4: o backend não
  pode reinventar tipo. Hoje ele confia; um verificador (totality das tabelas, substituições
  fechadas, nenhum `TyVar`/`ERROR` em tipo de armazenamento, instâncias ground) transforma a
  confiança em prova em tempo de teste.
- **Escopo (alto nível).** Passe de verificação sobre o THIR em teste/debug; erros como
  diagnóstico interno, nunca como recusa silenciosa.
- **Aceite.** O corpus inteiro passa pelo verificador; um THIR artificialmente corrompido é
  detectado; nenhum custo em produção.

### CHK-HRD.5 — Cobertura de códigos de diagnóstico

- **Mãe:** CHK-HRD · **Tamanho:** S · **Freeze:** permitido ·
  **Bloqueado por:** — · **Bloqueia:** —
- **Contexto de decisão.** Todo código tem fase e descrição (teste de docs), mas não há gate de
  que ele seja **emitido** por algum caso. Código morto e caminho não testado passam.
- **Escopo (alto nível).** Varredura do corpus + testes unitários por código; lista de
  exceções declarada (se houver) com motivo.
- **Aceite.** Todo `Code` de `Phase.CHECKER` emitido ao menos uma vez; novo código sem caso
  falha o teste.

### CHK-HRD.6 — Invariantes em debug

- **Mãe:** CHK-HRD · **Tamanho:** S · **Freeze:** permitido ·
  **Bloqueado por:** — · **Bloqueia:** CHK-P0.5, CHK-HRD.4, CHK-ARQ.3
- **Contexto de decisão.** Os invariantes do kernel (mapa total, refino com chave viva,
  substituição fechada, caminho bem formado, `Ty` fechado) são de conhecimento tácito. Em
  `__debug__`, assertá-los no ponto de decisão é o que pega o próximo bug na origem.
- **Escopo (alto nível).** Um módulo de `assert_*` barato chamado nos pontos de fronteira;
  ativo na suíte, inerte em produção.
- **Aceite.** Nenhum custo mensurável no bench; suíte verde com asserts ligados; um invariante
  violado quebra em teste, não em produção.

### CHK-HRD.7 — Fuzz do checker

- **Mãe:** CHK-HRD · **Tamanho:** M · **Freeze:** permitido ·
  **Bloqueado por:** CHK-HRD.3 · **Bloqueia:** —
- **Contexto de decisão.** O checker tem recuperação local (tipo `ERROR` absorvente) e não pode
  levantar exceção em entrada inválida. O fuzz atual cobre o front-end
  ([`fuzz/fuzz_frontend.py`](fuzz/fuzz_frontend.py)), não a análise.
- **Escopo (alto nível).** Gerador de programas bem tipados (devem ser aceitos e, com
  instrumentação, rodar limpos) + mutação de tokens (nunca pode levantar); integração com
  `make fuzz`.
- **Aceite.** Um harness `fuzz/fuzz_checker.py`; nenhum crash em N execuções; achados viram
  caso de regressão.

### CHK-HRD.8 — Benchmark de `--check`

- **Mãe:** CHK-HRD · **Tamanho:** S · **Freeze:** permitido ·
  **Bloqueado por:** CHK-HRD.1 · **Bloqueia:** CHK-P1.4
- **Contexto de decisão.** O ADR-0142 mediu ~4% de custo; não há baseline que impeça regressão
  quadrática (`union` é O(n²) por `candidate not in members`; `join_states` merece olhar). O
  `make bench` mede o interpretador, não o `--check`.
- **Escopo (alto nível).** Caso sintético de ~1.5k funções, baseline versionado, ratchet de
  1.35× como o do runtime.
- **Aceite.** `make bench-check` no CI local; alteração > 1.35× falha; baseline atualizado só
  intencionalmente.

### CHK-HRD.9 — Varredura de fixes

- **Mãe:** CHK-HRD · **Tamanho:** M · **Freeze:** permitido ·
  **Bloqueado por:** CHK-HRD.1 · **Bloqueia:** —
- **Contexto de decisão.** `test_fix.py` cobre casos escolhidos à mão; o LSP oferece os `Fix`
  ao usuário. Um span errado num quick fix é um bug visível que nenhum teste atual pega em
  toda a superfície.
- **Escopo (alto nível).** Aplicar todo fix mecânico do corpus, reparsear e rechecar; exigir
  menos erros e nenhum erro novo; pular os `UNSAFE` que dependem de intenção.
- **Aceite.** Varredura no CI; fix que quebra parse ou piora o diagnóstico falha.

### CHK-HRD.10 — Exaustividade da álgebra

- **Mãe:** CHK-HRD · **Tamanho:** S · **Freeze:** permitido ·
  **Bloqueado por:** — · **Bloqueia:** —
- **Contexto de decisão.** As recursões de `TypeOps` terminam em `return ty`/`return False`
  ([`type_ops.py:299`](loxia_core/semantics/type_ops.py#L299)). Um `Ty` novo cai no default **em
  silêncio**: `substitute` não desce, `occurs` não acha, `assignable` diz "não".
- **Escopo (alto nível).** Defaults viram `_unhandled(ty)`; teste que instancia cada subclasse
  de `Ty` e exercita cada função da álgebra; `_expected_*` idem.
- **Aceite.** Nenhuma função da álgebra com default silencioso; teste de registro cobre todas
  as subclasses.

### CHK-HRD.11 — Dedupe de diagnósticos

- **Mãe:** CHK-HRD · **Tamanho:** S · **Freeze:** permitido ·
  **Bloqueado por:** CHK-ARQ.3 · **Bloqueia:** —
- **Contexto de decisão.** Nós visitados por `_check` e por `_infer` podem reportar o mesmo
  erro duas vezes; o LSP e o `--json` sofrem. Com o sink (ARQ.3), deduplicar é trivial.
- **Escopo (alto nível).** Chave `(código, span primário)`; primeira ocorrência vence; notas
  preservadas.
- **Aceite.** Nenhum diagnóstico duplicado no corpus/snapshot; teste com caso que hoje duplica.

### CHK-HRD.12 — Property tests da álgebra

- **Mãe:** CHK-HRD · **Tamanho:** S · **Freeze:** permitido ·
  **Bloqueado por:** CHK-P0.1 · **Bloqueia:** —
- **Contexto de decisão.** A álgebra não tem leis testadas. Depois da forma canônica, as leis
  valem e podem ser policiadas: `union` comutativa/associativa/idempotente; `assignable`
  reflexiva/transitiva; `substitute ∘ unify` consistente; `same_rep` coerente com o THIR. O
  repo já tem property-based testing ([ADR-0098](docs/adr/0098-property-based-testing.md)).
- **Escopo (alto nível).** Geradores de tipos; as leis acima; integração à suíte rápida.
- **Aceite.** Leis verdes em N amostras; uma violação falha com contraexemplo mínimo.

### CHK-HRD.13 — Determinismo por construção

- **Mãe:** CHK-HRD · **Tamanho:** S · **Freeze:** permitido ·
  **Bloqueado por:** CHK-HRD.1 · **Bloqueia:** —
- **Contexto de decisão.** O determinismo do `--check` já é testado com `PYTHONHASHSEED`
  ([`test_determinism.py:111`](tests/test_determinism.py#L111)), mas `join_states` itera
  interseção de conjuntos ([`flow.py:165`](loxia_core/semantics/flow.py#L165)). Hoje não vaza
  para a saída; a mudança é para que continue assim **por construção**, não por sorte.
- **Escopo (alto nível).** Ordenar joins/notas/dedupe por chave estável; nenhuma mudança de
  conteúdo.
- **Aceite.** Snapshot idêntico; teste de seed continua verde; revisão de todo `set` iterado
  no checker.

---

## 9. CHK-DOC — Documentação e metateoria

**Contexto de decisão.** O código tem as regras, os ADRs têm as decisões, a spec tem o
comportamento — falta o **juízo** e o **envelope de soundness** num só lugar. Sem isso, cada
issue acima reinventa vocabulário, e o usuário não sabe o que o checker promete quando aceita
um programa. É também o que prepara a reescrita em Loxia (F6).

**Fecha quando:** ADR do juízo aceito, índice de regras gerado e docs em passo.

### CHK-DOC.1 — ADR "juízo de tipos e envelope de soundness"

- **Mãe:** CHK-DOC · **Tamanho:** M · **Freeze:** permitido ·
  **Bloqueado por:** — · **Bloqueia:** CHK-DOC.2
- **Contexto de decisão.** Não existe enunciado único de `Γ ⊢ e ⇒ T`, `Γ ⊢ e ⇐ T`,
  `Γ, ρ ⊢ s`, do ambiente de refino e do invariante de dominância, nem a matriz "erro ×
  momento" (o que o check pega, o que é adiado por I1, o que é `E4001`, o que é buraco
  conhecido). A análise de 2026-12-11 produziu esse material; ele precisa virar ADR.
- **Escopo (alto nível).** Juízos; relação `Aceito ⊆ Rebaixa` e `Roda ⊆ Aceito`; tabela
  erro × momento; lista de buracos com issue.
- **Aceite.** ADR aceito, `docs/decisoes.md` atualizado, spec referencia o ADR.

### CHK-DOC.2 — Índice de regras gerado

- **Mãe:** CHK-DOC · **Tamanho:** M · **Freeze:** permitido ·
  **Bloqueado por:** CHK-ARQ.4, CHK-DOC.1 · **Bloqueia:** —
- **Contexto de decisão.** "Onde está a regra de X?" não tem resposta de um salto. Um índice
  constru→regra→código→teste→doc, gerado (como `codes`/`grammar`), e um teste de cobertura que
  exige que todo nó de AST e todo `Ty` tenham entrada, é o que impede o agregado de voltar
  depois da ARQ.4.
- **Escopo (alto nível).** Tabela de regras com IDs estáveis, gerador em `make regen`, teste
  de cobertura.
- **Aceite.** Índice gerado e versionado; nó/tipo novo sem entrada falha o CI.

### CHK-DOC.3 — Corrigir o drift da spec sobre promoção

- **Mãe:** CHK-DOC · **Tamanho:** S · **Freeze:** permitido ·
  **Bloqueado por:** — · **Bloqueia:** —
- **Contexto de decisão.** [`semantica.md:806`](docs/spec/semantica.md#L806) diz "Promotion is
  `Int → Float` only in checking", o que lido isoladamente sugere subtipagem numérica. O
  código e o [ADR-0059 §1](docs/adr/0059-i4-check-limpo-compila.md) promovem **só dentro de
  operadores aritméticos**; em armazenamento/argumento/retorno não há promoção. Além disso, o
  comentário de [`type_ops.py:96`](loxia_core/semantics/type_ops.py#L96) cita o ADR-0058, que
  trata de captura por iteração — a citação correta é o ADR-0059.
- **Escopo (alto nível).** Reescrever a frase para "promotion applies to arithmetic operands
  only; there is no numeric subtyping", varrer a spec por leituras equivalentes e corrigir a
  citação do ADR no comentário.
- **Aceite.** Spec sem ambiguidade; nenhuma referência a ADR errado no checker; nenhuma regra
  alterada (só texto e comentário).

### CHK-DOC.4 — Mapa de módulos do checker no `arquitetura.md`

- **Mãe:** CHK-DOC · **Tamanho:** S · **Freeze:** permitido ·
  **Bloqueado por:** CHK-ARQ.4 · **Bloqueia:** —
- **Contexto de decisão.** [`docs/tech/arquitetura.md`](docs/tech/arquitetura.md) descreve o
  checker como um módulo só; depois da ARQ.4 ele vira um conjunto de juízos com fronteiras.
  A doc de arquitetura é a que os agentes leem antes de mexer.
- **Escopo (alto nível).** Mapa de módulos, dono de cada juízo, fluxo de uma checagem
  (resolver → kernel → artefatos → THIR) e a regra dos três lugares para nó novo.
- **Aceite.** Mapa atualizado, incluindo a regra "um nó novo toca três lugares"; links
  verdes em `make docs-links`.

---

## 10. CHK-P2 — Não-objetivos (decisão, sem subissues)

**Contexto de decisão.** O plano precisa dizer o que **não** vai fazer, com justificativa
teórica, para não reabrir a conversa a cada issue. Emenda ao
[ADR-0107](docs/adr/0107-adiados-e-nao-objetivos.md):

| Não-objetivo | Por que não |
| --- | --- |
| HM completo / generalização fora de `val` | assinaturas são contrato ([ADR-0034](docs/adr/0034-t3c-revertido.md)); mutação e `nil` enfraquecem tipos principais |
| Tipos lineares / ownership | heap compartilhado com GC de Boehm ([ADR-0074](docs/adr/0074-gc-boehm-e-contrato-de-memoria.md)); seria outra linguagem |
| Dependentes / refinamentos com solver | dependência nova e custo imprevisível; I1 exige estático previsível |
| Efeitos algébricos / linhas de efeito | sem `async` nem exceções checadas, sem consumidor; o efeito booleano cobre 80% |
| Elaboração / AST tipada | AST congelada e tipos apagados; evidência que ninguém consome |
| Banco incremental (Salsa-like) | programa achatado; o LSP não tem problema de latência |
| Reescrever o checker agora | freeze 1.4 ([ADR-0167](docs/adr/0167-congelamento-do-interpretador-e-cobertura-1-4.md)); a porta é F6 |

**Aceite.** Emenda aceita; `TIPOS.md` aponta para ela; nenhuma issue futura reabre sem
programa real + ADR.

---

## 11. Grafo de bloqueios (resumo)

| Issue | Bloqueada por | Bloqueia |
| --- | --- | --- |
| HRD.1 | — | P0.1–P0.4, ARQ.1, ARQ.2, ARQ.5, HRD.2, HRD.8, HRD.9, HRD.13 |
| HRD.2 | HRD.1 | P0.2, HRD.3 |
| HRD.3 | HRD.1, HRD.2 | P1.1, P1.4, HRD.7 |
| HRD.4 | ARQ.1, HRD.6 | — |
| HRD.5 | — | — |
| HRD.6 | — | P0.5, HRD.4, ARQ.3 |
| HRD.7 | HRD.3 | — |
| HRD.8 | HRD.1 | P1.4 |
| HRD.9 | HRD.1 | — |
| HRD.10 | — | — |
| HRD.11 | ARQ.3 | — |
| HRD.12 | P0.1 | — |
| HRD.13 | HRD.1 | — |
| ARQ.1 | HRD.1 | HRD.4, P1.1, P1.2 |
| ARQ.2 | HRD.1 | ARQ.3 |
| ARQ.3 | ARQ.1, ARQ.2, HRD.1, HRD.6 | ARQ.4, HRD.11 |
| ARQ.4 | ARQ.3 | DOC.2, DOC.4, ARQ.6 |
| ARQ.5 | HRD.1 | ARQ.7 |
| ARQ.6 | ARQ.4 | — |
| ARQ.7 | ARQ.5 | — |
| P0.1 | HRD.1 | HRD.12, P1.2, P1.5 |
| P0.2 | HRD.1, HRD.2 | — |
| P0.3 | HRD.1 | — |
| P0.4 | HRD.1 | — |
| P0.5 | HRD.6 | — |
| P1.1 | ARQ.1, HRD.3 | — |
| P1.2 | P0.1, ARQ.1 | P1.3 |
| P1.3 | P1.2 | — |
| P1.4 | HRD.3, HRD.8 | — |
| P1.5 | P0.1 | — |
| DOC.1 | — | DOC.2 |
| DOC.2 | ARQ.4, DOC.1 | — |
| DOC.3 | — | — |
| DOC.4 | ARQ.4 | — |

---

## 12. Achados extras incorporados

Coisas encontradas durante a análise que não estavam na P0/P1 original e que entram como
issue ou como critério:

- **Bomba do `Prim`** — identidade de primitivo + desserialização do THIR: virou **ARQ.7**.
- **Diagnóstico duplicado** (`_check`/`_infer`): virou **HRD.11**.
- **`Bool` exaustivo sem `_`**: absorvido por **P1.2**.
- **`E4001` de leitura tipada × leitura aritmética**: é o cerne de **P0.2**.
- **`test_checker_sweep` já é um ratchet**: base de **HRD.2** (não começar do zero).
- **`Fix` com span errado**: **HRD.9**.
- **`union` O(n²)**: entra no baseline de **HRD.8**.
- **Drift da spec sobre promoção** e citação errada do ADR-0058 no comentário de
  `type_ops.py`: **DOC.3**.
- **`Never` é "interno" no ADR-0039 mas está na gramática**: **P0.3**.

---

## 13. Definition of done do plano

- [ ] CHK-P0 fechada e ratchet de soundness ≤ inicial.
- [ ] CHK-HRD.1/2/3 no CI (snapshot, ratchet, instrumentação).
- [ ] CHK-ARQ.1–ARQ.4 fechadas e snapshot idêntico ao da onda 0 (prova de refactor).
- [ ] CHK-DOC.1 e CHK-DOC.2 publicados; `semantica.md` sem drift.
- [ ] I1, I3 e I4 verdes; nenhum `E4xxx` novo; `make c-check` verde.
- [ ] `plano_checker.md` atualizado com o que foi recusado (nada desaparece sem decisão).

---

## 14. Issues abertas

Mães: CHK-P0 [#504](https://github.com/loxia-lang/loxia/issues/504) · CHK-P1 [#505](https://github.com/loxia-lang/loxia/issues/505) · CHK-ARQ [#506](https://github.com/loxia-lang/loxia/issues/506) · CHK-HRD [#507](https://github.com/loxia-lang/loxia/issues/507) · CHK-DOC [#508](https://github.com/loxia-lang/loxia/issues/508)


| ID | Issue |
| --- | --- |
| CHK-P0.1 | [#510](https://github.com/loxia-lang/loxia/issues/510) |
| CHK-P0.2 | [#512](https://github.com/loxia-lang/loxia/issues/512) |
| CHK-P0.3 | [#513](https://github.com/loxia-lang/loxia/issues/513) |
| CHK-P0.4 | [#514](https://github.com/loxia-lang/loxia/issues/514) |
| CHK-P0.5 | [#516](https://github.com/loxia-lang/loxia/issues/516) |
| CHK-P1.1 | [#519](https://github.com/loxia-lang/loxia/issues/519) |
| CHK-P1.2 | [#520](https://github.com/loxia-lang/loxia/issues/520) |
| CHK-P1.3 | [#521](https://github.com/loxia-lang/loxia/issues/521) |
| CHK-P1.4 | [#523](https://github.com/loxia-lang/loxia/issues/523) |
| CHK-P1.5 | [#524](https://github.com/loxia-lang/loxia/issues/524) |
| CHK-ARQ.1 | [#517](https://github.com/loxia-lang/loxia/issues/517) |
| CHK-ARQ.2 | [#525](https://github.com/loxia-lang/loxia/issues/525) |
| CHK-ARQ.3 | [#526](https://github.com/loxia-lang/loxia/issues/526) |
| CHK-ARQ.4 | [#527](https://github.com/loxia-lang/loxia/issues/527) |
| CHK-ARQ.5 | [#528](https://github.com/loxia-lang/loxia/issues/528) |
| CHK-ARQ.6 | [#529](https://github.com/loxia-lang/loxia/issues/529) |
| CHK-ARQ.7 | [#530](https://github.com/loxia-lang/loxia/issues/530) |
| CHK-HRD.1 | [#509](https://github.com/loxia-lang/loxia/issues/509) |
| CHK-HRD.2 | [#511](https://github.com/loxia-lang/loxia/issues/511) |
| CHK-HRD.3 | [#518](https://github.com/loxia-lang/loxia/issues/518) |
| CHK-HRD.4 | [#531](https://github.com/loxia-lang/loxia/issues/531) |
| CHK-HRD.5 | [#532](https://github.com/loxia-lang/loxia/issues/532) |
| CHK-HRD.6 | [#515](https://github.com/loxia-lang/loxia/issues/515) |
| CHK-HRD.7 | [#533](https://github.com/loxia-lang/loxia/issues/533) |
| CHK-HRD.8 | [#522](https://github.com/loxia-lang/loxia/issues/522) |
| CHK-HRD.9 | [#534](https://github.com/loxia-lang/loxia/issues/534) |
| CHK-HRD.10 | [#535](https://github.com/loxia-lang/loxia/issues/535) |
| CHK-HRD.11 | [#536](https://github.com/loxia-lang/loxia/issues/536) |
| CHK-HRD.12 | [#537](https://github.com/loxia-lang/loxia/issues/537) |
| CHK-HRD.13 | [#538](https://github.com/loxia-lang/loxia/issues/538) |
| CHK-DOC.1 | [#539](https://github.com/loxia-lang/loxia/issues/539) |
| CHK-DOC.2 | [#540](https://github.com/loxia-lang/loxia/issues/540) |
| CHK-DOC.3 | [#541](https://github.com/loxia-lang/loxia/issues/541) |
| CHK-DOC.4 | [#542](https://github.com/loxia-lang/loxia/issues/542) |
| CHK-P2 | [#543](https://github.com/loxia-lang/loxia/issues/543) |

Os corpos das issues trazem contexto de decisão, escopo, aceite e as arestas de bloqueio com os números reais; as mães têm o checklist das subs.
