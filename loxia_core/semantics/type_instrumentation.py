# SPDX-License-Identifier: MIT OR Apache-2.0
"""Instrumentação transiente de tipos (CHK-HRD.3, #518).

A instrumentação é uma ferramenta de **debug**, ligada só por
`LOX_TYPE_INSTRUMENT=1` (não é flag pública da CLI). Ela observa os pontos em que o
checker aplica `assignable`/`_check`: binding (declaração anotada e atribuição), argumento
de chamada, retorno, escrita de campo (`Set`), escrita de índice (`IndexSet`), o valor
produzido por um cast `as` e a leitura de uma view de cast de `Any` (#619).

O checker registra o tipo **esperado** por nó de expressão; o tree-walk, ao avaliar a
expressão, compara o valor dinâmico com esse tipo via `matches_type` e guarda as falhas
num relatório determinístico. A checagem é só observação: não emite diagnóstico, não
altera stdout/stderr, exit code nem o veredito do programa. Com a env var desligada (o
default) o checker não registra probes e o interpretador não chama o observador.

Tipos que não têm uma representação dinâmica segura são **pulados** (sem falso alarme):
`Any`, `Never`, `<error>`, `TyVar` (genéricos ainda não instanciados), `GenericFnTy`,
`NativeFnTy`, `NativeModuleTy`, `EnumObjectTy` e `LiteralSetTy` (ampliado para o base antes
do teste). `FnTy` é testado quando o valor carrega a assinatura runtime (`fn_type`);
valores nativos/métodos nativos não têm essa assinatura e são pulados, do mesmo jeito que
o `is` do oráculo (ADR-0147). Containers e uniões são combinados de forma tri-estado:
`True`, `False` ou `None` (indecidível, pulado) para não transformar limitação conhecida
em ruído.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass

from loxia_core.execution import numeric
from loxia_core.execution.lox_class import LoxClass
from loxia_core.execution.lox_enum import LoxEnumValue
from loxia_core.execution.lox_exception import LoxExceptionValue
from loxia_core.execution.lox_instance import LoxInstance
from loxia_core.execution.lox_list import LoxList
from loxia_core.execution.lox_map import LoxMap
from loxia_core.execution.lox_range import LoxRange
from loxia_core.execution.lox_tuple import LoxTuple
from loxia_core.execution.type_test import matches_type
from loxia_core.frontend.expr import Expr
from loxia_core.frontend.tokens import Token
from loxia_core.frontend.ty import (
    BOOL,
    BYTES,
    FLOAT,
    INT,
    NIL,
    RANGE,
    STRING,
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
    display,
    erase_literals,
)
from loxia_core.representation import same_rep

ENV_VAR = "LOX_TYPE_INSTRUMENT"

# Categorias estáveis dos pontos de checagem (também usadas no ratchet).
SITE_BINDING = "binding"
SITE_ARGUMENT = "argument"
SITE_RETURN = "return"
SITE_FIELD_WRITE = "field_write"
SITE_INDEX_WRITE = "index_write"
SITE_CAST = "cast"
SITE_VIEW = "view"
PROBE_SITES: frozenset[str] = frozenset(
    {
        SITE_BINDING,
        SITE_ARGUMENT,
        SITE_RETURN,
        SITE_FIELD_WRITE,
        SITE_INDEX_WRITE,
        SITE_CAST,
        SITE_VIEW,
    }
)

_PROBEABLE_PRIMS = frozenset({NIL, BOOL, INT, FLOAT, STRING, BYTES, RANGE})


def instrumentation_enabled() -> bool:
    """`LOX_TYPE_INSTRUMENT=1` liga a instrumentação; qualquer outro valor desliga."""
    return os.environ.get(ENV_VAR) == "1"


def is_probeable(ty: Ty) -> bool:
    """O tipo tem teste dinâmico seguro via `matches_type` (sem falso alarme)?"""
    ty = erase_literals(ty)
    if isinstance(ty, Prim):
        return ty in _PROBEABLE_PRIMS
    if isinstance(
        ty,
        (
            TyVar,
            GenericFnTy,
            NativeFnTy,
            NativeModuleTy,
            EnumObjectTy,
            LiteralSetTy,
        ),
    ):
        return False
    if isinstance(ty, (ClassTy, EnumTy, ClassObjectTy, InterfaceTy)):
        return True
    if isinstance(ty, ListTy):
        return is_probeable(ty.element)
    if isinstance(ty, MapTy):
        return is_probeable(ty.key) and is_probeable(ty.value)
    if isinstance(ty, TupleTy):
        return all(is_probeable(item) for item in ty.items)
    if isinstance(ty, FnTy):
        return all(is_probeable(param) for param in ty.params) and is_probeable(ty.ret)
    if isinstance(ty, UnionTy):
        return all(is_probeable(member) for member in ty.members)
    return False


@dataclass(frozen=True)
class TypeProbe:
    """Tipo esperado para uma expressão num ponto estável do checker."""

    expr: Expr
    site: str
    expected: Ty
    file: str
    line: int
    column: int


@dataclass(frozen=True)
class TypeFailure:
    """Uma divergência observada entre o tipo prometido e o valor dinâmico."""

    file: str
    line: int
    column: int
    site: str
    expected: str
    actual: str

    def format(self) -> str:
        return (
            f"{self.file}:{self.line}:{self.column}: {self.site}: "
            f"expected {self.expected}, found {self.actual}"
        )


def dynamic_type_name(value: object) -> str:
    """Nome determinístico do tipo dinâmico de um valor (sem endereço/PID)."""
    if value is None:
        return "Nil"
    if isinstance(value, bool):
        return "Bool"
    if numeric.is_int(value):
        return "Int"
    if numeric.is_float(value):
        return "Float"
    if isinstance(value, str):
        return "String"
    if isinstance(value, bytes):
        return "Bytes"
    if isinstance(value, LoxRange):
        return "Range"
    if isinstance(value, LoxList):
        return "List"
    if isinstance(value, LoxMap):
        return "Map"
    if isinstance(value, LoxTuple):
        return "Tuple"
    if isinstance(value, LoxEnumValue):
        return f"Enum {value.enum}"
    if isinstance(value, LoxExceptionValue):
        return f"Exception {value.type_name}"
    if isinstance(value, LoxClass):
        return f"Class {value.name}"
    if isinstance(value, LoxInstance):
        klass = getattr(value, "_klass", None)
        name = klass.name if isinstance(klass, LoxClass) else "?"
        return f"Instance {name}"
    if hasattr(value, "fn_type"):
        return "Function"
    if hasattr(value, "call") and hasattr(value, "min_arity"):
        return "NativeFn"
    return type(value).__name__


def _matches(
    value: object,
    ty: Ty,
    class_lookup: Callable[[str], LoxClass | None] | None,
    fn_assignable: Callable[[FnTy, FnTy], bool] | None,
) -> bool | None:
    """Tri-estado: True/False, ou None quando o tipo tem limitação de runtime."""
    ty = erase_literals(ty)
    if not is_probeable(ty):
        return None
    if isinstance(ty, FnTy):
        actual = getattr(value, "fn_type", None)
        if not isinstance(actual, FnTy) or fn_assignable is None:
            return None
        return matches_type(value, ty, class_lookup, fn_assignable, same_rep)
    if isinstance(ty, UnionTy):
        results = [_matches(value, member, class_lookup, fn_assignable) for member in ty.members]
        if any(result is True for result in results):
            return True
        if any(result is None for result in results):
            return None
        return False
    if isinstance(ty, ListTy):
        if not isinstance(value, LoxList):
            return False
        results = [
            _matches(element, ty.element, class_lookup, fn_assignable) for element in value.elements
        ]
        if any(result is False for result in results):
            return False
        if any(result is None for result in results):
            return None
        return True
    if isinstance(ty, MapTy):
        if not isinstance(value, LoxMap):
            return False
        results = []
        for key, item in value.items:
            results.append(_matches(key, ty.key, class_lookup, fn_assignable))
            results.append(_matches(item, ty.value, class_lookup, fn_assignable))
        if any(result is False for result in results):
            return False
        if any(result is None for result in results):
            return None
        return True
    if isinstance(ty, TupleTy):
        if not isinstance(value, LoxTuple) or len(value.items) != len(ty.items):
            return False
        results = [
            _matches(item, item_ty, class_lookup, fn_assignable)
            for item, item_ty in zip(value.items, ty.items, strict=True)
        ]
        if any(result is False for result in results):
            return False
        if any(result is None for result in results):
            return None
        return True
    # O loader mangla o nome de enum/classe de módulo (`std$json$JsonResult`), mas o
    # valor de runtime guarda o nome de exibição. `matches_type` compara o nome cru;
    # normalizamos o lado estático antes de delegar (sem mudar o veredito do `is`).
    if isinstance(ty, EnumTy):
        short = ty.name.rsplit("$", 1)[-1]
        if short != ty.name:
            ty = EnumTy(short, ty.args)
        return matches_type(value, ty, class_lookup, fn_assignable, same_rep)
    if isinstance(ty, ClassTy):
        if "$" in ty.name and (class_lookup is None or class_lookup(ty.name) is None):
            ty = ClassTy(ty.name.rsplit("$", 1)[-1], ty.args)
        return matches_type(value, ty, class_lookup, fn_assignable, same_rep)
    return matches_type(value, ty, class_lookup, fn_assignable, same_rep)


class TypeInstrumentation:
    """Probes registrados pelo checker e falhas observadas no tree-walk."""

    def __init__(self) -> None:
        self._probes: dict[Expr, list[TypeProbe]] = {}
        self._failures: set[TypeFailure] = set()
        self._class_lookup: Callable[[str], LoxClass | None] | None = None
        self._fn_assignable: Callable[[FnTy, FnTy], bool] | None = None

    def record(
        self,
        expr: Expr,
        expected: Ty,
        site: str,
        token: Token | None,
        fallback_file: str,
    ) -> None:
        if site not in PROBE_SITES:
            raise ValueError(f"unknown probe site: {site!r}")
        expected = erase_literals(expected)
        if not is_probeable(expected):
            return
        file = (token.file if token is not None else "") or fallback_file
        line = token.line if token is not None else 0
        column = token.column if token is not None else 1
        probe = TypeProbe(
            expr=expr,
            site=site,
            expected=expected,
            file=file,
            line=line,
            column=column,
        )
        probes = self._probes.setdefault(expr, [])
        if probe not in probes:
            probes.append(probe)

    def bind_runtime(
        self,
        class_lookup: Callable[[str], LoxClass | None] | None,
        fn_assignable: Callable[[FnTy, FnTy], bool] | None,
    ) -> None:
        self._class_lookup = class_lookup
        self._fn_assignable = fn_assignable

    def observe(self, expr: Expr, value: object) -> None:
        """Hook chamado pelo interpretador depois de avaliar `expr`."""
        probes = self._probes.get(expr)
        if not probes:
            return
        for probe in probes:
            try:
                verdict = _matches(
                    value,
                    probe.expected,
                    self._class_lookup,
                    self._fn_assignable,
                )
            except Exception:
                # A instrumentação nunca pode mudar o veredito do programa.
                verdict = None
            if verdict is False:
                self._failures.add(
                    TypeFailure(
                        file=probe.file,
                        line=probe.line,
                        column=probe.column,
                        site=probe.site,
                        expected=display(probe.expected),
                        actual=dynamic_type_name(value),
                    )
                )

    @property
    def probe_count(self) -> int:
        return sum(len(probes) for probes in self._probes.values())

    @property
    def failures(self) -> tuple[TypeFailure, ...]:
        return tuple(
            sorted(
                self._failures,
                key=lambda item: (
                    item.file,
                    item.line,
                    item.column,
                    item.site,
                    item.expected,
                    item.actual,
                ),
            )
        )

    def report(self) -> str:
        return "\n".join(failure.format() for failure in self.failures)
