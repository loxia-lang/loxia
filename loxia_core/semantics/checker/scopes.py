# SPDX-License-Identifier: MIT OR Apache-2.0
"""Scopes, lookup and builtin/type-parameter environment."""

from __future__ import annotations

import difflib

from loxia_core.diagnostics.codes import Code
from loxia_core.diagnostics.diagnostic import (
    Applicability,
    Edit,
    Fix,
)
from loxia_core.execution.bytes_api import BYTES_STATICS
from loxia_core.execution.prelude import BUILTIN_NAMES
from loxia_core.execution.primitives import PRIMITIVES
from loxia_core.frontend.expr import Assign, Expr, Variable
from loxia_core.frontend.spans import span_of_token
from loxia_core.frontend.token_type import TokenType
from loxia_core.frontend.tokens import Token
from loxia_core.frontend.ty import (
    ERROR,
    FLOAT,
    INT,
    NIL,
    RANGE,
    STRING,
    ClassObjectTy,
    ClassTy,
    EnumObjectTy,
    FnTy,
    GenericFnTy,
    InterfaceTy,
    NativeFnTy,
    NativeModuleTy,
    Ty,
    TyVar,
    erase_literals,
    union,
)
from loxia_core.semantics.checker.contract import CheckerContract
from loxia_core.semantics.checker.model import (
    BUILTIN_CONSTRAINTS,
    RESERVED_TYPE_PARAM_NAMES,
)
from loxia_core.semantics.decl_table import (
    ClassInfo,
    EnumInfo,
    EnumVariantInfo,
    FieldBinding,
    FunctionSignature,
)
from loxia_core.semantics.scope_environment import (
    GLOBAL_SCOPE,
    ScopeKey,
)


