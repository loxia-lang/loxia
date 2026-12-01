# ADR-0166 — `term`: tamanho, raw mode e leitura de bytes no kernel

- **Status:** accepted (2026-11-30)
- **Data:** 2026-11-30
- **Decisores:** Cassio Dalla (dono do projeto) e agente (DSH)
- **Relacionados:** [ADR-0071](0071-primitivas-de-runtime.md) (kernel),
  [ADR-0123](0123-orcamento-do-kernel-por-grupo.md) (orçamento),
  [ADR-0112](0112-mcp-servidor-stdio.md) (sandbox),
  [ADR-0128](0128-contrato-de-motores.md) (camadas),
  [ADR-0125](0125-bytes-tipo-binario.md) (`Bytes`),
  [ADR-0165](0165-ciclos-de-import.md) (imports),
  issue [#295](https://github.com/loxia-lang/loxia/discussions/295) (TUI)
- **Implementação:** `loxia_core/execution/primitives.py` (`term.*`),
  `loxia_core/execution/term_runtime.py`, `runtime/term.c`,
  `loxia_core/thir_eval/call.lx`, `std/term.lx`, `tests/test_term.py`

## Contexto

O T0 do `loxia-tui` é headless: ele desenha, mas não lê teclado, não entra em raw mode e
não sabe o tamanho do terminal. O T1 precisa de três coisas que a linguagem não alcança:
um `ioctl` de tamanho, `termios` para raw mode e uma leitura de bytes com timeout. Elas são
capacidades de SO, não açúcar de stdlib.

O kernel está no teto de **40** primitivas ([ADR-0123](0123-orcamento-do-kernel-por-grupo.md)).
O consumidor é nomeado (`loxia fuzz watch` interativo) e o desenho já foi fechado no
[`loxia-tui`](https://github.com/loxia-lang/loxia-tui/blob/main/docs/design.md):
`term.size`, `term.raw` e `term.read`; o resto do runtime e o parser de entrada são Lox puro.

Sem essa capacidade, o T1 não existe: um app não consegue entrar em raw mode, ler uma tecla
sem bloquear para sempre nem saber quando a janela mudou. O T0 continua funcionando sem ela.

## Decisão

### 1. Três primitivas, grupo `term`, orçamento 43

| Grupo | Hoje | Teto | O que entra |
| --- | --- | --- | --- |
| `term` | 3 | **3** | `size`, `raw`, `read` |
| **total** | **43** | **43** | 40 + 3 |

`KERNEL_BUDGET` sobe de 40 para **43**; `GROUP_BUDGET["term"] = 3`. A tabela única continua
em `loxia_core/execution/primitives.py` e `loxia capabilities --json` publica as três com
`layer: ambient`.

### 2. Assinaturas de baixo nível

```lox
term.size() -> List[Int]
term.raw(enabled: Bool) -> Nil
term.read(timeoutMs: Int, maxBytes: Int) -> Bytes?
```

- `size` devolve `[colunas, linhas]`; fora de um TTY ou se o `ioctl` falhar devolve `[0, 0]`,
  sem erro. O app decide o fallback (80×24) e compara a cada frame; **não** há `SIGWINCH`
  no v1.
- `raw(true)` entra em raw mode idempotente; `raw(false)` restaura e também é idempotente.
  Falha de `tcgetattr`/`tcsetattr` vira `RuntimeError` (`R1000`), catchable; nunca `panic`
  não tratável.
- `read` devolve **bytes crus**, não `String`: o parser Lox decide UTF-8, CSI/SS3 e timeout.
  `Ok`/`nil` são representados pela própria primitiva: `nil` = timeout; `Bytes` vazio = EOF;
  `Bytes` não vazio = dados (pode ser parcial). `timeoutMs >= 0`, `maxBytes > 0`; violação é
  `RuntimeError`.
- Nenhuma das três normaliza, ecoa ou interpreta escape: isso é do pacote.

`std/term.lx` é o invólucro público: converte `RuntimeError` em
`Result[Nil, TermError]`/`Result[Bytes?, TermError]` e documenta a convenção
timeout/EOF. O app pode usar `std.term` em vez da primitiva crua.

### 3. Restore é contrato de runtime, não promessa do app

`runtime/term.c` guarda o `termios` original e instala:

- `atexit(restore)` na primeira entrada em raw mode (cobre `return`, `os.exit`, panic
  `R1000` e `exit(70)`);
- handlers de `SIGTERM`, `SIGHUP` e `SIGQUIT` que restauram e reenviam o sinal com o
  handler default;
- `raw(false)` explícito, chamado pelo `tui.run` no `finally`.

Em raw mode `ISIG` is off, então Ctrl-C chega como byte `0x03` e o parser/runtime decide
sair; `SIGINT` não é usado como cleanup. O handler de sinal não escreve no terminal.

### 4. Sandbox e camadas

As três são `ambient: true` e negadas no `--sandbox` pelo prefixo `term.` (ADR-0112). Elas
ficam fora do corpus I1/I3; os testes usam PTY e entrada fixa, sem imprimir caminho, PID ou
timestamp. O avaliador THIR expõe o namespace chamando as mesmas primitivas hospedeiras; o
sandbox do avaliador nega `term.*` com a mesma mensagem do tree-walk.

### 5. ABI e implementação

- Python: `loxia_core/execution/term_runtime.py` (`TermState` por interpretador) usa
  `termios`, `select` e `os.read`.
- C: `runtime/term.c`, incluído em `RUNTIME_NAMES`, usa `termios`, `poll`, `ioctl` e `read`;
  `term.size` devolve `LoxList`; `term.read` devolve `LoxBytes` ou `NULL` (timeout).
- `site: true` em `raw`/`read` para o panic apontar a chamada; `size` não tem erro de site.
- Nenhuma biblioteca externa nova: o link continua `cc` + `-lgc`.

## Consequências

### Positivas

- O T1 passa a ser possível sem FFI, sem thread e sem módulo nativo.
- O parser de entrada fica puro e testável: a borda só entrega bytes.
- O restore cobre panic e sinal no runtime nativo, não só o caminho feliz do app.
- O orçamento continua executável: 43 é o novo teto testado.

### Negativas / custos

- Mais três superfícies de SO para manter em Linux/macOS; Windows fica fora do v1.
- `term.read` bloqueia até o timeout; o runtime precisa de um loop disciplinado (sem I/O de
  usuário no meio).
- O raw mode desliga `ISIG`: Ctrl-C/Ctrl-Z precisam ser tratados pelo app.
- `std.term` adiciona um módulo de stdlib e uma página de doc.

### Neutras

- `size` devolver `[0, 0]` em não-TTY é uma escolha deliberada para o teste headless não
  precisar de PTY; o app trata como “sem terminal”.
- `read` não promete atomicidade de sequência de escape: bytes podem chegar em pedaços; o
  parser mantém buffer.

## Alternativas consideradas

| Alternativa | Por que não |
| --- | --- |
| Módulo nativo embutido `term` | Fura a regra “módulo nativo não é SO” e cria um segundo tipo de dependência; o kernel é o lugar da syscall |
| Helper `loxia-termd` | Um binário por plataforma, protocolo e lifecycle a mais; o kernel já tem o processo |
| `read` devolver `String` | Perde bytes inválidos/parciais e mistura UTF-8 com parser de terminal |
| `read` devolver `Result` na primitiva | O kernel não tem `OsError`; o padrão do kernel é `RuntimeError` catchable, e `std.term` faz o `Result` |
| `SIGWINCH` no v1 | Sinal, handler e corrida por um dado que um `ioctl` por frame resolve; resize por comparação é suficiente |
| `raw` só no app | Panic/sinal deixariam o terminal sujo; o contrato tem que estar no runtime |

## Como verificar

- `make check` e `make test` verdes; `tests/test_primitives.py` confere 43 e o grupo `term`.
- `tests/test_term.py` abre PTY e cobre, nos dois motores: `size`, `raw(true/false)`
  idempotente, `read` com timeout/EOF/dados, restore em exit, panic e `SIGTERM`.
- `loxia capabilities --json` lista as três com `layer: ambient`; `--sandbox` as nega.
- `loxia-tui` roda `hello`, `counter` e `list` em PTY e restaura o terminal.

Revisitar se: o kernel passar de 43; `read` precisar de semântica de evento em vez de bytes;
ou o restore em sinal não for confiável em macOS.

## Referências

- [Design do loxia-tui](https://github.com/loxia-lang/loxia-tui/blob/main/docs/design.md)
- [T1 do loxia-tui](https://github.com/loxia-lang/loxia-tui/blob/main/docs/todo.md)
- [ADR-0123](0123-orcamento-do-kernel-por-grupo.md), [ADR-0112](0112-mcp-servidor-stdio.md)
