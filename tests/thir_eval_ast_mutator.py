# SPDX-License-Identifier: MIT OR Apache-2.0
"""Mutações estruturais guiadas por AST para o fuzz do THIR eval (ADR-0159 §8).

O mutador de texto troca literal/operador/linha; este usa o parser para achar nós e
edita a **fonte no span dos tokens** — não reemite o programa, então comentários e
formatação sobrevivem e a mutação é legível. O alvo é o caminho de erro (`if`/`while`
invertidos, `try` desmontado, rethrow, `is`/`as` trocados), que é onde todos os achados
reais do fuzz moraram (trace/site/mensagem).

As funções são puras: recebem a fonte e o `random.Random` e devolvem a fonte nova com um
detalhe legível, ou `None` quando não há alvo. Quem decide o que virou achado é o harness.
"""

from __future__ import annotations

import random
from collections.abc import Iterator
from dataclasses import fields, is_dataclass
from typing import Any

from loxia_core.diagnostics.error_reporter import ErrorReporter
from loxia_core.frontend import expr as ast_expr
from loxia_core.frontend import stmt as ast_stmt
from loxia_core.frontend.parser import Parser
from loxia_core.frontend.scanner import Scanner
from loxia_core.frontend.token_type import TokenType
from loxia_core.frontend.tokens import Token

KINDS = ("negate_condition", "unwrap_try", "rethrow_handler", "swap_is_as")


def _tokens(source: str) -> list[Token] | None:
    reporter = ErrorReporter()
    tokens = Scanner(source, reporter).scan_tokens()
    if reporter.had_error:
        return None
    return tokens


def _body_tokens(source: str) -> list[Token] | None:
    """Tokens sem o EOF: o parser precisa dele, a edição por span não."""
    tokens = _tokens(source)
    if tokens is None:
        return None
    return [token for token in tokens if token.type is not TokenType.EOF]


def _statements(source: str) -> list[ast_stmt.Stmt] | None:
    tokens = _tokens(source)
    if tokens is None:
        return None
    reporter = ErrorReporter()
    statements = Parser(tokens, reporter=reporter).parse()
    if reporter.had_error or statements is None:
        return None
    return list(statements)


def _is_node(value: Any) -> bool:
    return (
        is_dataclass(value)
        and not isinstance(value, Token)
        and type(value).__module__.startswith("loxia_core.frontend.")
    )


def _walk(value: Any) -> Iterator[Any]:
    if not _is_node(value):
        return
    yield value
    for item in fields(value):
        child = getattr(value, item.name)
        if isinstance(child, (list, tuple)):
            for entry in child:
                yield from _walk(entry)
        else:
            yield from _walk(child)


def _nodes(source: str) -> list[Any] | None:
    statements = _statements(source)
    if statements is None:
        return None
    found: list[Any] = []
    for statement in statements:
        found.extend(_walk(statement))
    return found


def _byte_end(token: Token) -> int:
    return token.offset + len(token.lexeme.encode("utf-8"))


def _char(source: str, byte_offset: int) -> int:
    """`Token.offset` é byte (ADR-0075); a edição é em code points."""
    if source.isascii():
        return byte_offset
    return len(source.encode("utf-8")[:byte_offset].decode("utf-8"))


def _slice(source: str, start: int, end: int) -> str:
    return source[_char(source, start) : _char(source, end)]


def _replace(source: str, start: int, end: int, text: str) -> str:
    return source[: _char(source, start)] + text + source[_char(source, end) :]


def _token_at(tokens: list[Token], offset: int) -> int:
    for index, token in enumerate(tokens):
        if token.offset == offset:
            return index
    raise ValueError(f"token at offset {offset} not found")


def _open_body(tokens: list[Token], keyword_index: int) -> int | None:
    """Índice do `{` do corpo a partir da keyword, no nível zero de parênteses/colchetes."""
    depth = 0
    for index in range(keyword_index + 1, len(tokens)):
        lexeme = tokens[index].lexeme
        if lexeme in ("(", "["):
            depth += 1
        elif lexeme in (")", "]"):
            depth -= 1
        elif lexeme == "{" and depth == 0:
            return index
    return None


def _close_brace(tokens: list[Token], open_index: int) -> int | None:
    depth = 0
    for index in range(open_index, len(tokens)):
        lexeme = tokens[index].lexeme
        if lexeme == "{":
            depth += 1
        elif lexeme == "}":
            depth -= 1
            if depth == 0:
                return index
    return None


