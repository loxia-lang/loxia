# SPDX-License-Identifier: MIT OR Apache-2.0
"""Exaustividade da álgebra de tipos (CHK-HRD.10, #535).

Um subtipo novo de `Ty` não pode cair num default silencioso: cada subclasse
concreta tem um caso aqui (o registro é derivado de `Ty.__subclasses__()`, não de
uma lista interna) e cada função da álgebra/`_expected_*` rejeita um subtipo
desconhecido com `_unhandled`.
"""

from __future__ import annotations

import gc
from collections.abc import Callable

import pytest

from loxia_core.frontend.token_type import TokenType
from loxia_core.frontend.tokens import Token
from loxia_core.frontend.ty import (
    ANY,
    ERROR,
    INT,
    NEVER,
    NIL,
    STRING,
    CastViewTy,
    ClassObjectTy,
    ClassTy,
    EnumObjectTy,
    EnumTy,
    FnTy,
    GenericFnTy,
    InterfaceTy,
    ListTy,
    LiteralSetTy,
    MapTy,
    NativeFnTy,
    NativeModuleTy,
    Prim,
    TupleTy,
    Ty,
    TyVar,
    UnionTy,
    _ty_sort_key,
    display,
    erase_literals,
    falsy,
    is_nilable,
    non_nil,
    truthy,
    union,
)
from loxia_core.semantics.checker import Checker
from loxia_core.semantics.decl_table import DeclTable
from loxia_core.semantics.type_ops import TypeOps

TOKEN = Token(TokenType.IDENTIFIER, "T", None, 1)
GENERIC_VAR = TyVar("T", 2)
GENERIC_FN = GenericFnTy("id", (GENERIC_VAR,), FnTy((GENERIC_VAR,), GENERIC_VAR, 1))

FIXTURES: dict[type, Ty] = {
    Prim: INT,
    TyVar: TyVar("T", 1),
    ListTy: ListTy(INT),
    MapTy: MapTy(STRING, INT),
    TupleTy: TupleTy((INT, STRING)),
    ClassTy: ClassTy("C"),
    EnumTy: EnumTy("E"),
    EnumObjectTy: EnumObjectTy("E"),
    ClassObjectTy: ClassObjectTy("C"),
    InterfaceTy: InterfaceTy("I"),
    NativeModuleTy: NativeModuleTy("Int"),
    UnionTy: UnionTy((INT, NIL)),
    FnTy: FnTy((INT,), STRING, 1),
    GenericFnTy: GENERIC_FN,
    NativeFnTy: NativeFnTy("len"),
    LiteralSetTy: LiteralSetTy(INT, (1, 2)),
    CastViewTy: CastViewTy(INT),
}


def _subclasses(base: type) -> set[type]:
    found: set[type] = set()
    pending: list[type] = [base]
    while pending:
        children: list[type] = pending.pop().__subclasses__()
        for child in children:
            if child not in found:
                found.add(child)
                pending.append(child)
    return found


def _class_name(cls: type) -> str:
    return cls.__name__


FIXTURE_CLASSES: tuple[type, ...] = tuple(sorted(FIXTURES, key=_class_name))


def _type_ops() -> TypeOps:
    return TypeOps(
        DeclTable(),
        any_consistent=False,
        error=lambda *args, **kwargs: None,
        native_signature=lambda name: FnTy((INT,), INT, 1),
    )


def _exercise(ops: TypeOps, checker: Checker, ty: Ty) -> None:
    for other in (INT, ANY, ERROR, NEVER, ty):
        ops.assignable(ty, other)
        ops.assignable(other, ty)
        ops.is_test_subtype(ty, other)
        ops.is_test_subtype(other, ty)
        ops.intersect_types(ty, other)
        ops.intersect_types(other, ty)
        ops.unify(ty, other, {}, TOKEN)
        ops.unify(other, ty, {}, TOKEN)
    ops.substitute(ty, {})
    ops._substitute(ty, {})
    ops.has_any_type_var(ty)
    ops.occurs(TyVar("V", 99), ty, {})
    ops.unbound_type_vars(ty, ())
    ops.contains_type_var(ty)
    ops.contains_any_type_var(ty, ())
    for bound in ("Ord", "Num", "Other"):
        ops.satisfies_bound(ty, bound)
    checker._expected_element(ty)
    checker._expected_tuple(ty)
    checker._expected_map(ty)
    checker._expected_fn(ty)
    checker._expected_enum(ty)
    display(ty)
    erase_literals(ty)
    union(ty)
    is_nilable(ty)
    non_nil(ty)
    truthy(ty)
    falsy(ty)
    _ty_sort_key(ty)


