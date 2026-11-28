# ADR-0162 — Reparos de E3016: wiring seguro e geração do parâmetro/init

- **Status:** accepted
- **Data:** 2026-11-28
- **Decisores:** Cássio Dalla (dono do projeto) e agente (DSH)
- **Relacionados:** [ADR-0093](0093-cli-agent-friendly-e-reparo.md) (schema de reparo),
  [ADR-0009](0009-defaults-e-campos.md) (campos e defaults),
  [ADR-0075](0075-diagnosticos-estruturados.md) (diagnósticos), #281, #46
- **Implementação:** `loxia_core/semantics/checker.py`
  (`_initialization_fixes`/`_check_field_initialization`), `loxia/fixer.py` (um diagnóstico
  `safe` por rodada, `--max-iterations` 64, rechecagem final), `loxia/lsp.py` (guarda de
  edições zero-width no `source.fixAll`), `tests/test_fix.py`, `tests/test_lsp.py`,
  [`../tech/fixes.md`](../tech/fixes.md)

## Contexto

O `E3016` (`Field 'x' must be initialized.`) nasce em `_check_field_initialization`, que já
percorre os caminhos de `init` (`_init_flow`) e sabe em quais deles o campo falta. O único
reparo oferecido era `Initialize with '<default>'`, `unsafe`, e só quando o tipo tem default.

Num modelo/DTO o reparo desejado não é dar um default: o default remove o argumento do
construtor e muda o contrato em silêncio. O campo nunca foi ligado; o conserto é ligar o
parâmetro que já existe (ou criar o parâmetro/`init`). O `loxia fix` aplica só `safe`, com
recheck em loop (ADR-0093); o LSP converte o mesmo `fixes[]` em quickfixes. Um produtor, dois
consumidores.

## Decisão

1. **SAFE — ligar um parâmetro existente.** Só quando: `init` existe; há um parâmetro com o
   mesmo nome do campo; o campo **nunca** é atribuído em `init` (nem em lambda/função aninhada);
   o parâmetro não é reatribuído; não há binding de topo de `init` com o mesmo nome; o tipo do
   parâmetro é atribuível ao do campo; o campo falta no caminho normal e **nenhum `return`**
   o deixa faltando. Edição: inserir `this.<campo> = <param>` no fim do corpo de `init`, sem
   mudar a assinatura. `loxia fix` aplica; o LSP marca como preferido (`isPreferred`).
2. **UNSAFE — gerar o parâmetro.** Quando não há parâmetro com o nome (e as mesmas condições
   de caminho/nunca atribuído/tipo): inserir `<param>: <Tipo>` na assinatura (antes do primeiro
   parâmetro opcional, para não criar “required após optional”) e fazer o wiring. Com variádico
   o fix é omitido: a assinatura já é recusada por E3012 e mover o `...` criaria outro erro.
   Muda a aridade; `loxia fix` não aplica; o LSP oferece o quickfix.
3. **UNSAFE — gerar o `init`.** Quando não há `init`, o campo falta no caminho normal e nenhum
   `return` o deixa faltando, e a classe **não** herda de uma classe com `init` explícito
   (não há como adivinhar os argumentos de `super.init`; nesse caso o fix não é oferecido).
   Gera `fn init(<campo>: <Tipo>) { this.<campo> = <campo> }` no corpo da classe, com a
   indentação canônica. Um fix por campo; aplicar em ordem de declaração produz a ordem de
   declaração. Os edits `unsafe` são por campo e **não** são aplicáveis em lote: aplicar dois
   de um mesmo snapshot (todos os `--json` de uma vez) produz dois `init`; o consumidor deve
   aplicar um, reanalisar e aplicar o próximo (é o que `loxia fix` faz para os `safe`).
4. **Default continua `unsafe`.** `= <default>` só quando a anotação tem default
   (`_default_value`); nunca `= nil` para não-opcional.
5. **Multi-return não ganha wiring.** Se o campo falta num caminho com `return`, o append no fim
   não cobre esse caminho; o fix de wiring não é oferecido (o default `unsafe` continua, ou o
   editor faz manual). Inserção por caminho fica fora desta decisão.
