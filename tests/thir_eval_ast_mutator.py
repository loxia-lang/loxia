# SPDX-License-Identifier: MIT OR Apache-2.0
"""Mutações estruturais guiadas por AST para o fuzz do THIR eval (ADR-0159 §8).

O mutador de texto troca literal/operador/linha; este usa o parser para achar nós e
edita a **fonte no span dos tokens** — não reemite o programa, então comentários e
formatação sobrevivem e a mutação é legível. O alvo é o caminho de erro (ramo invertido,
`try` desmontado, rethrow, `is`/`as`, tipo de handler, nome de membro, declaração
duplicada, anotação de tipo), que é onde todos os achados reais do fuzz moraram.

Cada chamada aplica **1..depth** edições (default 2) e reparseia entre elas; se um tipo não
acha alvo, tenta os outros antes de desistir. As funções de tipo são puras: recebem a fonte
e o `random.Random` e devolvem a fonte nova com um detalhe legível, ou `None` sem alvo.
"""

from __future__ import annotations

import random
from collections.abc import Iterator
from dataclasses import fields, is_dataclass
from typing import Any

from loxia_core.diagnostics.diagnostic import Span
from loxia_core.diagnostics.error_reporter import ErrorReporter
from loxia_core.frontend import expr as ast_expr
from loxia_core.frontend import stmt as ast_stmt
from loxia_core.frontend.parser import Parser
from loxia_core.frontend.scanner import Scanner
from loxia_core.frontend.token_type import TokenType
from loxia_core.frontend.tokens import Token

KINDS = (
    "negate_condition",
    "unwrap_try",
    "rethrow_handler",
    "swap_is_as",
    "change_handler_type",
    "rename_member",
    "duplicate_statement",
    "swap_type_annotation",
)

DEFAULT_DEPTH = 2
# Tipos que aceitam qualquer valor: a troca de anotação continua check-clean e muda o
# caminho de promoção (Int -> Float) ou de narrowing (T -> Any).
WIDENING_TYPES = ("Any", "Float")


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
    """`Token.offset`/`Span.offset` são bytes (ADR-0075); a edição é em code points."""
    if source.isascii():
        return byte_offset
    return len(source.encode("utf-8")[:byte_offset].decode("utf-8"))


def _slice(source: str, start: int, end: int) -> str:
    return source[_char(source, start) : _char(source, end)]


def _replace(source: str, start: int, end: int, text: str) -> str:
    return source[: _char(source, start)] + text + source[_char(source, end) :]


def _span_offsets(span: Span) -> tuple[int, int] | None:
    if span.start.offset is None or span.end.offset is None:
        return None
    return span.start.offset, span.end.offset


def _token_at(tokens: list[Token], offset: int) -> int:
    for index, token in enumerate(tokens):
        if token.offset == offset:
            return index
    raise ValueError(f"token at offset {offset} not found")


