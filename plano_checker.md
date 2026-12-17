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

**Entregue em 2026-12-12.** P0 fechada: #509, #515, #511, #510, #513, #514, #516,
#512 (locais + globais) e #411 — PRs #545–#556; medição F4 em `P0.2`. O detalhe histórico
está nos ADRs 0174/0175, no `CHANGELOG.md` e no `docs/log.md`; o plano abaixo cobre só o que
resta (ARQ, HRD restante, DOC, P2).

**Fechamento da onda em 2026-12-15.** CHK-P1 decidida por inteiro: P1.1 (#519, ADR-0180),
P1.2 (#520, ADR-0177) e P1.5 (#524, ADR-0176) entregues; P1.3 (#521, ADR-0178) com a
implementação pós-freeze na #572; P1.4 (#523, ADR-0181) medida e recusada. O achado #579
(cast de `Any` para container mutável, ADR-0179) foi corrigido, incluindo o follow-up #583
(alias por campo/objeto, narrowing `is` e retorno de agregado fresco em união/opcional).
Na sequência entraram **#574** ([#589](https://github.com/loxia-lang/loxia/pull/589)) —
global de topo declarado depois em corpo diferido é `E3003` fatal, emenda no
[ADR-0175](docs/adr/0175-atribuicao-definitiva-de-globais.md) — e **CHK-ARQ.2–ARQ.4**
(#525/#526/#527; PRs #590–#592): `CheckMode`, kernel `CheckResult` e o split do checker em
módulos por juízo; **CHK-DOC.4** (#542) publicou o mapa de módulos, o dono de cada juízo,
o fluxo e a regra dos três lugares em `docs/tech/arquitetura.md`. **CHK-HRD.7** (#533)
entregou o fuzz do checker (`fuzz/fuzz_checker.py`, gerador bem tipado + mutação de
tokens, suite Hypothesis e alvo Atheris). Em 2026-12-17, **CHK-ARQ.5** (#528) moveu a
tabela de representação para o leaf `loxia_core/representation.py` e gerou as cópias
C/THIR, e **CHK-ARQ.7** (#530) baniu `is` sobre `Ty` fora do módulo de tipos e canonicalizou
a desserialização dos primitivos. Restam ARQ.6 (onda 6), HRD.4/5/9–13, DOC.1–DOC.3,
CHK-P2 e os follow-ups pós-freeze (#567/#572).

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
(CLI/interpretador) e `make bench-check` (`--check`, local).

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

> Ondas 0–2 entregues em 2026-12-12 (P0 e HRD.1/2/6); HRD.3/HRD.8 entregues em 2026-12-14; #579 (ADR-0179) e P1.1 (#519, ADR-0180) entregues e P1.4 (#523, ADR-0181) decidida/recusada em 2026-12-15; #574 (PR #589), CHK-ARQ.2–ARQ.4 (#525/#526/#527, PRs #590–#592), CHK-DOC.4 (#542) e CHK-HRD.7 (#533) entregues na sequência; CHK-ARQ.5 (#528) e CHK-ARQ.7 (#530) entregues em 2026-12-17. Restam ARQ.6 (onda 6), HRD.4/5/9–13 e DOC.1–DOC.3 (P1.3/#572 e P1.5/#567 são pós-freeze; CHK-P2 fica na onda 6).

| Onda | Tema | Issues |
| --- | --- | --- |
| **3** | Instrumentar | concluída: HRD.3, HRD.7 e HRD.8 entregues |
| **4** | Arquitetura | HRD.4, HRD.11, HRD.12, DOC.1 → DOC.2 (ARQ.1–ARQ.5, ARQ.7 e DOC.4 entregues) |
| **5** | Precisão (P1) — decidida | P1.1/P1.2/P1.5 entregues; P1.4 medida/recusada; P1.3 decidida (#572 pós-freeze) |
| **6** | Longo prazo | ARQ.6, P1.3 (#572 pós-freeze), CHK-P2 |

Uma onda só começa quando as issues das ondas anteriores que a bloqueiam estiverem
fechadas. Dentro da onda, as issues são paralelizáveis salvo aresta explícita.

---

## 5. CHK-P0 — Correção e coerência

**Entregue em 2026-12-12.** Todas as subs (#510, #512, #513, #514, #516) e os pré-requisitos
HRD.1/2/6 fechados; ver o resumo no topo. O detalhe histórico está nos ADRs 0174/0175 e no
`CHANGELOG.md`.

---

## 6. CHK-P1 — Precisão e expressividade

**Contexto de decisão.** A P0 fecha os buracos; a P1 ataca a *completude*: o checker rejeita
programas válidos por falta de efeitos (chamada derruba refino), por falta de tipos literais
(exaustividade sintática) e por invariância sem escape (variância). Cada item só entra com
dor medida — o custo é sempre falso positivo ou superfície nova.

**Fecha quando:** todas as subs decididas e fechadas (implementadas ou explicitamente
recusadas com justificativa).

**Entregue em 2026-12-13/15 (CHK-P1 decidida por inteiro):** P1.2
([#520](https://github.com/loxia-lang/loxia/issues/520), ADR-0177), P1.3
([#521](https://github.com/loxia-lang/loxia/issues/521), ADR-0178 → #572 pós-freeze), P1.5
([#524](https://github.com/loxia-lang/loxia/issues/524), ADR-0176 → #567 pós-freeze), P1.1
([#519](https://github.com/loxia-lang/loxia/issues/519), ADR-0180) e P1.4
([#523](https://github.com/loxia-lang/loxia/issues/523), medida e recusada, ADR-0181),
além do achado [#579](https://github.com/loxia-lang/loxia/issues/579) (ADR-0179).
O follow-up [#583](https://github.com/loxia-lang/loxia/issues/583) foi entregue em
2026-12-16 (alias por campo/objeto, narrowing `is` e retorno de agregado fresco em
união/opcional).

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

**Entregue em 2026-12-15 (CHK-ARQ.2–ARQ.4):** ARQ.2
([#525](https://github.com/loxia-lang/loxia/issues/525), PR #590) substituiu os três
booleanos de fase por `CheckMode` em `loxia_core/semantics/check_mode.py`, com emenda no
[ADR-0142](docs/adr/0142-check-por-fases.md); ARQ.3
([#526](https://github.com/loxia-lang/loxia/issues/526), PR #591) fez o kernel retornar
`CheckResult` (`loxia_core/semantics/check_result.py`) e moveu o reporte para a borda
(`loxia/check_report.py`/`ErrorReporter`); ARQ.4
([#527](https://github.com/loxia-lang/loxia/issues/527), PR #592) dividiu o checker em
`loxia_core/semantics/checker/` por juízo (`program`, `stmt`, `expr`, `call`, `class_`,
`enum_`, `lambda_`, `flow_checks`, `views`, `scopes`, `model`, `base`, `types`,
`contract`), com `docs/tech/arquitetura.md` e `tests/test_checker_modules.py` atualizados e
snapshot idêntico.

**Entregue em 2026-12-17 (CHK-ARQ.5 e CHK-ARQ.7):** ARQ.5
([#528](https://github.com/loxia-lang/loxia/issues/528)) moveu `rep_code`/`same_rep` para
o leaf `loxia_core/representation.py`, consumido pelo checker, tree-walk e testes, e
gerou a tabela única para o runtime C (`runtime/representation_gen.h`) e o avaliador THIR
(`loxia_core/thir_eval/representation_gen.lx`) via `runtime/gen_representation.py`; ARQ.7
([#530](https://github.com/loxia-lang/loxia/issues/530)) trocou as comparações de `Ty`
por `==`/`!=`, canonicalizou `Prim` no decode do THIR (`prim(name)`) e adicionou o lint de
AST `tests/test_ty_identity.py`. A onda 4 segue em HRD.4/11/12 e DOC.1 → DOC.2 (DOC.4
entregue); ARQ.6 e CHK-P2 ficam na onda 6.

### CHK-ARQ.5 — Representação num leaf único

- **Mãe:** CHK-ARQ · **Tamanho:** S · **Freeze:** permitido ·
  **Bloqueado por:** — · **Bloqueia:** CHK-ARQ.7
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
  **Bloqueado por:** — · **Bloqueia:** —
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

**Já entregues:** HRD.1 (#545), HRD.2 (#547), HRD.6 (#546), HRD.3
([#518](https://github.com/loxia-lang/loxia/issues/518), instrumentação transiente; achado
[#579](https://github.com/loxia-lang/loxia/issues/579), fechado no
[ADR-0179](docs/adr/0179-view-de-cast-de-any.md) e removido do ratchet; PR #580),
HRD.7 ([#533](https://github.com/loxia-lang/loxia/issues/533), gerador bem tipado +
mutação de tokens; `fuzz/fuzz_checker.py`, `make fuzz-checker` e job Atheris) e HRD.8
([#522](https://github.com/loxia-lang/loxia/issues/522), benchmark local de `--check`;
PR #582).

### CHK-HRD.4 — Verificador THIR

- **Mãe:** CHK-HRD · **Tamanho:** M · **Freeze:** permitido ·
  **Bloqueado por:** — · **Bloqueia:** —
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

### CHK-HRD.7 — Fuzz do checker

- **Mãe:** CHK-HRD · **Tamanho:** M · **Freeze:** permitido ·
  **Bloqueado por:** — · **Bloqueia:** —
- **Contexto de decisão.** O checker tem recuperação local (tipo `ERROR` absorvente) e não pode
  levantar exceção em entrada inválida. O fuzz atual cobre o front-end
  ([`fuzz/fuzz_frontend.py`](fuzz/fuzz_frontend.py)), não a análise.
- **Escopo (alto nível).** Gerador de programas bem tipados (devem ser aceitos e, com
  instrumentação, rodar limpos) + mutação de tokens (nunca pode levantar); integração com
  `make fuzz`.
- **Aceite.** Um harness `fuzz/fuzz_checker.py`; nenhum crash em N execuções; achados viram
  caso de regressão.

### CHK-HRD.9 — Varredura de fixes

- **Mãe:** CHK-HRD · **Tamanho:** M · **Freeze:** permitido ·
  **Bloqueado por:** — · **Bloqueia:** —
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
  **Bloqueado por:** — · **Bloqueia:** —
- **Contexto de decisão.** Nós visitados por `_check` e por `_infer` podem reportar o mesmo
  erro duas vezes; o LSP e o `--json` sofrem. Com o sink (ARQ.3), deduplicar é trivial.
- **Escopo (alto nível).** Chave `(código, span primário)`; primeira ocorrência vence; notas
  preservadas.
- **Aceite.** Nenhum diagnóstico duplicado no corpus/snapshot; teste com caso que hoje duplica.

### CHK-HRD.12 — Property tests da álgebra

- **Mãe:** CHK-HRD · **Tamanho:** S · **Freeze:** permitido ·
  **Bloqueado por:** — · **Bloqueia:** —
- **Contexto de decisão.** A álgebra não tem leis testadas. Depois da forma canônica, as leis
  valem e podem ser policiadas: `union` comutativa/associativa/idempotente; `assignable`
  reflexiva/transitiva; `substitute ∘ unify` consistente; `same_rep` coerente com o THIR. O
  repo já tem property-based testing ([ADR-0098](docs/adr/0098-property-based-testing.md)).
- **Escopo (alto nível).** Geradores de tipos; as leis acima; integração à suíte rápida.
- **Aceite.** Leis verdes em N amostras; uma violação falha com contraexemplo mínimo.

### CHK-HRD.13 — Determinismo por construção

- **Mãe:** CHK-HRD · **Tamanho:** S · **Freeze:** permitido ·
  **Bloqueado por:** — · **Bloqueia:** —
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

**Entregue em 2026-12-15 (CHK-DOC.4):** [#542](https://github.com/loxia-lang/loxia/issues/542)
publicou em `docs/tech/arquitetura.md` a seção `## Checker` com o fluxo
resolver → kernel → `CheckResult` → borda/THIR, o dono de cada juízo e a regra dos três
lugares; `tests/test_checker_modules.py` passou a cobrar que todo módulo do pacote esteja
no mapa. DOC.1, DOC.2 e DOC.3 seguem abertas.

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
  **Bloqueado por:** CHK-DOC.1 · **Bloqueia:** —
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

P0, P1 (P1.1/P1.2/P1.3/P1.4/P1.5 decididas/fechadas), ARQ.1–ARQ.4, DOC.4 e
HRD.1/2/3/6/7/8 entregues; as arestas que os citavam estão satisfeitas.

| Issue | Bloqueada por | Bloqueia |
| --- | --- | --- |
| HRD.4 | — | — |
| HRD.5 | — | — |
| HRD.9 | — | — |
| HRD.10 | — | — |
| HRD.11 | — | — |
| HRD.12 | — | — |
| HRD.13 | — | — |
| ARQ.6 | — | — |
| DOC.1 | — | DOC.2 |
| DOC.2 | DOC.1 | — |
| DOC.3 | — | — |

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
- **`union` O(n²)**: coberto pelo benchmark de `--check` de **HRD.8** (entregue).
- **Drift da spec sobre promoção** e citação errada do ADR-0058 no comentário de
  `type_ops.py`: **DOC.3**.
- **`Never` é "interno" no ADR-0039 mas está na gramática**: **P0.3**.
- **Cast de `Any` para container mutável (#579, ADR-0179)**: achado real do #518; view
  provisória/`CastViewTy`, invalidação e `E3025`, sem runtime novo. O follow-up #583
  fechou alias por campo/objeto, narrowing `is` e retorno de agregado fresco em
  união/opcional (pós-freeze).
- **Global de topo declarado depois em corpo diferido (#574, PR #589)**: `fn`/método/lambda/
  função aninhada lendo `val`/`var` de topo posterior agora recebe `E3003` fatal; os quatro
  canais concordam (emenda no [ADR-0175](docs/adr/0175-atribuicao-definitiva-de-globais.md)).

---

## 13. Definition of done do plano

- [x] CHK-P0 fechada e ratchet de soundness ≤ inicial.
- [x] CHK-HRD.1/2/3/8 (snapshot, ratchet, instrumentação e benchmark local de `--check`).
- [x] CHK-P1.1–P1.5 decididas (P1.1/P1.2/P1.5 entregues; P1.3 com #572 pós-freeze; P1.4 medida e recusada com ADR-0181).
- [x] CHK-ARQ.1–ARQ.5 e CHK-ARQ.7 fechadas e snapshot idêntico ao da onda 0 (prova de refactor).
- [ ] CHK-DOC.1 e CHK-DOC.2 publicados; `semantica.md` sem drift.
- [ ] I1, I3 e I4 verdes; nenhum `E4xxx` novo; `make c-check` verde.
- [x] `plano_checker.md` atualizado com o que foi recusado (nada desaparece sem decisão).

---

## 14. Issues abertas

Entregues em 2026-12-12 (removidas da tabela): CHK-P0.1–P0.5 e CHK-HRD.1/2/6.
Entregues em 2026-12-13/14 (removidas da tabela): CHK-P1.2 (#520), CHK-P1.3 (#521),
CHK-P1.5 (#524), CHK-ARQ.1 (#517), CHK-HRD.3 (#518) e CHK-HRD.8 (#522).
Entregues em 2026-12-15 (removidas da tabela): CHK-P1.1 (#519), CHK-ARQ.2 (#525),
CHK-ARQ.3 (#526), CHK-ARQ.4 (#527) e CHK-DOC.4 (#542); CHK-P1.4 (#523, ADR-0181) foi
decidida e recusada.
Entregue em 2026-12-16 (removida da tabela): CHK-HRD.7 (#533).
Entregues em 2026-12-17 (removidas da tabela): CHK-ARQ.5 (#528) e CHK-ARQ.7 (#530).

Mães abertas: CHK-P1 [#505](https://github.com/loxia-lang/loxia/issues/505) ·
CHK-ARQ [#506](https://github.com/loxia-lang/loxia/issues/506) ·
CHK-HRD [#507](https://github.com/loxia-lang/loxia/issues/507) ·
CHK-DOC [#508](https://github.com/loxia-lang/loxia/issues/508).

| ID | Issue |
| --- | --- |
| CHK-ARQ.6 | [#529](https://github.com/loxia-lang/loxia/issues/529) |
| CHK-HRD.4 | [#531](https://github.com/loxia-lang/loxia/issues/531) |
| CHK-HRD.5 | [#532](https://github.com/loxia-lang/loxia/issues/532) |
| CHK-HRD.9 | [#534](https://github.com/loxia-lang/loxia/issues/534) |
| CHK-HRD.10 | [#535](https://github.com/loxia-lang/loxia/issues/535) |
| CHK-HRD.11 | [#536](https://github.com/loxia-lang/loxia/issues/536) |
| CHK-HRD.12 | [#537](https://github.com/loxia-lang/loxia/issues/537) |
| CHK-HRD.13 | [#538](https://github.com/loxia-lang/loxia/issues/538) |
| CHK-DOC.1 | [#539](https://github.com/loxia-lang/loxia/issues/539) |
| CHK-DOC.2 | [#540](https://github.com/loxia-lang/loxia/issues/540) |
| CHK-DOC.3 | [#541](https://github.com/loxia-lang/loxia/issues/541) |
| CHK-P2 | [#543](https://github.com/loxia-lang/loxia/issues/543) |

Follow-ups abertos fora do plano:
[#567](https://github.com/loxia-lang/loxia/issues/567) e
[#572](https://github.com/loxia-lang/loxia/issues/572) são as implementações pós-freeze de
P1.5 e P1.3.

Os corpos das issues trazem contexto de decisão, escopo, aceite e as arestas de bloqueio com os números reais; as mães têm o checklist das subs.
