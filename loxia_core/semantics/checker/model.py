# SPDX-License-Identifier: MIT OR Apache-2.0
"""Shared checker model: constants, pure helpers and internal dataclasses."""

from __future__ import annotations

from dataclasses import dataclass, is_dataclass, replace

from loxia_core.frontend.expr import (
    As,
    Assign,
    Conditional,
    Expr,
    Grouping,
    Lambda,
    Logical,
    Match,
    Variable,
)
from loxia_core.frontend.stmt import (
    Function,
)
from loxia_core.frontend.tokens import Token
from loxia_core.frontend.ty import (
    ANY,
    Ty,
)
from loxia_core.semantics.flow import (
    RefinementKey,
)

RESERVED_TYPE_PARAM_NAMES = frozenset(
    {
        "Any",
        "Bool",
        "Float",
        "Int",
        "List",
        "Map",
        "Bytes",
        "BytesError",
        "Never",
        "Nil",
        "Num",
        "Ord",
        "Range",
        "String",
    }
)

BUILTIN_CONSTRAINTS = frozenset({"Ord", "Num"})

THIS_ROOT = -1
"""Índice de escopo sentinela da raiz `this` (nunca colide com escopos reais)."""

DROP_REASON_TEXT = {
    "call": "call",
    "write": "field/index write",
    "assign": "assignment",
    "capture": "call that may reassign a captured variable",
    "iteration": "iteration over a user type",
}
"""Como a nota de proveniência nomeia quem derrubou o refino."""


def _index_literal_text(segment: object) -> str:
    """Literal de um segmento de índice, na grafia da linguagem."""
    if isinstance(segment, tuple) and len(segment) == 2:
        literal = segment[1]
        if isinstance(literal, bool):
            return "true" if literal else "false"
        if isinstance(literal, str):
            return f'"{literal}"'
        return str(literal)
    return str(segment)


@dataclass(frozen=True)
class DroppedRefinement:
    """Por que um refino de caminho sumiu — usado só no diagnóstico (ADR-0141).

    Não influencia tipagem: é a proveniência que a mensagem de `E3025`/`E3007` cita para
    explicar por que o `is`/`!= nil` de três linhas antes não vale mais aqui.
    """

    reason: str
    token: Token | None
    ty: Ty


@dataclass(frozen=True)
class GenericFnInstance:
    """Uma chamada genérica já inferida: nome e argumentos de tipo concretos."""

    name: str
    type_args: tuple[Ty, ...]


@dataclass(frozen=True)
class _ReturnProvenance:
    """Origem conservadora do container retornado por uma função."""

    view: bool = False
    params: frozenset[int] = frozenset()
    external: bool = False
    # Literal de container/tupla novo: o container em si não é view/alias, mas seus
    # elementos podem carregar uma. O nível do container fica separado dos filhos.
    fresh: bool = False
    element: _ReturnProvenance | None = None
    children: tuple[_ReturnProvenance, ...] | None = None

    def merge(self, other: _ReturnProvenance) -> _ReturnProvenance:
        if self.is_empty():
            return other
        if other.is_empty():
            return self
        children: tuple[_ReturnProvenance, ...] | None = None
        if (
            self.children is not None
            and other.children is not None
            and len(self.children) == len(other.children)
        ):
            children = tuple(
                left.merge(right) for left, right in zip(self.children, other.children, strict=True)
            )
        element: _ReturnProvenance | None
        if self.element is not None and other.element is not None:
            element = self.element.merge(other.element)
        else:
            element = self.element if self.element is not None else other.element
        return _ReturnProvenance(
            view=self.view or other.view,
            params=self.params | other.params,
            external=self.external or other.external,
            fresh=self.fresh and other.fresh,
            element=element,
            children=children,
        )

    def is_empty(self) -> bool:
        return (
            not self.view
            and not self.params
            and not self.external
            and not self.fresh
            and self.element is None
            and self.children is None
        )


