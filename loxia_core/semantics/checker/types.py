# SPDX-License-Identifier: MIT OR Apache-2.0
"""Type dispatch, resolution, assignability and publication."""

from __future__ import annotations

from loxia_core.diagnostics.codes import Code
from loxia_core.frontend.expr import (
    Call,
    Expr,
    Get,
    Index,
    Lambda,
    ListLiteral,
    MapLiteral,
    Match,
    This,
    TupleLiteral,
    Variable,
)
from loxia_core.frontend.stmt import (
    Stmt,
)
from loxia_core.frontend.tokens import Token
from loxia_core.frontend.ty import (
    _KNOWN_TY_CLASSES,
    ANY,
    BOOL,
    ERROR,
    FLOAT,
    INT,
    NIL,
    STRING,
    ClassTy,
    EnumTy,
    FnTy,
    GenericFnTy,
    InterfaceTy,
    ListTy,
    MapTy,
    TupleTy,
    Ty,
    TyVar,
    UnionTy,
    _unhandled,
    erase_literals,
    non_nil,
    union,
)
from loxia_core.semantics.checker.contract import CheckerContract
from loxia_core.semantics.decl_table import (
    ClassInfo,
    FieldBinding,
)
from loxia_core.semantics.invariants import assert_published
from loxia_core.semantics.type_instrumentation import (
    SITE_ARGUMENT,
)


