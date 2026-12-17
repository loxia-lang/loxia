# SPDX-License-Identifier: MIT OR Apache-2.0
"""Enum declarations, constructors and enum match."""

from __future__ import annotations

from loxia_core.diagnostics.codes import Code
from loxia_core.execution.prelude import BUILTIN_NAMES
from loxia_core.frontend.expr import (
    Call,
    Get,
    LiteralPattern,
    Match,
    Variable,
    VariantPattern,
    WildcardPattern,
)
from loxia_core.frontend.stmt import (
    EnumDecl,
    Stmt,
)
from loxia_core.frontend.ty import (
    _KNOWN_TY_CLASSES,
    ERROR,
    EnumObjectTy,
    EnumTy,
    Ty,
    TyVar,
    UnionTy,
    _unhandled,
    union,
)
from loxia_core.semantics.checker.contract import CheckerContract
from loxia_core.semantics.checker.model import (
    BUILTIN_CONSTRAINTS,
)
from loxia_core.semantics.decl_table import (
    EnumInfo,
    EnumVariantInfo,
)
from loxia_core.semantics.flow import (
    RefinementState,
)


class EnumMixin(CheckerContract):
    """Enum declarations, constructors and enum match."""

    def _predeclare_enums(self, statements: list[Stmt]) -> None:
        for statement in statements:
            if not isinstance(statement, EnumDecl):
                continue
            if statement.name.lexeme in BUILTIN_NAMES:
                continue

            params, names = self._declare_type_params(statement.type_params)
            info = self._enums.setdefault(
                statement.name.lexeme,
                EnumInfo(statement.name.lexeme, params, names),
            )
            self._type_param_witnesses[statement] = info.type_params
            self._set_global_default(statement.name.lexeme, EnumObjectTy(statement.name.lexeme))

    def _expected_enum(self, expected: Ty, name: str | None = None) -> EnumTy | None:
        """Enum esperado, direto ou como membro de uma união com o nome do construtor."""
        if isinstance(expected, EnumTy):
            return expected if name is None or expected.name == name else None
        if isinstance(expected, UnionTy):
            members = [
                member
                for member in expected.members
                if isinstance(member, EnumTy) and (name is None or member.name == name)
            ]
            if len(members) == 1:
                return members[0]
            return None
        if isinstance(expected, _KNOWN_TY_CLASSES):
            return None
        _unhandled(expected)

    def _enum_constructor_name(self, call: Call) -> str | None:
        """Nome do enum se `call` é `Enum.Variant(...)` e o base não está sombreado."""
        callee = call.callee
        if not isinstance(callee, Get) or not isinstance(callee.object, Variable):
            return None
        base = callee.object
        resolved = self._peek_type(base)
        if not isinstance(resolved, EnumObjectTy):
            return None
        info = self._enums.get(resolved.name)
        if info is None or callee.name.lexeme not in info.variants:
            return None
        return resolved.name

    def visit_enum_stmt(self, stmt: EnumDecl) -> None:
        name = stmt.name.lexeme
        if name in BUILTIN_NAMES:
            self._error(
                stmt.name,
                f"Can't redefine builtin '{name}'.",
                code=Code.RESERVED_NAME,
            )
        if name in BUILTIN_CONSTRAINTS:
            self._error(
                stmt.name,
                f"Can't redefine builtin constraint '{name}'.",
                code=Code.RESERVED_NAME,
            )

        info = self._enums.get(name)
        if info is None:
            params, param_names = self._declare_type_params(stmt.type_params)
            info = EnumInfo(name, params, param_names)
            self._enums[name] = info
        self._type_param_witnesses[stmt] = info.type_params

        if self._in_local_scope() or self._function_depth > 0:
            self._error(
                stmt.name,
                "Enums must be declared at top level.",
                code=Code.INVALID_CHECKER_DECLARATION,
            )

        info.variants.clear()
        self._define(stmt.name, EnumObjectTy(name))
        self._push_type_params(info.type_param_names, info.type_params)
        try:
            seen: set[str] = set()
            for variant in stmt.variants:
                variant_name = variant.name.lexeme
                if variant_name in seen:
                    self._error(
                        variant.name,
                        f"Variant '{variant_name}' is already declared.",
                        code=Code.INVALID_CHECKER_DECLARATION,
                    )
                    continue
                seen.add(variant_name)

                payload = tuple(self._resolve_type(item, variant.name) for item in variant.payload)
                info.variants[variant_name] = EnumVariantInfo(variant_name, payload, variant.name)
        finally:
            self._pop_type_params()

    def _match_enum(self, expr: Match, scrutinee: EnumTy, expected: Ty | None = None) -> Ty:
        info = self._enums.get(scrutinee.name)
        if info is None:
            self._error(expr.keyword, f"Unknown enum '{scrutinee.name}'.", code=Code.UNKNOWN_TYPE)
            return ERROR

        bindings: dict[TyVar, Ty] = {}
        if scrutinee.args:
            bindings = dict(zip(info.type_params, scrutinee.args, strict=True))

        covered: set[str] = set()
        wildcard = False
        arm_types: list[Ty] = []
        arm_states: list[RefinementState] = []

        for arm in expr.arms:
            pattern = arm.pattern
            if isinstance(pattern, WildcardPattern):
                if wildcard:
                    self._error(
                        pattern.token, "Unreachable match arm.", code=Code.UNREACHABLE_MATCH
                    )
                wildcard = True
                arm_types.append(
                    self._check_match_arm(
                        arm.body, arm_states, expected, self._pattern_token(pattern)
                    )
                )
                continue

            if isinstance(pattern, LiteralPattern):
                self._error(
                    pattern.token,
                    "Literal patterns only match Int, String, Bool or nil; "
                    "use an enum variant pattern.",
                    code=Code.TYPE_MISMATCH,
                )
                arm_types.append(
                    self._check_match_arm(
                        arm.body, arm_states, expected, self._pattern_token(pattern)
                    )
                )
                continue

            assert isinstance(pattern, VariantPattern)
            if wildcard:
                self._error(pattern.variant, "Unreachable match arm.", code=Code.UNREACHABLE_MATCH)
            if pattern.enum.lexeme != scrutinee.name:
                self._error(
                    pattern.enum,
                    f"Pattern '{pattern.enum.lexeme}.{pattern.variant.lexeme}' "
                    f"doesn't match enum '{scrutinee.name}'.",
                    code=Code.TYPE_MISMATCH,
                )
                arm_types.append(
                    self._check_match_arm(
                        arm.body, arm_states, expected, self._pattern_token(pattern)
                    )
                )
                continue

            variant = info.variants.get(pattern.variant.lexeme)
            if variant is None:
                self._error(
                    pattern.variant,
                    f"Unknown variant '{pattern.variant.lexeme}'.",
                    code=Code.UNDEFINED_NAME,
                )
                arm_types.append(
                    self._check_match_arm(
                        arm.body, arm_states, expected, self._pattern_token(pattern)
                    )
                )
                continue

            if len(variant.payload) != len(pattern.bindings):
                self._error(
                    pattern.variant,
                    f"Variant '{scrutinee.name}.{variant.name}' expects "
                    f"{len(variant.payload)} binding(s), got "
                    f"{len(pattern.bindings)}.",
                    code=Code.ARITY_MISMATCH,
                )
            if variant.name in covered:
                self._error(pattern.variant, "Unreachable match arm.", code=Code.UNREACHABLE_MATCH)
            covered.add(variant.name)

            self._begin_scope(arm)
            seen: set[str] = set()
            for token, item_ty in zip(pattern.bindings, variant.payload, strict=False):
                if token.lexeme in seen:
                    self._error(
                        token,
                        f"Binding '{token.lexeme}' is declared twice in this pattern.",
                        code=Code.INVALID_CHECKER_DECLARATION,
                    )
                seen.add(token.lexeme)
                self._define(token, self._substitute(item_ty, bindings))

            arm_types.append(
                self._check_match_arm(arm.body, arm_states, expected, self._pattern_token(pattern))
            )
            self._end_scope()

        if not wildcard:
            missing = [f"{scrutinee.name}.{name}" for name in info.variants if name not in covered]
            if missing:
                self._error(
                    expr.keyword,
                    "Non-exhaustive match; missing " + ", ".join(missing) + ".",
                    code=Code.MATCH_EXHAUSTIVENESS,
                )

        self._narrowings = self._merge_match_states(arm_states)
        return union(*arm_types)
