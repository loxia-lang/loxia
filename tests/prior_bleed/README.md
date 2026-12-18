# prior_bleed — o erro que o treino causa

Programas escritos no dialeto que um LLM **produz de memória**: Lox (o livro), Python, Rust,
TypeScript. Cada arquivo carrega, no cabeçalho, a confusão de origem e os códigos de
diagnóstico que a Loxia promete emitir.

```lox
# Prior: Python and Lox say `1 / 2` is Int. In Loxia `/` always returns Float.
# expect code: E3001
```

## Por que existe

A Loxia é um dialeto de Lox, e Lox é o que um modelo viu milhares de vezes em *Crafting
Interpreters*. Isso dá a **forma** de graça e entrega a **semântica** errada: as divergências
deliberadas (`Int`/`Float` separados, sem coerção implícita, `/` sempre `Float`, sem `s[i]`,
`Result.Ok`) são exatamente onde o prior atrapalha. Este corpus é a lista canônica dessas
confusões, e serve a três coisas:

1. **prova que o portão pega o erro** — cada arquivo falha com o código que a linguagem
   promete;
2. **dá fixture ao F6** — o checker em Loxia precisa emitir os mesmos códigos para os mesmos
   programas (a mensagem é copy; o código é contrato);
3. **mede o imposto de reparo** — `python -m tests.repair_audit --set prior-bleed` mostra
   quantos desses erros chegam sem `help`/`fixes[]`, que é o número que a camada de reparo
   precisa zerar.

## Regras

- **Não é caso golden.** Nada aqui entra em `tests/cases/`; o runner descobre só
  `tests/cases` e `tests/official`. Um golden compara texto de diagnóstico; estes comparam
  código.
- **Compara código, nunca mensagem.** Acrescentar `help`/`fixes[]` ou reescrever uma
  mensagem não pode quebrar o corpus; mudar a *aceitação* do programa, sim — e aí o fixture
  é atualizado de propósito, com o motivo no commit.
- **Um arquivo, um prior.** Se o mesmo programa erra por dois motivos independentes, ele
  não isola nada: vira dois arquivos.
- **Sem cascata depois de erro de operando.** O erro de prior reporta o diagnóstico
  primário e o tipo `<error>` não deriva outro no nó pai (`self` → só `E3003`, #618); a
  tupla registra os códigos primários e muda de propósito quando a recuperação muda.

## Como adicionar um caso

1. escreva o programa como um LLM o escreveria — nada de sintaxe inventada só para falhar;
2. rode `python main.py check --json <arquivo>` e confira os códigos **reais**;
3. declare `# Prior: <a confusão>` e uma linha `# expect code: CODE` por código, na ordem;
4. `pytest tests/test_prior_bleed.py -q`.
