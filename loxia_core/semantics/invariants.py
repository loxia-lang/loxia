# SPDX-License-Identifier: MIT OR Apache-2.0
"""Invariantes do kernel do checker, assertados em debug (CHK-HRD.6, issue #515).

O kernel de tipos tem invariantes que até agora eram conhecimento tácito: o mapa
`types`/`storage_types` é total, a chave de refinamento é bem formada, a substituição
fecha as variáveis ligadas e o tipo publicado é um `Ty`. Um bug que os viola aparece
longe da origem; assertar no ponto de decisão é o que o pega antes.

Contrato de custo: os call sites ficam sob `if __debug__:` e os asserts somem com
`python -O`, então produção não paga nada. A suíte roda em debug e é onde os asserts
valem.

Este módulo é um leaf de `semantics`: importa só `frontend` (base). Não importa
`flow` em runtime — `join_states`/`join_exits` são os chamadores, não o contrário.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import is_dataclass
from typing import TYPE_CHECKING, Any, cast

from loxia_core.frontend import expr as ast_expr
from loxia_core.frontend import stmt as ast_stmt
from loxia_core.frontend.tokens import Token
from loxia_core.frontend.ty import (
    ERROR,
    ClassTy,
    EnumTy,
    FnTy,
    GenericFnTy,
    ListTy,
    MapTy,
    TupleTy,
    Ty,
    TyVar,
    UnionTy,
    display,
)

if TYPE_CHECKING:
    from loxia_core.frontend.expr import Expr
    from loxia_core.frontend.stmt import Stmt

# Chave de refinamento (`flow.RefinementKey`), validada estruturalmente para não
# criar um ciclo de import com `flow`. A forma é a mesma declarada lá:
# (índice do escopo, raiz, caminho de segmentos `field`/`index`).
_REFINEMENT_SEGMENT_KINDS = frozenset({"field", "index"})


# --- refinamento ---------------------------------------------------------------


def assert_refinement_key(key: object) -> None:
    """Um `RefinementKey` bem formado: `(int, str, tuple[segmento, ...])`.

    Segmento de campo é `("field", nome)`; de índice literal é
    `("index", (nome_do_tipo, valor))`. Ver `Checker._refinement_path`.
    """
    assert isinstance(key, tuple) and len(key) == 3, (
        f"refinement key must be (scope, root, path), got {key!r}"
    )
    scope, root, path = key
    assert type(scope) is int, f"refinement key scope must be int, got {scope!r}"
    assert isinstance(root, str) and bool(root), (
        f"refinement key root must be a non-empty str, got {root!r}"
    )
    assert isinstance(path, tuple), f"refinement key path must be a tuple, got {path!r}"
    for segment in path:
        assert isinstance(segment, tuple) and len(segment) == 2, (
            f"refinement path segment must be (kind, value), got {segment!r}"
        )
        kind, value = segment
        assert kind in _REFINEMENT_SEGMENT_KINDS, (
            f"refinement path segment kind must be field/index, got {kind!r}"
        )
        if kind == "field":
            assert isinstance(value, str) and bool(value), (
                f"field segment name must be a non-empty str, got {value!r}"
            )
        else:
            assert isinstance(value, tuple) and len(value) == 2, (
                f"index segment value must be (type_name, value), got {value!r}"
            )
            type_name, _ = value
            assert isinstance(type_name, str) and bool(type_name), (
                f"index segment type name must be a non-empty str, got {type_name!r}"
            )


def assert_refinement_state(state: Mapping[Any, object]) -> None:
    """Todo estado de fluxo tem chaves bem formadas e valores `Ty`."""
    assert isinstance(state, Mapping), f"refinement state must be a mapping, got {state!r}"
    for key, ty in state.items():
        assert_refinement_key(key)
        assert isinstance(ty, Ty), f"refinement value for {key!r} must be a Ty, got {ty!r}"


def assert_refinement_join(
    left: Mapping[Any, object],
    right: Mapping[Any, object],
    result: Mapping[Any, object],
) -> None:
    """O merge conservador é subconjunto das duas entradas (ADR-0141)."""
    assert_refinement_state(left)
    assert_refinement_state(right)
    assert_refinement_state(result)
    extra = result.keys() - (left.keys() & right.keys())
    assert not extra, f"join result has keys absent from an input: {sorted(map(repr, extra))}"


def assert_refinement_exits(
    states: Iterable[Mapping[Any, object]],
    result: Mapping[Any, object],
) -> None:
    """O merge de todas as saídas é subconjunto de cada uma delas."""
    checked: list[Mapping[Any, object]] = []
    for state in states:
        assert_refinement_state(state)
        checked.append(state)
    assert_refinement_state(result)
    if not checked:
        assert not result, "empty-exit join must be empty"
        return
    common = set(checked[0].keys())
    for state in checked[1:]:
        common &= state.keys()
    extra = result.keys() - common
    assert not extra, f"exit join has keys absent from an exit: {sorted(map(repr, extra))}"


# --- tipos ---------------------------------------------------------------------


def type_vars(ty: Ty) -> tuple[TyVar, ...]:
    """Variáveis de tipo em `ty`, em ordem de ocorrência; vazio é tipo ground."""
    found: list[TyVar] = []
    _collect_type_vars(ty, found)
    return tuple(found)


def _collect_type_vars(ty: Ty, found: list[TyVar]) -> None:
    if isinstance(ty, TyVar):
        found.append(ty)
        return
    if isinstance(ty, ListTy):
        _collect_type_vars(ty.element, found)
        return
    if isinstance(ty, MapTy):
        _collect_type_vars(ty.key, found)
        _collect_type_vars(ty.value, found)
        return
    if isinstance(ty, TupleTy):
        for item in ty.items:
            _collect_type_vars(item, found)
        return
    if isinstance(ty, (ClassTy, EnumTy)):
        for arg in ty.args:
            _collect_type_vars(arg, found)
        return
    if isinstance(ty, GenericFnTy):
        for type_param in ty.type_params:
            _collect_type_vars(type_param, found)
        _collect_type_vars(ty.fn, found)
        return
    if isinstance(ty, FnTy):
        for param in ty.params:
            _collect_type_vars(param, found)
        _collect_type_vars(ty.ret, found)
        return
    if isinstance(ty, UnionTy):
        for member in ty.members:
            _collect_type_vars(member, found)


def assert_closed_substitution(ty: Ty, bound: Iterable[TyVar] = ()) -> None:
    """`ty` não pode conter `TyVar` fora do conjunto `bound` declarado.

    É o "tipo ground" do contrato: onde a inferência terminou, uma variável que
    sobrou só pode ser um parâmetro de tipo legitimamente aberto do contexto.
    """
    assert isinstance(ty, Ty), f"expected a Ty, got {ty!r}"
    allowed = set(bound)
    unbound = [variable for variable in type_vars(ty) if variable not in allowed]
    assert not unbound, f"type {display(ty)} has unbound type variable(s): " + ", ".join(
        display(variable) for variable in unbound
    )


def assert_substitution_closed(
    source: Ty,
    bindings: Mapping[TyVar, Ty],
    result: Ty,
) -> None:
    """`substitute(source, bindings)` não deixa nenhuma variável ligada no resultado.

    Variáveis abertas (sem binding) continuam sendo legítimas: a inferência só fecha
    o que o binding declara.
    """
    bound = {variable for variable in type_vars(source) if variable in bindings}
    leftover = [variable for variable in type_vars(result) if variable in bound]
    assert not leftover, (
        f"substitution left bound type variable(s) in {display(result)}: "
        + ", ".join(display(variable) for variable in leftover)
    )


def assert_unify_binding(variable: TyVar, actual: Ty) -> None:
    """O binding gravado é um `Ty` e não é recursivo (o ocorre já recusou)."""
    assert isinstance(variable, TyVar), f"unify key must be a TyVar, got {variable!r}"
    assert isinstance(actual, Ty), f"unify binding must be a Ty, got {actual!r}"
    assert actual is not variable, f"unify bound {display(variable)} to itself"
    assert variable not in type_vars(actual), (
        f"unify bound {display(variable)} to a type containing it: {display(actual)}"
    )


def assert_no_error_type(ty: Ty, *, where: str = "type") -> None:
    """`<error>` não pode aparecer numa posição de armazenamento/fronteira."""
    assert not _contains_error(ty), (
        f"{where}: <error> leaked into {display(ty)}; error recovery must not be stored"
    )


def _contains_error(ty: Ty) -> bool:
    if ty is ERROR:
        return True
    if isinstance(ty, ListTy):
        return _contains_error(ty.element)
    if isinstance(ty, MapTy):
        return _contains_error(ty.key) or _contains_error(ty.value)
    if isinstance(ty, TupleTy):
        return any(_contains_error(item) for item in ty.items)
    if isinstance(ty, (ClassTy, EnumTy)):
        return any(_contains_error(arg) for arg in ty.args)
    if isinstance(ty, FnTy):
        return any(_contains_error(param) for param in ty.params) or _contains_error(ty.ret)
    if isinstance(ty, UnionTy):
        return any(_contains_error(member) for member in ty.members)
    return False


def assert_published(
    expr: Expr,
    types: Mapping[Expr, Ty],
    storage_types: Mapping[Expr, Ty],
) -> None:
    """Depois de publicar, o nó está nos dois mapas com um `Ty` em cada."""
    assert expr in types, f"{type(expr).__name__} missing from types after inference"
    assert expr in storage_types, (
        f"{type(expr).__name__} missing from storage_types after inference"
    )
    assert isinstance(types[expr], Ty), (
        f"types[{type(expr).__name__}] must be a Ty, got {types[expr]!r}"
    )
    assert isinstance(storage_types[expr], Ty), (
        f"storage_types[{type(expr).__name__}] must be a Ty, got {storage_types[expr]!r}"
    )


# --- totalidade do mapa --------------------------------------------------------


def _concrete_subclasses(base: type) -> tuple[type, ...]:
    found: set[type] = set()
    pending: list[type] = [base]
    while pending:
        children: list[type] = pending.pop().__subclasses__()
        for child in children:
            if child not in found:
                found.add(child)
                pending.append(child)
    return tuple(found)


# `Expr`/`Stmt` são Protocols (não runtime_checkable); os nós concretos são as
# subclasses, descobertas uma vez no import.
_EXPR_NODES = _concrete_subclasses(ast_expr.Expr)
_STMT_NODES = _concrete_subclasses(ast_stmt.Stmt)
_SKIP_WALK = (Ty, Token)


def iter_statements(program: Iterable[Stmt]) -> Iterator[Stmt]:
    """Todos os `Stmt` da árvore, em pré-ordem determinística."""
    for node in _iter_nodes(program):
        if isinstance(node, _STMT_NODES):
            yield cast("Stmt", node)


def iter_expressions(program: Iterable[Stmt]) -> Iterator[Expr]:
    """Todas as `Expr` da árvore, em pré-ordem determinística.

    A caminhada é genérica sobre as dataclasses da AST (como `layers._walk`), então
    um nó novo entra sem tocar aqui. `Ty` e `Token` são folhas e não são visitados.
    """
    for node in _iter_nodes(program):
        if isinstance(node, _EXPR_NODES):
            yield cast("Expr", node)


def _iter_nodes(node: object) -> Iterator[object]:
    if isinstance(node, (list, tuple)):
        for item in node:
            yield from _iter_nodes(item)
        return
    if is_dataclass(node) and not isinstance(node, type):
        if isinstance(node, _SKIP_WALK):
            return
        yield node
        for value in vars(node).values():
            yield from _iter_nodes(value)


def missing_type_nodes(
    program: Iterable[Stmt],
    types: Mapping[Expr, Ty],
    storage_types: Mapping[Expr, Ty],
) -> list[Expr]:
    """Expressões da árvore sem tipo publicado em `types`/`storage_types`.

    `tests/test_checker_totality.py` varre o corpus inteiro (entradas e `std/` em
    contexto de módulo). A única isenção é o `Variable` de `class B(A)`: o resolver o
    resolve e o checker só lê o lexema; publicá-lo mudaria `--dump-ast --typed`.
    """
    return [
        expr for expr in iter_expressions(program) if expr not in types or expr not in storage_types
    ]
