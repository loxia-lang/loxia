# SPDX-License-Identifier: MIT OR Apache-2.0
"""Class/interface declarations, overrides, fixes and init flow."""

from __future__ import annotations

from dataclasses import fields, is_dataclass

from loxia_core.diagnostics.codes import Code
from loxia_core.diagnostics.diagnostic import (
    Applicability,
    Edit,
    Fix,
    Position,
    Span,
)
from loxia_core.execution.prelude import BUILTIN_NAMES
from loxia_core.frontend.destructuring import (
    pattern_names,
)
from loxia_core.frontend.expr import (
    Assign,
    Expr,
    Grouping,
    Lambda,
    Literal,
    Set,
    This,
    Unary,
)
from loxia_core.frontend.spans import span_of_token
from loxia_core.frontend.stmt import (
    Block,
    Class,
    Destructure,
    EnumDecl,
    Expression,
    Field,
    ForIn,
    Function,
    If,
    Interface,
    Param,
    Return,
    Stmt,
    TypeAlias,
    Var,
    While,
)
from loxia_core.frontend.token_type import TokenType
from loxia_core.frontend.tokens import Token
from loxia_core.frontend.ty import (
    ANY,
    BOOL,
    ERROR,
    FLOAT,
    INT,
    NIL,
    STRING,
    ClassObjectTy,
    ClassTy,
    FnTy,
    InterfaceTy,
    ListTy,
    MapTy,
    Ty,
    TyVar,
    display,
    is_nilable,
)
from loxia_core.semantics.checker.contract import CheckerContract
from loxia_core.semantics.checker.model import (
    BUILTIN_CONSTRAINTS,
    _short_name,
    _short_token,
)
from loxia_core.semantics.decl_table import (
    ClassInfo,
    FieldBinding,
    InterfaceInfo,
)
from loxia_core.semantics.type_instrumentation import (
    SITE_BINDING,
)


