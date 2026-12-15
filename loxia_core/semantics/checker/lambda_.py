# SPDX-License-Identifier: MIT OR Apache-2.0
"""Functions, lambdas, signatures and body checking."""

from __future__ import annotations

from loxia_core.diagnostics.codes import Code
from loxia_core.diagnostics.diagnostic import (
    Applicability,
    Edit,
    Fix,
    Span,
)
from loxia_core.frontend.expr import (
    Lambda,
)
from loxia_core.frontend.spans import span_of_token
from loxia_core.frontend.stmt import (
    Function,
    Stmt,
)
from loxia_core.frontend.ty import (
    ANY,
    ERROR,
    NEVER,
    NIL,
    CastViewTy,
    ClassObjectTy,
    ClassTy,
    FnTy,
    GenericFnTy,
    InterfaceTy,
    ListTy,
    Ty,
    TyVar,
    UnionTy,
    display,
    is_nilable,
    union,
)
from loxia_core.semantics.checker.contract import CheckerContract
from loxia_core.semantics.decl_table import (
    ClassInfo,
    FunctionSignature,
    InterfaceInfo,
)


class LambdaMixin(CheckerContract):
    """Functions, lambdas, signatures and body checking."""

    def _predeclare_functions(self, statements: list[Stmt]) -> None:
        """Calcula assinaturas de topo antes dos corpos.

        A assinatura é o contrato: um corpo de função pode chamar outra função mesmo que
        ela apareça depois. A ordem das declarações continua valendo para o código de topo
        (o runtime executa os statements na ordem em que estão escritos).
        """
        for statement in statements:
            if not isinstance(statement, Function):
                continue

            signature = self._signature(statement, is_init=False)
            self._signatures[statement] = signature
            self._predeclared_by_name[statement.name.lexeme] = signature

    def visit_function_stmt(self, stmt: Function) -> None:
        signature = self._signatures.get(stmt)
        if signature is None:
            signature = self._signature(stmt, is_init=False)

        if not signature.type_params:
            self.function_types[stmt] = signature.fn
        self._define(stmt.name, self._function_value_type(stmt.name.lexeme, signature))
        self._check_function_body(
            stmt,
            signature.fn,
            self._current_class,
            is_init=False,
            preserve_class=True,
            type_params=signature.type_params,
            type_param_names=signature.type_param_names,
        )

    def _signature(
        self, stmt: Function, *, is_init: bool, allow_type_params: bool = True
    ) -> FunctionSignature:
        names: tuple[str, ...] = ()
        variables: tuple[TyVar, ...] = ()

        if stmt.type_params and not allow_type_params:
            self._error(
                stmt.type_params[0],
                "Generic methods aren't supported yet.",
                code=Code.GENERIC_UNSUPPORTED,
            )
        elif stmt.type_params:
            variables, names = self._declare_type_params(stmt.type_params, stmt.type_param_bounds)

        type_params = variables
        type_param_names = names
        public = self._function_depth == 0
        self._push_type_params(type_param_names, type_params)
        try:
            param_types: list[Ty] = []
            minimum = 0
            variadic = False

            for index, param in enumerate(stmt.params):
                if param.variadic:
                    variadic = True
                    if index != len(stmt.params) - 1:
                        self._error(
                            param.name,
                            "Variadic parameter must be last.",
                            code=Code.INVALID_CHECKER_DECLARATION,
                        )
                    if param.default is not None:
                        self._error(
                            param.name,
                            "Variadic parameter can't have a default value.",
                            code=Code.INVALID_CHECKER_DECLARATION,
                        )
                    if param.type_annotation is None:
                        self._error(
                            param.name,
                            f"Variadic parameter '{param.name.lexeme}' needs a type annotation.",
                            code=Code.MISSING_ANNOTATION,
                        )
                        param_ty: Ty = ANY
                    else:
                        param_ty = self._storage_annotation(
                            self._resolve_type(param.type_annotation, param.name),
                            param.name,
                            "Parameters",
                        )
                    param_types.append(param_ty)
                    continue

                if param.type_annotation is None:
                    suggested = (
                        self._literal_type(param.default) if param.default is not None else None
                    )
                    self._error(
                        param.name,
                        f"Parameter '{param.name.lexeme}' needs a type annotation.",
                        code=Code.MISSING_ANNOTATION,
                        fixes=self._annotation_fix(
                            param.name,
                            suggested,
                            prefix=": ",
                            public=public,
                        ),
                    )
                    param_ty = ANY
                else:
                    param_ty = self._storage_annotation(
                        self._resolve_type(param.type_annotation, param.name),
                        param.name,
                        "Parameters",
                    )

                if param.default is not None:
                    self._check(param.default, param_ty, param.name)
                else:
                    minimum += 1

                param_types.append(param_ty)

            if is_init and variadic:
                self._error(
                    stmt.name,
                    "Variadic parameters aren't supported in 'init' yet.",
                    code=Code.GENERIC_UNSUPPORTED,
                )

            if is_init:
                if stmt.return_type is not None:
                    self._error(
                        stmt.name,
                        "Initializer can't declare a return type.",
                        code=Code.INVALID_CHECKER_DECLARATION,
                    )
                assert self._current_class is not None
                return_ty: Ty = ClassTy(self._current_class.name, self._current_class.type_params)
            elif stmt.return_type is None:
                self._error(
                    stmt.name,
                    f"Function '{stmt.name.lexeme}' needs a return type annotation.",
                    code=Code.MISSING_ANNOTATION,
                    fixes=self._annotation_fix(
                        stmt.params_end,
                        self._return_literal_type(stmt),
                        prefix=" -> ",
                        public=public,
                    ),
                )
                return_ty = ANY
            else:
                return_ty = self._resolve_type(stmt.return_type, stmt.name)
        finally:
            self._pop_type_params()

        return FunctionSignature(
            type_params,
            type_param_names,
            FnTy(tuple(param_types), return_ty, minimum, variadic),
        )

    def _implicit_type_param_name(self, taken: list[str]) -> str:
        """Nome determinístico para um parâmetro sem anotação (`T`, `T2`, ...)."""
        index = 1
        while True:
            name = "T" if index == 1 else f"T{index}"
            if name not in taken:
                return name
            index += 1

    def _check_function_body(
        self,
        stmt: Function | Lambda,
        signature: FnTy,
        class_info: ClassInfo | None,
        *,
        is_init: bool,
        preserve_class: bool = False,
        collect_returns: bool = False,
        check_return_paths: bool = True,
        type_params: tuple[TyVar, ...] = (),
        type_param_names: tuple[str, ...] = (),
        interface_info: InterfaceInfo | None = None,
    ) -> list[Ty]:
        enclosing_class = self._current_class
        enclosing_interface = self._current_interface
        enclosing_return = self._current_return
        enclosing_init = self._in_initializer
        enclosing_collector = self._return_collector
        enclosing_narrowings = dict(self._narrowings)
        enclosing_dropped = dict(self._dropped)
        enclosing_loops = self._loops
        enclosing_function = self._current_function
        enclosing_function_params = self._current_function_params
        enclosing_deferred_body = self._deferred_body
        # Corpo de função/lambda tem fluxo próprio: não herda refinos nem laços do
        # chamador (ADR-0086; `break`/`continue` não atravessam a fronteira, ADR-0139).
        # A proveniência de cast de `Any` é exceção: um global/capturado continua sendo
        # uma view (com a mesma confiança) dentro do corpo.
        self._narrowings = {
            key: value
            for key, value in enclosing_narrowings.items()
            if isinstance(value, CastViewTy)
        }
        self._dropped = {}
        self._loops = []

        if not preserve_class:
            self._current_class = class_info
            if interface_info is not None:
                self._current_interface = interface_info
                self._current_class = None
        self._current_return = NIL if is_init else signature.ret
        self._in_initializer = is_init
        self._return_collector = [] if collect_returns else None
        self._current_function = stmt if isinstance(stmt, Function) else None
        self._current_function_params = tuple(param.name for param in stmt.params)
        if interface_info is not None:
            self._deferred_body = ("interface", interface_info.name)
        elif isinstance(stmt, Lambda):
            self._deferred_body = ("lambda", None)
        elif class_info is not None and not preserve_class:
            self._deferred_body = ("method", stmt.name.lexeme)
        else:
            self._deferred_body = ("function", stmt.name.lexeme)

        generic = bool(type_params)
        if generic:
            self._push_type_params(type_param_names, type_params)
            assert isinstance(stmt, Function)
            self._generic_context.append((stmt.name.lexeme, type_params))

        self._function_depth += 1
        try:
            self._begin_scope()
            if not preserve_class and class_info is not None:
                self._scopes[-1]["this"] = ClassTy(class_info.name, class_info.type_params)
                if class_info.superclass is not None:
                    self._scopes[-1]["super"] = ClassObjectTy(class_info.superclass)
            elif not preserve_class and interface_info is not None:
                self._scopes[-1]["this"] = InterfaceTy(interface_info.name)

            for param, param_ty in zip(stmt.params, signature.params, strict=True):
                self._define(
                    param.name,
                    ListTy(param_ty) if param.variadic else param_ty,
                )

            frame = self._push_heap_frame(stmt, scope_floor=len(self._scopes) - 1)
            try:
                self._check_sequence(stmt.body)
            finally:
                self._pop_heap_frame(frame)

            if check_return_paths and isinstance(stmt, Function) and not is_init:
                kind = (
                    "Method" if class_info is not None or interface_info is not None else "Function"
                )
                if signature.ret is NEVER:
                    # `Never` continua interno e útil: a chamada que diverge é atribuível
                    # a qualquer tipo. A anotação é raise-only para o programa não passar
                    # no check e cair no `nil` do oráculo (#513).
                    if not self._body_always_raises(stmt.body):
                        self._error(
                            stmt.name,
                            f"{kind} '{stmt.name.lexeme}' returns Never; every path must raise.",
                            code=Code.RETURN_PATH,
                        )
                elif (
                    signature.ret not in (ANY, ERROR)
                    and not is_nilable(signature.ret)
                    and not self._body_always_returns(stmt.body)
                ):
                    default = self._default_value(signature.ret)
                    fixes: tuple[Fix, ...] = ()
                    if default is not None and stmt.end is not None:
                        span = span_of_token(stmt.end, self._source_file)
                        at = Span(span.file, span.start, span.start)
                        fixes = (
                            Fix(
                                Applicability.UNSAFE,
                                f"Add 'return {default}' at the end.",
                                (Edit(at, f"\n  return {default}\n"),),
                            ),
                        )
                    self._error(
                        stmt.name,
                        f"{kind} '{stmt.name.lexeme}' must return "
                        f"{display(signature.ret)} on all paths.",
                        code=Code.RETURN_PATH,
                        fixes=fixes,
                    )

            self._end_scope()
        finally:
            self._function_depth -= 1
            self._current_class = enclosing_class
            self._current_interface = enclosing_interface
            self._current_return = enclosing_return
            self._in_initializer = enclosing_init
            collected = self._return_collector or []
            self._current_function = enclosing_function
            self._current_function_params = enclosing_function_params
            self._deferred_body = enclosing_deferred_body
            self._return_collector = enclosing_collector
            self._narrowings = enclosing_narrowings
            self._dropped = enclosing_dropped
            self._loops = enclosing_loops
            if generic:
                self._generic_context.pop()
                self._pop_type_params()

        return collected

    def visit_lambda_expr(self, expr: Lambda) -> Ty:
        result = self._lambda_type(expr, None)
        if isinstance(result, FnTy) and not self._has_any_type_var(result):
            self.function_types[expr] = result
        return result

    def _polymorphic_lambda(self, expr: Lambda) -> Ty:
        """Inferência + generalização de lambda em `val` (let-polymorphism, T4).

        Parâmetros sem anotação viram `TyVar`; o retorno é inferido; as variáveis que
        continuam livres no tipo final formam o esquema (`GenericFnTy`). Só vale para
        `val`: com `var` a mutação quebraria o esquema.
        """
        names: list[str] = []
        variables: list[TyVar] = []
        param_types: list[Ty] = []
        minimum = 0
        variadic = False

        for index, param in enumerate(expr.params):
            if param.variadic:
                variadic = True
                if index != len(expr.params) - 1:
                    self._error(
                        param.name,
                        "Variadic parameter must be last.",
                        code=Code.INVALID_CHECKER_DECLARATION,
                    )
                if param.default is not None:
                    self._error(
                        param.name,
                        "Variadic parameter can't have a default value.",
                        code=Code.INVALID_CHECKER_DECLARATION,
                    )
                if param.type_annotation is None:
                    self._error(
                        param.name,
                        f"Variadic parameter '{param.name.lexeme}' needs a type annotation.",
                        code=Code.MISSING_ANNOTATION,
                    )
                    param_ty: Ty = ANY
                else:
                    param_ty = self._resolve_type(param.type_annotation, param.name)
                param_types.append(param_ty)
                continue

            if param.type_annotation is not None:
                param_ty = self._resolve_type(param.type_annotation, param.name)
            else:
                name = self._implicit_type_param_name(names)
                variable = self._fresh_type_var(name)
                names.append(name)
                variables.append(variable)
                param_ty = variable

            if param.default is not None:
                self._check(param.default, param_ty, param.name)
            else:
                minimum += 1

            param_types.append(param_ty)

        declared_return: Ty | None = None
        if expr.return_type is not None:
            declared_return = self._resolve_type(expr.return_type, expr.keyword)

        signature = FnTy(
            tuple(param_types),
            declared_return if declared_return is not None else ANY,
            minimum,
            variadic,
        )
        returns = self._check_function_body(
            expr,
            signature,
            None,
            is_init=False,
            preserve_class=True,
            collect_returns=True,
            check_return_paths=False,
        )
        all_paths_return = self._body_always_returns(expr.body)
        if declared_return is not None:
            if declared_return is NEVER:
                if not self._body_always_raises(expr.body):
                    self._error(
                        expr.keyword,
                        "Lambda returns Never; every path must raise.",
                        code=Code.RETURN_PATH,
                    )
            elif (
                not all_paths_return
                and not is_nilable(declared_return)
                and declared_return not in (ANY, NEVER)
            ):
                self._error(
                    expr.keyword,
                    f"Lambda body must return {display(declared_return)}.",
                    code=Code.TYPE_MISMATCH,
                )
            return_ty = declared_return
        else:
            return_ty = self._infer_lambda_return(expr, returns, all_paths_return)
        fn = FnTy(tuple(param_types), return_ty, minimum, variadic)

        free = [variable for variable in variables if self._contains_any_type_var(fn, (variable,))]
        if not free:
            if not self._has_any_type_var(fn):
                self.function_types[expr] = fn
            return fn

        return GenericFnTy("lambda", tuple(free), fn)

    def _lambda_type(self, expr: Lambda, expected: FnTy | None) -> Ty:
        param_types: list[Ty] = []
        variadic = False

        for index, param in enumerate(expr.params):
            if param.variadic:
                variadic = True
                if index != len(expr.params) - 1:
                    self._error(
                        param.name,
                        "Variadic parameter must be last.",
                        code=Code.INVALID_CHECKER_DECLARATION,
                    )
                if param.default is not None:
                    self._error(
                        param.name,
                        "Variadic parameter can't have a default value.",
                        code=Code.INVALID_CHECKER_DECLARATION,
                    )
                if param.type_annotation is not None:
                    param_ty = self._resolve_type(param.type_annotation, param.name)
                elif (
                    expected is not None and expected.variadic and index == len(expected.params) - 1
                ):
                    param_ty = expected.params[index]
                else:
                    self._error(
                        param.name,
                        f"Variadic parameter '{param.name.lexeme}' needs a type annotation.",
                        code=Code.MISSING_ANNOTATION,
                    )
                    param_ty = ANY
                param_types.append(param_ty)
                continue

            if param.type_annotation is not None:
                param_ty = self._resolve_type(param.type_annotation, param.name)
            elif expected is not None and index < len(expected.params):
                param_ty = expected.params[index]
            else:
                suggested = self._literal_type(param.default) if param.default is not None else None
                self._error(
                    param.name,
                    f"Parameter '{param.name.lexeme}' needs a type annotation; "
                    "use the lambda where a function type is expected.",
                    code=Code.MISSING_ANNOTATION,
                    fixes=self._annotation_fix(
                        param.name,
                        suggested,
                        prefix=": ",
                        public=False,
                    ),
                )
                param_ty = ANY

            if param.default is not None:
                self._check(param.default, param_ty, param.name)

            param_types.append(param_ty)

        declared_return: Ty | None = None
        if expr.return_type is not None:
            declared_return = self._resolve_type(expr.return_type, expr.keyword)
        elif expected is not None and not self._has_any_type_var(expected.ret):
            declared_return = expected.ret

        minimum = sum(1 for param in expr.params if param.default is None and not param.variadic)
        signature = FnTy(
            tuple(param_types),
            declared_return if declared_return is not None else ANY,
            minimum,
            variadic,
        )
        returns = self._check_function_body(
            expr,
            signature,
            None,
            is_init=False,
            preserve_class=True,
            collect_returns=True,
            check_return_paths=False,
        )

        all_paths_return = self._body_always_returns(expr.body)
        if declared_return is not None:
            if declared_return is NEVER:
                if not self._body_always_raises(expr.body):
                    self._error(
                        expr.keyword,
                        "Lambda returns Never; every path must raise.",
                        code=Code.RETURN_PATH,
                    )
            elif (
                not all_paths_return
                and not is_nilable(declared_return)
                and declared_return not in (ANY, NEVER)
            ):
                self._error(
                    expr.keyword,
                    f"Lambda body must return {display(declared_return)}.",
                    code=Code.TYPE_MISMATCH,
                )
            return_ty = declared_return
        else:
            return_ty = self._infer_lambda_return(expr, returns, all_paths_return)

        result = FnTy(tuple(param_types), return_ty, minimum, variadic)
        if not self._has_any_type_var(result):
            self.function_types[expr] = result
        return result

    def _infer_lambda_return(self, expr: Lambda, returns: list[Ty], all_paths_return: bool) -> Ty:
        if not returns:
            return NIL

        inferred = union(*returns)
        if not all_paths_return:
            inferred = union(inferred, NIL)

        if isinstance(inferred, UnionTy):
            non_nil = [member for member in inferred.members if member is not NIL]
            if len(non_nil) > 1 and len(returns) > 1:
                self._error(
                    expr.keyword,
                    f"Lambda returns {display(inferred)}; annotate the return type.",
                    code=Code.MISSING_ANNOTATION,
                )
                return ANY

        return inferred
