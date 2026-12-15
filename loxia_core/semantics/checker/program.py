# SPDX-License-Identifier: MIT OR Apache-2.0
"""Program-level passes: aliases, effects, return provenance and entry."""

from __future__ import annotations

from dataclasses import is_dataclass

from loxia_core.diagnostics.codes import Code
from loxia_core.execution.prelude import BUILTIN_NAMES
from loxia_core.frontend.destructuring import (
    pattern_names,
)
from loxia_core.frontend.expr import (
    As,
    Assign,
    Binary,
    Call,
    Conditional,
    Expr,
    Get,
    Grouping,
    Index,
    IndexSet,
    InterpolatedString,
    Is,
    Lambda,
    ListLiteral,
    Literal,
    Logical,
    MapLiteral,
    Match,
    Range,
    Super,
    This,
    TupleLiteral,
    Unary,
    Variable,
)
from loxia_core.frontend.stmt import (
    Class,
    Destructure,
    EnumDecl,
    ExceptClause,
    ForIn,
    Function,
    Interface,
    Param,
    Return,
    Stmt,
    TypeAlias,
    Var,
)
from loxia_core.frontend.tokens import Token
from loxia_core.frontend.ty import (
    ANY,
    ERROR,
    STRING,
    EnumTy,
    ListTy,
    MapTy,
    Ty,
    display,
)
from loxia_core.semantics.checker.contract import CheckerContract
from loxia_core.semantics.checker.model import (
    RESERVED_TYPE_PARAM_NAMES,
    _ast_children,
    _ast_nodes,
    _expr_maybe_any,
    _ReturnProvenance,
)


