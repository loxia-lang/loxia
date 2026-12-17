# ADR-0180 — Resumos conservadores de efeito de escrita no checker

- **Status:** accepted
- **Data:** 2026-12-15
- **Decisores:** Cássio Dalla (dono do projeto) e agente (DSH)
- **Relacionados:** [ADR-0141](0141-soundness-de-fluxo-do-checker.md),
  [ADR-0142](0142-check-por-fases.md),
  [ADR-0154](0154-fronteira-do-thir.md),
  [ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md),
  [ADR-0179](0179-view-de-cast-de-any.md),
  [`../spec/semantica.md`](../spec/semantica.md),
  [`../tech/arquitetura.md`](../tech/arquitetura.md),
  [`../../plano_checker.md`](../../plano_checker.md) §2/§6
- **Implementação:** [`loxia_core/semantics/checker/`](../../loxia_core/semantics/checker/)
  (`_HeapEffectFrame`, `_call_writes_heap`, `_call_may_run_user_code`),
  [`loxia_core/semantics/check_artifacts.py`](../../loxia_core/semantics/check_artifacts.py)
  (`CheckArtifacts.write_effects`),
  [`tests/test_checker.py`](../../tests/test_checker.py),
  [`tests/test_thir_boundary.py`](../../tests/test_thir_boundary.py),
  [`tests/cases/pure_method_field_refinement.lx`](../../tests/cases/pure_method_field_refinement.lx),
  [`tests/corpus_manifest.py`](../../tests/corpus_manifest.py)
