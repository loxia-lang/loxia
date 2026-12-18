# SPDX-License-Identifier: MIT OR Apache-2.0
"""Corpus de *prior bleed*: programas que um LLM escreve de memória do dialeto errado.

A Loxia é um dialeto de Lox, e Lox é exatamente o que um modelo viu milhares de vezes em
*Crafting Interpreters*. O resultado é uma assimetria que interessa ao produto: a **forma**
vem de graça (`fn`, `val`, `for x in`, `?.`), e a **semântica** vem errada (`1 / 2` é Int em
Lox, `True + 1` é 2 em Python, `Ok(x)` é Rust, `s[i]` é Python). Estes arquivos são o
conjunto canônico dessas confusões, cada um com o código de diagnóstico que a linguagem
promete emitir.

Contrato do diretório (ver [`README.md`](README.md)):

- **Não é caso golden.** Nada aqui entra em `tests/cases/`; o runner descobre só
  `tests/cases` e `tests/official`.
- **Compara código, nunca texto.** A expectativa é a tupla de códigos de erro, na ordem.
  Editar uma mensagem ou acrescentar `help`/`fixes` não pode quebrar este corpus; mudar a
  *aceitação* do programa, sim — e aí o fixture é atualizado de propósito.
- **Sem cascata depois de erro de operando.** Um erro de prior reporta os diagnósticos
  primários; o `<error>` resultante não deriva outro erro no nó pai (`self` → só `E3003`,
  #618).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

PRIOR_BLEED_DIR: Path = Path(__file__).resolve().with_name("prior_bleed")

MARKER: str = "# expect code:"
PRIOR_PREFIX: str = "# Prior:"


class CorpusError(RuntimeError):
    """Fixture fora do formato: sem `# expect code:` ou com marcador vazio."""


@dataclass(frozen=True)
class Case:
    """Um programa do corpus e o que ele promete emitir."""

    path: Path
    prior: str
    codes: tuple[str, ...]

    @property
    def name(self) -> str:
        return self.path.stem


def parse(path: Path) -> Case:
    """Lê o cabeçalho de comentários de `path` e devolve o caso declarado."""
    lines = path.read_text(encoding="utf-8").splitlines()
    codes: list[str] = []
    prior: list[str] = []
    in_header = True
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        if not stripped.startswith("#"):
            in_header = False
            continue
        if not in_header:
            continue
        if stripped.startswith(MARKER):
            code = stripped[len(MARKER) :].strip()
            if not code:
                raise CorpusError(f"{path.name}: `{MARKER}` vazio")
            codes.append(code)
        elif stripped.startswith(PRIOR_PREFIX):
            prior.append(stripped[len(PRIOR_PREFIX) :].strip())
        elif prior and stripped.startswith("#"):
            # Continuação do parágrafo do prior (linhas de comentário antes do marcador).
            prior.append(stripped[1:].strip())
    if not codes:
        raise CorpusError(f"{path.name}: sem linha `{MARKER} CODE` no cabeçalho")
    return Case(path=path, prior=" ".join(prior), codes=tuple(codes))


def cases() -> tuple[Case, ...]:
    """Todos os casos, ordenados por nome (determinístico para o pytest)."""
    return tuple(parse(path) for path in sorted(PRIOR_BLEED_DIR.glob("*.lx")))
