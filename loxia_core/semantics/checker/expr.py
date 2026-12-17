# SPDX-License-Identifier: MIT OR Apache-2.0
"""Expression judgments."""

from __future__ import annotations

from loxia_core.diagnostics.codes import Code
from loxia_core.frontend.expr import (
    As,
    Assign,
    Binary,
    Conditional,
    ErrorExpr,
    Expr,
    Grouping,
    Index,
    IndexSet,
    InterpolatedString,
    Is,
    ListLiteral,
    Literal,
    LiteralPattern,
    Logical,
    MapLiteral,
    Match,
    Pattern,
    Range,
    Set,
    Super,
    This,
    TupleLiteral,
    Unary,
    Variable,
    VariantPattern,
    WildcardPattern,
)
from loxia_core.frontend.token_type import TokenType
from loxia_core.frontend.tokens import Token
from loxia_core.frontend.ty import (
    ANY,
    BOOL,
    BYTES,
    ERROR,
    FLOAT,
    INT,
    NEVER,
    NIL,
    RANGE,
    STRING,
    CastViewTy,
    ClassTy,
    EnumTy,
    FnTy,
    GenericFnTy,
    InterfaceTy,
    ListTy,
    LiteralSetTy,
    MapTy,
    TupleTy,
    Ty,
    TyVar,
    UnionTy,
    display,
    falsy,
    is_nilable,
    literal_set,
    non_nil,
    truthy,
    union,
)
from loxia_core.representation import same_rep
from loxia_core.semantics.checker.contract import CheckerContract
from loxia_core.semantics.flow import (
    RefinementState,
    join_exits,
)
from loxia_core.semantics.type_instrumentation import (
    SITE_BINDING,
    SITE_CAST,
    SITE_FIELD_WRITE,
    SITE_INDEX_WRITE,
    SITE_VIEW,
)


