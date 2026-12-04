# ADR-0160 — Escopo e janela da 2.0: adiada para o LTS; #291 entra na 1.4

- **Status:** accepted
- **Data:** 2026-11-28
- **Decisores:** Cássio Dalla (dono do projeto) e agente (DSH)
- **Relacionados:** [ADR-0066](0066-orcamento-e-gate-sintatico.md) (gate sintático),
  [ADR-0136](0136-formatter-2-doc-ir.md) (formatter 2.0),
  [ADR-0129](0129-oraculo-do-front-end.md) (AST JSON v2),
  [ADR-0150](0150-objeto-de-classe-nao-e-valor-de-funcao.md) (objeto de classe),
  [ADR-0138](0138-remocao-for-c-style.md) (remoção do `for` C-style),
  [ADR-0152](0152-run-aot-aceitacao-flags-e-cache.md) (`run` AOT),
  [ADR-0161](0161-parenteses-opcionais-em-if-while.md) (#291), #292
- **Implementação:** [`../roadmap.md`](../roadmap.md), [`../../CHANGELOG.md`](../../CHANGELOG.md)
  (nota do Unreleased), #291 (implementação dos parênteses) e #292 (fecha com este ADR)

## Contexto

A #292 foi aberta para decidir **quais dos quatro itens** entrariam na 2.0 e em que janela.
A tabela da issue está desatualizada: três dos quatro já saíram na 1.3.0 e os outros dois
itens citados no contexto (remoção do `for` C-style e `run` AOT por padrão) também. O que
existe hoje:

| item | estado real |
| --- | --- |
| `()` em `if`/`while` | **aberto** — #291, proposta aceita em [ADR-0161](0161-parenteses-opcionais-em-if-while.md) |
| formatter 2.0 | **feito na 1.3.0** — [ADR-0136](0136-formatter-2-doc-ir.md) (fase 2 em 2026-11-23) |
| AST JSON v2 | **feito na 1.3.0** — [ADR-0129](0129-oraculo-do-front-end.md), `SCHEMA_VERSION = 2`, v1 removido |
| objeto de classe fora do tipo `fn` | **feito na 1.3.0** — [ADR-0150](0150-objeto-de-classe-nao-e-valor-de-funcao.md) |
| `for` C-style | **feito na 1.3.0** — [ADR-0138](0138-remocao-for-c-style.md) |
| `run` AOT por padrão | **feito na 1.3.0** — [ADR-0152](0152-run-aot-aceitacao-flags-e-cache.md) |

O dono decidiu que **não há 2.0 agora**: a 2.0 é o marco de LTS, a ser definido quando a
linguagem e o toolchain estiverem prontos; até lá a linha **1.x** continua. A #291 foi aceita
e entra na próxima 1.x (**1.4**) antes do congelamento do corpus no G1/G2. O dono registra
também que a 1.0 foi precoce e que, se pudesse, teria mantido tudo em 0.x; isso é contexto,
não uma renumeração.

## Decisão

1. **A lista está fechada.** Dos itens da #292, três já saíram na 1.3.0 e não precisam de
   issue de implementação; o único aberto é **#291**, aceito no [ADR-0161](0161-parenteses-opcionais-em-if-while.md),
   que entra na **1.4** antes do congelamento do corpus/goldens do G1/G2. Nenhuma issue nova
   para os itens feitos.
2. **2.0 adiada para o LTS.** Não há corte de 2.0 agora; o escopo e a janela da 2.0 serão
   decididos num ADR próprio quando o projeto entrar em modo LTS. Até lá, a linha 1.x recebe
   as mudanças, com as quebras documentadas em "Mudado (quebra)" (o padrão da 1.3.0).
3. **Sem renumeração retroativa.** A 1.0/1.3.0 ficam como estão; voltar a 0.x não é uma ação
   (quebraria PyPI, tags e histórico) e não resolve o que já foi publicado. A observação do
   dono fica registrada como contexto para a definição do LTS.
4. **A versão congelada no G4 é 1.x (1.4)** se a #291 entrar como planejado, não 2.0. O
   `language ≤ N` do plano passa a ter N = 1.4; o número exato é declarado no portão G4.
5. **Migração da #291.** A mudança entra em "Mudado (quebra)" da 1.4 e em `docs/spec/`;
   a quebra é a **saída do formatter** (a forma antiga `if (a)` continua válida como
   agrupamento, então não há recusa de parser nem período de aviso). As quebras da 1.3.0
   continuam documentadas como estão.
6. **Registro.** Este ADR fecha a #292; a #291 continua aberta como issue de implementação.
   O roadmap passa a dizer "2.0 adiada para o LTS" e a listar a #291 como próximo item; o
   CHANGELOG ganha uma nota no Unreleased.

## Consequências

### Positivas

- Não se cria uma release 2.0 vazia só para carimbar quebras que já saíram na 1.3.0.
- A #291 destrava antes do congelamento do corpus, sem re-soak.
- A versão congelada no G4 fica clara (1.4), e a 2.0 fica reservada para o LTS.
- A tabela da #292 é corrigida: três itens já entregues, um aberto.

### Negativas / custos

- A linha 1.x continua recebendo quebras em minors (a 1.3.0 já fez isso); a 2.0/LTS fica como
  decisão futura, sem data.
- A #291 carrega um diff mecânico grande (corpus/snapshots) na 1.4.
- O "Corte da 2.0" do roadmap deixa de ser uma entrega próxima e vira um marco de LTS.

### Neutras

- A 1.3.0 continua sendo a release atual; as notas dela não são reescritas.
- O CHANGELOG ganha uma nota de política, não uma entrada de mudança de linguagem.
- O painel de motores e os portões G1–G4 não mudam.

## Alternativas consideradas

| Alternativa | Por que não |
| --- | --- |
| 2.0 agora | Só teria a #291 como conteúdo novo; as quebras já saíram na 1.3.0; uma major vazia confunde. |
| 2.0 só com a #291 | Uma major para uma mudança de forma canônica do formatter; o padrão da 1.3.0 já aceitou quebras em minor. |
| Voltar a 0.x | Renumeração retroativa; quebra PyPI/tags/histórico e não desfaz o que foi publicado. |
| Adiar a #291 para a 2.0 | Reabriria o corpus/goldens depois do soak; a janela barata é antes do G1/G2. |
| 1.4 sem a #291 | Deixa a única decisão de linguagem aberta e o roadmap ambíguo. |

## Como verificar

- #291 implementada e testada antes do congelamento G1/G2, com a entrada em "Mudado (quebra)"
  da 1.4 e a spec atualizada.
- Roadmap sem "Corte da 2.0" como próxima entrega; a 2.0 aparece como LTS.
- CHANGELOG com a nota do Unreleased; a 1.3.0 intacta.
- G4 registra `language ≤ 1.4`; a 2.0 só ganha ADR próprio no LTS.
- #292 fechada; #291 aberta como implementação; nenhuma issue nova para os itens feitos.

## Referências

- #292 (esta decisão), #291 (parênteses), #284 (F3), [ADR-0161](0161-parenteses-opcionais-em-if-while.md)
- [`../roadmap.md`](../roadmap.md), [`../plano-de-motores.md`](../plano-de-motores.md),
  [`../../CHANGELOG.md`](../../CHANGELOG.md)
