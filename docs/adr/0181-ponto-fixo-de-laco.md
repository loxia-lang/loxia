# ADR-0181 — Ponto fixo de laço: medir primeiro e recusar

- **Status:** rejected (limitação declarada do [ADR-0141](0141-soundness-de-fluxo-do-checker.md)
  mantida; decisão docs-only)
- **Data:** 2026-12-15
- **Decisores:** Cássio Dalla (dono do projeto) e agente (DSH)
- **Relacionados:** [ADR-0014](0014-identidade-e-invariantes.md) (I1–I4),
  [ADR-0107](0107-adiados-e-nao-objetivos.md) (gatilhos de reabertura),
  [ADR-0141](0141-soundness-de-fluxo-do-checker.md) (merge sem fixpoint e limitação
  declarada), [ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md) (freeze 1.4),
  [ADR-0180](0180-resumos-de-efeito-de-escrita.md) (resumos de escrita),
  [`../../plano_checker.md`](../../plano_checker.md) §6 (CHK-P1.4),
  [`../spec/semantica.md`](../spec/semantica.md)
- **Implementação:** nenhuma (docs-only); relatório de medida neste ADR e na
  [#523](https://github.com/loxia-lang/loxia/issues/523)
- **Issues:** [#523](https://github.com/loxia-lang/loxia/issues/523) (CHK-P1.4)

## Contexto

O [`flow.py`](../../loxia_core/semantics/flow.py) mantém o desenho do
[ADR-0141](0141-soundness-de-fluxo-do-checker.md): um laço é corpo zero-ou-mais, a saída
de `while` junta a entrada refinada pela condição falsa com o fallthrough do corpo e os
estados de `break`, e `for-in` junta entrada, corpo e `break`. Não há CFG nem ponto fixo;
o corpo é chequeado **uma vez** a partir do estado de entrada. O próprio ADR-0141 declara
a ausência de fixpoint e a lista de precisão adiada do
[ADR-0107](0107-adiados-e-nao-objetivos.md) exige três programas reais e o checker em
Loxia (F6) para reabrir CFG completo.

A [#523](https://github.com/loxia-lang/loxia/issues/523) (CHK-P1.4) foi aberta para
avaliar CFG-lite ou dupla passada com junção monótona, mas o aceite obrigava **medir
primeiro**: quantos falsos positivos reais de refino carregado por laço existem no
corpus/cobertura e qual o custo de um ponto fixo. O contexto pós-P0/P1.1 inclui o
freeze 1.4 ([ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md)), o
rachet de `--check` de 1,35× (#522) e o ratchet de soundness/instrumentação (#518/#547),
sem qualquer programa real apontado como vítima da ausência de fixpoint.

## Decisão

1. **Recusar a implementação de ponto fixo/CFG-lite neste ciclo.** A limitação do
   [ADR-0141](0141-soundness-de-fluxo-do-checker.md) permanece declarada e explicada na
   spec; o corpo de `while`/`for-in` continua sendo chequeado uma vez, com junção
   conservadora na saída. Não há mudança de código, teste, snapshot ou corpus.
2. **A recusa é por falta de dor real medida, não por custo de performance.** Em 348
   arquivos válidos policiados (271 entradas de `LEVELS` sem expectativa de erro = 268
   goldens aceitos + 2 `requires: rust` limpos + 1 `expect exit: 3`; 30/31 de `std/`, 10
   `examples/`, 2 `tests/lox/` e 34 self-hosted/bundled) o `--check` estrito teve **0
   erros E3007/E3002 ou perda de refino atribuível a laço**; os 7 goldens aceitos PENDING
   fora de `LEVELS` também são check-clean e têm 0 laços (o total de aceitos na
   instrumentação #518 é 268 + 7 = 275, com **0 falhas** e `allow = []`). Os únicos
   padrões que recusam são seis sondas **construídas** em `/tmp`, não programas reais do
   corpus.
3. **O orçamento de performance não é o gargalo no caso sintético, mas o custo total e o
   risco de manutenção são desproporcionais ao ganho nulo.** O lower bound medido de uma
   segunda passada é ~26,6 ms (≈1% do check in-process do `synthetic_1500`), sem contar
   snapshot/rollback de `types`, diagnósticos e `_narrowings` nem iterações até
   convergência; ainda cabe no `--check ≤ +20%`, porém exigiria um ponto fixo no fluxo
   congelado, com risco de ordem de diagnósticos (I3) e manutenção dobrada até a
   reescrita/porta F6.
4. **A regra de freeze decide a favor do status quo.** O
   [ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md) congela
   interpretador, resolver e checker em 1.4: só correção de regressão/soundness que
   mantenha o corpus byte-idêntico e hardening sem mudança observável é admitido;
   ergonomia/aceitação não justifica emenda no Python congelado, e mudança de aceitação
   é reescopo para a porta F6 após paridade. A medição não mostrou programa real que
   precise de invariantes de laço.

## Relatório de medida

Medição de 2026-12-15, no worktree `523` (base `99180685`; a árvore de `ec84c291` usada
antes do merge da #519 é idêntica). Scripts de medição viveram em `/tmp` e **não**
alteraram o código versionado; o baseline de `--check` não foi regravado.

### 1. Corpus e cobertura

Comando de escopo: `uv run python /tmp/lox523_corpus.py` (em processo, com a mesma API
do checker estrito: `Loxia(max_errors=0)`, `use_file`, `check(source, emit=False)`), sobre
os grupos abaixo. Casos com `# expect error:`/`# expect runtime error:` foram separados
como deliberadamente de erro.

| Grupo | Arquivos checados | `--check` limpo | Com erro | Observação |
| --- | ---: | ---: | ---: | --- |
| `LEVELS` sem expectativa de erro | 271 | 271 | 0 | 268 aceitos + 2 `requires: rust` limpos + 1 `expect exit: 3` |
| `LEVELS` com expectativa de runtime error | 49 | 49 | 0 | 48 não-`rust` + 1 `requires: rust`; separados do total válido; o erro é intencional em runtime, não do checker |
| `std/**/*.lx` | 31 | 30 | 1 | `std/bytes.lx` isolado: `E3014`/`E3006` por mangling de nomes, limitação conhecida do ADR-0141, **não** é laço |
| `examples/*.lx` | 10 | 10 | 0 | |
| `tests/lox/**/*.lx` | 2 | 2 | 0 | `tests/lox/toml/{main,toml}.lx` |
| self-hosted + bundled (`loxia_core/**/*.lx` + `bundled/regex.lx`) | 34 | 34 | 0 | 33 em `loxia_core/`, 1 em `bundled/` |
| **Total válido (sem os 49 deliberados)** | **348** | **347** | **1** | única falha é o `std/bytes.lx` isolado, não atribuível a laço |

Os 7 goldens aceitos PENDING fora de `LEVELS` também passam no `--check` e têm 0 laços;
eles entram no total de 275 aceitos da instrumentação #518, não no recorte de 348. Dos
66 casos `# expect runtime error:` (49 em `LEVELS`, 17 fora), 50 passam no `--check` (49
em `LEVELS`, incluindo `std_regex/limits.lx` rust, + `never_raise.lx` fora); o sweep de
soundness cobre 49 deles (48 em `LEVELS` + `never_raise.lx`; os `requires:` ficam fora
do sweep).

Erros `E3007` (`INVALID_OPERANDS`) ou `E3002` (`ARITY_MISMATCH`) por perda de refino em
laço: **0** nos 348 válidos. Nenhum caso do corpus precisou de entrada nova em ratchet.

Ratchets executados:

- `uv run pytest tests/test_checker_sweep.py -q` — **14 passed**; a varredura cobre
  **49** goldens de erro de runtime com `--check` limpo, `allow` com **5 entradas**
  (as cinco dependentes de valor), **0 offenders / 0 entradas obsoletas**.
- `uv run pytest tests/test_checker_type_instrumentation.py -q` — **46 passed**; a
  varredura cobre **275** goldens aceitos + **30** módulos `std/` + **10** `examples/`
  = **315** execuções no tree-walk (3 `# requires:`, 187 com erro esperado; `std/bytes.lx`
  ignorado como entrada), **0 falhas** e `allow = []` em
  `tests/checker_type_instrumentation_allow.toml`.

### 2. Sondagem de padrões de laço (construídos, não corpus)

Arquivos criados em `/tmp/lox-523-probes/` e checados com
`uv run python main.py --check <arquivo>`; são padrões canônicos **construídos**, não
programas reais do corpus. Os seis recusados são válidos em runtime por inspeção
semântica (executam o caminho que estabelece o refino); os três aceitos mostram o que o
desenho atual já cobre.

| Sonda | Padrão | Resultado do `--check` |
| --- | --- | --- |
| 01 `loop_carried_inside` | `while` usa `x` no corpo depois de `x = "a"` numa iteração anterior | recusa `E3007` em `len(x)` |
| 02 `loop_carried_after` | `while (i < 3)` estabelece `x` no corpo e usa `len(x)` depois do laço | recusa `E3007`; nota cita refino derrubado pela atribuição |
| 03 `while_true_break` | `while (true) { x = "a"; break }` e `len(x)` depois | recusa `E3007` (entrada normal ainda junta o estado sem x) |
| 04 `for_carried` | `for-in` com flag `first`: `x` só é lido depois de uma iteração | recusa `E3007` em `len(x)` |
| 05 `try_finally_sets` | `while (true) { try { break } finally { x = "a" } }` e `len(x)` | recusa `E3007` (limitação declarada do ADR-0141: `finally` estabelece refino, não só invalida) |
| 06 `elif_chain_loop` | `if`/`elif` dentro de `while` carrega `x` para a iteração seguinte | recusa `E3007` em `len(x)` |
| 07 `counter_while` | contador `while (i < 10) { i = i + 1 }` | aceito (exit 0) |
| 08 `invariant_refinement` | refino de parâmetro `x != nil` antes do `while` | aceito (exit 0) |
| 09 `condition_refinement_exit` | `while (value == nil) { value = "a" }` e `len(value)` depois | aceito (exit 0; a saída normal aplica a condição falsa) |

Total: **6 recusas E3007 / 3 aceitos** nas sondas construídas. Nenhuma das seis formas
funcionou como falso positivo real em qualquer um dos 348 arquivos válidos do corpus.

### 3. Custo

- **Benchmark atual:** `make bench-check` (baseline `2087.55 ms` em
  `bench/check_baseline.json`, intacto), duas execuções consecutivas:
  - mediana **2834.2 ms** (mínimo 2824.9 ms), razão **1.36×**;
  - mediana **2840.0 ms** (mínimo 2834.7 ms), razão **1.36×**.
  - As duas execuções ficaram 1 ponto percentual acima do ratchet de 1,35× no ambiente
    local (load average ~4,2; o ADR-0180 registrou ~2,62 s / ~1,25× na mesma base). Como
    esta fatia é docs-only, não há regressão introduzida por ela; a variação é do
    ambiente. O baseline **não** foi atualizado.
- **Laços no caso sintético:** gerador `bench.check.generate_source()` (1.500 funções,
  19.790 linhas), confirmado por AST com `Scanner`/`Parser`:
  **300 `While` + 300 `ForIn`** (as 300 de cada tipo previstas no gerador).
- **Laços no corpus medido (válidos):** AST por arquivo nos mesmos grupos:
  - `LEVELS` válidos: 23 `while` + 56 `for-in`;
  - `std/`: 127 `while` + 68 `for-in`;
  - `examples/`: 2 `while` + 7 `for-in`;
  - `tests/lox/`: 23 `while` + 3 `for-in`;
  - self-hosted/bundled: 69 `while` + 255 `for-in`;
  - **total: 244 `while` + 389 `for-in` = 633 laços** em 348 arquivos.
  - Separadamente, os 66 casos com expectativa de runtime error somam 2 `while` + 3
    `for-in` (os 2 `while` em `std_regex/limits.lx`, rust); os 65 sem `requires:` somam
    0 `while` + 3 `for-in`.
- **Tempo nos visitantes de laço/corpo (instrumentação transitória em `/tmp`, sem
  editar o repositório):** monkeypatch de `Checker.visit_while_stmt` e
  `Checker.visit_for_in_stmt` em volta dos métodos originais, com `time.perf_counter`
  e `Loxia.check` in-process no `synthetic_1500`:
  - check in-process sem instrumentação (3 execuções): 2,486 s / 2,603 s / 3,049 s
    (mediana 2,603 s);
  - visitantes de laço/corpo: **26,6 ms** no total (0,0181 s em `while` + 0,0085 s em
    `for-in`; 300 + 300 chamadas), **~0,9–1,0%** do check in-process;
  - **lower bound de um ponto fixo/dupla passada:** pelo menos uma segunda passada por
    cada corpo de laço, ou seja, **≥ 26,6 ms** (~1% do check in-process, <2% do
    `make bench-check`), mais snapshot/rollback de `types`, diagnósticos e `_narrowings`
    e possivelmente mais de uma iteração até a junção monótona convergir; esse custo
    adicional não foi cobrado no lower bound. O `--check ≤ +20%` do aceite não seria o
    bloqueio numérico neste caso sintético; o bloqueio é o ganho nulo real e o risco de
    reescrever fluxo congelado/ordem de diagnósticos (I3).

## Consequências

### Positivas

- Mantém o checker barato, determinístico e coberto pelos ratchets atuais sem introduzir
  estado de ponto fixo, rollback de `types`/diagnósticos ou risco de ordem instável de
  diagnósticos (I3).
- Preserva o freeze 1.4 e a regra do [ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md):
  nenhuma reescrita de fluxo em Python que a porta F6 (checker em Loxia) substituiria.
- Registra números reproduzíveis para que a reabertura seja por dor real medida, não
  por simetria ou preferência de desenho.

### Negativas / custos

- Programas válidos com refino carregado pelo laço (os seis padrões das sondas)
  continuam recusados com `E3007` no `--check` estrito. É uma limitação de precisão
  declarada, não um furo de soundness; o usuário re-testa (`is`/`!= nil`) ou move o
  teste para antes do laço.
- Se aparecer um programa real que dependa de invariantes de laço, a tarefa volta à
  fila com um custo de implementação/risco de I3 não medido neste ADR além do lower
  bound de 26,6 ms.
- O relatório usa scripts temporários em `/tmp`; a reprodução futura precisa repetir o
  escopo e os comandos aqui registrados (não há harness versionado específico para
  fixpoint de laço).

### Neutras

- Sem sintaxe, runtime, backend, THIR, ABI, diagnóstico novo, corpus ou snapshot
  alterado.
- O `make bench-check` local ficou em 1,36× (acima do ratchet de 1,35×) por variação do
  ambiente; a fatia não toca código de performance e o baseline permanece o versionado.

## Alternativas consideradas

| Alternativa | Por que não |
| --- | --- |
| CFG-lite com blocos/arestas e ponto fixo de refinamentos | Sem programa real no corpus/cobertura que ganhe; reescreve o fluxo, ameaça a ordem dos diagnósticos (I3) e o freeze; a medição não mostra dor para justificar a manutenção até F6. |
| Dupla passada no corpo com junção monótona, sem CFG completo | Mesmo ganho nulo medido e ainda exige snapshot/rollback de `types`/diagnósticos/`_narrowings`; o lower bound barato (~26,6 ms) não compensa o risco de mudar aceitação e snapshots sem caso real. |
| Rejeitar as sondas de laço como erros esperados e documentar `is`/`elif` | É o que já acontece; o ADR apenas mantém a limitação e registra o critério de reabertura. |
| Reabrir por simetria com outras linguagens | Não passa no portão do [ADR-0014](0014-identidade-e-invariantes.md): a ausência não dói em programa real e não há ganho medido. |

## Como verificar / Revisitar

- **Verificação desta decisão:** o commit é docs-only; `make check`/gates de docs e
  checker, `tests/test_docs_index.py`, `tests/test_docs_consistency.py`,
  `tests/test_agents_docs.py`, `tests/test_checker_flow.py`,
  `tests/test_checker_sweep.py` e `tests/test_checker_type_instrumentation.py` devem
  passar sem diff de código/corpus/snapshot. A limitação continua visível em
  [`../spec/semantica.md`](../spec/semantica.md) (merge de `while`/`for-in`) e no
  [ADR-0141](0141-soundness-de-fluxo-do-checker.md).
- **Revisitar quando (critério objetivo):** (a) pelo menos um programa real do corpus ou
  de cobertura — idealmente três, gatilho do
  [ADR-0107](0107-adiados-e-nao-objetivos.md) — for recusado com `E3007`/`E3002` por
  refino carregado por laço, isto é, o padrão existir fora de `/tmp`; **e** (b) o
  checker estiver na porta F6 (Loxia) ou houver decisão explícita de reabrir o Python
  congelado sob o [ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md); **e**
  (c) o ganho de aceitação for medido com snapshots/diffs revisáveis e o custo fechar
  no ratchet de `--check` (≤1,35×/≤+20%) com ordem de diagnósticos estável (I3). Abrir
  uma issue de decisão/ADR novo antes de implementar; a limitação só sai da spec junto
  com o caso real e a medição nova.

## Referências

- [#523](https://github.com/loxia-lang/loxia/issues/523) — CHK-P1.4, ponto fixo de laço.
- [ADR-0141](0141-soundness-de-fluxo-do-checker.md) — soundness de fluxo, merge sem
  fixpoint e limitação declarada.
- [ADR-0107](0107-adiados-e-nao-objetivos.md) — gatilhos para CFG/precisão adiada.
- [ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md) — freeze 1.4.
- [ADR-0180](0180-resumos-de-efeito-de-escrita.md) — resumos de escrita e baseline de
  `--check` (~1,25×).
- [`../../plano_checker.md`](../../plano_checker.md) §6 (CHK-P1.4) e
  [`../spec/semantica.md`](../spec/semantica.md).
