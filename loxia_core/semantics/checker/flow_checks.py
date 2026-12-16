# SPDX-License-Identifier: MIT OR Apache-2.0
"""Refinements, narrowing, termination and exception flow checks."""

from __future__ import annotations

from loxia_core.diagnostics.codes import Code
from loxia_core.frontend.expr import (
    Binary,
    Expr,
    Get,
    Grouping,
    Index,
    Is,
    Literal,
    Logical,
    This,
    Unary,
    Variable,
)
from loxia_core.frontend.stmt import (
    Block,
    Break,
    Continue,
    If,
    Raise,
    Return,
    Stmt,
    Try,
)
from loxia_core.frontend.token_type import TokenType
from loxia_core.frontend.tokens import Token
from loxia_core.frontend.ty import (
    ANY,
    BOOL,
    ERROR,
    INT,
    NEVER,
    NIL,
    STRING,
    ClassTy,
    InterfaceTy,
    ListTy,
    MapTy,
    Ty,
    UnionTy,
    erase_literals,
    falsy,
    is_nilable,
    literal_set,
    non_nil,
    truthy,
    union,
)
from loxia_core.semantics.checker.contract import CheckerContract
from loxia_core.semantics.checker.model import (
    THIS_ROOT,
)
from loxia_core.semantics.flow import (
    RefinementKey,
    RefinementState,
)