class ExprMixin(CheckerContract):
    """Expression judgments."""

    def visit_is_expr(self, expr: Is) -> Ty:
        test_type = self._resolve_type(expr.test_type, expr.operator)
        self._validate_is_type(test_type, expr.operator)

        if isinstance(expr.left, ListLiteral) and not expr.left.elements:
            element = self._expected_element(test_type)
            if element is not None:
                self._check(expr.left, ListTy(element), expr.left.bracket)
            else:
                self._infer(expr.left)
        elif isinstance(expr.left, MapLiteral) and not expr.left.entries:
            entry_types = self._expected_map(test_type)
            if entry_types is not None:
                key_ty, value_ty = entry_types
                self._check(expr.left, MapTy(key_ty, value_ty), expr.left.brace)
            else:
                self._infer(expr.left)
        else:
            self._infer(expr.left)

        return BOOL

    def visit_as_expr(self, expr: As) -> Ty:
        target = self._resolve_type(expr.target_type, expr.operator)
        self._validate_as_target(target, expr.operator)
        source = self._infer(expr.left)
        if source != ERROR and target not in (ANY, ERROR):
            self._record_probe(expr, target, SITE_CAST, expr.operator)

        if target == ERROR or source == ERROR:
            return ERROR
        if target == ANY:
            return ANY
        if isinstance(target, TyVar) and source != target:
            # Sem witness de runtime para o parâmetro de tipo (#615/ADR-0167):
            # `Any as T`, união→T e concreto→T não têm como ser verificados.
            self._error(
                expr.operator,
                f"Can't cast {display(source)} to {display(target)}.",
                code=Code.INVALID_CAST,
            )
            return ERROR
        if source in (ANY, target):
            if source == ANY and self._is_mutable_container(target):
                self._cast_view_nodes.add(expr)
                self._cast_view_aliases[expr] = self._expr_alias_keys(expr.left)
            return target
        if isinstance(target, FnTy):
            if isinstance(source, FnTy):
                if self._assignable_fn(target, source) and same_rep(target, source):
                    return target
            elif isinstance(source, (UnionTy, TyVar)):
                return target
            self._error(
                expr.operator,
                f"Can't cast {display(source)} to {display(target)}.",
                code=Code.INVALID_CAST,
            )
            return ERROR
        if isinstance(target, InterfaceTy):
            if isinstance(source, InterfaceTy):
                return target
            if isinstance(source, ClassTy) and self._implements_interface(source.name, target.name):
                return target
            if isinstance(source, UnionTy):
                return target
            if isinstance(source, TyVar) and target.name in source.bounds:
                return target
            self._error(
                expr.operator,
                f"Can't cast {display(source)} to {display(target)}.",
                code=Code.INVALID_CAST,
            )
            return ERROR
        if isinstance(source, UnionTy) and any(member == target for member in source.members):
            # `T | Nil as T` é o estreitamento explícito: o runtime confere e falha
            # com R1011 se o valor não for do tipo pedido.
            return target
        if isinstance(target, TupleTy):
            if source == target:
                return target
            self._error(
                expr.operator,
                f"Can't cast {display(source)} to {display(target)}.",
                code=Code.INVALID_CAST,
            )
            return ERROR
        if target in (INT, FLOAT):
            if source in (INT, FLOAT):
                return target
        elif isinstance(target, ClassTy):
            if isinstance(source, ClassTy):
                return target
        elif source == target and (
            isinstance(target, (ListTy, MapTy)) or target in (BOOL, STRING, NIL, RANGE)
        ):
            return target

        self._error(
            expr.operator,
            f"Can't cast {display(source)} to {display(target)}.",
            code=Code.INVALID_CAST,
        )
        return ERROR

    def _validate_as_target(self, ty: Ty, token: Token) -> None:
        if ty in (ERROR, ANY):
            return
        if isinstance(ty, TyVar):
            # `T as T` continua identidade; o cast dinâmico para um parâmetro de
            # tipo é recusado em `visit_as_expr` (#615/ADR-0167).
            return
        if isinstance(ty, FnTy):
            for param in ty.params:
                self._validate_is_type(param, token)
            self._validate_is_type(ty.ret, token)
            return
        if isinstance(ty, InterfaceTy):
            return
        if ty in (NIL, BOOL, INT, FLOAT, STRING, BYTES, RANGE):
            return
        if isinstance(ty, ClassTy):
            if ty.args:
                self._error(
                    token,
                    "as doesn't support type arguments on classes yet.",
                    code=Code.INVALID_CAST,
                )
            return
        if isinstance(ty, EnumTy):
            if ty.args:
                self._error(
                    token,
                    "as doesn't support type arguments on enums yet.",
                    code=Code.INVALID_CAST,
                )
            return
        if isinstance(ty, ListTy):
            self._validate_is_type(ty.element, token)
            return
        if isinstance(ty, MapTy):
            self._validate_is_type(ty.key, token)
            self._validate_is_type(ty.value, token)
            return
        if isinstance(ty, TupleTy):
            for item in ty.items:
                self._validate_is_type(item, token)
            return
        if isinstance(ty, UnionTy):
            self._error(
                token, "as doesn't support union types yet; narrow first.", code=Code.INVALID_CAST
            )
            return

        self._error(token, "as doesn't support this type yet.", code=Code.INVALID_CAST)

    def _validate_is_type(self, ty: Ty, token: Token) -> None:
        if ty in (ERROR, ANY, NEVER):
            return
        if isinstance(ty, FnTy):
            for param in ty.params:
                self._validate_is_type(param, token)
            self._validate_is_type(ty.ret, token)
            return
        if isinstance(ty, InterfaceTy):
            return
        if ty in (NIL, BOOL, INT, FLOAT, STRING, BYTES, RANGE):
            return
        if isinstance(ty, ClassTy):
            if ty.args:
                self._error(
                    token,
                    "is doesn't support type arguments on classes yet.",
                    code=Code.TYPE_ARGUMENTS,
                )
            return
        if isinstance(ty, EnumTy):
            if ty.args:
                self._error(
                    token,
                    "is doesn't support type arguments on enums yet.",
                    code=Code.TYPE_ARGUMENTS,
                )
            return
        if isinstance(ty, ListTy):
            self._validate_is_type(ty.element, token)
            return
        if isinstance(ty, MapTy):
            self._validate_is_type(ty.key, token)
            self._validate_is_type(ty.value, token)
            return
        if isinstance(ty, TupleTy):
            for item in ty.items:
                self._validate_is_type(item, token)
            return
        if isinstance(ty, UnionTy):
            for member in ty.members:
                self._validate_is_type(member, token)
            return

        self._error(token, "is doesn't support this type yet.", code=Code.INVALID_OPERANDS)

    # --- expressões ---

    def visit_assign_expr(self, expr: Assign) -> Ty:
        expected = self._lookup_declared(expr)
        assigned = self._check(expr.value, expected, expr.name, probe_site=SITE_BINDING)
        site = self._key_of_expr(expr)
        if self._heap_frames and not self._heap_frames[-1].writes:
            frame = self._heap_frames[-1]
            if site is None or self._scope_depth(site) < frame.scope_floor:
                # Escrita em capturada/global é observável pelo chamador.
                frame.writes = True
        if site is not None:
            index = site[0]
            self._invalidate(expr.name.lexeme, index, token=expr.name)
            if assigned != ERROR:
                key = (index, expr.name.lexeme, ())
                is_view = self._is_view_binding_type(assigned) and self._is_view_expr(expr.value)
                view_ty = expected if self._is_view_binding_type(expected) else assigned
                if is_view:
                    self._narrowings[key] = CastViewTy(view_ty)
                    self._view_aliases.update(self._expr_alias_keys(expr.value))
                else:
                    self._narrowings[key] = assigned
                self._record_alias_set(key, expr.value, is_view=is_view)
                self._mark_alias_carrier_binding(key, assigned, expr.value)
                source_ty = expected if expected != ERROR else assigned
                source = self._expr_provenance(expr.value, source_ty)
                self._store_binding_source(key, source_ty, source)
        return ERROR if assigned == ERROR else expected

    def visit_binary_expr(self, expr: Binary) -> Ty:
        left = self._infer(expr.left)
        right = self._infer(expr.right)
        operator = expr.operator
        if left == ERROR or right == ERROR:
            # O erro do operando já foi reportado; não derivar outro diagnóstico.
            return ERROR

        match operator.type:
            case TokenType.PLUS:
                if self._is_string(left) and self._is_string(right):
                    return STRING
                if left == ANY or right == ANY:
                    return ANY
                self._numeric(left, operator)
                self._numeric(right, operator)
                return self._promote(left, right, operator)
            case TokenType.MINUS | TokenType.STAR | TokenType.PERCENT:
                if left == ANY or right == ANY:
                    return ANY
                self._numeric(left, operator)
                self._numeric(right, operator)
                return self._promote(left, right, operator)
            case TokenType.SLASH:
                if left == ANY or right == ANY:
                    return ANY
                if isinstance(left, TyVar) or isinstance(right, TyVar):
                    self._error(
                        operator,
                        "Operator '/' always returns Float; it isn't "
                        "available on a type parameter.",
                        code=Code.INVALID_OPERANDS,
                    )
                    return ERROR
                self._numeric(left, operator)
                self._numeric(right, operator)
                return FLOAT
            case TokenType.SLASH_SLASH:
                return self._integer_result(left, right, operator)
            case TokenType.STAR_STAR:
                return self._power_type(left, right, operator)
            case (
                TokenType.AMPERSAND
                | TokenType.PIPE
                | TokenType.CARET
                | TokenType.LESS_LESS
                | TokenType.GREATER_GREATER
                | TokenType.GREATER_GREATER_GREATER
            ):
                return self._integer_result(left, right, operator)
            case TokenType.GREATER | TokenType.GREATER_EQUAL:
                return self._comparison(left, right, operator)
            case TokenType.LESS | TokenType.LESS_EQUAL:
                return self._comparison(left, right, operator)
            case TokenType.EQUAL_EQUAL | TokenType.NOT_EQUAL:
                return BOOL

        return ANY

    def _integer_result(self, left: Ty, right: Ty, operator: Token) -> Ty:
        if left == ANY or right == ANY:
            return ANY

        self._integer(left, operator)
        self._integer(right, operator)
        return INT

    def _integer(self, ty: Ty, token: Token) -> None:
        if ty in (INT, ANY):
            return

        self._error(token, "Operands must be integers.", lowerable=True, code=Code.INVALID_OPERANDS)

    def _power_type(self, left: Ty, right: Ty, operator: Token) -> Ty:
        if left == ANY or right == ANY:
            return ANY
        if isinstance(left, TyVar) or isinstance(right, TyVar):
            if (
                isinstance(left, TyVar)
                and isinstance(right, TyVar)
                and left == right
                and "Num" in left.bounds
            ):
                return left
            if (isinstance(left, TyVar) and left.bounds) or (
                isinstance(right, TyVar) and right.bounds
            ):
                self._error(
                    operator,
                    "Operands must be the same type parameter constrained by 'Num'.",
                    code=Code.INVALID_OPERANDS,
                )
            else:
                self._error(
                    operator,
                    "Operands must be numbers.",
                    code=Code.INVALID_OPERANDS,
                    lowerable=True,
                )
            return ERROR
        for ty in (left, right):
            if ty in (INT, FLOAT):
                continue
            self._error(
                operator, "Operands must be numbers.", lowerable=True, code=Code.INVALID_OPERANDS
            )
            return ERROR

        if left == FLOAT or right == FLOAT:
            return FLOAT

        return INT

    def _is_string(self, ty: Ty) -> bool:
        return ty == STRING

    def _comparison(self, left: Ty, right: Ty, operator: Token) -> Ty:
        if left == ANY or right == ANY:
            return BOOL
        if isinstance(left, TyVar) or isinstance(right, TyVar):
            if (
                isinstance(left, TyVar)
                and isinstance(right, TyVar)
                and left == right
                and "Ord" in left.bounds
            ):
                return BOOL
            if (isinstance(left, TyVar) and left.bounds) or (
                isinstance(right, TyVar) and right.bounds
            ):
                self._error(
                    operator,
                    "Comparisons need the same type parameter constrained by 'Ord'.",
                    code=Code.INVALID_OPERANDS,
                )
            else:
                self._error(
                    operator,
                    "Operands must be numbers.",
                    code=Code.INVALID_OPERANDS,
                    lowerable=True,
                )
            return BOOL
        if self._is_string(left) and self._is_string(right):
            return BOOL
        self._numeric(left, operator)
        self._numeric(right, operator)
        return BOOL

    def visit_grouping_expr(self, expr: Grouping) -> Ty:
        return self._infer(expr.expression)

    def visit_literal_expr(self, expr: Literal) -> Ty:
        value = expr.value
        if value is None:
            return NIL
        if isinstance(value, bool):
            return BOOL
        if isinstance(value, int):
            return INT
        if isinstance(value, float):
            return FLOAT
        if isinstance(value, str):
            return STRING

        return ANY

    def visit_list_expr(self, expr: ListLiteral) -> Ty:
        if not expr.elements:
            self._error(
                expr.bracket,
                "Can't infer the element type of an empty list; annotate it as List[T].",
                code=Code.INVALID_LIST,
            )
            return ListTy(ERROR)

        element = self._infer(expr.elements[0])
        for item in expr.elements[1:]:
            element = self._join_element(element, self._infer(item), expr.bracket)

        return ListTy(element)

    def _join_element(self, left: Ty, right: Ty, token: Token) -> Ty:
        if left == ERROR or right == ERROR:
            return ERROR
        if left == right:
            return left
        if left == ANY or right == ANY:
            return ANY
        if (left == INT and right == FLOAT) or (left == FLOAT and right == INT):
            return FLOAT
        if isinstance(left, UnionTy) or isinstance(right, UnionTy):
            self._error(
                token,
                "List elements must have a common type; annotate the list as "
                "List[A | B] to allow mixed elements.",
                code=Code.INVALID_LIST,
            )
            return ERROR
        if self._assignable(left, right):
            return left
        if self._assignable(right, left):
            return right

        self._error(
            token,
            "List elements must have a common type; found "
            f"{display(left)} and {display(right)}. Annotate as "
            f"List[{display(left)} | {display(right)}] to allow mixed elements.",
            code=Code.INVALID_LIST,
        )
        return ERROR

    def visit_interpolated_expr(self, expr: InterpolatedString) -> Ty:
        for part in expr.parts:
            if not isinstance(part, str):
                self._infer(part)

        return STRING

    def visit_map_expr(self, expr: MapLiteral) -> Ty:
        if not expr.entries:
            self._error(
                expr.brace,
                "Can't infer the key and value types of an empty map; annotate it as Map[K, V].",
                code=Code.INVALID_MAP,
            )
            return MapTy(ERROR, ERROR)

        key_ty = self._infer(expr.entries[0][0])
        value_ty = self._infer(expr.entries[0][1])
        for key, value in expr.entries[1:]:
            key_ty = self._join_map_key(key_ty, self._infer(key), expr.brace)
            value_ty = self._join_map_value(value_ty, self._infer(value), expr.brace)

        if not self._valid_map_key(key_ty):
            self._error(expr.brace, "Map keys must be String, Int or Bool.", code=Code.INVALID_MAP)
            key_ty = ERROR

        return MapTy(key_ty, value_ty)

    def _join_map_key(self, left: Ty, right: Ty, token: Token) -> Ty:
        if left == ERROR or right == ERROR:
            return ERROR
        if left == right:
            return left
        if left == ANY or right == ANY:
            return ANY
        if isinstance(left, UnionTy) or isinstance(right, UnionTy):
            self._error(
                token,
                "Map keys must have a common type; annotate the map as "
                "Map[K, V] to allow mixed keys.",
                code=Code.INVALID_MAP,
            )
            return ERROR
        if self._assignable(left, right):
            return left
        if self._assignable(right, left):
            return right

        self._error(
            token,
            "Map keys must have a common type; found "
            f"{display(left)} and {display(right)}. Annotate as "
            f"Map[{display(left)} | {display(right)}, V] to allow mixed keys.",
            code=Code.INVALID_MAP,
        )
        return ERROR

    def _join_map_value(self, left: Ty, right: Ty, token: Token) -> Ty:
        if left == ERROR or right == ERROR:
            return ERROR
        if left == right:
            return left
        if left == ANY or right == ANY:
            return ANY
        if (left == INT and right == FLOAT) or (left == FLOAT and right == INT):
            return FLOAT
        if isinstance(left, UnionTy) or isinstance(right, UnionTy):
            self._error(
                token,
                "Map values must have a common type; annotate the map as "
                "Map[K, V] to allow mixed values.",
                code=Code.INVALID_MAP,
            )
            return ERROR
        if self._assignable(left, right):
            return left
        if self._assignable(right, left):
            return right

        self._error(
            token,
            "Map values must have a common type; found "
            f"{display(left)} and {display(right)}. Annotate as "
            f"Map[K, {display(left)} | {display(right)}] to allow mixed values.",
            code=Code.INVALID_MAP,
        )
        return ERROR

    def _tuple_index(self, tuple_ty: TupleTy, index: Ty, expr: Index) -> Ty:
        if index not in (INT, ANY, ERROR):
            self._error(
                expr.bracket,
                f"Tuple index must be an integer, found {display(index)}.",
                code=Code.INVALID_LIST,
            )
            return ERROR

        literal = self._literal_int(expr.index)
        if literal is None:
            return union(*tuple_ty.items)
        if not 0 <= literal < len(tuple_ty.items):
            self._error(
                expr.bracket,
                f"Tuple index {literal} out of bounds for length {len(tuple_ty.items)}.",
                code=Code.INVALID_LIST,
            )
            return ERROR

        return tuple_ty.items[literal]

    def _literal_int(self, expr: Expr) -> int | None:
        if isinstance(expr, Grouping):
            return self._literal_int(expr.expression)
        if isinstance(expr, Literal) and type(expr.value) is int:
            return expr.value

        return None

    def visit_match_expr(self, expr: Match) -> Ty:
        return self._match(expr, None)

    def _match(self, expr: Match, expected: Ty | None) -> Ty:
        scrutinee = self._infer(expr.scrutinee)
        if scrutinee == ERROR:
            arm_states: list[RefinementState] = []
            for arm in expr.arms:
                pattern = arm.pattern
                if isinstance(pattern, VariantPattern):
                    self._begin_scope(arm)
                    try:
                        for token in pattern.bindings:
                            self._define(token, ERROR)
                        self._check_match_arm(
                            arm.body,
                            arm_states,
                            expected,
                            self._pattern_token(pattern),
                        )
                    finally:
                        self._end_scope()
                else:
                    self._check_match_arm(
                        arm.body,
                        arm_states,
                        expected,
                        self._pattern_token(pattern),
                    )
            self._narrowings = self._merge_match_states(arm_states)
            return ERROR
        if isinstance(scrutinee, EnumTy):
            return self._match_enum(expr, scrutinee, expected)
        if scrutinee in (INT, STRING, BOOL, NIL):
            return self._match_literal(expr, scrutinee, expected)

        self._error(
            expr.keyword,
            "match requires an enum, Int, String, Bool or nil value; narrow it first.",
            code=Code.TYPE_MISMATCH,
        )
        return ERROR

    def _pattern_token(self, pattern: Pattern) -> Token:
        if isinstance(pattern, VariantPattern):
            return pattern.variant
        return pattern.token

    def _check_match_arm(
        self,
        body: Expr,
        states: list[RefinementState],
        expected: Ty | None = None,
        token: Token | None = None,
    ) -> Ty:
        """Checa um braço a partir do estado de entrada e guarda a saída (ADR-0141).

        Cada braço parte do mesmo estado; o `match` não pode terminar com o refino do
        último braço avaliado.
        """
        base = dict(self._narrowings)
        try:
            if expected is None:
                result = self._infer(body)
            else:
                assert token is not None
                result = self._check(body, expected, token)
            states.append(dict(self._narrowings))
            return result
        finally:
            self._narrowings = base

    def _merge_match_states(self, states: list[RefinementState]) -> RefinementState:
        """Join dos braços, descartando refinos de escopos que já fecharam (bindings)."""
        live = [
            {key: ty for key, ty in state.items() if self._is_scope_active(key[0])}
            for state in states
        ]
        return join_exits(*live) if live else dict(self._narrowings)

    def _match_literal(self, expr: Match, scrutinee: Ty, expected: Ty | None = None) -> Ty:
        domain = self._literal_domain(expr.scrutinee, scrutinee)
        wildcard = False
        covered: set[tuple[str, object]] = set()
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

            if isinstance(pattern, VariantPattern):
                self._error(
                    pattern.enum,
                    f"Enum variant patterns don't match {display(scrutinee)}; "
                    "use a literal pattern or '_'.",
                    code=Code.TYPE_MISMATCH,
                )
                arm_types.append(
                    self._check_match_arm(
                        arm.body, arm_states, expected, self._pattern_token(pattern)
                    )
                )
                continue

            assert isinstance(pattern, LiteralPattern)
            if wildcard:
                self._error(pattern.token, "Unreachable match arm.", code=Code.UNREACHABLE_MATCH)

            literal_ty = self._literal_ty(pattern.value)
            if literal_ty != scrutinee:
                self._error(
                    pattern.token,
                    f"Pattern of type {display(literal_ty)} doesn't match {display(scrutinee)}.",
                    code=Code.TYPE_MISMATCH,
                )
                arm_types.append(
                    self._check_match_arm(
                        arm.body, arm_states, expected, self._pattern_token(pattern)
                    )
                )
                continue

            key = self._literal_key(pattern.value)
            if key in covered:
                self._error(pattern.token, "Unreachable match arm.", code=Code.UNREACHABLE_MATCH)
            covered.add(key)
            arm_types.append(
                self._check_match_arm(arm.body, arm_states, expected, self._pattern_token(pattern))
            )

        if not wildcard and domain is not None:
            missing = [value for value in domain.values if self._literal_key(value) not in covered]
            if missing:
                rendered = ", ".join(self._literal_text(value) for value in missing)
                self._error(
                    expr.keyword,
                    f"Non-exhaustive match; missing {rendered}.",
                    code=Code.MATCH_EXHAUSTIVENESS,
                )
        elif not wildcard:
            self._error(
                expr.keyword,
                "Non-exhaustive match; add a '_' arm.",
                code=Code.MATCH_EXHAUSTIVENESS,
            )

        self._narrowings = self._merge_match_states(arm_states)
        return union(*arm_types)

    def _literal_domain(self, expr: Expr, scrutinee: Ty) -> LiteralSetTy | None:
        """Domínio finito do scrutinee de `match`; `None` significa desconhecido.

        `Literal` é o próprio valor; um caminho estreitado por igualdade carrega o
        domínio cru guardado no narrowing; `Bool`/`Nil` têm domínio finito pelo tipo
        (dois/um valor). Qualquer outro caso é um domínio infinito e mantém o `_`.
        """
        if isinstance(expr, Grouping):
            return self._literal_domain(expr.expression, scrutinee)
        if isinstance(expr, Literal):
            return self._singleton_domain(expr.value)
        path = self._refinement_path(expr)
        if path is not None:
            narrowed = self._narrowings.get(path)
            if isinstance(narrowed, LiteralSetTy) and narrowed.base == scrutinee:
                return narrowed

        return self._finite_domain(scrutinee)

    @staticmethod
    def _singleton_domain(value: object) -> LiteralSetTy | None:
        if value is None:
            return literal_set(NIL, (None,))
        if isinstance(value, bool):
            # `Bool` tem exatamente dois valores: um literal `true`/`false` no fonte
            # ainda exige o outro braço (aceite da #520), então o domínio é o do tipo.
            return ExprMixin._finite_domain(BOOL)
        if isinstance(value, int):
            return literal_set(INT, (value,))
        if isinstance(value, str):
            return literal_set(STRING, (value,))

        return None

    @staticmethod
    def _finite_domain(ty: Ty) -> LiteralSetTy | None:
        """Domínio finito intrínseco do tipo base (só `Bool` e `Nil`)."""
        if ty == BOOL:
            return literal_set(BOOL, (False, True))
        if ty == NIL:
            return literal_set(NIL, (None,))

        return None

    @staticmethod
    def _literal_text(value: object) -> str:
        """Forma-fonte determinística de um valor na mensagem de exaustividade."""
        if value is None:
            return "nil"
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, int):
            return str(value)
        if isinstance(value, str):
            escaped = (
                value.replace("\\", "\\\\")
                .replace('"', '\\"')
                .replace("\n", "\\n")
                .replace("\r", "\\r")
                .replace("\t", "\\t")
            )
            return f'"{escaped}"'

        return str(value)

    @staticmethod
    def _literal_ty(value: object) -> Ty:
        if value is None:
            return NIL
        if isinstance(value, bool):
            return BOOL
        if isinstance(value, int):
            return INT
        return STRING

    @staticmethod
    def _literal_key(value: object) -> tuple[str, object]:
        if value is None:
            return ("nil", "")
        if isinstance(value, bool):
            return ("bool", value)
        if isinstance(value, int):
            return ("int", value)
        return ("string", value)

    def visit_tuple_expr(self, expr: TupleLiteral) -> Ty:
        return TupleTy(tuple(self._infer(element) for element in expr.elements))

    def visit_index_expr(self, expr: Index) -> Ty:
        key = self._refinement_path(expr)
        narrowed = self._narrowed_at(key) if key is not None else None
        if narrowed is not None:
            # O caminho estreitado devolve o valor refinado sem visitar o receptor; o
            # backend precisa do tipo do mapa/lista para baixar e desembrulhar o índice
            # (issue #236). Publicar o operando também mantém `storage_types` coerente.
            self._infer(expr.object)
            self._infer(expr.index)
            self._publish(expr, narrowed)
            if self._is_mutable_container(narrowed) and self._is_view_expr(expr.object):
                self._cast_view_nodes.add(expr)
            return narrowed

        obj = self._infer(expr.object)
        if isinstance(obj, GenericFnTy):
            self._error(
                expr.bracket,
                "Type arguments on a call aren't supported; let the checker infer them.",
                code=Code.TYPE_ARGUMENTS,
            )
            return ERROR

        index = self._infer(expr.index)

        if obj == ERROR:
            return ERROR
        if obj == ANY:
            self._error(
                expr.bracket,
                "Can't index a value of type `Any`; cast it with `as` first.",
                code=Code.ANY_ACCESS,
                notes=self._narrowing_notes(expr.object),
            )
            return ERROR
        if isinstance(obj, TupleTy):
            result = self._tuple_index(obj, index, expr)
            self._mark_tuple_index_view(expr, obj, result)
            return result
        if isinstance(obj, UnionTy) and all(isinstance(member, TupleTy) for member in obj.members):
            return union(
                *(
                    self._tuple_index(member, index, expr)
                    for member in obj.members
                    if isinstance(member, TupleTy)
                )
            )
        if isinstance(obj, MapTy):
            if not self._assignable(obj.key, index):
                self._error(
                    expr.bracket,
                    self._mismatch_message(obj.key, index),
                    notes=self._provenance_notes(expr.index, expr.bracket),
                    code=Code.TYPE_MISMATCH,
                    help=self._any_cast_help(obj.key, index),
                )
            if self._is_mutable_container(obj.value) and (
                self._is_view_expr(expr.object) or expr.object in self._element_view_nodes
            ):
                self._cast_view_nodes.add(expr)
            element_source = self._expr_provenance(expr.object, obj).element
            if (
                element_source is not None
                and element_source.view
                and self._is_mutable_container(obj.value)
            ):
                if element_source.stale:
                    self._stale_view_error(expr.bracket, obj.value)
                else:
                    self._cast_view_nodes.add(expr)
                    self._cast_view_aliases[expr] = set(element_source.aliases)
                    self._alias_carrier_nodes.add(expr)
            return obj.value
        if obj == BYTES:
            self._check_index_type(index, expr, expr.index, owner="Bytes")
            return INT
        if not isinstance(obj, ListTy):
            self._error(expr.bracket, "Only lists and maps can be indexed.", code=Code.INVALID_LIST)
            return ERROR

        self._check_index_type(index, expr, expr.index)
        if self._is_mutable_container(obj.element) and (
            self._is_view_expr(expr.object) or expr.object in self._element_view_nodes
        ):
            self._cast_view_nodes.add(expr)
        element_source = self._expr_provenance(expr.object, obj).element
        if (
            element_source is not None
            and element_source.view
            and self._is_mutable_container(obj.element)
        ):
            if element_source.stale:
                self._stale_view_error(expr.bracket, obj.element)
            else:
                self._cast_view_nodes.add(expr)
                self._cast_view_aliases[expr] = set(element_source.aliases)
                self._alias_carrier_nodes.add(expr)
        return obj.element

    def visit_index_set_expr(self, expr: IndexSet) -> Ty:
        self._mark_container_effect()
        result = self._index_set(expr)
        receiver_ty = self.types.get(expr.object)
        if self._is_view_expr(expr.object):
            if receiver_ty is not None and receiver_ty != ERROR:
                self._view_mutation_error(expr.bracket, receiver_ty)
        else:
            self._stale_views(keep_ty=receiver_ty, token=expr.bracket)
        base = self._refinement_path(expr.object)
        segment = self._literal_segment(expr.index)
        if base is not None and segment is not None:
            self._invalidate_shape((base[0], base[1], base[2] + (segment,)), token=expr.bracket)
        else:
            # Índice dinâmico não tem caminho: conservador, derruba tudo.
            self._invalidate_members(reason="write", token=expr.bracket)
        return result

    def _index_set(self, expr: IndexSet) -> Ty:
        obj = self._infer(expr.object)
        index = self._infer(expr.index)
        value = self._infer(expr.value)

        if obj == ANY:
            return value
        if obj == ERROR:
            return ERROR
        if isinstance(obj, MapTy):
            self._record_probe(
                expr.index,
                obj.key,
                SITE_INDEX_WRITE,
                self._expr_token(expr.index) or expr.bracket,
            )
            self._record_probe(
                expr.value,
                obj.value,
                SITE_INDEX_WRITE,
                self._expr_token(expr.value) or expr.bracket,
            )
            if not self._assignable(obj.key, index):
                self._error(
                    expr.bracket,
                    self._mismatch_message(obj.key, index),
                    notes=self._provenance_notes(expr.index, expr.bracket),
                    code=Code.TYPE_MISMATCH,
                    help=self._any_cast_help(obj.key, index),
                )
            if not self._assignable(obj.value, value):
                self._error(
                    expr.bracket,
                    self._mismatch_message(obj.value, value),
                    notes=self._provenance_notes(expr.value, expr.bracket),
                    code=Code.TYPE_MISMATCH,
                    help=self._any_cast_help(obj.value, value),
                )
            return value
        if not isinstance(obj, ListTy):
            self._error(expr.bracket, "Only lists and maps can be indexed.", code=Code.INVALID_LIST)
            return value

        self._record_probe(
            expr.index,
            INT,
            SITE_INDEX_WRITE,
            self._expr_token(expr.index) or expr.bracket,
        )
        self._record_probe(
            expr.value,
            obj.element,
            SITE_INDEX_WRITE,
            self._expr_token(expr.value) or expr.bracket,
        )
        self._check_index_type(index, expr, expr.index)
        if not self._assignable(obj.element, value):
            self._error(
                expr.bracket,
                self._mismatch_message(obj.element, value),
                notes=self._provenance_notes(expr.value, expr.bracket),
                code=Code.TYPE_MISMATCH,
                help=self._any_cast_help(obj.element, value),
            )

        return value

    def _check_index_type(
        self,
        index: Ty,
        expr: Index | IndexSet,
        index_expr: Expr | None = None,
        *,
        owner: str = "List",
    ) -> None:
        if index in (INT, ERROR):
            return

        notes = self._provenance_notes(index_expr, expr.bracket) if index_expr is not None else ()
        self._error(
            expr.bracket,
            f"{owner} index must be an integer, found {display(index)}.",
            code=Code.INVALID_LIST,
            notes=notes,
        )

    def visit_conditional_expr(self, expr: Conditional) -> Ty:
        condition = self._infer(expr.condition)
        base = dict(self._narrowings)
        self._apply_refinements(self._refinements(expr.condition, True))
        then_ty = self._infer(expr.then_branch)
        then_state = dict(self._narrowings)
        self._narrowings = dict(base)
        self._apply_refinements(self._refinements(expr.condition, False))
        else_ty = self._infer(expr.else_branch)
        else_state = dict(self._narrowings)
        # Só um dos braços roda: a saída é o merge, nunca o estado do último braço.
        self._narrowings = join_exits(then_state, else_state)
        if condition == ERROR:
            return ERROR
        return union(then_ty, else_ty)

    def visit_logical_expr(self, expr: Logical) -> Ty:
        left = self._infer(expr.left)
        after_left = dict(self._narrowings)
        operator = expr.operator.type

        # `and`/`or` checam o direito com o refino do esquerdo; `??` não tem condição
        # booleana, então o direito parte do estado depois do esquerdo.
        if operator is TokenType.QUESTION_QUESTION:
            skip: RefinementState | None = after_left
            right_start: RefinementState | None = after_left
        elif operator is TokenType.AND:
            skip = self._refine_state(after_left, expr.left, False)
            right_start = self._refine_state(after_left, expr.left, True)
        else:
            skip = self._refine_state(after_left, expr.left, True)
            right_start = self._refine_state(after_left, expr.left, False)

        self._narrowings = dict(right_start if right_start is not None else after_left)
        if operator is TokenType.QUESTION_QUESTION and left != ANY and is_nilable(left):
            expected = non_nil(left)
            if isinstance(expr.right, ListLiteral) and self._expected_element(expected) is not None:
                right = self._check(expr.right, expected, expr.operator)
            else:
                right = self._infer(expr.right)
        else:
            right = self._infer(expr.right)
        right_state = dict(self._narrowings)

        # O direito pode não rodar (`and`/`or` em curto-circuito, `??` com valor):
        # a saída é o merge dos dois caminhos (ADR-0141).
        exits = [
            state
            for state in (skip, right_state if right_start is not None else None)
            if state is not None
        ]
        self._narrowings = join_exits(*exits) if exits else {}

        if operator is TokenType.QUESTION_QUESTION:
            if left == ANY:
                return ANY
            if not is_nilable(left):
                return left
            fallback = non_nil(left)
            # O resultado é `fallback` ou `right`; quando um é atribuível ao outro,
            # o tipo comum evita uma união de não-escalares que o backend não
            # representa (`I? ?? C` → `I`, ADR-0146/#221). `_assignable(expected,
            # actual)` = actual cabe em expected, então o lado que recebe é o mais
            # largo.
            if self._assignable(fallback, right):
                return fallback
            if self._assignable(right, fallback):
                return right
            return union(fallback, right)
        if operator is TokenType.OR:
            return union(truthy(left), right)

        return union(falsy(left), right)

    def visit_range_expr(self, expr: Range) -> Ty:
        start = self._infer(expr.start)
        end = self._infer(expr.end)
        if start == ERROR or end == ERROR:
            return ERROR

        invalid = False
        for bound in (start, end):
            if bound in (INT, ANY):
                continue
            self._error(expr.operator, "Range bounds must be integers.", code=Code.INVALID_OPERANDS)
            invalid = True

        return ERROR if invalid else RANGE

    def visit_set_expr(self, expr: Set) -> Ty:
        self._mark_heap_effect()
        obj = self._infer(expr.object)
        if obj == ERROR:
            self._infer(expr.value)
            return ERROR

        if obj == ANY:
            self._infer(expr.value)
            self._error(
                expr.name,
                "Can't assign a field on `Any`; cast the receiver with `as` first.",
                code=Code.ANY_ACCESS,
                notes=self._narrowing_notes(expr.object),
            )
            return ERROR

        if isinstance(obj, InterfaceTy):
            self._infer(expr.value)
            self._error(
                expr.name, f"Interface '{obj.name}' has no fields.", code=Code.UNDEFINED_NAME
            )
            return ANY

        if not isinstance(obj, ClassTy):
            self._infer(expr.value)
            self._error(expr.name, "Only instances have fields.", code=Code.TYPE_MISMATCH)
            return ANY

        field_info = self._find_field(obj.name, expr.name.lexeme)
        if field_info is None:
            self._infer(expr.value)
            self._error(
                expr.name,
                f"Undefined field '{expr.name.lexeme}'.",
                code=Code.UNDEFINED_NAME,
            )
            return ANY

        field_ty = self._substitute(field_info.ty, self._class_bindings(obj))
        value = self._check(
            expr.value,
            field_ty,
            expr.name,
            probe_site=SITE_FIELD_WRITE,
        )
        value_is_view = self._is_view_expr(expr.value)
        value_is_carrier = self._is_alias_carrier_expr(expr.value)
        value_aliases = self._expr_alias_keys(expr.value)
        source = self._expr_provenance(expr.value, field_ty)

        path = self._refinement_path(expr.object)
        if path is not None:
            field_key = (path[0], path[1], path[2] + (("field", expr.name.lexeme),))
            self._invalidate_shape(field_key, token=expr.name)
            if self._is_view_binding_type(field_ty) and value_is_view:
                self._narrowings[field_key] = CastViewTy(field_ty, stale=source.stale)
            self._store_binding_source(field_key, field_ty, source)
            if source.view or value_is_view or value_is_carrier or bool(value_aliases):
                self._alias_carrier_keys.add((path[0], path[1], ()))
        else:
            self._invalidate_members(reason="write", token=expr.name)
        if self._is_view_binding_type(field_ty) and value_is_view:
            self._record_field_view(field_info.token, field_ty, stale=source.stale)

        is_initializer_this = self._in_initializer and isinstance(expr.object, This)
        if not field_info.mutable and not is_initializer_this:
            self._error(
                expr.name,
                f"Can't assign to immutable field '{expr.name.lexeme}'.",
                code=Code.INVALID_CHECKER_DECLARATION,
            )

        return value

    def visit_super_expr(self, expr: Super) -> Ty:
        if self._current_class is None or self._current_class.superclass is None:
            return ERROR

        method = self._find_method(self._current_class.superclass, expr.method.lexeme)
        if method is None:
            self._error(
                expr.method,
                f"Undefined property '{expr.method.lexeme}'.",
                code=Code.UNDEFINED_NAME,
            )
            return ERROR

        return method

    def _this_type(self) -> Ty:
        """Tipo de `this` no corpo corrente (classe, interface ou erro fora de corpo)."""
        if self._current_interface is not None:
            return InterfaceTy(self._current_interface.name)
        if self._current_class is None:
            return ERROR

        return ClassTy(self._current_class.name, self._current_class.type_params)

    def visit_this_expr(self, expr: This) -> Ty:
        return self._this_type()

    def visit_unary_expr(self, expr: Unary) -> Ty:
        right = self._infer(expr.right)
        if right == ERROR:
            return ERROR

        if expr.operator.type is TokenType.NOT:
            return BOOL
        if expr.operator.type is TokenType.TILDE:
            if right == ANY:
                return ANY
            if right == INT:
                return INT
            self._error(
                expr.operator,
                "Operand must be an integer.",
                lowerable=True,
                code=Code.INVALID_OPERANDS,
            )
            return ERROR
        if right == ANY:
            return ANY
        if isinstance(right, TyVar):
            if "Num" in right.bounds:
                return right
            if right.bounds:
                self._error(
                    expr.operator,
                    f"Type parameter '{right.name}' needs a 'Num' constraint.",
                    code=Code.INVALID_OPERANDS,
                )
                return ERROR
            self._error(
                expr.operator,
                "Operand must be a number.",
                code=Code.INVALID_OPERANDS,
                lowerable=True,
            )
            return ERROR
        if right in (INT, FLOAT):
            return right

        self._error(
            expr.operator, "Operand must be a number.", lowerable=True, code=Code.INVALID_OPERANDS
        )
        return ERROR

    def visit_error_expr(self, expr: ErrorExpr) -> Ty:
        return ERROR

    def visit_variable_expr(self, expr: Variable) -> Ty:
        if expr.name.lexeme in self._interfaces:
            self._error(
                expr.name,
                f"Interface '{expr.name.lexeme}' is a type, not a value.",
                code=Code.UNDEFINED_NAME,
            )
            return ERROR
        site = self._key_of_expr(expr)
        if site is not None:
            key = (site[0], expr.name.lexeme, ())
            value = self._narrowings.get(key)
            if isinstance(value, CastViewTy) and value.stale:
                self._error(
                    expr.name,
                    f"The cast from `Any` to {display(value.base)} is stale after a mutation; "
                    "cast again with `as` before using it.",
                    code=Code.ANY_ACCESS,
                )
                return ERROR
            current = self._lookup(expr)
            if isinstance(value, CastViewTy):
                # Um cast novo (não-stale) já validou a promessa; só aliases sem
                # CastViewTy próprio (ex.: opcional/união) consultam o grafo de views.
                self._record_probe(expr, value.base, SITE_VIEW, expr.name)
                return current
            stale_alias = self._stale_alias_view(key, current)
            if stale_alias is not None:
                self._error(
                    expr.name,
                    f"The cast from `Any` to {display(stale_alias.base)} is stale after a mutation; "
                    "cast again with `as` before using it.",
                    code=Code.ANY_ACCESS,
                )
                return ERROR
            return current
        return self._lookup(expr)