@dataclass(frozen=True)
class _PatternSource:
    """Proveniência de view/alias para um valor, tupla destruturada ou container.

    `element` guarda o elemento de `List`/`Map` (o valor, para `Map`); `stale` é
    atualizado na leitura a partir dos estados ocultos de view do binding.
    """

    view: bool
    aliases: frozenset[RefinementKey] = frozenset()
    children: tuple[_PatternSource, ...] | None = None
    element: _PatternSource | None = None
    stale: bool = False


@dataclass
class _HeapEffectFrame:
    """Acúmulo do resumo de escrita de heap enquanto o corpo é checado (#519).

    O efeito é monotônico no reticulado de dois pontos: começa em `false` e vira
    `true` no primeiro `Set`/`IndexSet`, escrita em capturada/global, método mutador,
    iteração de tipo de usuário ou chamada não provadamente pura. Dependência para
    frente (função ainda não checada) é tratada como escritora pelo chamador.
    `containers` é a projeção de escrita em container (mutação que invalida views de
    cast, #579); todo write de container também é write de heap.
    """

    function: Function | Lambda
    scope_floor: int
    writes: bool = False
    containers: bool = False


@dataclass(frozen=True)
class _EffectSummary:
    """Resumo checado único de efeitos por função/método/lambda (#519/#616)."""

    heap: bool = False
    containers: bool = False


def _ast_children(node: object) -> list[object]:
    """Filhos diretos de um nó de AST, ignorando tokens/tipos."""
    if isinstance(node, (Token, Ty, type)) or not is_dataclass(node):
        return []
    found: list[object] = []
    for value in vars(node).values():
        if isinstance(value, (list, tuple)):
            for item in value:
                if is_dataclass(item) and not isinstance(item, (Token, Ty, type)):
                    found.append(item)
        elif is_dataclass(value) and not isinstance(value, (Token, Ty, type)):
            found.append(value)
    return found


def _expr_maybe_any(expr: Expr, maybe_any: set[str]) -> bool:
    """Heurística sintática: a expressão pode produzir um valor `Any`?"""
    if isinstance(expr, Variable):
        return expr.name.lexeme in maybe_any
    if isinstance(expr, Grouping):
        return _expr_maybe_any(expr.expression, maybe_any)
    if isinstance(expr, Conditional):
        return _expr_maybe_any(expr.then_branch, maybe_any) or _expr_maybe_any(
            expr.else_branch, maybe_any
        )
    if isinstance(expr, Logical):
        return _expr_maybe_any(expr.left, maybe_any) or _expr_maybe_any(expr.right, maybe_any)
    if isinstance(expr, Match):
        return any(_expr_maybe_any(arm.body, maybe_any) for arm in expr.arms)
    if isinstance(expr, As):
        return expr.target_type == ANY
    if isinstance(expr, Assign):
        return _expr_maybe_any(expr.value, maybe_any)
    return False


def _ast_nodes(root: object) -> list[object]:
    """Todos os nós de AST sob `root` (iterativo, ordem determinística)."""
    result: list[object] = []
    stack: list[object] = [root]
    while stack:
        node = stack.pop()
        if isinstance(node, (Token, Ty)):
            continue
        if not (is_dataclass(node) and not isinstance(node, type)):
            if isinstance(node, (list, tuple)):
                stack.extend(reversed(node))
            continue
        result.append(node)
        children = _ast_children(node)
        stack.extend(reversed(children))
    return result


def _short_name(name: str) -> str:
    """Logical name of a loader-mangled declaration (ADR-0073): `mod$Name` -> `Name`."""
    return name.rsplit("$", 1)[-1]


def _short_token(token: Token) -> Token:
    """Copy of a rewritten token with the logical lexeme, for stable carets."""
    short = _short_name(token.lexeme)
    return token if short == token.lexeme else replace(token, lexeme=short)
