# Log da documentação

Registro das triagens de frescor. O script `docs/_hooks/freshness.py` **detecta** as
páginas candidatas a desatualizadas (comparando o último commit da página com o último
commit das `sources:` declaradas no front matter); este arquivo é a parte **humana**:
o veredicto e o motivo.

## Protocolo

1. `make docs-fresh` lista as páginas cujas fontes mudaram depois da página.
2. Para cada página, olhe o diff das fontes e decida:
   - `updated` — o texto mudou (e o diff da página está no mesmo commit);
   - `no-change` — o texto continua verdadeiro (diga por quê, em uma linha).
3. Registre aqui: data, intervalo (commits) e uma linha por página.
4. Feche o intervalo com um marcador no fim deste arquivo: `<!-- triaged: <sha> -->`.
   O `freshness.py` ignora commits até esse SHA (e ignora mudanças não commitadas, que
   ainda não são fato). Sem o marcador, `no-change` nunca silencia o relatório. O SHA
   precisa existir no clone do CI: use um commit que já está em `dev`. O squash de um PR
   reescreve os SHAs da branch, e um marcador que só existe na branch faz o piso voltar a
   0 e todas as páginas virarem candidatas.
5. Se o código ganhou/removeu um módulo, ajuste as `sources:` da página no mesmo commit —
   glob que não casa com nada é erro no `tests/test_docs_consistency.py`.

Regras:

- **Nunca** dê `updated` só para "marcar como revisado": tocar a página para silenciar o
  relatório apaga o único sinal que existe.
- **Nunca** documente intenção ("vai fazer X"). Se não está no código, não está na página.
- Página nova nasce com `sources:`; sem isso ela nunca aparece como candidata — e o gate
  de cobertura falha.

## 2026-11-13 — I4, orçamento de memória e gate de docs

Intervalo: `f3002d3..HEAD` (L6a–L6h + L6e/f + este trabalho).

- `docs/spec/garantias.md` — **updated**: I4 (`--check` limpo compila), orçamento de
  memória (ADR-0060), bloco de níveis agora gerado de `tests/corpus_manifest.py`, status
  do backend corrigido (dizia L0–L5 + T7).
- `docs/spec/lexico.md` — **updated**: front matter `sources:` **e** a tabela de
  palavras-chave, que estava sem `enum`, `except`, `finally`, `match`, `raise` e `try`
  (encontrado pela primeira execução do `freshness.py`, não por leitura manual).
- `docs/spec/{sintaxe,semantica,erros}.md` — **updated**: front matter `sources:`
  (texto já descrevia o código atual).
- `docs/decisoes.md` — **updated**: linhas de I4, promoção em armazenamento e memória.
- `README.md` — **updated**: promessas I4/memória, `--output` documentado, "próximo passo"
  corrigido (L6 restante), versão ainda 1.0.0.
- `ESCOPO.md` — **updated**: status do backend (L0–L5 + T7 + L6a–L6h) e contagem de testes
  removida do texto (número absoluto envelhece).
- `AGENTS.md` — **updated** (local, não versionado): I4, memória, DoD, skill `lox-docs`.

## 2026-11-13 — ADRs 0058–0060 e colisão de numeração

O ADR-0058 (L6h) foi commitado por outra sessão enquanto o ADR de I4 era escrito com o
mesmo número. Renumerado para 0059/0060 e o `tests/test_docs_consistency.py` passou a
verificar numeração única e sequencial — a colisão não pode se repetir em silêncio.

## 2026-11-13 — higiene do TODO

`TODO.md` reescrito para conter **só o que falta**: saíram os marcos `[x]` (L0–L5, L6a–L6h,
T1–T7), as tabelas de decisão já registradas em ADR (escolha do `llvmlite`, representação
de escalares, runtime C), o checklist do corpus e a lista de "fechadas recentemente".
Ficaram só as pendências reais e todas as âncoras citadas por outros documentos (§0.1,
§0.2, §6.3, §6.5, §6.6, §6.8, §6.11, §8, §9, §11). O status por nível não é mais copiado
aqui: é gerado em `docs/spec/garantias.md`.

## 2026-11-13 — gate sintático e desambiguação (ADR-0066/0067)

Intervalo: `HEAD..working tree` (mudanças ainda não commitadas).

- `docs/adr/0066-orcamento-e-gate-sintatico.md` — **novo**: quatro perguntas, orçamento,
  não-objetivos e aprovação humana; referenciado por `AGENTS.md` §1/§4/§7/§11.
- `docs/adr/0067-desambiguacao-sintatica.md` — **novo**: `//`, operador em brackets, `fn`
  em método, união em `is` e mapa no início de statement, com a justificativa de `|` (tipo)
  vs `or` (runtime).
- `docs/spec/{sintaxe,lexico,semantica,erros}.md` — **updated**: regra de operador em
  brackets, `fn` opcional em método, união de `is` com parênteses, diagnósticos dirigidos,
  bullet de `match`/lambdas corrigido.
- `docs/decisoes.md`, `docs/adr/README.md`, `TODO.md` — **updated**: índice, resumo e §1
  (itens fechados + não-objetivos).
- `AGENTS.md` — **updated** (local): portão sintático, DoD e tabela de decisão.
- `.dsh/skills/lox-syntax/SKILL.md` — **novo**: procedimento operacional do gate.
- `tests/test_docs_consistency.py` — **updated**: guarda as frases defasadas de `match` e
  lambdas.

## 2026-11-13 — `not`, destructuring aninhado e strings `"""`/raw (ADR-0068/0069/0070)

Intervalo: `HEAD..working tree` (mudanças ainda não commitadas).

- `docs/adr/0068-not-substitui-bang.md` — **novo**: `not` substitui `!` no nível unário,
  `!` vira diagnóstico dirigido e `!=` continua; sem alias (uma grafia).
- `docs/adr/0069-destructuring-aninhado.md` — **novo**: padrão recursivo em `val`/`var`,
  erros por nível e a correção do I4 na captura por closure.
- `docs/adr/0070-strings-multilinha-e-raw.md` — **novo**: `"""` canônico para multilinha,
  raw `r"..."`/`r"""..."""` e `"..."` de uma linha (substituição, não segunda grafia).
- `docs/adr/0066-orcamento-e-gate-sintatico.md` — **updated**: scoreboard de keywords com
  a regra de contagem explícita (25) e os novos não-objetivos (parênteses opcionais, corpo
  de expressão, bloco-expressão, `match` estrutural, `loop`, trailing closure, `!`).
- `docs/spec/{lexico,sintaxe,semantica}.md` — **updated**: tokens/keywords (`not`), strings
  `"""`/raw e regras de erro, padrão de destructuring recursivo, negação e precedência.
- `docs/spec/garantias.md` — **generated**: bloco de níveis regerado (`docs-sync`) com os
  casos novos de string e destructuring no corpus L3/L6.
- `TODO.md` §1 — **updated**: fila aprovada (`break`/`continue`, spread, variádicos,
  named args bloqueados até o LLVM MVP, imports, traits/extension/operator/`derive`,
  `type` alias) e lista de descartados; `assert`/`panic`/`exit` e subclasses de runtime
  movidos para §3.2 (não são sintaxe).
- `docs/decisoes.md`, `docs/adr/README.md`, `CHANGELOG.md`, `README.md` — **updated**:
  índice, resumo, changelog e exemplos (`not`, `"""`, raw).
- `AGENTS.md` — **updated** (local): tabela de arquivos, semântica de strings/tuplas e
  histórico da negação.
- `tests/test_docs_consistency.py` — **updated**: o scoreboard de keywords do ADR-0066
  agora é verificado contra `KEYWORDS`.

## 2026-11-14 — primitivas, stdlib e imports (ADR-0071/0072/0073)

Intervalo: `HEAD..working tree` (planejamento; nenhum código tocado).

- `docs/adr/0071-primitivas-de-runtime.md` — **novo**: kernel = SO/representação, teto de
  15 primitivas, tabela única, cache de offsets (`chars`/`for-in` O(n), `substr` O(1),
  `join` O(total)), sem FFI genérica e sem `ctypes` no oráculo.
- `docs/adr/0072-stdlib-batteries.md` — **novo**: três camadas, módulos só de declaração,
  tiers T0–T3, critério de admissão e não-objetivos (regex, cripto, rede, async...).
- `docs/adr/0073-imports-modulos.md` — **novo (proposed)**: `import std.<módulo>`, desugar
  para programa plano com nomes manglados, fase A só std; quatro perguntas do gate
  respondidas, aguardando aprovação humana.
- `docs/adr/README.md`, `docs/decisoes.md` — **updated**: índice e resumos (primitivas,
  stdlib; módulos marcados como propostos).
- `TODO.md` — **updated**: §0.3/§0.4 (plano fora da fila), §8 (imports/FFI/stdlib), §10
  (self-host reclassificado), §11 (imports, kernel, escopo) e **§13 novo** com o kernel,
  a tabela, os imports e o inventário de batteries.
- Sem mudança em `loxia_core/`, `runtime/` ou `docs/spec/`: 0071/0072 são plano; a spec só muda
  quando a implementação começar.

## 2026-11-14 — GC Boehm (ADR-0074) e gate `mod.verify`

Intervalo: `HEAD..working tree` (decisão registrada e GC implementado).

- `docs/adr/0074-gc-boehm-e-contrato-de-memoria.md` — **novo**: Boehm, hard cap de 128 MiB,
  I1 até 64 MiB de memória viva, OOM com ponto não determinístico, kernel depois do GC e
  `mod.verify()` como gate; alternativas (conservador próprio, híbrido, shadow stack,
  statepoints, RC, arena) registradas.
- `docs/adr/0060-orcamento-de-memoria.md` — **superseded**: status e nota para o ADR-0074;
  o corpo fica como histórico.
- `docs/adr/0031-backend-nativo.md`, `docs/adr/0046-closures-celulas-l4.md` — **updated**:
  notas de atualização da arena para o Boehm e status L0–L6.
- `docs/adr/0071-primitivas-de-runtime.md` — **updated**: `cp_offsets` vai para o heap
  coletado; literais estáticos precisam de root/cache não coletável.
- `docs/adr/README.md`, `docs/decisoes.md` — **updated**: índice (0074, 0060 superseded) e
  linhas de memória/verificação de IR.
- `docs/spec/garantias.md` — **updated**: seção de memória agora descreve o GC Boehm
  implementado (hard cap 128 MiB, I1 até 64 MiB live, OOM sem ponto determinístico) e o
  limite de "programas acima do orçamento"; o bloco de níveis não mudou (nenhum caso novo).
- `TODO.md` — **updated**: §0/§0.1/§0.2 (L6 fechado, `mod.verify` e GC feitos), §9
  (M6 ✅, M7 com GC implementado e bench/corpus completo pendentes), §13.3/§13.7 (GC antes
  do kernel).
- `README.md`, `ESCOPO.md`, `docs/tech/arquitetura.md` — **updated**: status L0–L6,
  dependência de `libgc` para `--emit=exe`, contrato de memória, GC e `mod.verify`.
- `AGENTS.md` — **updated** (local): contrato de memória, status do backend e regra de não
  aumentar o cap.
- `loxia_core/backend/llvm_ir.py`, `loxia_core/backend/driver.py` — **updated**: `LLVMVerificationError`,
  `verify`/`verify_text`, `_verify` no driver e link `-lgc` com dica de instalação;
  `tests/test_ir_verify.py` **novo**.
- `runtime/runtime.c` — **updated**: arena substituída por `GC_malloc`/`GC_MALLOC_ATOMIC`,
  `GC_INIT`, hard cap de 128 MiB, OOM handler e supressão dos warnings do Boehm.
- `tests/test_backend.py` — **updated**: teste de reciclagem (80 MiB de lixo), roots
  (globais, classe, closure, containers, ciclo), `try`/`except` com GC e hard cap de
  memória; o helper de float linka `-lgc`.
- `.github/workflows/ci.yml`, `pyproject.toml` — **updated**: `libgc-dev` no runner e
  marcador `backend` mencionando a dependência.
- `CHANGELOG.md` — **updated**: GC e gate de verificação.

## 2026-11-14 — diagnósticos estruturados (ADR-0075)

Intervalo: `HEAD..HEAD` (diagnósticos; sem commit anterior para comparar no log).

- `docs/spec/erros.md` — **updated**: formato `arquivo:linha:col: error[CODIGO]`, envelope
  JSON v1, tabela de códigos por fase, determinismo e o que ainda falta.
- `docs/spec/semantica.md` — **updated**: referência morta ao `TODO.md` §3.1 trocada pelo
  ADR-0075 (mensagem de erro de runtime).
- `docs/adr/0003-diagnosticos-por-execucao.md` — **no-change** de conteúdo; só o link
  `Relacionados` passou a apontar para o ADR-0075.
- `IDEIAS.md` — **updated**: I-4 teve a parte de erros estruturados movida para o ADR-0075;
  sobrou a discussão de contratos (DbC).
- `TODO.md` — **updated**: §3 restaurada com o que falta em diagnósticos (o §3.1 antigo
  tinha sido removido do arquivo; o texto sobrevive no histórico do git).
- `README.md` — **updated**: flags `--error-format`, `--color`, `--max-errors` e exemplos.
- `docs/spec/erros.md`, `docs/spec/semantica.md`, `docs/decisoes.md`, `CHANGELOG.md` —
  **updated** na fase 2: o erro de runtime passou a usar o mesmo cabeçalho do diagnóstico
  de compilação, com `lox_panic(line, column, code, message)` no runtime C.
- `TODO.md` e `CHANGELOG.md` — **updated** ao corrigir os achados: `Any as T` checa a tag,
  exceções sintéticas têm aridade 1, a exceção não capturada carrega a mensagem,
  `is/as` sobre `Any` checa recursivamente containers/identidade de enum e o caminho
  estático/opcional (boxing de `T?`, literal aninhado, classe local) usa o mesmo matcher.
- `docs/spec/erros.md` — **updated** pelo novo `docs/_hooks/codes.py`: a tabela de códigos
  passou a ser gerada de `CODE_DESCRIPTIONS` (`make codes`), com `--check` em CI.

## 2026-11-14 — M7 fechado e L7b (O2 + bench nativo)

Intervalo: `3642c52..HEAD` (GC/M7, passes de otimização e benchmark nativo).

- `docs/spec/garantias.md` — **no-change**: GC, hard cap e orçamento de memória já estavam
  documentados; `-O2`/benchmark são desempenho, não alteram I1–I4.
- `docs/spec/lexico.md` — **no-change**: o scanner e os tokens não mudaram; a pendência de
  frescor vem de commits anteriores, sem alteração de comportamento léxico.
- `docs/spec/sintaxe.md` — **no-change**: parser/AST não mudaram neste intervalo.
- `README.md` — **updated**: `make bench-native` e status do L7b.
- `TODO.md` — **updated**: M7 marcado como concluído; L7b com `-O2`/bench feito; JIT no
  REPL virou pendência futura (P3) e restou a revisão dos erros de codegen.
- `CHANGELOG.md` — **updated**: passes `-O2`, benchmark nativo e classificação dos erros
  de codegen.
- `bench/README.md` — **novo**: metodologia e tabela de speedup interpretador × nativo.

## 2026-11-14 — Kernel 13.3/13.4 (strings e tabela de primitivas)

Intervalo: `HEAD..HEAD` (cache de code points, primitivas e benchmark).

- `docs/spec/semantica.md` — **updated**: `substr`, `join`, `charCodeAt` e
  `fromCodePoint` no prelúdio, com índices em code points e erros de limites.
- `docs/spec/garantias.md` — **pending**: bloco de níveis regenerado (`k0`); o commit fecha.
- `docs/decisoes.md`, `docs/spec/erros.md` — **no-change** de conteúdo de kernel; o diff é
  gerado/estado de ADR e não muda as garantias I1–I4.
- `docs/spec/lexico.md`, `docs/spec/sintaxe.md` — **no-change**: scanner/parser e gramática
  não foram tocados; a pendência de frescor vem de commits anteriores.
- `ADR-0071` — **updated**: status de implementação e medição `string_scan` (9,1 ms nativo).
- `ADR-0035` — **updated**: nota de atualização para o cache de code points.
- `bench/README.md` — **updated**: tabela e leitura do `string_scan`.

## 2026-11-14 — Kernel 13.2 (SO, args e I/O)

Intervalo: `HEAD..HEAD` (primitivas de SO e `main(argc, argv)`).

- `docs/spec/semantica.md` — **updated**: `args`, `io.*`, `os.*`, `time.*`, ambiente e
  códigos de `os.exit`.
- `TODO.md` — **updated**: tabela 13.2 marcada como entregue e ordem do kernel.
- `ADR-0071` — **updated**: status 13.2/13.3/13.4 e `main(argc, argv)`.
- `README.md`, `CHANGELOG.md` — **updated**: kernel v1 pronto e próximo passo imports/stdlib.
- `tests/test_kernel.py` — **novo**: args, getenv, os.exit e leitura/escrita de arquivo no
  interpretador; `test_backend.py` cobre `args()` no binário.

## 2026-11-14 — Imports/módulos (ADR-0073)

Intervalo: `HEAD..HEAD` (sintaxe, loader, privacidade, desugar e std mínima).

- `docs/spec/sintaxe.md` — **updated**: formas `import`/`from`, aliases, topo e módulo-arquivo.
- `docs/spec/semantica.md` — **updated**: módulo/pasta, `_` privado, sem módulo-valor e
  resolução pelo root do entry.
- `docs/adr/0073-imports-modulos.md` — **updated**: aceito e implementado; decisões de
  arquivo=módulo, pasta=namespace, `std.` reservado, `from`/`as` e desugar.
- `docs/adr/0066-orcamento-e-gate-sintatico.md` — **updated**: 27 palavras-chave e 11
  formas de statement.
- `docs/adr/README.md`, `docs/decisoes.md` — **updated**: status accepted.
- `tests/test_modules.py` — **novo**; coverage de from/namespace/privado/ciclo/declarações.

## 2026-11-14 — T1 base: std.strings e std.lists

Intervalo: `HEAD..HEAD` (primeiros módulos T1 sobre imports/kernel).

- `std/strings.lox`, `std/lists.lox` — **novos**: funções em Lox puro; privacidade `_`
  dentro do módulo e uso de `substr`/`join`/`charCodeAt`.
- `docs/spec/semantica.md` — **updated**: API T1 e garantia de determinismo.
- `TODO.md` — **updated**: T1 em andamento; strings base completa e lists base parcial.
- `tests/cases/std_strings.lox`, `std_lists.lox` — **novos** no nível `t1`.
- `CHANGELOG.md` — **updated**: T1 base.

## 2026-11-14 — `std.lists.sort` e lacunas T1

Intervalo: `HEAD..HEAD` (decisão do comparador e funções restantes de lists).

- `docs/adr/0076-std-lists-sort.md` — **novo**: comparador de três vias, merge sort
  estável, lista nova; `sortBy`/`groupBy` adiados.
- `docs/spec/semantica.md` — **updated**: contrato de `sort` e utilitários genéricos.
- `TODO.md`, `CHANGELOG.md`, `docs/adr/README.md`, `docs/decisoes.md` — **updated**.
- `std/lists.lox` — **updated**: `sort`, `zip`, `flatten`, `flatMap`, `unique`, `chunk`,
  `partition`; testes no caso `t1`.

## 2026-11-15 — cleanup de `try`/`return` e bordas do runtime

Intervalo: `HEAD..HEAD` (frame de `try` no `return`, igualdade de mapa e `charCodeAt`).

- `docs/spec/garantias.md` — **updated**: bloco de níveis regenerado; 3 casos novos em
  `l6` (`try_return_cleanup`, `map_equality_depth`, `char_code_at_bounds`).
- `docs/spec/erros.md` — **updated**: erro de runtime dentro de `try` é capturável como
  `LoxRuntimeError` e `e.message` funciona; `Result` é alternativa explícita.
- `docs/spec/lexico.md` — **no-change**: scanner, keywords, `token_type` e `tokens` não
  mudaram; o léxico continua o mesmo.

## 2026-11-15 — T1 completa (maps, numeric, asserts, results)

Intervalo: `HEAD..HEAD` (stdlib T1, inferência de `T?`, math em contexto esperado).

- `docs/spec/semantica.md` — **updated**: seção `stdlib T1` com `std.maps`, `std.numeric`,
  `std.asserts` e `std.results`, semântica de lista vazia/erros e limite `Map[String, V]`;
  `sources:` ganhou `std/**`.
- `docs/spec/garantias.md` — **updated**: bloco de níveis regenerado; 4 casos em `t1` e
  `math_optional` em `l6`.
- `docs/spec/erros.md` — **no-change**: catálogo de códigos e mensagens não mudou; as
  correções de inferência no checker (`T?` × `Int?` e tipo de chamada em contexto
  esperado) não alteram diagnóstico.
- `README.md`, `TODO.md`, `CHANGELOG.md`, `TIPOS.md` — **updated**: T1 concluída, próximo
  é T2; lacuna de enum genérico em lambda registrada.

## 2026-11-15 — ADR-0077: limite de pilha (proposto)

Intervalo: `HEAD..HEAD` (decisão de profundidade de chamadas; código não implementado).

- `docs/adr/0077-limite-de-pilha.md` — **novo** (proposed): limite compartilhado de
  1.000 chamadas Lox, erro `R1015`/`Stack overflow.`, restauração da profundidade no
  unwinding e medições dos dois motores.
- `docs/adr/README.md` — **updated**: linha 0077 no índice.
- `TODO.md` — **updated**: contador de pilha na fila depois de T2; stack trace depende
  do ADR.
- `docs/decisoes.md` — **no-change**: ADR-0077 está `proposed`; o resumo só lista
  decisões fechadas.
- `docs/spec/erros.md`, `docs/spec/lexico.md` — **no-change**: sem mudança de
  comportamento, código de erro ou léxico nesta rodada.

## 2026-11-15 — Loxia/`.lx` e `RuntimeError` (ADR-0078)

Intervalo: `HEAD..HEAD` (renomeação de pacote, extensão e classe embutida; sem mudança de
semântica).

- `docs/adr/0078-nome-loxia-extensao-lx.md` — **novo** (accepted): nome, extensão, camadas
  de nomenclatura e a alternativa `LoxiaError` rejeitada.
- `docs/adr/README.md` — **updated**: linha 0078 no índice.
- `docs/decisoes.md` — **updated**: linha de Exceções com `RuntimeError` + nova linha
  "Nome e extensão".
- `docs/spec/semantica.md`, `docs/spec/erros.md` — **updated**: `RuntimeError` no lugar de
  `LoxRuntimeError` (nomes de classe embutida; nenhum comportamento mudou).
- `docs/tech/arquitetura.md` — **updated**: links para `loxia/`, `Loxia.run` e o nome
  embutido; a classe Python `LoxRuntimeError` continua documentada como interna.
- `README.md`, `TODO.md`, `CHANGELOG.md` — **updated**: título, comandos, extensão e item
  §11 de nome/extensão fechado.
- `docs/adr/0003`, `0042`, `0062`, `0072`, `0077`, `0014`, `0026` — **updated** (só
  cabeçalho): nota "atualizado por ADR-0078"; corpo histórico preservado.
- `docs/spec/lexico.md`, `sintaxe.md`, `garantias.md` — **no-change**: renomear a extensão
  e a classe embutida não altera léxico, gramática nem as garantias I1–I4.

## 2026-11-15 — Stdlib T2 (ADR-0079)

Intervalo: `d0804a5..HEAD` (nove módulos em `std/`, kernel em 17 primitivas,
campos-container, `str(Any)` e validação de chave de `Map` no runtime C).

- `docs/adr/0079-stdlib-t2.md` — **novo** (accepted): kernel T2, ABI de campo-container,
  `str(Any)`, `R1014` no C, `Set[T]` com `Map[Any, Bool]` e a superfície dos módulos.
- `docs/adr/README.md`, `docs/adr/0071-primitivas-de-runtime.md` — **updated**: linha no
  índice e nota "atualizado por ADR-0079" (teto 15 → 17; corpo histórico preservado).
- `docs/spec/semantica.md` — **updated**: seção `stdlib T2` com contrato de cada módulo,
  ambiente × determinístico e a lacuna de `Set[Float]`.
- `docs/spec/garantias.md` — **updated**: funções ambiente (incluindo `std.fs`, leitura de
  `std.io`, `time.*`) explicitamente fora do I3; bloco de níveis regenerado com `t2`.
- `docs/decisoes.md` — **updated**: cinco linhas (kernel T2, campos-container, `str(Any)`,
  chave de `Map` no C, stdlib T2).
- `TODO.md`, `README.md` — **updated**: T2 marcada como concluída; próximo é o limite de
  pilha; kernel documentado em 17 primitivas.
- `editors/` — **updated** (`make grammar`): `fs` entrou em `BUILTIN_NAMES`; a gramática é
  gerada, não editada à mão.
- `docs/spec/{lexico,sintaxe,erros}.md` — **no-change**: nenhuma sintaxe, palavra-chave ou
  código de diagnóstico novo.

## 2026-11-15 — Cache de build do runtime (infra)

Intervalo: `c4a4511..HEAD` (cache do `runtime.o` no driver + `make test-fast`/
`check-fast`; sem mudança de comportamento observável).

- `docs/spec/garantias.md` — **no-change**: I1–I4, canais e memória não mudaram; o cache
  do `runtime.o` afeta só o tempo de build e não entra na saída (caminho de erro continua
  sanitizado para `<build>`).
- `docs/tech/arquitetura.md` — **updated**: parágrafo do cache no pipeline nativo e o
  motivo (o backend dominava a suíte de testes).
- `README.md`, `Makefile`, `AGENTS.md` — **updated**: `make test-fast`/`check-fast` e
  `LOX_BUILD_CACHE` documentados.

## 2026-11-15 — Nomenclatura: traits → interfaces (ADR-0080)

Intervalo: `HEAD`..working tree (renomeação antes da implementação; sem mudança de
comportamento observável).

- `docs/adr/0080-interfaces-nominais-implementacao.md` — **novo** (accepted, plano):
  desenho da v1 (sintaxe, tipos, defaults, conflitos, backend B1/B2) com o conceito
  chamado de **interface**, não "trait".
- `docs/adr/0038-traits-nominais.md` — **updated** (só cabeçalho): status
  `superseded by ADR-0080 (nomenclatura)` e nota; corpo histórico preservado com "trait".
- `docs/adr/README.md` — **updated**: linhas 0038 e 0080 no índice.
- `docs/decisoes.md` — **updated**: linha "Interfaces (ex-traits)" apontando 0038+0080;
  o freeze passa a dizer "interfaces".
- `TODO.md`, `TIPOS.md`, `ESCOPO.md`, `IDEIAS.md`, `README.md` — **updated**: nomenclatura
  viva; o item do Lox2 continua identificado como "traits".
- `docs/spec/semantica.md` — **updated**: "até existir interface" na seção de generics
  (nenhuma gramática nova).
- `docs/spec/garantias.md` — **no-change**: a renomeação não muda I1–I4, corpus, canais
  nem o contrato de memória.
- `AGENTS.md` — **updated** (local): status e freeze com "interfaces".

## 2026-11-15 — Interfaces nominais v1 (ADR-0080, fases T1–T8)

Intervalo: `HEAD`..working tree (`interface`/`implements`, checker/tree-walk e backend B1).

- `docs/spec/sintaxe.md` — **updated**: EBNF de `interfaceDecl`/`implements`, abstrato ×
  default e `implements` contextual.
- `docs/spec/semantica.md` — **updated**: seção Interfaces (nominal, conformidade,
  defaults, ordem de resolução, `is`/`as` recusado, lacuna B1).
- `docs/spec/lexico.md` — **updated**: `interface` na lista de palavras-chave.
- `docs/spec/garantias.md` — **updated** (`make docs-sync`): dois casos novos em
  `PENDING` (interfaces no backend B1).
- `docs/spec/erros.md` — **no-change**: nenhum código de diagnóstico novo; a feature reusa
  `E3015`/`E3017`/`E3005`/`E1005`/`E1004`/`E2005`.
- `docs/adr/0066-orcamento-e-gate-sintatico.md` — **updated**: placar 28 palavras-chave e
  6 formas de declaração.
- `docs/adr/0080-interfaces-nominais-implementacao.md` — **updated**: status implementado
  (tree-walk/checker + B1) e nota de entrega.
- `docs/decisoes.md`, `TODO.md`, `TIPOS.md`, `ESCOPO.md`, `README.md` — **updated**:
  status da v1 e pendência da ABI B2.
- `editors/` — **updated** (`make grammar`): `interface` no grupo de declaração.
- `docs/tech/arquitetura.md` — **updated**: `LoxInterface` na tabela de módulos.
- `AGENTS.md` — **updated** (local): status da feature.

## 2026-11-15 — Interfaces no backend (ADR-0080, fase B2)

Intervalo: `HEAD`..working tree (ABI `interface_id` + `itab`, dispatch e casos no
diferencial; sem mudança de sintaxe).

- `docs/spec/garantias.md` — **updated** (`make docs-sync`): **136 casos** em `LEVELS`,
  **0 em `PENDING`**; `interfaces.lx` e `interface_decl.lx` promovidos.
- `docs/spec/semantica.md` — **updated**: conformidade por assinatura exata e ABI B2
  (`itab` no descritor); a lacuna B1 sai da descrição corrente.
- `docs/adr/0080-interfaces-nominais-implementacao.md` — **updated**: B2 implementada,
  B1 marcada como histórico e assinatura exata documentada.
- `docs/spec/erros.md` — **no-change**: nenhum código de diagnóstico novo.
- `docs/decisoes.md`, `TODO.md`, `TIPOS.md`, `ESCOPO.md`, `README.md`, `AGENTS.md` —
  **updated**: interfaces implementadas no tree-walk/checker e no backend; falta só
  constraints.

## 2026-11-15 — Constraints em funções genéricas (ADR-0081)

Intervalo: `HEAD`..working tree (sintaxe `T: Ord + Num + Interface`, checker, stdlib e
caso no corpus; backend inalterado).

- `docs/adr/0081-constraints-generics.md` — **new**: desenho de bounds, `Ord`/`Num`,
  regras de operador, checagem na chamada, limites da v1 e stdlib.
- `docs/spec/sintaxe.md` — **updated**: `functionTypeParameters`/`typeParameter`/
  `constraint` no EBNF e prosa (só funções aceitam bounds).
- `docs/spec/semantica.md` — **updated**: `Ord`/`Num`/interface, operadores, métodos e
  checagem de type arguments; classes/enums sem bounds.
- `docs/spec/garantias.md` — **updated** (`make docs-sync`): **137 casos** em `LEVELS`,
  **0 em `PENDING`**; `generic_constraints.lx` no `t7`.
- `docs/spec/erros.md` — **updated** (`make docs-sync`): contagem de `E3001` mudou com
  os bounds; nenhum código novo.
- `docs/decisoes.md`, `TODO.md`, `TIPOS.md`, `ESCOPO.md`, `README.md`, `AGENTS.md` —
  **updated**: constraints de função implementadas; classes/enums e interfaces genéricas
  seguem pós-MVP.
- `docs/adr/0038-traits-nominais.md` e `docs/adr/README.md` — **updated**: constraints
  entregues pelo ADR-0081, sem reabrir o modelo nominal.

## 2026-11-15 — Iterador de usuário no `for-in` (ADR-0082)

Intervalo: `HEAD`..working tree (protocolo `iter()`/`next() -> T?`, checker, tree-walk,
backend e caso no corpus; sem sintaxe nova).

- `docs/adr/0082-iterador-de-usuario.md` — **new**: protocolo estrutural, regras de
  checker, runtime, backend e limites (`nil` como sentinela, iterador stateful).
- `docs/adr/0007-ranges-e-iteracao.md` — **updated**: status aponta para o ADR-0082 e a
  fonte fechada deixa de ser a única.
- `docs/spec/semantica.md` — **updated**: fontes de `for-in`, protocolo de usuário,
  erros e `nil` como fim.
- `docs/spec/erros.md` — **updated** (`make docs-sync`): contagem e mensagens de iterador.
- `docs/spec/garantias.md` — **updated** (`make docs-sync`): **138 casos** em `LEVELS`,
  **0 em `PENDING`**; `user_iterator.lx` no `l6`.
- `docs/decisoes.md`, `TODO.md`, `ESCOPO.md`, `README.md`, `AGENTS.md` — **updated**:
  iterador de usuário implementado no tree-walk/checker/backend.

## 2026-11-15 — Variádicos `...args` e spread final (ADR-0083)

Intervalo: `HEAD`..working tree (token `...`, parâmetro/spread, checker, tree-walk,
backend e stdlib; `fmt.format` migrado).

- `docs/adr/0083-variadicos.md` — **new**: assinatura `...xs: T`, spread final, regras,
  ABI, stdlib e alternativas.
- `docs/spec/sintaxe.md` — **updated**: `parameter`/`arguments`/`spread` no EBNF e prosa.
- `docs/spec/semantica.md` — **updated**: variádicos, spread, `init` fora e `FnTy`.
- `docs/spec/erros.md` — **updated**: mensagens de variádico/spread.
- `docs/spec/garantias.md` — **updated** (`make docs-sync`): **139 casos** em `LEVELS`,
  **0 em `PENDING`**; `variadic.lx` no `l6`.
- `docs/adr/0072-stdlib-batteries.md` — **updated**: `fmt.format` agora variádico.
- `docs/decisoes.md`, `TODO.md`, `ESCOPO.md`, `README.md`, `AGENTS.md` — **updated**:
  variádicos e `fmt.format`.
- `editors/` — **updated** (`make grammar`): `...` como operador.

## 2026-11-15 — `type` alias transparente (ADR-0084)

Intervalo: `HEAD`..working tree (`type Nome = Tipo`, resolução no checker, tree-walk,
backend e módulos; sem runtime novo).

- `docs/adr/0084-type-alias.md` — **new**: implementação do item 4 do ADR-0039,
  transparência, forward references/ciclos, backend, módulos e limites.
- `docs/adr/0039-decisoes-tipos-pendentes.md` — **updated**: item 4 aponta para a
  implementação.
- `docs/spec/sintaxe.md` — **updated**: `typeAliasDecl` no EBNF e prosa.
- `docs/spec/semantica.md` — **updated**: alias transparente, expansão e limites.
- `docs/spec/erros.md` — **updated**: mensagens de alias.
- `docs/spec/garantias.md` — **updated** (`make docs-sync`): **140 casos** em `LEVELS`,
  **0 em `PENDING`**; `type_alias.lx` no `l6`.
- `docs/decisoes.md`, `TODO.md`, `TIPOS.md`, `ESCOPO.md`, `README.md`, `AGENTS.md` —
  **updated**: type alias implementado.

## 2026-11-15 — `print` como função builtin (ADR-0085)

Intervalo: `HEAD`..working tree (statement/palavra-chave removidos, `print(valor)` nos dois
motores; migração mecânica de corpus, suíte oficial, exemplos, stdlib e bench).

- `docs/adr/0085-print-como-funcao.md` — **new**: `Any -> Nil`, REPL, backend, migração e
  orçamento (27 palavras-chave, 10 statements).