class FlowMixin(CheckerContract):
    """Refinements, narrowing, termination and exception flow checks."""

    def _refinements(self, expr: Expr, truth: bool) -> dict[RefinementKey, Ty]:
        if isinstance(expr, Grouping):
            return self._refinements(expr.expression, truth)

        if isinstance(expr, Unary) and expr.operator.type is TokenType.NOT:
            return self._refinements(expr.right, not truth)

        if isinstance(expr, Binary) and expr.operator.type in (
            TokenType.EQUAL_EQUAL,
            TokenType.NOT_EQUAL,
        ):
            left, right = expr.left, expr.right
            equal = expr.operator.type is TokenType.EQUAL_EQUAL
            if self._is_nil_literal(right):
                target = self._narrowable(left)
                if target is not None:
                    return self._nil_refinement(*target, truth, equal=equal)

            if self._is_nil_literal(left):
                target = self._narrowable(right)
                if target is not None:
                    return self._nil_refinement(*target, truth, equal=equal)

            # `x == <literal>` no ramo verdadeiro e `x != <literal>` no ramo falso fixam
            # o valor: o domínio singleton permite a exaustividade de `match` sem `_`.
            for target_expr, literal_expr in ((left, right), (right, left)):
                equality_refinement = self._literal_equality_refinement(
                    target_expr, literal_expr, truth, equal=equal
                )
                if equality_refinement is not None:
                    return equality_refinement

        if isinstance(expr, Is):
            target = self._narrowable(expr.left)
            if target is None:
                return {}

            key, current = target
            test_type = self._resolve_test_type(expr.test_type)
            narrowed = (
                self._narrow_to(current, test_type)
                if truth
                else self._narrow_away(current, test_type)
            )
            if narrowed is None or narrowed == current:
                return {}

            return {key: narrowed}

        if isinstance(expr, Logical) and (
            (expr.operator.type is TokenType.AND and truth)
            or (expr.operator.type is TokenType.OR and not truth)
        ):
            return self._merge_refinements(
                self._refinements(expr.left, truth),
                self._refinements(expr.right, truth),
            )

        target = self._narrowable(expr)
        if target is not None:
            key, current = target
            ty = truthy(current) if truth else falsy(current)
            return {key: ty} if ty != current else {}

        return {}

    def _literal_equality_refinement(
        self,
        target_expr: Expr,
        literal_expr: Expr,
        truth: bool,
        *,
        equal: bool,
    ) -> dict[RefinementKey, Ty] | None:
        """Estreita `x == literal` (verdadeiro) / `x != literal` (falso) para o valor.

        Só o mesmo tipo base estreita: `Int` com `Int`, `String` com `String`, `Bool`
        com `Bool`. Nada de `Int` x `Float` (não há promoção implícita no narrowing).
        O complemento (`x != literal` verdadeiro, `x == literal` falso) não é um
        conjunto finito e fica sem refino — a direção conservadora.
        """
        literal = self._literal_operand(literal_expr)
        if literal is None:
            return None
        value, base = literal
        target = self._narrowable(target_expr)
        if target is None:
            return None
        key, current = target
        if current != base:
            return None
        if (equal and truth) or (not equal and not truth):
            return {key: literal_set(base, (value,))}

        return None

    @staticmethod
    def _literal_operand(expr: Expr) -> tuple[object, Ty] | None:
        """Valor literal `Int`/`String`/`Bool` da expressão (nil tem refino próprio)."""
        if isinstance(expr, Grouping):
            return FlowMixin._literal_operand(expr.expression)
        if not isinstance(expr, Literal):
            return None
        value = expr.value
        if value is None:
            return None
        if isinstance(value, bool):
            return value, BOOL
        if isinstance(value, int):
            return value, INT
        if isinstance(value, str):
            return value, STRING

        return None

    def _narrowable(self, expr: Expr) -> tuple[RefinementKey, Ty] | None:
        key = self._refinement_path(expr)
        if key is None:
            return None
        current = self._peek_type(expr)
        if current is None or current is ERROR:
            return None
        return key, current

    def _refinement_path(self, expr: Expr) -> RefinementKey | None:
        """Caminho refinável: variável, `this` ou campos/índices literais encadeados."""
        while isinstance(expr, Grouping):
            expr = expr.expression
        if isinstance(expr, Variable):
            found = self._find_decl(expr.name.lexeme)
            if found is None:
                return None
            return found[0], expr.name.lexeme, ()

        if isinstance(expr, This):
            # `this` nunca é reatribuído; o índice sentinela não colide com escopos.
            if self._current_class is None and self._current_interface is None:
                return None
            return THIS_ROOT, "this", ()

        if isinstance(expr, Get):
            base = self._refinement_path(expr.object)
            if base is None:
                return None
            return base[0], base[1], base[2] + (("field", expr.name.lexeme),)

        if isinstance(expr, Index):
            base = self._refinement_path(expr.object)
            segment = self._literal_segment(expr.index)
            if base is None or segment is None:
                return None
            return base[0], base[1], base[2] + (segment,)

        return None

    def _literal_segment(self, expr: Expr) -> tuple[str, object] | None:
        if isinstance(expr, Grouping):
            return self._literal_segment(expr.expression)
        if not isinstance(expr, Literal):
            return None
        value = expr.value
        if value is None:
            return None
        return "index", (type(value).__name__, value)

    def _peek_type(self, expr: Expr) -> Ty | None:
        """Tipo atual sem reportar erro: usado só para calcular refinamentos."""
        while isinstance(expr, Grouping):
            expr = expr.expression
        if isinstance(expr, Variable):
            if self._find_decl(expr.name.lexeme) is None:
                return None
            return self._lookup(expr.name)

        if isinstance(expr, This):
            return self._this_type()

        if isinstance(expr, Get):
            return self._peek_member(self._peek_type(expr.object), expr.name.lexeme)

        if isinstance(expr, Index):
            base = self._peek_type(expr.object)
            if base is None or base is ANY or base is ERROR:
                return None
            if isinstance(base, UnionTy):
                members = [member for member in base.members if member is not NIL]
                if len(members) != 1:
                    return None
                base = members[0]
            if isinstance(base, ListTy):
                return base.element
            if isinstance(base, MapTy):
                return base.value
            return None

        return None

    def _peek_member(self, base: Ty | None, name: str) -> Ty | None:
        if base is None or base is ANY or base is ERROR:
            return None
        if isinstance(base, UnionTy):
            members = [member for member in base.members if member is not NIL]
            if len(members) != 1:
                return None
            base = members[0]
        if not isinstance(base, ClassTy):
            return None
        field = self._find_field(base.name, name)
        return field.ty if field is not None else None

    def _narrowed_at(self, key: RefinementKey) -> Ty | None:
        narrowed = self._narrowings.get(key)
        return erase_literals(narrowed) if narrowed is not None else None

    def _nil_refinement(
        self, key: RefinementKey, declared: Ty, truth: bool, *, equal: bool
    ) -> dict[RefinementKey, Ty]:
        if equal:
            # x == nil
            narrowed = (NIL if is_nilable(declared) else NEVER) if truth else non_nil(declared)
        else:
            # x != nil
            narrowed = non_nil(declared) if truth else (NIL if is_nilable(declared) else NEVER)

        return {key: narrowed} if narrowed != declared else {}

    def _refine_state(
        self, state: RefinementState, condition: Expr, truth: bool
    ) -> RefinementState | None:
        """Refina um estado pela condição; `None` quando o caminho é impossível.

        O teste nulo contraditório (ex.: `x == nil` com `x: String`) refina para `NEVER`;
        nesse caso a saída inteira é descartada em vez de virar um refino inventado.
        """
        saved = self._narrowings
        self._narrowings = dict(state)
        try:
            refinements = self._refinements(condition, truth)
            if any(ty is NEVER for ty in refinements.values()):
                return None
            self._apply_refinements(refinements)
            return dict(self._narrowings)
        finally:
            self._narrowings = saved

    def _resolve_test_type(self, ty: Ty) -> Ty:
        """Alvo do `is` para narrowing, sem emitir diagnóstico (já validado)."""
        if isinstance(ty, ClassTy):
            if ty.name in self._alias_resolved:
                return self._alias_resolved[ty.name]
            if not ty.args and ty.name in self._interfaces:
                return InterfaceTy(ty.name)
        return ty

    def _narrow_to(self, current: Ty, test: Ty) -> Ty | None:
        narrowed = self._intersect_types(current, test)
        if narrowed is NEVER or narrowed == current:
            return None

        return narrowed

    def _narrow_away(self, current: Ty, test: Ty) -> Ty | None:
        if current is ANY or current is ERROR:
            return None
        if self._is_test_subtype(current, test):
            return None
        if isinstance(current, UnionTy):
            remaining = [
                member for member in current.members if not self._is_test_subtype(member, test)
            ]
            if not remaining:
                return None
            narrowed = union(*remaining)
            return narrowed if narrowed != current else None

        return None

    def _merge_refinements(
        self, left: dict[RefinementKey, Ty], right: dict[RefinementKey, Ty]
    ) -> dict[RefinementKey, Ty]:
        result = dict(left)
        for name, ty in right.items():
            if name not in result:
                result[name] = ty
                continue

            merged = self._intersect_types(result[name], ty)
            if merged is NEVER:
                result.pop(name)
            else:
                result[name] = merged

        return result

    def _is_nil_literal(self, expr: Expr) -> bool:
        return isinstance(expr, Literal) and expr.value is None

    def _as_variable(self, expr: Expr) -> Variable | None:
        if isinstance(expr, Grouping):
            return self._as_variable(expr.expression)
        if isinstance(expr, Variable):
            return expr

        return None

    def _always_returns(self, stmt: Stmt, *, jumps: bool = False) -> bool:
        """O nó sempre sai do bloco? Com `jumps`, `break`/`continue` também contam."""
        if isinstance(stmt, (Break, Continue)):
            return jumps
        if isinstance(stmt, (Return, Raise)):
            return True
        if isinstance(stmt, Try):
            if stmt.finally_body is not None and self._body_always_returns(
                stmt.finally_body, jumps=jumps
            ):
                return True
            if not self._body_always_returns(stmt.body, jumps=jumps):
                return False
            return all(
                self._body_always_returns(clause.body, jumps=jumps) for clause in stmt.handlers
            )
        if isinstance(stmt, Block):
            return any(self._always_returns(inner, jumps=jumps) for inner in stmt.statements)
        if isinstance(stmt, If):
            return (
                stmt.else_branch is not None
                and self._always_returns(stmt.then_branch, jumps=jumps)
                and self._always_returns(stmt.else_branch, jumps=jumps)
            )

        return False

    def _body_always_returns(self, body: list[Stmt], *, jumps: bool = False) -> bool:
        return any(self._always_returns(stmt, jumps=jumps) for stmt in body)

    def _always_raises(self, stmt: Stmt) -> bool:
        """O nó sempre termina em `raise`? (contrato da anotação `-> Never`, #513)

        Espelha `_always_returns`, mas só `Raise` conta: `return`/`break`/`continue`
        saem do bloco sem divergir e não satisfazem `Never`. Laços e `match` ficam de
        fora por serem conservadores: um `while` pode não executar, e `match` é uma
        expressão cujos braços não podem conter `raise` (só expressões).
        """
        if isinstance(stmt, Raise):
            return True
        if isinstance(stmt, Try):
            if stmt.finally_body is not None and self._body_always_raises(stmt.finally_body):
                return True
            if not self._body_always_raises(stmt.body):
                return False
            return all(self._body_always_raises(clause.body) for clause in stmt.handlers)
        if isinstance(stmt, Block):
            return any(self._always_raises(inner) for inner in stmt.statements)
        if isinstance(stmt, If):
            return (
                stmt.else_branch is not None
                and self._always_raises(stmt.then_branch)
                and self._always_raises(stmt.else_branch)
            )

        return False

    def _body_always_raises(self, body: list[Stmt]) -> bool:
        return any(self._always_raises(stmt) for stmt in body)

    def _terminates(self, stmt: Stmt) -> bool:
        """`break`/`continue`/`return`/`raise`: o bloco não cai para a próxima instrução."""
        return self._always_returns(stmt, jumps=True)

    def _resolve_exception_type(self, token: Token) -> Ty:
        info = self._classes.get(token.lexeme)
        if info is None:
            self._error(token, f"Unknown exception type '{token.lexeme}'.", code=Code.UNKNOWN_TYPE)
            return ERROR
        if not self._is_subclass(token.lexeme, "Exception"):
            self._error(
                token,
                f"Type '{token.lexeme}' isn't an exception.",
                code=Code.TYPE_MISMATCH,
            )
            return ERROR

        return ClassTy(token.lexeme)
