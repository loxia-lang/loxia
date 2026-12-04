# ADR-0169 — Diagnósticos estruturados nos três motores

- **Status:** accepted (implementação em três fatias)
- **Data:** 2026-12-01
- **Decisores:** Cássio Dalla (dono do projeto) e agente (DSH)
- **Relacionados:** [ADR-0075](0075-diagnosticos-estruturados.md) (diagnósticos
  estruturados), [ADR-0112](0112-mcp-servidor-stdio.md) (sandbox do MCP),
  [ADR-0128](0128-contrato-de-motores.md) (contrato de motores),
  [ADR-0149](0149-motores-primarios-thir-e-congelamento.md) (motores),
  [ADR-0152](0152-run-aot-aceitacao-flags-e-cache.md) (F0, a quebra declarada),
  [ADR-0157](0157-invocacao-e-distribuicao-do-thir-eval.md) (§6, flags do THIR),
  [ADR-0159](0159-harness-de-paridade-e-soak-do-thir-eval.md) (harness G1/G2),
  [ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md) (congelamento),
  [ADR-0168](0168-g3-interpretar-e-o-avaliador-thir.md) (G3)
- **Implementação:** [`loxia/cli_args.py`](../../loxia/cli_args.py),
  [`loxia/cli_commands.py`](../../loxia/cli_commands.py),
  [`loxia/engine.py`](../../loxia/engine.py),
  [`loxia/mcp.py`](../../loxia/mcp.py),
  [`loxia_core/thir_eval/`](../../loxia_core/thir_eval/),
  [`runtime/`](../../runtime/), `schema/diagnostics-v2.json`
  e os testes; fatias [#374](https://github.com/loxia-lang/loxia/issues/374) (CLI/envelope),
  [#375](https://github.com/loxia-lang/loxia/issues/375) (THIR/MCP) e
  [#376](https://github.com/loxia-lang/loxia/issues/376) (nativo).

## Contexto

A [#261](https://github.com/loxia-lang/loxia/issues/261) é a maior dívida que o G3 deixou.
O [ADR-0152](0152-run-aot-aceitacao-flags-e-cache.md) fez `run` compilar por padrão e
declarou que `--json`, `--json-lines`, `--error-format` ≠ `human`, `--sandbox` e `--stdin`
**caíam no interpretador** porque o binário não tinha esses contratos. O
[ADR-0168](0168-g3-interpretar-e-o-avaliador-thir.md) moveu a superfície interpretada para
o avaliador THIR e passou a **recusar as flags pelo nome**, deixando `loxia test` e o
`loxia_run` do MCP explicitamente no oráculo congelado.

O que existia **no início da decisão** (histórico; a implementação está em §9 e nas
emendas abaixo):

1. O THIR **já** aplica `--sandbox` e recebe `--stdin`; a dívida é `--json`,
   `--json-lines`, `--error-format`, `--color=always` e `--debug`
   (o roteamento de flags que existia em `cli_args.py`).
2. O envelope do `run` só é emitido quando há diagnóstico e sempre no **stderr**
   ([`JSON_ON_STDOUT = {"check"}`](../../loxia/engine.py)); um `run --json` que termina com
   sucesso não emite envelope nenhum. O MCP, por consequência, não tem
   `structuredContent.result` para `run`.
3. `prepare_thir` usa o checker **estrito**; o tree checa em gradual. Um programa sem
   anotação (`fn add(a, b)`) roda no tree e sai `E3004` no THIR. Um spike mostrou que
   `Checker(gradual=True, warn_missing=False)` + a mesma `build_thir` produzem THIR que o
   avaliador executa com a saída idêntica à do tree.
4. O binário nativo não tem offset/end (`lox_panic_at(file, line, column, code, message)`),
   não tem canal de diagnóstico e o argv é do programa; `--color` e `--error-format` são
   renderização do runtime C, não só do CLI.
5. Não existe schema de diagnóstico: `schema/` tem `ast-v2`, `thir-v1` e `test-report-v1`,
   e o envelope v1 é implícito em [`render.py`](../../loxia_core/diagnostics/render.py).
6. O MCP é zero-dep hoje; THIR e nativo exigem `llvmlite` + `cc` + `libgc`.

Se nada for decidido, o `run` padrão (nativo) continua sem o contrato de tooling, o MCP e
o `loxia test` continuam presos no oráculo e cada motor (e a F4/F5, em Loxia) inventa o seu
próprio formato de diagnóstico.

## Decisão

### 1. Canal: arquivo lateral, registro privado, envelope público

O CLI cria um arquivo temporário `0600` por execução quando o formato é `json` (e para
`--json-lines`), passa o caminho ao motor e lê o arquivo depois que o processo termina:

- binário nativo: `LOX_DIAGNOSTICS_FILE` no ambiente, lido no `lox_init` e **removido do
  ambiente** antes de o programa rodar (`os.getenv` não o vê);
- avaliador THIR: `--diagnostics-file PATH` antes do payload (argv privado, como
  `--sandbox`; o programa não vê).

O motor escreve **um registro JSON por linha** num formato **privado** (não versionado):
`kind` (`diagnostic` | `exit`), `code`, `phase`, `severity`, `message`, `file`, `line`,
`column`, `trace[]`, `omitted`, `head`. O registro é *flusheado* a cada linha, então um
processo morto por timeout ainda deixa o que emitiu. `kind: "exit"` cobre os caminhos que
não têm trace (`Out of memory.`, `main -> Err`).

O **envelope público é renderizado só pelo CLI**; o motor nunca escreve envelope. Assim
existe um único renderer (e um único schema) para os três motores, e a F4/F5 só precisam
produzir o registro privado. Se o tooling for portado para Loxia, o renderer vai junto: o
motor **nunca** ganha o envelope, para não haver dois renderers divergindo.

Em `json` o motor **suprime** o diagnóstico humano no stderr; o stderr do programa continua
sendo do programa (I1). `human` e `short` vão direto ao stderr; `short` omite o trace;
`--color` vira perfil do motor (ANSI no runtime C e no avaliador).

O arquivo é temporário, `0600`, apagado no `finally`, e o caminho **nunca** entra na saída
(I3). Registro inválido não é ignorado em silêncio: vira `E4002` interno no envelope,
preservando o exit code do processo. Como o binário e o avaliador são rebuildados quando o
runtime/avaliador muda (a chave do cache cobre as fontes), não há skew de versão entre CLI e
motor — por isso o registro é privado e não versionado.

fd 3 dedicado foi considerado e adiado: é POSIX-only, exige leitura concorrente para não
travar no buffer do pipe, perde o buffer num SIGKILL e pode vazar para filhos de
`std.proc`. O CLI encapsula o transporte num `DiagnosticsSink`, de modo que trocar arquivo
por fd depois não muda o contrato.

### 2. Payload: subconjunto declarado, `schema_version: 2`

O envelope v2 mantém `schema_version`, `command`, `success`, `exit_code`, `diagnostics[]` e
`summary{errors,warnings,suppressed}` e ganha:

- `engine` (`native` | `thir` | `tree`), opcional fora de `run`;
- `span.start{line,column}` sempre que houver span; `offset` e `end` **opcionais** (o
  runtime C não os tem; o tree tem);
- `labels`, `notes`, `help`, `trace` e `fixes` como hoje.

`engine` não é decorativo: é o que diz ao consumidor qual subconjunto esperar — o tree emite
spans completos, o nativo só `span.start` — sem inventar campos nem fingir offsets.

O teste diferencial compara o **núcleo** (`code`, `phase`, `severity`, `message`,
`span.file`, `span.start`, `trace`) entre motores; campos extras não entram na igualdade,
mas, se vierem, precisam estar corretos — o teste exige **valor válido para cada campo
extra presente**, não só a igualdade do núcleo.

A mudança de forma (campos opcionais + `engine`) é uma quebra de schema, então
`schema_version` sobe para **2** — barato agora (poucos consumidores) e caro depois.
`schema/diagnostics-v2.json` é validado no CI; `check` também declara a versão 2.

O schema é **fechado** (`additionalProperties: false`): campo novo, removido ou com tipo
alterado é mudança de forma e sobe `schema_version`; mudança só de conteúdo (mensagem,
código, texto de ajuda) não sobe. Consumidores comparam `schema_version` antes de
interpretar o payload.

Paridade total (offsets/end em todo panic site e nos erros levantados pelo kernel) fica
para uma ABI v2 futura, se um consumidor precisar de ranges; o schema já deixa a porta
aberta.

### 3. Envelope sempre, com `--json-out`

- `run --json`/`--json-lines` emite o envelope/eventos **sempre**, sucesso incluso.
- `--json-out=PATH` (no `run`) escreve o envelope/eventos no caminho, deixando stdout e
  stderr do programa intactos; sem a flag, o envelope vai ao stderr (como hoje, agora
  sempre). É o caminho que o MCP usa para separar o resultado estruturado do stderr do
  programa.
- `--json-lines`: `start` antes de executar (para sobreviver a um kill), `diagnostic` por
  registro e `summary` no fim.
- `check` continua no stdout; os demais comandos mantêm o stream atual (o diagnóstico de
  `run`, `fmt` e `ast` vai ao stderr, porque o stdout pode ser do programa, do IR ou do
  texto formatado).

### 4. Matriz de flags: uma semântica por motor, sem "ainda não"

| Flag | native | thir | tree | Observação |
| --- | --- | --- | --- | --- |
| `--json`, `--json-lines` | envelope + registros | envelope + registros | hoje | `--json-out` no `run` |
| `--error-format=human\|short\|json` | perfil do runtime | perfil do avaliador | hoje | `short` sem trace; `json` = envelope |
| `--color=auto\|always\|never` | perfil do runtime | perfil do avaliador | hoje | `NO_COLOR` respeitado |
| `--sandbox` | perfil de build | argv do avaliador | hoje | mesmas mensagens |
| `--stdin` | entry virtual | front end | front end | display path, nunca o temporário |
| `--debug` | build flag | **recusa por significado** | hoje | dica `--engine=tree`/`native` |
| `--max-heap`, `--no-cache` | só native | recusa | recusa | por significado |
| `--keep-thir`, `--engine`, `--interpret` | seletor | seletor | seletor | — |

Regra: uma flag só é recusada quando **não tem significado** no motor, e a mensagem nomeia
o motor que a suporta. Nada de "implementado ainda não" e nada de redirecionamento
silencioso.

`--debug` (aritmética checada) fica nativo e tree. Implementá-lo no avaliador exigiria
instrumentar a aritmética (ou compilar o avaliador com `debug=1` e remapear o sítio de
panic), com risco de sítio errado; fica fora desta decisão, como issue própria se doer.

### 5. THIR gradual: `run --engine=thir` aceita o que o tree aceita

`prepare_thir` ganha `gradual`; `run --engine=thir` usa
`Checker(gradual=True, warn_missing=False)` (o mesmo do tree) e `build --emit=thir`/`--emit`
continuam estritos. O THIR do run pode carregar `Any`; o avaliador é dinâmico e o spike
mostrou `fn`, classe com `var x = 0` e `for`/interpolação sem anotação rodando igual ao
tree. O artefato estrito que a F4 consome continua sendo o `--emit=thir`. O `run` **nativo**
continua estrito (`E3004` + dica de anotar ou `--engine=tree`); a aceitação gradual é só do
`--engine=thir` e do tree.

No G1, os 101 `refusals` são erros reais (não `E3004`), então o bloco de recusas não muda;
o harness ganha o caso gradual e o relatório/ledger é recalibrado se preciso.

`loxia test` pode sair do oráculo pela mesma aceitação, mas isso mexe na instalação do
runner; a issue de follow-up abre no fim da fatia 2, quando o caminho do MCP já provou a
aceitação (ver "Consequências").

### 6. MCP: `loxia_run` no THIR, sempre

`_cli_argv` deixa de inserir `--engine=tree`; `loxia_run` passa a chamar
`run --stdin --file-name … --json --json-out <tmp> --sandbox --engine=thir -- …`.

O `structuredContent` ganha `result` (envelope v2) e `engine`; o stdout/stderr do programa
continuam intactos. Sem toolchain, o CLI já sai `E4004` com dica e o MCP devolve
`isError: true` com o envelope — `check`/`ast`/`fmt`/`spec` não dependem do extra.

Erro do programa (`Rxxxx`) e falha do avaliador (`E4001`/`E4002`) continuam diagnósticos
distintos no envelope; o cliente vê a lacuna do motor como erro **do motor**, nunca como
sucesso nem como fallback silencioso.

Não há fallback para o tree: um motor, um perfil. O custo — `loxia_run` passa a exigir o
extra `llvm` — é declarado na doc do MCP e no README, com gatilho de revisão em F4
(avaliador pré-compilado ou bytecode).

### 7. Sandbox no nativo: perfil de build

`run --sandbox` acrescenta `sandbox=1` às flags do build; o runtime nasce com o perfil e
nega `fs.*`, `io.readFile`/`io.writeFile`, `process.*` e `term.*` nos mesmos sítios e com
as mesmas mensagens do `is_sandbox_denied`, exit 70 (capturável como hoje). Sem ambiente
global: um `export` no shell não muda binário alheio, e o programa não lê a política.

O avaliador THIR mantém `--sandbox` como argv (dispatch dinâmico; emenda de 2026-11-29 do
[ADR-0157](0157-invocacao-e-distribuicao-do-thir-eval.md)). A assimetria é declarada: o
binário tem as chamadas estáticas e o perfil pode ser dimensão do build; o avaliador
despacha em runtime.

O sandbox **não é fronteira de segurança**: código não confiável continua dependendo do
confinamento de processo do MCP (rlimits de CPU/memória/arquivos, ambiente limpo, timeout e
kill do grupo) — uma fronteira de SO mais forte (seccomp/container) é trabalho separado.
`build --sandbox` não entra agora; a superfície é `run --sandbox`.

### 8. `--stdin` no nativo: entry virtual

O CLI já lê a fonte; `_run_native` passa a aceitar `args.stdin`, usa
`lox.use_file(file_name or "<stdin>", module_root=cwd)` e um entry virtual só para a chave e
o nome do binário. A chave já cobre o texto via `closure_texts`; imports resolvem do `cwd`;
`span.file` é o display, nunca o temporário. É a última fatia e pode escorregar sem furar a
matriz (até lá, `--stdin` continua no THIR, declarado).

### 9. Sequência: três fatias

1. **CLI/envelope** ([#374](https://github.com/loxia-lang/loxia/issues/374)): `--json-out`,
   envelope sempre, `engine`, schema v2; o MCP passa a consumir o envelope pelo `--json-out`
   (sem trocar o motor). Valida no tree; o canal lateral e o produtor THIR entram na fatia 2.
2. **THIR/MCP** ([#375](https://github.com/loxia-lang/loxia/issues/375)): canal lateral
   (`DiagnosticsSink`/parser, `RecordError` → `E4002`), registros no avaliador, flags
   liberadas, THIR gradual, `loxia_run` no motor novo.
3. **Nativo** ([#376](https://github.com/loxia-lang/loxia/issues/376)): perfil de
   diagnóstico no runtime C, sandbox de build, `--stdin`, remoção dos fallbacks de
   `_native_requested`.

Cada fatia atualiza a matriz de flags, o `CHANGELOG` e a spec; nenhuma deixa fallback
silencioso. A matriz pode ter buraco **declarado** entre fatias, não mentira.

O diferencial do núcleo nasce na fatia 2 (tree×thir, quando existem dois motores emitindo
registros) e ganha o nativo na fatia 3; a fatia 1 valida o envelope e o schema com testes
unitários. O diferencial não fica para o fim.

## Consequências

### Positivas

- Fecha a dívida de flags do G3: as flags deixam de ser recusadas "por enquanto" e o `run`
  padrão (nativo) passa a ter o contrato de tooling.
- O MCP deixa o oráculo e exercita o motor novo (dogfooding); o `loxia test` fica pronto
  para sair pela mesma aceitação, numa issue de follow-up.
- Um contrato de diagnóstico para F4/F5 em Loxia: registro privado + envelope público, sem
  duplicar renderer.
- O canal sobrevive a timeout/SIGKILL e não captura o stderr do programa.
- Um binário por perfil de sandbox, sem ambiente global.

### Negativas / custos

- `schema_version: 2` quebra consumidores estritos de v1 (poucos; é o momento barato).
- `loxia_run` passa a exigir o extra `llvm`; a promessa zero-dep do MCP fica restrita a
  `check`/`ast`/`fmt`/`spec`.
- O avaliador vira runtime de código arbitrário no MCP; lacunas (`E4001`) viram erro
  visível ao usuário — dogfooding com custo.
- Dois binários por programa quando `--sandbox` é usado, e o sandbox não é fronteira de
  segurança.
- O runtime C ganha escritor JSON (escape, flush), perfil de formato e cor: superfície nova
  no código mais sensível.
- `--debug` continua sem THIR (assimetria declarada).
- O envelope sempre muda o stderr de `run --json` no sucesso; scripts que parseiam stderr
  precisam se adaptar.
- `loxia test` não fecha com esta decisão; a issue de follow-up abre no fim da fatia 2.

### O que esta decisão não resolve

- **Instalação sem toolchain.** `loxia_run` e `--engine=thir` continuam exigindo
  `llvmlite`/`cc`/`libgc`; o caminho de longo prazo é um avaliador pré-compilado ou bytecode
  (F4/F5), não um fallback para o tree.
- **Fronteira de segurança** para código não confiável: o sandbox Lox é negação de
  capacidade, não SO; seccomp/container ficam fora.
- **Spans completos** (offsets/end) em todos os sítios: ABI v2 só se um consumidor precisar
  de ranges.
- **`loxia test`** no motor novo: follow-up do fim da fatia 2.
- **`--debug` no THIR**: instrumentação de aritmética; follow-up se doer.

### Neutras

- O tree não muda de comportamento; o REPL segue nele até a F5.
- O tree continua empacotado para o REPL até a F5: esta decisão libera o MCP, não reduz o
  wheel.
- `build --emit=thir` continua estrito; o payload do run pode ter `Any`.
- O formato de registro é privado; o contrato público é o envelope.

## Alternativas consideradas

| Alternativa | Por que não |
| --- | --- |
| fd 3 dedicado | POSIX-only, exige leitura concorrente (deadlock de pipe), perde o buffer no SIGKILL e pode herdar em `std.proc`; o arquivo cobre agora e o `DiagnosticsSink` permite trocar depois. |
| JSONL prefixado no stderr | Mistura com o stderr do programa e obriga o CLI a capturar/filtrar (muda `isatty`). |
| Pós-processar o stderr humano | Frágil (mensagem multilinha), sem estrutura e ainda misturado. |
| Envelope escrito pelo motor | Duplica o renderer em C/Loxia e separa `exit_code`/`command` de quem os conhece. |
| Paridade total de spans agora | ABI nova em todo panic site e nos erros do kernel; sem consumidor hoje. |
| Reduzir o tree também | Regride os spans completos que o tree já emite, sem ganho. |
| Sandbox por env de runtime | Ambiente global (`export` muda binários alheios), o programa lê a env e a política não fica no artefato. |
| THIR estrito + MCP no tree | Mantém a dívida e a exceção; não libera o motor novo. |
| Fallback THIR→tree no MCP | Dois perfis de comportamento para sempre; a matriz de teste cresce sem fim. |
| `--debug` no avaliador agora | Exige aritmética checada (ou build `debug=1` + remap do sítio) em ~10 sítios, com risco de sítio errado; issue própria se doer. |
| PR única | Revisão e risco altos; as fatias têm contratos e raios de explosão distintos. |

## Como verificar

- `run --json` em sucesso, erro de runtime, erro de front-end, timeout e `main -> Err`:
  envelope sempre, em `--json-out`/stderr, com `engine` e `schema_version: 2`.
- Diferencial tree×thir×native no núcleo do diagnóstico (uma família por caso: divisão por
  zero, índice, cast, `main -> Err`, trace longo).
- Para cada campo opcional presente (`end`, `offset`), o valor é válido e o motor que o
  emitiu o suporta — não basta o campo existir.
- `schema/diagnostics-v2.json` validado por `jsonschema` nos testes; `end`/`offset`
  ausentes só onde o motor não os tem.
- Sandbox: `fs.*`, `io.readFile`/`io.writeFile`, `process.*` e `term.*` negados com a mesma
  mensagem nos três motores; `--sandbox` muda a chave do cache (recompila).
- `--stdin`: `run --stdin --file-name demo.lx` nativo com stdout/stderr/exit iguais ao tree;
  nenhum temporário no stderr.
- I3: `tests/test_determinism.py` com seeds diferentes e nenhum caminho/PID/timestamp no
  canal.
- MCP: `loxia_run` com sucesso e erro devolvendo `structuredContent.result` v2 e
  `engine: "thir"`; sem toolchain, `E4004` + dica.
- `make check` verde; `make bench` sem regressão (o bench mede o tree).
- Critério para revisitar: um consumidor precisar de streaming (fd) ou de ranges (ABI v2);
  `--debug` no THIR doer; a instalação sem toolchain virar requisito (avaliador
  pré-compilado); o sandbox precisar de switch em runtime.

## Emendas

- Nenhuma ainda. As emendas em ADR-0152, ADR-0157 §6 e ADR-0168 entram com cada fatia, no
  mesmo commit em que o comportamento muda.

## Emendas

- **2026-12-02 — `--color` não colore runtime.** O tree-walk não colore diagnóstico de
  runtime nem com `--color=always`; a cor é aplicada pelo CLI aos diagnósticos de front end.
  Para o I1 valer no `--engine=thir`, o avaliador **não** colore `Rxxxx`/`E400x` e o perfil
  privado `--diagnostics-color` foi removido; `--color` continua sendo um perfil do CLI.
  O runtime nativo (#376) segue a mesma regra.

- **2026-12-02 — `os.exit` também emite o envelope.** O CLI captura o `SystemExit` do
  tree-walk e emite o envelope com o código do programa (sem duplicar o do timeout, via um
  flag de "já emitido"). O avaliador grava um marcador privado `start` no canal JSON; assim
  um `os.exit(65)` normal é um envelope vazio e só um arquivo realmente vazio vira `E4002`.
  O "sempre" do §3 vale também para `os.exit` nos dois motores.

- **2026-12-02 — fatia 3: o runtime nativo usa o canal por ambiente.** O CLI passa
  `LOX_DIAGNOSTICS=json` + `LOX_DIAGNOSTICS_FILE` (o argv é do programa); o runtime grava o
  marcador `start` e os registros, e o CLI valida/monta o envelope. O sandbox é perfil de
  build (`sandbox=1` na chave; as primitivas negadas viram `R1000` no sítio, sem chamada) e
  o `--stdin` monta o entry virtual. O runtime não colore (emenda de cor acima). `loxia_run`
  segue no THIR com `--engine=thir`; o sandbox nativo é a superfície de `run --sandbox`.

## Referências

- [#261](https://github.com/loxia-lang/loxia/issues/261) — a decisão; fatias
  [#374](https://github.com/loxia-lang/loxia/issues/374),
  [#375](https://github.com/loxia-lang/loxia/issues/375) e
  [#376](https://github.com/loxia-lang/loxia/issues/376).
- [#244](https://github.com/loxia-lang/loxia/issues/244) (F0), [#284](https://github.com/loxia-lang/loxia/issues/284)
  (F3/G3), [#338](https://github.com/loxia-lang/loxia/issues/338) (F4).
- [ADR-0075](0075-diagnosticos-estruturados.md),
  [ADR-0112](0112-mcp-servidor-stdio.md),
  [ADR-0128](0128-contrato-de-motores.md),
  [ADR-0149](0149-motores-primarios-thir-e-congelamento.md),
  [ADR-0152](0152-run-aot-aceitacao-flags-e-cache.md),
  [ADR-0157](0157-invocacao-e-distribuicao-do-thir-eval.md),
  [ADR-0159](0159-harness-de-paridade-e-soak-do-thir-eval.md),
  [ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md),
  [ADR-0168](0168-g3-interpretar-e-o-avaliador-thir.md).
- [`docs/spec/erros.md`](../spec/erros.md), [`docs/spec/garantias.md`](../spec/garantias.md),
  [`docs/tech/mcp.md`](../tech/mcp.md), [`docs/plano-de-motores.md`](../plano-de-motores.md).