def test_registry_covers_every_ty_subclass() -> None:
    derived = _subclasses(Ty)
    missing = sorted(cls.__name__ for cls in derived - set(FIXTURES))
    assert missing == [], f"declare a fixture/despacho para: {missing}"
    stale = sorted(cls.__name__ for cls in set(FIXTURES) - derived)
    assert stale == [], f"fixture de subtipo que não existe mais: {stale}"


@pytest.mark.parametrize(
    "cls",
    FIXTURE_CLASSES,
    ids=_class_name,
)
def test_every_algebra_function_handles_every_ty_subclass(cls: type) -> None:
    _exercise(_type_ops(), Checker(), FIXTURES[cls])


ALGEBRA_CALLS: dict[str, Callable[[TypeOps, Checker, Ty], object]] = {
    "assignable_expected": lambda ops, checker, ty: ops.assignable(ty, INT),
    "assignable_actual": lambda ops, checker, ty: ops.assignable(INT, ty),
    "unify_expected": lambda ops, checker, ty: ops.unify(ty, INT, {}, TOKEN),
    "unify_actual": lambda ops, checker, ty: ops.unify(INT, ty, {}, TOKEN),
    "substitute": lambda ops, checker, ty: ops.substitute(ty, {}),
    "_substitute": lambda ops, checker, ty: ops._substitute(ty, {}),
    "has_any_type_var": lambda ops, checker, ty: ops.has_any_type_var(ty),
    "occurs": lambda ops, checker, ty: ops.occurs(TyVar("V", 1), ty, {}),
    "unbound_type_vars": lambda ops, checker, ty: ops.unbound_type_vars(ty, ()),
    "contains_type_var": lambda ops, checker, ty: ops.contains_type_var(ty),
    "contains_any_type_var": lambda ops, checker, ty: ops.contains_any_type_var(ty, ()),
    "satisfies_bound_ord": lambda ops, checker, ty: ops.satisfies_bound(ty, "Ord"),
    "satisfies_bound_num": lambda ops, checker, ty: ops.satisfies_bound(ty, "Num"),
    "satisfies_bound_other": lambda ops, checker, ty: ops.satisfies_bound(ty, "Other"),
    "is_test_subtype_actual": lambda ops, checker, ty: ops.is_test_subtype(ty, INT),
    "is_test_subtype_expected": lambda ops, checker, ty: ops.is_test_subtype(INT, ty),
    "intersect_left": lambda ops, checker, ty: ops.intersect_types(ty, INT),
    "intersect_right": lambda ops, checker, ty: ops.intersect_types(INT, ty),
    "_expected_element": lambda ops, checker, ty: checker._expected_element(ty),
    "_expected_tuple": lambda ops, checker, ty: checker._expected_tuple(ty),
    "_expected_map": lambda ops, checker, ty: checker._expected_map(ty),
    "_expected_fn": lambda ops, checker, ty: checker._expected_fn(ty),
    "_expected_enum": lambda ops, checker, ty: checker._expected_enum(ty),
    "display": lambda ops, checker, ty: display(ty),
    "erase_literals": lambda ops, checker, ty: erase_literals(ty),
    "union": lambda ops, checker, ty: union(ty),
    "is_nilable": lambda ops, checker, ty: is_nilable(ty),
    "non_nil": lambda ops, checker, ty: non_nil(ty),
    "truthy": lambda ops, checker, ty: truthy(ty),
    "falsy": lambda ops, checker, ty: falsy(ty),
    "_ty_sort_key": lambda ops, checker, ty: _ty_sort_key(ty),
}


@pytest.mark.parametrize("name", sorted(ALGEBRA_CALLS))
def test_unknown_ty_is_rejected_by_every_algebra_function(
    name: str,
) -> None:
    ops = _type_ops()
    checker = Checker()

    # O subtipo é local do teste e some do registro global depois do `gc` (um
    # subtipo de módulo contaminaria `test_thir_schema.test_ty_kinds_cover_every_ty_class`).
    class UnknownTy(Ty):
        pass

    unknown = UnknownTy()
    try:
        with pytest.raises(TypeError, match="unhandled Ty"):
            ALGEBRA_CALLS[name](ops, checker, unknown)
    finally:
        del unknown, UnknownTy
        gc.collect()
