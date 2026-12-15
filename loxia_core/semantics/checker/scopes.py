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


class ScopesMixin(CheckerContract):
    """Scopes, lookup and builtin/type-parameter environment."""

    # --- infraestrutura ---

    def _define_builtins(self) -> None:
        self._scopes[0]["chars"] = NativeFnTy("chars")
        self._scopes[0]["len"] = NativeFnTy("len")
        self._scopes[0]["print"] = NativeFnTy("print")
        self._scopes[0]["range"] = FnTy((INT, INT, INT), RANGE, 3)
        self._scopes[0]["repr"] = NativeFnTy("repr")
        self._scopes[0]["str"] = NativeFnTy("str")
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
        self._scopes[0]["Result"] = EnumObjectTy("Result")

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
        self._scopes[0]["Exception"] = ClassObjectTy("Exception")
        self._scopes[0]["RuntimeError"] = ClassObjectTy("RuntimeError")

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
        self._scopes[0]["BytesError"] = EnumObjectTy("BytesError")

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
                self._scopes[0][primitive.lox] = signature
        for name in self._native_modules:
            self._scopes[0][name] = NativeModuleTy(name)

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

    def _begin_scope(self) -> None:
        self._scopes.append({})
        self._decl_tokens.append({})

    def _end_scope(self) -> None:
        index = len(self._scopes) - 1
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
        self._scopes.pop()
        self._decl_tokens.pop()

    def _define(self, name: Token, ty: Ty) -> None:
        if len(self._scopes) == 1 and name.lexeme in BUILTIN_NAMES:
            self._error(
                name,
                f"Can't redefine builtin '{name.lexeme}'.",
                code=Code.RESERVED_NAME,
            )

        self._scopes[-1][name.lexeme] = ty
        self._decl_tokens[-1][name.lexeme] = name
        index = len(self._scopes) - 1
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

    def _find_decl(self, name: str) -> tuple[int, Ty] | None:
        for index in range(len(self._scopes) - 1, -1, -1):
            ty = self._scopes[index].get(name)
            if ty is not None:
                return index, ty

        return None

    def _suggest(self, name: str) -> str | None:
        """Nome visível mais próximo, determinístico (candidatos ordenados).

        Nomes mangled de módulo (`std$strings$trim`) ficam de fora: sugerir o símbolo
        interno seria pior do que não sugerir.
        """
        candidates: set[str] = set()
        for scope in self._scopes:
            candidates.update(key for key in scope if "$" not in key)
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
        if declaration is None or name.lexeme in self._scopes[0]:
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

    def _lookup(self, name: Token) -> Ty:
        found = self._find_decl(name.lexeme)
        if found is None:
            predeclared = self._predeclared_by_name.get(name.lexeme)
            if predeclared is not None and self._function_depth > 0:
                return self._function_value_type(name.lexeme, predeclared)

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

        index, declared = found
        narrowed = self._narrowings.get((index, name.lexeme, ()))
        # O domínio literal é interno: a leitura de expressão sempre enxerga o base.
        return erase_literals(narrowed) if narrowed is not None else declared

    def _lookup_declared(self, name: Token) -> Ty:
        found = self._find_decl(name.lexeme)
        if found is None:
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

        return found[1]