class ClassMixin(CheckerContract):
    """Class/interface declarations, overrides, fixes and init flow."""

    def _predeclare_classes(self, statements: list[Stmt]) -> None:
        for statement in statements:
            if not isinstance(statement, Class):
                continue

            superclass = (
                statement.superclass.name.lexeme if statement.superclass is not None else None
            )
            params, names = self._declare_type_params(statement.type_params)
            info = self._classes.setdefault(
                statement.name.lexeme,
                ClassInfo(
                    statement.name.lexeme,
                    superclass,
                    type_params=params,
                    type_param_names=names,
                ),
            )
            self._type_param_witnesses[statement] = info.type_params
            self._set_global_default(statement.name.lexeme, ClassObjectTy(statement.name.lexeme))
            if params:
                continue
            # Forward reference: uma função checada antes da classe precisa das
            # assinaturas dos métodos. A passagem real refaz e reporta os erros.
            enclosing = self._current_class
            self._current_class = info
            self._predeclaring = True
            try:
                for method in statement.methods:
                    is_init = method.name.lexeme == "init"
                    signature = self._signature(method, is_init=is_init, allow_type_params=False).fn
                    self.function_types[method] = signature
                    if signature.ret == ERROR or any(param == ERROR for param in signature.params):
                        # A assinatura depende de um tipo declarado depois (enum/alias):
                        # não pré-declara; o uso antes da classe é recusado (conservador).
                        continue
                    if is_init:
                        info.init = signature
                    else:
                        info.methods[method.name.lexeme] = signature
                        info.method_tokens[method.name.lexeme] = method.name
            finally:
                self._predeclaring = False
                self._current_class = enclosing

    def _predeclare_interfaces(self, statements: list[Stmt]) -> None:
        for statement in statements:
            if not isinstance(statement, Interface):
                continue
            self._interfaces.setdefault(statement.name.lexeme, InterfaceInfo(statement.name.lexeme))

    def _is_ancestor(self, ancestor: str, name: str) -> bool:
        current: str | None = name
        seen: set[str] = set()
        while current is not None and current not in seen:
            if current == ancestor:
                return True
            seen.add(current)
            current = self._class_supers.get(current)
        return False

    def _implemented_interfaces(self, class_name: str) -> set[str]:
        found: set[str] = set()
        current: str | None = class_name
        seen: set[str] = set()
        while current is not None and current not in seen:
            seen.add(current)
            found.update(self._class_implements.get(current, ()))
            current = self._class_supers.get(current)
        return found

    def _dispatch_methods(self, receiver_ty: ClassTy | InterfaceTy, method: str) -> list[Function]:
        """Métodos que podem executar no dispatch virtual do receptor.

        Conservador: inclui a hierarquia (ancestrais e subclasses) e, para interface,
        todas as classes que a implementam e os defaults das interfaces envolvidas.
        """
        related: set[str] = {receiver_ty.name}
        if isinstance(receiver_ty, InterfaceTy):
            for cls in self._class_supers:
                if receiver_ty.name in self._implemented_interfaces(cls):
                    related.add(cls)
            for cls in list(related):
                related.update(self._implemented_interfaces(cls))
        else:
            for cls in self._class_supers:
                if (
                    cls == receiver_ty.name
                    or self._is_ancestor(receiver_ty.name, cls)
                    or self._is_ancestor(cls, receiver_ty.name)
                ):
                    related.add(cls)
            for cls in list(related):
                related.update(self._implemented_interfaces(cls))
        found: list[Function] = []
        for owner in sorted(related):
            found.extend(self._methods_by_class.get((owner, method), ()))
        return found

    def visit_interface_stmt(self, stmt: Interface) -> None:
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

        if name in self._classes or name in self._enums:
            self._error(
                stmt.name,
                f"Name '{name}' is already declared as a class or enum.",
                code=Code.INVALID_CHECKER_DECLARATION,
            )

        if self._in_local_scope() or self._function_depth > 0:
            self._error(
                stmt.name,
                "Interfaces must be declared at top level.",
                code=Code.INVALID_CHECKER_DECLARATION,
            )

        info = self._interfaces.get(name)
        if info is None:
            info = InterfaceInfo(name)
            self._interfaces[name] = info

        info.declared = True
        info.methods.clear()
        info.method_tokens.clear()
        info.defaults.clear()

        for method in stmt.methods:
            method_name = method.name.lexeme
            if method_name == "init":
                self._error(
                    method.name,
                    "Interfaces can't declare 'init'.",
                    code=Code.INVALID_CHECKER_DECLARATION,
                )
                continue
            if method_name in info.methods:
                self._error(
                    method.name,
                    f"Method '{method_name}' is already declared in interface '{name}'.",
                    code=Code.INVALID_CHECKER_DECLARATION,
                )
                continue

            signature = self._signature(method, is_init=False, allow_type_params=False).fn
            self.function_types[method] = signature
            info.methods[method_name] = signature
            info.method_tokens[method_name] = method.name
            info.defaults[method_name] = not method.abstract

        enclosing = self._current_interface
        self._current_interface = info
        try:
            for method in stmt.methods:
                if method.abstract:
                    continue
                body_signature: FnTy | None = info.methods.get(method.name.lexeme)
                if body_signature is None:
                    continue
                self._check_function_body(
                    method,
                    body_signature,
                    None,
                    is_init=False,
                    interface_info=info,
                )
        finally:
            self._current_interface = enclosing

    def visit_class_stmt(self, stmt: Class) -> None:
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

        superclass_token = stmt.superclass.name if stmt.superclass is not None else None
        superclass = superclass_token.lexeme if superclass_token is not None else None

        if superclass_token is not None and superclass not in self._classes:
            self._error(
                superclass_token,
                f"Unknown superclass '{superclass}'.",
                code=Code.UNKNOWN_TYPE,
            )
        if stmt.superclass is not None and superclass in self._classes:
            # A leitura da superclasse é um `Variable` e vale um objeto de classe; o
            # checker só consumia o lexema e deixava o nó fora dos mapas (#557).
            assert superclass is not None
            self._publish(stmt.superclass, ClassObjectTy(superclass))
        # A class declared inside a function is created when the function runs, not in
        # the flattened order, so its superclass is not constrained by that order.
        if (
            superclass_token is not None
            and superclass is not None
            and superclass != name
            and self._function_depth == 0
        ):
            declared_superclass = self._classes.get(superclass)
            if declared_superclass is not None and not declared_superclass.declared:
                self._error(
                    _short_token(superclass_token),
                    f"Superclass '{_short_name(superclass)}' must be declared before "
                    f"class '{_short_name(name)}'.",
                    code=Code.DECLARATION_ORDER,
                )

        info = self._classes.get(name)
        if info is None:
            params, param_names = self._declare_type_params(stmt.type_params)
            info = ClassInfo(
                name,
                superclass,
                type_params=params,
                type_param_names=param_names,
            )
            self._classes[name] = info
            self._define(stmt.name, ClassObjectTy(name))
        elif self._in_local_scope():
            # A local class still binds its own name in the enclosing local scope, even
            # when a class with the same name was already seen (the classes table is
            # program-wide). The type is the same nominal `ClassObjectTy(name)`.
            self._define(stmt.name, ClassObjectTy(name))

        info.superclass = superclass
        self._type_param_witnesses[stmt] = info.type_params
        if superclass is not None:
            super_info = self._classes.get(superclass)
            if super_info is not None and super_info.type_params:
                assert superclass_token is not None
                self._error(
                    superclass_token,
                    "Generic superclasses aren't supported yet; inherit from a non-generic class.",
                    code=Code.GENERIC_UNSUPPORTED,
                )

        interfaces: list[str] = []
        for token in stmt.implements:
            interface = self._interfaces.get(token.lexeme)
            if interface is None:
                self._error(
                    token,
                    f"Unknown interface '{token.lexeme}'.",
                    code=Code.UNKNOWN_TYPE,
                )
                continue
            if not interface.declared:
                self._error(
                    _short_token(token),
                    f"Interface '{_short_name(token.lexeme)}' must be declared before "
                    f"class '{_short_name(name)}'.",
                    code=Code.DECLARATION_ORDER,
                )
                continue
            if token.lexeme in interfaces:
                self._error(
                    token,
                    f"Interface '{token.lexeme}' is already implemented.",
                    code=Code.INVALID_CHECKER_DECLARATION,
                )
                continue
            interfaces.append(token.lexeme)
        info.interfaces = tuple(interfaces)

        own_interface_methods: set[str] = set()
        for interface_name in interfaces:
            interface = self._interfaces.get(interface_name)
            if interface is not None:
                own_interface_methods.update(interface.methods)

        enclosing = self._current_class
        self._current_class = info
        self._push_type_params(info.type_param_names, info.type_params)
        try:
            for field_decl in stmt.fields:
                field_name = field_decl.name.lexeme
                # Duplicata (mesma classe/herdada) é reportada pelo resolver.
                if superclass is not None and self._find_method(superclass, field_name) is not None:
                    self._error(
                        field_decl.name,
                        f"Field '{field_name}' conflicts with a method.",
                        code=Code.INVALID_OVERRIDE,
                    )
                elif field_name in own_interface_methods:
                    self._error(
                        field_decl.name,
                        f"Field '{field_name}' conflicts with an interface method.",
                        code=Code.INVALID_OVERRIDE,
                    )

                if field_decl.type_annotation is not None:
                    field_ty = self._storage_annotation(
                        self._resolve_type(field_decl.type_annotation, field_decl.name),
                        field_decl.name,
                        "Fields",
                    )
                elif field_decl.initializer is not None:
                    field_ty = self._infer(field_decl.initializer)
                    if field_decl.mutable and field_ty == NIL:
                        self._error(
                            field_decl.name,
                            f"Field '{field_decl.name.lexeme}' initialized with nil "
                            "needs a type annotation.",
                            code=Code.MISSING_ANNOTATION,
                        )
                        field_ty = ANY
                else:
                    self._error(
                        field_decl.name,
                        f"Field '{field_decl.name.lexeme}' needs a type annotation.",
                        code=Code.MISSING_ANNOTATION,
                    )
                    field_ty = ANY

                if field_decl.initializer is not None:
                    self._check(
                        field_decl.initializer,
                        field_ty,
                        field_decl.name,
                        probe_site=SITE_BINDING,
                    )

                info.fields[field_decl.name.lexeme] = FieldBinding(
                    field_ty, field_decl.mutable, field_decl.name
                )

            for method in stmt.methods:
                is_init = method.name.lexeme == "init"
                if (
                    superclass is not None
                    and self._find_field(superclass, method.name.lexeme) is not None
                ):
                    self._error(
                        method.name,
                        f"Method '{method.name.lexeme}' conflicts with a field.",
                        code=Code.INVALID_OVERRIDE,
                    )
                signature = self._signature(method, is_init=is_init, allow_type_params=False).fn
                self.function_types[method] = signature
                if is_init:
                    info.init = signature
                else:
                    info.methods[method.name.lexeme] = signature
                    info.method_tokens[method.name.lexeme] = method.name

            # From here on the class is part of the flattened program: its fields and
            # method signatures are known, so code that follows may use it.
            info.declared = True
            for method in stmt.methods:
                is_init = method.name.lexeme == "init"
                body_signature = info.init if is_init else info.methods.get(method.name.lexeme)
                assert body_signature is not None
                if len(method.params) != len(body_signature.params):
                    # Duplicata com aridade diferente: o zip estrito de
                    # `_check_function_body` levantava antes de checar o corpo.
                    body_signature = self.function_types[method]
                self._check_function_body(method, body_signature, info, is_init=is_init)

            self._check_field_initialization(stmt, info)
            self._check_interface_conformance(stmt, info)
        finally:
            self._pop_type_params()
            self._current_class = enclosing

    def _check_interface_conformance(self, stmt: Class, info: ClassInfo) -> None:
        if not info.interfaces:
            return

        providers: dict[str, list[str]] = {}
        for interface_name in self._interface_names(info):
            interface = self._interfaces.get(interface_name)
            if interface is None:
                continue
            for method_name in interface.methods:
                providers.setdefault(method_name, []).append(interface_name)

        for method_name, interface_names in providers.items():
            own = info.methods.get(method_name)
            inherited = (
                self._find_class_method(info.superclass, method_name) if own is None else None
            )

            if own is None and inherited is None and len(interface_names) > 1:
                self._error(
                    stmt.name,
                    f"Class '{info.name}' must override '{method_name}': "
                    f"interfaces {', '.join(repr(name) for name in interface_names)} "
                    "declare it.",
                    code=Code.INVALID_OVERRIDE,
                )
                continue

            for interface_name in info.interfaces:
                interface = self._interfaces.get(interface_name)
                if interface is None:
                    continue
                required = interface.methods.get(method_name)
                if required is None:
                    continue

                implementation = own if own is not None else inherited
                if implementation is not None:
                    # Interface exige assinatura exata na v1: a ABI do itab é a da
                    # interface, então covariância/contravariância de representação
                    # diferente não é segura no backend (ADR-0080).
                    if required != implementation:
                        token = info.method_tokens[method_name] if own is not None else stmt.name
                        self._error(
                            token,
                            f"Method '{method_name}' is incompatible with "
                            f"interface '{interface_name}': expected "
                            f"{display(required)}, found {display(implementation)}.",
                            code=Code.INVALID_OVERRIDE,
                        )
                    continue

                if interface.defaults.get(method_name):
                    continue

                self._error(
                    stmt.name,
                    f"Class '{info.name}' must implement method '{method_name}' "
                    f"of interface '{interface_name}'.",
                    code=Code.INVALID_OVERRIDE,
                )

    def _check_overrides(self) -> None:
        for info in self._classes.values():
            if info.superclass is None:
                continue

            for name, signature in info.methods.items():
                superclass_signature = self._find_method(info.superclass, name)
                if superclass_signature is None:
                    continue
                if not self._assignable(superclass_signature, signature):
                    token = info.method_tokens[name]
                    replacement = f"{name}_impl"
                    fix = Fix(
                        Applicability.UNSAFE,
                        f"Rename the method to '{replacement}'.",
                        (
                            Edit(
                                span_of_token(token, self._source_file),
                                replacement,
                            ),
                        ),
                    )
                    self._error(
                        token,
                        f"Method '{name}' is incompatible with the superclass "
                        f"method: expected {display(superclass_signature)}, "
                        f"found {display(signature)}.",
                        code=Code.INVALID_OVERRIDE,
                        fixes=(fix,),
                    )

    def _default_value(self, ty: Ty | None) -> str | None:
        if ty is None:
            return None
        if is_nilable(ty):
            return "nil"
        if ty == INT:
            return "0"
        if ty == FLOAT:
            return "0.0"
        if ty == BOOL:
            return "false"
        if ty == STRING:
            return '""'
        if isinstance(ty, ListTy):
            return "[]"
        if isinstance(ty, MapTy):
            return "{}"
        return None

    def _literal_type(self, expr: Expr) -> Ty | None:
        """Tipo exato de um default constante (literal/`-literal`), sem inferência."""
        if isinstance(expr, Grouping):
            return self._literal_type(expr.expression)
        if isinstance(expr, Literal):
            value = expr.value
            if isinstance(value, bool):
                return BOOL
            if isinstance(value, int):
                return INT
            if isinstance(value, float):
                return FLOAT
            if isinstance(value, str):
                return STRING
            return None
        if isinstance(expr, Unary) and expr.operator.type is TokenType.MINUS:
            inner = self._literal_type(expr.right)
            if inner in (INT, FLOAT):
                return inner
        return None

    def _return_literal_type(self, stmt: Function) -> Ty | None:
        """Tipo exato dos `return` do corpo, só quando todos são literais iguais.

        Funções aninhadas, classes e lambdas não contam: os `return` delas pertencem a
        outra assinatura. Sem `return`, o corpo cai em `nil`.
        """
        types: list[Ty] = []
        unsupported = False

        def walk(value: object) -> None:
            nonlocal unsupported
            if isinstance(value, Token):
                return
            if isinstance(value, (Function, Class, Lambda)):
                return
            if isinstance(value, Return):
                if value.value is None:
                    types.append(NIL)
                else:
                    ty = self._literal_type(value.value)
                    if ty is None:
                        unsupported = True
                    else:
                        types.append(ty)
                return
            if is_dataclass(value) and not isinstance(value, type):
                for item in fields(value):
                    walk(getattr(value, item.name))
                return
            if isinstance(value, (list, tuple)):
                for item in value:
                    walk(item)

        for inner in stmt.body:
            walk(inner)
        if unsupported or not types:
            return None if unsupported else NIL
        if any(ty != types[0] for ty in types):
            return None
        if types[0] != NIL and not self._body_always_returns(stmt.body):
            return None
        return types[0]

    def _annotation_fix(
        self,
        token: Token | None,
        ty: Ty | None,
        *,
        prefix: str,
        public: bool,
    ) -> tuple[Fix, ...]:
        """Fix de anotação só quando o tipo é exato; nunca com `Any`/type var."""
        if token is None or ty is None or ty in (ANY, ERROR):
            return ()
        if isinstance(ty, TyVar) or self._has_any_type_var(ty):
            return ()
        span = span_of_token(token, self._source_file)
        point = Span(span.file, span.end, span.end)
        rendered = display(ty)
        message = (
            f"Add return type '{rendered}'."
            if prefix.strip().startswith("->")
            else f"Annotate as '{rendered}'."
        )
        return (
            Fix(
                Applicability.UNSAFE if public else Applicability.SAFE,
                message,
                (Edit(point, prefix + rendered),),
            ),
        )

    def _initialization_fixes(
        self,
        stmt: Class,
        info: ClassInfo,
        field: Field,
        *,
        initializer: Function | None,
        normal: set[str] | None,
        returns: list[set[str]],
    ) -> tuple[Fix, ...]:
        name = field.name.lexeme
        binding = info.fields.get(name)
        field_ty = None if binding is None else binding.ty
        fixes: list[Fix] = []
        normal_missing = normal is not None and name not in normal
        return_missing = any(name not in state for state in returns)
        if normal_missing and not return_missing and field_ty is not None and field_ty != ERROR:
            if initializer is None:
                if not self._super_has_init(info):
                    fix = self._generate_init_fix(stmt, name, field_ty)
                    if fix is not None:
                        fixes.append(fix)
            elif not self._has_top_level_binding(initializer.body, name):
                param = next(
                    (
                        candidate
                        for candidate in initializer.params
                        if candidate.name.lexeme == name
                    ),
                    None,
                )
                ever_assigned = self._ever_assigned(initializer.body, name)
                if param is not None:
                    if (
                        not ever_assigned
                        and not self._param_reassigned(initializer.body, name)
                        and self._param_assignable(info, initializer, param, field_ty)
                    ):
                        fix = self._wire_parameter_fix(stmt, initializer, name)
                        if fix is not None:
                            fixes.append(fix)
                elif not ever_assigned:
                    fix = self._add_parameter_fix(stmt, initializer, name, field_ty)
                    if fix is not None:
                        fixes.append(fix)
        default = self._default_value(field.type_annotation)
        if default is not None and field.end is not None:
            fixes.append(self._default_initialization_fix(field, default))
        return tuple(fixes)

    def _class_indent(self, stmt: Class) -> int:
        token = stmt.keyword if stmt.keyword is not None else stmt.name
        return max(0, (token.column or 1) - 1)

    def _insertion_span(self, token: Token) -> Span:
        span = span_of_token(token, self._source_file)
        return Span(span.file, span.start, span.start)

    def _param_end_span(self, param: Param) -> Span:
        # Called only for the last parameter of a signature without optional
        # parameters, so the default branch is unreachable here.
        file = self._source_file
        name_span = span_of_token(param.name, file)
        end = Position(
            name_span.start.line,
            (name_span.start.column or 1) + len(param.name.lexeme),
            (name_span.start.offset or 0) + len(param.name.lexeme),
        )
        if param.type_span is not None and (param.type_span.end.offset or 0) > (end.offset or 0):
            end = param.type_span.end
        return Span(file, end, end)

    def _default_initialization_fix(self, field: Field, default: str) -> Fix:
        assert field.end is not None
        span = span_of_token(field.end, self._source_file)
        point = span.start if field.end.lexeme == ";" else span.end
        at = Span(span.file, point, point)
        return Fix(
            Applicability.UNSAFE,
            f"Initialize with '{default}'.",
            (Edit(at, f" = {default}"),),
        )

    def _wire_parameter_fix(self, stmt: Class, initializer: Function, name: str) -> Fix | None:
        if initializer.end is None:
            return None
        at = self._insertion_span(initializer.end)
        base = self._class_indent(stmt)
        closing = base + 2
        if (initializer.end.column or 0) == closing + 1:
            # The brace starts its own line: the insertion point already sits after
            # the closing indent, so only the body line and the brace indent are new.
            text = " " * 2 + f"this.{name} = {name}" + "\n" + " " * closing
        else:
            # Empty `{}` or a statement sharing the brace line: start on a new line.
            text = "\n" + " " * (base + 4) + f"this.{name} = {name}" + "\n" + " " * closing
        return Fix(Applicability.SAFE, f"Wire parameter '{name}'.", (Edit(at, text),))

    def _generate_init_fix(self, stmt: Class, name: str, field_ty: Ty) -> Fix | None:
        if stmt.end is None:
            return None
        base = self._class_indent(stmt)
        text = (
            "\n"
            + " " * (base + 2)
            + f"fn init({name}: {display(field_ty)}) {{\n"
            + " " * (base + 4)
            + f"this.{name} = {name}\n"
            + " " * (base + 2)
            + "}\n"
            + " " * base
        )
        if (stmt.end.column or 0) == base + 1:
            span = span_of_token(stmt.end, self._source_file)
            start = Position(span.start.line, 1, (span.start.offset or 0) - base)
            at = Span(span.file, start, span.start)
        else:
            at = self._insertion_span(stmt.end)
        return Fix(Applicability.UNSAFE, f"Generate 'init' with '{name}'.", (Edit(at, text),))

    def _add_parameter_fix(
        self, stmt: Class, initializer: Function, name: str, field_ty: Ty
    ) -> Fix | None:
        if initializer.params_end is None:
            return None
        params = initializer.params
        if any(param.variadic for param in params):
            # A variadic init is already refused (E3012); inserting before `...`
            # would move the ellipsis and turn one error into two.
            return None
        first_optional = next(
            (index for index, param in enumerate(params) if param.default is not None),
            len(params),
        )
        rendered = display(field_ty)
        if first_optional < len(params):
            at = self._insertion_span(params[first_optional].name)
            text = f"{name}: {rendered}, "
        elif params:
            at = self._param_end_span(params[-1])
            text = f", {name}: {rendered}"
        else:
            at = self._insertion_span(initializer.params_end)
            text = f"{name}: {rendered}"
        wire = self._wire_parameter_fix(stmt, initializer, name)
        if wire is None:
            return None
        return Fix(
            Applicability.UNSAFE,
            f"Add parameter '{name}' and wire it.",
            (Edit(at, text), *wire.edits),
        )

    def _param_assignable(
        self, info: ClassInfo, initializer: Function, param: Param, field_ty: Ty
    ) -> bool:
        signature = info.init
        if signature is None:
            return False
        index = next(
            (
                position
                for position, candidate in enumerate(initializer.params)
                if candidate is param
            ),
            None,
        )
        if index is None or index >= len(signature.params):
            return False
        param_ty = signature.params[index]
        if param_ty is None or param_ty == ERROR:
            return False
        return self._assignable(field_ty, param_ty)

    def _super_has_init(self, info: ClassInfo) -> bool:
        seen: set[str] = set()
        name = info.superclass
        while name is not None and name not in seen:
            seen.add(name)
            parent = self._classes.get(name)
            if parent is None:
                return False
            if parent.init is not None:
                return True
            name = parent.superclass
        return False

    def _has_top_level_binding(self, body: list[Stmt], name: str) -> bool:
        for statement in body:
            if isinstance(statement, Var) and statement.name.lexeme == name:
                return True
            if isinstance(statement, Destructure) and any(
                token.lexeme == name for token in pattern_names(statement.pattern)
            ):
                return True
            if (
                isinstance(statement, (Function, Class, EnumDecl, Interface, TypeAlias))
                and statement.name.lexeme == name
            ):
                return True
        return False

    def _ever_assigned(self, body: list[Stmt], name: str) -> bool:
        found = False

        def walk(value: object) -> None:
            nonlocal found
            if found or isinstance(value, (Class, Token)):
                return
            if (
                isinstance(value, Set)
                and isinstance(value.object, This)
                and value.name.lexeme == name
            ):
                found = True
                return
            if is_dataclass(value) and not isinstance(value, type):
                for item in fields(value):
                    walk(getattr(value, item.name))
            elif isinstance(value, (list, tuple)):
                for item in value:
                    walk(item)

        walk(body)
        return found

    def _param_reassigned(self, body: list[Stmt], name: str) -> bool:
        found = False

        def walk(value: object) -> None:
            nonlocal found
            if found or isinstance(value, (Class, Token)):
                return
            if isinstance(value, Assign) and value.name.lexeme == name:
                found = True
                return
            if is_dataclass(value) and not isinstance(value, type):
                for item in fields(value):
                    walk(getattr(value, item.name))
            elif isinstance(value, (list, tuple)):
                for item in value:
                    walk(item)

        walk(body)
        return found

    def _check_field_initialization(self, stmt: Class, info: ClassInfo) -> None:
        required = {field.name.lexeme: field for field in stmt.fields if field.initializer is None}
        if not required:
            return

        initializer = next(
            (method for method in stmt.methods if method.name.lexeme == "init"),
            None,
        )
        assigned = {field.name.lexeme for field in stmt.fields if field.initializer is not None}
        if initializer is None:
            initial = set(assigned)
            returns: list[set[str]] = []
            for field in stmt.fields:
                if field.name.lexeme in required:
                    self._error(
                        field.name,
                        f"Field '{field.name.lexeme}' must be initialized.",
                        code=Code.MISSING_INITIALIZATION,
                        fixes=self._initialization_fixes(
                            stmt,
                            info,
                            field,
                            initializer=None,
                            normal=initial,
                            returns=returns,
                        ),
                    )
            return

        returns = []
        normal: set[str] | None = self._init_flow(initializer.body, set(assigned), returns)

        states = list(returns)
        if normal is not None:
            states.append(normal)

        missing: set[str] = set()
        for state in states:
            missing.update(name for name in required if name not in state)

        for field in stmt.fields:
            if field.name.lexeme in missing:
                self._error(
                    field.name,
                    f"Field '{field.name.lexeme}' must be initialized.",
                    code=Code.MISSING_INITIALIZATION,
                    fixes=self._initialization_fixes(
                        stmt,
                        info,
                        field,
                        initializer=initializer,
                        normal=normal,
                        returns=returns,
                    ),
                )

    def _init_flow(
        self, statements: list[Stmt], assigned: set[str], returns: list[set[str]]
    ) -> set[str] | None:
        current: set[str] | None = set(assigned)
        for statement in statements:
            if current is None:
                break
            current = self._init_stmt(statement, current, returns)

        return current

    def _init_stmt(
        self, stmt: Stmt, assigned: set[str], returns: list[set[str]]
    ) -> set[str] | None:
        if isinstance(stmt, Expression):
            self._mark_field_assignments(stmt.expression, assigned)
            return assigned
        if isinstance(stmt, Block):
            return self._init_flow(stmt.statements, set(assigned), returns)
        if isinstance(stmt, If):
            self._mark_field_assignments(stmt.condition, assigned)
            then_state = self._init_flow([stmt.then_branch], set(assigned), returns)
            if stmt.else_branch is None:
                else_state: set[str] | None = set(assigned)
            else:
                else_state = self._init_flow([stmt.else_branch], set(assigned), returns)

            if then_state is None:
                return else_state
            if else_state is None:
                return then_state
            return then_state & else_state
        if isinstance(stmt, While):
            self._mark_field_assignments(stmt.condition, assigned)
            self._init_flow([stmt.body], set(assigned), returns)
            return assigned
        if isinstance(stmt, ForIn):
            self._mark_field_assignments(stmt.iterable, assigned)
            self._init_flow([stmt.body], set(assigned), returns)
            return assigned
        if isinstance(stmt, Return):
            if stmt.value is not None:
                self._mark_field_assignments(stmt.value, assigned)
            returns.append(set(assigned))
            return None
        if isinstance(stmt, Var):
            if stmt.initializer is not None:
                self._mark_field_assignments(stmt.initializer, assigned)
            return assigned
        return assigned

    def _mark_field_assignments(self, expr: Expr | None, assigned: set[str]) -> None:
        if expr is None:
            return
        if isinstance(expr, Grouping):
            self._mark_field_assignments(expr.expression, assigned)
            return
        if isinstance(expr, Set) and isinstance(expr.object, This):
            assigned.add(expr.name.lexeme)
            self._mark_field_assignments(expr.value, assigned)
