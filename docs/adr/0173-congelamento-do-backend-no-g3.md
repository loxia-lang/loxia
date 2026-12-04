# ADR-0173 — Congelamento do backend Python no G3

- **Status:** accepted
- **Data:** 2026-12-04
- **Decisores:** Cássio Dalla (dono do projeto) e agente (DSH)
- **Relacionados:** [ADR-0149](0149-motores-primarios-thir-e-congelamento.md) (motores e
  congelamento por módulo), [ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md)
  (congelamento do interpretador na 1.4), [ADR-0171](0171-f4-emite-c.md) (F4 emite C11),
  [ADR-0154](0154-fronteira-do-thir.md) (THIR), [ADR-0059](0059-i4-check-limpo-compila.md)
  (I4), [ADR-0160](0160-escopo-e-janela-da-2-0-adiada-para-o-lts.md) (2.0 adiada)
- **Implementação:** [#338](https://github.com/loxia-lang/loxia/issues/338) (F4, G3),
  [`loxia_core/backend/`](../../loxia_core/backend/), [`docs/plano-de-motores.md`](../plano-de-motores.md)

## Contexto

O [ADR-0149](0149-motores-primarios-thir-e-congelamento.md) §5 congela o Python **por
módulo**, em portões de paridade: interpretador → lowering → front → checker. O
interpretador congelou na 1.4 ([ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md)).
Falta a fatia do **lowering e do driver**: o `plano-de-motores.md` diz que a F4 congela
"lowering+driver" no G3, mas não define

- **o que exatamente** congela (`loxia_core/backend/**`? o driver? o caminho de compilação em
  `loxia/engine.py`?);
- **o que `run`/`build` fazem** no corpus congelado e fora dele — o corpus é a evidência da
  paridade ou uma lista fechada de programas aceitos;
- **qual a janela de vida do `--emit=ll`**, que ainda é o artefato de inspeção e a saída do
  backend Python.

Sem essa definição "congelar" é uma palavra: o driver pode continuar mudando a semântica de
build e cache, e a promessa "linguagem ≤ 1.4" passaria a depender de código que se move. O
G5 já diz que os dois emissores coexistem só durante a F4; o que falta é o contrato do
período entre o G3 e o G5.

## Decisão

**No G3 congela `loxia_core/backend/**` — o lowering e o driver — como o emissor de
referência da linguagem ≤ 1.4; o `--emit=ll` sobrevive como artefato de inspeção até o G5 e
o caminho nativo do Python deixa de ser servido ao usuário.**

Os detalhes que a tornam implementável e auditável:

1. **Superfície congelada:** `loxia_core/backend/**` inteiro (lowering, IR de controle,
   `llvm_ir.py`, `driver.py`) e as expectativas golden que o fixam (`tests/test_backend.py`,
   o corpus diferencial). `loxia/engine.py` **não** congela por si: mudanças no caminho de
   compilação (`prepare_thir`/`compile_prepared`) são permitidas só quando o corpus
   congelado continua **byte a byte** idêntico.
2. **Regra do congelamento** (a mesma do ADR-0167): nenhuma feature nova; só correção de
   regressão que mantenha o corpus byte a byte e endurecimento sem mudança observável. Um
   PR que toque `backend/**` depois do G3 declara no corpo que é correção de regressão e
   mostra o corpus inalterado.
3. **No G3, `loxia build` e `loxia run` compilam com o compilador em Loxia para todo
   programa da linguagem ≤ 1.4** — não só para os arquivos do corpus. O corpus é **evidência**
   da paridade (G1 393/393), nunca uma lista fechada de programas aceitos. Nó não
   representável é recusa explícita `E4001` (`not supported by the backend yet`); não existe
   fallback para o backend Python.
4. **`--emit=ll` continua** no backend Python congelado, como artefato de inspeção, e é
   marcado **deprecated** em `docs/` no G3. O G5 o remove (ou o move para `oracle/`,
   conforme o caso). Até o G5 ele é também a referência `.ll` do diferencial.
5. **O backend Python congelado continua no repositório e nos testes** até o G5, como
   referência do corpus. Não é removido no G3.
6. **Não congelam:** o runtime C (é o produto, ADR-0074/0087), o CLI/tooling (pode ficar em
   Python indefinidamente, ADR-0149), o THIR (congelado pelo próprio schema, ADR-0154/0156),
   o compilador em Loxia (é a entrega da F4) e `loxia_core/c_backend/`.
7. **Escopo da promessa:** "linguagem ≤ 1.4". Sintaxe da 2.0 está adiada para o LTS
   ([ADR-0160](0160-escopo-e-janela-da-2-0-adiada-para-o-lts.md)); programa com superfície
   posterior não é recusado por *feature detection* — ele simplesmente não é 1.4 e não há
   promessa.

## Consequências

### Positivas

- **O G3 passa a ter um contrato verificável:** o corpus byte a byte, o `--emit=ll` como
  artefato de inspeção e uma regra clara para o que pode mudar depois.
- **A promessa deixa de depender de arquivos:** "≤ 1.4" vale para qualquer programa, e a
  evidência é o corpus — o mesmo critério que o ADR-0167 já usa no interpretador.
- **O G5 fica pré-definido:** o que sai é o caminho Python servido ao usuário, não o
  oráculo; não há decisão nova no fim da fase para remover o que já não é necessário.

### Negativas / custos

- **Dois emissores até o G5.** Qualquer bug de semântica encontrado depois do G3 precisa ser
  corrigido no compilador em Loxia e, se também estiver no Python, no backend congelado —
  corrigi-lo lá é "regressão", não feature, e o corpus precisa continuar idêntico.
- **O backend Python vira peça de museu:** código que ninguém deve melhorar, mas que
  continua sendo executado pelos testes. O risco de apodrecimento é aceito e endereçado
  pelo G5.
- **`--emit=ll` fica deprecated antes de ser removido:** dois artefatos de inspeção
  (`--emit=ll` e `--emit=c`) coexistindo por uma fase, com documentação dizendo qual é o
  novo.
- **A regra "correção de regressão" depende de julgamento humano.** Não há gate mecânico
  que distinga correção de feature em `backend/**`; o policiamento é revisão de PR + o
  corpus byte a byte.

### Neutras

- O interpretador já estava congelado; o G3 congela a segunda fatia e deixa a terceira (front)
  para o F5.
- O schema do THIR não muda: o congelamento é do emissor, não do contrato de entrada.

## Alternativas consideradas

| Alternativa | Por que não |
| --- | --- |
| Congelar só o lowering e deixar o driver vivo | O driver decide cache, flags, heap e sanitização de diagnóstico — a semântica de build poderia divergir do emissor novo sem o corpus perceber. |
| Congelar todo o `loxia/` (CLI) | O CLI/tooling pode continuar em Python indefinidamente (ADR-0149); congelá-lo bloquearia LSP, MCP e flags sem ganho de paridade. |
| Remover o backend Python no G3 | Perde o oráculo e o `.ll` de inspeção antes da janela de duas releases sem rollback que o G5 exige. |
| Tratar o corpus como lista fechada de programas aceitos | Transformaria 393 casos em "tudo o que a linguagem faz"; programas válidos da 1.4 ficariam de fora e a promessa viraria mentira. |

## Como verificar

- **Paridade no G3:** o binário do compilador em Loxia bate com o tree-walk nos três canais
  no corpus congelado (G1 393/393) e a recusa é `E4001`, nunca fallback.
- **Corpus byte a byte:** `tests/test_backend.py` e os goldens continuam verdes; um PR que
  toque `backend/**` mostra o corpus inalterado.
- **`--emit=ll` vivo:** o caminho Python continua emitindo o `.ll` de inspeção até o G5 e a
  doc o marca como deprecated a partir do G3.
- **I4:** `test_i4_check_limpo_nunca_vira_erro_de_tipo_no_lowering` continua verde no
  compilador novo.

**Critério para revisitar:** (a) um bug de semântica aparecer nos dois emissores com
correções incompatíveis — nesse caso o congelamento vira "só o oráculo", não o código de
produção; (b) o G5 escorregar além de duas releases e o backend congelado virar custo de
manutenção real; (c) surgir uma feature 1.4 que exija mexer no backend Python.

## Referências

- [#338](https://github.com/loxia-lang/loxia/issues/338) — F4, fatias S1–S9 e G3/G4.
- [ADR-0149](0149-motores-primarios-thir-e-congelamento.md) — o congelamento por módulo.
- [ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md) — a regra que este ADR
  estende ao lowering.
- [ADR-0171](0171-f4-emite-c.md) — o emissor novo e o G5.
- [`docs/plano-de-motores.md`](../plano-de-motores.md) — fases e portões.
