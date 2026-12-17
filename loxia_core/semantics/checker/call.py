# SPDX-License-Identifier: MIT OR Apache-2.0
"""Call, member access and generic inference judgments."""

from __future__ import annotations

from loxia_core.diagnostics.codes import Code
from loxia_core.diagnostics.diagnostic import (
    Applicability,
    Edit,
    Fix,
    Span,
)
from loxia_core.execution.bytes_api import BYTES_METHODS
from loxia_core.frontend.expr import (
    Call,
    Expr,
    Get,
    Lambda,
    ListLiteral,
    MapLiteral,
    Match,
    TupleLiteral,
)
from loxia_core.frontend.spans import span_of_token
from loxia_core.frontend.tokens import Token
from loxia_core.frontend.ty import (
    ANY,
    BOOL,
    BYTES,
    ERROR,
    FLOAT,
    INT,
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
    MapTy,
    NativeFnTy,
    NativeModuleTy,
    TupleTy,
    Ty,
    TyVar,
    UnionTy,
    display,
    union,
)
from loxia_core.semantics.checker.contract import CheckerContract
from loxia_core.semantics.checker.model import (
    GenericFnInstance,
    _short_name,
)
from loxia_core.semantics.type_instrumentation import (
    SITE_ARGUMENT,
    SITE_VIEW,
)