- `docs/adr/0026-freeze-1.0.md` — **updated**: item 4 substituído; histórico mantido.
- `docs/adr/0066-orcamento-e-gate-sintatico.md` — **updated**: placar 28→27 e 11→10.
- `docs/spec/sintaxe.md` — **updated**: `printStmt` removido; `print(valor)` builtin.
- `docs/spec/semantica.md` — **updated**: `print` como função, REPL e tabela de statements.
- `docs/spec/lexico.md`/`erros.md` — **updated**: keyword e mensagem de `print` removidas.
- `docs/spec/garantias.md` — **updated** (`make docs-sync`): **141 casos** em `LEVELS`,
  **0 em `PENDING`**; `print_function.lx` no `l6`.
- `docs/decisoes.md`, `TODO.md`, `ESCOPO.md`, `README.md`, `AGENTS.md`,
  `tests/official/README.md` — **updated**: `print` função e migração.
- `tests/official/cases`, `tests/cases`, `examples`, `std`, `bench` — **updated**:
  1.265 chamadas `print` migradas em 282 arquivos; testes Python e docs ajustados.

## 2026-11-15 — Narrowing: captura de `var` e merge de fluxo (ADR-0086)

Intervalo: `HEAD`..working tree (checker/resolver; sem mudança de runtime/backend).

- `docs/adr/0086-narrowing-captura-e-merge.md` — **new**: captura/invalidação de `var`
  mutável e merge estruturado de `if`/`while`/`for-in`/`try`.
- ADR-0018/0032/0045 — **updated**: limitações e status; CFG/aliasing completo continua
  fora.
- `docs/spec/semantica.md` — **updated**: chamadas de usuário invalidam capturadas,
  funções começam sem refinos e ramos fazem merge.
- `TODO.md` §8, `TIPOS.md`, `docs/decisoes.md` — **updated**: item de uniões/narrowing
  fechado com as limitações declaradas.
- `tests/test_checker.py` — **updated**: casos de captura local/global, iterador de
  usuário, chamadas nativas, merge de ramos, campos, `for-in` e `try`.
- `docs/spec/erros.md` / `docs/spec/garantias.md` — **no-change**: mudança é só no
  checker; nenhuma mensagem, corpus ou contagem de casos mudou.


## 2026-11-15 — Operator overloading estacionado

- `TODO.md` §8 — **updated**: linha de operator overloading removida; não é pendência de
  implementação.
- `IDEIAS.md` — **updated**: nova seção I-8 (ideias soltas), com operator overloading,
  motivos, escopo mínimo se um dia voltar e critério de reabertura.
- `ESCOPO.md` — **updated**: operator overloading aponta para IDEIAS I-8.


## 2026-11-15 — Trailing closure, match estrutural, extension methods e metaclasses estacionados

- `TODO.md` §8 — **updated**: removidas as linhas `trailing closure`,
  `match estrutural em uniões`, `extension methods` e
  `classes como valores / metaclasses`.
- `IDEIAS.md` — **updated**: I-8 ganhou as quatro ideias com utilidade, custos,
  alternativas e critério de reabertura.
- `ESCOPO.md` — **updated**: os itens apontam para IDEIAS I-8 ou para “fora por enquanto”.

## 2026-11-15 — Limite de pilha 10.000/64 MiB e heap 512 MiB (ADR-0077/ADR-0087)

Intervalo: `HEAD`..working tree (runtime, interpreter, backend, CLI, testes e docs).

- `docs/adr/0077-limite-de-pilha.md` — **updated**: contrato de 10.000 chamadas / 64 MiB,
  correção da medição (limite de frames do Python, não pilha C), contagem ctor+init e
  restauração no unwinding.
- `docs/adr/0087-heap-cap-e-self-hosting.md` — **new**: default de 512 MiB,
  `--max-heap` de build, I1 inalterado em 64 MiB live e nota de self-hosting.
- `docs/adr/0074-gc-boehm-e-contrato-de-memoria.md`, `docs/adr/README.md` — **updated**:
  nota de atualização do cap e índice/status.
- `docs/spec/garantias.md` — **updated**: orçamento de pilha (10k/64 MiB/R1015) e heap
  512 MiB/`--max-heap`; I1 continua em 64 MiB live.
- `docs/spec/erros.md` — **updated**: `R1015` no catálogo gerado.
- `docs/spec/semantica.md` — **updated**: limite de ativações Lox, R1015 catchable e
  restauração por `try`/`finally`.
- `docs/tech/arquitetura.md` — **updated**: limitações de recursão e memória.
- `docs/decisoes.md`, `TODO.md`, `ESCOPO.md`, `README.md`, `CHANGELOG.md`, `AGENTS.md` —
  **updated**: números, fila, flags e registro executivo.
- `tests/cases/stack_*.lx`, `tests/corpus_manifest.py`, `tests/test_backend.py`,
  `tests/test_cli.py` — **updated**: corpus e testes de borda, reserva de pilha e
  override de heap.

## 2026-11-15 — rename `src` → `loxia_core`

Renomeado o pacote do motor (`git mv src loxia_core`): 80 arquivos Python com imports
`from loxia_core.*`, 80 documentos com caminhos atualizados, `pyproject.toml` (mypy),
loader (`STD_ROOT`), `editors/build_grammar.py`, `docs/_hooks/{codes,freshness}.py` e o
teste de sombreamento da stdlib. Resolve a dívida registrada no
[ADR-0088](../docs/adr/0088-distribuicao-e-raizes-de-modulo.md) (pacote top-level `src` no
wheel). Nenhum comportamento mudou: suíte completa verde, incluindo o backend.

## 2026-11-15 — empacotamento (ADR-0088, parte entregue)

`pyproject.toml` ganhou `[build-system]` (hatchling), `[project.scripts] loxia`, metadados e
`force-include` de `std/` e `runtime/` para dentro de `loxia_core`. O novo
`loxia_core/bundle.py` resolve dev (raiz do repo) × instalado (`importlib.resources`), e o
loader/driver usam ele. Verificado com wheel real: `loxia --version`, `import std.json`,
`--emit=ll` e `--emit=exe` (runtime empacotado) fora do clone. README ganhou a seção
"Instalar"; workflow de release com Trusted Publishing.

## 2026-11-15 — triagem pós-empacotamento

Intervalo: mudanças do empacotamento (ADR-0088) ainda não commitadas no momento da
triagem; o marcador `<!-- triaged: <sha> -->` deve ser adicionado no commit que fecha
este lote.

- `docs/spec/garantias.md` — **no-change**: `loxia_core/bundle.py` mudou a *localização*
  de `std/` e `runtime.c` (dev × wheel), não o contrato de I1–I4 nem os orçamentos.
- `docs/spec/semantica.md` — **no-change**: a mudança em `loxia_core/loader/**` é de
  resolução de bundle; a semântica de módulos e imports não mudou.
- `docs/decisoes.md` — **updated**: linha de distribuição passa a dizer que o
  empacotamento foi entregue (comando + `std/` + `runtime.c` no wheel).

## 2026-11-15 — fonte de módulo nos diagnósticos (`Token.file`)

Intervalo: `HEAD`..working tree. Diagnóstico de compilação em módulo passou a apontar o
arquivo do módulo (com trecho/caret e `span.file` no JSON); runtime e nativo intocados,
então o I1 não muda. O marcador `<!-- triaged: <sha> -->` fica para o commit que fechar o
lote (junto do empacotamento acima).

- `docs/spec/erros.md` — **updated**: caminho do módulo e `std/...`, span por token e
  limite declarado do runtime (arquivo da entrada até o frame stack).
- `docs/tech/arquitetura.md` — **updated**: as seções de diagnósticos/limitações diziam
  “sem spans, códigos ou JSON”; reescritas para o estado do ADR-0075.
- `TODO.md` — **updated**: §0.2 item 5 e §11.9 (fonte de módulo entregue; resta `..`).

## 2026-11-15 — stack trace de runtime (ADR-0089)

Intervalo: `HEAD`..working tree. Erro de runtime não capturado passa a imprimir frames
(nome + call site) nos dois motores, com recorte 5+5+elisão; `R1015` ganha posição e o
runtime em módulo aponta o módulo. O marcador `<!-- triaged: <sha> -->` fica para o commit
que fechar o lote.

- `docs/adr/0089-stack-trace-de-runtime.md` — **new**: formato, captura, ABI, recorte,
  revisão do R1015 e o que fica de fora.
- `docs/adr/0077-limite-de-pilha.md` — **updated** (nota): R1015 com posição e frames;
  limite 10.000/64 MiB inalterado.
- `docs/spec/erros.md` — **updated**: stack trace, `trace` no JSON, `short` sem frames,
  runtime em módulo.
- `docs/spec/garantias.md` — **updated**: I1 inclui o trace em stderr; R1015 com posição;
  stack trace saiu da lista de fora-de-garantia.
- `docs/spec/semantica.md` — **updated**: R1015 com posição/trace e exceção não capturada
  com frames.
- `docs/tech/arquitetura.md` — **updated**: captura no tree-walk × array no nativo.
- `docs/decisoes.md`, `docs/adr/README.md`, `README.md`, `CHANGELOG.md`, `TODO.md` —
  **updated**: índice, resumo, diagnóstico de runtime, changelog e fila.
- `docs/spec/lexico.md` — **updated**: a página ainda dizia que não havia módulos e que
  "um arquivo `.lx` é um programa"; agora reflete arquivo=módulo (ADR-0073). O resto da
  página (regras léxicas) não mudou com `Token.file`, então não foi tocado.

## 2026-11-15 — labels, notas e sugestão nos diagnósticos

Intervalo: `HEAD`..working tree. O modelo já tinha `labels`/`notes`/`help`; esta rodada
adiciona produtores (E2001/E2002/E3003) e o render humano do segundo trecho. Sem ADR: é o
uso do contrato do ADR-0075, não uma decisão nova.

- `docs/spec/erros.md` — **updated**: seção de labels/notas/ajuda com exemplos e a regra
  do `short`/JSON; catálogo de códigos não mudou.
- `CHANGELOG.md` — **updated**: item de diagnóstico com labels/sugestão.
- `docs/log.md` — **updated**: esta triagem.

## 2026-11-15 — ADRs de ecossistema: LSP, docs, estilo/formatter e CLI

Intervalo: `HEAD`..working tree. Decisões de ecossistema fechadas com o dono do projeto;
tudo é **plano** (implementação pendente), então nenhuma página de `docs/spec/` mudou.

- `docs/adr/0090-lsp-escopo-e-hospedagem.md` — **new**: LSP em Python no repo, JSON-RPC à
  mão, fases LSP-0/1/2, mapeamento e paridade.
- `docs/adr/0091-doc-comments-e-geracao-de-docs.md` — **new**: `///`, Markdown, anexação,
  API em inglês, `loxia doc`, registry de builtins e política da stdlib.
- `docs/adr/0092-estilo-e-formatter.md` — **new**: nomes, perfil 2/100/K&R/`;`/`fn`, escopo
  minimal, fases Python → Lox e dogfood após T3.
- `docs/adr/0093-cli-agent-friendly-e-reparo.md` — **new**: subcomandos, JSONL/watch,
  timeout `C0001`, warnings `W1xxx`/`-Werror` e schema/loop de `fixes[]`.
- `docs/adr/0066`, `docs/adr/0075` — **updated**: notas de atualização (doc comment e
  fixes/C/W).
- `docs/adr/README.md`, `docs/decisoes.md`, `TODO.md` — **updated**: índice, resumo e fila
  §0.2/§7/§10/§13.7/§14.
- `docs/spec/garantias.md` — **no-change**: os ADRs 0090–0093 são planos; I1–I4 e os
  orçamentos atuais não mudam até a implementação.
- `docs/spec/semantica.md` — **no-change**: `///`, `loxia doc`, CLI/LSP ainda não são
  comportamento implementado; a spec continua descrevendo o estado atual.


<!-- triaged: 3cacb66 -->

## 2026-11-16 — CLI agent-friendly (core), warnings e C0001

Intervalo: `HEAD`..working tree. Implementa a primeira fatia do ADR-0093: subcomandos
aditivos, `capabilities`/`explain`, `--json`/`--json-lines`, `--stdin`, `--timeout`
(`C0001`/124), `--watch` restrito a `check` e `W1001`/`-Werror`. `fixes[]`, `W1002`,
`fmt`, `doc` e `lsp` continuam pendentes.

- `loxia/cli.py` — **updated**: subcomandos, JSONL, timeout, watch, stdin, warnings.
- `loxia_core/diagnostics/codes.py` — **updated**: `C0001`, `W1001`.
- `loxia_core/diagnostics/error_reporter.py` — **updated**: `warning`/`werror`.
- `loxia_core/semantics/resolver.py` — **updated**: local não lido.
- `loxia_core/diagnostics/render.py` — **updated**: `diagnostic_json` público.
- `docs/spec/erros.md` — **updated**: fases CLI, warnings e `--json-lines`/timeout.
- `README.md`, `docs/tech/arquitetura.md`, `CHANGELOG.md`, `TODO.md`,
  `docs/adr/0093`, `docs/adr/README.md`, `docs/decisoes.md` — **updated**: contrato e status.
- `tests/test_cli.py`, `tests/test_docs_consistency.py` — **updated**: cobertura nova.

<!-- triaged: 20de298 -->

## 2026-11-16 — doc comments `///` e `loxia doc`

Intervalo: `HEAD`..working tree. Implementa a primeira fatia do ADR-0091: doc comments
`///` no scanner/AST/parser, `loxia doc` Markdown/JSON e scope de documentação na grammar.
Docs obrigatórias da stdlib/builtins e a geração de `docs/stdlib/` continuam pendentes.

- `loxia_core/frontend/tokens.py`, `scanner.py`, `parser.py`, `stmt.py` — **updated**:
  `doc` no token/AST e anexação por linha imediatamente anterior.
- `loxia/docgen.py` — **new**: extração e render Markdown/JSON.
- `loxia/cli.py` — **updated**: subcomando `doc` (`--stdin`, `--json`).
- `editors/build_grammar.py` e artefatos gerados — **updated**: scope
  `comment.line.documentation.loxia`; `tests/test_editor_grammar.py` ajustado.
- `docs/spec/lexico.md` — **updated**: `///` e regra de vínculo.
- `README.md`, `CHANGELOG.md`, `TODO.md`, `docs/adr/0091`, `docs/adr/README.md`,
  `docs/decisoes.md`, `docs/tech/arquitetura.md` — **updated**: contrato/status.
- `tests/test_cli.py` — **updated**: cobertura de doc/Markdown/JSON/anexação.

<!-- triaged: ed30798 -->

## 2026-11-16 — estilo e formatter mínimo

Intervalo: `HEAD`..working tree. Implementa a primeira fatia do ADR-0092: guia de estilo
normativo e `loxia fmt` Python mínimo (indentação de bloco, `;` de fim de linha, newline
final, preservação de strings/comentários), com `--check`/`--stdin`. `fn` em método,
trailing comma/reflow e o dogfood Lox continuam pendentes.

- `docs/guia-estilo.md` — **new**: nomes, formatação, imports e doc comments.
- `loxia/formatter.py` — **new**: formatter Python de referência.
- `loxia/cli.py` — **updated**: subcomando `fmt`.
- `tests/test_formatter.py` — **new**: idempotência, check/stdin, strings/comentários.
- `docs/adr/0092`, `docs/adr/README.md`, `docs/decisoes.md`, `TODO.md`, `CHANGELOG.md`,
  `README.md`, `docs/tech/arquitetura.md` — **updated**: status/contrato.

<!-- triaged: 18f0697 -->

## 2026-11-16 — LSP-0

Intervalo: `HEAD`..working tree. Implementa a primeira fatia do ADR-0090: servidor
`loxia lsp` em Python com JSON-RPC stdio à mão, full sync, `publishDiagnostics` e
`documentSymbol`; LSP-1/2 (hover/definition/completion) continuam pendentes.

- `loxia/lsp.py` — **new**: servidor LSP-0.
- `loxia/cli.py` — **updated**: subcomando `lsp`.
- `tests/test_lsp.py` — **new**: transcrições initialize/didOpen/diagnostics/change/
  documentSymbol/shutdown.
- `README.md`, `CHANGELOG.md`, `TODO.md`, `docs/adr/0090`, `docs/adr/README.md`,
  `docs/decisoes.md`, `docs/tech/arquitetura.md` — **updated**: contrato/status.

## 2026-11-16 — LSP-1 básico (hover/definition)

Intervalo: `HEAD`..working tree. Complementa o LSP-0 com `SymbolIndex` e
`Resolver.references`: hover de assinatura/tipo/doc e go-to-definition para variáveis,
funções, classes, campos/métodos, enums e variantes. LSP-2 segue pendente.

- `loxia/symbols.py` — **new**: índice de declarações/referências/tipos.
- `loxia_core/semantics/resolver.py` — **updated**: `references` uso→declaração.
- `loxia/cli.py` — **updated**: estado da última análise para o LSP.
- `loxia/lsp.py` — **updated**: hover/definition e capabilities.
- `tests/test_lsp.py` — **updated**: hover/definition de função, variável e campo.
- `README.md`, `CHANGELOG.md`, `TODO.md`, `docs/adr/0090`, `docs/adr/README.md`,
  `docs/decisoes.md`, `docs/tech/arquitetura.md` — **updated**: status.
- `docs/spec/erros.md` — **no-change**: `Resolver.references` é estado interno do LSP;
  catálogo, spans e exit codes de erro não mudaram.

<!-- triaged: fab93f6 -->

## 2026-11-16 — docs da stdlib e builtins

Intervalo: `HEAD`..working tree. Implementa a fatia de documentação do ADR-0091: doc
comments `///` em toda a API pública de `std/*.lx`, registry de builtins e geração de
`docs/stdlib/` (índice + 15 módulos + builtins) por `docs/_hooks/stdlib.py`, com
`make stdlib-docs` e teste de cobertura.

- `std/*.lx` — **updated**: doc comments English da API pública.
- `loxia/builtins_docs.py` — **new**: registry de builtins.
- `docs/_hooks/stdlib.py`, `docs/stdlib/*` — **new/updated**: geração e páginas.
- `Makefile`, `README.md`, `docs/spec/semantica.md`, `CHANGELOG.md`, `TODO.md`,
  `docs/adr/0091`, `docs/decisoes.md`, `docs/tech/arquitetura.md` — **updated**.
- `tests/test_stdlib_docs.py` — **new**: cobertura e drift.

<!-- triaged: 43f76a2 -->

## 2026-11-16 — LSP-2 parcial

Intervalo: `HEAD`..working tree. Complementa o LSP com `completion` (global e por membro),
`signatureHelp`, `documentFormatting` (reusa `loxia/formatter.py`) e
`semanticTokens/full`; `codeAction`/fixes, rename e spans formais seguem pendentes.

- `loxia/lsp.py` — **updated**: capabilities/handlers/helpers.
- `loxia/cli.py` — **updated**: features em `capabilities`.
- `tests/test_lsp.py` — **updated**: formatting, completion, signature e semantic tokens.
- `README.md`, `CHANGELOG.md`, `TODO.md`, `docs/adr/0090`, `docs/decisoes.md`,
  `docs/tech/arquitetura.md` — **updated**: status.

<!-- triaged: 14cded2 -->

## 2026-11-16 — modelo de fixes estruturados

Intervalo: `HEAD`..working tree. Implementa o pré-requisito do ADR-0093: `Fix`, `Edit` e
`Applicability` no `Diagnostic`, com `fixes[]` no JSON. Os produtores e a análise de
confiabilidade ficam em [`tech/fixes.md`](tech/fixes.md) e no TODO.

- `loxia_core/diagnostics/diagnostic.py`, `render.py`, `error_reporter.py` — **updated**.
- `docs/spec/erros.md`, `docs/tech/fixes.md`, `docs/adr/0093`, `TODO.md`,
  `CHANGELOG.md`, `README.md` — **updated**.
- `tests/test_diagnostics.py` — **updated**: JSON e reporter com fixes.

<!-- triaged: fbe7f8e -->

## 2026-11-16 — fixes restantes, spans e rename cross-file

Intervalo: `30d0275`..`055fd49`. Fecha os produtores de fix restantes, adiciona
`loxia/source_index.py` e rename cross-file conservador no LSP.

- `docs/decisoes.md` — **updated**: linha de property-based (ADR-0098).
- `docs/spec/erros.md` — **updated**: bloco gerado de códigos (W1002 incluso).
- `docs/spec/garantias.md` — **updated**: contagens/status do corpus gerados.
- `docs/spec/semantica.md` — **updated**: pureza de módulo/W1002 e `std.property`.
- `docs/spec/sintaxe.md` — **no-change**: nenhuma sintaxe nova; os campos de token
  (`Import.start/end`, `Var.keyword`, `Field.end`, `Function.end`, `Call.commas`) são
  internos do AST/parser.

<!-- triaged: 055fd49 -->

## 2026-11-16 — tooling de editor

Intervalo: `3fbf12f`..`fb48480`. Fecha o formatter fase 1, `workspace/symbol` e o cliente
VS Code.

- `docs/adr/0090-lsp-escopo-e-hospedagem.md` — **updated**: `workspace/symbol` e cliente.
- `docs/adr/0092-estilo-e-formatter.md` — **updated**: fase 1 implementada; dogfood adiado.
- `docs/guia-estilo.md` — **updated**: `fn`/trailing comma no formatter.
- `docs/spec/sintaxe.md` — **updated**: trailing comma aceito.
- `docs/spec/garantias.md` — **updated**: contagem do corpus (`trailing_comma`).
- `TODO.md`, `README.md`, `CHANGELOG.md`, `docs/tech/arquitetura.md`, `editors/README.md` —
  **updated**: fila, comandos, capacidades e instruções.
- `docs/decisoes.md` — **no-change**: nenhuma decisão nova; formatter/LSP já estão nos
  ADR-0090/0092.
- `docs/spec/erros.md` — **no-change**: nenhum código de diagnóstico mudou.

<!-- triaged: fb48480 -->

## 2026-11-16 — completion do LSP por escopo

Intervalo: `abbd3a3`..`64dfea4`. A completion deixa a AST reescrita e passa a usar a AST
original: escopo, imports, módulos, `this`/`super`, enums e membros nativos.

- `docs/adr/0090-lsp-escopo-e-hospedagem.md` — **updated**: completion por escopo/imports.
- `docs/tech/arquitetura.md` — **updated**: `loxia/completion.py`.
- `editors/vscode/README.md` — **updated**: completion.
- `docs/decisoes.md` — **no-change**: nenhuma decisão nova; é refinamento do LSP-2 já
  registrado no ADR-0090.

<!-- triaged: 64dfea4 -->

## 2026-11-17 — Fase 0: histórico limpo e links públicos

Nota: a reescrita do histórico removeu `IDEIAS-REDDIT.md`; os SHAs anteriores a este dia
não existem mais. O marcador abaixo usa o SHA reescrito.

- `docs/spec/garantias.md` — **no-change**: `levels.py --write` regenerou o bloco idêntico;
  a fonte `7f3f9af` mudou backend/stdlib, mas o contrato e o status não.
- `docs/stdlib/index.md` — **no-change**: `stdlib.py --write` regenerou as 27 páginas sem
  diff; a API documentada já cobre `std.property.listOf`.
- `docs/adr/0066-orcamento-e-gate-sintatico.md`, `docs/adr/0078-nome-loxia-extensao-lx.md`,
  `docs/README.md`, `docs/tech/arquitetura.md`, `docs/glossario.md` — **updated**: links
  para o `AGENTS.md` local trocados por alvos públicos (ADR-0014, guia de estilo,
  garantias, spec/erros); o `CONTRIBUTING.md` entra na próxima etapa.
- `docs/spec/semantica.md` — **updated**: `io.readLine`/`io.readAll` exigem UTF-8 estrito,
  independente do locale.

<!-- triaged: 7f3f9af -->

## 2026-11-17 — pós-fix de stdin e links

- `docs/decisoes.md` — **no-change**: os ADR-0066/0078 só trocaram links locais por alvos
  públicos; nenhuma decisão mudou.
- `docs/stdlib/builtins.md` — **no-change**: `make docs-sync` regenerou sem diff; a mudança
  em `primitives.py` foi só o decode estrito de stdin, sem API nova.

<!-- triaged: 47f9f45 -->

## 2026-11-17 — SPDX headers

- `docs/spec/*.md` (5 páginas) — **no-change**: o header SPDX é comentário; nenhum
  comportamento, gramática ou mensagem de erro mudou.
- `docs/stdlib/*.md` (27 páginas) — **no-change**: `stdlib.py --write` não produziu diff;
  o header não altera os doc comments.
- `docs/decisoes.md` — **no-change**: a linha do ADR-0101 já entrou no PR de licença; o
  header SPDX não toca decisões.

<!-- triaged: 7629214 -->

## 2026-11-17 — site de documentação

- `docs/decisoes.md` — **updated**: entrou a linha do ADR-0103 (Starlight em `site/`,
  staging de `docs/`, i18n com referência pt-BR e arquivo 1.0). Nenhuma decisão de
  linguagem mudou; o restante é infraestrutura de publicação.

<!-- triaged: 3055e2b -->

## 2026-11-17 — `loxia repl` e layout do pacote

- `docs/spec/*` — **no-change**: nenhuma semântica, sintaxe ou código de diagnóstico mudou;
  o commit só acrescenta um subcomando de CLI e um teste de empacotamento.
- `docs/decisoes.md` — **no-change**: a Fase 0 completa o escopo já aceito no ADR-0093; não
  há decisão nova.
- `docs/tech/arquitetura.md` — **no-change**: a linha do CLI já citava o REPL e a tabela de
  comandos do README foi atualizada no mesmo commit.

<!-- triaged: 4c73c6a -->

## 2026-11-17 — lock, hash e `--frozen`

- `docs/spec/semantica.md` — **updated**: `loxia.lock`, `--frozen`/`--offline`/`--cache-dir`,
  cache por projeto e a regra de identidade (nome + origem + versão + `sha256`).
- `docs/spec/erros.md` — **updated**: `C0002` (gerado por `make codes`).
- `docs/tech/arquitetura.md` — **updated**: loader/lock/deps e as flags novas do CLI.
- `docs/decisoes.md` — **updated**: linha do ADR-0104.
- `docs/adr/README.md` — **updated**: índice com o ADR-0104.

<!-- triaged: df489c5 -->

## 2026-11-17 — dependências `git`

- `docs/spec/semantica.md` — **updated**: `git`/`rev`, commit travado, mirror/checkout e
  `--offline`; `run` sem rede.
- `docs/tech/arquitetura.md` — **updated**: `deps.py` agora cobre mirror/checkout git.
- `docs/decisoes.md` — **updated**: linha do ADR-0105.
- `docs/adr/README.md` — **updated**: índice com o ADR-0105; ADR-0104 aponta para ele.
- `examples/README.md` — **updated**: seção do monorepo com `lock --check`.

<!-- triaged: a4fe6d1 -->

## 2026-11-17 — scaffolding `loxia new`/`init`

- `docs/spec/erros.md` — **updated**: `C0003` (gerado por `make codes`).
- `docs/tech/arquitetura.md` — **updated**: `loxia/scaffold.py` e `new`/`init` na linha
  do CLI.
- `docs/decisoes.md` — **updated**: linha do ADR-0106.
- `docs/adr/README.md` — **updated**: índice com o ADR-0106.

<!-- triaged: 9ad600f -->

## 2026-11-17 — fuzzing e orçamento de monomorfização (M8)

- `docs/spec/garantias.md` — **updated**: seção do orçamento de monomorfização (256/256/8/1024,
  `E4003`, exit 65, sem artefato parcial e sem afetar o tree-walk).
- `docs/spec/erros.md` — **updated**: `E4003` (gerado por `make codes`).
- `docs/adr/README.md` — **updated**: ADR-0063 passa a “accepted (implemented)”.
- `docs/adr/0063-orcamento-monomorfizacao.md` — **updated**: status/implementação e a seção de
  medição do M8 (corpus e sintético).
- `bench/README.md` — **updated**: números do `make monomorph`.

<!-- triaged: fb3e95d -->




## 2026-11-18 — LSP: completion herdada, signature e inlay hints

Intervalo: `b818f65` (fatia LSP). A única fonte de spec tocada é
`loxia_core/semantics/checker.py`, e a mudança é só a visibilidade do helper
`_element_type` → `element_type` (consumido pelo `SymbolIndex` para inlay hints); nenhum
diagnóstico, tipo ou semântica de execução mudou.

- `docs/spec/erros.md` — **no-change**: nenhum código/mensagem/fase de diagnóstico mudou.
- `docs/spec/garantias.md` — **no-change**: I1–I4, corpus e backend intactos; LSP é tooling.
- `docs/spec/semantica.md` — **no-change**: `element_type` já era a regra do `for-in`;
  apenas virou método público para o LSP reutilizar.

<!-- triaged: b818f65 -->

## 2026-11-18 — LSP: rename cross-file semântico

Intervalo: `5108074`. `ClassTy` ganhou um `token` opcional de parser (`compare=False`) para
o rename atualizar anotações de tipo; é metadado de posição, não uma regra nova.

- `docs/spec/sintaxe.md` — **no-change**: a gramática e a precedência não mudaram; o token
  extra é interno ao parser.
- `docs/spec/erros.md` — **no-change**: nenhum código, mensagem ou fase de diagnóstico
  mudou; igualdade/hash de tipos continuam iguais.

<!-- triaged: 5108074 -->

## 2026-11-18 — cliente VS Code em repo próprio (ADR-0109)

Intervalo: commits deste PR. Não há marcador `triaged:` global: as três páginas
pré-existentes continuam abertas (ver a última linha) e seriam silenciadas por ele.

- `editors/README.md` — **updated**: caminhos de `editors/grammar/`, contrato de asset de
  release, sync do repo novo e remoção da seção de instalação do cliente.
- `docs/adr/0090-lsp-escopo-e-hospedagem.md` — **updated**: o cliente aponta para
  `loxia-lang/loxia-vscode` (ADR-0109); o servidor continua no main.
- `docs/adr/0109-editor-repo-e-assets.md` — **new**: split, asset de grammar, pin,
  distribuição, settings/run e o que sai do main.
- `docs/decisoes.md`, `docs/roadmap.md`, `README.md`, `CHANGELOG.md`, `AGENTS.md` —
  **updated**: resumo da decisão, status M9, link do editor, entrada de changelog e mapa
  de arquitetura.
