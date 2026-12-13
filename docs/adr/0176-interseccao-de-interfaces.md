# ADR-0176 — Interseção de interfaces: meet parcial agora, interseção interna pós-freeze

- **Status:** accepted
- **Data:** 2026-12-13
- **Decisores:** sessão CHK-P1 (A1)
- **Relacionados:** [ADR-0018](0018-narrowing.md), [ADR-0025](0025-is-e-narrowing.md),
  [ADR-0141](0141-soundness-de-fluxo-do-checker.md), [ADR-0154](0154-fronteira-do-thir.md),
  [ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md),
  [ADR-0173](0173-congelamento-do-backend-no-g3.md), #524, #567
- **Implementação:** regra em [`docs/spec/semantica.md`](../spec/semantica.md); teste de
  limitação em `tests/test_checker_diagnostics.py`; implementação na issue #567
  (pós-freeze).

## Contexto

`intersect_types` devolve `NEVER` para dois nominais incomparáveis
(`loxia_core/semantics/type_ops.py`). Com isso, `x is A and x is B` sobre `x: A | B` não
refina `x`: o acesso a `x.a()`/`x.b()` falha com `E3001` (`Only instances have
properties.`), embora o valor seja habitado — uma classe pode implementar as duas
interfaces. Hoje o custo é precisão, não soundness.

A interseção interna `I1 ∧ I2` resolveria o refino, mas o contrato checker→THIR não a
representa: o `TGet` carrega só `name` + `FnTy`, e o lowering despacha pelo `ty` do
receptor. Apagar `A & B` para `A` faria `x.b()` procurar o método no itab de `A` (slot
errado); apagar para a união `A | B` não representa um método que existe só de um lado. A
correção exige um campo de despacho no THIR (v2) e suporte no backend.

## Decisão

Documentar o **meet parcial** e adiar a interseção interna para pós-freeze
([#567](https://github.com/loxia-lang/loxia/issues/567)). O checker mantém `NEVER` para
dois nominais incomparáveis; nenhum programa aceito hoje deixa de ser aceito. A
documentação e um teste de limitação fixam o comportamento e citam a issue.

A implementação pós-freeze decide entre:

- `IntersectionTy` interno, só no refino, com o THIR publicando o despacho por método (o
  `TGet` ganha a interface/método, v2);
- anotação de interseção na superfície (exigiria o gate [ADR-0066](0066-orcamento-e-gate-sintatico.md)).

## Consequências

### Positivas

- Nenhuma mudança no THIR/backend; a freeze 1.4 e a freeze do backend ficam intactas.
- O limite fica declarado e testado, com o bloqueio técnico medido na issue pós-freeze.

### Negativas / custos

- `is A and x is B` continua sem refinar: programas válidos que usam métodos das duas
  interfaces são recusados (falso positivo).
- Sem sintaxe de interseção, o usuário não tem como anotar o tipo.

### Neutras

- `is A` e `is B` isolados continuam refinando normalmente.

## Alternativas consideradas

| Alternativa | Por que não |
| --- | --- |
| Refinar para um dos membros | deixaria só os métodos daquele lado, e o tipo dependeria da ordem dos `is` |
| Refinar para a união `A \| B` | não permite um membro que só existe de um lado |
| Interseção interna agora | exige THIR v2 + backend; viola a freeze desta onda |

## Como verificar

- `tests/test_checker_diagnostics.py::test_interface_intersection_meet_is_partial` fixa o
  `E3001` do exemplo, com a referência a este ADR e à #567.
- A #567 só fecha quando `x.a()` e `x.b()` compilarem e despacharem certo nos três
  motores, sem perder a aceitação atual.

## Referências

- [#524](https://github.com/loxia-lang/loxia/issues/524) — a fatia.
- [#567](https://github.com/loxia-lang/loxia/issues/567) — a implementação pós-freeze.
- [`docs/spec/semantica.md`](../spec/semantica.md) — a regra visível.