class CallMixin(CheckerContract):
    """Call, member access and generic inference judgments."""

    def visit_call_expr(self, expr: Call) -> Ty:
        result = self._infer_call(expr, None, expr.paren)
        # Nativas puras (`print`, `len`, `str`, `chars`, `range`, métodos de
        # `List`/`Map`) não podem mutar campos; manter o refino evita um falso
        # `E3025` em `if (c.x is T) { print(c.x.n); c.x.n = 5 }`. Uma chamada de
        # usuário pode mutar containers por alias e invalida views de cast.
        self._after_call_effects(expr, expr.paren, result=result)
        callee = expr.callee
        if (
            isinstance(callee, Get)
            and self._is_view_expr(callee.object)
            and self._is_mutable_container(result)
        ):
            self._cast_view_nodes.add(expr)
        return result

    def _infer_call(self, expr: Call, expected: Ty | None, token: Token) -> Ty:
        callee = self._infer(expr.callee)
        self._record_call_heap_effect(expr, callee)
        if isinstance(callee, GenericFnTy):
            return self._infer_generic_call(expr, callee, expected, token)
        if isinstance(callee, ClassObjectTy):
            info = self._classes.get(callee.name)
            if info is not None and info.type_params:
                return self._infer_class_construction(expr, callee, expected, token)

        signature = self._call_signature(callee, expr)
        arguments: list[Ty] = []

        for index, argument in enumerate(expr.arguments):
            expected_ty: Ty | None = None
            if signature is not None:
                if signature.variadic and index >= signature.fixed_params:
                    expected_ty = signature.params[-1]
                elif index < len(signature.params):
                    expected_ty = signature.params[index]
            expected_param = (
                self._expected_element(expected_ty) if expected_ty is not None else None
            )
            if expected_ty is not None and not (expr.spread and index == len(expr.arguments) - 1):
                # Instrumentação (#518): o argumento normal é checado contra o
                # parâmetro em `_check_call`/`_call_native`, mas o valor só existe
                # no runtime. Registra aqui para cobrir também nativas e literais.
                self._record_probe(
                    argument,
                    expected_ty,
                    SITE_ARGUMENT,
                    self._expr_token(argument) or expr.paren,
                )

            if isinstance(argument, (Lambda, Match)) and expected_ty is not None:
                arguments.append(self._check(argument, expected_ty, expr.paren))
            elif (
                (isinstance(argument, ListLiteral) and expected_param is not None)
                or (
                    isinstance(argument, MapLiteral)
                    and expected_ty is not None
                    and self._expected_map(expected_ty) is not None
                )
                or (isinstance(argument, TupleLiteral) and isinstance(expected_ty, TupleTy))
            ):
                assert expected_ty is not None
                arguments.append(self._check(argument, expected_ty, expr.paren))
            elif isinstance(argument, Call) and expected_ty is not None:
                enum_name = self._enum_constructor_name(argument)
                expected_enum = (
                    self._expected_enum(expected_ty, enum_name) if enum_name is not None else None
                )
                if expected_enum is None:
                    arguments.append(self._infer(argument))
                else:
                    arguments.append(self._check(argument, expected_enum, expr.paren))
            else:
                arguments.append(self._infer(argument))

        return self._call_type(callee, expr, arguments)

    def _native_signature(self, name: str) -> FnTy | None:
        if name == "chars":
            return FnTy((STRING,), ListTy(STRING), 1)
        if name == "len":
            return FnTy((ANY,), INT, 1)
        if name in {"str", "repr"}:
            return FnTy((ANY,), STRING, 1)
        if name == "print":
            return FnTy((ANY,), NIL, 1)

        return None

    def _call_signature(self, callee: Ty, expr: Call) -> FnTy | None:
        if isinstance(callee, NativeFnTy):
            return self._native_signature(callee.name)
        if isinstance(callee, FnTy):
            return callee
        if isinstance(callee, ClassObjectTy):
            info = self._classes.get(callee.name)
            if info is None:
                return None
            return self._initializer(info) or FnTy((), ClassTy(callee.name), 0)
        if isinstance(callee, UnionTy):
            members = list(callee.members)
            if expr.optional:
                members = [member for member in members if member != NIL]
            if len(members) != 1:
                return None

            member = members[0]
            if isinstance(member, FnTy):
                return member
            if isinstance(member, ClassObjectTy):
                info = self._classes.get(member.name)
                if info is None:
                    return None
                return self._initializer(info) or FnTy((), ClassTy(member.name), 0)

        return None

    def _call_type(self, callee: Ty, expr: Call, arguments: list[Ty]) -> Ty:
        if callee == ERROR:
            return ERROR
        if callee == ANY:
            self._error(
                expr.paren,
                "Can't call a value of type `Any`; cast it with `as` first.",
                code=Code.ANY_ACCESS,
                notes=self._narrowing_notes(expr.callee),
            )
            return ERROR

        nilable = callee == NIL or (
            isinstance(callee, UnionTy) and any(member == NIL for member in callee.members)
        )
        if nilable and not expr.optional:
            self._error(
                expr.paren,
                "Can only call functions and classes.",
                code=Code.NOT_CALLABLE,
            )
            return ERROR
        if callee == NIL:
            return NIL

        members = list(callee.members) if isinstance(callee, UnionTy) else [callee]
        if expr.optional:
            members = [member for member in members if member != NIL]
        if not members:
            return NIL
        if any(member != members[0] for member in members):
            self._error(
                expr.paren,
                "Can only call functions and classes.",
                code=Code.NOT_CALLABLE,
            )
            return ERROR

        callable_ty = members[0]
        result: Ty

        if isinstance(callable_ty, ClassObjectTy):
            info = self._classes.get(callable_ty.name)
            if info is None:
                self._error(
                    expr.paren,
                    f"Unknown class '{callable_ty.name}'.",
                    code=Code.UNKNOWN_TYPE,
                )
                return ERROR

            signature = self._initializer(info) or FnTy((), ClassTy(callable_ty.name), 0)
            self._check_call(expr.paren, signature, arguments, expr.spread, expr)
            result = ClassTy(callable_ty.name)
        elif isinstance(callable_ty, FnTy):
            self._check_call(expr.paren, callable_ty, arguments, expr.spread, expr)
            result = callable_ty.ret
        elif isinstance(callable_ty, NativeFnTy):
            result = self._call_native(callable_ty, expr, arguments)
        else:
            self._error(
                expr.paren,
                "Can only call functions and classes.",
                code=Code.NOT_CALLABLE,
            )
            return ERROR

        return union(result, NIL) if expr.optional and nilable else result

    def _call_native(self, callee: NativeFnTy, expr: Call, arguments: list[Ty]) -> Ty:
        if expr.spread:
            self._error(
                expr.paren,
                "Spread arguments are only supported for variadic functions.",
                code=Code.ARITY_MISMATCH,
            )
            return ERROR
        for expression, argument in zip(expr.arguments, arguments, strict=True):
            if isinstance(argument, GenericFnTy):
                token = self._expr_token(expression) or expr.paren
                self._generic_value_error(token, argument.name)
                return ERROR
        if callee.name == "len":
            if len(arguments) != 1:
                self._error(
                    expr.paren,
                    f"Expected 1 arguments but got {len(arguments)}.",
                    code=Code.ARITY_MISMATCH,
                )
                return ERROR

            argument = arguments[0]
            if not self._is_len_able(argument):
                self._error(
                    expr.paren,
                    f"Expected a string, a list or a map, found {display(argument)}.",
                    code=Code.INVALID_OPERANDS,
                    notes=self._argument_notes(expr, 1, expr.paren),
                )
                return ERROR

            return INT

        if callee.name == "chars":
            if len(arguments) != 1:
                self._error(
                    expr.paren,
                    f"Expected 1 arguments but got {len(arguments)}.",
                    code=Code.ARITY_MISMATCH,
                )
                return ERROR

            argument = arguments[0]
            if argument == ERROR:
                return ERROR
            if argument != ANY and not self._is_string(argument):
                self._error(
                    expr.paren,
                    f"chars() expects a string, found {display(argument)}.",
                    code=Code.INVALID_OPERANDS,
                    notes=self._argument_notes(expr, 1, expr.paren),
                )
                return ERROR

            return ListTy(STRING)

        if callee.name in {"str", "repr"}:
            if len(arguments) != 1:
                self._error(
                    expr.paren,
                    f"Expected 1 arguments but got {len(arguments)}.",
                    code=Code.ARITY_MISMATCH,
                )
                return ERROR

            if arguments[0] == ERROR:
                return ERROR

            return STRING

        if callee.name == "print":
            if len(arguments) != 1:
                self._error(
                    expr.paren,
                    f"Expected 1 arguments but got {len(arguments)}.",
                    code=Code.ARITY_MISMATCH,
                )
                return ERROR

            return NIL

        if callee.name.startswith("math."):
            return self._call_math(callee.name, expr, arguments)

        self._error(
            expr.paren,
            "Can only call functions and classes.",
            code=Code.NOT_CALLABLE,
        )
        return ERROR

    def _call_math(self, name: str, expr: Call, arguments: list[Ty]) -> Ty:
        expected = (
            3
            if name == "math.clamp"
            else 2
            if name
            in {
                "math.min",
                "math.max",
            }
            else 1
        )
        if len(arguments) != expected:
            self._error(
                expr.paren,
                f"Expected {expected} arguments but got {len(arguments)}.",
                code=Code.ARITY_MISMATCH,
            )
            return ERROR

        if any(argument == ERROR for argument in arguments):
            return ERROR
        if name == "math.abs":
            return self._math_numeric_result("math.abs", arguments, expr.paren, expr.arguments)
        if name in {"math.min", "math.max", "math.clamp"}:
            return self._math_numeric_result(name, arguments, expr.paren, expr.arguments)

        self._error(
            expr.paren,
            "Can only call functions and classes.",
            code=Code.NOT_CALLABLE,
        )
        return ERROR

    def _math_numeric_result(
        self,
        name: str,
        arguments: list[Ty],
        token: Token,
        expressions: list[Expr],
    ) -> Ty:
        for index, argument in enumerate(arguments):
            if index < len(expressions):
                self._record_probe(
                    expressions[index],
                    union(INT, FLOAT),
                    SITE_ARGUMENT,
                    self._expr_token(expressions[index]) or token,
                )
            if argument == ANY:
                continue
            if argument in (INT, FLOAT):
                continue
            notes = (
                self._provenance_notes(expressions[index], token)
                if index < len(expressions)
                else ()
            )
            self._error(
                token,
                f"{name}() expects numbers.",
                code=Code.MATH_ARGUMENT,
                notes=notes,
            )
            return ERROR

        if any(argument == FLOAT for argument in arguments):
            return FLOAT
        if all(argument == INT for argument in arguments):
            return INT
        return union(INT, FLOAT)

    def _is_len_able(self, ty: Ty) -> bool:
        if ty in (ANY, STRING, BYTES, ERROR) or isinstance(ty, ListTy):
            return True
        if isinstance(ty, MapTy):
            return True
        if isinstance(ty, TupleTy):
            return True
        if isinstance(ty, UnionTy):
            return all(self._is_len_able(member) for member in ty.members)

        return False

    def _check_call(
        self,
        token: Token,
        signature: FnTy,
        arguments: list[Ty],
        spread: bool = False,
        expr: Call | None = None,
    ) -> None:
        fixed = signature.fixed_params
        minimum = signature.min_params
        count = len(arguments)

        if spread:
            if not signature.variadic:
                self._error(
                    token,
                    "Spread arguments are only supported for variadic functions.",
                    code=Code.ARITY_MISMATCH,
                )
                return
            if count != fixed + 1:
                self._error(
                    token,
                    "Spread arguments only fill the variadic parameter; "
                    "pass the fixed parameters explicitly.",
                    code=Code.ARITY_MISMATCH,
                )
                return
            for index, argument in enumerate(arguments[:-1], start=1):
                if isinstance(argument, GenericFnTy):
                    self._generic_value_error(token, argument.name)
                    continue
                self._record_argument_probe(expr, index, signature.params[index - 1], token)
                if not self._assignable(signature.params[index - 1], argument):
                    self._argument_error(
                        token, index, signature.params[index - 1], argument, call=expr
                    )
            expected_list = ListTy(signature.params[-1])
            self._record_argument_probe(expr, count, expected_list, token)
            if not self._assignable(expected_list, arguments[-1]):
                self._argument_error(token, count, expected_list, arguments[-1], call=expr)
            return

        if signature.variadic:
            if count < minimum:
                self._error(
                    token,
                    f"Expected at least {minimum} arguments but got {count}.",
                    code=Code.ARITY_MISMATCH,
                    lowerable=True,
                )
                return
            for index, argument in enumerate(arguments, start=1):
                if isinstance(argument, GenericFnTy):
                    self._generic_value_error(token, argument.name)
                    continue
                expected = (
                    signature.params[index - 1] if index - 1 < fixed else signature.params[-1]
                )
                self._record_argument_probe(expr, index, expected, token)
                if not self._assignable(expected, argument):
                    self._argument_error(token, index, expected, argument, call=expr)
            return

        maximum = len(signature.params)
        if not minimum <= count <= maximum:
            if minimum == maximum:
                message = f"Expected {minimum} arguments but got {count}."
            elif count < minimum:
                message = f"Expected at least {minimum} arguments but got {count}."
            else:
                message = f"Expected {minimum} to {maximum} arguments but got {count}."
            fixes: tuple[Fix, ...] = ()
            if (
                count > maximum
                and not spread
                and expr is not None
                and expr.arg_ends
                and maximum > 0
                and len(expr.commas) >= maximum
            ):
                start = expr.commas[maximum - 1]
                end = expr.arg_ends[-1]
                start_span = span_of_token(start, self._source_file)
                end_span = span_of_token(end, self._source_file)
                fixes = (
                    Fix(
                        Applicability.UNSAFE,
                        "Remove the extra arguments.",
                        (
                            Edit(
                                Span(
                                    start_span.file,
                                    start_span.start,
                                    end_span.end,
                                ),
                                "",
                            ),
                        ),
                    ),
                )
            self._error(
                token,
                message,
                code=Code.ARITY_MISMATCH,
                lowerable=True,
                fixes=fixes,
            )
            return

        for index, (argument, param) in enumerate(
            zip(arguments, signature.params, strict=False), start=1
        ):
            if isinstance(argument, GenericFnTy):
                self._generic_value_error(token, argument.name)
                continue
            self._record_argument_probe(expr, index, param, token)
            if not self._assignable(param, argument):
                self._argument_error(token, index, param, argument, call=expr)

    def _instantiate_generic(self, callee: GenericFnTy) -> GenericFnTy:
        fresh = [
            self._fresh_type_var(parameter.name, parameter.bounds)
            for parameter in callee.type_params
        ]
        mapping: dict[TyVar, Ty] = {
            parameter: variable
            for parameter, variable in zip(callee.type_params, fresh, strict=True)
        }
        fn = self._substitute(callee.fn, mapping)
        assert isinstance(fn, FnTy)
        return GenericFnTy(callee.name, tuple(fresh), fn)

    def _infer_class_construction(
        self,
        expr: Call,
        callee: ClassObjectTy,
        expected: Ty | None,
        token: Token,
    ) -> Ty:
        if expr.spread:
            self._error(
                expr.paren,
                "Spread arguments are only supported for variadic functions.",
                code=Code.ARITY_MISMATCH,
            )
            return ERROR
        info = self._classes[callee.name]
        fresh = tuple(self._fresh_type_var(type_param.name) for type_param in info.type_params)
        mapping: dict[TyVar, Ty] = dict(zip(info.type_params, fresh, strict=True))
        # `init` herdado: `B(A)` sem `init` chama o `init` de `A`, mas o resultado é
        # uma instância de `B`. O template é sempre a própria classe.
        initializer = self._initializer(info)
        result_template = self._substitute(ClassTy(info.name, info.type_params), mapping)
        base = initializer or FnTy((), result_template, 0)
        signature_ty = self._substitute(base, mapping)
        assert isinstance(signature_ty, FnTy)
        signature = signature_ty
        bindings: dict[TyVar, Ty] = {}

        if (
            isinstance(expected, ClassTy)
            and expected.name == info.name
            and len(expected.args) == len(fresh)
        ):
            for variable, expected_arg in zip(fresh, expected.args, strict=True):
                bindings[variable] = expected_arg
        elif expected is not None and expected not in (ANY, ERROR):
            self._unify(result_template, expected, bindings, token)

        maximum = len(signature.params)
        minimum = signature.min_params
        count = len(expr.arguments)
        if not minimum <= count <= maximum:
            if minimum == maximum:
                message = f"Expected {minimum} arguments but got {count}."
            elif count < minimum:
                message = f"Expected at least {minimum} arguments but got {count}."
            else:
                message = f"Expected {minimum} to {maximum} arguments but got {count}."
            self._error(token, message, code=Code.ARITY_MISMATCH)
            return ERROR

        previous = (self._generic_bindings, self._generic_origins)
        self._generic_bindings = bindings
        self._generic_origins = {}
        had_error = False
        try:
            for index, argument in enumerate(expr.arguments):
                if index >= len(signature.params):
                    break
                template = signature.params[index]
                parameter_type = self._substitute(template, bindings)
                actual = self._check_generic_argument(
                    argument,
                    parameter_type,
                    bindings,
                    token,
                    index + 1,
                    template,
                    probe_site=SITE_ARGUMENT,
                )
                if actual == ERROR:
                    had_error = True
        finally:
            self._generic_bindings, self._generic_origins = previous
        if had_error:
            return ERROR

        result = self._substitute(result_template, bindings)
        unbound = self._unbound_type_vars(result, fresh)
        if unbound:
            if not self._mode.any_consistent:
                names = ", ".join(f"'{member.name}'" for member in unbound)
                self._error(
                    token,
                    f"Can't infer type argument(s) {names} for '{info.name}'; annotate the value.",
                    code=Code.GENERIC_INFERENCE,
                )
                return ERROR
            # Gradual: sem anotação não há como inferir; instancia com `Any`.
            for variable in unbound:
                bindings[variable] = ANY
            result = self._substitute(result_template, bindings)

        if isinstance(result, ClassTy) and result.args:
            self.generic_classes.add(result)
            self.generic_class_sites[expr] = result
        return result

    def _infer_generic_call(
        self,
        expr: Call,
        callee: GenericFnTy,
        expected: Ty | None,
        token: Token,
    ) -> Ty:
        instance = self._instantiate_generic(callee)
        signature = instance.fn
        bindings: dict[TyVar, Ty] = {}

        if expected is not None and expected not in (ANY, ERROR):
            # O contexto pode ser opcional (`Result[Int, String]?`): unifica com o
            # único membro não-nil. Um valor opcional *passado* como argumento não
            # entra aqui e continua sendo recusado (não é contexto).
            context = expected
            if isinstance(expected, UnionTy):
                members = [member for member in expected.members if member != NIL]
                if len(members) == 1:
                    context = members[0]
            self._unify(signature.ret, context, bindings, token)

        fixed = signature.fixed_params
        minimum = signature.min_params
        count = len(expr.arguments)
        if expr.spread:
            if not signature.variadic:
                self._error(
                    token,
                    "Spread arguments are only supported for variadic functions.",
                    code=Code.ARITY_MISMATCH,
                )
                return ERROR
            if count != fixed + 1:
                self._error(
                    token,
                    "Spread arguments only fill the variadic parameter; "
                    "pass the fixed parameters explicitly.",
                    code=Code.ARITY_MISMATCH,
                )
                return ERROR
        elif signature.variadic:
            if count < minimum:
                self._error(
                    token,
                    f"Expected at least {minimum} arguments but got {count}.",
                    code=Code.ARITY_MISMATCH,
                )
                return ERROR
        elif not minimum <= count <= len(signature.params):
            if minimum == len(signature.params):
                message = f"Expected {minimum} arguments but got {count}."
            elif count < minimum:
                message = f"Expected at least {minimum} arguments but got {count}."
            else:
                message = (
                    f"Expected {minimum} to {len(signature.params)} arguments but got {count}."
                )
            self._error(token, message, code=Code.ARITY_MISMATCH)
            return ERROR

        previous = (self._generic_bindings, self._generic_origins)
        self._generic_bindings = bindings
        self._generic_origins = {}
        had_error = False
        try:
            for index, argument in enumerate(expr.arguments):
                if index >= len(signature.params) and not signature.variadic:
                    break
                template: Ty
                if expr.spread and index == len(expr.arguments) - 1:
                    template = ListTy(signature.params[-1])
                elif signature.variadic and index >= fixed:
                    template = signature.params[-1]
                else:
                    template = signature.params[index]
                parameter_type = self._substitute(template, bindings)
                actual = self._check_generic_argument(
                    argument,
                    parameter_type,
                    bindings,
                    token,
                    index + 1,
                    template,
                    probe_site=SITE_ARGUMENT,
                )
                if actual == ERROR:
                    had_error = True
        finally:
            self._generic_bindings, self._generic_origins = previous
        if had_error:
            return ERROR

        self._check_type_bounds(instance.type_params, bindings, token)

        result = self._substitute(signature.ret, bindings)
        unbound = self._unbound_type_vars(result, instance.type_params)
        if unbound:
            if not self._mode.any_consistent:
                names = ", ".join(f"'{variable.name}'" for variable in unbound)
                self._error(
                    token,
                    f"Can't infer type argument(s) {names}.",
                    code=Code.GENERIC_INFERENCE,
                )
                return ERROR
            # Gradual: sem anotação não há como inferir; instancia com `Any`.
            for variable in unbound:
                bindings[variable] = ANY
            result = self._substitute(signature.ret, bindings)

        self._check_polymorphic_recursion(instance, bindings, token)
        if all(variable in bindings for variable in instance.type_params):
            self.generic_fn_instances[expr] = GenericFnInstance(
                callee.name,
                # Resolve a cadeia de bindings até a testemunha canônica: um
                # argumento de tipo pode ter sido ligado a uma variável fresca da
                # instanciação externa (`sort(slice(...))`), e o THIR publica o
                # tipo substituído, não o id transitório da inferência (#601).
                tuple(self._substitute(variable, bindings) for variable in instance.type_params),
            )
        return result

    def _check_type_bounds(
        self,
        variables: tuple[TyVar, ...],
        bindings: dict[TyVar, Ty],
        token: Token,
    ) -> None:
        for variable in variables:
            if not variable.bounds:
                continue
            actual = bindings.get(variable)
            if actual is None:
                continue
            for bound in variable.bounds:
                if self._satisfies_bound(actual, bound):
                    continue
                self._error(
                    token,
                    f"Type argument '{display(actual)}' for '{variable.name}' "
                    f"doesn't satisfy constraint '{bound}'.",
                    code=Code.TYPE_MISMATCH,
                )

    def _check_generic_argument(
        self,
        expr: Expr,
        expected: Ty,
        bindings: dict[TyVar, Ty],
        token: Token,
        index: int,
        template: Ty | None = None,
        *,
        probe_site: str | None = None,
    ) -> Ty:
        """Checa um argumento contra `expected` (já substituído).

        `template` é o parâmetro **não substituído** da assinatura: mesmo quando
        `expected` virou um tipo concreto (`Int`), ele permite explicar qual
        argumento ligou o `TyVar` que o originou (CHK-P0.4).
        """
        resolved = self._substitute(expected, bindings)
        # Vínculos existentes no início da checagem deste argumento; o que nascer
        # daqui em diante é originário deste índice.
        before = set(bindings)

        if isinstance(resolved, TyVar):
            actual = self._infer(expr)
            if isinstance(actual, GenericFnTy):
                return self._generic_value_error(token, actual.name)
            if not self._unify(resolved, actual, bindings, token):
                self._argument_error(
                    token, index, resolved, actual, notes=self._origin_notes(template)
                )
                return ERROR
            self._record_origins(bindings, before, index)
            if probe_site is not None:
                self._record_probe(
                    expr,
                    self._substitute(resolved, bindings),
                    probe_site,
                    self._expr_token(expr) or token,
                )
            return actual

        if not self._has_any_type_var(resolved):
            return self._check(
                expr,
                resolved,
                token,
                notes=self._origin_notes(template),
                probe_site=probe_site,
            )

        if isinstance(expr, ListLiteral) and isinstance(resolved, ListTy):
            element = resolved.element
            element_template = template.element if isinstance(template, ListTy) else None
            failed = False
            for item in expr.elements:
                if (
                    self._check_generic_argument(
                        item, element, bindings, token, index, element_template
                    )
                    == ERROR
                ):
                    failed = True
            result: Ty = ListTy(self._substitute(element, bindings))
            # O argumento contextual também não passa por `_infer`: publica aqui para
            # o THIR não receber o literal sem tipo (issue #516).
            self._publish(expr, result)
            if probe_site is not None:
                self._record_probe(
                    expr,
                    self._substitute(resolved, bindings),
                    probe_site,
                    self._expr_token(expr) or token,
                )
            return ERROR if failed else result

        if isinstance(expr, MapLiteral) and isinstance(resolved, MapTy):
            key_template = template.key if isinstance(template, MapTy) else None
            value_template = template.value if isinstance(template, MapTy) else None
            failed = False
            for key, value in expr.entries:
                if (
                    self._check_generic_argument(
                        key, resolved.key, bindings, token, index, key_template
                    )
                    == ERROR
                ):
                    failed = True
                if (
                    self._check_generic_argument(
                        value, resolved.value, bindings, token, index, value_template
                    )
                    == ERROR
                ):
                    failed = True
            result = MapTy(
                self._substitute(resolved.key, bindings),
                self._substitute(resolved.value, bindings),
            )
            self._publish(expr, result)
            if probe_site is not None:
                self._record_probe(
                    expr,
                    self._substitute(resolved, bindings),
                    probe_site,
                    self._expr_token(expr) or token,
                )
            return ERROR if failed else result

        if isinstance(expr, Lambda) and isinstance(resolved, FnTy):
            actual = self._lambda_type(expr, resolved)
            if not self._unify(resolved, actual, bindings, token):
                self._argument_error(
                    token, index, resolved, actual, notes=self._origin_notes(template)
                )
                return ERROR
            self._record_origins(bindings, before, index)
            concrete = self._substitute(actual, bindings)
            self._publish(expr, concrete)
            if probe_site is not None:
                self._record_probe(
                    expr,
                    self._substitute(resolved, bindings),
                    probe_site,
                    self._expr_token(expr) or token,
                )
            return actual

        if isinstance(expr, Call):
            actual = self._infer_call(expr, resolved, token)
            if actual == ERROR:
                return ERROR
            if not self._unify(resolved, actual, bindings, token):
                self._argument_error(
                    token, index, resolved, actual, notes=self._origin_notes(template)
                )
                return ERROR
            self._record_origins(bindings, before, index)
            # `_infer_call` não publica; sem isso a chamada aninhada em argumento
            # genérico (`sort(slice(...), cmp)`) fica ausente do mapa (issue #516).
            self._publish(expr, actual)
            if probe_site is not None:
                self._record_probe(
                    expr,
                    self._substitute(resolved, bindings),
                    probe_site,
                    self._expr_token(expr) or token,
                )
            return actual

        actual = self._infer(expr)
        if isinstance(actual, GenericFnTy):
            return self._generic_value_error(token, actual.name)
        if not self._unify(resolved, actual, bindings, token):
            # Sem `Call` no contexto deste helper: a mensagem é a mesma, com a nota
            # de proveniência do vínculo do parâmetro.
            self._argument_error(token, index, resolved, actual, notes=self._origin_notes(template))
            return ERROR
        self._record_origins(bindings, before, index)
        if probe_site is not None:
            self._record_probe(
                expr,
                self._substitute(resolved, bindings),
                probe_site,
                self._expr_token(expr) or token,
            )

        return actual

    def _generic_value_error(self, token: Token, name: str) -> Ty:
        self._error(
            token,
            f"Generic function '{name}' can't be used as a value yet; "
            "call it so its type arguments can be inferred.",
            code=Code.GENERIC_INFERENCE,
        )
        return ERROR

    def _check_polymorphic_recursion(
        self,
        instance: GenericFnTy,
        bindings: dict[TyVar, Ty],
        token: Token,
    ) -> None:
        if not self._generic_context:
            return

        name, current_params = self._generic_context[-1]
        if instance.name != name:
            return

        for fresh, current in zip(instance.type_params, current_params, strict=False):
            argument = self._substitute(fresh, bindings)
            if argument == current:
                continue
            if self._contains_any_type_var(argument, current_params):
                self._error(
                    token,
                    "Polymorphic recursion is not supported yet; "
                    "the type arguments must stay the same.",
                    code=Code.GENERIC_UNSUPPORTED,
                )
                return

    def visit_get_expr(self, expr: Get) -> Ty:
        obj = self._infer(expr.object)
        if obj == ERROR:
            return ERROR
        key = self._refinement_path(expr)
        raw = self._narrowings.get(key) if key is not None else None
        field_state: CastViewTy | None = None
        if isinstance(raw, CastViewTy):
            if raw.stale:
                self._stale_view_error(expr.name, raw.base)
                return ERROR
        else:
            field_state = self._field_view_state(obj, expr.name.lexeme)
            if field_state is not None and field_state.stale:
                self._stale_view_error(expr.name, field_state.base)
                return ERROR
        view_base = (
            raw.base
            if isinstance(raw, CastViewTy)
            else field_state.base
            if field_state is not None
            else None
        )
        if view_base is not None:
            self._record_probe(expr, view_base, SITE_VIEW, expr.name)
        narrowed = self._narrowed_at(key) if key is not None else None
        if narrowed is not None:
            # O caminho estreitado devolve o valor refinado sem visitar o receptor.
            # O THIR e a varredura de totalidade exigem todo nó publicado: inferir o
            # receptor aqui só publica a cadeia que o refinamento já percorreu, sem
            # mudar o tipo/veredito do nó (issue #516).
            self._publish(expr, narrowed)
            return narrowed

        return self._get_property_type(obj, expr.name, expr.optional, source=expr.object)

    def _get_property_type(
        self, obj: Ty, name: Token, optional: bool, *, source: Expr | None = None
    ) -> Ty:
        if obj == ANY:
            self._error(
                name,
                "Can't access a member of `Any`; narrow it with `is` or cast it with `as` first.",
                code=Code.ANY_ACCESS,
                notes=self._narrowing_notes(source) if source is not None else (),
            )
            return ERROR
        if isinstance(obj, TyVar):
            found: list[FnTy] = []
            for bound in obj.bounds:
                interface_info = self._interfaces.get(bound)
                if interface_info is None:
                    continue
                signature = interface_info.methods.get(name.lexeme)
                if signature is not None:
                    found.append(signature)
            if not found:
                self._error(
                    name,
                    f"Type parameter '{obj.name}' has no method "
                    f"'{name.lexeme}'; add an interface bound.",
                    code=Code.UNDEFINED_NAME,
                )
                return ERROR
            if any(signature != found[0] for signature in found):
                self._error(
                    name,
                    f"Method '{name.lexeme}' is ambiguous between interface "
                    f"bounds of '{obj.name}'.",
                    code=Code.INVALID_OVERRIDE,
                )
                return ERROR
            return found[0]
        if isinstance(obj, EnumObjectTy):
            info = self._enums.get(obj.name)
            if info is None:
                self._error(name, f"Unknown enum '{obj.name}'.", code=Code.UNKNOWN_TYPE)
                return ERROR
            variant = info.variants.get(name.lexeme)
            if variant is None:
                self._error(name, f"Unknown variant '{name.lexeme}'.", code=Code.UNDEFINED_NAME)
                return ERROR
            if info.type_params:
                if not variant.payload:
                    self._error(
                        name,
                        "Nullary variants of generic enums aren't supported yet; add a payload.",
                        code=Code.GENERIC_UNSUPPORTED,
                    )
                    return ERROR
                return GenericFnTy(
                    f"{obj.name}.{name.lexeme}",
                    info.type_params,
                    FnTy(
                        variant.payload,
                        EnumTy(obj.name, info.type_params),
                        len(variant.payload),
                    ),
                )
            if not variant.payload:
                return EnumTy(obj.name)
            return FnTy(
                variant.payload,
                EnumTy(obj.name),
                len(variant.payload),
            )

        if isinstance(obj, NativeModuleTy):
            member = self._native_modules.get(obj.name, {}).get(name.lexeme)
            if member is None:
                self._error(
                    name,
                    f"Undefined property '{name.lexeme}'.",
                    code=Code.UNDEFINED_NAME,
                )
                return ERROR
            return member

        nilable = obj == NIL or (
            isinstance(obj, UnionTy) and any(member == NIL for member in obj.members)
        )
        if nilable and not optional:
            self._error(
                name,
                "Only instances have properties.",
                code=Code.TYPE_MISMATCH,
                notes=self._narrowing_notes(source) if source is not None else (),
            )
            return ERROR
        if obj == NIL:
            return NIL

        members = list(obj.members) if isinstance(obj, UnionTy) else [obj]
        if optional:
            members = [member for member in members if member != NIL]
        if not members:
            return NIL

        result: Ty
        if all(isinstance(member, ListTy) for member in members):
            lists = [member for member in members if isinstance(member, ListTy)]
            result = self._list_property(lists, name)
        elif all(isinstance(member, MapTy) for member in members):
            maps = [member for member in members if isinstance(member, MapTy)]
            result = self._map_property(maps, name)
        elif all(member == BYTES for member in members):
            result = self._bytes_property(name)
        elif all(isinstance(member, ClassTy) for member in members):
            classes = [member for member in members if isinstance(member, ClassTy)]
            if len(classes) == 1:
                result = self._instance_property(classes[0], name)
            else:
                results = [
                    self._instance_property(member, name, report=False) for member in classes
                ]
                if any(item != results[0] for item in results):
                    self._error(name, "Only instances have properties.", code=Code.TYPE_MISMATCH)
                    return ERROR
                result = results[0]
        elif all(isinstance(member, InterfaceTy) for member in members):
            interfaces = [member for member in members if isinstance(member, InterfaceTy)]
            if len(interfaces) == 1:
                result = self._interface_property(interfaces[0], name)
            else:
                results = [
                    self._interface_property(member, name, report=False) for member in interfaces
                ]
                if any(item != results[0] for item in results):
                    self._error(name, "Only instances have properties.", code=Code.TYPE_MISMATCH)
                    return ERROR
                result = results[0]
        else:
            self._error(name, "Only instances have properties.", code=Code.TYPE_MISMATCH)
            return ERROR

        return union(result, NIL) if optional and nilable else result

    def _bytes_property(self, name: Token) -> Ty:
        signature = BYTES_METHODS.get(name.lexeme)
        if signature is None:
            self._error(name, f"Undefined property '{name.lexeme}'.", code=Code.UNDEFINED_NAME)
            return ERROR
        return signature

    def _list_property(self, lists: list[ListTy], name: Token) -> Ty:
        element = lists[0].element
        if any(item.element != element for item in lists[1:]):
            self._error(
                name,
                "List method requires a single element type.",
                code=Code.INVALID_LIST,
            )
            return ERROR

        if name.lexeme == "push":
            return FnTy((element,), NIL, 1)
        if name.lexeme == "pop":
            return FnTy((), element, 0)

        self._error(name, f"Undefined property '{name.lexeme}'.", code=Code.UNDEFINED_NAME)
        return ERROR

    def _map_property(self, maps: list[MapTy], name: Token) -> Ty:
        key = maps[0].key
        value = maps[0].value
        if any(item.key != key or item.value != value for item in maps[1:]):
            self._error(
                name,
                "Map method requires a single key/value type.",
                code=Code.INVALID_MAP,
            )
            return ERROR

        if name.lexeme == "get":
            return FnTy((key,), union(value, NIL), 1)
        if name.lexeme == "has":
            return FnTy((key,), BOOL, 1)
        if name.lexeme == "remove":
            return FnTy((key,), value, 1)
        if name.lexeme == "keys":
            return FnTy((), ListTy(key), 0)
        if name.lexeme == "values":
            return FnTy((), ListTy(value), 0)

        self._error(name, f"Undefined property '{name.lexeme}'.", code=Code.UNDEFINED_NAME)
        return ERROR

    def _class_bindings(self, obj: ClassTy) -> dict[TyVar, Ty]:
        info = self._classes.get(obj.name)
        if info is None or not info.type_params:
            return {}
        if len(info.type_params) != len(obj.args):
            return {}
        return {
            param: arg
            for param, arg in zip(info.type_params, obj.args, strict=True)
            if param != arg
        }

    def _instance_property(self, obj: ClassTy, name: Token, *, report: bool = True) -> Ty:
        bindings = self._class_bindings(obj)
        field_info = self._find_field(obj.name, name.lexeme)
        if field_info is not None:
            return self._substitute(field_info.ty, bindings)

        method = self._find_method(obj.name, name.lexeme)
        if method is not None:
            return self._substitute(method, bindings)

        if report:
            notes: tuple[str, ...] = ()
            info = self._classes.get(obj.name)
            if info is not None and not info.declared:
                notes = (
                    f"Class '{_short_name(obj.name)}' is declared later in the flattened "
                    "program; declare it before this use or, in an import cycle, move it "
                    "to a module outside the cycle.",
                )
            self._error(
                name,
                f"Undefined property '{name.lexeme}'.",
                code=Code.UNDEFINED_NAME,
                notes=notes,
            )

        return ERROR

    def _interface_property(self, obj: InterfaceTy, name: Token, *, report: bool = True) -> Ty:
        info = self._interfaces.get(obj.name)
        if info is not None:
            method = info.methods.get(name.lexeme)
            if method is not None:
                return method

        if report:
            self._error(
                name,
                f"Interface '{obj.name}' has no method '{name.lexeme}'.",
                code=Code.UNDEFINED_NAME,
            )

        return ERROR