def _token_at_safe(tokens: list[Token], token: Token) -> int | None:
    for index, candidate in enumerate(tokens):
        if candidate.offset == token.offset:
            return index
    return None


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
    return _replace(source, node.keyword.offset, _byte_end(node.end), "{" + inner + "}"), (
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


def change_handler_type(source: str, rng: random.Random) -> tuple[str, str] | None:
    """Troca o tipo de um `except`: muda **qual** erro é capturado."""
    nodes = _nodes(source)
    if nodes is None:
        return None
    targets: list[ast_stmt.ExceptClause] = []
    for node in nodes:
        if not isinstance(node, ast_stmt.Try):
            continue
        targets.extend(handler for handler in node.handlers if handler.type_name.lexeme)
    if not targets:
        return None
    handler = rng.choice(targets)
    options = [name for name in ("Exception", "RuntimeError") if name != handler.type_name.lexeme]
    if not options:
        return None
    replacement = rng.choice(options)
    return _replace(source, handler.type_name.offset, _byte_end(handler.type_name), replacement), (
        f"except {handler.type_name.lexeme} -> {replacement} (line {handler.type_name.line})"
    )


def rename_member(source: str, rng: random.Random) -> tuple[str, str] | None:
    """Troca `obj.nome` por outro nome de membro do programa (caminho de propriedade)."""
    nodes = _nodes(source)
    if nodes is None:
        return None
    gets = [node for node in nodes if isinstance(node, ast_expr.Get)]
    if not gets:
        return None
    names = sorted({node.name.lexeme for node in gets})
    target = rng.choice(gets)
    options = [name for name in names if name != target.name.lexeme]
    if not options:
        return None
    replacement = rng.choice(options)
    return _replace(source, target.name.offset, _byte_end(target.name), replacement), (
        f".{target.name.lexeme} -> .{replacement} (line {target.name.line})"
    )


def duplicate_statement(source: str, rng: random.Random) -> tuple[str, str] | None:
    """Duplica uma declaração com span conhecido: exercita a redeclaração (R1009/R1013)."""
    nodes = _nodes(source)
    if nodes is None:
        return None
    targets = [
        node
        for node in nodes
        if isinstance(node, (ast_stmt.Var, ast_stmt.Class, ast_stmt.Try, ast_stmt.Block))
        and node.end is not None
        and (getattr(node, "keyword", None) is not None or isinstance(node, ast_stmt.Block))
    ]
    if not targets:
        return None
    node = rng.choice(targets)
    assert node.end is not None
    if isinstance(node, ast_stmt.Block):
        if node.start is None:
            return None
        start = node.start.offset
    else:
        if node.keyword is None:
            return None
        start = node.keyword.offset
    statement = _slice(source, start, _byte_end(node.end))
    position = _char(source, _byte_end(node.end))
    return source[:position] + "\n" + statement + source[position:], (
        f"duplicate statement (line {node.end.line})"
    )


def swap_type_annotation(source: str, rng: random.Random) -> tuple[str, str] | None:
    """Troca uma anotação por `Any`/`Float` (promoção/narrowing continuam válidos)."""
    nodes = _nodes(source)
    if nodes is None:
        return None
    targets: list[Span] = []
    for node in nodes:
        if isinstance(node, (ast_stmt.Var, ast_stmt.Param, ast_stmt.Function)):
            span = getattr(node, "type_span", None) or getattr(node, "return_type_span", None)
            if isinstance(span, Span) and _span_offsets(span) is not None:
                targets.append(span)
    if not targets:
        return None
    span = rng.choice(targets)
    offsets = _span_offsets(span)
    assert offsets is not None
    current = _slice(source, offsets[0], offsets[1]).strip()
    options = [name for name in WIDENING_TYPES if name != current]
    if not options:
        return None
    replacement = rng.choice(options)
    return _replace(source, offsets[0], offsets[1], replacement), (
        f"{current} -> {replacement} (line {span.start.line})"
    )


_MUTATORS = {
    "negate_condition": negate_condition,
    "unwrap_try": unwrap_try,
    "rethrow_handler": rethrow_handler,
    "swap_is_as": swap_is_as,
    "change_handler_type": change_handler_type,
    "rename_member": rename_member,
    "duplicate_statement": duplicate_statement,
    "swap_type_annotation": swap_type_annotation,
}


def mutate(
    source: str, rng: random.Random, *, depth: int = DEFAULT_DEPTH
) -> tuple[str, str] | None:
    """Aplica 1..depth edições; devolve `(fonte nova, detalhe)` ou `None` sem alvo.

    Cada edição tenta os tipos numa ordem sorteada até um achar alvo; uma edição que não
    entra encerra a composição (o texto já editado é o resultado).
    """
    text = source
    details: list[str] = []
    for _ in range(rng.randint(1, max(1, depth))):
        order = list(KINDS)
        rng.shuffle(order)
        for kind in order:
            picked = _MUTATORS[kind](text, rng)
            if picked is None:
                continue
            text, detail = picked
            details.append(f"{kind}: {detail}")
            break
        else:
            break
    if not details:
        return None
    return text, "; ".join(details)