class TypesMixin(CheckerContract):
    """Type dispatch, resolution, assignability and publication."""

    def _check_stmt(self, stmt: Stmt) -> None:
        stmt.accept(self)

    def _infer(self, expr: Expr) -> Ty:
        ty = expr.accept(self)
        self._publish(expr, ty)
        return ty

    def _publish(self, expr: Expr, ty: Ty) -> None:
        """Único ponto de publicação: `types` (fluxo) e `storage_types` (declarado).

        O THIR lê os dois mapas; um nó aceito sem entrada vira `ty=None` no contrato.
        Em `__debug__`, o assert pega a publicação esquecida na origem (issue #516).
        """
        # Fronteira de saída do checker: `types`/`storage_types` alimentam o THIR e não
        # podem carregar um domínio literal (ADR-0177).
        ty = erase_literals(ty)
        self.types[expr] = ty
        self.storage_types[expr] = self._storage_type(expr, ty)
        if __debug__:
            assert_published(expr, self.types, self.storage_types)

    def _storage_type(self, expr: Expr, flow: Ty) -> Ty:
        """Tipo declarado/representação, sem narrowing (ADR-0045)."""
        if isinstance(expr, Variable):
            site = self._key_of_expr(expr)
            declared = self._declared_type(site) if site is not None else None
            return declared if declared is not None else flow
        if isinstance(expr, Get) and not expr.optional:
            obj = self._storage_object_type(expr.object)
            if isinstance(obj, ClassTy):
                field = self._find_field(obj.name, expr.name.lexeme)
                if field is not None:
                    return self._substitute(field.ty, self._class_bindings(obj))
        if isinstance(expr, Index):
            obj = self._storage_object_type(expr.object)
            if isinstance(obj, ListTy):
                return obj.element
            if isinstance(obj, MapTy):
                return obj.value
        return flow

    def _storage_object_type(self, expr: Expr) -> Ty | None:
        """Tipo declarado da expressão-base, mesmo quando o nó foi estreitado.

        `visit_get_expr` no caminho estreitado não infere o objeto; para a
        representação usamos a declaração da raiz. `visit_index_expr` publica o
        receptor e o índice porque o backend precisa do tipo do mapa/lista para
        baixar a leitura (issue #236)."""
        known = self.types.get(expr) or self.storage_types.get(expr)
        if known is not None:
            return non_nil(known)
        if isinstance(expr, Variable):
            site = self._key_of_expr(expr)
            declared = self._declared_type(site) if site is not None else None
            if declared is not None:
                return non_nil(declared)
        if isinstance(expr, This) and self._current_class is not None:
            return ClassTy(self._current_class.name, self._current_class.type_params)
        return None

    def _record_probe(
        self,
        expr: Expr,
        expected: Ty,
        site: str,
        token: Token | None = None,
    ) -> None:
        """Registra o tipo esperado no ponto de checagem (só com a env var ligada)."""
        instrumentation = self._instrumentation
        if instrumentation is None:
            return
        anchor = token if token is not None else self._expr_token(expr)
        instrumentation.record(expr, expected, site, anchor, self._source_file)

    def _record_argument_probe(
        self,
        expr: Call | None,
        index: int,
        expected: Ty,
        token: Token,
    ) -> None:
        if expr is None or self._instrumentation is None or index - 1 >= len(expr.arguments):
            return
        argument = expr.arguments[index - 1]
        anchor = self._expr_token(argument) or token
        self._record_probe(argument, expected, SITE_ARGUMENT, anchor)

    def _check(
        self,
        expr: Expr,
        expected: Ty,
        token: Token,
        *,
        notes: tuple[str, ...] = (),
        probe_site: str | None = None,
    ) -> Ty:
        if probe_site is not None:
            self._record_probe(expr, expected, probe_site, token)
        if isinstance(expr, Call):
            actual = self._infer_call(expr, expected, token)
            # A mesma regra de `visit_call_expr`: nativa pura não derruba refino de campo
            # (ADR-0144). Antes esta passagem invalidava mesmo `len(...)` em contexto
            # esperado, divergindo do caminho de `_infer`.
            self._after_call_effects(expr, expr.paren, result=actual)
            if actual == ERROR:
                return ERROR
            # `_check` não passa por `_infer`; o lowering lê o tipo de chamadas
            # esperadas (ex.: `return math.sqrt(x)`) daqui.
            self._publish(expr, actual)
            if not self._assignable_value(expected, actual, expr):
                self._error(
                    token,
                    self._mismatch_message(expected, actual),
                    code=Code.TYPE_MISMATCH,
                    notes=self._provenance_notes(expr, token) + self._narrowing_notes(expr),
                    help=self._any_cast_help(expected, actual),
                )
            return actual

        if isinstance(expr, Match):
            errors_before = self._error_count
            actual = self._match(expr, expected)
            self._publish(expr, actual)
            if actual == ERROR:
                return ERROR
            if (
                not self._assignable_value(expected, actual, expr)
                and self._error_count == errors_before
            ):
                self._error(
                    token,
                    self._mismatch_message(expected, actual),
                    code=Code.TYPE_MISMATCH,
                    notes=self._provenance_notes(expr, token) + self._narrowing_notes(expr),
                    help=self._any_cast_help(expected, actual),
                )
            return actual

        if isinstance(expr, ListLiteral):
            element = self._expected_element(expected)
            if element is not None:
                for item in expr.elements:
                    self._check(item, element, expr.bracket)

                # `_check` não passa por `_infer`; o lowering lê o tipo do literal
                # (inclusive o aninhado) daqui — sem isso a ausência vira erro interno
                # no THIR (issue #516).
                result: Ty = ListTy(element)
                self._publish(expr, result)
                return result

        if isinstance(expr, MapLiteral):
            entry_types = self._expected_map(expected)
            if entry_types is not None:
                key_ty, value_ty = entry_types
                for key, value in expr.entries:
                    self._check(key, key_ty, expr.brace)
                    self._check(value, value_ty, expr.brace)

                # Mesmo motivo do `ListLiteral`: o literal de mapa esperado também
                # precisa estar publicado para o THIR (issue #516).
                result = MapTy(key_ty, value_ty)
                self._publish(expr, result)
                return result

        if isinstance(expr, TupleLiteral):
            items = self._expected_tuple(expected)
            if items is not None:
                if len(items) != len(expr.elements):
                    self._error(
                        token,
                        f"Expected a tuple of {len(items)} elements, found {len(expr.elements)}.",
                        code=Code.TYPE_MISMATCH,
                    )
                    return ERROR

                for tuple_element, item_ty in zip(expr.elements, items, strict=True):
                    self._check(tuple_element, item_ty, expr.paren)

                # O lowering lê o tipo concreto da tupla (e do aninhamento) para
                # desestruturar; `_check` não passa por `_infer`, então publica aqui.
                result = TupleTy(items)
                self._publish(expr, result)
                return result

        if isinstance(expr, Lambda):
            actual = self._lambda_type(expr, self._expected_fn(expected))
            # O lowering precisa do tipo concreto da lambda contextual (ADR-0046);
            # `_check` não passa por `_infer`, então publica aqui.
            self._publish(expr, actual)
            if not self._assignable_value(expected, actual, expr):
                self._error(
                    token,
                    self._mismatch_message(expected, actual),
                    code=Code.TYPE_MISMATCH,
                    notes=self._provenance_notes(expr, token) + self._narrowing_notes(expr),
                    help=self._any_cast_help(expected, actual),
                )
                return ERROR

            return actual

        actual = self._infer(expr)
        if isinstance(actual, GenericFnTy):
            self._error(
                token,
                f"Generic function '{actual.name}' can't be used as a value yet; "
                "call it so its type arguments can be inferred.",
                code=Code.GENERIC_INFERENCE,
            )
            return ERROR
        if not self._assignable_value(expected, actual, expr):
            self._error(
                token,
                self._mismatch_message(expected, actual),
                code=Code.TYPE_MISMATCH,
                notes=self._provenance_notes(expr, token) + self._narrowing_notes(expr) + notes,
                help=self._any_cast_help(expected, actual),
            )

        return actual

    def _expected_element(self, expected: Ty) -> Ty | None:
        if expected == ANY:
            return ANY
        if isinstance(expected, ListTy):
            return expected.element

        if isinstance(expected, UnionTy):
            lists = [member for member in expected.members if isinstance(member, ListTy)]
            if len(lists) == 1:
                return lists[0].element
            return None
        if isinstance(expected, _KNOWN_TY_CLASSES):
            return None

        _unhandled(expected)

    def _expected_tuple(self, expected: Ty) -> tuple[Ty, ...] | None:
        if isinstance(expected, TupleTy):
            return expected.items
        if isinstance(expected, _KNOWN_TY_CLASSES):
            return None

        _unhandled(expected)

    def _expected_map(self, expected: Ty) -> tuple[Ty, Ty] | None:
        if expected == ANY:
            return (ANY, ANY)
        if isinstance(expected, MapTy):
            return (expected.key, expected.value)

        if isinstance(expected, UnionTy):
            maps = [member for member in expected.members if isinstance(member, MapTy)]
            if len(maps) == 1:
                return (maps[0].key, maps[0].value)
            return None
        if isinstance(expected, _KNOWN_TY_CLASSES):
            return None

        _unhandled(expected)

    def _expected_fn(self, expected: Ty) -> FnTy | None:
        if isinstance(expected, FnTy):
            return expected
        if isinstance(expected, UnionTy):
            functions = [member for member in expected.members if isinstance(member, FnTy)]
            if len(functions) == 1:
                return functions[0]
            return None
        if isinstance(expected, _KNOWN_TY_CLASSES):
            return None

        _unhandled(expected)

    def _resolve_type(self, ty: Ty, token: Token) -> Ty:
        if isinstance(ty, ClassTy):
            parameter = self._lookup_type_param(ty.name)
            if parameter is not None:
                if ty.args:
                    self._error(
                        token,
                        f"Type parameter '{ty.name}' can't take type arguments.",
                        code=Code.TYPE_ARGUMENTS,
                    )
                    return ERROR
                return parameter

            if ty.name in self._alias_targets:
                if ty.args:
                    self._error(
                        token,
                        f"Type alias '{ty.name}' isn't generic.",
                        code=Code.TYPE_ARGUMENTS,
                    )
                    return ERROR
                return self._resolve_alias(ty.name, token)

            enum_info = self._enums.get(ty.name)
            if enum_info is not None:
                if enum_info.type_params:
                    if not ty.args:
                        self._error(
                            token,
                            f"Enum '{ty.name}' needs "
                            f"{len(enum_info.type_params)} type argument(s).",
                            code=Code.TYPE_ARGUMENTS,
                        )
                        return ERROR
                    if len(ty.args) != len(enum_info.type_params):
                        self._error(
                            token,
                            f"{ty.name} expects "
                            f"{len(enum_info.type_params)} type argument(s), "
                            f"got {len(ty.args)}.",
                            code=Code.TYPE_ARGUMENTS,
                        )
                        return ERROR
                    args = tuple(self._resolve_type(arg, token) for arg in ty.args)
                    if any(arg == ERROR for arg in args):
                        return ERROR
                    return EnumTy(ty.name, args)
                if ty.args:
                    self._error(
                        token,
                        f"Enum '{ty.name}' isn't generic.",
                        code=Code.TYPE_ARGUMENTS,
                    )
                    return ERROR
                return EnumTy(ty.name)

            interface_info = self._interfaces.get(ty.name)
            if interface_info is not None:
                if ty.args:
                    self._error(
                        token,
                        f"Interface '{ty.name}' isn't generic.",
                        code=Code.TYPE_ARGUMENTS,
                    )
                    return ERROR
                return InterfaceTy(ty.name)

            info = self._classes.get(ty.name)
            if info is None:
                self._error(token, f"Unknown type '{ty.name}'.", code=Code.UNKNOWN_TYPE)
                return ERROR

            if info.type_params:
                if not ty.args:
                    self._error(
                        token,
                        f"Class '{ty.name}' needs {len(info.type_params)} type "
                        "argument(s); annotate it as "
                        f"{ty.name}[...].",
                        code=Code.TYPE_ARGUMENTS,
                    )
                    return ERROR
                if len(ty.args) != len(info.type_params):
                    self._error(
                        token,
                        f"{ty.name} expects {len(info.type_params)} type "
                        f"argument(s), got {len(ty.args)}.",
                        code=Code.TYPE_ARGUMENTS,
                    )
                    return ERROR

                args = tuple(self._resolve_type(arg, token) for arg in ty.args)
                if any(arg == ERROR for arg in args):
                    return ERROR
                return ClassTy(ty.name, args)

            if ty.args:
                self._error(
                    token,
                    f"Class '{ty.name}' isn't generic.",
                    code=Code.TYPE_ARGUMENTS,
                )
                return ERROR

            return ty
        if isinstance(ty, ListTy):
            return ListTy(self._resolve_type(ty.element, token))
        if isinstance(ty, MapTy):
            key = self._resolve_type(ty.key, token)
            value = self._resolve_type(ty.value, token)
            if not self._valid_map_key(key):
                self._error(
                    token,
                    "Map keys must be String, Int or Bool.",
                    code=Code.INVALID_MAP,
                )
                key = ERROR
            return MapTy(key, value)
        if isinstance(ty, TupleTy):
            return TupleTy(tuple(self._resolve_type(item, token) for item in ty.items))
        if isinstance(ty, FnTy):
            return FnTy(
                tuple(self._resolve_type(param, token) for param in ty.params),
                self._resolve_type(ty.ret, token),
                ty.min_params,
                ty.variadic,
            )
        if isinstance(ty, UnionTy):
            return union(*(self._resolve_type(member, token) for member in ty.members))

        return ty

    def _valid_map_key(self, ty: Ty) -> bool:
        if ty in (ANY, ERROR, STRING, INT, BOOL):
            return True
        if isinstance(ty, UnionTy):
            return all(self._valid_map_key(member) for member in ty.members)

        return False

    def _find_field(self, class_name: str, field_name: str) -> FieldBinding | None:
        return self._decls.find_field(class_name, field_name)

    def _find_method(self, class_name: str, method_name: str) -> FnTy | None:
        return self._decls.find_method(class_name, method_name)

    def _initializer(self, info: ClassInfo) -> FnTy | None:
        return self._decls.initializer(info)

    def _find_class_method(self, class_name: str | None, method_name: str) -> FnTy | None:
        return self._decls.find_class_method(class_name, method_name)

    def _is_subclass(self, actual: str, expected: str) -> bool:
        return self._decls.is_subclass(actual, expected)

    def _implements_interface(self, class_name: str, interface: str) -> bool:
        return self._decls.implements_interface(class_name, interface)

    def _interface_names(self, info: ClassInfo) -> list[str]:
        return self._decls.interface_names(info)

    def _assignable(self, expected: Ty, actual: Ty) -> bool:
        return self._types.assignable(expected, actual)

    def _assignable_fn(self, expected: FnTy, actual: FnTy) -> bool:
        return self._types.assignable_fn(expected, actual)

    def assignable_fn(self, expected: FnTy, actual: FnTy) -> bool:
        """Relação de função exposta ao tree-walk (ADR-0147)."""
        return self._types.assignable_fn(expected, actual)

    def _unify(self, expected: Ty, actual: Ty, bindings: dict[TyVar, Ty], token: Token) -> bool:
        return self._types.unify(expected, actual, bindings, token)

    def _substitute(self, ty: Ty, bindings: dict[TyVar, Ty]) -> Ty:
        return self._types.substitute(ty, bindings)

    def _occurs(self, variable: TyVar, ty: Ty, bindings: dict[TyVar, Ty]) -> bool:
        return self._types.occurs(variable, ty, bindings)

    def _has_any_type_var(self, ty: Ty) -> bool:
        return self._types.has_any_type_var(ty)

    def _unbound_type_vars(self, ty: Ty, variables: tuple[TyVar, ...]) -> list[TyVar]:
        return self._types.unbound_type_vars(ty, variables)

    def _contains_type_var(self, ty: Ty) -> bool:
        return self._types.contains_type_var(ty)

    def _contains_any_type_var(self, ty: Ty, variables: tuple[TyVar, ...]) -> bool:
        return self._types.contains_any_type_var(ty, variables)

    def _satisfies_bound(self, actual: Ty, bound: str) -> bool:
        return self._types.satisfies_bound(actual, bound)

    def _is_test_subtype(self, actual: Ty, expected: Ty) -> bool:
        return self._types.is_test_subtype(actual, expected)

    def _intersect_types(self, left: Ty, right: Ty) -> Ty:
        return self._types.intersect_types(left, right)

    def _numeric(self, ty: Ty, token: Token) -> Ty:
        if ty == ANY:
            return ANY
        if ty in (INT, FLOAT):
            return ty
        if isinstance(ty, TyVar):
            if "Num" in ty.bounds:
                return ty
            if ty.bounds:
                self._error(
                    token,
                    f"Type parameter '{ty.name}' needs a 'Num' constraint.",
                    code=Code.INVALID_OPERANDS,
                )
                return ERROR
            self._error(
                token,
                "Operands must be numbers.",
                code=Code.INVALID_OPERANDS,
                lowerable=True,
            )
            return ERROR

        self._error(
            token,
            "Operands must be numbers.",
            code=Code.INVALID_OPERANDS,
            lowerable=True,
        )
        return ERROR

    def _promote(self, left: Ty, right: Ty, token: Token) -> Ty:
        if left == ANY or right == ANY:
            return ANY
        if left == ERROR or right == ERROR:
            return ERROR
        if isinstance(left, TyVar) or isinstance(right, TyVar):
            if (
                isinstance(left, TyVar)
                and isinstance(right, TyVar)
                and left == right
                and "Num" in left.bounds
            ):
                return left
            self._error(
                token,
                "Operands must be the same type parameter constrained by 'Num'.",
                code=Code.INVALID_OPERANDS,
            )
            return ERROR
        if left == FLOAT or right == FLOAT:
            return FLOAT

        return INT

    def _is_promise_type(self, ty: Ty) -> bool:
        """Tipo que ainda promete um container concreto (não `Any`/`List[Any]`)."""
        if ty in (ANY, ERROR, NIL):
            return False
        if self._is_tracked_container(ty):
            return True
        if isinstance(ty, UnionTy):
            return any(self._is_promise_type(member) for member in ty.members)
        return False