6. **Determinismo e forma.** Ordem de declaração, sem reordenação/timestamps; o bloco gerado é
   exatamente o que `loxia fmt` produz (duas espaços por nível, uma atribuição por linha); o
   teste aplica, roda `--check` e `fmt --check`. O checker é o único produtor; motores não são
   tocados. O `loxia fix` aplica **um diagnóstico `safe` por rodada** e reanalisa, para que
   dois campos no fim do mesmo `init` fiquem na ordem de declaração e sem linha só de
   indentação; o `source.fixAll` do LSP não é oferecido quando dois edits `safe` compartilham
   a mesma posição zero-width (o quickfix por campo continua). O default de rodadas é 64
   (arquivos com mais de 10 diagnósticos seguros convergem numa execução; `0` = não aplica) e
   a contagem de restantes é refeita depois da última rodada.

## Consequências

### Positivas

- O caso comum de modelo/DTO fecha com `loxia fix` (parâmetro existente) ou com um quickfix
  claro (gerar parâmetro/init), sem default silencioso.
- O default deixa de ser a única saída e continua disponível quando é a escolha certa.
- O mesmo `fixes[]` alimenta CLI e LSP; nenhum plumbing novo.
- O caso multi-return não recebe um fix que não fecha o diagnóstico.

### Negativas / custos

- O checker ganha análise de “nunca atribuído”/reatribuição/binding de topo; é mais código de
  análise (mas local ao E3016).
- O fix UNSAFE muda aridade; quem chama `init` precisa ajustar (é declarado unsafe).
- O `init` gerado não chama `super.init`; por isso não é oferecido quando o super tem `init`.
- O `init` no fim do corpo da classe pode não ser onde o autor o colocaria; o formatter mantém
  a forma, não a posição.

### Neutras

- `loxia fix` continua aplicando só `safe`; o default e a geração continuam no LSP/`--json`.
- A ordem dos fixes é: wiring `safe`, geração `unsafe`, default `unsafe`.
- O `docs/tech/fixes.md` passa a listar os três.

## Alternativas consideradas

| Alternativa | Por que não |
| --- | --- |
| Só o default (status quo) | Muda o contrato em silêncio e não fecha o caso de modelo/DTO. |
| Wiring sem a condição “nunca atribuído” | Pode duplicar a atribuição de um `val` em um caminho. |
| Wiring com `return` faltando | O append no fim não cobre o caminho que retorna; o diagnóstico ficaria. |
| Gerar `super.init()` vazio | Pode não compilar se o super exigir parâmetros; não há como adivinhar. |
| Um fix que gera todos os campos de uma vez | O diagnóstico é por campo; um fix por campo mantém o quickfix previsível e a ordem de aplicação. |
| `= nil` para qualquer tipo | Viola o não-opcional; o default só existe quando o tipo tem default. |

## Como verificar

- `tests/test_fix.py`: o fix SAFE fecha com `loxia fix`; o UNSAFE fica sujo e aparece no
  `--json`; aplicar o edit UNSAFE deixa `--check` limpo e `fmt --check` no-op; determinismo;
  corpo de `init` na mesma linha, vírgula final, classe aninhada, dois `safe` no mesmo `init`,
  variádico e os negativos (return/campo atribuído num ramo).
- `tests/test_lsp.py`: a code action oferece o `init` gerado; o SAFE é `isPreferred`; o
  `source.fixAll` fica ausente quando os dois `safe` compartilham a posição.
- Casos negativos: multi-return, parâmetro reatribuído, binding de topo, tipo incompatível,
  superclasse com `init` — nenhum recebe wiring.
- `docs/tech/fixes.md` atualizado; `make check` verde.

## Referências

- #281 (a issue), #46 (quickfix no editor), ADR-0093, ADR-0009, ADR-0075
- `loxia_core/semantics/checker.py`, `tests/test_fix.py`, `tests/test_lsp.py`,
  [`../tech/fixes.md`](../tech/fixes.md), `examples/dto_models.lx`