def negate_condition(source: str, rng: random.Random) -> tuple[str, str] | None:
    """`if/while C {` → `if/while not (C) {` (inverte o ramo sem tocar no corpo)."""
    nodes = _nodes(source)
    tokens = _body_tokens(source)
    if nodes is None or tokens is None:
        return None
    targets = [
        node
        for node in nodes
        if isinstance(node, (ast_stmt.If, ast_stmt.While))
        and node.keyword is not None
        and _token_at_safe(tokens, node.keyword) is not None
    ]
    if not targets:
        return None
    node = rng.choice(targets)
    keyword = node.keyword
    assert keyword is not None
    keyword_index = _token_at(tokens, keyword.offset)
    body_index = _open_body(tokens, keyword_index)
    if body_index is None or body_index == keyword_index + 1:
        return None
    first = tokens[keyword_index + 1]
    last = tokens[body_index - 1]
    condition = _slice(source, first.offset, _byte_end(last))
    word = "if" if isinstance(node, ast_stmt.If) else "while"
    return _replace(source, first.offset, _byte_end(last), f"not ({condition})"), (
        f"{word} line {keyword.line}: not ({condition})"
    )


def _token_at_safe(tokens: list[Token], token: Token) -> int | None:
    for index, candidate in enumerate(tokens):
        if candidate.offset == token.offset:
            return index
    return None


def unwrap_try(source: str, rng: random.Random) -> tuple[str, str] | None:
    """`try { B } except E { }` → `{ B }`: o erro deixa de ser tratado."""
    nodes = _nodes(source)
    tokens = _body_tokens(source)
    if nodes is None or tokens is None:
        return None
    targets = [node for node in nodes if isinstance(node, ast_stmt.Try) and node.end is not None]
    if not targets:
        return None
    node = rng.choice(targets)
    keyword_index = _token_at(tokens, node.keyword.offset)
    body_index = _open_body(tokens, keyword_index)
    if body_index is None:
        return None
    close_index = _close_brace(tokens, body_index)
    if close_index is None:
        return None
    assert node.end is not None
    inner = _slice(source, _byte_end(tokens[body_index]), tokens[close_index].offset)
    end = node.end
    return _replace(source, node.keyword.offset, _byte_end(end), "{" + inner + "}"), (
        f"try line {node.keyword.line} -> block"
    )


def rethrow_handler(source: str, rng: random.Random) -> tuple[str, str] | None:
    """Insere `raise <binding>;` no começo do handler: a exceção volta a subir."""
    nodes = _nodes(source)
    tokens = _body_tokens(source)
    if nodes is None or tokens is None:
        return None
    targets: list[ast_stmt.ExceptClause] = []
    for node in nodes:
        if not isinstance(node, ast_stmt.Try):
            continue
        targets.extend(
            handler
            for handler in node.handlers
            if handler.keyword is not None and handler.binding.lexeme
        )
    if not targets:
        return None
    handler = rng.choice(targets)
    assert handler.keyword is not None
    keyword_index = _token_at(tokens, handler.keyword.offset)
    body_index = _open_body(tokens, keyword_index)
    if body_index is None:
        return None
    text = f" raise {handler.binding.lexeme};"
    position = _char(source, _byte_end(tokens[body_index]))
    return source[:position] + text + source[position:], (
        f"except line {handler.keyword.line}: raise {handler.binding.lexeme}"
    )


def swap_is_as(source: str, rng: random.Random) -> tuple[str, str] | None:
    """`x is T` ↔ `x as T` (o `as` falha em runtime onde o `is` devolve bool)."""
    nodes = _nodes(source)
    if nodes is None:
        return None
    targets = [node for node in nodes if isinstance(node, (ast_expr.Is, ast_expr.As))]
    if not targets:
        return None
    node = rng.choice(targets)
    replacement = "as" if isinstance(node, ast_expr.Is) else "is"
    start = node.operator.offset
    return _replace(source, start, _byte_end(node.operator), replacement), (
        f"{node.operator.lexeme} -> {replacement} (line {node.operator.line})"
    )


_MUTATORS = {
    "negate_condition": negate_condition,
    "unwrap_try": unwrap_try,
    "rethrow_handler": rethrow_handler,
    "swap_is_as": swap_is_as,
}


def mutate(source: str, rng: random.Random) -> tuple[str, str] | None:
    """Tenta um tipo sorteado; devolve `(fonte nova, detalhe)` ou `None` sem alvo."""
    kind = rng.choice(KINDS)
    picked = _MUTATORS[kind](source, rng)
    if picked is None:
        return None
    text, detail = picked
    return text, f"{kind}: {detail}"
