# ADR-0172 — Nomes de módulo nativo reservados no escopo global (#403)

- **Status:** accepted
- **Data:** 2026-12-03
- **Decisores:** Cássio Dalla (dono do projeto) e agente (DSH)
- **Relacionados:** [ADR-0016](0016-api-stdlib-hibrida.md) (prelúdio e builtins reservados),
  [ADR-0149](0149-motores-primarios-thir-e-congelamento.md) (motores),
  [ADR-0167](0167-congelamento-do-interpretador-e-cobertura-1-4.md) (freeze 1.4 e emenda de
  soundness), [ADR-0168](0168-g3-interpretar-e-o-avaliador-thir.md) (THIR como interpretação);
  issues [#403](https://github.com/loxia-lang/loxia/issues/403) e
  [#388](https://github.com/loxia-lang/loxia/issues/388)
- **Implementação:** [`../../loxia_core/execution/prelude.py`](../../loxia_core/execution/prelude.py),
  [`../../loxia_core/semantics/checker.py`](../../loxia_core/semantics/checker.py),
  [`../../loxia/builtins_docs.py`](../../loxia/builtins_docs.py),
  [`../../tests/cases/errors/native_module_redeclare_val.lx`](../../tests/cases/errors/native_module_redeclare_val.lx),
  [`../../tests/cases/digest_local_shadow.lx`](../../tests/cases/digest_local_shadow.lx),
  [`../spec/semantica.md`](../spec/semantica.md) e [`../spec/erros.md`](../spec/erros.md)

## Contexto

A #403 encontrou uma divergência de I1 que já existia no `dev`: declarar um nome de módulo
nativo no escopo global fazia coisas diferentes em cada motor.

```lox
val digest = 1
print(digest)
```

- tree: `R1009: Can't redeclare immutable variable 'digest'.` (exit 70);
- nativo: `1` (exit 0);
- THIR: `1` (exit 0).

O conjunto que divergia era exatamente `digest`, `process`, `term` e `regex_engine`. `fs`,
`io`, `os` e `time` já eram `E3014` (`Can't redefine builtin 'x'.`, exit 65) nos três
motores porque estão em `BUILTIN_NAMES`; os quatro módulos novos do prelúdio nunca foram
acrescentados. A causa é o **drift** entre o prelúdio (que define todos os módulos como
globais imutáveis) e o conjunto que o checker reserva.

A opção de consertar só o backend (rebaixar a declaração para um `R1009` em runtime, como o
tree faz) não fecha a #403: o avaliador THIR é código Loxia e não compartilha essa guarda, então
continuaria imprimindo `1`. Repetir a regra no backend e no avaliador THIR criaria uma terceira
e uma quarta cópia do mesmo invariante, e `--check`/LSP continuariam aceitando o programa.

## Decisão

1. **Todo módulo nativo do prelúdio é um nome reservado no escopo global.** `BUILTIN_NAMES`
   passa a incluir `digest`, `process`, `term` e `regex_engine` (os quatro já cobertos são
   `fs`, `io`, `os`, `time`). `val`, `var`, `fn`, `class` e `enum` com um desses nomes no
   escopo global é `E3014`, exit 65, **nos três motores**.
2. **Locais e parâmetros continuam podendo sombrear** qualquer um desses nomes, como já
   valia para `len`/`fs`/`math` (ADR-0016). Um `val digest = 1` dentro de uma função é legal e
   usa o módulo fora dela.
3. **A regra é do checker, não do backend.** É a mesma fonte para `--check`, `run` nativo,
   `run --engine=thir` e `--engine=tree`; o backend não duplica a lista e o avaliador THIR não
   ganha uma guarda própria.
4. **Exceção de soundness do freeze.** O ADR-0167 congela o checker, mas a emenda de
   2026-12-02 autoriza exceção para programa com `--check` limpo que morre em runtime. Aqui o
   programa é check-limpo, morre no tree e diverge nos outros dois motores; a correção custa
   quatro nomes, não uma representação nova. O corpus existente continua byte a byte igual;
   os casos novos entram como `COMPILE_ERRORS`.
5. **O tree muda de exit 70 para 65 nesse caso.** É a consequência observável declarada: o
   erro deixa de ser runtime e passa a ser o mesmo `E3014` dos outros nomes do prelúdio. O
   caminho `R1009` do interpretador continua existindo e é testado com `check_on_run=False`
   (`tests/test_interpreter_errors.py`).

## Consequências

- `val digest = 1`, `var process = 1`, `fn term()` e `class regex_engine` falham antes de
  executar, com a mesma mensagem/linha/coluna nos três motores.
- O LSP e o `--check` passam a acusar o erro cedo; o REPL continua advisory (o check do REPL
  só avisa) e o tree ainda levanta `R1009` ao executar.
- A lista do prelúdio e a do checker não podem mais divergir sem um teste: o caso
  `digest_local_shadow.lx` policia o sombreamento local e os três `COMPILE_ERRORS` policiam a
  borda global.
- O port do checker para Loxia (F6) herda uma lista única; não há regra a reimplementar no
  backend nem no avaliador.
- A recusa conservadora do slot `Any` **local** (B da #403) é uma lacuna de backend separada,
  declarada em `PENDING`; a análise de atribuição definitiva que devolve
  `var g: Int; g = 5; take(g)` fica como follow-up pós-freeze.