class ScopesMixin(CheckerContract):
    """Scopes, lookup and builtin/type-parameter environment."""

    # --- infraestrutura ---

    def _define_builtins(self) -> None:
        self._set_global("chars", NativeFnTy("chars"))
        self._set_global("len", NativeFnTy("len"))
        self._set_global("print", NativeFnTy("print"))
        self._set_global("range", FnTy((INT, INT, INT), RANGE, 3))
        self._set_global("repr", NativeFnTy("repr"))
        self._set_global("str", NativeFnTy("str"))
        result_t = self._fresh_type_var("T")
        result_e = self._fresh_type_var("E")
        self._enums["Result"] = EnumInfo(
            "Result",
            (result_t, result_e),
            ("T", "E"),
            {
                "Ok": EnumVariantInfo("Ok", (result_t,)),
                "Err": EnumVariantInfo("Err", (result_e,)),
            },
        )
        self._set_global("Result", EnumObjectTy("Result"))

        message_token = Token(TokenType.IDENTIFIER, "message", None, 0)
        site_token = Token(TokenType.IDENTIFIER, "site", None, 0)
        self._classes["Exception"] = ClassInfo(
            "Exception",
            None,
            fields={
                "message": FieldBinding(STRING, False, message_token),
                "site": FieldBinding(STRING, False, site_token),
            },
            init=FnTy((STRING,), ClassTy("Exception"), 1),
            declared=True,
        )
        self._classes["RuntimeError"] = ClassInfo(
            "RuntimeError",
            "Exception",
            init=FnTy((STRING,), ClassTy("RuntimeError"), 1),
            declared=True,
        )
        self._set_global("Exception", ClassObjectTy("Exception"))
        self._set_global("RuntimeError", ClassObjectTy("RuntimeError"))

        self._enums["BytesError"] = EnumInfo(
            "BytesError",
            (),
            (),
            {
                "InvalidHex": EnumVariantInfo("InvalidHex", (STRING,)),
                "InvalidBase64": EnumVariantInfo("InvalidBase64", (STRING,)),
                "InvalidUtf8": EnumVariantInfo("InvalidUtf8", (STRING,)),
            },
        )
        self._set_global("BytesError", EnumObjectTy("BytesError"))

        self._native_modules = {
            "Bytes": dict(BYTES_STATICS),
            "Int": {
                "parse": FnTy((STRING,), union(INT, NIL), 1),
            },
            "Float": {
                "parse": FnTy((STRING,), union(FLOAT, NIL), 1),
            },
            "math": {
                "abs": NativeFnTy("math.abs"),
                "min": NativeFnTy("math.min"),
                "max": NativeFnTy("math.max"),
                "clamp": NativeFnTy("math.clamp"),
                "floor": FnTy((FLOAT,), INT, 1),
                "ceil": FnTy((FLOAT,), INT, 1),
                "round": FnTy((FLOAT,), INT, 1),
                "trunc": FnTy((FLOAT,), INT, 1),
                "sqrt": FnTy((FLOAT,), FLOAT, 1),
            },
        }
        for primitive in PRIMITIVES:
            signature = FnTy(
                primitive.params,
                primitive.result,
                len(primitive.params),
            )
            if "." in primitive.lox:
                module, member = primitive.lox.split(".", 1)
                self._native_modules.setdefault(module, {})[member] = signature
            else:
                self._set_global(primitive.lox, signature)
        for name in self._native_modules:
            self._set_global(name, NativeModuleTy(name))

    def _function_value_type(self, name: str, signature: FunctionSignature) -> Ty:
        if signature.type_params:
            return GenericFnTy(name, signature.type_params, signature.fn)
        return signature.fn

    def _fresh_type_var(self, name: str, bounds: tuple[str, ...] = ()) -> TyVar:
        self._next_type_var_id += 1
        return TyVar(name, self._next_type_var_id, bounds)

    def _declare_type_params(
        self,
        tokens: list[Token],
        bounds: list[tuple[Token, ...]] | None = None,
    ) -> tuple[tuple[TyVar, ...], tuple[str, ...]]:
        names: list[str] = []
        variables: list[TyVar] = []
        for index, token in enumerate(tokens):
            if token.lexeme in RESERVED_TYPE_PARAM_NAMES:
                self._error(
                    token,
                    f"Type parameter can't be named '{token.lexeme}'.",
                    code=Code.INVALID_CHECKER_DECLARATION,
                )
                continue
            if token.lexeme in names:
                self._error(
                    token,
                    f"Type parameter '{token.lexeme}' is already declared.",
                    code=Code.INVALID_CHECKER_DECLARATION,
                )
                continue

            declared: list[str] = []
            if bounds is not None and index < len(bounds):
                for bound in bounds[index]:
                    name = bound.lexeme
                    if name in declared:
                        self._error(
                            bound,
                            f"Constraint '{name}' is already declared.",
                            code=Code.INVALID_CHECKER_DECLARATION,
                        )
                        continue
                    if name not in BUILTIN_CONSTRAINTS and name not in self._interfaces:
                        if name in self._alias_targets:
                            resolved_bound = self._resolve_alias(name, bound)
                            if isinstance(resolved_bound, InterfaceTy):
                                name = resolved_bound.name
                            else:
                                self._error(
                                    bound,
                                    f"Type alias '{name}' isn't an interface.",
                                    code=Code.INVALID_TYPE_ANNOTATION,
                                )
                                continue
                        else:
                            self._error(
                                bound,
                                f"Unknown constraint '{name}'.",
                                code=Code.UNKNOWN_TYPE,
                            )
                            continue
                    declared.append(name)

            names.append(token.lexeme)
            variables.append(self._fresh_type_var(token.lexeme, tuple(declared)))

        return tuple(variables), tuple(names)

    def _push_type_params(self, names: tuple[str, ...], variables: tuple[TyVar, ...]) -> None:
        self._type_param_scopes.append(dict(zip(names, variables, strict=True)))

    def _pop_type_params(self) -> None:
        self._type_param_scopes.pop()

    def _lookup_type_param(self, name: str) -> TyVar | None:
        for scope in reversed(self._type_param_scopes):
            found = scope.get(name)
            if found is not None:
                return found

        return None

    # --- single scope environment (CHK-ARQ.6, #529) ---

    def _set_global(self, name: str, ty: Ty) -> None:
        self._scope_environment.define_global(name, ty)

    def _set_global_default(self, name: str, ty: Ty) -> None:
        self._scope_environment.set_global_default(name, ty)

    def _in_local_scope(self) -> bool:
        return self._scope_environment.in_local_scope()

    def _current_scope_depth(self) -> int:
        return self._scope_environment.current_scope_depth()

    def _key_of_expr(self, expr: Expr) -> ScopeKey | None:
        """Declaration site the resolver bound `expr` to, or the flat global entry."""
        if not isinstance(expr, (Variable, Assign)):
            raise TypeError(f"not a name expression: {expr!r}")
        binding = self._scope_environment.binding(expr)
        name = expr.name.lexeme
        if binding is not None:
            if self._scope_environment.declared_type(binding) is not None:
                return binding
            # An initializer can refer to the declaration being initialized before the
            # checker records its type. The old scope walk saw the nearest *typed*
            # enclosing declaration; follow the resolver's lexical chain for the same
            # result, never a checker-owned name stack.
            return self._scope_environment.lookup_visible(binding[0], name)
        if self._scope_environment.has_global(name):
            return (GLOBAL_SCOPE, name)
        return None

    def _key_of_token(self, token: Token) -> ScopeKey | None:
        key = self._scope_environment.declaration_key(token)
        if key is not None:
            return key
        if self._scope_environment.has_global(token.lexeme):
            return (GLOBAL_SCOPE, token.lexeme)
        return None

    def _declared_type(self, key: ScopeKey) -> Ty | None:
        return self._scope_environment.declared_type(key)

    def _declaration_token(self, key: ScopeKey) -> Token | None:
        return self._scope_environment.declaration_token(key)

    def _scope_depth(self, key: ScopeKey) -> int:
        return self._scope_environment.key_depth(key)

    def _is_scope_active(self, scope_id: int) -> bool:
        return self._scope_environment.is_scope_active(scope_id)

    def _begin_scope(self, anchor: object) -> None:
        self._scope_environment.enter_scope(anchor)

    def _end_scope(self) -> None:
        index = self._scope_environment.leave_scope()
        for key in [key for key in self._narrowings if key[0] == index]:
            del self._narrowings[key]
        for key in [key for key in self._dropped if key[0] == index]:
            del self._dropped[key]
        for key in [key for key in self._alias_sets if key[0] == index]:
            del self._alias_sets[key]
        for key in [key for key in self._tuple_provenance if key[0] == index]:
            del self._tuple_provenance[key]
        self._alias_carrier_keys = {key for key in self._alias_carrier_keys if key[0] != index}
        self._view_aliases = {key for key in self._view_aliases if key[0] != index}

    def _define(self, name: Token, ty: Ty) -> None:
        site = self._scope_environment.declaration_key(name)
        if site is None:
            if name.lexeme in BUILTIN_NAMES:
                self._error(
                    name,
                    f"Can't redefine builtin '{name.lexeme}'.",
                    code=Code.RESERVED_NAME,
                )
            self._scope_environment.define_global(name.lexeme, ty, token=name)
            index = GLOBAL_SCOPE
        else:
            if site[1] != name.lexeme:
                raise ValueError(f"declaration {name.lexeme!r} mismatches resolved site {site!r}")
            self._scope_environment.set_local_type(site, ty)
            index = site[0]
        for key in [key for key in self._narrowings if key[0] == index and key[1] == name.lexeme]:
            del self._narrowings[key]
        for key in [key for key in self._dropped if key[0] == index and key[1] == name.lexeme]:
            del self._dropped[key]
        for key in [key for key in self._alias_sets if key[0] == index and key[1] == name.lexeme]:
            del self._alias_sets[key]
        for key in [
            key for key in self._tuple_provenance if key[0] == index and key[1] == name.lexeme
        ]:
            del self._tuple_provenance[key]
        self._alias_carrier_keys = {
            key
            for key in self._alias_carrier_keys
            if not (key[0] == index and key[1] == name.lexeme)
        }
        self._view_aliases = {
            key for key in self._view_aliases if not (key[0] == index and key[1] == name.lexeme)
        }

    def _suggest(self, name: str) -> str | None:
        """Nome visível mais próximo, determinístico (candidatos ordenados).

        Nomes mangled de módulo (`std$strings$trim`) ficam de fora: sugerir o símbolo
        interno seria pior do que não sugerir.
        """
        candidates: set[str] = {
            key for key in self._scope_environment.active_local_names() if "$" not in key
        }
        candidates.update(key for key in self._scope_environment.global_scope() if "$" not in key)
        candidates.update(key for key in self._predeclared_by_name if "$" not in key)
        matches = difflib.get_close_matches(name, sorted(candidates), n=1, cutoff=0.7)
        return matches[0] if matches else None

    def _undefined_help(self, name: str) -> str | None:
        suggestion = self._suggest(name)
        return f"did you mean '{suggestion}'?" if suggestion else None

    def _undefined_fixes(self, token: Token) -> tuple[Fix, ...]:
        suggestion = self._suggest(token.lexeme)
        if suggestion is None:
            return ()
        return (
            Fix(
                Applicability.UNSAFE,
                f"Replace with '{suggestion}'.",
                (
                    Edit(
                        span_of_token(token, self._source_file),
                        suggestion,
                    ),
                ),
            ),
        )

    def _later_global_in_deferred_body(self, name: Token) -> bool:
        """Recusa fatal: corpo diferido lendo global de topo declarado depois (#564/#574).

        Um corpo de função/método/lambda/default pode executar depois da declaração,
        mas o checker e o THIR não têm o slot quando analisam o corpo; o `E3003`
        rebaixável compilava um panic `R1003` divergente do tree. Aceitar exige
        análise de ordem de chamada/efeitos (CHK-P1.1, ADR-0175), então o erro é
        fatal em todo corpo diferido.
        """
        body = self._deferred_body
        if body is None:
            return False
        declaration = self._module_globals.get(name.lexeme)
        if declaration is None or self._scope_environment.has_global(name.lexeme):
            return False
        kind, body_name = body
        if declaration.file == name.file and declaration.offset < name.offset:
            label = {
                "interface": f"interface '{body_name}'",
                "method": f"method '{body_name}'",
                "lambda": "lambda",
                "function": f"function '{body_name}'",
            }[kind]
            message = (
                f"Variable '{name.lexeme}' is not visible to the {label} that reads it; "
                "a deferred body only sees top-level globals declared before the "
                "declaration that contains it."
            )
            help_text = "Declare the global before the body (or its containing declaration)."
        elif kind == "interface":
            after = f"interface '{body_name}'"
            advice = "declare it before the interface so the default body can read it."
            message = f"Variable '{name.lexeme}' is declared after {after}; {advice}"
            help_text = "A deferred body can run after a later top-level declaration."
        elif kind == "method":
            after = f"method '{body_name}'"
            advice = "declare it before the method so the body can read it."
            message = f"Variable '{name.lexeme}' is declared after {after}; {advice}"
            help_text = "A deferred body can run after a later top-level declaration."
        elif kind == "lambda":
            after = "the lambda"
            advice = "declare it before the lambda so its body can read it."
            message = f"Variable '{name.lexeme}' is declared after {after}; {advice}"
            help_text = "A deferred body can run after a later top-level declaration."
        else:
            after = f"function '{body_name}'"
            advice = "declare it before the function so the body can read it."
            message = f"Variable '{name.lexeme}' is declared after {after}; {advice}"
            help_text = "A deferred body can run after a later top-level declaration."
        self._error(
            name,
            message,
            code=Code.UNDEFINED_NAME,
            help=help_text,
            label_tokens=((declaration, "declared here"),),
        )
        return True

    def _undefined_name(self, name: Token) -> Ty:
        if self._later_global_in_deferred_body(name):
            return ERROR
        self._error(
            name,
            f"Undefined variable '{name.lexeme}'.",
            code=Code.UNDEFINED_NAME,
            lowerable=True,
            help=self._undefined_help(name.lexeme),
            fixes=self._undefined_fixes(name),
        )
        return ERROR

    def _lookup(self, expr: Expr) -> Ty:
        if not isinstance(expr, (Variable, Assign)):
            raise TypeError(f"not a name expression: {expr!r}")
        name = expr.name
        key = self._key_of_expr(expr)
        if key is None:
            predeclared = self._predeclared_by_name.get(name.lexeme)
            if predeclared is not None and self._function_depth > 0:
                return self._function_value_type(name.lexeme, predeclared)
            return self._undefined_name(name)

        declared = self._scope_environment.declared_type(key)
        if declared is None:
            return self._undefined_name(name)
        index = key[0]
        narrowed = self._narrowings.get((index, name.lexeme, ()))
        # O domínio literal é interno: a leitura de expressão sempre enxerga o base.
        return erase_literals(narrowed) if narrowed is not None else declared

    def _lookup_declared(self, expr: Expr) -> Ty:
        if not isinstance(expr, (Variable, Assign)):
            raise TypeError(f"not a name expression: {expr!r}")
        name = expr.name
        key = self._key_of_expr(expr)
        if key is None:
            return self._undefined_name(name)
        declared = self._scope_environment.declared_type(key)
        if declared is None:
            return self._undefined_name(name)
        return declared