class ProgramMixin(CheckerContract):
    """Program-level passes: aliases, effects, return provenance and entry."""

    def _predeclare_aliases(self, statements: list[Stmt]) -> None:
        for statement in statements:
            if not isinstance(statement, TypeAlias):
                continue
            name = statement.name.lexeme
            if (
                name in self._classes
                or name in self._interfaces
                or name in self._enums
                or name in BUILTIN_NAMES
                or name in RESERVED_TYPE_PARAM_NAMES
            ):
                self._error(
                    statement.name,
                    f"Name '{name}' is already declared.",
                    code=Code.INVALID_CHECKER_DECLARATION,
                )
                continue
            if name in self._alias_targets:
                self._error(
                    statement.name,
                    f"Type alias '{name}' is already declared.",
                    code=Code.INVALID_CHECKER_DECLARATION,
                )
                continue
            self._alias_targets[name] = statement.target
            self._alias_tokens[name] = statement.name

        for name, token in self._alias_tokens.items():
            self._resolve_alias(name, token)

    def _resolve_alias(self, name: str, token: Token) -> Ty:
        cached = self._alias_resolved.get(name)
        if cached is not None:
            return cached
        target = self._alias_targets.get(name)
        if target is None:
            return ERROR
        if name in self._alias_resolving:
            self._error(
                token,
                f"Type alias '{name}' is recursive.",
                code=Code.INVALID_TYPE_ANNOTATION,
            )
            return ERROR
        self._alias_resolving.add(name)
        try:
            resolved = self._resolve_type(target, token)
        finally:
            self._alias_resolving.discard(name)
        self._alias_resolved[name] = resolved
        return resolved

    def type_aliases(self) -> dict[str, Ty]:
        return dict(self._alias_resolved)

    def visit_type_alias_stmt(self, stmt: TypeAlias) -> None:
        if self._function_depth > 0 or len(self._scopes) > 1:
            self._error(
                stmt.keyword,
                "Type aliases must be declared at the top level.",
                code=Code.INVALID_CHECKER_DECLARATION,
            )

    def _compute_write_effects(self, statements: list[Stmt]) -> None:
        """Resumo conservador: uma função chama algo que pode mutar um container?

        O resumo é sintático e só decide se uma chamada de usuário **invalida views de
        cast**. Um falso positivo é seguro (invalida mais); um falso negativo não pode:
        chamada desconhecida/variável/função de primeira classe conta como escrita.
        """
        functions: list[Function] = []

        def collect(node: object, class_name: str | None = None, in_function: bool = False) -> None:
            if isinstance(node, Function):
                functions.append(node)
                if in_function:
                    self._nested_functions.add(node)
                if class_name is not None and node.name.lexeme == "init":
                    self._class_inits[class_name] = node
                    return
                if class_name is not None:
                    self._methods_by_name.setdefault(node.name.lexeme, []).append(node)
                    self._methods_by_class.setdefault((class_name, node.name.lexeme), []).append(
                        node
                    )
                else:
                    self._functions_by_name.setdefault(node.name.lexeme, []).append(node)
                for child in _ast_children(node):
                    collect(child, class_name, True)
                return
            if isinstance(node, Class):
                superclass = node.superclass.name.lexeme if node.superclass is not None else None
                self._class_supers[node.name.lexeme] = superclass
                self._class_implements[node.name.lexeme] = tuple(
                    token.lexeme for token in node.implements
                )
                for child in _ast_children(node):
                    collect(child, node.name.lexeme, in_function)
                return
            if isinstance(node, Interface):
                for child in _ast_children(node):
                    collect(child, node.name.lexeme, in_function)
                return
            if isinstance(node, EnumDecl):
                self._enum_variants.update(variant.name.lexeme for variant in node.variants)
            if isinstance(node, (list, tuple)):
                for child in node:
                    collect(child, class_name, in_function)
                return
            if is_dataclass(node) and not isinstance(node, (Token, Ty, type)):
                for child in _ast_children(node):
                    collect(child, class_name, in_function)

        for statement in statements:
            collect(statement)
            if isinstance(statement, Var):
                self._top_level_value_names.add(statement.name.lexeme)
            elif isinstance(statement, Destructure):
                self._top_level_value_names.update(
                    token.lexeme for token in pattern_names(statement.pattern)
                )
        self._all_functions = functions

        native_pure_methods = {"get", "has", "keys", "values"}
        for module in self._native_modules.values():
            native_pure_methods.update(module)
        pure_calls = native_pure_methods | self._enum_variants | set(BUILTIN_NAMES)
        direct: dict[Function, bool] = {}
        edges: dict[Function, set[Function]] = {}
        dependents: dict[Function, list[Function]] = {fn: [] for fn in functions}

        for fn in functions:
            write = False
            targets: set[Function] = set()
            local_names: set[str] = set()
            nodes = _ast_nodes(fn)
            for node in nodes:
                if node is fn:
                    continue
                if isinstance(node, (Param, Var, ForIn, Function, Class, Interface)):
                    local_names.add(node.name.lexeme)
                elif isinstance(node, Destructure):
                    local_names.update(token.lexeme for token in pattern_names(node.pattern))
                elif isinstance(node, ExceptClause):
                    local_names.add(node.binding.lexeme)
            for node in nodes:
                if isinstance(node, IndexSet):
                    write = True
                    continue
                if not isinstance(node, Call):
                    continue
                callee = node.callee
                if isinstance(callee, Variable):
                    name = callee.name.lexeme
                    if name in local_names or name in self._top_level_value_names:
                        write = True
                    elif name in self._functions_by_name:
                        targets.update(self._functions_by_name[name])
                    elif name in self._class_inits:
                        targets.add(self._class_inits[name])
                    elif name not in BUILTIN_NAMES:
                        write = True
                elif isinstance(callee, Get):
                    method = callee.name.lexeme
                    if method in ("push", "pop", "remove"):
                        write = True
                    elif method in self._methods_by_name:
                        targets.update(self._methods_by_name[method])
                    elif method not in pure_calls:
                        write = True
                else:
                    write = True
            direct[fn] = write
            edges[fn] = targets
            for target in targets:
                dependents.setdefault(target, []).append(fn)

        effects = dict(direct)
        queue = [fn for fn, flag in effects.items() if flag]
        while queue:
            current = queue.pop()
            for caller in dependents.get(current, []):
                if not effects.get(caller, False):
                    effects[caller] = True
                    queue.append(caller)
        self._write_effects = effects

    def _compute_return_provenance(self, statements: list[Stmt]) -> None:
        """Resumo sintático conservador do que uma função pode retornar.

        Uma chamada que devolve view/alias de argumento/global/container derivado de cast
        precisa continuar carregando a proveniência para quem chama. O resumo é monotônico
        (view/params/external só crescem) e roda em ponto fixo pelas chamadas entre funções;
        não substitui a checagem de corpo, apenas evita que o resultado de um helper abra um
        buraco de alias.
        """
        functions: list[Function] = list(getattr(self, "_all_functions", ()))
        if not functions:
            for statement in statements:
                for node in _ast_nodes(statement):
                    if isinstance(node, Function):
                        functions.append(node)
        self._return_provenance = {fn: _ReturnProvenance() for fn in functions}

        def summarize_expr(
            expr: Expr,
            env: dict[str, _ReturnProvenance],
            local_names: set[str],
            maybe_any: set[str],
        ) -> _ReturnProvenance:
            while isinstance(expr, Grouping):
                expr = expr.expression
            if isinstance(expr, Variable):
                name = expr.name.lexeme
                if name in env:
                    return env[name]
                return _ReturnProvenance(external=True)
            if isinstance(expr, As):
                source = summarize_expr(expr.left, env, local_names, maybe_any)
                if isinstance(expr.target_type, (ListTy, MapTy)) and _expr_maybe_any(
                    expr.left, maybe_any
                ):
                    return _ReturnProvenance(
                        view=True, params=source.params, external=source.external
                    )
                return _ReturnProvenance()
            if isinstance(expr, Conditional):
                return summarize_expr(expr.then_branch, env, local_names, maybe_any).merge(
                    summarize_expr(expr.else_branch, env, local_names, maybe_any)
                )
            if isinstance(expr, Logical):
                return summarize_expr(expr.left, env, local_names, maybe_any).merge(
                    summarize_expr(expr.right, env, local_names, maybe_any)
                )
            if isinstance(expr, Match):
                result = _ReturnProvenance()
                for arm in expr.arms:
                    result = result.merge(summarize_expr(arm.body, env, local_names, maybe_any))
                return result
            if isinstance(expr, Assign):
                return summarize_expr(expr.value, env, local_names, maybe_any)
            if isinstance(expr, Call):
                callee = expr.callee
                if isinstance(callee, Variable):
                    name = callee.name.lexeme
                    if name in local_names or name in self._top_level_value_names:
                        return _ReturnProvenance(view=True, external=True)
                    if name in self._functions_by_name:
                        result = _ReturnProvenance()
                        for fn in self._functions_by_name[name]:
                            result = result.merge(
                                self._return_provenance.get(fn, _ReturnProvenance())
                            )
                        return result
                    if (
                        name in self._class_inits
                        or name in BUILTIN_NAMES
                        or name in self._enum_variants
                    ):
                        return _ReturnProvenance()
                    return _ReturnProvenance(external=True)
                if isinstance(callee, Get):
                    method = callee.name.lexeme
                    user_methods = self._methods_by_name.get(method, [])
                    if user_methods:
                        result = _ReturnProvenance()
                        for fn in user_methods:
                            result = result.merge(
                                self._return_provenance.get(fn, _ReturnProvenance())
                            )
                        return result
                    if method in ("push", "remove", "has", "keys", "values"):
                        return _ReturnProvenance()
                    if method in ("pop", "get"):
                        return _ReturnProvenance(view=True, external=True)
                    return _ReturnProvenance(view=True, external=True)
                return _ReturnProvenance(view=True, external=True)
            if isinstance(expr, Literal):
                return _ReturnProvenance()
            if isinstance(expr, ListLiteral):
                element: _ReturnProvenance | None = None
                for item in expr.elements:
                    part = summarize_expr(item, env, local_names, maybe_any)
                    element = part if element is None else element.merge(part)
                return _ReturnProvenance(fresh=True, element=element)
            if isinstance(expr, MapLiteral):
                element = None
                for key_expr, value_expr in expr.entries:
                    for item in (key_expr, value_expr):
                        part = summarize_expr(item, env, local_names, maybe_any)
                        element = part if element is None else element.merge(part)
                return _ReturnProvenance(fresh=True, element=element)
            if isinstance(expr, TupleLiteral):
                return _ReturnProvenance(
                    fresh=True,
                    children=tuple(
                        summarize_expr(item, env, local_names, maybe_any) for item in expr.elements
                    ),
                )
            if isinstance(expr, (Unary, Binary, Is, Range, InterpolatedString)):
                return _ReturnProvenance()
            if isinstance(expr, (Lambda, This, Super)):
                return _ReturnProvenance()
            if isinstance(expr, (Index, Get)):
                return _ReturnProvenance(external=True)
            return _ReturnProvenance(external=True)

        def collect_function(
            fn: Function,
        ) -> tuple[
            list[Return],
            dict[str, list[Expr]],
            dict[str, list[Expr | None]],
            set[str],
        ]:
            returns: list[Return] = []
            assignments: dict[str, list[Expr]] = {}
            declarations: dict[str, list[Expr | None]] = {}
            declared_any: set[str] = set()

            def walk(node: object) -> None:
                if node is not fn and isinstance(node, (Function, Lambda)):
                    return
                if isinstance(node, (Token, Ty, type)):
                    return
                if isinstance(node, Return):
                    returns.append(node)
                elif isinstance(node, Var):
                    declarations.setdefault(node.name.lexeme, []).append(node.initializer)
                    if node.type_annotation is ANY:
                        declared_any.add(node.name.lexeme)
                    if node.initializer is not None:
                        assignments.setdefault(node.name.lexeme, []).append(node.initializer)
                elif isinstance(node, Assign):
                    assignments.setdefault(node.name.lexeme, []).append(node.value)
                elif isinstance(node, Destructure):
                    return
                if is_dataclass(node):
                    for child in _ast_children(node):
                        walk(child)

            walk(fn)
            return returns, assignments, declarations, declared_any

        analyzed: dict[
            Function,
            tuple[
                list[Return],
                dict[str, list[Expr]],
                dict[str, _ReturnProvenance],
                set[str],
                set[str],
            ],
        ] = {}
        for fn in functions:
            returns, assignments, declarations, declared_any = collect_function(fn)
            env = {
                param.name.lexeme: _ReturnProvenance(params=frozenset({index}))
                for index, param in enumerate(fn.params)
            }
            local_names = set(env) | set(assignments)
            maybe_any = {
                param.name.lexeme
                for param in fn.params
                if param.type_annotation is None or param.type_annotation is ANY
            }
            maybe_any.update(declared_any)
            changed_any = True
            while changed_any:
                changed_any = False
                for name, decl_exprs in declarations.items():
                    if name in maybe_any:
                        continue
                    for expr in decl_exprs:
                        if expr is not None and _expr_maybe_any(expr, maybe_any):
                            maybe_any.add(name)
                            changed_any = True
                            break
                for name, assigned in assignments.items():
                    if name in maybe_any:
                        continue
                    if any(_expr_maybe_any(expr, maybe_any) for expr in assigned):
                        maybe_any.add(name)
                        changed_any = True
            analyzed[fn] = (returns, assignments, env, local_names, maybe_any)

        changed = True
        while changed:
            changed = False
            for fn in functions:
                returns, assignments, env, local_names, maybe_any = analyzed[fn]
                for _ in range(len(assignments) + 1):
                    env_changed = False
                    for name, assigned in assignments.items():
                        merged = env.get(name, _ReturnProvenance())
                        for expr in assigned:
                            merged = merged.merge(summarize_expr(expr, env, local_names, maybe_any))
                        if merged != env.get(name):
                            env[name] = merged
                            env_changed = True
                    if not env_changed:
                        break
                result = _ReturnProvenance()
                for stmt in returns:
                    if stmt.value is None:
                        continue
                    result = result.merge(summarize_expr(stmt.value, env, local_names, maybe_any))
                previous = self._return_provenance[fn]
                if result != previous:
                    self._return_provenance[fn] = previous.merge(result)
                    changed = True

    def _check_duplicate_declarations(self, statements: list[Stmt]) -> None:
        """Rejeita duas declarações de topo com valor e o mesmo nome (`E3027`).

        Função, classe e enum ocupam o mesmo slot global. O tree-walk deixaria a última
        valer em cada ponto e o checker usa a última assinatura para todas as chamadas;
        com assinaturas diferentes os dois divergem antes do backend, e o lowering não
        representa dois slots `g.<nome>` (`E4002`). Uma declaração por nome mantém I1/I4
        e evita a borda ambígua de `main`. `var`/`val` seguem a regra normal de
        redefinição global; interface e alias são tipos e não entram aqui.
        """
        seen: dict[str, Token] = {}
        for statement in statements:
            if not isinstance(statement, (Function, Class, EnumDecl)):
                continue
            name = statement.name.lexeme
            first = seen.get(name)
            if first is None:
                seen[name] = statement.name
                continue
            # O loader manga nomes de módulo (`lib$f`); a chave é o símbolo, mas o
            # diagnóstico mostra o nome-fonte para não vazar o mangling ao usuário.
            source_name = name.rsplit("$", 1)[-1]
            self._error(
                statement.name,
                f"Declaration '{source_name}' is declared more than once.",
                code=Code.DUPLICATE_DECLARATION,
                label_tokens=((first, "first declared here"),),
            )

    def _detect_entry(self, statements: list[Stmt]) -> None:
        """Reconhece o ponto de entrada: `fn main() -> Result[T, String]` (ADR-0148).

        O entry é **opt-in pela assinatura**: um `main` que não devolve `Result` continua
        uma função comum (o idioma `fn main() -> Nil` + `main()` explícito segue válido).
        Só o `main` de topo do arquivo de entrada conta; módulos e o REPL nunca têm entry.
        O tipo de retorno vem da assinatura já resolvida, então aliases valem. Um `main`
        duplicado já é `E3027` em `_check_duplicate_functions`, então aqui não há entry.
        """
        self.entry = None
        if self._entry_file is None:
            return

        candidates = [
            statement
            for statement in statements
            if isinstance(statement, Function)
            and statement.name.lexeme == "main"
            and statement.name.file == self._entry_file
        ]
        if len(candidates) != 1:
            return

        candidate = candidates[0]
        signature = self._signatures.get(candidate)
        if signature is None:
            return
        ret = signature.fn.ret
        if not (isinstance(ret, EnumTy) and ret.name == "Result"):
            return

        if candidate.params:
            self._error(
                candidate.name,
                "Entry point 'main' must take no parameters.",
                code=Code.INVALID_ENTRY_POINT,
            )
            return
        if candidate.type_params:
            self._error(
                candidate.name,
                "Entry point 'main' must not be generic.",
                code=Code.INVALID_ENTRY_POINT,
            )
            return
        if len(ret.args) != 2 or ret.args[1] is not STRING:
            self._error(
                candidate.name,
                f"Entry point 'main' must return Result[T, String], found {display(ret)}.",
                code=Code.INVALID_ENTRY_POINT,
            )
            return

        self.entry = candidate