- `docs/spec/*.md` — **no-change**: a linguagem, I1–I4 e os diagnósticos não mudaram; o
  trabalho é de empacotamento/editor. `docs/spec/erros.md`, `docs/spec/semantica.md` e
  `docs/stdlib/sets.md` já estavam defasados antes deste PR (as fontes mudaram em #39/#40)
  e não foram tocados aqui; ficam para a triagem de quem mexer naquelas fontes, sem
  marcador `triaged:` que os silencie.

## 2026-11-19 — servidor MCP e perfil `--sandbox` (ADR-0112)

Intervalo: `1982773`. O CLI ganhou `loxia mcp`/`loxia-mcp`, tools MCP sobre o contrato
existente e o perfil `--sandbox` no `run`; a spec e a stdlib não mudaram.

- `docs/spec/garantias.md` — **no-change**: I1–I4, corpus, orçamentos e backend intactos;
  a candidata é pré-existente de #39/#40.
- `docs/spec/semantica.md` — **no-change**: `--sandbox` é um perfil de capacidade do host
  (opt-in, nega fs/process); a semântica default da linguagem e os exemplos continuam
  iguais. A candidata também é pré-existente de #39/#40.
- `docs/stdlib/sets.md` — **no-change**: `std/sets.lx` e `loxia/docgen.py` não foram
  tocados; a candidata é pré-existente de #39/#40.
- `docs/decisoes.md`, `docs/roadmap.md`, `docs/tech/arquitetura.md`, `docs/README.md`,
  `README.md`, `CHANGELOG.md` — **updated**: status MCP, decisão, arquitetura e uso.
- `docs/tech/mcp.md`, `docs/adr/0112-mcp-servidor-stdio.md` — **new**: protocolo,
  ferramentas, sandbox e limites.
- `docs/spec/erros.md` — **no-change**: nenhum código, mensagem ou fase de diagnóstico
  mudou; o sandbox reusa `R1000`.

<!-- triaged: 1982773 -->

## 2026-11-19 — protocolo stdio: `std.jsonrpc`, `std.framing` e `std.documents` (ADR-0113)

Intervalo: `23bd1d3`..working tree. A stdlib ganhou os três módulos de protocolo, o
`std.json.parseResult`/`JsonResult` e a correção do lowering de `Result[Nil, E]`; o
harness de transcrição usa stdin binário real e os casos entram no diferencial.

- `docs/stdlib/jsonrpc.md`, `docs/stdlib/framing.md`, `docs/stdlib/documents.md` — **new**:
  API e contrato de cada módulo, gerados dos doc comments.
- `docs/stdlib/json.md` — **updated**: enum `JsonResult`, `parseResult` e os helpers
  `isOk`/`value`/`error`.
- `docs/stdlib/index.md`, `docs/decisoes.md`, `docs/roadmap.md`, `docs/spec/garantias.md`
  — **updated**: catálogo de módulos, decisão, status e bloco de níveis gerado.
- `docs/spec/erros.md`, `docs/spec/semantica.md`, `docs/stdlib/builtins.md` — **no-change**:
  candidatas pré-existentes de #39/#40; nenhum código de diagnóstico, regra semântica da
  linguagem ou builtin mudou neste trabalho.

<!-- triaged: 23bd1d3 -->

## 2026-11-19 — LSP: navegação, buffers e hierarquia (ADR-0114, issue #46)

Intervalo: `6300032`..`b4d33a3`. O servidor ganhou references/highlight, typeDefinition/
implementation, type hierarchy, tags `Unnecessary`, fix-all, AST recuperada para tooling,
overlays de buffer não salvo e `willRenameFiles`; o CLI, o backend e a semântica da
linguagem não mudaram.

- `docs/spec/semantica.md` — **no-change**: o overlay de módulos é caminho de tooling (o
  loader só o consulta quando o LSP passa `module_overrides`); `run`/`check` continuam
  lendo o disco e a AST recuperada não entra no caminho normativo.
- `docs/spec/erros.md` — **no-change**: nenhum código, mensagem, severidade ou exit code
  mudou; W1001/W1002 ganharam `tags` apenas no payload LSP (apresentação).
- `docs/adr/0114-ast-recuperada-para-tooling.md` — **new**: contrato da AST recuperada.
- `docs/adr/0090-lsp-escopo-e-hospedagem.md`, `docs/adr/README.md`, `docs/decisoes.md`,
  `docs/roadmap.md`, `docs/tech/arquitetura.md`, `CHANGELOG.md` — **updated**: fases,
  índice, decisão, status, arquitetura e release notes.

<!-- triaged: b4d33a3 -->

## 2026-11-19 — corpus e benchmarks públicos: artefatos adiados (ADR-0115/0116, issues #10/#13)

Intervalo: `20630d5`..working tree. A #10 e a #13 foram fechadas como *not planned*; a
extração do corpus `lox-core` e a publicação da suíte de benchmarks saíram de **Next** para
**Later**; nenhum código, semântica ou garantia mudou.

- `docs/adr/0115-corpus-de-conformidade-adiado.md`,
  `docs/adr/0116-benchmarks-publicos-adiados.md` — **new**: decisão, gatilho, custos e
  alternativas de cada artefato.
- `docs/roadmap.md` — **updated**: #10 e #13 saem de Next e entram em Later com os gatilhos.
- `docs/decisoes.md` — **updated**: linhas do corpus de conformidade e dos benchmarks
  públicos em Processo e escopo.
- `docs/adr/README.md`, `docs/adr/0107-adiados-e-nao-objetivos.md` — **updated**: índice,
  regra de adiados e referências cruzadas para os ADRs próprios.
- `docs/spec/` — **no-change**: I1–I4, corpus declarado, orçamentos, semântica e a seção
  "Speed" intactos; são artefatos de release, não comportamento observável.

<!-- triaged: 20630d5 -->

## 2026-11-19 — AST manual e cobertura de visitantes (ADR-0117, issue #15)

Intervalo: `0159177`..working tree. O `AstPrinter` passou a herdar os protocols de
`Visitor`, `Variable` voltou para a hierarquia `Expr` e um teste trava a hierarquia; o
gerador de schema fica adiado com gatilho.

- `loxia_core/frontend/ast_printer.py`, `loxia_core/frontend/expr.py` — **updated**:
  `AstPrinter` herda `Visitor[str]`; `Variable(Expr)`.
- `tests/test_ast_hierarchy.py` — **new**: nós herdam `Expr`/`Stmt` e o printer herda os
  protocols.
- `docs/adr/0117-ast-manual-e-cobertura-de-visitantes.md` — **new**: decisão e gatilho.
- `docs/roadmap.md`, `docs/decisoes.md`, `docs/adr/README.md`,
  `docs/adr/0107-adiados-e-nao-objetivos.md` — **updated**: decisão, índice e referências.
- `docs/spec/` — **no-change**: nenhuma semântica, diagnóstico ou garantia mudou; é
  tipagem/guard de tooling.

<!-- triaged: 0159177 -->

## 2026-11-20 — runner de testes, cobertura Python e frescor

Intervalo: `0159177`..`29b56bf` (#60/#61 e a medição de cobertura). O runner ganhou
protocolo v2, `e.site`, JUnit/JSONL e paralelismo; a suíte local ganhou cobertura Python.

- `docs/spec/sintaxe.md` — **no-change**: o parser, os tokens e a gramática não mudaram;
  `ast_printer.py` só passou a herdar os protocols de visitante.
- `docs/stdlib/index.md` — **no-change**: o catálogo de módulos não mudou; `std.test`
  ganhou detalhes na página gerada `docs/stdlib/test.md`.
- `docs/tech/docs-index.md` — **updated**: o teste de âncoras agora ignora `site/dist`
  defasado; o texto passou a dizer "quando atualizado" e como rebuildar.
- `docs/tech/mcp.md` — **no-change**: o MCP não expõe as flags novas de `loxia test` nem
  `e.site`; tools e superfície continuam iguais.
- `docs/tech/python-coverage.md` — **new**: como rodar `make coverage`, o que é medido e
  por que ainda não há gate.

<!-- triaged: 29b56bf -->

## 2026-11-20 — cache nativo e CI de coverage

Intervalo: `1a783d7`..`6a370e5`. `loxia test --native` ganhou cache de binário e a
cobertura passou para o job Unit 3.13.

- `docs/spec/erros.md` — **no-change**: `interpreter.py` passou a carregar `e.site`, mas
  nenhuma mensagem, código ou categoria de diagnóstico mudou.
- `docs/tech/mcp.md` — **no-change**: `--no-cache` é uma flag do subcomando `test`; as
  tools e a superfície MCP continuam iguais.
- `docs/tech/test-report.md` — **updated**: seção curta sobre o cache de `--native` e
  `--no-cache`, deixando explícito que o relatório não muda.

<!-- triaged: 6a370e5 -->

## 2026-11-20 — seleção por mudança e shard

Intervalo: `9aa8929`..`bcc00db`. `loxia test` ganhou `--changed` e `--shard`.

- `docs/spec/erros.md` — **no-change**: `cli_args.py` ganhou duas flags de seleção; não há
  mensagem, código ou categoria de diagnóstico nova.
- `docs/tech/mcp.md` — **no-change**: as flags são do subcomando `test`; a superfície MCP
  não mudou.

<!-- triaged: bcc00db -->

## 2026-11-20 — retriagem após rebase da seleção

Intervalo: `0c85580`..`a7d0458`. O rebase sobre `dev` mudou os SHAs; as duas páginas
continuam sem mudança de conteúdo.

- `docs/spec/erros.md` — **no-change**: `cli_args.py` só ganhou `--changed`/`--shard`;
  nenhuma mensagem ou código de diagnóstico mudou.
- `docs/tech/mcp.md` — **no-change**: as flags são do subcomando `test`, não do MCP.

<!-- triaged: a7d0458 -->

## 2026-11-20 — CI portátil macOS/Windows

Intervalo: `1d63a8b`..`1d63a8b` (base `dev`; o job novo é documentação/CI).

- `docs/spec/erros.md` — **no-change**: `--changed`/`--shard` não criaram diagnóstico novo.
- `docs/tech/mcp.md` — **no-change**: as flags continuam restritas ao subcomando `test`.

<!-- triaged: 1d63a8b -->

## 2026-11-20 — piloto de `std.contracts`

Intervalo: `1d63a8b`..`809deb7`. Contratos em `std.numeric`/`std.paths` e caso de
property `std_contracts_pilot.lx`.

- `docs/spec/erros.md` — **no-change**: nenhuma mensagem ou código de diagnóstico novo;
  o bloco de contagem foi regenerado pelo `docs-sync`.
- `docs/spec/garantias.md` — **updated**: contagem de casos/níveis inclui o novo caso t2.
- `docs/spec/semantica.md` — **no-change**: pós-condições internas de stdlib não mudam a
  semântica da linguagem.
- `docs/stdlib/framing.md` — **no-change**: a página gerada não mudou; o arquivo foi
  reescrito pelo `make stdlib-docs`.
- `docs/stdlib/index.md` — **no-change**: catálogo de módulos igual; a entrada de feature
  de contratos vive em `docs/tech/test-coverage.md`.
- `docs/tech/mcp.md` — **no-change**: nenhuma mudança de CLI/MCP.
- `docs/tech/test-coverage.md` — **updated**: nova feature `contracts` e golden do piloto.
- `docs/tech/test-report.md` — **no-change**: runner/relatório não mudaram.

<!-- triaged: 809deb7 -->

## 2026-11-20 — segunda onda de `std.contracts`

Intervalo: `809deb7`..`d0e3539`. Contratos em `std.convert`/`std.lists`.

- `docs/decisoes.md` — **no-change**: a decisão “contratos como biblioteca” não mudou; a
  adoção piloto é registrada no ADR-0108/roadmap.
- `docs/spec/semantica.md` — **no-change**: pós-condições internas de stdlib não alteram a
  semântica da linguagem.
- `docs/stdlib/convert.md` — **no-change**: comentários `///` e API não mudaram; o contrato
  é interno.
- `docs/stdlib/index.md` — **no-change**: catálogo de módulos igual.
- `docs/stdlib/lists.md` — **no-change**: API/documentação de `sort` não mudaram; `_sort`
  é detalhe interno.

<!-- triaged: d0e3539 -->

## 2026-11-20 — contratos dentro do orçamento de performance

Intervalo: `61d308e`..`577e321`. O benchmark removeu as pós-condições caras.

- `docs/decisoes.md` — **no-change**: contratos continuam biblioteca; o benchmark não muda
  a decisão.
- `docs/spec/semantica.md` — **no-change**: nenhuma semântica da linguagem mudou.
- `docs/stdlib/convert.md` — **no-change**: API/comentários `///` iguais; `base64Encode`
  só perdeu a checagem interna de alfabeto.
- `docs/stdlib/index.md` — **no-change**: catálogo de módulos igual.
- `docs/stdlib/lists.md` — **no-change**: `sort` voltou à implementação sem contrato; API
  documentada igual.
- `docs/stdlib/numeric.md` — **no-change**: `gcd`/`powMod` voltaram à implementação sem
  contrato; API documentada igual.
- `docs/stdlib/paths.md` — **no-change**: `normalize` mantém só a checagem O(1) de
  absolute; API documentada igual.

<!-- triaged: 577e321 -->

## 2026-11-20 — empacotamento MCP 1.2.0

Intervalo: `38cfb05`..`228252e`. `server.json`, README e versão 1.2.0.

- `docs/decisoes.md` — **no-change**: a decisão de publicar o MCP não é uma decisão de
  arquitetura; o ADR-0112 continua sendo a fonte.
- `docs/spec/semantica.md` — **no-change**: a linguagem não mudou.
- `docs/stdlib/convert.md` — **no-change**: página gerada; sem mudança de API.
- `docs/stdlib/index.md` — **no-change**: catálogo igual.
- `docs/stdlib/paths.md` — **no-change**: página gerada; sem mudança de API.
- `docs/tech/python-coverage.md` — **no-change**: os números de cobertura e o comando não
  mudaram; só a versão do projeto subiu.

<!-- triaged: 228252e -->

## 2026-11-21 — achados da auditoria estrutural

Intervalo: `8158aaa`..`4d76a45`. Correções de contrato e documentação, sem mudança de
comportamento observável da linguagem.

- `docs/spec/garantias.md` — **updated**: limite de recursão do tree-walk 200.000 → 500.000.
- `docs/spec/erros.md` — **no-change**: `INT_MAX` e o limite de handles mudaram de lugar,
  mas as mensagens e os códigos de erro são os mesmos.
- `docs/spec/lexico.md` — **no-change**: scanner e tokens intocados.
- `docs/spec/semantica.md` — **no-change**: nenhuma regra de linguagem mudou; só helpers
  mortos foram removidos.
- `docs/decisoes.md` — **no-change**: nenhuma decisão nova; o ADR-0123 só teve o total
  corrigido (33 → 40).
- `docs/tech/mcp.md` — **no-change**: nada de MCP mudou.
- `docs/tech/python-coverage.md` — **no-change**: comando e números de cobertura iguais; a
  suíte só ganhou um caso de handles.

<!-- triaged: 4d76a45 -->

## 2026-11-21 — oráculo do front-end

Intervalo: `4d76a45`..`cdf6c58`. AST JSON, spans e snapshot do corpus; sem mudança de
sintaxe ou semântica da linguagem.

- `docs/decisoes.md` — **updated**: linha do ADR-0129 (oráculo do front-end).
- `docs/spec/erros.md` — **no-change**: diagnóstico, códigos e formato não mudaram.
- `docs/spec/semantica.md` — **no-change**: os nós ganharam tokens de fonte para spans; nenhuma
  regra de execução, tipo ou escopo mudou.
- `docs/spec/sintaxe.md` — **no-change**: gramática e forma canônica intocadas.
- `docs/tech/mcp.md` — **no-change**: nada de MCP mudou; o JSON é consumidor futuro.
- `docs/tech/python-coverage.md` — **no-change**: o comando e os pisos de cobertura não mudaram;
  a suíte ganhou testes do oráculo.
- `docs/tech/test-report.md` — **no-change**: protocolo e formato do runner de testes intocados.

<!-- triaged: cdf6c58 -->

## 2026-11-22 — P1–P3 do oráculo

Intervalo: `61f9a7b`..`eb55f80`. Corpus, checker, self-host, scaffold `--lib` e baseline de
front-end; sem mudança de sintaxe ou semântica da linguagem.

- `docs/decisoes.md` — **no-change**: o ADR-0129 já resume a decisão; os ADRs 0087/0124
  receberam notas de atualização, não decisões novas.
- `docs/spec/erros.md` — **no-change**: bloco gerado; códigos e mensagens não mudaram.
- `docs/spec/sintaxe.md` — **no-change**: gramática e forma canônica intocadas.
- `docs/tech/mcp.md` — **no-change**: nada de MCP mudou.
- `docs/tech/python-coverage.md` — **no-change**: o piso do checker subiu de 81 para 83, mas a
  página publica a política e o comando, não os pisos por arquivo.
- `docs/tech/test-report.md` — **no-change**: o protocolo do runner não mudou; a suíte ganhou
  testes de corpus/checker/scaffold.

<!-- triaged: eb55f80 -->

## 2026-11-26 — cache do workspace do LSP (#195)

Intervalo: `eb55f80`..`82c83b6` (parcial). Só a página afetada por este PR foi triada; as 32
candidatas anteriores a este trabalho continuam pendentes e **sem marcador** — fechar o
intervalo agora silenciaria páginas que não foram lidas.

- `docs/decisoes.md` — **no-change**: a linha do ADR-0151 continua verdadeira; o commit
  `82c83b6` só ajustou o ADR-0151 (lock no fingerprint, 512 módulos) e o engine. O backlog
  de stdlib/spec/tech é anterior ao PR e precisa de uma triagem própria.

## 2026-11-26 — precisão de escrita do checker (#216)

Intervalo: `5c7aa63`. Só as páginas que este PR tocou/regenerou foram triadas; o backlog de
stdlib/spec/tech anterior a este trabalho continua pendente e **sem marcador** — fechar o
intervalo agora silenciaria páginas que não foram lidas.

- `docs/spec/semantica.md` — **updated**: a escrita derruba o mesmo slot (inclusive por
  outra raiz), um sub-caminho contíguo e uma raiz que é objeto do caminho escrito, preserva o
  refino de tipo do pai e caminhos com outro campo no fim;
  `this.campo` estreita; o diagnóstico de refino derrubado cita quem o derrubou.
- `docs/spec/garantias.md` — **updated** (bloco gerado): dois casos L6 a mais no corpus.
- `docs/decisoes.md` — **updated**: a linha de soundness de fluxo descreve a precisão de
  escrita entregue e mantém no ADR-0107 o gatilho do alias de chamadas. A correção de
  soundness posterior (`d1b6db0`) completou o predicado sem mudar a linha, então o veredicto
  do intervalo é um só.
- `docs/tech/test-coverage.md` — **updated** (gerado): contagem de testes.
- `docs/spec/erros.md` — **no-change**: códigos e mensagens não mudaram; a nota de
  proveniência é texto do diagnóstico, não um código novo.
- `docs/adr/0107`/`0141` — emenda de decisão; ADRs não participam do relatório de frescor.
  `docs/spec/erros.md`, `docs/spec/lexico.md`, `docs/stdlib/*` e `docs/tech/*` continuam o
  backlog anterior a este PR, sem marcador.

## 2026-11-27 — release 1.3.0

Intervalo: `c125003`..`3082dfa`. Só bump de versão e documentação de release; nenhuma regra
de linguagem, CLI ou stdlib mudou. As 32 candidatas anteriores continuam pendentes e **sem
marcador** — fechar o intervalo agora silenciaria páginas que não foram lidas.

- `README.md` — **updated**: release atual 1.3.0, tabela de empacotamento e exemplo de
  `--version`.
- `docs/roadmap.md` — **updated**: "Onde estamos" em 2026-11-27, 1.3.0 como release atual e o
  estado de LSP/MCP.
- `docs/i18n/en/changelog.md` — **updated**: seção 1.3.0 da página do site.
- `docs/tech/docs-index.md` — **updated**: exemplo de `loxia_version` 1.3.0.
- `docs/spec/garantias.md`, `docs/spec/erros.md` e `docs/stdlib/*` — **no-change** (gerado):
  `make docs-sync` reescreveu os blocos sem diff; o bump não altera comportamento.

## 2026-11-27 — triagem do backlog de frescor

Intervalo: `e083e73`. Fechei as 32 candidatas acumuladas desde a 1.2.0. O bump da 1.3.0 não
mudou comportamento; as páginas geradas foram regravadas e comparadas byte a byte, e as
manuais foram lidas contra o diff das fontes.

- `docs/spec/lexico.md` — **updated**: o bloco de keywords listava 30 das 34 do scanner —
  faltavam `break`, `continue`, `import` e `from` — e agora bate com `KEYWORDS`; a prosa
  registra quando `break`/`continue` viraram reservadas (ADR-0139) e que `import`/`from`
  são keywords de módulo (ADR-0073). `tests/test_docs_consistency.py` ganhou
  `test_bloco_de_keywords_do_lexico_bate_com_o_scanner` para o bloco não voltar a divergir.
- `docs/decisoes.md` — **updated**: a linha do ADR-0133 ganhou a quinta emenda (#239/#254):
  goldens com `# requires: rust` rodam em subprocesso porque a tabela de handles do regex
  nativo não pode ser herdada, mantendo `LOX_GOLDEN_SUBPROCESS=1` como escape.
- `docs/spec/erros.md` — **no-change** (gerado): `make docs-sync` regravou o catálogo de
  códigos sem diff; os quatro commits no intervalo (checker/LSP/objetos de classe) não
  criaram código novo.
- `docs/stdlib/asserts.md` — **no-change** (gerado): `make docs-sync` sem diff.
- `docs/stdlib/builtins.md` — **no-change** (gerado): `make docs-sync` sem diff; o motor
  `regex` já estava documentado na página.
- `docs/stdlib/bytes.md` — **no-change** (gerado): `make docs-sync` sem diff.
- `docs/stdlib/collections.md` — **no-change** (gerado): `make docs-sync` sem diff.
- `docs/stdlib/contracts.md` — **no-change** (gerado): `make docs-sync` sem diff.
- `docs/stdlib/convert.md` — **no-change** (gerado): `make docs-sync` sem diff.
- `docs/stdlib/csv.md` — **no-change** (gerado): `make docs-sync` sem diff.
- `docs/stdlib/documents.md` — **no-change** (gerado): `make docs-sync` sem diff.
- `docs/stdlib/framing.md` — **no-change** (gerado): `make docs-sync` sem diff.
- `docs/stdlib/fs.md` — **no-change** (gerado): `make docs-sync` sem diff.
- `docs/stdlib/hash.md` — **no-change** (gerado): `make docs-sync` sem diff.
- `docs/stdlib/index.md` — **no-change** (gerado): `make docs-sync` sem diff.
- `docs/stdlib/json.md` — **no-change** (gerado): `make docs-sync` sem diff.
- `docs/stdlib/lists.md` — **no-change** (gerado): `make docs-sync` sem diff.
- `docs/stdlib/log.md` — **no-change** (gerado): `make docs-sync` sem diff.
- `docs/stdlib/maps.md` — **no-change** (gerado): `make docs-sync` sem diff.
- `docs/stdlib/paths.md` — **no-change** (gerado): `make docs-sync` sem diff.
- `docs/stdlib/proc.md` — **no-change** (gerado): `make docs-sync` sem diff.
- `docs/stdlib/property.md` — **no-change** (gerado): `make docs-sync` sem diff.
- `docs/stdlib/rand.md` — **no-change** (gerado): `make docs-sync` sem diff.
- `docs/stdlib/regex.md` — **no-change** (gerado): `make docs-sync` sem diff.
- `docs/stdlib/results.md` — **no-change** (gerado): `make docs-sync` sem diff.
- `docs/stdlib/sets.md` — **no-change** (gerado): `make docs-sync` sem diff.
- `docs/stdlib/strings.md` — **no-change** (gerado): `make docs-sync` sem diff.
- `docs/stdlib/timex.md` — **no-change** (gerado): `make docs-sync` sem diff.
- `docs/stdlib/utf8.md` — **no-change** (gerado): `make docs-sync` sem diff.
- `docs/tech/mcp.md` — **no-change**: entre as fontes só `server.json` mudou (versão 1.3.0);
  a página não cita número de versão e o contrato das tools (`loxia_run` devolve os bytes
  exatos do CLI) não mudou. `loxia/mcp.py`, `cli_args`, `cli_commands` e `formatter/edits`
  estão intactos desde o commit da página.
- `docs/tech/python-coverage.md` — **no-change**: os commits do intervalo mexeram nos alvos
  de teste (`pytest -n auto`, backend em xdist/in-process) e no CI, não nos comandos de
  cobertura, pisos ou `COVERAGE_JOBS` (4) que a página documenta.
- `docs/tech/test-report.md` — **no-change**: `std.test.Expectation` passou a guardar `Any`,
  mas o envelope `start`/`result`/`discover`/`end`, o schema v1 e o `--capture` não mudaram;
  `tests/test_test_runner.py` só ganhou `git_env()` no helper.

## 2026-11-27 — F0: `run` AOT, cache e `--interpret` (#244, ADR-0152)

Intervalo: o commit desta entrega (as fontes são as do F0; o marcador anterior segue no fim).

- `docs/spec/erros.md` — **updated**: o `run` compila com o check estrito, `--interpret`
  mantém o gradual, as flags de tooling caem no tree-walk e a toolchain ausente é `E4004`;
  a tabela de códigos foi regenerada (`make codes`, `E4004`).
- `docs/spec/garantias.md` — **updated**: I1 declara o `--interpret` como oráculo normativo e
  o AOT como subconjunto declarado; native-only roda no `run` (recusa é `--interpret`/REPL);
  princípio 4 separa o check estrito do AOT do gradual do interpretador; novas exclusões
  (flags de interpretador, toolchain mínima).
- `docs/tech/arquitetura.md` — **updated**: pipeline com `run`/`--interpret` e a linha do
  `loxia/native_cache.py`.
- `docs/roadmap.md` — **updated**: F0 entregue; o corte da 2.0 herda a mudança do `run` padrão.
- `docs/plano-de-motores.md` — **updated**: bloco "Medição F0" (cold/warm P50/P95) e status
  do issue macro.
- `docs/adr/0152-run-aot-aceitacao-flags-e-cache.md`, `docs/adr/README.md`,
  `docs/decisoes.md` — **novo/updated**: a decisão de aceitação, flags e cache.
- `README.md` — **updated**: `run` compila (flags novas), comando `loxia cache` e o diagrama
  do pipeline.
- `AGENTS.md` e `tests/AGENTS.md` — **updated**: `run` compila; golden/oráculo usam
  `--interpret`.
- `docs/tech/mcp.md` — **no-change**: `cli_args`/`cli_commands` mudaram (flags do `run`,
  `loxia cache`), mas as tools do MCP não expõem essas flags; `loxia_run` continua
  `--stdin --json --sandbox`, que cai no interpretador. Contrato das tools intacto.
- `docs/tech/python-coverage.md` — **no-change**: o CI mudou só no passo de dogfood do PR
  title (`--interpret`), não nos comandos/pisos de cobertura que a página documenta.
- `docs/tech/test-report.md` — **no-change**: `loxia test` sem `--native` passou a invocar o
  oráculo com `--interpret`; o envelope `start`/`result`/`discover`/`end` e o schema v1 não
  mudaram.
- `docs/decisoes.md` — **updated**: a linha do ADR-0152 ganhou o resultado do converge (warnings,
  `$CC`/`CPATH` na chave, hit sem toolchain e Ctrl-C 130).
- `docs/spec/garantias.md` — **no-change** (3ª passada): a promessa do I1 não mudou; a supressão de
  warnings no `run` é o que a **mantém** (mesmo stderr nos dois motores) e está documentada em
  `docs/spec/erros.md`.
- `docs/spec/garantias.md` — **no-change** (2ª passada): os commits de correção do CI
  mexeram em `lower_model.py`/`driver.py` (o `E4004` deixou de carregar o prefixo "internal
  lowering error"), mas a promessa da página — recusa acionável sem degradação silenciosa —
  continua a mesma e a mensagem só ficou correta.

## 2026-11-27 — control IR (#245, pré-merge)

Intervalo: `f23f409..HEAD` (pilha da #245; o marcador abaixo é o tip de `dev`, não um
commit que o squash descarta).

- `docs/decisoes.md` — **updated**: ganhou a linha do ADR-0153 (IR de controle, C1-C7,
  cleanup e ciclo de vida); a página e o ADR entram no mesmo squash, então o frescor fecha
  no merge.
- `docs/tech/mcp.md` — **no-change**: o #262 mudou o `run` para AOT por padrão, mas as
  tools MCP continuam chamando `run --stdin --json --sandbox`, que implicam `--interpret`
  ([ADR-0152](adr/0152-run-aot-aceitacao-flags-e-cache.md)); o contrato das tools não mudou.
- `docs/tech/python-coverage.md` — **no-change**: o #262 só trocou o dogfood do PR title
  para `--interpret` no CI; comandos, pisos e alvos de cobertura continuam os mesmos.
- `docs/tech/test-report.md` — **no-change**: o #262 alterou `test_runner.py` para escolher
  o motor interpretado, mas o envelope, o `schema_version` 1 e a seleção não mudaram.

<!-- triaged: f23f409 -->

## 2026-11-27 — THIR: modelo e produtor (#270, F2, pré-merge)

Intervalo: `203c8db..HEAD` (pilha da F2; o marcador abaixo é o tip de `dev`, não um
commit que o squash descarta).

- `docs/tech/thir.md` — **nova**: modelo, binding/captura sem `depth`, o que a v1 não
  carrega, desugaring adiado e determinismo; `tests/test_thir_docs.py` policia a tabela
  de nós.
- `docs/tech/arquitetura.md` — **updated**: o pacote `loxia_core/thir/` e o `thir_build`
  entram no mapa de módulos.
- `docs/decisoes.md` — **updated**: linhas do ADR-0154 (fronteira do THIR) e do ADR-0155
  (troca de coletor).
- `docs/spec/garantias.md` — **no-change**: nenhum caso do corpus foi promovido e o
  produtor do THIR ainda não está no caminho de build; o comportamento observável e as
  promessas I1–I4 são os mesmos.

<!-- triaged: 203c8db -->

## 2026-11-27 — THIR: serialização, schema e snapshot (#270, F2 fatia 2)

Intervalo: `4bdda9d..HEAD` (pilha da F2; o marcador abaixo é o tip de `dev`).

- `docs/tech/thir.md` — **updated**: ganhou a seção de serialização (formato JSON v1, `Ty`
  estruturado, versão, determinismo, caminho de exibição) e o snapshot (manifesto de hash e
  `build --emit=thir` como leitura sob demanda).
- `docs/tech/arquitetura.md` — **updated**: o pipeline mostra o ramo `THIR → JSON v1`.
- `docs/spec/semantica.md` e `docs/spec/garantias.md` — **no-change**: nenhuma semântica
  observável mudou; `--emit=thir` é superfície de build/debug, não promessa de execução.
- `docs/spec/erros.md` — **no-change**: o novo ramo do `engine` só usa o diagnóstico de
  backend que já existia (`E4002`); códigos, formato e canais continuam iguais.
- `docs/tech/mcp.md` — **no-change**: as tools chamam `run --stdin --json --sandbox`, que
  implicam `--interpret`; `--emit=thir` é só do `build` e não entra no MCP.
- `docs/tech/python-coverage.md` — **no-change**: o piso e os alvos do dogfood não mudaram;
  o ramo novo do `engine` está coberto pelos testes de `--emit=thir`.
- `docs/tech/test-report.md` — **no-change**: envelope, `schema_version` e seleção do
  runner continuam os mesmos.

<!-- triaged: 203c8db -->

## 2026-11-27 — gate do `.ll` para a migração THIR (#270, F2 fatia 3)

Intervalo: `3c3413d..HEAD` (pilha da F2; o marcador abaixo é o tip de `dev`).

O commit só acrescenta um teste/tool de regressão (`tests/ll/manifest.json`,
`tools/lowering_snapshot.py`) e um alvo de Makefile: nenhuma página descreve esse gate
ainda, e nenhuma promessa mudou.

- `docs/spec/semantica.md`, `docs/spec/erros.md` — **no-change**: sem mudança de
  comportamento; o gate só compara bytes do `.ll` já emitido.
- `docs/tech/thir.md` — **no-change**: o gate é da migração, não do formato; o
  `docs/tech/thir.md` já declara que a migração tem gate byte a byte.
- `docs/tech/mcp.md`, `docs/tech/python-coverage.md`, `docs/tech/test-report.md` —
  **no-change**: sem impacto em MCP, nos pisos de cobertura ou no envelope do runner
  (o teste novo é `backend` e entra na suíte normal).

<!-- triaged: 203c8db -->

## 2026-11-27 — mapa da migração do lowering (#270, F2 fatia 3b)

Intervalo: `89e0ef2..HEAD` (pilha da F2; o marcador abaixo é o tip de `dev`).

O commit só documenta o mapa AST → THIR e a ordem dos commits do port; nenhuma promessa
muda. As páginas candidatas continuam com o veredicto da triagem anterior (o gate e o mapa
não alteram semântica, MCP, cobertura ou runner).

<!-- triaged: 203c8db -->


## 2026-11-28 — o lowering consome o THIR (F2 fatia 3)

Intervalo: `7561f36..4359fa3` (port do lowering para `TModule`).

- `docs/tech/thir.md` — **updated**: a seção da fatia 3 passou para o passado (o lowering
  consome o `TModule`), `op_span` entrou na tabela de campos e no mapa de nós, e o
  snapshot/schema do THIR mudaram de propósito.
- `docs/tech/arquitetura.md` — **updated**: o pacote `thir/` deixou de dizer que o lowering
  ainda caminha a AST; a decisão de captura/célula agora é do produtor, não de
  `captures.py`.
- `docs/spec/semantica.md` — **no-change**: nenhum comportamento observável mudou; o `.ll`
  é 269/269 byte a byte e o diferencial I1 está verde.
- `docs/spec/erros.md` — **no-change**: códigos, mensagens e canais iguais; `op_span` só
  preserva o site de erro que o lowering já usava (inclusive a coluna do `R1011`).
- `docs/spec/garantias.md` — **no-change**: gerado; níveis e promessas não mudaram.
- `docs/tech/control-ir.md` — **no-change**: a IR de controle é interna e não mudou; o
  lowering continua entrando por `ControlIR`/`ControlIRBuilder`.
- `docs/tech/mcp.md` — **no-change**: `--emit=thir` e o `build` não mudaram de superfície;
  o MCP continua em `--interpret`.
- `docs/tech/python-coverage.md` — **no-change**: pisos e alvos iguais; só a entrada de
  `captures.py` (arquivo removido) saiu do baseline do backend.
- `docs/tech/test-report.md` — **no-change**: envelope e seleção do runner continuam iguais.
- `docs/decisoes.md` — **no-change**: nenhuma decisão nova; o ADR-0154 já fixa a fronteira
  do THIR e o ADR-0046 já cobre células/capturas.

## 2026-11-28 — converge do port do lowering (fatia 3)

Intervalo: `4359fa3..HEAD` (o converge pegou 2 BLOQUEIA: DCO e o default de interface
com corpo vazio; mais R1–R3).

- `docs/tech/thir.md` — **updated**: `TFunction.abstract` na tabela de campos e no
  mapa AST→THIR; a paridade de capturas deixou de citar `analyze_captures` (apagado neste
  PR) e passou a citar o gate `.ll` + `tests/test_captures.py`; a métrica A9 virou
  tabela com comando e números medidos (46→0 leituras de side table, 21→0 arquivos
  importando `frontend.expr/stmt`), porque os números antigos (92/617/82) não tinham
  receita reproduzível; a linha de "resolução por `DeclId`" foi corrigida para o que o
  lowering faz (classe vem do `Ref.storage`, slot por nome dentro do escopo).
- `docs/tech/arquitetura.md` — **no-change**: o pacote `thir` e a fronteira já estavam
  descritos no commit do port; a mudança de `abstract` não altera a arquitetura.
- `docs/spec/garantias.md` — **no-change**: gerado; nenhum nível/promessa mudou.
- Demais páginas — **no-change**: nenhuma superfície pública, CLI, spec ou stdlib mudou.

## 2026-11-28 — converge do port: fechamento e cobertura

Intervalo: `eb0be6d..HEAD` (fechamento dos achados do re-check; o `lower_tuples` tinha
caído para 76% no ratchet de cobertura do CI).

- `docs/tech/thir.md` — **updated**: números do diff e do dispatch medidos no commit do
  port, com a receita de cada linha; a métrica A9 passou a apontar o commit do port
  (o range `..HEAD` inclui este próprio commit, então o número cresceria a cada rodada).
- `docs/spec/erros.md` — **no-change**: nenhum código de diagnóstico novo; `E3015` e
  `E4002` já estavam documentados e o comportamento deles não mudou.
- `docs/spec/semantica.md` — **no-change**: `abstract` já era semântica do interpretador
  (assinatura × default); o THIR passou a carregar a mesma decisão.
- `docs/spec/garantias.md` — **no-change**: gerado; níveis e promessas iguais.
- `docs/tech/control-ir.md` — **no-change**: a IR de controle é interna e não foi tocada.
- `docs/tech/python-coverage.md` — **no-change**: pisos iguais; `lower_tuples.py` subiu
  para 92% (piso 78%) removendo o caminho morto de tipagem por elemento.

<!-- triaged: f0cbbf3 -->
## 2026-11-28 — F2 concluída: fechamento da fase

Intervalo: `477160c..HEAD` (merge do port do lowering e fechamento da fase).

- `docs/roadmap.md` — **updated**: F1 e F2 saem de "Próximo" para "Agora" como entregues;
  F3 (#284) entra em "Próximo".
- `docs/plano-de-motores.md` — **updated**: linha da F2 marcada concluída e ligada à #270;
  linha da F3 ligada à #284; painel de fases atualizado.
- `docs/spec/garantias.md` — **no-change**: gerado; nenhum nível/promessa mudou.
- `docs/spec/semantica.md` — **no-change**: nenhuma semântica observável mudou.
- `docs/tech/control-ir.md` — **no-change**: a IR de controle não foi tocada.
- `docs/tech/python-coverage.md` — **no-change**: pisos iguais; `lower_tuples.py` subiu
  para 92% no commit anterior e o baseline não mudou.

<!-- triaged: ab9f4a3 -->
## 2026-11-28 — THIR v1: versão pinada e congelamento

Intervalo: `0272547..HEAD` (antes da F3, o contrato que o `loxvm` vai consumir).

- `docs/tech/thir.md` — **updated**: a seção de serialização passa a dizer que o schema
  pina `schema_version` como `const: 1` e que a v1 congelou no fechamento da F2; campo
  obrigatório novo a partir daqui é v2.

<!-- triaged: 0272547 -->

## 2026-11-28 — THIR eval: invocação, JSON sem cap e follow-up do pretty

Intervalo: `0272547..25dc002` (ADR-0157/0158, leitor iterativo e correção do `pretty`).

- `docs/decisoes.md` — **updated** em 7ec52f7: linhas executivas do THIR eval (#288) e do JSON
  sem cap (ADR-0158). Os commits seguintes ajustam verificação, contagem de corpus e números
  históricos nos ADRs, sem mudar a linha executiva.
- `docs/spec/semantica.md` — **updated** em 9e0222a: o texto normativo passou a dizer que o
  leitor não tem cap (pilha explícita, limitado pela memória) e que o escritor é limitado pela
  profundidade de chamadas. O caso de `pretty` profundo não muda a semântica.
- `docs/stdlib/index.md` / `docs/stdlib/json.md` — **updated** em 0b78018/9e0222a: geradas; o
  resumo e a página deixaram de anunciar o cap de 16 e documentam o limite do escritor. O
  follow-up não altera a saída para valores normais.
- `docs/tech/thir.md` — **updated** em 9e0222a: o motor passou a ser chamado “THIR eval”. Os
  snapshots do caso novo mudaram depois, mas a descrição do contrato continua verdadeira.

<!-- triaged: bedd44a -->

## 2026-11-28 — parênteses opcionais em `if`/`elif`/`while` (#291)

Intervalo: `6e3e395` (parser, formatter, corpus, snapshots e spec da #291).

- `docs/spec/semantica.md` — **no-change**: a semântica de `if`/`elif`/`while` não mudou; a
  grafia canônica e o agrupamento estão em `docs/spec/sintaxe.md`.
- `docs/stdlib/*.md` (31 páginas) — **no-change**: `make stdlib-docs` foi rodado e não produziu
  diff; o que mudou foi só a reformatação dos fontes em `std/`, sem API/doc comment novo.
- `docs/tech/test-report.md` — **no-change**: o formato do relatório de testes não mudou; a
  fonte foi apenas reformatada.
- `docs/tech/thir.md` — **no-change**: `Grouping` continua descartado no THIR; a mudança de
  sintaxe não adiciona nó.

<!-- triaged: 6e3e395 -->

## 2026-11-28 — correções do converge da #291

Intervalo: `c85a874` (hardline do corpo, grupo mantido com comentário, erro dirigido e lambda).

- `docs/tech/thir.md` — **no-change**: o THIR continua descartando `Grouping`; as correções
  foram no parser/formatter, sem nó novo.

<!-- triaged: c85a874 -->

## 2026-11-28 — re-check do converge da #291

Intervalo: `f7d8b2d` (diagnóstico dirigido para a chamada agrupada ambígua).

- `docs/decisoes.md` — **no-change**: a linha executiva já registra o corpo same-line
  ambíguo e o diagnóstico dirigido; o commit só amplia o shape coberto.

<!-- triaged: f7d8b2d -->

## 2026-11-28 — reparos de E3016 (#281)

Intervalo: `f9ddae9` (wiring seguro, geração do parâmetro/init e default).

- `docs/spec/erros.md` — **no-change** na triagem original (ver a correção do converge abaixo).
- `docs/spec/garantias.md` — **no-change**: as promessas e o corpus não mudaram; o gerador não
  foi tocado.
- `docs/spec/semantica.md` — **no-change**: a inicialização de campo continua a mesma; os
  reparos são de tooling.
- `docs/stdlib/*.md` (30 páginas) — **no-change**: `make stdlib-docs` rodou sem diff; a API da
  stdlib não mudou.

Converge do PR #301 (commits `074945f`, `97c9da1` e o triage final):

- `docs/spec/erros.md` — **updated** (`074945f`): o parágrafo de `fixes` agora lista o wiring
  `safe` do E3016 e os reparos gerados/default como `unsafe`; a triagem original acima estava
  errada.
- `docs/tech/fixes.md` — **updated** (`074945f`): o status e a tabela de `safe` listam o wiring
  do E3016.
- `docs/decisoes.md` — **updated** (`97c9da1`): a linha do ADR-0162 registra que os edits unsafe
  são por campo (não em lote), que o `loxia fix` aplica um safe por rodada e que o variádico
  não ganha o parâmetro.
- `docs/spec/garantias.md` — **no-change**: os reparos não mudam I1/I4 nem o corpus.
- `docs/spec/semantica.md` — **no-change**: a inicialização de campo continua a mesma; os
  reparos são de tooling.

Re-check do PR #301 (commit `795e906`):

- `docs/spec/erros.md`, `docs/spec/garantias.md`, `docs/spec/semantica.md` — **no-change**: o
  re-check só mudou o cap/contagem do fixer e removeu um ramo morto; a semântica e as promessas
  são as mesmas.
- `docs/tech/mcp.md`, `docs/tech/test-report.md`, `docs/tech/thir.md` — **no-change**: as opções
  de CLI/MCP e o contrato THIR não mudaram; o índice de docs foi regenerado.

<!-- triaged: 795e906 -->

## 2026-11-28 — frames por `DeclId` no lowering (#290)

Intervalo: o commit do refactor (backend: `_scopes`/`_captures`/`_globals` por `DeclId`;
`_lookup`/`_replace_binding` por `Ref.decl`; classes/genéricos/interface/exceções).

- `docs/spec/garantias.md` — **no-change**: o `.ll` do corpus é byte-idêntico; I1/I4 e o
  corpus não mudaram.
- `docs/spec/semantica.md` — **no-change**: a semântica observável não mudou; os frames são
  internos ao lowering.
- `docs/tech/mcp.md` — **no-change**: CLI/MCP sem mudança.
- `docs/tech/test-report.md` — **no-change**: a página não fixa a contagem; a suíte passou a
  3629.
- `docs/tech/thir.md` — **updated**: a seção de bindings explica os frames por
  `DeclId`/`SyntheticKey` e o `Ref.decl`; o `tests/test_thir_boundary.py` policia.

<!-- triaged: 79f454a -->

## 2026-11-28 — converge #302 (#290): frames por `DeclId` no lowering

Intervalo: 79f454a..HEAD (fixes do converge).

- `docs/spec/garantias.md` — **updated**: novo golden `local_class_shadow_block` (392 casos;
  o nível sobe 391→392).
- `docs/tech/test-coverage.md` — **updated**: a contagem gerada acompanha o caso novo.
- `docs/tech/thir.md` — **updated**: a redeclaração top-level de `val`/`var` reusa o `Decl` e
  o span acompanha o último sítio (o manifesto THIR muda nos dois casos).
- `docs/tech/control-ir.md` — **no-change**: o fix é no lowering/THIR; o control-IR e o `.ll`
  do corpus não mudam (só o caso novo entra no manifesto).
- `docs/tech/test-coverage.md` — **updated**: a contagem gerada acompanha o segundo caso novo
  (393 AST/fmt).

<!-- triaged: 4b6b897 -->

## 2026-11-28 — CI do #302: cobertura e snapshots

- `docs/tech/thir.md` — **no-change**: a página já diz que o slot é resolvido pelo
  `Decl`; o docstring de `Ref` no modelo alinhou com ela.
- `docs/tech/control-ir.md` — **no-change**: só mudou docstring/THIR e o caso de teste;
  o control-IR não muda.

<!-- triaged: 6660d61 -->

## 2026-11-28 — #290: pré-existentes do lowering (branch empilhada)

- `docs/tech/thir.md` — **updated**: função genérica não é valor e não vira captura; a
  chamada (mesmo local, dentro de closure) é monomorfizada pelo `Decl`.
- `docs/spec/semantica.md` — **no-change**: a semântica observável não muda; a classe
  genérica local continua gap só do backend (PENDING), não do interpretador.
- `docs/tech/control-ir.md` — **no-change**: o control-IR e os `.ll` do corpus não mudam
  (só o caso novo entra no manifesto).

<!-- triaged: c2b1d48 -->

## 2026-11-28 — #290: pré-existentes (genéricos) e gap de captura

- `docs/tech/thir.md` — **updated**: função genérica que captura variável externa é
  recusada com E4001 e vive em `PENDING`; a chamada sem captura é monomorfizada pelo `Decl`.
- `docs/spec/garantias.md` — **updated**: 3 `PENDING` (bytes_method_value, local_generic_class,
  generic_local_function_capture_outer).
- `docs/spec/semantica.md` — **no-change**: a semântica do interpretador não muda; o gap é
  só do backend.
- `docs/tech/control-ir.md` — **no-change**: control-IR e `.ll` existentes não mudam.


## 2026-11-28 — converge #303: monomorfização por decl

- `docs/spec/garantias.md` — **updated**: 275 LEVELS; t7 ganha o shadowing de
  genéricas locais.
- `docs/tech/test-coverage.md` — **updated**: a contagem gerada acompanha o caso.
- `docs/tech/thir.md` — **updated**: refs de função genérica (inclusive local) usam
  `Storage.GLOBAL` como exceção deliberada (sem slot); gap de captura externa.
- `docs/spec/semantica.md` — **no-change**: semântica do interpretador inalterada.
- `docs/tech/control-ir.md` — **no-change**: control-IR e `.ll` existentes não mudam.

<!-- triaged: 593084e -->

## 2026-11-28 — #303: gramática da recusa de classe local genérica

- `docs/spec/garantias.md` — **no-change**: só a mensagem E4001 mudou; contagens iguais.
- `docs/tech/control-ir.md` — **no-change**: control-IR e `.ll` idênticos.

<!-- triaged: 6e191f7 -->










## 2026-11-29 — S1 do THIR eval: `--engine` e a rota do payload

Intervalo: `795e906`..`035a974` (S1 da F3, #284; o commit `f893203` do PR #301 entra no
mesmo intervalo e já tinha veredito `no-change` na entrada do PR).

- `docs/spec/erros.md` — **no-change**: o catálogo só lista famílias; a S1 reusa `E4001`
  (gap do motor) e `E4002` (payload/THIR inválido), sem código novo nem mudança na saída de
  um programa.
- `docs/spec/garantias.md` — **no-change**: I1–I4, os níveis do corpus e o bloco gerado não
  mudam; a rota `thir` é experimental, atrás de `--engine`.
- `docs/spec/semantica.md` — **no-change**: a S1 não muda semântica de programa; muda a
  superfície do `run` (motor selecionável) e o payload interno do avaliador.
- `docs/tech/mcp.md` — **no-change**: o MCP continua chamando `run` sem `--engine`; a flag
  nova não é exposta pela ferramenta.
- `docs/tech/test-report.md` — **no-change**: o schema/relatório não muda; entram testes
  novos no mesmo formato.
- `docs/tech/thir.md` — **no-change**: o contrato v1 (campos/schema) não mudou e a página já
  descreve o THIR eval como consumidor (F3); o avaliador S1 vive em `loxia_core/thir_eval/`.

<!-- triaged: 12f61dd -->
## 2026-11-29 — E2007 para campo herdado de classe nativa

Intervalo: `795e906`..`df6789a` (fix de I1 encontrado no planejamento da F3: o `--check`
passava e os motores divergiam, `R1014` na árvore × `R1013` no binário).

- `docs/spec/erros.md` — **no-change**: a tabela do E2007 já diz "field repeated in the same
  body or in the subclass"; o fix estende a regra aos campos nativos de `Exception`/
  `RuntimeError`, sem texto novo.
- `docs/spec/semantica.md` — **no-change**: o conflito de campo já é descrito como erro de
  compilação; o que faltava era o resolver enxergar as classes nativas.
- `docs/spec/garantias.md` — **no-change**: I1–I4 e os níveis do corpus não mudam; o caso novo
  é `COMPILE_ERRORS` e fica fora da tabela gerada (`make docs-sync` sem diff).
- `docs/tech/mcp.md` — **no-change**: a superfície do MCP (`run`/`--sandbox`) e os primitivos
  não mudaram; o diff é do resolver/interpretador.
- `docs/tech/test-coverage.md` — **no-change**: `make features` regenerou sem diff; o caso novo
  não entra em `features.toml`.
- `docs/tech/test-report.md`, `docs/tech/thir.md` — **no-change**: já triados na entrada do PR
  #301 (`795e906`); a pendência ali é só o SHA do squash (`f893203`), que o marcador cobre.

<!-- triaged: df6789a -->

## 2026-11-29 — F3 rebaseado sobre dev (#305/#306) e triagem do intervalo

Intervalo: `bf868fc` (S1 #306 + S2 da F3 rebaseados sobre o dev que já tem #305). O `--engine`
e o THIR eval não mudam contrato de linguagem; o #305 só acrescentou a regra de campo nativo.

- `docs/spec/erros.md` — **updated**: a linha do `E2007` já incorpora "or with a native class
  field" (commit do #305, dentro do intervalo); a F3 não adiciona código ou mensagem nova.
- `docs/spec/semantica.md` — **updated**: a seção de classes registra a colisão com campo de
  classe nativa (`Exception.message`) e o idioma `this.message = ...`.
- `docs/spec/garantias.md` — **no-change**: gerada; `make docs-sync` não teve diff e a F3 não
  adiciona caso de corpus (o caso novo do #305 é `COMPILE_ERRORS`, fora da tabela).
- `docs/tech/test-coverage.md` — **no-change**: gerada; `make docs-sync` não teve diff.
- `docs/decisoes.md` — **no-change**: o ADR-0163 já está indexado; a emenda do ADR-0157
  (`--max-heap`) não cria decisão nova.
- `docs/tech/mcp.md` — **no-change**: o servidor MCP e as primitivas não mudam.
- `docs/tech/test-report.md` — **no-change**: `loxia test`/`--json` não mudam.

<!-- triaged: bf868fc -->

## 2026-11-29 — #308 rebaseado sobre o dev com o S2 (#307)

Intervalo: `49cf011` (fix do C6 + snapshots + página gerada e contagem 399). Nenhum contrato
novo; o fix só faz o backend cumprir o try/finally que a spec já descreve.

- `docs/tech/thir.md` — **no-change**: modelo/serialização THIR intactos; o manifesto foi
  regenerado para o corpus atual e o caso do #308.
- `docs/spec/erros.md` — **no-change**: o `E2007` já inclui "or with a native class field"
  (vindo do #305 no dev); o #308 não muda diagnóstico.

<!-- triaged: 49cf011 -->
## 2026-11-29 — S5/trace, semântica de borda e ferramenta de paridade

Intervalo: `df5e39d` (trace, correções de inf/NaN/Int/identidade/args e `make thir-parity`).
Nenhuma página de contrato muda.

- `docs/tech/python-coverage.md` — **no-change**: `make thir-parity` mede paridade de motores,
  não cobertura Python; alvos e pisos do ratchet seguem iguais.

<!-- triaged: df5e39d -->

## 2026-11-29 — THIR eval: função genérica local resolvida pelo `Decl`

Intervalo: `b172528`..`4312b5c` (fix de I1 encontrado no relatório de paridade da F3:
`generic_local_shadow.lx` chamava o global em vez da genérica local e matava com R1003).

- `docs/tech/thir.md` — **updated**: o parágrafo de `Ref` genérico agora registra que o THIR
  eval guarda o valor no frame da ativação e resolve a chamada pelo `DeclId` subindo a cadeia
  lexical; a captura em genérica local continua lacuna do backend, mas o avaliador a executa.
- `docs/spec/erros.md` — **no-change**: o fix reusa `R1003`/`R1005` já catalogados; nenhum
  código, mensagem ou fase de diagnóstico muda.
- `docs/tech/python-coverage.md` — **no-change**: `Makefile`, `pyproject.toml`, CI e o ratchet
  não mudam; o teste novo entra no formato existente.

<!-- triaged: 4312b5c -->

## 2026-11-29 — Composição do THIR eval (ADR-0164)

Intervalo: `b172528`..`c996b84` (decisão de composição: arquivo único até S6 e
`mod.Type` como enabler do split).

- `docs/decisoes.md` — **updated**: linha do ADR-0164 com a decisão e os bloqueios
  (`E3005`/`E1001`/`E3025`, identidade de classe).
- `docs/plano-de-motores.md` — **updated**: nota de composição na seção da F3 (3.417 linhas,
  split bloqueado por tipo qualificado, reavaliação depois de S6).
- `docs/spec/erros.md` — **no-change**: nenhum código/mensagem/fase de diagnóstico muda; a
  decisão é de layout de fonte e o catálogo continua o mesmo.
- `docs/tech/python-coverage.md` — **no-change**: `Makefile`, `pyproject.toml`, CI e o ratchet
  não mudam.
- `docs/tech/thir.md` — **no-change**: modelo/schema/fronteira do THIR intactos; a decisão não
  altera o contrato entre checker e motores.

<!-- triaged: c996b84 -->
## 2026-11-29 — THIR eval S6: builtins, namespaces nativos e sandbox

Intervalo: `f71cf96`..`d32864c` (S6 da F3: paridade 281/281 `same`, 0 `gap`, 0
`divergence`; `--sandbox` passa a ser aplicado pelo avaliador).

- `docs/spec/erros.md` — **updated**: `--sandbox` sai da lista de flags que só rodam no
  tree-walk; o avaliador nega as primitivas ambientais com a mesma mensagem e o mesmo exit.
- `docs/spec/garantias.md` — **updated**: `--sandbox` deixa de ser "interpreter-shaped" na
  rota THIR; a fronteira de confiança é o processo do avaliador.
- `docs/adr/0157-invocacao-e-distribuicao-do-thir-eval.md` — **updated**: emenda registra a
  implementação por `LOX_THIR_SANDBOX`, sem mexer em `args()`/payload.
- `docs/plano-de-motores.md` — **updated**: S6 fechado, contagem do G1 em 281 e o que resta
  (S7/S8) antes do G1/G2.
- `docs/tech/thir.md` — **no-change**: o modelo/serialização v1 não mudou; builtins e
  namespaces são despacho do avaliador, não shape do THIR.

<!-- triaged: d32864c -->

## 2026-11-29 — igualdade de optional nil no backend

Intervalo: `9216c83`..`babc50f` (fix de I1 encontrado ao fechar o S6: `String? = nil`
comparado com `==` desreferenciava o payload nulo e matava o binário; caso
`optional_string_equality.lx` entrou no corpus).

- `docs/spec/erros.md` — **no-change**: a correção restaura a semântica já especificada;
  nenhum código, mensagem ou fase de diagnóstico muda.
- `docs/decisoes.md` — **no-change**: bugfix de runtime, sem decisão nova.
- `docs/spec/garantias.md` — **updated**: bloco de níveis regenerado (400 AST/400 fmt; o caso
  novo em `l2.5`).
- `docs/tech/test-coverage.md` — **updated**: matriz de features regenerada.
- `docs/tech/thir.md` — **no-change**: o caso novo só mudou o manifesto de hashes do corpus;
  modelo e serialização v1 intactos.

<!-- triaged: 60c5ec2 -->

## 2026-11-29 — convergência do S6 (PR #318)

Intervalo: `a13059d`..`fab851a` (achados do `lox-converge`: sqrt negativo, mensagens
nativas, render de namespaces e canal do sandbox).

- `docs/adr/0157-invocacao-e-distribuicao-do-thir-eval.md` — **updated**: `--sandbox` vira
  flag do avaliador antes do payload, não `LOX_THIR_SANDBOX` no ambiente; `args()` do
  programa e o ambiente herdado ficam fora do canal.
- `docs/spec/erros.md` — **updated**: `--sandbox` é honrado pelo tree-walk **e** pelo
  avaliador THIR (o backend nativo continua sem o perfil).
- `docs/spec/garantias.md` — **updated**: bloco de níveis regenerado (278 em `LEVELS` + 3
  em `PENDING`; 401 AST/401 fmt).
- `docs/tech/test-coverage.md` — **updated**: matriz de features regenerada.
- `docs/plano-de-motores.md` — **updated**: G1 em 281 e `make thir-parity` 281/281.
- `docs/tech/thir.md` — **no-change**: modelo, serialização e schema v1 intactos.
- `docs/decisoes.md` — **updated**: a linha do ADR-0157 registra o sandbox aplicado pelo
  avaliador.

<!-- triaged: f481a8f -->

## 2026-11-29 — rebase da pilha do THIR eval em `dev`

Intervalo: `b172528`..`794c0f4` (rebase dos PRs #313–#318 sobre `dev` depois do merge do
#317; sem mudança de código, só reaplicação de commits).

- `docs/tech/mcp.md` — **no-change**: o rebase não toca LSP/MCP/servidor.
- `docs/tech/test-report.md` — **no-change**: o relatório de testes não muda; os números
  continuam 3.759 passed / 18 xfailed.
- `docs/tech/thir.md` — **no-change**: modelo, serialização e schema v1 intactos; a página já
  foi atualizada pelo #313 e o rebase só reaplicou os commits.

<!-- triaged: 794c0f4 -->

## 2026-11-29 — ciclos de import (ADR-0165)

Intervalo: `c4e6c4c..HEAD` (implementação do ADR-0165: loader, `E3028`, nota do campo
cross-ciclo e rename/references do LSP).

- `docs/spec/sintaxe.md` — **updated**: ciclos permitidos, ordem DFS pós-ordem e `E3028`.
- `docs/spec/semantica.md` — **updated**: sem inicialização parcial, regra do folha e nota
  do campo cross-ciclo.
- `docs/spec/erros.md` — **updated**: `E3028` no catálogo gerado.
- `docs/tech/arquitetura.md` — **updated**: a linha do loader cita as regras de ciclo.
- `docs/plano-de-motores.md` — **updated**: a composição do avaliador não depende mais de
  `mod.Type`; o bloqueio era ciclo de import.
- `docs/decisoes.md` — **updated**: linha do ADR-0165.
- `docs/adr/0165-ciclos-de-import.md` — **updated**: status `accepted`.

## 2026-11-29 — triagem do intervalo de ciclos de import

Intervalo: `794c0f4..f54945e` (ADR-0165, implementação e LSP; inclui o merge #318 na
mesma janela para fechar a dívida anterior).

- `docs/spec/garantias.md` — **no-change**: o checker ganhou `E3028`/nota, mas I1–I4,
  budgets e o status do corpus não mudaram; `make docs-sync` não reescreveu a página.
- `docs/tech/mcp.md` — **no-change**: o #318 mexeu em `cli_args.py`/`cli_commands.py`
  (flag do THIR), não nas ferramentas nem na documentação do MCP.
- `docs/tech/test-report.md` — **no-change**: `cli_args.py` mudou, mas o formato e a
  semântica do `loxia test --json` não.
- `docs/tech/thir.md` — **no-change**: o #318 atualizou `tests/thir/manifest.json`
  (snapshot do corpus), não o modelo nem a serialização do THIR.

<!-- triaged: f54945e -->

## 2026-11-29 — triagem do converge de ciclos (nested class)

Intervalo: `f54945e..24e097e` (correções do converge: isenção de classe aninhada no
`E3028`, testes nativo/THIR/ordem/LSP, CHANGELOG e ajuste do ADR/spec).

- `docs/decisoes.md` — **no-change**: a linha do ADR-0165 continua verdadeira; o ADR só
  ganhou a isenção de classe aninhada na regra de superclasse.
- `docs/spec/erros.md` — **no-change**: o catálogo gerado não mudou (`E3028` idêntico);
  `make codes` não reescreveu nada.
- `docs/spec/garantias.md` — **no-change**: o checker e o teste nativo mudaram, mas I1–I4 e
  os budgets continuam os mesmos; `make docs-sync` não reescreveu nada.

<!-- triaged: 24e097e -->

## 2026-11-30 — split do THIR eval (fatia 1: errors/payload)

Intervalo: `24e097e..796c2a0` (inclui o merge do #323 na janela e a extração de
`errors.lx`/`payload.lx`).

- `docs/spec/garantias.md` — **no-change**: I1–I4, budgets e o status do corpus não
  mudaram; `make docs-sync` não reescreveu a página e o movimento do avaliador não entra
  nas `sources:` dela.

<!-- triaged: 796c2a0 -->

## 2026-11-30 — endurecimento da guarda do split (#321)

Intervalo: `367622b..a2a1a5e` (converge: DAG de imports, tipos aninhados, header
de cobertura e docs de "folhas").

- `docs/decisoes.md` — **no-change**: a linha 203 já descreve o layout final e a
  guarda; a emenda do ADR-0164 só acrescentou a nota de verificação e o roadmap
  passou a dizer "fora do ciclo"; o texto da decisão continua verdadeiro.

<!-- triaged: a2a1a5e -->

## 2026-11-30 — correção da referência cruzada do ADR-0164

Intervalo: `a2a1a5e..50bc7c9` (a emenda passou a citar a verificação "acima", não
"abaixo").

- `docs/decisoes.md` — **no-change**: a linha 203 (composição do THIR eval) continua
  descrevendo o layout final e a guarda; a correção foi só de referência no ADR.

<!-- triaged: 50bc7c9 -->

## 2026-11-30 — harness de paridade do THIR eval (S7a)

Intervalo: `e2e97af..42cacfa` (harness do ADR-0159, referência derivada das recusas e
R1003 no avaliador).

- `docs/decisoes.md` — **updated**: a linha do harness passou a 393/281/112 com o split
  101 `refusal` + 11 `deferred` e o caminho do harness canônico.
- `docs/tech/mcp.md` — **no-change**: as mudanças em `pyproject.toml`/CLI foram o marker
  `thir_eval` e o alvo do harness; o contrato do MCP não mudou.
- `docs/tech/python-coverage.md` — **no-change**: o alvo `coverage` só passou a excluir o
  marker `thir_eval`; pisos, comandos e o que é medido continuam iguais.
- `docs/tech/thir.md` — **no-change**: `tests/thir_support.py` ganhou o probe de toolchain e
  o avaliador corrigiu o R1003; o modelo/serialização do THIR não mudou.

<!-- triaged: 42cacfa -->

## 2026-11-30 — ledger, payload e fuzz do THIR eval (S7b)

Intervalo: `f0fbec8..21e2738` (ledger de soak, robustez de payload, fuzz smoke e o
fix do loader encontrado pelo fuzz).

- `docs/decisoes.md` — **no-change**: a linha do harness já descreve ledger, fuzz e
  robustez de payload; os números (393/281/112) não mudaram.
- `docs/spec/erros.md` — **no-change**: o loader já reportava "Imports must appear before
  other statements."; o fix só impede o traceback (exit 65), sem código/mensagem novos.
- `docs/spec/semantica.md` — **no-change**: a regra de imports antes de statements já é a
  documentada; o comportamento observável do erro não mudou.
- `docs/tech/mcp.md` — **no-change**: as mudanças em `pyproject.toml`/CLI foram marker e
  alvos de teste; o contrato do MCP não mudou.
- `docs/tech/python-coverage.md` — **no-change**: o alvo `coverage` só exclui o marker
  `thir_eval`; pisos, comandos e módulos medidos continuam iguais.
- `docs/tech/thir.md` — **no-change**: `tests/thir_support.py` ganhou o probe de toolchain;
  o modelo/serialização do THIR não mudou.

<!-- triaged: 21e2738 -->

## 2026-11-30 — correções da convergência do S7

Intervalo: `0d153d4..5e31a98` (soak só com `pass == total`, recusa 65 diferente vira
divergência, ADR reconciliada e path do fuzz sanitizado).

- `docs/decisoes.md` — **no-change**: a linha do harness continua verdadeira; o fix
  endurece a elegibilidade do soak, sem mudar a decisão.
- `docs/spec/erros.md` — **no-change**: nenhum código/mensagem mudou; o fix do loader só
  impede o traceback.
- `docs/spec/semantica.md` — **no-change**: a regra de imports antes de statements já era a
  documentada; o comportamento observável do erro não mudou.
- `docs/tech/python-coverage.md` — **no-change**: o alvo `coverage` não mudou; o
  `thir-eval-soak` só passou a exigir `LOX_REQUIRE_LLVM=1`.

<!-- triaged: 5e31a98 -->

## 2026-11-30 — S8: smoke por PR e soak contínuo

Intervalo: `2f1da95..0e92310` (smoke por PR, workflow diário na branch `soak`,
`--status` e G2 contínuo).

- `docs/decisoes.md` — **updated**: a linha do harness agora descreve G2 contínuo
  (X + Y do owner), ledger na branch `soak` e o smoke por PR; a F4 pode andar em
  paralelo.
- `docs/tech/python-coverage.md` — **no-change**: o alvo `coverage` e os pisos não
  mudaram; os novos alvos `thir-eval-smoke`/`thir-eval-status` não entram na cobertura.

<!-- triaged: 0e92310 -->

## 2026-11-30 — runner local do soak

Intervalo: `4d5dcea..bbc9b3d` (script/timer local; o workflow agendado fica para a
próxima release ao `main`).

- `docs/decisoes.md` — **no-change**: a linha do harness já descreve G2 contínuo e o
  ledger na branch `soak`; o runner local é operacional, não muda a decisão.
- `docs/tech/python-coverage.md` — **no-change**: o alvo `coverage` e os pisos não
  mudaram; `soak-daily`/`soak-install` não entram na cobertura.

<!-- triaged: bbc9b3d -->

## 2026-11-30 — merge do runner local

Intervalo: `4d5dcea..74e8d57` (squash do runner local do soak).

- `docs/decisoes.md` — **no-change**: a linha do harness já descreve G2 contínuo e o
  ledger na branch `soak`; o runner é operacional.
- `docs/tech/python-coverage.md` — **no-change**: coverage/pisos inalterados;
  `soak-daily`/`soak-install` não entram na cobertura.

<!-- triaged: 74e8d57 -->

## 2026-11-30 — R1009: mutabilidade da redeclaração

Intervalo: `dc11131..050109d` (o `TVarStmt.name_span` do #352 e o `mutable` do #354).

- `docs/spec/semantica.md` — **no-change**: a imutabilidade de `val` e o R1009 na
  redeclaração já são a especificação; o fix alinha o THIR ao tree-walk.
- `docs/tech/thir.md` — **no-change**: a página lista as classes, não os campos; o
  `schema/thir-v1.json` regenerado documenta `name_span`/`mutable`.

<!-- triaged: 050109d -->

## 2026-11-30 — triagem pós-squash do #355

Intervalo: `050109d..6596050` (squash do fix do R1009; conteúdo idêntico).

- `docs/spec/semantica.md` — **no-change**: a semântica de `val`/R1009 não mudou.
- `docs/tech/thir.md` — **no-change**: a página lista classes, não campos; o schema é a fonte.

<!-- triaged: 6596050 -->

## 2026-12-01 — endurecimento do soak/fuzz (S8)

Intervalo: `d8c23ac..` (lote #343–#348 + #363; corpus 394).

- `docs/decisoes.md` — **updated**: o retrato vivo do G1 passa de 393/281 para 394/282
  (caso novo de trace no corpus) e a guarda da composição para 282/282.
- `docs/spec/erros.md` — **no-change**: o #358 acrescentou mensagens `R1000` de `term.*`, sem
  código novo; a página documenta os códigos, e a tabela de `R1000` não muda.
- `docs/tech/mcp.md` — **no-change**: a superfície MCP (`loxia/mcp.py`, `tests/test_mcp.py`,
  `server.json`) não mudou desde a página; os demais sources mudaram por features alheias.
- `docs/tech/python-coverage.md` — **no-change**: alvos e pisos de cobertura inalterados; os
  alvos novos do soak/fuzz (`thir-eval*`, `soak-*`) não entram na cobertura.
- `docs/spec/garantias.md` e `docs/tech/test-coverage.md` — regenerados no mesmo commit
  (`make docs-sync`), então fecham junto.

<!-- triaged: d8c23ac -->

## 2026-12-01 — stdin determinístico no harness do THIR eval

Intervalo: `3131260..` (fuzz `2026-12-01` achou um caso que lê stdin).

- `docs/tech/thir.md` — **no-change**: o caso novo só acrescenta uma entrada em
  `tests/thir/manifest.json`; a página descreve o contrato/manifesto, não a lista de casos.
- `docs/tech/python-coverage.md` — **no-change**: o #362 moveu os validadores de título/DCO
  para o workflow compartilhado; `make coverage-ratchet`/`-backend` e os pisos seguem os
  mesmos (CI Unit 3.13 e Native backend).

<!-- triaged: 3131260 -->

## 2026-12-01 — mutador AST e stringify de método ligado

Intervalo: `718c91e..` (mutador estrutural + achado do fuzz).

- `docs/tech/thir.md` — **no-change**: o #366 mexeu no avaliador (R1011/R1003) e este
  commit no `BoundMethod`, mas a página descreve o modelo/serialização e o manifesto, que
  não mudaram; o caso novo só acrescenta uma entrada em `tests/thir/manifest.json`.

<!-- triaged: 718c91e -->

## 2026-12-01 — triagem pós-squash do #367

Intervalo: `a8e03ba..` (mutador AST, fix do `BoundMethod`, caso novo no corpus).

- `docs/tech/thir.md` — **no-change**: o commit acrescentou `print_bound_method.lx` ao
  manifesto (entrada gerada por caso) e ajustou o `values.lx`; o contrato/modelo do THIR e
  o formato do manifesto não mudaram.
- `docs/tech/python-coverage.md` — **no-change**: o `Makefile` ganhou só o passthrough
  `FUZZ_MUTATOR`; alvos e pisos de cobertura (`make coverage-ratchet`/`-backend`) seguem os
  mesmos nos jobs Unit 3.13 e Native backend.

<!-- triaged: a8e03ba -->

## 2026-12-01 — triagem pós-squash do #369

Intervalo: `d18396e..` (mutador AST profundo, replay e raízes).

- `docs/decisoes.md` — **no-change**: a linha do harness já descreve o fuzz manual por
  mutação de fonte; composição/replay/raízes são detalhe de ferramenta da mesma decisão, não
  mudam o portão nem o ledger como contrato.

<!-- triaged: d18396e -->

## 2026-12-01 — triagem do congelamento (G4)

Intervalo: `b184edf..` (congelamento 1.4, ADR-0167).

- `docs/tech/python-coverage.md` — **no-change**: a página cobre a medição de cobertura da
  implementação; o congelamento não muda o que é medido nem o gate, e os alvos
  `fuzz`/`fuzz-watch` que chegaram no #371 não tocam no `Makefile` de cobertura.

<!-- triaged: b184edf -->

## 2026-12-02 — triagem de issues vs congelamento

Sem intervalo de código: emenda do ADR-0167, tabela no plano de motores e campo novo no
template de feature. As issues foram comentadas no GitHub com a disposição.

- `docs/adr/0167-congelamento-do-interpretador-e-cobertura-1-4.md` — **updated**: emenda com
  as três disposições e o princípio "exceção só para soundness".
- `docs/plano-de-motores.md` — **updated**: seção "Triagem de issues vs freeze" com #320,
  #322, #353 e #378.
- `docs/decisoes.md` — **updated**: o G3 deixou de ser "pendente" e a triagem entrou no
  resumo.
- `.github/ISSUE_TEMPLATE/feature.yml` — **updated**: campo obrigatório "Where does it live?".

## 2026-12-02 — disposição da #386 (witness adiado)

Sem intervalo de código: ADR-0170, linha na triagem do plano e resumo em `decisoes.md`.

- `docs/adr/0170-witness-de-containers-adiado.md` — **new**: #386 adiada para o pós-freeze;
  witness de elementos nos três motores, B descartado para a 1.4.
- `docs/plano-de-motores.md` — **updated**: linha da #386 na triagem.
- `docs/decisoes.md` — **updated**: resumo da disposição.

## 2026-12-02 — contrato do THIR v1 (#389)

Sem intervalo de código: lock por versão, gate de regeneração e testes.

- `docs/tech/thir.md` — **updated**: v1 re-congelada em 2026-12-02 com `name_span`/`mutable`,
  `schema/thir-versions.json` e a regra de bump.
- `docs/adr/0154-fronteira-do-thir.md` — **updated**: emenda da re-congelada e do gate.
- `docs/decisoes.md` — **updated**: linha da decisão.

## 2026-12-02 — triagem pós-#389, #395, #396, #398

Intervalo: `b184edf..eb3f7d0` (lock do THIR, reparos de exceção, `make regen`; o squash
#400 reescreveu os SHAs e o piso usa o commit de `dev`).

- `docs/spec/erros.md` — **no-change**: #395/#398 mexeram no runtime/backend (captura de
  classe local, re-raise, stringify de exceção); o catálogo de erros e o formato do erro
  documentados são os mesmos — o stringify de exceção entrou em `semantica.md`.
- `docs/tech/control-ir.md` — **no-change**: o handler stack e os frames de `finally` do #395
  são lowering/runtime; o modelo C1–C8, a matriz de cleanup e o lifecycle continuam iguais.
- `docs/tech/mcp.md` — **no-change**: #376 deu `--sandbox`/`--stdin`/diagnósticos ao runtime
  nativo, mas `loxia_run` segue em `--sandbox --engine=thir` e o contrato de tools/envelope
  não mudou.
- `docs/tech/python-coverage.md` — **no-change**: #396 trocou o alvo `regen` e o #389 só mexeu
  na linha de ajuda do `thir-schema`; alvos e pisos de cobertura são os mesmos.
- `docs/tech/test-report.md` — **no-change**: #374/#375/#376 mudaram o envelope de
  diagnósticos e o run, não o envelope `test --json` nem o schema `test-report-v1`.

## 2026-12-02 — backend: nomes/representação (#388)

- `docs/spec/semantica.md` — **updated**: lacuna declarada do backend para redeclaração
  global que muda a representação do nome (E4001), reuso do slot `Any` e alias de valor
  nativo.
- `docs/spec/garantias.md` — **updated** (gerado): corpus 297/7 PENDING.

<!-- triaged: eb3f7d0 -->

## 2026-12-03 — ABI com fonte única e gate mecânico (#390)

Intervalo: `eb3f7d0..2c8fe34` (lock do THIR #400/#401, nomes/representação #402 e este PR).
O marcador fica em `19c2710` (último commit de `dev`) de propósito: um SHA da branch morre
no squash e zeraria o piso de triagem.

- `docs/spec/erros.md` — **updated**: nota de que divergência de ABI é erro interno de
  build, não diagnóstico novo; o catálogo de códigos não mudou.
- `docs/spec/garantias.md` — **updated**: o ABI interno existe e é policiado por
  `tests/test_abi.py` (ADR-0171), mas segue fora do contrato público.
- `docs/tech/control-ir.md` — **updated**: o ABI de runtime (layouts/tags/opcodes) é
  ortogonal ao control IR e tem gate próprio; blocos, `phi` e cleanup não mudaram.
- `docs/tech/thir.md` — **updated**: o snapshot `.ll` é regenerado por `make ll-snapshot`;
  o retorno `void` de `lox_list_push` é ABI e não altera o schema THIR.

<!-- triaged: 19c2710 -->

## 2026-12-03 — release 1.4.0

Intervalo: `c6cf863`..`HEAD`. Bump de versão e documentação de release; nenhuma regra de
linguagem, CLI ou stdlib mudou em relação ao `dev` que já passou pelos PRs do ciclo.

- `README.md` — **updated**: release atual 1.4.0, tabela de empacotamento e exemplo de
  `--version`.
- `docs/roadmap.md` — **updated**: 1.4.0 como release atual e a 1.5 como o compilador em
  Loxia; F4 segue no Now.
- `docs/i18n/en/changelog.md` — **updated**: seção 1.4.0 da página do site.
- `docs/i18n/en/index.mdx` — **updated**: release atual e os destaques da 1.4.
- `docs/tech/docs-index.md` e `loxia/_spec/index.json` — **updated** (gerado):
  `loxia_version` 1.4.0.
- `tools/docs_site.py` e `site/astro.config.mjs` — **updated**: rótulo "1.4 (current)".
- `docs/spec/garantias.md`, `docs/spec/erros.md` e `docs/stdlib/*` — **no-change** (gerado):
  `make docs-sync` reescreveu os blocos sem diff.

As 10 candidatas do relatório de frescor vêm dos merges da véspera (#403, #405/#410, #406) e
ficam para uma triagem própria, sem marcador: fechar o piso agora silenciaria páginas que
não foram lidas.

## 2026-12-04 — F4: freeze no G3, condução e S1

Intervalo: em andamento (sem commit ainda). Primeira aplicação das decisões da F4
([#338](https://github.com/loxia-lang/loxia/issues/338)): congelamento do backend no G3,
parâmetros de G2 e da matriz de `cc`, e a superfície de `--emit=c` na S1.

- `docs/adr/0173-congelamento-do-backend-no-g3.md` — **nova**: define o que congela
  (`loxia_core/backend/**` + driver), o que `build`/`run` fazem no G3 (todo programa 1.4,
  corpus como evidência) e a janela do `--emit=ll` até o G5.
- `docs/decisoes.md` — **updated**: a linha do ADR-0171 passa a dizer que `--emit=c` nasce no
  S1; entram o freeze do backend, o G2 7+2, a matriz gcc 11/clang 14 e a condução por
  subissue + sessão nova sequencial.
- `docs/plano-de-motores.md` — **updated**: seção "Condução da F4 (2026-12-04)" com as
  decisões, a tabela das fatias e a escada de cobertura como indicador.
- `docs/tech/f4-emissor.md` — **nova**: estado do emissor, contrato de recusa (E4001/E4002),
  grupos de nós por fatia e o harness de verificação como entregável do S2.
- `docs/tech/arquitetura.md` — **updated**: `loxia_core/c_backend/` e `loxia/c_backend.py`
  na tabela de módulos; o backend Python marcado como o emissor de referência congelado no G3.
- `docs/roadmap.md` — **updated**: S1 em andamento (#417) e S2 aberta (#418).
- `AGENTS.md` — **updated**: tabela de layout com `loxia_core/c_backend/`, o freeze do G3 e o
  comando `make c-coverage`.
- `README.md` — **updated**: `--emit=c` na tabela do `build` e na lista de saídas de inspeção.

## 2026-12-04 — F4/S2: ABI, emissor C11 e harness

Intervalo: `bdab75d` (implementação) + o commit do ledger. A S2 ([#418](https://github.com/loxia-lang/loxia/issues/418))
emite C11 para o subset declarado e entrega o harness de verificação; a emenda do ADR-0171
re-baseliza o alvo de 30% (emissor THIR→C ≠ emissor ingênuo sobre IR).

- `docs/tech/f4-emissor.md` — **updated**: tabela de estado da S2, protocolo `--out`/stdout,
  ABI gerada, subset declarado, tabela de nós por fatia, medição 142/430 (38 emitidos; 36 diferenciais + 2 PENDING) e o
  harness (flags estritas, UBSan, `-O0`/`-O2`, digest, perturbação do header).
- `docs/adr/0171-f4-emite-c.md` — **updated** (emenda 2026-12-04): saída, métrica,
  aritmética de release (`uint64_t`) e ABI gerada.
- `docs/decisoes.md` — **updated**: parágrafo da S2 com a medição e o re-baseline.
- `CHANGELOG.md` — **updated**: `--emit=c` emite C11, `-o` e `--debug`.
- `loxia_core/AGENTS.md` e `tests/AGENTS.md` — **updated**: DAG do compilador, `abi_gen.lx`
  gerado e o harness `c_harness`.
- `tests/c_backend/coverage.json` e `tests/c_backend/manifest.json` — **generated**:
  `make c-measure`.
- `runtime/lox_runtime.h` — **no-change**: a tabela de ABI deriva do header; nenhum layout
  mudou.

## 2026-12-04 — F4/S3: escalares, interpolação, optionais/Any e Bytes

Intervalo: `6846d4d` (implementação) + o commit do ledger. A S3
([#425](https://github.com/loxia-lang/loxia/issues/425)) sobe o emissor a **21/31**
construtos: `TInterp`, `TConditional`, `T?`/união/`Any` e `Bytes` pelo namespace estreito;
`R1009` com o site do tree.

- `docs/tech/f4-emissor.md` — **updated**: estado da S3, subset declarado (representação de
  `T?`/união/`Any`, `Bytes` estreito), tabela de nós por fatia, casos S3 bloqueados por
  S4/S5/#388 e medição 156/434 (52 emitidos + 104 de front-end).
- `docs/adr/0171-f4-emite-c.md` — **updated** (emenda 2026-12-04): representação,
  `Bytes` sem literal, curto-circuito largo, `R1009` e métrica.
- `docs/decisoes.md` — **updated**: parágrafo da S3.
- `docs/plano-de-motores.md` e `docs/roadmap.md` — **updated**: S2 entregue, S3 em PR e o
  re-baseline da escada (a S3 antecipa os 4 construtos previstos ao S4).
- `CHANGELOG.md` — **updated**: interpolação/ternário/optionais/`Any`/`Bytes` no `--emit=c`.
- `loxia_core/AGENTS.md` e `tests/AGENTS.md` — **updated**: subset S3 e fixture de 21
  construtos.
- `docs/spec/garantias.md`, `docs/tech/test-coverage.md`, `loxia/_spec/index.json`,
  `tests/{thir,ll}/manifest.json` e `tests/oracle/frontend.json` — **generated**:
  `make regen`.
- `docs/tech/thir.md` — **no-change**: os sources `tests/{thir,ll}/manifest.json` ganharam os
  4 casos novos; o modelo THIR não mudou.
- `tests/c_backend/coverage.json` e `tests/c_backend/manifest.json` — **generated**:
  `make c-measure`.
- `Makefile`, `.pre-commit-config.yaml` e `AGENTS.md` — **updated**: `make test-fast` e o hook
  pre-push excluem o `c_harness` (e o pre-push, `thir_eval`); o loop local caiu de 372 s
  para 49 s nesta máquina (a mesma correção do Unit/coverage no CI).
- `runtime/lox_runtime.h` — **no-change**: os typedefs dos optionais são do código gerado,
  não do ABI.

## 2026-12-07 — F4/S4a: containers, indexação, métodos, `for-in` e `is`/`as`

Intervalo: `53531c4` (implementação) + o commit do ledger. A S4a
([#433](https://github.com/loxia-lang/loxia/issues/433)) sobe o emissor a **25/31**
construtos: containers boxeados, `TIndex`/`TIndexSet`, métodos de valor, `for-in`/
`break`/`continue`, `is`/`as` e destructuring de tupla; medição 209/434 (105 emitidos +
104 de front-end), 225 recusas, 0 divergências. A S4 foi dividida em S4a/S4b/S4c.

- `docs/tech/f4-emissor.md` — **updated**: estado da S4a, subset declarado (containers,
  index, métodos, `for-in`, casts, destructuring), tabela de nós por fatia, casos
  bloqueados por S4b/S5/S6/S7/#388 e medição 209/434.
- `docs/adr/0171-f4-emite-c.md` — **updated** (emenda 2026-12-07): fatiamento, containers
  boxeados, index/métodos, `for-in`/`R1012`, `is`/`as`, destructuring e bloqueados.
- `docs/decisoes.md` — **updated**: parágrafo da S4a com a medição.
- `docs/plano-de-motores.md` e `docs/roadmap.md` — **updated**: S3 entregue (PR #426),
  S4a entregue (PR a abrir), S4b/S4c abertas e a meta de 30% emitido atingida.
- `CHANGELOG.md` — **updated**: containers/index/métodos/`for-in`/`is`/`as` no `--emit=c`.
- `loxia_core/AGENTS.md` e `tests/AGENTS.md` — **updated**: subset S4a e fixture de 25
  construtos.
- `tests/c_backend/coverage.json` e `tests/c_backend/manifest.json` — **generated**:
  `make c-measure --slice S4a`.
- `docs/spec/erros.md`, `docs/stdlib/{fs,index,proc,results,term}.md`,
  `docs/tech/{control-ir,mcp,python-coverage,test-report,thir}.md` — **no-change**: os
  candidatos vêm de commits anteriores e de fontes que a S4a não tocou; a triagem fica
  para a página dona do intervalo.

## 2026-12-07 — converge da F4/S4a (PR #436)

Converge completo (dois revisores independentes) sobre `e26e779`. Achados corrigidos no
mesmo PR, com regressão no fixture diferencial:

- `as` numérico com operando `Any`/união: o box é despachado por tag antes do match, então
  `Any(3.9) as Int` trunca e `Any(3) as Float` promove, como no tree.
- `math.min`/`max`/`clamp` com todos os argumentos `Int` não passam mais por `double`
  (perda de precisão acima de 2^53); `clamp` mantém o panic `low <= high`.
- `for-in` sobre `range()` para antes do incremento que estouraria `int64`
  (`INT64_MAX`/`MIN`), sem UBSan.
- `?.` com retorno `Nil` (`xs?.push(...)`) é aceito; o argumento não é avaliado quando o
  receptor é nil.
- O writer só emite rótulo com `goto` de entrada; corpo que sempre dá `break` e `if` com os
  dois braços terminando não geram `-Wunused-label`.
- Testes: destructuring aninhado, casts numéricos via `Any`, `math` > 2^53, `range()` na
  borda e `?.push` nil no fixture; caso dedicado para `math.clamp` com `low > high`.
- Ledger/manifest regenerados no commit da correção (proveniência); `--slice` default passa
  a ser `S4a`.

- `docs/tech/f4-emissor.md` — **updated**: as quatro precisões acima no subset declarado.
- `loxia_core/c_backend/{emit,c_writer}.lx` — **updated**: correções e labels.
- `tests/c_backend/constructs.lx`, `tests/test_c_backend.py`,
  `tests/test_c_backend_harness.py`, `tools/c_measure.py` — **updated**.

## 2026-12-07 — F4/S4b: funções, closures, células, `return` e `match`

Intervalo: implementação da S4b ([#434](https://github.com/loxia-lang/loxia/issues/434)) +
o commit do ledger. A fatia sobe o emissor a **26/31** construtos: funções de topo e
aninhadas, lambdas, closures com células de captura, `return` com epílogo único,
`lox_stack_enter`/`lox_stack_leave` (`R1015`/`R1003`), chamada direta/indireta com a
assinatura estática do `FnTy`, defaults no call site direto, valores de função e `match`
literal/wildcard; aliases de tipo passam a ser expandidos no payload. Medição: 250/434
(146 emitidos + 104 de front-end), 184 recusas, 0 divergências.

- `docs/tech/f4-emissor.md` — **updated**: estado da S4b, subset de funções/closures/
  `match`/aliases, tabela de nós por fatia, casos bloqueados por S4c/S5/S6/S7/#388 e
  medição 250/434.
- `docs/adr/0171-f4-emite-c.md` — **updated** (emenda 2026-12-07): ABI tipada, células e
  ambiente, sentinela/predeclaração, defaults no call site, epílogo único, `match`
  literal, aliases e entry `Result`.
- `docs/decisoes.md` — **updated**: parágrafo da S4b com a medição.
- `docs/plano-de-motores.md` e `docs/roadmap.md` — **updated**: S4a em `dev`, S4b entregue
  (PR a abrir) e S4c aberta.
- `CHANGELOG.md` — **updated**: funções/closures/`return`/`match` no `--emit=c`.
- `loxia_core/AGENTS.md` e `tests/AGENTS.md` — **updated**: subset S4b, aliases no entry do
  compilador e fixture de 26 construtos.
- `tests/c_backend/coverage.json` e `tests/c_backend/manifest.json` — **generated**:
  `make c-measure --slice S4b`.
- `docs/spec/erros.md`, `docs/stdlib/{fs,index,proc,results,term}.md`,
  `docs/tech/{control-ir,mcp,python-coverage,test-report,thir}.md` — **no-change**: a S4b
  toca só o compilador F4 (`loxia_core/c_backend/**`, fixture, harness e este conjunto de
  páginas); as candidatas vêm dos mesmos commits anteriores ao intervalo da S4a, sem
  mudança nova nas `sources:` delas — a triagem fica para a página dona do intervalo.

## 2026-12-07 — converge da F4/S4b (PR #437)

Converge completo (dois revisores independentes) sobre `4c60b66`, com repro mínimo para
cada achado. Corrigidos no mesmo PR, com regressão:

- **ABI de defaults sob `FnTy` estreitado.** `fn soma(a, b = 10)` usado como
  `fn(Int) -> Int` fazia o emissor chamar a função C com um argumento a menos (UB,
  stdout errado com `--check` limpo). A chamada direta agora usa a assinatura real da
  `TFunction` (vence o `FnTy` estático) e preenche o default; a coerção de `fn` para uma
  aridade menor em argumento/retorno é a mesma recusa de variância `E4001` do backend
  Python. A anotação de `var`/`val` continua sem converter (L2).
- **Chamada indireta com default real escondido.** A checagem de aridade estática disparava
  `R1005` antes da recusa por falta de metadados; agora a chamada indireta cuja contagem
  difere da assinatura estática é `E4001` (declarada), verificada antes do panic.
- **Igualdade de `fn?`.** `pointerEqualText` não tinha o caso `fn`: `a == f` e
  `a == b` (sentinela × `NULL`) davam `false` contra `true` do tree. A igualdade de função é
  identidade com a sentinela normalizada (`lox_function_is_nil` dos dois lados).
- **Docs.** Tabela de bloqueados ganhou `generic_local_function_capture.lx` (S4c) e
  `this_in_lambda.lx`/`type_alias.lx` (S5); o subset descreve a assinatura real nos
  defaults e a igualdade normalizada.
- **Teste.** `test_diferencial_do_corpus` agora exige `emitted` para todo caso que o
  manifesto registra como emitido (cobertura monotônica no `make c-harness`, não só no
  `make c-ledger`); o fixture ganhou igualdade de `fn?` e uma função local recursiva com
  captura transitiva; três testes de CLI cobrem os shapes de defaults/variância.

- `docs/tech/f4-emissor.md` — **updated**: os quatro pontos acima no subset/na tabela.
- `docs/adr/0171-f4-emite-c.md` — **updated** (emenda 2026-12-07): assinatura real nos
  defaults, recusa de variância e igualdade de `fn?` normalizada.
- `CHANGELOG.md` — **updated**: defaults atravessando anotação e igualdade de `fn?`.
- `loxia_core/c_backend/{c_type,emit}.lx`, `tests/c_backend/constructs.lx`,
  `tests/test_c_backend.py`, `tests/test_c_backend_harness.py` — **updated**.
- `tests/c_backend/coverage.json` e `manifest.json` — **generated**: re-medição no HEAD
  final (`make c-measure --slice S4b`).
- **RESSALVA declarada:** o re-check apontou uma lacuna **pré-existente** de `and`/`or`
  heterogêneo com resultado `Bool` (`print(1 and true)` é `E4001` no C e roda no tree); não
  foi introduzida pela S4b e virou a issue
  [#438](https://github.com/loxia-lang/loxia/issues/438), referenciada na tabela de
  bloqueados de `docs/tech/f4-emissor.md`.

## 2026-12-07/08 — F4/S4c, #438 e #439 (PR #440)

Fatia **S4c** ([#435](https://github.com/loxia-lang/loxia/issues/435)) e o fix correlato
de `and`/`or` ([#438](https://github.com/loxia-lang/loxia/issues/438)): monomorfização de
funções e lambdas genéricas, variádicos/spread e o resultado `Bool` heterogêneo. A
medição no ledger (`make c-coverage`): **262/436 idênticos = 158 emitidos (154 dos 311
diferenciais + 2 `PENDING` + 2 de erro de compilação) + 104 de front-end, 174 recusas,
26/31 construtos, 0 divergências**. Casos novos `variadic_core.lx` e
`logical_truthy_left.lx` (LEVELS), e o fixture de construtos passa a exercitar genéricos,
variádico com default, spread com mutação, `T = Nil`, `T = Range` e o `and`/`or` de #438.
O spread passou a copiar a lista também no lowering de referência
([#439](https://github.com/loxia-lang/loxia/issues/439), divergência I1 pré-existente).

- `docs/tech/f4-emissor.md` — **updated**: estado da S4c, subset de genéricos/variádicos/
  spread, tabela de nós por fatia, casos bloqueados por S5/S6/S7/#388, fixture e medição.
- `docs/adr/0171-f4-emite-c.md` — **updated** (emenda 2026-12-07): monomorfização/worklist,
  lambdas genéricas, ABI variádico, spread copiado e o `and`/`or` heterogêneo de #438.
- `docs/decisoes.md`, `docs/roadmap.md`, `docs/plano-de-motores.md` — **updated**:
  parágrafo/estado da S4c, S4b entregue (#437) e S4c em PR.
- `CHANGELOG.md` — **updated**: genéricos, variádicos, spread e #438.
- `loxia_core/AGENTS.md`, `tests/AGENTS.md` — **updated**: subset S4c e fixture sem
  marcador novo.
- `docs/spec/garantias.md`, `docs/tech/test-coverage.md`, `loxia/_spec/index.json`,
  `tests/{ll,thir}/manifest.json`, `tests/oracle/frontend.json` — **generated**:
  `make docs-sync`, `make ll-snapshot`, `make thir-snapshot`, `make ast-schema`,
  `make oracle-update`.
- `tests/c_backend/coverage.json` e `manifest.json` — **generated**: `make c-measure
  SLICE=S4c`.
- `docs/spec/erros.md`, `docs/stdlib/{fs,index,proc,results,term}.md`,
  `docs/tech/{control-ir,mcp,python-coverage,test-report,thir}.md` — **no-change**: a S4c
  toca só o compilador F4 e o lowering de referência; as candidatas vêm dos mesmos
  commits anteriores ao intervalo, sem mudança nova nas `sources:` delas.

Converge completo (dois revisores independentes) em `1c749d2`, com repro mínimo. Corrigidos
no mesmo PR:

- **Instância genérica com `T = Nil`.** Parâmetro sem representação era marcado como usado
  mas não gerava uso no C (`-Werror=unused-parameter`); o prologue agora emite `(void)(p)`.
- **`Range` como argumento de tipo.** `cTypeOf` não mapeava `prim Range`; `identidade(0..3)`
  era `E4001` sem declaração. Agora mapeia para `LoxRange *`.
- **`or` no lowering de referência.** O atalho de operando sempre verdadeiro cobria só
  `and`; `1 or false`/`"x" or false` davam `E4002` com `--check` limpo. O `or` devolve o
  esquerdo, como o tree.
- **Testes.** O fixture cobre `T = Nil`, `T = Range`, a cópia do spread sob mutação e o
  `and`/`or`; um teste `backend` exercita o orçamento de profundidade (E4001 com site); e
  `variadic_core.lx` ganhou a mutação do resto do spread.
- **RESSALVA resolvida.** O lowering de referência também copia a lista do spread
  ([#439](https://github.com/loxia-lang/loxia/issues/439)); o caso de mutação entra em
  LEVELS e é policiado nos três canais.

## 2026-12-08 — S5a: classes núcleo

Fatia [#443](https://github.com/loxia-lang/loxia/issues/443): `--emit=c` passa a emitir
classes de topo (struct de instância, descritor/vtable/`init`, ctor/bitmap, campos,
`this`, classe como valor, `is`/`as` `C<id>` e bound method). Medição: **292/436
idênticos = 188 emitidos (184 dos 311 diferenciais + 2 `PENDING` + 2 de erro de compilação)
+ 104 de front-end**, 144 recusas, **27/31**, 0 divergências; +30 emitidos sobre a S4c.

- `docs/tech/f4-emissor.md` — **updated**: estado da S5a, subset de classes, tabela de nós
  por fatia, casos bloqueados por S5b/S5c/S5d/S5e/S5f/S6/S7, fixture (27 construtos) e
  medição.
- `docs/adr/0171-f4-emite-c.md` — **updated** (emenda 2026-12-08): layout da instância,
  descritor/vtable/ctor em runtime, bitmap/`val`/`this`, valor de classe, bound method e
  `C<id>`.
- `docs/decisoes.md`, `docs/roadmap.md`, `docs/plano-de-motores.md` — **updated**:
  parágrafo/estado da S5a (medição feita, PR [#449](https://github.com/loxia-lang/loxia/pull/449)
  aberto sem automerge) e o fatiamento S5a–S5f.
- `CHANGELOG.md` — **updated**: classes núcleo no `--emit=c`.
- `tests/c_backend/coverage.json` e `manifest.json` — **generated**: `make c-measure
  SLICE=S5a` (188 digests).
- `tests/test_c_backend.py`, `tests/test_c_backend_harness.py` — **updated**: a recusa
  genérica passa a usar `try`/`raise` (S6, estável) e o ledger espera S5a/27.
- `docs/spec/garantias.md`, `docs/tech/test-coverage.md`, `loxia/_spec/index.json`,
  `tests/{ll,thir}/manifest.json`, `tests/oracle/frontend.json` — **no-change** nesta
  fatia: o comportamento da linguagem não mudou; o compilador F4 é o artefato.
- Demais páginas candidatas (`docs/spec/erros.md`, `docs/stdlib/*`, `docs/tech/*`) —
  **no-change**: a S5a toca só o compilador F4, o ledger e o fixture; sem mudança nova
  nas `sources:` delas.
- `docs/spec/erros.md`, `docs/spec/garantias.md`, `docs/stdlib/{fs,index,proc,results,term}.md`,
  `docs/tech/{control-ir,mcp,python-coverage,test-report,thir}.md` — **no-change**: os
  candidatos vêm de commits anteriores ao intervalo (S4c e arredores); a S5a muda o
  compilador F4, o fixture/ledger e a documentação da fatia, sem mudar a especificação da
  linguagem, a stdlib ou o THIR. `docs/decisoes.md` e `docs/tech/f4-emissor.md` aparecem
  como pendentes porque foram editados sem commit ainda; o commit da S5a os fecha.

## 2026-12-08 — S5b: herança, `super` e classes locais

Fatia [#444](https://github.com/loxia-lang/loxia/issues/444): `--emit=c` passa a emitir
herança (prefixo base→derivada, vtable copiada/override, `init` efetivo, `super`) e classes
locais (descritor no statement, id determinístico, capturas via `env`, sombreamento local).
Medição: **309/436 idênticos = 205 emitidos (201 dos 311 diferenciais + 2 `PENDING` + 2 de
erro de compilação) + 104 de front-end**, 127 recusas, **27/31**, 0 divergências; +17
emitidos sobre a S5a.

- `docs/tech/f4-emissor.md` — **updated**: estado da S5b, subset de classes (prefixo,
  vtable, `super`, `init` efetivo, classe local), tabela de nós por fatia, fixture (27
  construtos com sub-casos de herança/local), casos bloqueados e medição.
- `docs/adr/0171-f4-emite-c.md` — **updated** (emenda 2026-12-08): layout base→derivada,
  descritor/vtable/`super`, ctor com descritor como `env`, `super` direto e classes
  locais (id, binding/célula, capturas, sombreamento).
- `docs/decisoes.md`, `docs/roadmap.md`, `docs/plano-de-motores.md` — **updated**:
  parágrafo/estado da S5b e a medição da fatia.
- `CHANGELOG.md` — **updated**: herança/`super`/classes locais no `--emit=c`.
- `tests/AGENTS.md`, `loxia_core/AGENTS.md` — **updated**: subset S5b e fixture.
- `tests/c_backend/constructs.lx` — **updated**: sub-casos de herança/local sem novo
  `# construct`.
- `tests/c_backend/local_class_reexec_{is,as,composite}.lx` + teste `c_harness` —
  **updated**: regressão do converge; a identidade de classe local é o descritor da
  execução, então `is`/`as` (inclusive `is L?`/`is (L | A)`) não aceitam a instância de
  outra execução do mesmo `class`.
- `tests/c_backend/coverage.json` e `manifest.json` — **generated**: `make c-measure
  SLICE=S5b` (205 digests).
- `tests/test_c_backend_harness.py` — **updated**: o ledger espera S5b/27.
- `docs/spec/erros.md`, `docs/spec/garantias.md`, `docs/stdlib/{fs,index,proc,results,term}.md`,
  `docs/tech/{control-ir,mcp,python-coverage,test-report,thir}.md` — **no-change**: os
  candidatos vêm de commits anteriores ao intervalo; a S5b muda só o compilador F4, o
  fixture/ledger e a documentação da fatia, sem mudar a especificação da linguagem, a
  stdlib, o runtime ou o THIR. `docs/decisoes.md` e `docs/tech/f4-emissor.md` aparecem
  como pendentes porque foram editados sem commit ainda; o commit da S5b os fecha.

## 2026-12-08 — S5c: enums, `Result` e `match` de variante

Intervalo: `ed30ae1..HEAD` (F4/S5c, [#445](https://github.com/loxia-lang/loxia/issues/445)).

- `docs/tech/f4-emissor.md` — **updated**: estado da S5c, modelo de enums (ids 0/-1/1..,
  `TEnumDecl` no-op, construção/`lox_enum_new`/`lox_enum_set`, `LoxEnumValue`, `match` por
  id da variante com bindings, `is`/`as` `E<id>`, anotação `class`→`enum`), tabela de nós
  por fatia, fixture (28 construtos), casos bloqueados (`bytes_result` por S6,
  `any_slot_match_enum` por #388) e medição (322/436 = 218 emitidos + 104 de front-end,
  28/31).
- `docs/adr/0171-f4-emite-c.md` — **updated** (emenda 2026-12-08, S5c): registro/ids,
  declaração no-op e enum object como valor recusado, construção/aridade/payload,
  reescrita da anotação, `match` de variante, valor/`is`/`as` e bloqueios declarados.
- `docs/decisoes.md`, `docs/roadmap.md`, `docs/plano-de-motores.md` — **updated**:
  parágrafo/estado da S5c, medição e o PR da S5b como entregue.
- `CHANGELOG.md` — **updated**: enums/`Result`/`match` de variante no `--emit=c`.
- `loxia_core/AGENTS.md`, `tests/AGENTS.md` — **updated**: subset S5c e fixture de 28
  construtos.
- `tests/c_backend/constructs.lx` — **updated**: enum de usuário com payload, enum
  genérico recursivo, `Result` embutido e `# construct: enums`.
- `tests/c_backend/coverage.json` e `manifest.json` — **generated**: `make c-measure
  SLICE=S5c` (218 digests).
- `tests/test_c_backend_harness.py` — **updated**: o ledger espera S5c/28 e as operações
  de enum aparecem no C do fixture.
- `runtime/strings.c` — **updated**: guard de `memcpy` com fonte NULL e comprimento zero
  (string vazia vinda de `Bytes` vazio); sem mudança de ABI.
- `loxia_core/backend/lower_enums.py` — **updated**: a variante com aridade errada avalia
  os argumentos antes do `R1005`, como o tree (correção de regressão em I1); o F4 faz o
  mesmo. `tests/c_backend/enum_arity_side_effect.lx` e o caso inline de
  `tests/test_backend.py` policiam os dois motores.
- `loxia_core/c_backend/emit.lx` — **updated**: a condição de `match` perde o par de
  parênteses externo antes de virar `if (...)`, senão o clang recusa `match nil` com
  `-Wparentheses-equality` (a matriz `c-surface` pegou o caso `match_literals`); e os
  testes negativos de enum (objeto de enum, variante com payload como valor e as duas
  recusas declaradas) entram no `c_harness`.
- `docs/spec/erros.md`, `docs/spec/garantias.md`, `docs/stdlib/{fs,index,proc,results,term}.md`,
  `docs/tech/{control-ir,mcp,python-coverage,test-report,thir}.md` — **no-change**: os
  candidatos vêm de commits anteriores ao intervalo (o freshness lista o último commit da
  página contra o das `sources:`); a S5c muda só o compilador F4, o fixture/ledger, o
  guard de `memcpy` com fonte NULL no runtime e a documentação da fatia, sem mudar a
  especificação da linguagem, a stdlib, o THIR ou o comportamento do interpretador. O
  guard não altera ABI nem mensagem de erro, então `erros.md`/`garantias.md` continuam
  verdadeiros.

<!-- triaged: ed30ae1 -->

## 2026-12-08 — triagem pós-converge da S5c

Intervalo: `c27751a..18747ea` (correções do converge e medição final da S5c).

- `docs/decisoes.md` — **updated**: a S5c também registra a ordem de avaliação dos
  argumentos da variante antes do `R1005` (I1) e a correção no lowering Python.
- `docs/spec/erros.md` — **no-change**: a mensagem/site do `R1005` de aridade não mudou
  (o `poisonAt` continua no parêntese); só a ordem de avaliação dos argumentos mudou.
- `docs/spec/garantias.md` — **no-change**: o corpus (436 casos) e o manifesto não mudam de
  conteúdo; o ledger só foi re-gerado no HEAD da feature.
- `docs/tech/control-ir.md` — **no-change**: `control_ir/` não foi tocado; a correção de
  `lower_enums.py` usa os construtores existentes.
- `docs/tech/f4-emissor.md` — **no-change**: a página já descreve a S5c e a medição; a
  mudança de fonte é o manifesto/ledger regenerado, que não altera o texto.

<!-- triaged: 18747ea -->

## 2026-12-08 — S5d: interfaces, itab e defaults

Intervalo: `68ff3a2..HEAD` (F4/S5d, [#446](https://github.com/loxia-lang/loxia/issues/446)).

- `docs/tech/f4-emissor.md` — **updated**: estado da S5d, modelo de interfaces (ids 1..,
  `J<id>`, `TInterfaceDecl` no-op, defaults em globais antes das statements, itab por classe
  com interface efetiva, tipo apagado, dispatch e bound method), tabela de nós por fatia,
  fixture (29 construtos), casos bloqueados (`interfaces.lx` por S5e + condicional de união
  de classes; `user_iterator.lx` por `for-in` de iterável de usuário + classes genéricas) e
  medição (330/436 = 226 emitidos + 104 de front-end, 29/31).
- `docs/adr/0171-f4-emite-c.md` — **updated** (emenda 2026-12-08, S5d): registro/ids,
  declaração no-op, defaults, itab/interface efetiva, dispatch/valor e bloqueios declarados
  com os sites reais.
- `docs/decisoes.md`, `docs/roadmap.md`, `docs/plano-de-motores.md` — **updated**:
  parágrafo/estado da S5d, medição e o PR da S5c como entregue.
- `CHANGELOG.md` — **updated**: interfaces/`implements`/itab/defaults no `--emit=c`.
- `loxia_core/AGENTS.md`, `tests/AGENTS.md` — **updated**: subset S5d e fixture de 29
  construtos.
- `tests/c_backend/constructs.lx` — **updated**: interface abstrata, default que chama
  abstrato via `this`, classe implementando duas interfaces, default herdado, `is`/`as`
  `J<id>`, dispatch, bound method de interface e `# construct: interfaces`.
- `tests/c_backend/coverage.json` e `manifest.json` — **generated**: `make c-measure
  SLICE=S5d` (226 digests). A entrada de `e4ccc31` é append-only e mantém a frase antiga
  "sem classe que `implements`" como registro da corrida; a redação correta
  (`RangeIter implements IntIter` já é S5d; o bloqueio é o `for-in` + as classes genéricas)
  está em `tools/c_measure.py` e nas páginas, e vale para a próxima medição.
- `tests/test_c_backend_harness.py`, `tests/c_backend_harness.py`, `tools/c_measure.py` —
  **updated**: o registro de construtos tem 29 entradas, o ledger espera S5d/29, as
  operações de interface aparecem no C do fixture e a corrida mede a fatia S5d.
- `loxia_core/c_backend/emit.lx` — **updated**: registro/pré-declaração de interfaces,
  defaults, itab, dispatch, coerção instância→interface, reescrita `class`→`interface` e o
  fallback de `super.m()` para o default de interface da base (paridade com o tree).
- `loxia_core/backend/lower_class_codegen.py` — **updated**: a mesma paridade em
  `_super_method`, lendo o slot global do default (não o SSA do prelúdio, que não vale em
  outra função); `tests/test_backend.py` cobre o caso inline e
  `tests/c_backend/super_interface_default.lx` cobre o caminho C.
- `tests/c_backend/super_interface_default.lx`,
  `tests/test_c_backend_harness.py`, `tests/test_backend.py` — **updated**: regressão de
  `super` + default de interface e asserções de site exato para as lacunas declaradas
  (classe genérica, condicional de união de classes, `for-in` de iterável de usuário).
- `docs/spec/erros.md`, `docs/spec/garantias.md`, `docs/stdlib/*`, `docs/tech/{control-ir,mcp,
  python-coverage,test-report,thir}.md` — **no-change**: os candidatos vêm de commits
  anteriores ao intervalo; a S5d muda só o compilador F4, o fixture/ledger e a documentação
  da fatia, sem mudar a especificação da linguagem (interfaces já eram o oráculo do tree), a
  stdlib, o runtime ou o THIR. O corpus (436 casos) e o hash não mudam.
- `docs/tech/control-ir.md` — **no-change**: `control_ir/` não foi tocado; a correção de
  `super` no lowering Python usa os construtores existentes.
- `docs/tech/f4-emissor.md` — **updated**: já recebeu o estado/medição da S5d e os bloqueios
  corrigidos no commit do converge; a página é a fonte, não uma candidata pendente.

<!-- triaged: 68ff3a2 -->

## 2026-12-08 — fluxo local do F4: `c-check`, `c-harness` e `c-ledger` só no CI

Intervalo: `80fe086..HEAD` (processo, não semântica).

- `AGENTS.md` — **updated**: tabela situacional do F4 (todo PR → `c-check`; emitter/ABI →
  `c-harness` gcc+clang; fatia → `c-measure` uma vez no commit de código; `c-ledger` só
  CI) e regra explícita de não re-medir por commit de docs/testes.
- `tests/AGENTS.md` — **updated**: o loop local do F4 e o papel do `c-ledger` (CI-only).
- `docs/tech/f4-emissor.md` — **updated**: comandos e parágrafo do loop local; `c-ledger`
  deixou de ser comando de PR.
- `Makefile` — **updated**: `c-check` (ledger+manifesto, sem compilador); `c-ledger`
  recusa rodar fora do CI sem `ALLOW_C_LEDGER=1`; `c-measure` exige `SLICE` explícito.
- `tests/test_c_coverage.py` — **updated**: o gate barato agora também confere schema,
  contagem e paths do manifesto contra a última entrada medida.
- `docs/spec/`, `loxia_core/`, `runtime/`, `std/` — **no-change**: mudança de processo e
  documentação operacional, sem comportamento observável.

## 2026-12-09 — S5e: classes genéricas monomorfizadas

Intervalo: `68ff3a2..HEAD` (F4 e lowering nativo, sem mudança de semântica).

- `docs/tech/f4-emissor.md` — **updated**: estado S5e, subset de classes genéricas (chave
  lógica/id determinísticos, símbolos C por id, layout por instância, getter idempotente do
  descritor, itab por instância, herança de base não-genérica, payload de enum com classe
  genérica, orçamento 256/8/1024 e recusas declaradas), casos bloqueados corrigidos
  (`local_generic_class` 4:3, `interfaces.lx` 144:10, `user_iterator.lx` 34:1) e medição
  334/438 = 230 emitidos + 104 front-end, 29/31.
- `docs/adr/0171-f4-emite-c.md`, `docs/decisoes.md`, `CHANGELOG.md`, `docs/roadmap.md` —
  **updated**: emenda/entrada da S5e, medição, herança de base não-genérica, payload de
  enum, `void -> Nil` no `match` descartado (#456) e status do PR (S5d corrigido para
  merged).
- `docs/spec/garantias.md`, `docs/tech/test-coverage.md`, `loxia/_spec/index.json` —
  **updated (gerado)**: o corpus cresceu para 438 com `match_statement_void` e
  `generic_class_inherit` (l6 160 → 162; 311 → 313 diferenciais).
- `tests/oracle/frontend.json`, `tests/thir/manifest.json`, `tests/ll/manifest.json`,
  `tests/test_ast_schema.py` — **updated**: snapshots/contagem do corpus regenerados por
  `make regen` para os dois casos novos.
- `loxia_core/AGENTS.md`, `tests/AGENTS.md` — **updated**: subset F4 e o fixture de 29
  construtos citam S5e e as classes genéricas sem marcador novo.
- `docs/spec/semantica.md` — **no-change**: `match` como statement já é documentado como
  descarte do resultado; a correção é do emissor/`coerce`, não da especificação.
- `docs/tech/control-ir.md` — **no-change**: `control_ir/` não foi tocado; as fatias S5a–S5e
  usam os construtores existentes no lowering Python congelado.
- `docs/tech/python-coverage.md` — **no-change**: o #455 mudou alvos do F4 (`c-check`,
  `c-harness`, `c-ledger`), não a política/pisos de cobertura descritos na página.
- `docs/tech/thir.md` — **no-change**: o THIR não mudou; `tests/thir/manifest.json` só
  ganhou as duas entradas dos casos novos (`match_statement_void`, `generic_class_inherit`),
  e a página descreve a forma/serialização, não a contagem.

<!-- triaged: 1d92b7e -->

## 2026-12-09 — S5f: slot tipado que começa nil e redeclaração global

Intervalo: `3353e1e..HEAD` (S5f, #448).

- `docs/tech/f4-emissor.md` — **updated**: estado S5f, representação do slot tipado sem
  inicializador (`Any` + `uninitializedAny`), store do zero no site da declaração
  (local reexecutado), cópia da flag em `var b = a` e redeclaração global que reusa o
  `CGlobal`,
  recusas mantidas (`global_redeclare_typed_use`, `local_any_slot_*`,
  `errors/any_slot_*`, `any_slot_match_enum`), tabela de bloqueados, pré-declaração dos
  `var` de topo antes dos defaults de interface (#459) e medição
  340/439 = 236 emitidos + 104 front-end, 29/31; `global_redeclare_retype` segue
  emitindo (a troca de representação só recusa se o slot antigo já foi tocado).
- `docs/adr/0171-f4-emite-c.md`, `docs/decisoes.md`, `CHANGELOG.md`, `docs/roadmap.md` —
  **updated**: emenda/entrada da S5f, medição, recusas declaradas e status do PR; S5e
  marcada como merged (#458).
- `docs/spec/garantias.md`, `docs/tech/test-coverage.md`, `loxia/_spec/index.json` —
  **updated (gerado)**: o corpus cresceu para 439 com `global_redeclare_visible` (314
  diferenciais).
- `tests/oracle/frontend.json`, `tests/thir/manifest.json`, `tests/ll/manifest.json`,
  `tests/test_ast_schema.py` — **updated**: snapshots/contagem do corpus regenerados por
  `make regen` para o caso novo.
- `loxia_core/AGENTS.md`, `tests/AGENTS.md` — **updated**: subset F4 e o fixture de 29
  construtos citam S5f.
- `docs/tech/thir.md` — **no-change**: o payload/schema THIR v1 não mudou; o
  `tests/thir/manifest.json` só ganhou a entrada do caso novo
  (`global_redeclare_visible`), e a página descreve a forma/serialização, não a contagem.
- `docs/tech/f4-emissor.md` — **no-change (follow-up)**: o commit `c879d12` só formata
  `emit.lx`; o C gerado e o comportamento observável são idênticos, então a página
  continua verdadeira.
- `docs/tech/thir.md` — **no-change (follow-up)**: depois da triagem acima, o
  `tests/thir/manifest.json` só voltou a mudar pelo commit de medição/formatação; o
  schema/payload THIR v1 segue o mesmo.

<!-- triaged: 3353e1e -->

## 2026-12-09 — S5g: união de instâncias (#462, primeira metade)

Intervalo: `6ac4634..HEAD` (S5g, #462).

- `docs/tech/f4-emissor.md` — **updated**: estado S5g, representação da união de instâncias
  (`instanceType("")`/`NULL`), coerção instância/interface→ponteiro dinâmico, dispatch só
  após interface, `interfaces.lx` fora da tabela de bloqueados, `user_iterator.lx` ainda
  bloqueado (#462) e medição 341/439 = 237 emitidos + 104 front-end, 98 recusas, 29/31.
- `docs/adr/0171-f4-emite-c.md`, `docs/decisoes.md`, `CHANGELOG.md`, `docs/roadmap.md`,
  `loxia_core/AGENTS.md`, `tests/AGENTS.md` — **updated**: emenda/entrada da S5g,
  representação/medição e subset F4.
- `docs/spec/garantias.md`, `docs/tech/test-coverage.md`, `loxia/_spec/index.json` —
  **no-change**: o corpus não mudou (439 casos, 314 diferenciais); `interfaces.lx` já
  estava em LEVELS e passa de recusa a emitido, o que o ledger/manifesto registram.
- `tests/oracle/frontend.json`, `tests/thir/manifest.json`, `tests/ll/manifest.json` —
  **no-change**: nenhum `.lx` mudou; o digest do `.c` de `interfaces.lx` é atualizado pelo
  `make c-measure`, não pelo `regen`.
- `docs/tech/thir.md`, `docs/spec/semantica.md` — **no-change**: o THIR/payload e a
  semântica do tree não mudaram; a representação é do emissor C.
- `docs/tech/f4-emissor.md` — **no-change (follow-up)**: os commits de medição
  `fe764cf`/`45d245f`/`203240f` atualizaram `tests/c_backend/{coverage,manifest}.json`;
  os números da página (341/439 = 237 emitidos + 104, 98 recusas, 29/31) já são os
  finais e não mudaram.

<!-- triaged: 6ac4634 -->

## 2026-12-09 — S6a: entry `main -> Result` no emissor C (#466)

Intervalo: `64c2ec0..HEAD` (S6a, parte 1/4 da #463).

- `docs/tech/f4-emissor.md` — **updated**: entry emitido depois das statements de topo,
  chamado pela declaração original (não pelo slot mutável), `Ok` → 0,
  `Err` → `lox_unhandled_result`/exit 70, subset/coverage, medição S6a
  (345/439 = 241 emitidos + 104, 94 recusas, 29/31) e a tabela de bloqueados com
  `entry_main_try` (S6c) e `native_module_value` (decisão S6a: dono S7).
- `loxia_core/AGENTS.md`, `tests/AGENTS.md` — **updated**: subset S6a e harness S2-S6a;
  o fixture ainda não marca `entry` (o marcador entra no S6d).
- `tools/c_measure.py`, `tests/test_c_backend_harness.py` — **updated**: nota/expectativa
  da entrada S6a no ledger, da última fatia medida e do site declarado de
  `entry_main_try` (`3:3`).
- `tests/test_c_backend.py` — **updated**: regressão de `main = outro` (o entry chama a
  declaração original; a chamada explícita usa o binding) e o teste de `Ok` com uma
  statement **depois** do `main`.
- `tests/oracle/frontend.json` — **updated**: snapshot de formatter/AST do
  `native_module_value.lx` acompanha o comentário corrigido (S7).
- `docs/decisoes.md` — **updated**: linha da S6a (entry pela declaração original).
- `tests/c_backend/coverage.json`, `tests/c_backend/manifest.json` — **updated**:
  `make c-measure SLICE=S6a` no commit final de código `492a4d1` (o fix do converge
  mudou os digests dos casos de entry); o manifesto cobre os quatro `entry_main_*`.
  A medição anterior (`474e658`) fica no histórico do ledger; contagens idênticas.
- `docs/adr/0171-f4-emite-c.md` — **updated**: emenda S6a (entry chamado pela declaração
  original, `Ok`/`Err`, medição); `try`/`raise` seguem `E4001` até S6c.
- `CHANGELOG.md`, `docs/decisoes.md`, `docs/roadmap.md`, `docs/spec/` — **no-change**:
  S6a é capacidade do emissor C, sem sintaxe/THIR/ABI nem comportamento observável da
  linguagem; o fechamento documental da fatia é o S6d (#469).
- `tests/cases/native_module_value.lx` — **updated**: comentário atribui o `PENDING` à S7.
- `tests/thir/manifest.json`, `tests/ll/manifest.json`, `docs/spec/garantias.md` —
  **no-change**: o payload THIR, o lowering LLVM e o corpus classificado não mudam; só o
  comentário de `native_module_value.lx` mudou (o snapshot de front-end acima).

<!-- triaged: 64c2ec0 -->

## 2026-12-09 — S6a: re-medição e correção de triagem

Intervalo: `45d2066..5ca6b3d` (converge da S6a).

- `docs/tech/f4-emissor.md` — **no-change**: a segunda medição (`492a4d1`) e a correção
  de triagem mudaram só os digests dos casos de entry e o comentário do caso; as
  contagens e o texto (241/439, 94 recusas, 29/31) continuam os mesmos.
- `docs/decisoes.md` — **no-change**: a linha S6a já registra a decisão; a nota de
  supersessão no ADR não muda o resumo executivo.

<!-- triaged: 5ca6b3d -->

## 2026-12-10 — S6b: classes sintéticas `Exception`/`RuntimeError` no emissor C (#467)

Intervalo: `bb48289..HEAD` (S6b, parte 2/4 da #463).

- `docs/tech/f4-emissor.md` — **updated**: estado S6b, contrato das classes sintéticas
  (ids 900/901, `message`/`site`, descritores base→derivada, ctor de 1 `String` sem
  `lox_stack_enter`, `TVar` `BUILTIN` → slot e `C<900>`/`C<901>`), subset/coverage,
  tabela de bloqueados (`bytes_result.lx` fora; `exception_*`/`try_*` seguem S6c) e
  medição 346/439 = 242 emitidos + 104 front-end, 93 recusas, 29/31.
- `docs/adr/0171-f4-emite-c.md` — **updated**: emenda S6b (layout como contrato do
  runtime, ctor sintético/aridade, `super.init` = `R1004`, medição); sem ABI/THIR v2.
- `docs/decisoes.md` — **updated**: linha da S6b (classes sintéticas e medição).
- `CHANGELOG.md` — **updated**: entrada F4/S6b sob "Mudado" (capacidade do emissor C).
- `loxia_core/AGENTS.md`, `tests/AGENTS.md` — **updated**: subset S6b e harness
  S2-S6b/fixture com as classes sintéticas.
- `tools/c_measure.py`, `tests/test_c_backend_harness.py` — **updated**: nota da entrada
  S6b no ledger, última fatia medida e `bytes_result` fora da lista de recusas
  declaradas (`any_slot_match_enum` permanece).
- `tests/test_c_backend.py` — **updated**: testes de unidade (layout/print/`is`/`as`/
  `message`/`site`/igualdade, subclasse `E(Exception)`, `super.init` = `R1004` no site,
  aridade `R1005` e `is Exception` falso para o enum `BytesError`).
- `tests/c_backend/coverage.json`, `tests/c_backend/manifest.json` — **updated**:
  `make c-measure SLICE=S6b` no commit final de código `96c7bb1`; o manifesto cobre os
  242 emitidos e `bytes_result.lx` é o caso novo.
- `docs/spec/`, `docs/roadmap.md` — **no-change**: S6b é capacidade do emissor C, sem
  sintaxe/THIR/ABI nem comportamento observável da linguagem; o fechamento documental da
  fatia é o S6d (#469).
- `tests/oracle/frontend.json`, `tests/thir/manifest.json`, `tests/ll/manifest.json`,
  `docs/spec/garantias.md` — **no-change**: nenhum `.lx` do corpus mudou;
  `bytes_result.lx` já estava em LEVELS e passa de recusa a emitido, o que o
  ledger/manifesto registram.
- `docs/tech/test-coverage.md` — **no-change**: nenhum caso golden/`features.toml` novo.
- `docs/tech/thir.md`, `docs/tech/arquitetura.md` — **no-change**: o THIR/payload e o DAG
  de `c_backend` não mudaram (nenhum módulo novo); `runtime/**` intocado.

<!-- triaged: 10f286f -->

## 2026-12-10 — S6b: correção do `.site` no topo e ids reservados (converge)

Intervalo: `f7be947..HEAD` (fix do converge da S6b, #467).

- `loxia_core/c_backend/emit.lx` — **updated**: construção sintética emitida no `main` C
  grava `site = ""` (o tree não tem frame no topo), enquanto dentro de uma chamada o ctor
  mantém o site do frame; `nextClassId` pula os ids 900/901 reservados na alocação de
  classes do usuário (topo, local e instância genérica). Sem tocar `runtime/**`, THIR ou
  o lowering congelado.
- `tests/test_c_backend.py` — **updated**: regressão do `.site` no topo depois de uma
  chamada e dentro de uma função (três canais contra o tree) e do programa com 900
  classes (a 900ª vira 902 e não casa `is Exception`).
- `tests/test_c_backend_harness.py` — **updated**: `super_exception_init.lx` (10:3),
  `exception_string.lx` (8:1) e `exception_site.lx` (7:1) passam a ter o site do primeiro
  `E4001` policiado (o `try`, S6c).
- `docs/tech/f4-emissor.md`, `docs/adr/0171-f4-emite-c.md`, `docs/decisoes.md`,
  `CHANGELOG.md` — **updated**: regra do `.site` na construção, reserva dos ids 900/901 e
  os follow-ups do lowering congelado ([#476](https://github.com/loxia-lang/loxia/issues/476)
  para o site, [#477](https://github.com/loxia-lang/loxia/issues/477) para a colisão de id).
- `tests/c_backend/coverage.json`, `tests/c_backend/manifest.json` — **no-change**: os
  242 digests do manifesto foram reconferidos depois do fix (0 mudanças); nenhum caso
  emitido constrói `Exception` no topo nem tem 900 classes, então a medição S6b de
  `96c7bb1` continua válida.
- `docs/spec/`, `docs/roadmap.md`, `tests/oracle/frontend.json`, `tests/thir/manifest.json`,
  `tests/ll/manifest.json`, `docs/spec/garantias.md` — **no-change**: nenhum `.lx` do
  corpus mudou; S6b é capacidade do emissor C.
- Issues [#476](https://github.com/loxia-lang/loxia/issues/476) e
  [#477](https://github.com/loxia-lang/loxia/issues/477) — **follow-ups** do lowering
  congelado, abertas antes do PR (RESSALVA/BLOQUEIA do converge).

<!-- triaged: 764a162 -->

## 2026-12-10 — Correção: `.site` e ids reservados (#476, #477)

Intervalo: `562e42c..HEAD` (follow-up do converge da S6b).

- `runtime/core.c` — **updated**: `lox_exception_site` não usa mais o call site
  **pendente** quando não há frame; no topo devolve `""`, como `current_site()`, e dentro
  de uma chamada o frame continua valendo. Sem mudança de ABI.
- `loxia_core/backend/lower_base.py`, `lower_class_layout.py`, `lower_class_codegen.py`,
  `lower_generics.py` — **updated**: `_class_index` pula 900/901 na alocação de classes do
  usuário (topo, local e instância genérica); ids < 900 inalterados, então o `.ll` e o
  corpus continuam byte a byte (regressão sob o freeze do ADR-0173).
- `loxia_core/c_backend/emit.lx` — **updated**: remove o override de `site` no `main` C;
  o runtime passa a ser a regra única. A emissão dos 242 casos do manifesto ficou igual.
- `tests/test_backend.py` — **updated**: casos nativos do `site` (topo depois de uma
  chamada e dentro de uma chamada, três canais) e do programa com 900 classes
  (`Z is Exception` falso).
- `docs/spec/erros.md`, `docs/spec/semantica.md` — **updated**: `site` de uma exceção
  construída e não lançada (call site do frame; `""` no topo).
- `docs/tech/f4-emissor.md`, `docs/adr/0171-f4-emite-c.md`, `docs/decisoes.md`,
  `CHANGELOG.md` — **updated**: #476/#477 fechados (runtime e lowering).
- `loxia/_spec/index.json` — **no-change**: `make docs-index` foi rodado, mas o gerador
  projeta só `docs/spec`/`docs/stdlib`, que não mudaram; o arquivo ficou byte a byte.
- `tests/c_backend/coverage.json`, `tests/c_backend/manifest.json` — **no-change**: os 242
  digests foram reconferidos depois do fix (0 mudanças); nenhum caso do corpus dispara os
  dois paths.
- `tests/ll/manifest.json`, `tests/thir/manifest.json`, `tests/oracle/frontend.json`,
  `docs/spec/garantias.md` — **no-change**: nenhum `.lx` do corpus mudou; `make test-backend`
  confirma o `.ll` byte a byte.

<!-- triaged: e5b94f2 -->

## 2026-12-10 — S6c: `try`/`raise`/`finally` no emissor C (#468)

Intervalo: `a8a3423..HEAD` (fatia S6c; código em `4a98f38`, medição no commit final de código).

- `docs/tech/f4-emissor.md` — **updated**: estado S6c, subset de exceções (frame/`setjmp`,
  dispatch, binding materializado, `raise`/`raise;`, cleanup inline em todo exit, `volatile`,
  panics capturáveis), tabela de bloqueados (saem `exception_*`/`try_*`/`stack_*`/
  `entry_main_try`; `native_edges` vai para S7) e a medição da fatia.
- `docs/adr/0171-f4-emite-c.md` — **updated**: emenda S6c (contrato de frame/dispatch,
  `raise` bitmap-aware, cleanup/`volatile`, medição e o follow-up #480).
- `docs/decisoes.md`, `CHANGELOG.md` — **updated**: resumo da S6c e da capacidade do emissor.
- `loxia_core/AGENTS.md`, `tests/AGENTS.md` — **updated**: subset S6c e o harness S2-S6c.
- `loxia/_spec/index.json` — **no-change**: `make docs-index` foi rodado, mas o gerador
  projeta só `docs/spec`/`docs/stdlib`, que não mudaram; o arquivo ficou byte a byte.
- `runtime/core.c` — **updated**: `lox_throw_at` copia a mensagem de panic formatada em
  buffer de pilha para memória GC (`stable_panic_message`) antes de guardá-la no frame;
  sem isso um `except` lia bytes mortos depois do `longjmp`. Bug fix do contrato
  existente, sem ABI.
- `docs/spec/` — **no-change**: a linguagem já documenta `try`/`raise`/`finally` e a
  mensagem dos panics; S6c é capacidade do emissor C e a correção de runtime faz o native
  cumprir o texto já existente.
- `docs/roadmap.md` — **no-change**: a S6c é uma fatia interna da F4; o roadmap não duplica
  status de fatia.
- `tests/oracle/frontend.json`, `tests/thir/manifest.json`, `tests/ll/manifest.json`,
  `docs/spec/garantias.md` — **no-change**: nenhum `.lx` do corpus mudou; o `.ll` e o THIR
  continuam byte a byte.

<!-- triaged: a8a3423 -->

## 2026-12-10 — Exceção não capturada sem `message` (#480)

Intervalo: `c0ae9d3..HEAD` (fix runtime, sem mudança de corpus).

- `runtime/core.c`, `runtime/strings.c` — **updated**: o diagnóstico de exceção não
  capturada usa o display da instância quando `message` está ausente (`E instance`), e
  `lox_str_data(NULL)` devolve `NULL` para o `message` que o lowering congelado carrega
  sem o bitmap. Sem ABI nova.
- `docs/spec/erros.md` — **no-change**: o formato do header e o stderr continuam os
  mesmos; o texto não descreve o caso `message` ausente (a regra `Name instance` está em
  `docs/spec/semantica.md`, que não foi tocada).
- `docs/spec/garantias.md` — **no-change (gerado)**: nenhum `.lx` do corpus mudou; o
  status gerado continua o mesmo.
- `CHANGELOG.md` — **updated**: entrada em Corrigido com o #480.

<!-- triaged: 179b9af -->

## 2026-12-10 — S6d: fixture 31/31, medição S6 e fechamento da #463 (#469)

Intervalo: `0219e71..HEAD` (fechamento da S6; código em `69d6e85`, medição no commit final de código).

- `tests/c_backend/constructs.lx` — **updated**: marcadores `exceptions` (`try`/`except`/
  `finally`, `raise`, classe `Exception` do usuário, `is Exception`, panic capturado e
  `raise;` aninhado) e `entry` (`fn main() -> Result[Int, String]` retornando `Ok`);
  29 → 31 construtos, ainda idêntico ao tree nos três canais.
- `tests/c_backend_harness.py`, `tests/test_c_backend_harness.py` — **updated**:
  `CONSTRUCTS`/contagens em 31, fragmentos emitidos (`_setjmp`, `lox_try_push`/`pop`,
  handlers, `lox_exception_matches`, `lox_throw`, `gEntry`) e a última fatia medida em
  S6/31.
- `tests/test_c_backend.py`, `tests/test_c_backend_harness.py` — **updated**: a lacuna
  canônica dos testes de recusa vira o módulo nativo como valor (`val d = digest`,
  `E4001` em 1:9), com o site preservado; o caso `native_module_value.lx` segue
  `PENDING` com dono S7.
- `tools/c_measure.py` — **updated**: notas da fatia S6 (evidência, sem código novo).
- `tests/c_backend/coverage.json` — **updated**: medição única `S6` no commit `69d6e85`
  (379/439 idênticos = 275 emitidos + 104 front-end, 60 recusas, 31/31, 0 divergências,
  `corpus_hash` inalterado). `tests/c_backend/manifest.json` — **no-change**: nenhum
  digest de `.c` emitido mudou.
- `docs/tech/f4-emissor.md` — **updated**: estado S6, registro em 31/31, fixture de
  `exceptions`/`entry`, medição S6 e nota de que a fatia é só evidência.
- `docs/adr/0171-f4-emite-c.md` — **updated**: emenda S6d (fixture 31/31, medição S6,
  lacuna S7 e fechamento da #463, consolidando as decisões de S6a–S6c).
- `docs/decisoes.md`, `CHANGELOG.md` — **updated**: resumo da S6d e do fechamento 31/31.
- `docs/roadmap.md` — **updated**: cadeia S5g→S6d com as medições e os PRs das
  fatias anteriores (S6d em revisão nesta entrega).
- `loxia_core/AGENTS.md`, `tests/AGENTS.md` — **updated**: subset S6 e harness S2-S6,
  fixture com os 31 construtos.
- `docs/spec/` — **no-change**: a linguagem não mudou (`try`/`raise`/`finally`/entry já
  estavam documentados); a fatia é evidência do emissor.
- `tests/oracle/frontend.json`, `tests/thir/manifest.json`, `tests/ll/manifest.json`,
  `docs/spec/garantias.md` — **no-change**: nenhum `.lx` do corpus mudou; `.ll`, THIR e o
  status gerado continuam byte a byte.
- `loxia/_spec/index.json` — **no-change**: `make docs-index` foi rodado; o gerador
  projeta só `docs/spec`/`docs/stdlib`, que não mudaram.

<!-- triaged: 69d6e85 -->

## 2026-12-10 — fechamento da S6 (#463) e abertura da S7 (#484)

Intervalo: `d165c2d..HEAD` (converge de fechamento da S6; merge do PR
[#483](https://github.com/loxia-lang/loxia/pull/483) em `a8e339e`).

- `docs/roadmap.md` — **updated**: S6d com o PR [#483](https://github.com/loxia-lang/loxia/pull/483)
  merged e a S6 fechada ([#463](https://github.com/loxia-lang/loxia/issues/463)); a S7 entra
  na cadeia ([#484](https://github.com/loxia-lang/loxia/issues/484), partes S7a–S7e).
- `docs/tech/f4-emissor.md` — **updated**: a tabela de bloqueados ganha as linhas do campo
  `fn` chamado (`std_property`/`std_contracts*`/`std_collections`, dono S7) e separa
  `list_typed_storage`/`class_field_typed_list`/`kernel_*` do resto de `std_*`; a medição
  S6 registra a ressalva das 9 recusas de `errors/` contadas errado
  ([#485](https://github.com/loxia-lang/loxia/issues/485)).
- `docs/adr/0171-f4-emite-c.md` — **updated**: a nota da S6c sobre o display não capturado
  aponta a correção da [#482](https://github.com/loxia-lang/loxia/pull/482).
- Issues abertas no converge: [#484](https://github.com/loxia-lang/loxia/issues/484) (S7) e
  [#485](https://github.com/loxia-lang/loxia/issues/485) (contagem de recusas).
- `docs/spec/`, `docs/decisoes.md`, `CHANGELOG.md`, `loxia_core/AGENTS.md`,
  `tests/AGENTS.md` — **no-change**: a linguagem não muda e o código do emissor/harness não
  foi tocado neste fechamento.
- `tests/c_backend/coverage.json`, `tests/c_backend/manifest.json`,
  `tests/oracle/frontend.json`, `tests/thir/manifest.json`, `tests/ll/manifest.json`,
  `docs/spec/garantias.md` — **no-change**: nenhum `.lx` mudou; a medição S6 continua sendo a
  última evidência e a reclassificação acontece na passada S7.
- `loxia/_spec/index.json` — **no-change**: nenhuma página de `docs/spec`/`docs/stdlib` mudou.

<!-- triaged: a8e339e -->

## 2026-12-10 — contagem de recusas do F4 (#485)

Intervalo: `c19edff..HEAD` (S7-485; código em `a47af35`, medição no commit de código).

- `tests/c_backend_harness.py` — **updated**: `classify` decide `front_end` pelo conjunto
  `COMPILE_ERRORS`/`NEGATIVE` antes do ramo do `E4001`; os 9 casos de `errors/` que o check
  estrito rejeita e que o `build` gradual manda ao emissor (nó `<error>`) deixam de ser
  recusa declarada. `E4001` num programa check-limpo continua recusa/divergência.
- `tests/test_c_backend_harness.py` — **updated**: regressão de `errors/undefined_variable.lx`
  (`front_end`), do espelho `errors/range_arity.lx` (emitido/idêntico) e o teste dos 115
  casos de front-end renomeado para `test_casos_de_front_end_nao_divergem`.
- `tools/c_measure.py` — **updated**: notas da fatia S7-485.
- `tests/c_backend/coverage.json` — **updated**: medição única S7-485 no commit `a47af35`
  (388/439 idênticos = 275 emitidos + 113 front-end, 51 recusas, 31/31, 0 divergências);
  a entrada S6 fica como histórico. `tests/c_backend/manifest.json` — **no-change**: nenhum
  emitido mudou (275 digests).
- `docs/tech/f4-emissor.md` — **updated**: a tabela de progresso passa a 388 = 275 + 113 e
  51 recusas, com a nota da reclassificação e do espelho `list_push_arity`/`range_arity`.
- `tests/AGENTS.md` — **updated**: a definição de `front_end` (check estrito, não exit do
  tree) e o `E4001` de entrada inválida.
- `docs/spec/`, `docs/decisoes.md`, `CHANGELOG.md`, `docs/roadmap.md`,
  `loxia_core/AGENTS.md` — **no-change**: é medição/harness, não comportamento da linguagem
  nem do emissor.
- `tests/oracle/frontend.json`, `tests/thir/manifest.json`, `tests/ll/manifest.json`,
  `docs/spec/garantias.md`, `loxia/_spec/index.json` — **no-change**: nenhum `.lx` do corpus
  mudou e as páginas de spec/stdlib não foram tocadas.

<!-- triaged: c19edff -->

## 2026-12-10 — split do emissor C por domínio

- `docs/tech/f4-emissor.md` — **updated**: mapa de módulos do emissor (`emit_state`,
  `emit_support`/`emit_types`/`emit_coerce`/`emit_ops`, domínios e `emit_module`) e o ciclo
  de imports declarado; cobertura e `.c` gerado inalterados (refactor).

## 2026-12-11 — F4 S7b: host/std no emissor C (#490)

Intervalo: `4da84f4..HEAD` (código em `ba7be3d`, medição no commit de código).

- `docs/tech/f4-emissor.md` — **updated**: linha do emissor de host/std (`emit_host`),
  bullets do subset (chamada direta com a assinatura do THIR, ordem/site do parêntese,
  sandbox e unidades de runtime), tabela de bloqueados (S7b fecha
  `kernel_io`/`native_edges`/`std_hash*`/`std_cli`/`std_timex*`/`std_framing`/
  `std_property`/`std_contracts*`) e a medição 425/442 = 312 emitidos + 113 de front-end,
  17 recusas.
- `docs/adr/0171-f4-emite-c.md` — **updated**: emenda S7b (tabela espelhada e teste,
  ordem/site, retorno do THIR, sandbox no `--emit=c`, unidades base sempre presentes e
  medição).
- `docs/decisoes.md` — **updated**: linha da S7b.
- `docs/spec/erros.md` — **updated**: `build --sandbox` como perfil de build do artefato
  C/LLVM.
- `docs/spec/garantias.md`, `docs/tech/test-coverage.md` — **updated** (bloco gerado):
  `k0` 3 → 4 e 316 → 317 casos com `host_io.lx`.
- `docs/tech/thir.md` — **no-change**: o encaminhamento de `sandbox` em `Loxia.build` e o
  novo `build --sandbox` não mudam o modelo nem a serialização do THIR;
  `tests/thir/manifest.json` só ganhou o caso `host_io.lx`.
- `docs/tech/mcp.md` — **no-change**: as tools MCP continuam chamando
  `run --stdin --json --sandbox` (THIR); `build --sandbox` é outra superfície e o help do
  `--sandbox` mudou de texto, não de contrato.
- `docs/tech/test-report.md` — **no-change**: `loxia test` não ganhou flag nem mudou o
  schema `test-report-v1`; a mudança em `cli_args.py` é o `--sandbox` do `build`.
- `loxia/_spec/index.json` — **updated** (gerado): deslocamento de linhas de
  `docs/spec/erros.md`.
- `docs/roadmap.md`, `CHANGELOG.md` — **no-change**: a S7b já é a fatia prevista na cadeia
  da [#484](https://github.com/loxia-lang/loxia/issues/484) e o comportamento da linguagem
  não muda (host/std é ambient).

<!-- triaged: 4da84f4 -->

## 2026-12-11 — F4 S7d: regex no emissor C (#492)

Intervalo: `5bea555..HEAD` (código em `1afeb39`, medição no commit de código).

- `docs/tech/f4-emissor.md` — **updated**: linha de host/std com `regex_engine.*`,
  detecção pelo uso nomeado do THIR, unidades de runtime (chave/diretório e link
  condicional do `regex.c` + archive Rust), remoção da linha de bloqueio de
  `regex_engine.*`, fechamento dos três `std_regex/*` e comando de link manual; medição
  428/442 = 315 emitidos + 113 de front-end, 14 recusas.
- `docs/adr/0171-f4-emite-c.md` — **updated**: emenda S7d (quatro chamadas no despacho do
  S7b, detecção, link condicional, handles/#239 e medição).
- `docs/decisoes.md` — **updated**: linha da S7d.
- `docs/spec/erros.md` — **no-change**: as mensagens de regex (`regex_engine.* expects`,
  `regex match limit exceeded.`, `regex handle is closed or unknown.`) já são `R1000` do
  runtime e o bloco gerado de códigos não mudou.
- `docs/spec/garantias.md` — **no-change**: o bloco gerado foi reescrito sem diff; nenhum
  caso do corpus foi adicionado e `t4` continua com 3 casos.
- `docs/tech/mcp.md` — **no-change**: o MCP continua chamando `run --stdin --json`; a S7d
  é o emissor C, não a superfície das tools.
- `docs/tech/test-report.md` — **no-change**: `loxia test`/schema `test-report-v1` não
  foram tocados.
- `docs/tech/thir.md` — **no-change**: nenhum nó, serialização ou `tests/thir/manifest.json`
  mudou; `regex_engine.*` já era representado no THIR.
- `tests/c_backend/coverage.json`, `tests/c_backend/manifest.json` — **updated**: entrada
  S7d (428/442, 315 emitidos, 14 recusas, 31/31, 0 divergências) e 315 digests.
- `docs/roadmap.md`, `CHANGELOG.md` — **no-change**: a S7d já é a fatia prevista na cadeia
  da [#484](https://github.com/loxia-lang/loxia/issues/484) e o comportamento da linguagem
  não muda.

<!-- triaged: 1afeb39 -->

## 2026-12-11 — converge S7d

- `docs/tech/f4-emissor.md` — **updated**: remove a linha stale que ainda listava
  `regex_engine.*` como `E4001` em **Out** e corrige o comando de link manual (`-I
  runtime`, 10 unidades base explícitas e `runtime/regex.c` + archive/libs só com regex).
- `tests/c_backend_harness.py` — **updated**: `classify()` decide o link pelo uso nomeado
  no THIR (`driver._uses_regex`), com fallback para as chamadas reais do `.c`; o nome do
  arquivo em `lox_init`/`#line` não conta mais como uso do motor. O THIR só é construído
  quando o `.c` tem uma chamada candidata, então o caminho negativo não paga a passada de
  loader/checker.
- `tests/test_c_backend.py` — **updated**: cobre flags/modo/start/handle/aridade inválidos
  no teste focado e pina a detecção sem falso positivo por nome de arquivo.
- `.github/workflows/ci.yml` — **updated**: os jobs `c-ledger` e `c-surface` instalam o
  toolchain Rust pinado, porque os `std_regex/*` agora são emitidos e o archive estático
  entra no link do harness e da passada de medição; o timeout do `c-ledger` passa a 20 min
  para o pior caso com cache frio (o crate usa o `LOX_BUILD_CACHE`, já cacheado).
- `tests/c_backend/coverage.json`, `tests/c_backend/manifest.json` — **no-change**: o
  converge não altera o `.c` emitido; a medição S7d no commit `1afeb39` continua a
  evidência.

<!-- triaged: 5b64ba1 -->

## 2026-12-11 — triagem pós-converge S7d

- `docs/tech/f4-emissor.md` — **no-change**: o texto do harness/c-ledger já foi atualizado
  no converge; os commits seguintes só ajustaram o timeout e a detecção.
- `docs/tech/python-coverage.md` — **no-change**: o `ci.yml` ganhou a instalação do Rust
  nos jobs `c-surface`/`c-ledger`; o contrato de cobertura Python e o `coverage-ratchet`
  não mudam.

<!-- triaged: c0d8435 -->

## 2026-12-11 — S7-followups (#498/#499/#500)

- `docs/decisoes.md` — **updated**: entrada da S7-followups (method value de List/Map, exit
  pendente do `os.exit`, UTF-8 estrito nas leituras de stdin) com a medição única
  432/446 = 319 emitidos + 113 front-end, 14 recusas, 31/31.
- `docs/spec/semantica.md` — **updated**: `os.exit` desenrola os `finally` ativos antes de
  sair e não é capturável por `except` (o tree já era o oráculo; os três motores agora
  batem).
- `docs/tech/f4-emissor.md` — **updated**: remove o method value de List/Map de **Out** e
  da tabela de bloqueados, documenta o thunk e o panic no binding, e atualiza a tabela
  para 446/319/14.
- `docs/tech/test-coverage.md` — **no-change**: a matriz de features continua em 25; os
  casos novos (`os_exit_finally*`, `container_method_values`) não introduzem marcador novo
  e o arquivo regenerado é idêntico.
- `docs/spec/erros.md` — **no-change**: nenhuma mensagem/código novo; `R1000` de
  `io.readLine`/`io.readAll` já estava documentado em `semantica.md`.
- `docs/stdlib/builtins.md` — **no-change**: `site: true` é detalhe interno do símbolo C;
  as assinaturas documentadas de `io.readLine`/`io.readAll` não mudam.
- `docs/tech/control-ir.md` — **no-change**: a recusa nova do lowering é despacho de tipo
  em `lower_instances._get`, fora da IR de controle.
- `docs/tech/mcp.md` — **no-change**: a flag `site` da tabela de primitivas não altera
  ferramentas, envelopes ou o índice do MCP.
- `docs/tech/thir.md` — **no-change**: o contrato THIR v1 não muda; só o snapshot ganhou
  as entradas dos três casos novos.

<!-- triaged: da3ebdc -->

## 2026-12-12 — checker/P0 (#504)

- `docs/tech/f4-emissor.md` — **updated**: medição P0.2 (448/454 = 319 emitidos + 129
  front-end, 6 recusas, 31/31, 0 divergências) e a migração do corpus para atribuição
  definitiva/`T?`; o fixture de construtos usa `T?`/valor inicializado.
- `docs/tech/control-ir.md` — **no-change**: a IR de controle não mudou na onda.
- `docs/tech/python-coverage.md` — **no-change**: o ratchet e a configuração de cobertura
  não mudaram; o texto da página continua verdadeiro.
- `docs/tech/thir.md` — **no-change**: o contrato já declara `storage_ty` em todo `TExpr`;
  a mudança é o snapshot (tipos de literal publicados), não o schema.

<!-- triaged: a942a19 -->

## 2026-12-12 — fechamento da P0: gates do dev

Intervalo: `a942a19..e4d48b7e` (fechamento da P0: #559, #562 e #563).

- `docs/decisoes.md` — **updated**: as linhas do ADR-0174/0175 registram a emenda de
  2026-12-12 (blocos de topo, defaults de interface e aliases de tipo) e o `E4001` de
  #411 como defesa, não como destino de um slot com atribuição provada.
- `docs/tech/control-ir.md` — **no-change**: a IR de controle não mudou; a alteração em
  `lower_enums.py` é só a anotação de cobertura do caminho `Any` que o checker recusa
  desde #512.
- `docs/tech/thir.md` — **no-change**: o contrato não mudou; o manifesto do THIR foi
  regravado pelo `enums.lx` (caso do corpus), não pelo schema.

<!-- triaged: e4d48b7e -->

## 2026-12-13 — A0 (#564) e fechamento da triagem da fatia 0

Intervalo: `e4d48b7e..1a74fbf5` + este PR.

- `docs/spec/garantias.md` — **no-change**: gerado do manifesto; a contagem do corpus
  não mudou (460) e o `enums.lx` só ganhou um caso de cobertura interno.
- `docs/tech/control-ir.md` — **no-change**: a IR de controle não mudou; a alteração da
  fatia 0 em `lower_enums.py` foi só anotação de cobertura.
- `docs/tech/thir.md` — **no-change**: o contrato não mudou; o manifesto foi regravado
  por um caso do corpus.
- `docs/spec/semantica.md`, `docs/adr/0175-atribuicao-definitiva-de-globais.md`,
  `docs/decisoes.md` — **updated**: o default de interface só lê globais declarados
  antes da interface; o `E3003` de declaração posterior é fatal (#564).

<!-- triaged: 1a74fbf5 -->

## 2026-12-13 — A1 (#524, ADR-0176)

Intervalo: `fce43f59..HEAD` + este PR.

- `docs/spec/erros.md` — **no-change**: catálogo gerado; o `E3003` de #564 já usa o texto do
  código e a mensagem nova é específica do site, não uma entrada nova.
- `docs/spec/garantias.md` — **no-change**: gerado do manifesto; corpus e níveis não
  mudaram.
- `docs/spec/semantica.md`, `docs/decisoes.md`, `docs/adr/0176-interseccao-de-interfaces.md`
  e `docs/adr/README.md` — **updated**: meet parcial da interseção documentado, com a
  interseção interna pós-freeze na #567.

<!-- triaged: fce43f59 -->

## 2026-12-13 — P1.2 (#520, ADR-0177)

Intervalo: `3fa1a3b0..HEAD` + este PR.

- `docs/spec/semantica.md` — **updated**: exaustividade de `match` por domínio literal
  interno, narrowing por `x == <literal>`/`x != <literal>`, a distinção `Bool` x literal
  singleton e a mensagem `missing <valor>`.
- `docs/adr/0177-dominios-literais-internos.md` + `docs/adr/README.md` — **updated**: ADR
  novo (domínio interno vs `Ty` de superfície, erasure, alternativas), índice.
- `docs/decisoes.md` — **updated**: resumo da decisão.
- `docs/spec/garantias.md`, `docs/tech/test-coverage.md` — **updated**: gerados do
  manifesto; o caso aceito novo move `l6` de 159 para 160 (318 → 319 casos).
- `docs/spec/erros.md` — **updated**: nenhum código de diagnóstico novo (`E3023` continua o
  código da exaustividade), mas as duas linhas do catálogo passam a descrever o domínio
  finito (`missing X`) e o domínio aberto que ainda exige `_`.
- `docs/tech/thir.md` — **no-change**: o contrato do THIR não mudou; só o manifesto
  `tests/thir/manifest.json` foi regravado com o caso novo.
- `loxia/_spec/index.json` — regenerado por `make docs-index`.

<!-- triaged: 3fa1a3b0 -->

## 2026-12-13 — A4 (#521, ADR-0178)

Intervalo: `b41c5b34..HEAD` + este PR.

- `docs/adr/0178-variance-readonly.md` + `docs/adr/README.md` — **novo/proposed**: views
  `readonly` pós-freeze (o gate ADR-0066 e a aprovação humana estão pendentes); a
  implementação fica na #572.
- `docs/decisoes.md` — **no-change**: um ADR `proposed` não entra nas decisões fechadas.
- `docs/spec/semantica.md` — **no-change**: a invariância atual de `List`/`Map` continua
  verdadeira; a view é pós-freeze.
- `docs/tech/thir.md` — **no-change**: o contrato não mudou; o manifesto do THIR ganhou o
  caso do P1.2 (`match_literal_domains.lx`), não um tipo novo.
- `docs/tech/arquitetura.md` — **no-change**: sem implementação nesta fatia.

<!-- triaged: b41c5b34 -->

## 2026-12-13 — fechamento da subonda A

Intervalo: `eccfe1c7..HEAD` + este PR.

- `docs/adr/0178-variance-readonly.md` — **updated**: status `accepted` (aprovação do dono
  do projeto em 2026-12-13; gate ADR-0066 cumprido).
- `docs/adr/README.md` — **updated**: a linha do ADR-0178 passa a `accepted (deferred, #572)`.
- `docs/decisoes.md` — **updated**: a decisão das views `readonly` entrou nas decisões
  fechadas.
- `plano_checker.md` — **updated**: P1.3 com o ADR aceito (implementação #572).
- `docs/tech/arquitetura.md` + `loxia_core/semantics/check_artifacts.py` — **updated**: a
  fronteira vale para a rota de compilação; editor/LSP seguem lendo `checker.types` para
  tooling.
- `docs/tech/f4-emissor.md` — **updated**: o `commit` do ledger é o código pré-squash; o
  digest do manifesto é a prova do corpus no HEAD final.

<!-- triaged: eccfe1c7 -->

## 2026-12-14 — CHK-HRD.3 (#518, instrumentação de tipos)

Intervalo: `3854402c..HEAD` + este PR.

- `docs/tech/arquitetura.md` — **updated**: novo módulo
  `loxia_core/semantics/type_instrumentation.py`, observador do tree-walk e nota sobre a
  instrumentação transiente de debug.
- `tests/AGENTS.md` — **updated**: ratchet da instrumentação (schema, filtro da varredura,
  env var `LOX_TYPE_INSTRUMENT` e como rodar).
- `docs/spec/semantica.md` — **no-change**: a instrumentação é debug e só observa; nenhum
  veredito, diagnóstico, saída ou tipo de superfície mudou.
- `docs/spec/erros.md` — **no-change**: nenhum código de diagnóstico novo (`E4xxx`/catálogo
  intactos).
- `docs/spec/garantias.md` — **no-change**: gerado do manifesto; o corpus não mudou.

<!-- triaged: 3854402c -->

## 2026-12-14 — CI C mais barato

Intervalo: `3854402c..HEAD` + este PR.

- `.github/workflows/ci.yml` — **updated**: `c-surface` e `c-ledger` só rodam quando a
  superfície C muda; no PR a matriz fica com gcc 11/clang 14 e o `c-ledger` roda em push
  para `dev`/`main`; gcc/clang latest ganham `c-surface-latest` no push; o backend nativo
  também é filtrado por caminho; `make c-check` roda sempre no lint.
- `AGENTS.md`, `tests/AGENTS.md`, `Makefile` — **updated**: custos reais do `c-harness`
  (~8–11 min por compilador) e do `c-ledger` (~11–14 min) e a nova política de CI.
- `docs/tech/f4-emissor.md` — **updated**: matriz mínima no PR, latest/ledger em push
  `dev`/`main` e `c-check` sempre no PR.

<!-- triaged: 3854402c -->

## 2026-12-14 — CHK-HRD.8 (#522, benchmark de `--check`)

Intervalo: `40f83a1b..HEAD` + este PR.

- `docs/spec/erros.md`, `docs/spec/garantias.md`, `docs/spec/semantica.md`,
  `docs/tech/mcp.md` e `docs/tech/thir.md` — **no-change**: as mudanças de fonte no
  intervalo são da #518 (instrumentação transiente de debug atrás de
  `LOX_TYPE_INSTRUMENT=1`); nenhum diagnóstico, veredito, semântica, corpus, contrato THIR
  ou superfície MCP mudou, e a #522 acrescenta só um harness local de benchmark.
- `bench/README.md` — **updated**: seção do benchmark de `--check` (caso sintético de 1.500
  funções, schema do baseline, ratchet de 1,35×, alvo local fora do CI).
- `AGENTS.md` — **updated**: comandos `make bench-check`/`bench-check-baseline` e nota do
  ratchet local em §6.
- `CHANGELOG.md` — **updated**: entrada da ferramenta em Adicionado.
- `plano_checker.md` — **updated**: CHK-HRD.8 entregue (resumo, ondas, grafo, DoD e issues);
  `docs/tech/arquitetura.md` — **no-change**: o harness vive em `bench/` e está documentado
  em `bench/README.md`/`AGENTS.md`, sem módulo novo na árvore de arquitetura.
- `docs/tech/python-coverage.md` — **no-change**: o Makefile ganhou só os alvos locais
  `bench-check`/`bench-check-baseline`; `coverage*`, pisos e CI não mudaram.

## 2026-12-14 — soundness do cast de `Any` em container (#579, ADR-0179)

Intervalo: `b8613af9..HEAD` + este PR.

- `docs/spec/semantica.md` — **updated**: a view provisória do cast `Any as List/Map`, a
  recusa de mutação por ela, a invalidação por escrita/chamada e o `E3025` de cast stale.
- `docs/adr/0179-view-de-cast-de-any.md` + `docs/adr/README.md` — **novo/updated**: ADR
  da view provisória, custos e alternativas (witness ADR-0170, `readonly` ADR-0178);
  revisão cobre dispatch virtual, alias não-view/callback/closure, sombreamento de
  função/builtin, `Match` e destructuring, retorno de função/callback e índice de tupla,
  e declara a limitação de alias por campo/objeto e narrowing `is` na #583.
- `docs/decisoes.md` — **updated**: resumo da decisão de #579.
- `docs/tech/arquitetura.md` — **updated**: `CastViewTy` interno, invalidação,
  resumo sintático de efeitos com dispatch virtual/sombreamento e rastreamento de alias
  (`_alias_sets`/`_view_aliases`/`_tuple_provenance`).
- `docs/spec/erros.md` — **no-change**: nenhum código novo; reutiliza `E3025` (`ANY_ACCESS`)
  com mensagem de site.
- `docs/spec/garantias.md` — **no-change**: gerado do manifesto; os níveis e contagens do
  corpus não mudaram (`kernel_strings_errors.lx` continua em `k0` e o caso novo de erro
  não altera o bloco de níveis); `docs/stdlib/*` também ficou idêntico.
- `loxia/_spec/index.json` — **updated**: regenerado por `make docs-index` (o trecho novo de
  cast em `semantica.md` desloca as linhas das seções seguintes).
- `docs/tech/thir.md` — **no-change**: o contrato do THIR não mudou; `CastViewTy` é apagado
  antes dele e o manifesto foi regravado pelo caso migrado.
- `plano_checker.md` — **updated**: nota do achado #579 fechado pelo ADR-0179 no CHK-HRD.3.
- `tests/c_backend/coverage.json` + `manifest.json` — **updated**: medição `FIX579` no commit
  de código `7dfb4b7b` (457/464 idênticos = 322 emitidos + 135 front-end, 7 recusas,
  31/31, 0 divergências); `docs/tech/f4-emissor.md` — **no-change**: o emissor/ABI não
  mudou, só o corpus migrado e `std/json.lx`.

<!-- triaged: b8613af9 -->

## 2026-12-15 — CHK-P1.1 (#519, resumos de efeito de escrita, ADR-0180)

Intervalo: `b8613af9..HEAD` + este PR.

- `docs/spec/semantica.md` — **updated**: chamadas de usuário consultam o resumo
  conservador `escreve_heap` (função pura preserva refino de campo/índice e de
  capturada/global; escritor/desconhecido/valor de função/lambda/callback/construtor/
  override/`Any`/função tardia e iteração de usuário continuam invalidando), além da
  nota de que chamadas puras também não invalidam views de cast.
- `docs/adr/0180-resumos-de-efeito-de-escrita.md` + `docs/adr/README.md` —
  **novo/updated**: ADR da emenda de precisão (reticulado de dois pontos no passe do
  corpo, publicação em `CheckArtifacts.write_effects`, consulta em
  `_call_may_run_user_code`, relação com o resumo de containers do ADR-0179, custo
  medido e ausência de sintaxe/ABI/THIR).
- `docs/decisoes.md` — **updated**: resumo da decisão dos resumos de escrita.
- `docs/tech/arquitetura.md` — **updated**: `CheckArtifacts` com `write_effects` (não
  consumido pelo THIR) e descrição do resumo/o que ele invalida.
- `docs/spec/garantias.md`, `docs/tech/test-coverage.md` — **updated**: gerados do
  manifesto; o caso aceito `pure_method_field_refinement.lx` move `l6` de 160 para 161
  (319 → 320 casos).
- `loxia/_spec/index.json` — regenerado por `make docs-sync` (linhas e texto de
  `semantica.md` deslocados).
- `CHANGELOG.md` e `plano_checker.md` — **updated**: entrada da fatia e CHK-P1.1
  entregue (resumo, ondas, grafo, DoD e issues abertas).
- `docs/spec/erros.md`, `docs/stdlib/index.md`, `docs/stdlib/json.md`,
  `docs/tech/f4-emissor.md` e `docs/tech/thir.md` — **no-change**: nenhum diagnóstico,
  código ou comportamento de stdlib mudou nesta fatia; o ADR-0179 já registrou a nota de
  `std/json.lx`, o emissor/ABI não mudou (só o corpus ganhou o caso novo) e o contrato
  do THIR/schema continua o mesmo, sem `write_effects`.
- `tests/c_backend/coverage.json` + `manifest.json` — **updated**: medição `P1.1` no commit
  de código `0e83fef4` (458/465 idênticos = 323 emitidos + 135 front-end, 7 recusas,
  31/31, 0 divergências); `docs/tech/f4-emissor.md` — **no-change** (emissor/ABI não
  mudou; o corpus ganhou `pure_method_field_refinement.lx`).

<!-- triaged: b8613af9e303a22f94fe508fb713255bd2126545 -->

## 2026-12-15 — CHK-P1.4 (#523, ponto fixo de laço: medido e recusado, ADR-0181)

Intervalo: `b8613af9..HEAD` + este PR (triagem fecha o piso anterior; marcador final no
`origin/dev` atual do clone, `99180685`, que integrou a #519). A fatia é docs-only e mantém a limitação
declarada do ADR-0141: 348 arquivos válidos com 0 erros `E3007`/`E3002` ou refino
perdido atribuível a laço, instrumentação #518 com 0 falhas/`allow = []`, 6 sondas
construídas recusadas (não são corpus) e lower bound de dupla passada no
`synthetic_1500` de ~26,6 ms (~1% do check in-process).

- `docs/adr/0181-ponto-fixo-de-laco.md` + `docs/adr/README.md` — **novo/updated**: ADR
  `rejected` com contexto, decisão de recusa, relatório de medida (corpus/cobertura,
  sondas construídas, laços e custo), consequências, alternativas e critério de
  revisita/reabertura; `docs/adr/0141-soundness-de-fluxo-do-checker.md` — **updated**:
  cabeçalho aponta a reavaliação do ADR-0181 sem mudar a decisão original.
- `docs/decisoes.md`, `CHANGELOG.md` — **updated**: resumo da decisão e entrada docs-only
  da fatia.
- `plano_checker.md` — **updated**: CHK-P1.4 decidida/recusada, ondas (§4), §6, grafo
  (§11), DoD (§13) e tabela de issues (§14).
- `tests/AGENTS.md` — **updated**: contagem de goldens aceitos da varredura de
  instrumentação 274 → 275 (o caso `pure_method_field_refinement.lx` da #519 já estava
  no corpus; correção de número no mesmo commit docs-only).
- `docs/spec/erros.md` — **no-change**: nenhum código/mensagem de diagnóstico mudou;
  commits `0e83fef4`/`a6d0b4b0`/`aaf256d7` só tocaram fluxo/efeitos/views do checker, sem
  catálogo novo; a decisão #523 é docs-only.
- `docs/spec/garantias.md` — **no-change**: gerado do manifesto; níveis/corpus/backend/
  runtime/determinismo não mudaram desde a página; `checker.py` de `0e83fef4` só removeu
  defaults mortos; a fatia não altera o manifesto.
- `docs/spec/semantica.md` — **no-change**: o texto já declara o merge sem fixpoint e a
  limitação do ADR-0141; a recusa do ADR-0181 mantém o comportamento documentado.
- `docs/stdlib/index.md`, `docs/stdlib/json.md` — **no-change**: `aaf256d7` mudou só o
  narrow com `is` em `std/json.lx` (ADR-0179), sem mudança da API pública/documentação
  gerada.
- `docs/tech/f4-emissor.md` — **no-change**: `ec84c291` e `aaf256d7` registraram medição
  F4/manifesto/cobertura; emissor, ABI e superfície C não mudaram.
- `docs/tech/thir.md` — **no-change**: snapshots THIR/LL foram regravados pela formatação
  do golden da #519; schema/contrato THIR inalterados e `write_effects` não entra no THIR.
- `docs/tech/arquitetura.md` — **no-change**: sem módulo/contrato novo; o mapa já
  descreve o fluxo de narrowing e a limitação declarada do ADR-0141.

A integração do merge da #519 (`99180685`) não reabriu nenhuma das páginas acima:
`docs/spec/erros.md`, `docs/tech/f4-emissor.md` e `docs/tech/thir.md` seguem
**no-change** (o catálogo, o emissor/ABI e o schema do THIR não mudaram; o merge apenas
trouxe o já triado na seção #519).

<!-- triaged: 991806854fdec0f48f8691324753481ecd616e3f -->

## 2026-12-15 — #579: view de cast em agregados/retornos (correção de soundness)

Intervalo: `0b3d44f2` + este PR. O `--check` ainda aceitava views de `Any` escondidas em
tupla, união/opcional, `List`/`Map` aninhados ou literais de container/tupla passados a
função escritora e devolvidos por função (`return [xs]`), e o tree-walk morria com `R1000`.
O checker agora propaga/intersecta aliases e chaves de view por esses agregados e literais
de retorno; sem runtime/backend/THIR/ABI, sem diagnóstico novo, sem mudança de corpus ou
snapshots.

- `loxia_core/semantics/checker.py` — **updated**: propagação de alias/view por agregados
  (tupla, união/opcional, literais de container/tupla, retorno) e invalidação no chamador.
- `tests/test_checker.py` — **updated**: regressões locais para tupla/opcional/`List`/`Map`
  aninhados, retorno `return [xs]` e de tupla (índice e destructuring), opcional vindo de
  função, `wrap(strings)` no índice e o recast opcional positivo; a leitura posterior dá
  `E3025`, e mutar o container externo novo de `wrap(boxed)` continua aceito.
- `docs/adr/0179-view-de-cast-de-any.md`, `docs/spec/semantica.md`,
  `docs/tech/arquitetura.md` — **updated**: agregações/literais/retorno entram no alcance
  documentado; retorno de agregado fresco em união/opcional e as limitações de
  campo/objeto/narrowing `is` ficam na #583.
- `CHANGELOG.md` — **updated**: entrada da correção em Corrigido.
- `loxia/_spec/index.json` — regenerado por `make docs-index` (texto de `semantica.md`).
- `docs/spec/erros.md`, `docs/spec/garantias.md`, `docs/tech/f4-emissor.md`,
  `docs/tech/thir.md` — **no-change**: sem código/mensagem de diagnóstico novo, sem
  mudança de níveis/corpus, emissor/ABI ou schema THIR.
- `docs/decisoes.md` — **no-change**: a decisão #579/ADR-0179 e a limitação #583 já estão
  registradas; esta correção apenas amplia a propagação para agregados/literais/retorno.

## 2026-12-15 — fechamento da onda do checker (plano, exceção P1.1 e contagem)

Intervalo: `99180685..a6e0765c` + este PR. O merge da correção #579 (#588, `a6e0765c`) entrou antes deste fechamento; as páginas que ele tocou já estão triadas na seção #579 acima e o marcador final foi avançado.

- `plano_checker.md` — **updated**: fechamento da onda com CHK-P1 decidida (P1.1/P1.2/P1.5
  entregues; P1.3/#572 pós-freeze; P1.4 medida/recusada no ADR-0181), #579 corrigido
  (ADR-0179) e #583 como follow-up; seções entregues removidas, §4/§11/§13/§14 e tabela
  de issues atualizados, CHK-P0 (#504) marcada como fechada.
- `docs/adr/0167-congelamento-do-interpretador-e-cobertura-1-4.md` — **updated**: emenda de
  2026-12-15 registra a exceção pontual aprovada pelo dono para a precisão P1.1 (#519,
  ADR-0180), mantendo a regra geral (mudanças de aceitação seguem pós-freeze/F6; P1.4 foi
  recusada no ADR-0181).
- `docs/spec/garantias.md` — **updated**: nota da exceção aprovada na seção Freeze (sem
  mudança no bloco gerado de níveis/garantias); `loxia/_spec/index.json` — regenerado por
  `make docs-index`.
- `CHANGELOG.md` — **updated**: a varredura de instrumentação passa de 274 para 275 goldens
  aceitos (contagem após o caso `pure_method_field_refinement.lx` da #519).
- `docs/decisoes.md` — **updated**: registra a exceção pontual de P1.1 ao congelamento na
  emenda de 2026-12-15 do ADR-0167; a decisão P1.4/ADR-0181 permanece recusada.
- `docs/spec/erros.md`, `docs/tech/f4-emissor.md`, `docs/tech/thir.md` — **no-change**: os
  merges da #519/#523 não mudaram catálogo de erros, emissor/ABI nem schema do THIR.

<!-- triaged: a6e0765c -->

## 2026-12-15 — globais indisponíveis em corpos diferidos (#574)

Intervalo: `e610ac25..732ace55` + este PR.

- `docs/spec/semantica.md` — **updated**: corpo diferido (função de topo/aninhada,
  método, lambda, default de interface) só enxerga `val`/`var` de topo declarados antes
  da declaração que o contém; global posterior ou da própria declaração é `E3003` fatal.
  Leitura direta no topo antes da declaração continua rebaixável.
- `docs/decisoes.md` — **updated**: emenda #574 do ADR-0175 estende a regra do #564 e
  registra o caso da própria declaração.
- `docs/adr/0175-atribuicao-definitiva-de-globais.md` — **updated**: emenda #574 com o
  escopo (incluindo `val f = fn() => f`) e a fórmula conservadora; a mensagem não diz
  "declared after" para a própria declaração.
- `docs/spec/erros.md`, `docs/spec/garantias.md` — **no-change**: sem código/mensagem
  novo de diagnóstico (reusa `E3003`), sem mudança de níveis/corpus/garantias; é
  hardening do checker.
- `loxia/_spec/index.json` — regenerado por `make docs-index` (texto de `semantica.md`).

<!-- triaged: 732ace55 -->

## 2026-12-15 — modos do checker em enum (#525)

Intervalo: `673bf908..8d8af5f8` + este PR.

- `docs/adr/0142-check-por-fases.md` — **updated**: emenda #525 (CHK-ARQ.2) com a matriz
  `CheckMode` (STRICT/RUN/CHECK_GRADUAL/ADVISORY × `any_consistent`,
  `missing_annotation`, `blocking`, `lowerable`), os contextos de cada modo e a
  fronteira com o `defer_lowerable` do pipeline.
- `docs/tech/arquitetura.md` — **updated**: descrição dos quatro modos do checker e
  módulo `check_mode.py` no mapa.
- `docs/decisoes.md` — **updated**: registra a decisão #525.
- `docs/spec/erros.md`, `docs/spec/garantias.md`, `docs/spec/semantica.md`,
  `docs/tech/f4-emissor.md`, `docs/tech/mcp.md`, `docs/tech/test-report.md`,
  `docs/tech/thir.md` — **no-change**: refactor interno sem mudança de comportamento
  (snapshot de diagnósticos idêntico, corpus e garantias inalterados), sem contrato
  THIR/emissor/ABI, MCP ou relatório de testes novos.

<!-- triaged: 8d8af5f8 -->

## 2026-12-15 — resultado puro do checker e borda de diagnóstico (#526)

Intervalo: `7cecce15..be4df8b7` + este PR.

- `docs/tech/arquitetura.md` — **updated**: `check_result.py` e `check_report.py` no mapa,
  o checker como kernel sem `ErrorReporter` e a borda que aplica `CheckMode`/`werror`/
  `defer_lowerable` (CHK-ARQ.3).
- `docs/tech/thir.md` — **updated**: a engine entrega `result.artifacts` do `CheckResult`
  ao `build_thir`.
- `docs/spec/erros.md`, `docs/spec/garantias.md`, `docs/spec/semantica.md`,
  `docs/tech/f4-emissor.md`, `docs/tech/mcp.md`, `docs/tech/test-report.md` — **no-change**:
  refactor interno sem mudança observável (snapshot de diagnósticos idêntico, corpus e
  garantias inalterados), sem código/mensagem de diagnóstico novo, sem mudança no
  emissor/ABI, MCP ou relatório de testes.
- Sem ADR novo: refactor interno sem consequência externa, conforme o critério do
  [`docs/adr/README.md`](adr/README.md).

<!-- triaged: be4df8b7 -->

## 2026-12-15 — checker em módulos por juízo (#527)

Intervalo: `06df8ec7..dd200c81` + este PR.

- `docs/tech/arquitetura.md` — **updated**: mapa do pacote `loxia_core/semantics/checker/`
  (fachada, kernel, contrato, apoio e juízos `program`/`stmt`/`expr`/`call`/`class_`/
  `enum_`/`lambda_`) e descrição do kernel puro dividido por juízo (CHK-ARQ.4).
- `docs/tech/python-coverage.md` — **updated**: o ratchet agora lista os pisos dos módulos
  do pacote `checker/` em vez do antigo `checker.py`.
- `docs/spec/erros.md`, `docs/spec/garantias.md` — **updated** apenas no `sources:` para o
  glob `loxia_core/semantics/checker/**`; comportamento inalterado.
- `docs/adr/*.md` (47 arquivos) — **updated** só nos links/menções ao caminho antigo
  `checker.py`, agora apontando para o pacote `checker/`; decisões históricas inalteradas.
- `docs/spec/semantica.md`, `docs/decisoes.md` — **no-change**: extração mecânica sem
  mudança de regra, diagnóstico ou contrato; snapshot de diagnósticos idêntico.
- Sem ADR novo: refactor interno sem consequência externa, conforme o critério do
  [`docs/adr/README.md`](adr/README.md).

<!-- triaged: db53b867 -->

## 2026-12-15 — mapa de módulos do checker e regra dos três lugares (CHK-DOC.4, #542)

Intervalo: `96543c4c` + este PR.

- `docs/tech/arquitetura.md` — **updated**: seção `## Checker` com o fluxo
  resolver → kernel → `CheckResult` → borda/THIR, o dono de cada juízo, o mapa de módulos e
  a regra dos três lugares para nó novo (CHK-DOC.4).
- `tests/test_checker_modules.py` — **updated**: cobra que todo módulo do pacote
  `loxia_core/semantics/checker/` esteja no mapa de `arquitetura.md` e que a regra dos três
  lugares continue publicada.
- `plano_checker.md` — **updated**: CHK-DOC.4 entregue; DOC.1–DOC.3 restantes e estado das
  entregas #574/#525/#526/#527 registrado.
- `docs/spec/semantica.md`, `docs/spec/erros.md`, `docs/spec/garantias.md`,
  `docs/decisoes.md`, `docs/tech/f4-emissor.md`, `docs/tech/thir.md`,
  `docs/tech/mcp.md`, `docs/tech/test-report.md` — **no-change**: documentação de
  arquitetura interna e teste anti-drift; nenhuma regra, diagnóstico, contrato
  THIR/emissor ou saída mudou.
- Sem ADR novo: documentação de arquitetura interna sem decisão nova.

<!-- triaged: 96543c4c -->

## 2026-12-16 — #583: view de cast por campo/objeto, `is` e agregado opcional

Intervalo: `8e5b2cab` + este PR. O follow-up do ADR-0179 fecha os três canais que ainda
deixavam `--check` limpo com erro de tipo posterior no tree: view/alias escondida em
agregado fresco devolvido como união/opcional, chamada escritora alcançando um objeto cujo
campo recebeu a view/alias e views guardadas em campos. O checker materializa views
aninhadas em chaves internas do binding, rastreia campos por declaração (valendo por
cópias/instâncias/métodos) e marca objetos que receberam view/alias em binding, campo ou
chamada como possíveis portadores; escritas/chamadas preservam views de caminho como
stale em vez de apagá-las. Sem runtime/backend/THIR/ABI, sem diagnóstico novo, sem
mudança de corpus ou snapshots.

- `loxia_core/semantics/checker/views.py`, `model.py`, `expr.py`, `call.py`, `stmt.py`,
  `base.py`, `flow_checks.py`, `contract.py` — **updated**: proveniência aninhada
  (`_PatternSource.element`/`stale`), materialização/refresh de views internas, views de
  campo por declaração (`_field_view_states`), leitura stale de índice/campo, grupos no
  caminho de refinamento, alias de objeto via `_alias_carrier_keys` e invalidação de
  membros que marca views de caminho como stale.
- `tests/test_checker.py` — **updated**: regressões locais para campo/objeto (com e sem
  chamada escritora), narrowing `is` de `List`/`Map`, agregados frescos opcionais
  (tupla/`List`), view escrita em `this`/construtor/cópia/campo-a-campo, agrupamento no
  receptor, chamada escritora/nativa e leitura antes da mutação para campo/opcional.
- `docs/adr/0179-view-de-cast-de-any.md`, `docs/spec/semantica.md`,
  `docs/tech/arquitetura.md`, `docs/decisoes.md`, `plano_checker.md` — **updated**: as
  limitações e a regra de alias por campo/objeto/`is`/agregado fresco opcional saem de
  #583 e passam a descrever o rastreamento atual; o witness do ADR-0170/#386 continua o
  fechamento geral.
- `CHANGELOG.md` — **updated**: entrada da correção em Corrigido.
- `loxia/_spec/index.json` — regenerado por `make docs-index` (texto de `semantica.md`).
- `docs/spec/erros.md`, `docs/spec/garantias.md`, `docs/tech/f4-emissor.md`,
  `docs/tech/thir.md` — **no-change**: sem código/mensagem de diagnóstico novo, sem
  mudança de níveis/corpus, emissor/ABI ou schema THIR.

<!-- triaged: 8e5b2cab -->

## 2026-12-17 — representação num leaf único e primitivos com testemunha única (#528/#530)

Intervalo: `aec5c5f6..HEAD` + este PR.

- `docs/tech/arquitetura.md` — **updated**: leaf `loxia_core/representation.py`, tabelas
  geradas `runtime/representation_gen.h`/`loxia_core/thir_eval/representation_gen.lx`,
  regra de comparar `Ty` por `==`/`!=` fora de `frontend/ty.py` e o lint AST
  `tests/test_ty_identity.py` (CHK-ARQ.5/ARQ.7).
- `runtime/AGENTS.md`, `runtime/README.md` — **updated**: `representation_gen.h` e
  `gen_representation.py` (`make representation`, incluído em `make regen`).
- `plano_checker.md` — **updated**: CHK-ARQ.5 (#528) e CHK-ARQ.7 (#530) entregues; restante
  da onda 4 e tabela de issues abertas ajustados.
- `docs/spec/semantica.md`, `docs/spec/erros.md`, `docs/spec/garantias.md`,
  `docs/decisoes.md` — **no-change**: refactor interno sem sintaxe, diagnóstico, contrato
  THIR/ABI ou nível de corpus; snapshot de diagnósticos idêntico. A única mudança
  observável (mapeamento de `class_object` no avaliador THIR) foi fechada no follow-up
  abaixo.
- Sem ADR novo na entrega original; a correção do `ClassObjectTy` em assinatura entrou como
  emenda do ADR-0147 no follow-up.

<!-- triaged: aec5c5f6 -->

## 2026-12-17 — converge do #597: `ClassObjectTy` em assinatura (`O<id>`)

Intervalo: `8b4b0142..HEAD` + este PR.

- `runtime/lox_runtime.h`, `runtime/objects.c`, `runtime/gen_representation.py`,
  `runtime/representation_gen.h`, `loxia_core/backend/lower_class_codegen.py`,
  `loxia_core/c_backend/c_type.lx` — **updated**: `ClassObjectTy` em assinatura de função
  usa o kind interno `-6` (`O<id>`, ponteiro/rep 5), distinto de instância (`C<id>`); o
  backend Python, o emissor C e o parser/igualdade/atribuição/matcher do runtime o
  representam, corrigindo `f is fn() -> Any` (antes o backend emitia `X`/`Never` e o
  nativo divergia do tree-walk).
- `tests/cases/fn_class_object_return.lx`, `tests/corpus_manifest.py` — **updated**: caso
  diferencial de regressão (`is` falso e `as` `R1011` alinhados nos motores).
- `tests/test_representation.py`, `tests/test_ty_identity.py` — **updated**: matriz das
  tabelas geradas (inclui `class_object`), `<error>` canônico no decode THIR e lint de
  atributos/subscritos de `Ty` sem falso positivo em metadados.
- `docs/adr/0147-valores-de-funcao-assinatura-runtime.md`, `docs/spec/semantica.md`,
  `docs/decisoes.md`, `docs/tech/arquitetura.md`, `docs/tech/f4-emissor.md`, `AGENTS.md`,
  `loxia_core/AGENTS.md`, `CHANGELOG.md` — **updated**: emenda do descritor `O<id>`,
  comportamento de `is`/`as fn` com objeto de classe, mapa de arquitetura/runtime e
  changelog; a entrada anterior do #597 foi corrigida para apontar a mudança observável.
- `docs/spec/erros.md`, `docs/spec/garantias.md` — **no-change**: sem diagnóstico novo ou
  mudança de contrato de erros/níveis; `garantias.md` é regenerado por `make docs-sync` se
  o corpus mudar.
- `tests/c_backend/coverage.json`, `tests/c_backend/manifest.json`,
  `tests/test_c_backend_harness.py`, `docs/tech/f4-emissor.md` — **updated**: medição
  FIX597 (460/467 = 324 emitidos + 136 front-end, 7 recusas, 0 divergências), manifesto de
  digests e pino do slice no teste do ledger.

<!-- triaged: 8b4b0142 -->

## 2026-12-18 — F4 S7e: contratos de runtime/GC no C, evidência S7 e fechamento (#493)

Intervalo: `4686eaf4..8857a2b9` (código em `1a6ac413`, medição em `d7adf8ef`) + este PR.
A S7e fecha a S7 ([#484](https://github.com/loxia-lang/loxia/issues/484)) como fatia de
verificação, sem sintaxe, THIR v2, ABI ou mudança no C emitido/runtime: o harness C ganha
os cinco contratos de heap/GC (com `runtime_flags(heap_bytes=...)` como hook de teste; o
plumbing de produto de `--max-heap` fica na #488), os nove casos de pilha, o rooting em
`-O2` (a varredura conservadora do Boehm basta; `lox_keep` não foi adicionado) e os testes
de determinismo do caminho C (`tests/test_determinism.py`, marcados `backend`). A lacuna
canônica dos testes de recusa vira o `for-in` de iterável de usuário (#462). A medição
única `SLICE=S7` registra **468/475 idênticos = 324 emitidos + 144 front-end, 7 recusas,
31/31, 0 divergências**; o manifesto de digest não mudou em relação a FIX618 porque o C
emitido não mudou. A medição local usou o wrapper de clang para o `libubsan` do sistema
ausente (e silenciou o `unused-but-set-global` novo do clang 23); o CI roda a matriz
gcc 11/clang 14.

- `tests/c_backend_harness.py`, `tests/test_c_backend_harness.py`,
  `tests/test_c_backend.py`, `tests/test_determinism.py`, `tools/c_measure.py` —
  **updated**: `heap_bytes` na chave/diretório do cache de runtime do harness, contratos
  de heap/GC/pilha/rooting no C, emissão/display/determinismo C, fixture canônica de
  recusa (#462) e nota da fatia S7.
- `tests/c_backend/coverage.json` — **updated**: entrada única `S7` (commit `1a6ac413`,
  `corpus_hash` `2bde6100097843e1d2a46b1bdae8bffad522f943862790702ea8876fd9f3df06`).
  `tests/c_backend/manifest.json` — **no-change**: 0 digests alterados.
- `docs/tech/f4-emissor.md` — **updated**: estado S7, tabela de representação de
  módulo/method value e harness, tabela de bloqueados com os 7 donos (#462,
  #388/#403/#413, classe genérica local, captura de função genérica local, `Never`/#513),
  consolidação de S7b/S7c/S7d/follow-ups e medição S7.
- `docs/adr/0171-f4-emite-c.md` — **updated**: emenda S7e (contratos de runtime/GC,
  `lox_keep` dispensado, representação/link consolidados, 7 recusas e medição única).
- `docs/decisoes.md`, `CHANGELOG.md`, `docs/roadmap.md`, `loxia_core/AGENTS.md`,
  `tests/AGENTS.md` — **updated**: resumo da S7e, subconjunto S7, contratos do harness C,
  donos dos bloqueados e estado da S7 no roadmap.
- `docs/plano-de-motores.md` — **updated**: linha da S7 entregue (S7a–S7e) com a
  varredura conservadora (sem `lox_keep`) e a medição S7; `docs/roadmap.md` separa o
  `--max-heap` (#488) da tabela de bloqueados do `f4-emissor`.
  `tests/test_c_backend_harness.py`/`tests/test_determinism.py` — **updated** no converge:
  os contratos de reciclagem/roots/try materializam 140 MiB de `join` sob cap de 128 MiB
  (coleta obrigatória) e a emissão de `std_sets.lx` entra na matriz de seeds; o teste do
  binário é descrito como repetibilidade/independência de `PYTHONHASHSEED`.
- `docs/spec/erros.md`, `docs/spec/garantias.md`, `docs/spec/semantica.md`,
  `docs/stdlib/index.md`, `docs/tech/control-ir.md`, `docs/tech/python-coverage.md`,
  `docs/tech/test-coverage.md`, `docs/tech/thir.md` — **no-change**: a S7e não muda
  diagnósticos, garantias I1–I4, sintaxe/semântica, stdlib, IR de controle, cobertura
  Python, features do corpus ou schema THIR; as alterações recentes de checker que
  tocaram essas fontes não mudaram o contrato observável documentado (ADR-0167/0179/0180
  e as emendas correspondentes já registram as regras).

## 2026-12-18 — F4 S8a: bootstrap stage0 → C0 → stage1 e medição de heap (#627)

Intervalo: `07cbcc74..` + este PR. A S8a fecha o caminho de self-compile do compilador F4
sem parser no compilador, THIR v2 ou ABI nova: `tools/c_bootstrap.py` gera o THIR v2
compacto do compilador (3.896 decls, 518 statements, 33 arquivos; `source_path` relativo),
constrói o stage0 pelo backend Python com cache `c-bootstrap` (chave por estágio, payload,
fontes, heap, flags, toolchain/`cc` e runtime), valida o C0 com gcc/clang, UBSan e
`-O0`/`-O2`, linka o stage1 com o mesmo runtime/teto e exige duas emissões iguais ao digest
do C0. O teto de 1 GiB é só do bootstrap; a medição mostrou 512 MiB falhando no parse do
JSON compacto, 577 MiB ainda falhando e 578 MiB completando; o default de 512 MiB fica
intacto e a política de produto continua na #488. O self-compile não expôs
`E4001`/`E4002` acidental nem C inválido; emissor/runtime/backend Python não mudaram, então
não há `c-measure` da S8a. S8b ainda deve produzir o stage2 e a equivalência sobre o corpus.

- `tools/c_bootstrap.py`, `tests/c_bootstrap_harness.py`, `tests/test_c_bootstrap.py`,
  `loxia/c_backend.py`, `tests/c_backend_harness.py`, `Makefile`, `pyproject.toml`,
  `.github/workflows/ci.yml` — **updated**: bootstrap, cache/identidade, override de heap,
  `make c-bootstrap`, marcador `c_bootstrap` fora de `make check`/CI e reuso de
  `Toolchain`/link.
- `docs/tech/f4-emissor.md`, `docs/adr/0171-f4-emite-c.md`, `docs/decisoes.md`,
  `CHANGELOG.md`, `AGENTS.md`, `tests/AGENTS.md` — **updated**: estado S8a, medição de
  heap/fases, emenda do ADR-0171, comandos/gates e contexto para a S8b.
- `docs/spec/garantias.md` — **no-change**: a alteração de fonte mais recente antes da
  triagem (2801a21b, #618) só adicionou um caso de erro do checker (`COMPILE_ERRORS`), sem
  mudar `LEVELS`, corpus aceito, I1–I4 ou o contrato gerado; o bloco de níveis continua
  correto. A S8a não altera o comportamento observável da linguagem.
- `docs/tech/mcp.md` — **no-change**: a mudança de `pyproject.toml` foi só o `addopts`/marker
  do pytest para excluir `c_bootstrap`; o servidor MCP e o protocolo não mudaram.
- `docs/tech/python-coverage.md` — **updated**: a lista de markers fora da medição passa a
  incluir `c_bootstrap`, como em `make test-fast`; a mudança posterior de `Makefile` em
  7cdcd2f2 foi só comentário, então a página segue correta (**no-change** depois disso).
- `.pre-commit-config.yaml`, `.dsh/skills/lox-testing/SKILL.md`,
  `.dsh/skills/lox-converge/SKILL.md`, `plano_checker.md` — **updated**: o filtro de marker
  do hook pre-push e dos comandos auxiliares também exclui `c_bootstrap`.

## 2026-12-18 — F4 S8b: stage2 e equivalência comportamental (#629)

Intervalo: `a634649a..` + este PR. A S8b completa o bootstrap comportamental do compilador
F4 com o **stage2** e a equivalência stage0 ≡ stage1 ≡ stage2: `tools/c_bootstrap.py`
compila o C emitido pelo stage1 (C1, mesmo digest do C0) com o runtime e o teto de 1 GiB,
cacheia por conteúdo sob `stage=stage2` (C1, payload/fontes, heap, flags, toolchain/`cc`,
runtime, harness e regex) sem compartilhar entrada com o stage1, e exige duas emissões do
digest do C0. A passada de equivalência gera o THIR estrito de cada caso do corpus pelo
caminho de `build --emit=c` e classifica os 144 casos de front-end como `front_end` (135
barrados pelo front estrito sem payload; 9 erros lowerable que chegam ao emissor e recusam
com `E4001`, sem contar como recusa declarada). Compara os três estágios nos canais
C/stdout/stderr/exit nos 331 casos emitidos/recusa (324 emitidos com os digests do
manifesto + 7 recusas declaradas com dono, sem `E4001`/`E4002` acidental; 340 payloads com
os 9 de front-end), mais 10 payloads do bloco de protocolo `E4001`/`E4002` (as variantes
`--diagnostics short` passam a flag ao compilador) e 648 binários (stage1 e stage2 por
emitido) contra o tree nos três canais (I1). O resumo do gate é determinístico (contagens/digests);
RSS/tempo só em `--measure`. Medição local: 475 casos, 324 emitidos, 144 front-end, 7
recusas, 10 payloads, 648 binários, 0 divergências, 31/31, `corpus_hash=2bde6100…`,
digest de equivalência `08ca5737…`; stage2 ~2,63 s (`peak_rss_kb=535512`), equivalência
~125,8 s (`peak_rss_kb=115016`) e `make c-bootstrap` ~3:49 local (18 testes). Emissor, runtime, THIR,
ABI e backend Python não mudaram; o ledger/manifesto da S7 continuam vigentes e não há
`c-measure` da S8b. O fechamento documental e o status final ficam na S8c.

- `tools/c_bootstrap.py`, `tests/c_bootstrap_harness.py`, `tests/test_c_bootstrap.py`,
  `Makefile` — **updated**: stage2/chave de cache própria, equivalência
  do corpus e do bloco de recusa/erro, binários stage1/stage2 vs tree (I1), resumo
  determinístico, `--measure`, timeout do marcador `c_bootstrap` (900 s) e comentários do
  alvo/descrição do marcador.
- `docs/tech/f4-emissor.md` — **updated**: seção de bootstrap com stage2/equivalência,
  evidência local (contagens, digests, RSS/tempo) e seção S8b no histórico.
- `docs/adr/0171-f4-emite-c.md` — **updated**: emenda S8b (stage2, cache, equivalência,
  evidência; sem decisão nova de linguagem).
- `docs/decisoes.md`, `CHANGELOG.md`, `AGENTS.md`, `tests/AGENTS.md` — **updated**: resumo
  da S8b, entrada de changelog, contexto de comandos/gates e do harness F4.
- `docs/tech/mcp.md` — **no-change**: nenhum arquivo do MCP ou do protocolo mudou.
- `docs/spec/garantias.md` — **no-change**: nenhum comportamento observável da linguagem,
  corpus, `LEVELS`/`PENDING`, I1–I4 ou contrato gerado mudou; a S8b é tooling de bootstrap.
- `docs/tech/python-coverage.md` — **updated**: registra que o alvo `make c-bootstrap`
  (S8b, stage2/equivalência) é local e segue fora da medição de cobertura.

<!-- triaged: a634649a -->

## 2026-12-18 — F4 S8c: evidência de fechamento, docs e status final (#631)

Intervalo: `572e6926..` + este PR. A S8c fecha a S8 ([#626](https://github.com/loxia-lang/loxia/issues/626))
como fatia de evidência, sem mudança de emissor, runtime, THIR, ABI ou backend Python.
Re-verificação local no estado merged de S8a/S8b (`dev` em `572e6926`, árvore idêntica ao
tip da branch da S8b): `uv run python tools/c_bootstrap.py --measure` reproduziu o payload
`2f484ba0…` (3.896 decls, 518 statements, 33 arquivos), C0/C1/stage1/stage2 `36eec694…`
(6.130.202 bytes), `stage1 stage1-repeat stage2 stage2-repeat O0 ubsan` e a suíte de
equivalência classificando **475 casos = 324 emitidos + 144 front-end + 7 recusas
declaradas** (estágios comparados nos 331 emitidos/recusa, 340 payloads, e em 10 payloads
de protocolo), 648 binários, 31/31 construtos, 0 divergências (`corpus_hash=2bde6100…`, digest
`08ca5737…`); medição volátil: stage0 ~10,19 s/`peak_rss_kb=710828`, stage2 ~2,77 s/`534400`,
equivalência ~129,49 s/`peak_rss_kb=115092`; `make c-bootstrap` passou 18 testes em
236,38 s locais. O default de 512 MiB fica intacto (teto de 1 GiB só do bootstrap; a #488
é dona da política/plumbing de heap); o ledger/manifesto da S7 continuam a medição vigente
(468/475 = 324 emitidos + 144 front-end, 7 recusas, 31/31), sem `c-measure`/`c-harness` da
S8c. O G3/G4/G5 seguem abertos; a S9 ([#632](https://github.com/loxia-lang/loxia/issues/632))
assume os portões finais e a #338 fecha só no G5.

- `docs/tech/f4-emissor.md` — **updated**: estado S8 final, re-verificação da S8c,
  medição, status final G3/G5, hand-off para S9 e histórico de S8c.
- `docs/adr/0171-f4-emite-c.md` — **updated**: emenda S8c (fechamento/evidência/status, sem
  decisão nova de linguagem).
- `docs/decisoes.md`, `CHANGELOG.md`, `docs/roadmap.md`, `docs/plano-de-motores.md` —
  **updated**: resumo da S8c, fila Now/estado da S9, tabela S8/S9 entregue/aberta com a
  evidência e o default de 512 MiB.
- `AGENTS.md`, `loxia_core/AGENTS.md`, `tests/AGENTS.md`, `Makefile`, `pyproject.toml` —
  **updated**: descrição do marcador `c_bootstrap` (S8), comandos/gates e contexto final do
  bootstrap e do hand-off S9; a descrição do marcador foi corrigida de S8a para S8.
- `docs/tech/python-coverage.md` — **updated**: alvo `c_bootstrap` da S8 referenciado como
  local e fora da medição.
- `docs/spec/erros.md`, `docs/spec/garantias.md`, `docs/spec/semantica.md`,
  `docs/stdlib/index.md`, `docs/tech/control-ir.md`, `docs/tech/test-coverage.md`,
  `docs/tech/thir.md` — **no-change**: S8c é evidência/documentação; sem comportamento
  observável, corpus, diagnósticos, garantias I1–I4, stdlib ou schema THIR.
- `docs/tech/mcp.md` — **no-change**: a mudança de `pyproject.toml` foi só a descrição do
  marcador `c_bootstrap`; o servidor/protocolo MCP não mudou.

<!-- triaged: 572e6926 -->

## 2026-12-18 — F4 S9-634: slot `Any` com atribuição definitiva no emissor C (#634)

Intervalo: `552defe8..` + este PR. O emissor C alinha-se ao lowering de referência depois
de #512: `var x: T` sem inicializador continua um slot `Any` (zero `nil`), mas não nasce
mais marcado com `uninitializedAny`; o checker prova a atribuição definitiva (`E3029`) em
todos os escopos e a leitura tipada desembala pelo `ty` de fluxo (I4) sem `E4001`. A marca
defensiva só escala em cópia/atribuição e nunca limpa (#412); `T?`/`Any` seguem dinâmicos.
`local_any_slot_assigned_typed_use.lx` e `definite_assignment_block_interface.lx` saem de
`DECLARED_REFUSALS`; o converge estendeu o alinhamento a globais de topo (`var g: Int;
g = 5; take(g)`) e à redeclaração global, com regressão no C harness e emenda no
ADR-0174, e paralelizou a classificação do `c-measure` (`--jobs`, default min(8, CPUs)).
Medição única: **470/475 idênticos = 326 emitidos + 144 front-end, 5
recusas, 31/31, 0 divergências** (`corpus_hash=2bde6100…`); bootstrap com payload
`bab9a4b3…`, C0/C1/stage1/stage2 `ed755255…` (6.130.623 bytes), 475 casos = 326 emitidos +
144 front-end + 5 recusas, 652 binários, 10 payloads de protocolo e digest de equivalência
`5cddcf13…`.

- `docs/tech/f4-emissor.md` — **updated**: estado S9-634, tabela de bloqueados (5
  recusas), subset declarado, medição e evidência do bootstrap.
- `docs/adr/0171-f4-emite-c.md` — **updated**: emenda S9-634 (slot `Any` com atribuição
  definitiva, sem THIR v2/ABI/sintaxe/regra de tipo nova).
- `docs/adr/0174-atribuicao-definitiva-de-locais.md` — **updated**: emenda #634 (o
  lowering C desembala a leitura tipada também em globais; `E4001` deixa de ser destino de
  slot com atribuição provada).
- `docs/decisoes.md`, `docs/roadmap.md`, `docs/plano-de-motores.md`, `CHANGELOG.md`,
  `loxia_core/AGENTS.md` — **updated**: resumo da S9-634, contagens/digests, status da S9
  e da triagem #413.
- `tests/test_c_bootstrap.py`, `tests/test_c_backend_harness.py`, `tools/c_bootstrap.py`,
  `tools/c_measure.py`, `tests/c_backend/coverage.json`, `tests/c_backend/manifest.json` —
  **updated**: `DECLARED_REFUSALS`, contagens/digests fixados, último slice do ledger e
  manifesto de digest (dois casos novos e quatro digests alterados pela leitura tipada que
  passou a desembalar), regressão do global no harness e classificação paralela do
  `c-measure`.
- `tests/oracle/frontend.json`, `tests/thir/manifest.json` — **updated** (`make
  oracle-update`, `make thir-snapshot`): snapshots do comentário corrigido em
  `local_any_slot_assigned_typed_use.lx`.
- `docs/tech/mcp.md` — **no-change**: stale por `pyproject.toml` do S8c (descrição do
  marcador `c_bootstrap`); o servidor/protocolo MCP não mudou na S9-634.
- `docs/spec/*`, `docs/tech/thir.md`, `docs/stdlib/*` — **no-change**: nenhum
  comportamento observável da linguagem, THIR v2, corpus, diagnósticos ou stdlib mudou;
  a S9-634 é do emissor C e do bootstrap.
- `docs/tech/python-coverage.md` — **no-change**: nenhum alvo de cobertura mudou.

<!-- triaged: 552defe8 -->

## 2026-12-19 — F4 S9-462: `for-in` de iterável de usuário no emissor C (#462)

Intervalo: `698211dc..` + este PR. O emissor C implementa `for-in` sobre iterável de
usuário (`iter()`/`next() -> T?`) pelo tipo estático publicado no THIR: payload opcional
desembalado por `optionalPlainValue` sem panic, slot/célula por iteração, `break`/`continue`
com os labels do laço e call site no token do binding (igual ao tree). O lowering Python de
referência ganhou a pilha de laço que faltava em `_for_instance` (correção de regressão para
`break`/`continue`). `user_iterator.lx` e `std_iter.lx` saem de `DECLARED_REFUSALS`; a
lacuna canônica dos testes de recusa passa a ser `local_generic_class.lx` (#636). Medição
única: **472/475 idênticos = 328 emitidos + 144 front-end, 3 recusas, 31/31, 0
divergências** (`corpus_hash=2bde6100…`), regravação do manifesto de digest com os dois
casos novos; bootstrap com payload `7a000f39…` (3.913 decls, 519 statements, 33 arquivos),
C0/C1/stage1/stage2 `98583304…` (6.171.609 bytes), 475 casos = 328 emitidos + 144 front-end
+ 3 recusas, 656 binários, 10 payloads de protocolo e digest de equivalência `223b7fe1…`.
Sem THIR v2, ABI, sintaxe ou regra de tipo nova; `docs/spec/` sem mudança observável.
O converge achou que `next() -> Int | String | Nil` (união escalar nilável colapsada na
caixa `Any`) emitia dois `goto` num terminador (`E4002` interno) e não encerrava no `nil`;
o emissor passou a checar `LOX_TAG_NIL` e manter a caixa, com regressão no fixture focado
(que também ganhou `try`/`finally` e o caso de erro dentro de `next()`, pinando o call site
no token do binding).

- `docs/tech/f4-emissor.md` — **updated**: seção S9-462, tabela de bloqueados (3
  recusas), lacuna canônica e evidência de bootstrap.
- `docs/adr/0171-f4-emite-c.md` — **updated**: emenda S9-462 (`for-in` de iterável de
  usuário no emissor C e correção de regressão do lowering Python).
- `docs/decisoes.md`, `docs/roadmap.md`, `docs/plano-de-motores.md`, `CHANGELOG.md`,
  `loxia_core/AGENTS.md`, `tests/AGENTS.md` — **updated**: resumo da S9-462,
  contagens/digests, bloqueados restantes e lacuna canônica.
- `tests/test_c_bootstrap.py`, `tests/c_backend/coverage.json`,
  `tests/c_backend/manifest.json` — **updated**: contagens/digests do bootstrap, entrada
  S9-462 do ledger e os dois digests novos do manifesto.
- `tests/test_c_backend_harness.py`, `tests/test_c_backend.py`, `tests/test_backend.py`,
  `tests/c_backend/user_iterable_control.lx`, `tools/c_bootstrap.py`,
  `tools/c_measure.py` — **updated**: cobertura do iterável de usuário, regressão de
  `break`/`continue` no backend Python, recusa canônica local e notas da fatia.
- `docs/spec/garantias.md` — **no-change**: nenhum contrato I1–I4, corpus ou
  comportamento observável da linguagem mudou; a fatia é do emissor C, do teste e da
  correção de regressão do lowering congelado.
- `docs/tech/control-ir.md`, `docs/tech/thir.md` — **no-change**: o fix de
  `_for_instance` usa o IR de controle existente e não altera o schema nem o contrato do
  THIR.

<!-- triaged: 698211dc -->

## 2026-12-19 — F4 S9-635: `Never` representado no emissor C (#635)

Intervalo: `f8747d53..` + este PR. O emissor C representa o tipo bottom `-> Never`
(contrato raise-only, #513) sem THIR v2, ABI, sintaxe ou regra de tipo nova: `cTypeOf`
mapeia `Never` para `neverType()` (`void` com kind distinto `never`), a chamada a uma
função `-> Never` termina o bloco com `/* never returns */` (sem valor de retorno nem
fluxo posterior, com o call site do `raise` preservado — R1010 no sítio do `raise`,
trace `at boom`), `emitVarStmt` emite uma referência `(void)` ao slot em vez da escrita
quando o inicializador é `Never` (o `uses` do corpo cobre só locais; um global sem
leitura cairia em `-Werror=unused-variable`) e `coerce` devolve o zero da representação alvo. O tipo `Never` usa a caixa dinâmica como placeholder inerte de armazenamento em slots/parâmetros/campos genéricos; todos os emissores de chamada (closure, método, interface, genérico e opcional) terminam o bloco e devolvem `never`, `coerce` devolve o zero da representação alvo e os consumidores (atribuição/retorno/argumento/campo, builtins, controle, match e indexação) propagam a divergência sem inventar valor nem emitir C inválido. Os caminhos ficam pinados por `never_edges.lx` (45 cenários capturados, incluindo método/interface/genérico/lambda, parâmetros/campos `Never`, `Box[Never]`, builtins e controle), `never_global_inferred.lx` e `never_global_annotated.lx`; `never_nested_call.lx` pina a divergência aninhada.
`never_raise.lx` sai de `DECLARED_REFUSALS` e emite idêntico ao tree nos três canais
(C do stage1/stage2, `-O0`/`-O2`/UBSan); o fixture focado `never_nested_call.lx` pina a
divergência aninhada. A aresta `Never?`/callee opcional é coberta por `never_edges.lx`. Medição única: **473/475 idênticos = 329 emitidos +
144 front-end, 2 recusas, 31/31, 0 divergências** (`corpus_hash=2bde6100…` — o fixture
fica em `tests/c_backend/`, fora do hash do corpus); bootstrap com payload `adfcd056…`
(3.955 decls, 527 statements, 33 arquivos), C0/C1/stage1/stage2 `6e989f4d…`
(6.386.927 bytes), 475 casos = 329 emitidos + 144 front-end + 2 recusas, 658 binários,
10 payloads de protocolo e digest de equivalência `5a62e7fa…`. As recusas declaradas
caem de 3 para 2 (classe genérica local #636 e captura de função genérica local #637).
O backend Python congelado de `run` continua recusando o tipo com `E4001` até o G3
(ADR-0173); `never_raise.lx` segue `PENDING`.

- `docs/tech/f4-emissor.md` — **updated**: estado S9-635, tabela de bloqueados (2
  recusas), seção de medição e evidência do bootstrap.
- `docs/adr/0171-f4-emite-c.md` — **updated**: emenda S9-635 (`Never` representado no
  emissor C, sem THIR v2/ABI/sintaxe/regra de tipo nova).
- `docs/decisoes.md`, `docs/roadmap.md`, `docs/plano-de-motores.md`, `CHANGELOG.md`,
  `loxia_core/AGENTS.md`, `tests/AGENTS.md` — **updated**: resumo da S9-635,
  contagens/digests e recusas restantes.
- `tests/test_c_bootstrap.py`, `tools/c_bootstrap.py`, `tools/c_measure.py`,
  `tests/corpus_manifest.py`, `tests/test_c_backend_harness.py`,
  `tests/c_backend/never_nested_call.lx`, `tests/c_backend/coverage.json`,
  `tests/c_backend/manifest.json` — **updated**: `DECLARED_REFUSALS` (2), contagens e
  digests fixados do bootstrap, entrada S9-635 do ledger, manifesto de digest,
  regressão do harness (`never_raise` + fixture aninhado) e nota da fatia.
- `docs/spec/garantias.md` — **no-change**: `never_raise` segue `PENDING` (o backend
  Python congelado de `run` ainda recusa `-> Never` com `E4001`); a filiação de
  `LEVELS`/`PENDING`/`NEGATIVE` não mudou e `make levels` reproduz a página.
- `docs/tech/control-ir.md` — **no-change**: a fatia usa a API de blocos/terminadores
  existente (`terminate`), sem construto novo de IR; o commit sinalizado é o fix
  `_for_instance` da S9-462, já triado como no-change.
- `docs/tech/test-coverage.md` — **no-change**: a única mudança nas fontes é o
  comentário em `tests/corpus_manifest.py`; a cobertura de features não mudou
  (`never_raise` continua `PENDING`).

<!-- triaged: f8747d53 -->

## 2026-12-22 — F4 G3a: caminho C de produto em dark launch (#648)

Intervalo: `4cb83676..db2024f4`. O G3a extrai o link de runtime, o `BackendError` e a
detecção de regex do `loxia_core/backend/**` (que congela no G3b) para módulos fora do
congelamento (`native_link`, `build_error`, `thir_uses`) e entrega o caminho C de produto
`exe`/`obj` em dark launch (`backend="product"` no engine; o default segue `reference`).
Nenhuma mudança observável de CLI, emissor C, runtime, THIR, ABI ou default de heap; o
stage0 do compilador e o avaliador THIR ficam pinados explicitamente ao lowering Python
de referência.

- `docs/tech/arquitetura.md` — **updated**: mapa dos novos módulos e do `driver.py`
  reduzido ao lowering Python de referência.
- `docs/tech/f4-emissor.md` — **updated**: a lista de unidades do build passa a citar
  `native_link.runtime_sources(regex)`.
- `docs/spec/erros.md` — **no-change**: o catálogo e as mensagens de `E4001`/`E4002`/
  `E4004` não mudaram; só a classe de erro foi extraída do backend congelável.
- `docs/spec/garantias.md` — **no-change**: nenhum contrato de linguagem, corpus,
  default ou orçamento mudou; o caminho C de produto é interno e ainda não é o default.
- `docs/tech/mcp.md` — **no-change**: o transporte/envelope do MCP não depende da
  extração de runtime; `cli_commands` só ganhou a identidade de backend nas flags de
  cache do `run`.
- `docs/tech/test-coverage.md` — **no-change**: os testes novos cobrem o caminho C de
  produto em dark launch, sem nova feature/referência golden de linguagem.
- `docs/tech/thir.md` — **no-change**: o schema/modelo do THIR não foi tocado; a decisão
  de regex sobre o THIR só mudou de módulo.

<!-- triaged: db2024f4 -->

## 2026-12-22 — F4 G3a converge: robustez do caminho C e testes (#648)

Intervalo: `db2024f4..0293c7f2`. O converge apontou falhas de borda no dark launch:
exceções de link (incluindo `NativeError` do regex) agora viram `E4002` pelo reporter;
exit não-65 do compilador normaliza para exit 65 com diagnóstico interno; falha de
`mkstemp` do `.c`/do sink JSON ou de escrita parcial do payload é tratada; fechar o fd
do C também é guardado; `backend="product"` recusa `--emit` fora de `exe`/`obj` (inclusive
`thir`); os testes cobrem canais `short`/`json`/`json-lines`, falhas internas,
determinismo e uma varredura `slow` dos casos `LEVELS` do corpus (318 casos sem
`# requires: rust`) contra o tree nos três canais.

- `docs/tech/f4-emissor.md` — **updated**: a frase do link aponta
  `native_link._link_objects` (o símbolo `driver._link` foi extraído no G3a).
- `docs/spec/erros.md` — **no-change**: os códigos/mensagens (`E4001`/`E4002`/`E4004`)
  não mudaram; o fix só garante que falha interna do caminho C produza `E4002` em vez
  de traceback/envelope vazio.
- `docs/tech/thir.md` — **no-change**: o schema/modelo do THIR não foi tocado; a
  varredura de corpus e os testes de produto não alteram o contrato tipado.

<!-- triaged: 0293c7f2 -->