- **Issues:** [#519](https://github.com/loxia-lang/loxia/issues/519) (CHK-P1.1)

## Contexto

O [ADR-0141](0141-soundness-de-fluxo-do-checker.md) decidiu que uma chamada de usuário
derruba todo refino de campo/índice e de `var` capturado, porque sem alias/efeitos não há
como saber o que ela escreveu. Só as nativas puras conhecidas (`print`, `len`, `str`,
`repr`, `chars`, métodos não mutadores de `List`/`Map`) preservavam o refino. O exemplo do
[ADR-0142](0142-check-por-fases.md) era um falso positivo de programa válido:

```lox
if (p.nome != nil) {
  p.registrar()       # método que só lê/calcula
  print(len(p.nome))  # E3007: o refino foi derrubado pela chamada
}
```

O [#579](https://github.com/loxia-lang/loxia/issues/579) já precisou de um resumo
sintático conservador (`_compute_write_effects`/`_call_writes_containers`) para decidir se
uma chamada invalida views de cast de `Any`. Esse resumo cumpre o papel das views, mas não
representa o efeito de heap de uma função/método no passe do corpo nem responde à pergunta
"esta chamada de usuário pode escrever estado observável?".

## Decisão

1. **Resumo `escreve_heap` conservador por função/método/lambda.** O checker acumula o
   efeito enquanto checa o corpo (`_HeapEffectFrame`), no reticulado de dois pontos
   (`false < true`): começa em `false` e vira `true` no primeiro:
   - `Set` (campo) ou `IndexSet` (índice), direto ou via alias;
   - método mutador de container (`push`/`pop`/`remove`);
   - atribuição a variável capturada ou global (fora do escopo local da função), o que é
     observável pelo chamador; atribuição a local/parâmetro não conta;
   - `for-in` sobre tipo de usuário (`ClassTy`/`InterfaceTy`) ou tipo não provadamente
     iterável nativo (`Range`/`String`/`Bytes`/`List`/`Map`/tupla), porque executa
     `iter`/`next` do usuário;
   - chamada a função/método escritor, construtor, alvo desconhecido, valor de
     função/lambda/callback/`Any`, dispatch virtual (classe/interface) cuja hierarquia
     inclua implementação não provadamente pura, ou função ainda não checada/declarada
     depois;

   Só fica `false` o corpo que apenas lê/calcula e chama nativas puras atuais ou
   funções/métodos diretos já checados e também `false`. Dependência para frente ou
   recursiva é `true`: o resumo de uma função só é publicado quando o corpo termina (os
   defaults são literais constantes pelo parser e não executam código de usuário), nunca
   otimista por uma entrada incompleta.

2. **Publicação no contrato.** O resumo é publicado em
   `CheckArtifacts.write_effects: dict[Function | Lambda, bool]`, no objeto `frozen` do
   contrato CHK-ARQ.1 (#517). `build_thir` mantém a mesma
   assinatura e **não** consome o campo; o schema do THIR e a ABI não mudam.

3. **Uso na invalidação.** `_call_may_run_user_code` consulta o resumo: chamada nativa pura
   atual e métodos de `List`/`Map` mantêm o comportamento anterior; chamada direta de
   usuário usa o resumo (`false` só se todos os alvos diretos conhecidos forem `false`);
   alvo desconhecido/valor de função/lambda/construtor/`Any`/dispatch com override
   escritor/desconhecido conta como `true`. Assim, uma chamada provadamente pura preserva
   refinos de campo/índice e de `var` capturado/global; escritor/desconhecido continua
   invalidando como antes.

4. **Relação com o ADR-0179.** O resumo sintático de containers de
   `_compute_write_effects`/`_call_writes_containers` continua sendo o usado pela
   invalidação das views de cast: uma função que escreve container continua contando como
   escritora para as views, uma pura não as invalida, e a precisão não regride. O novo
   resumo de heap não substitui nem varre a AST de novo; é acumulado no passe do corpo.

5. **Sem superfície nova.** Sem sintaxe, sem ABI, sem mudança em `FnTy`/tipo das funções,
   sem diagnóstico/E4xxx novo, sem tocar backend/runtime/c_backend/interpreter/resolver.

### Freeze e aceitação

A issue é `Freeze: emenda` ([ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md)).
A emenda é de **precisão de fluxo**: alarga a aceitação de programas válidos que hoje
recebem um falso positivo de refino, mantendo o resumo estritamente conservador (nunca
otimista). Nenhum programa aceito hoje passa a ser recusado; o corpus ganha o caso aceito
`pure_method_field_refinement.lx` (`l6`) e os snapshots de oráculo/THIR/LL registram só o
novo caso. O custo foi medido no benchmark local de `--check` (#522): mediana de 5
amostras ~2,79 s antes / ~2,62 s depois (razão ~1,25× contra o baseline de 2.087,55 ms,
dentro do ratchet de 1,35×) sem alterar `bench/check_baseline.json`.

## Consequências

### Positivas

- O falso positivo do ADR-0142 fica limpo: método/função provadamente puro depois de um
  refino de campo/índice ou de capturada/global não derruba mais o refino.
- O contrato `CheckArtifacts` passa a publicar o resumo por nó de função/lambda, reutilizável
  por tooling e testado como campo do objeto `frozen`, sem alterar o THIR.
- O resumo é acumulado no mesmo passe do corpo, sem nova varredura AST significativa, e
  preserva a invalidação conservadora das views de cast do ADR-0179.

### Negativas / custos

- O resumo é conservador: chamada a função declarada depois, recursão, callback/lambda por
  valor, dispatch virtual com override desconhecido/escritor e nativas ainda tratadas como
  do usuário continuam derrubando refinos (falso positivo possível, nunca falso negativo).
- O resumo sintático de containers do ADR-0179 coexiste com o resumo de heap para manter
  a precisão das views exatamente como estava; são duas noções ligadas por testes.

### Neutras

- Sem sintaxe, sem runtime/backend/THIR/ABI, sem código de diagnóstico novo.
- O `test_thir_boundary` continua verde: `build_thir` mantém a assinatura, é o único leitor
  das tabelas e não consome `write_effects`.

## Emenda 2026-12-17 — módulos nativos não escrevem heap Loxia (#617)

Correção de precisão: `_call_writes_heap` passa a tratar chamadas a membros de
`NativeModuleTy` (`math.sqrt`, `Int.parse`, `fs.*`, ...) como **não escritoras** de heap
Loxia, alinhando-as ao que `_call_writes_containers` já fazia desde o ADR-0179. Nenhuma
função de módulo nativo recebe callback que possa mutar heap Loxia nem escreve em
container Loxia; o estado do host não é observável por refinamento de campo/índice. O
resumo `escreve_heap` continua conservador para chamadas de usuário e desconhecidas.
Nenhuma mudança de aceitação de soundness: só um falso positivo de refino deixa de ser
recusado (`tests/test_checker.py::test_native_module_calls_preserve_field_refinement`).
As demais chamadas nativas sem efeito de heap continuam cobertas pelo mesmo caso.

## Emenda 2026-12-17 — resumo checado único para refinamentos e views (#616)

O resumo sintático paralelo (`_write_effects`/`_compute_write_effects`) foi removido. O
`_HeapEffectFrame` acumulado no passe do corpo passa a publicar um único
`_EffectSummary(heap, containers)` por função/método/lambda (#616):

- `heap` é a projeção já publicada em `CheckArtifacts.write_effects` e consultada por
  refinamentos/capturadas;
- `containers` é a projeção consultada por `_call_writes_containers` para invalidar views
  de cast: `IndexSet` e `for-in` de tipo de usuário/`Any` marcam `containers` (além de
  `heap`); chamadas de usuário usam o `containers` dos alvos diretos/despachados já
  checados, com dependência para frente/desconhecida/override/construtor sem `init`
  checado conservadoramente `true`; um receptor de classe/interface sem método
  despachado (por exemplo um campo chamável) também é `true`, sem allow-list por nome
  (`get`/`has`/`keys`/`values` não são resgatados); nativas puras, membros de módulo
  nativo (#617), construtores de enum e métodos de `List`/`Map` (exceto
  `push`/`pop`/`remove`) são não-escritores.

Assim as duas autoridades viram uma só: os dois repros da #616 passam a ser `E3025`
(`for-in` de iterador de usuário e campo de função chamado `write`, colidindo com o membro
do módulo nativo `io`, que o resumo sintático considerava puro); um campo chamável chamado
`get`/`has`/`keys`/`values` também deixa de ser tratado como puro. Um `init` que só
atribui campos em `this` não é escritor de container e `foo.pure_m()` continua puro.

**Custo de precisão declarado:** como no `heap`, dependência para frente e recursão são
desconhecidas e valem `true` também na projeção `containers`; uma função pura declarada
depois do chamador (ou recursão pura) pode gerar `E3025` falso, e o resultado passa a
depender da ordem de declaração. O resumo sintático antigo fazia ponto fixo global antes
dos corpos e aceitava esses programas; a troca é aceita para manter uma única autoridade
checada e conservadora, alinhada ao item 1 desta ADR. Regressões explícitas:
`tests/cases/errors/any_cast_stale_forward_pure.lx` e
`tests/cases/errors/any_cast_stale_callable_field_get.lx`; o follow-up de precisão
(ordem-independente para alvos puros) fica fora desta emenda.

`_compute_write_effects` foi renomeado para `_collect_program_metadata` e só coleta
declarações; `_write_effects`/`_compute_write_effects` não existem mais. Sem mudança de
THIR/ABI/backend/sintaxe, sem diagnóstico novo.

## Alternativas consideradas

| Alternativa | Por que não |
| --- | --- |
| Fixed point global de efeitos antes do check | Inventaria resumo para função ainda não checada (dependência para frente otimista) e pagaria nova varredura; o passe do corpo já tem o acumulado barato. |
| Reusar o resumo sintático de containers do #579 para heap | Ele não modela `Set`, escrita em capturada/global nem construtor; a #616 o aposentou em favor de uma projeção `containers` no mesmo resumo checado. |
| Considerar toda chamada de usuário pura ou não invalidar | Furo de soundness (escrita via alias/override/global/capturada); o reticulado nunca é otimista. |
| Mover a decisão ao backend | Viola I4 (o checker é a fonte única) e não mudaria o `--check`/LSP; o resumo é decisão de fluxo do checker. |
| Publicar no THIR (campo novo no schema) | Muda schema/THIR v1 sem consumidor; o resumo é do checker e o `build_thir` não o usa. |

## Como verificar

- `tests/test_checker.py`: método puro preserva refino (ADR-0142); função/capturada/global
  pura preserva refino; nativa pura vs usuário; negativos de escrita direta em campo/índice,
  alias, `push`/`pop`/`remove`, escrita indireta, valor de função, lambda, callback, override
  de subclasse/interface, construtor, capturada/global, função declarada depois;
  `CheckArtifacts.write_effects` publicado em objeto `frozen` com funções/métodos/
  lambdas puros e escritores.
- `tests/test_thir_boundary.py`: `write_effects` no contrato, sem leitor no `build_thir`.
- `tests/cases/pure_method_field_refinement.lx`: golden aceito em `l6`, idêntico nos três
  canais; snapshots de oráculo/THIR/LL e `tests/test_ast_schema.py` atualizados.
- `make bench-check` ≤ 1,35× do baseline declarado sem atualizá-lo.

## Referências

- [#519](https://github.com/loxia-lang/loxia/issues/519) — CHK-P1.1, resumos de efeito de
  escrita.
- [ADR-0141](0141-soundness-de-fluxo-do-checker.md) — soundness de fluxo e precisão de
  escrita.
- [ADR-0142](0142-check-por-fases.md) — falso positivo do exemplo `p.registrar()`.
- [ADR-0154](0154-fronteira-do-thir.md),
  [ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md) — fronteira e freeze.
- [ADR-0179](0179-view-de-cast-de-any.md) — view de cast de `Any` e resumo de containers.
