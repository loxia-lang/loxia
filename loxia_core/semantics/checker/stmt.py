# SPDX-License-Identifier: MIT OR Apache-2.0
"""Statement judgments."""

from __future__ import annotations

from loxia_core.diagnostics.codes import Code
from loxia_core.frontend.destructuring import (
    DestructurePattern,
    NamePattern,
    first_token,
    pattern_names,
)
from loxia_core.frontend.expr import (
    Call,
    Conditional,
    Expr,
    Get,
    Grouping,
    Index,
    Lambda,
    Literal,
    Variable,
)
from loxia_core.frontend.stmt import (
    Block,
    Break,
    Continue,
    Destructure,
    ErrorStmt,
    Expression,
    ForIn,
    If,
    Import,
    Raise,
    Return,
    Stmt,
    Try,
    Var,
    While,
)
from loxia_core.frontend.tokens import Token
from loxia_core.frontend.ty import (
    ANY,
    BYTES,
    ERROR,
    INT,
    NEVER,
    NIL,
    RANGE,
    STRING,
    ClassTy,
    FnTy,
    GenericFnTy,
    InterfaceTy,
    ListTy,
    LiteralSetTy,
    MapTy,
    TupleTy,
    Ty,
    UnionTy,
    display,
    is_nilable,
    literal_set,
    non_nil,
    union,
)
from loxia_core.semantics.checker.contract import CheckerContract
from loxia_core.semantics.checker.model import (
    _PatternSource,
    _ReturnProvenance,
)
from loxia_core.semantics.flow import (
    Invalidation,
    LoopContext,
    RefinementKey,
    RefinementState,
    join_exits,
    join_states,
)
from loxia_core.semantics.type_instrumentation import (
    SITE_BINDING,
    SITE_RETURN,
)


class StmtMixin(CheckerContract):
    """Statement judgments."""

    # --- statements ---

    def visit_block_stmt(self, stmt: Block) -> None:
        self._begin_scope(stmt)
        try:
            self._check_sequence(stmt.statements)
        finally:
            self._end_scope()

    def _check_sequence(self, statements: list[Stmt]) -> None:
        """Checa uma sequência; depois de um terminador o código não muda o estado.

        O código inalcançável continua sendo checado (diagnósticos permanecem), mas não
        contribui para o estado de saída (ADR-0141).
        """
        terminated = False
        for statement in statements:
            if terminated:
                saved = dict(self._narrowings)
                self._check_stmt(statement)
                self._narrowings = saved
                continue
            self._check_stmt(statement)
            terminated = self._terminates(statement)

    def visit_import_stmt(self, stmt: Import) -> None:
        return

    def visit_expression_stmt(self, stmt: Expression) -> None:
        self._infer(stmt.expression)

    def visit_for_in_stmt(self, stmt: ForIn) -> None:
        iterable = self._infer(stmt.iterable)
        if not (
            iterable in (RANGE, STRING, BYTES) or isinstance(iterable, (ListTy, MapTy, TupleTy))
        ):
            # `iter`/`next` de tipo de usuário (ou `Any`/desconhecido) podem escrever.
            self._mark_container_effect()
        element = self.element_type(iterable, stmt.name)

        if isinstance(iterable, (ClassTy, InterfaceTy)) or iterable == ANY:
            # Iterador de usuário pode mutar o que quiser: invalidação conservadora.
            self._invalidate_members(reason="iteration", token=stmt.name)
            self._invalidate_captured(token=stmt.name)
            self._stale_views(token=stmt.name)
        base = dict(self._narrowings)
        body_state: RefinementState = dict(base)
        context = LoopContext()
        self._loops.append(context)
        self._begin_scope(stmt)
        self._define(stmt.name, element)
        if self._is_mutable_container(element) and self._is_view_expr(stmt.iterable):
            key = self._key_of_token(stmt.name)
            assert key is not None
            self._mark_view_binding((key[0], stmt.name.lexeme, ()), element)
        try:
            self._check_stmt(stmt.body)
            body_state = dict(self._narrowings)
        finally:
            self._loops.pop()
            self._end_scope()
        # O corpo pode executar zero vezes; `break` concorre à saída (ADR-0141).
        self._narrowings = join_exits(base, body_state, *context.breaks)

    def element_type(self, iterable: Ty, token: Token) -> Ty:
        """Tipo do elemento de um iterável; checker e LSP (inlay hints) compartilham."""
        if iterable == ERROR:
            return ERROR
        if iterable == ANY:
            return ANY
        if iterable == RANGE:
            return INT
        if iterable == STRING:
            return STRING
        if iterable == BYTES:
            return INT
        if isinstance(iterable, ListTy):
            return iterable.element
        if isinstance(iterable, MapTy):
            return iterable.key
        if isinstance(iterable, TupleTy):
            return union(*iterable.items)
        if isinstance(iterable, (ClassTy, InterfaceTy)):
            return self._iterator_element(iterable, token)

        self._error(
            token,
            "Can only iterate over a range, a list, a map or a string.",
            code=Code.INVALID_ITERATION,
        )
        return ERROR

    def _method_on_type(self, ty: Ty, name: str) -> FnTy | None:
        if isinstance(ty, ClassTy):
            method = self._find_method(ty.name, name)
            info = self._classes.get(ty.name)
            if method is not None and ty.args and info is not None and info.type_params:
                substituted = self._substitute(
                    method,
                    dict(zip(info.type_params, ty.args, strict=True)),
                )
                assert isinstance(substituted, FnTy)
                return substituted
            return method
        if isinstance(ty, InterfaceTy):
            interface_info = self._interfaces.get(ty.name)
            if interface_info is None:
                return None
            return interface_info.methods.get(name)

        return None

    def _iterator_element(self, iterable: Ty, token: Token) -> Ty:
        iter_method = self._method_on_type(iterable, "iter")
        if iter_method is None:
            self._error(
                token,
                f"'{display(iterable)}' is not iterable: define "
                "iter() returning an iterator with next() -> T?.",
                code=Code.INVALID_ITERATION,
            )
            return ERROR
        if len(iter_method.params) != 0 or iter_method.min_params != 0:
            self._error(
                token,
                "iter() must take no arguments.",
                code=Code.INVALID_ITERATION,
            )
            return ERROR

        iterator = iter_method.ret
        next_method = self._method_on_type(iterator, "next")
        if next_method is None:
            self._error(
                token,
                f"iter() must return an iterator with next() -> T?, found '{display(iterator)}'.",
                code=Code.INVALID_ITERATION,
            )
            return ERROR
        if len(next_method.params) != 0 or next_method.min_params != 0:
            self._error(
                token,
                "next() must take no arguments.",
                code=Code.INVALID_ITERATION,
            )
            return ERROR

        result = next_method.ret
        if not is_nilable(result):
            self._error(
                token,
                f"next() must return T?, found '{display(result)}'.",
                code=Code.INVALID_ITERATION,
            )
            return ERROR
        element = non_nil(result)
        if element in (ANY, NEVER):
            self._error(
                token,
                "next() must return T? with a concrete T.",
                code=Code.INVALID_ITERATION,
            )
            return ERROR
        return element

    def visit_if_stmt(self, stmt: If) -> None:
        self._infer(stmt.condition)
        then_refinements = self._refinements(stmt.condition, True)
        else_refinements = self._refinements(stmt.condition, False)
        base = dict(self._narrowings)

        then_state, then_returns = self._check_branch(stmt.then_branch, then_refinements)
        if stmt.else_branch is not None:
            else_state, else_returns = self._check_branch(stmt.else_branch, else_refinements)
        else:
            else_state = dict(base)
            else_state.update(else_refinements)
            else_returns = False

        # Junta o estado dos caminhos que chegam ao fim do `if`.
        if then_returns and else_returns:
            self._narrowings = base
        elif then_returns:
            self._narrowings = dict(else_state)
        elif else_returns:
            self._narrowings = dict(then_state)
        else:
            self._narrowings = self._join_states(then_state, else_state)

    def _check_branch(
        self, stmt: Stmt, refinements: dict[RefinementKey, Ty]
    ) -> tuple[dict[RefinementKey, Ty], bool]:
        base = dict(self._narrowings)
        try:
            self._apply_refinements(refinements)
            self._check_stmt(stmt)
            state = dict(self._narrowings)
            returns = self._always_returns(stmt)
        finally:
            self._narrowings = base
        return state, returns

    def _join_states(
        self,
        left: RefinementState,
        right: RefinementState,
    ) -> RefinementState:
        return join_states(left, right)

    def _check_list_from(
        self, statements: list[Stmt], state: dict[RefinementKey, Ty], anchor: object
    ) -> dict[RefinementKey, Ty]:
        """Checa uma lista em escopo novo, partindo de `state`, e devolve a saída."""
        self._narrowings = dict(state)
        self._begin_scope(anchor)
        try:
            self._check_sequence(statements)
        finally:
            self._end_scope()
        return dict(self._narrowings)

    def visit_try_stmt(self, stmt: Try) -> None:
        base = dict(self._narrowings)
        # `break`/`continue` do corpo e dos handlers só concluem o salto depois do
        # `finally`; os estados gravados precisam receber as invalidações dele.
        break_marks = [(context, len(context.breaks)) for context in self._loops]
        body_state = self._check_list_from(stmt.body, base, (stmt, "body"))
        body_returns = self._body_always_returns(stmt.body)

        handler_states: list[dict[RefinementKey, Ty]] = []
        handler_returns: list[bool] = []
        for index, clause in enumerate(stmt.handlers):
            exception_ty = self._resolve_exception_type(clause.type_name)
            if clause.type_name.lexeme == "Exception" and index != len(stmt.handlers) - 1:
                self._error(
                    clause.type_name,
                    "Catch-all 'Exception' must be the last handler.",
                    code=Code.INVALID_CHECKER_DECLARATION,
                )

            self._narrowings = dict(base)
            self._begin_scope((stmt, clause))
            self._define(clause.binding, exception_ty)
            self._except_depth += 1
            try:
                for statement in clause.body:
                    self._check_stmt(statement)
            finally:
                self._except_depth -= 1
                self._end_scope()
            handler_states.append(dict(self._narrowings))
            handler_returns.append(self._body_always_returns(clause.body))

        continuing: list[dict[RefinementKey, Ty]] = []
        if not body_returns:
            continuing.append(body_state)
        for state, returns in zip(handler_states, handler_returns, strict=True):
            if not returns:
                continuing.append(state)
        if not continuing:
            continuing.append(base)
        merged = continuing[0]
        for state in continuing[1:]:
            merged = self._join_states(merged, state)
        self._narrowings = merged

        if stmt.finally_body is not None:
            pending = [
                (context, start, len(context.breaks))
                for context, start in break_marks
                if len(context.breaks) > start
            ]
            journal: list[Invalidation] = []
            self._journals.append(journal)
            try:
                self._narrowings = self._check_list_from(
                    stmt.finally_body, merged, (stmt, "finally")
                )
            finally:
                self._journals.pop()
            for context, start, end in pending:
                for state in context.breaks[start:end]:
                    self._apply_invalidations(state, journal)

    def visit_raise_stmt(self, stmt: Raise) -> None:
        if stmt.value is None:
            if self._except_depth == 0:
                self._error(
                    stmt.keyword,
                    "Can't re-raise outside of an except block.",
                    code=Code.INVALID_CHECKER_DECLARATION,
                )
            return

        raised = self._infer(stmt.value)
        if raised == ERROR:
            return
        if raised == ANY or not self._assignable(ClassTy("Exception"), raised):
            self._error(
                stmt.keyword,
                f"Can only raise Exception instances, found {display(raised)}.",
                notes=self._provenance_notes(stmt.value, stmt.keyword),
                code=Code.TYPE_MISMATCH,
            )

    def _expr_token(self, expr: Expr) -> Token | None:
        if isinstance(expr, Variable):
            return expr.name
        if isinstance(expr, Get):
            return expr.name
        if isinstance(expr, Index):
            return expr.bracket
        if isinstance(expr, Call):
            return expr.paren
        if isinstance(expr, Grouping):
            return self._expr_token(expr.expression)
        if isinstance(expr, Lambda):
            return expr.keyword

        return None

    def visit_break_stmt(self, stmt: Break) -> None:
        """`break` concorre ao merge pós-laço com o estado do ponto do salto (ADR-0141)."""
        if self._loops:
            self._loops[-1].breaks.append(dict(self._narrowings))

    def visit_continue_stmt(self, stmt: Continue) -> None:
        """`continue` volta ao topo do laço: não concorre à saída e não inventa refino.

        O estado do ponto já entrou no corpo; sem fixpoint de laço, o merge pós-laço é
        conservador (ADR-0141).
        """
        return

    def visit_return_stmt(self, stmt: Return) -> None:
        if self._current_return == NEVER:
            # `-> Never` é raise-only: nenhum `return` (com ou sem valor) diverge.
            # Continua inferindo o valor para os mapas do THIR, mas sem um segundo
            # erro de tipo para o mesmo `return` (#513).
            if stmt.value is not None and not self._in_initializer:
                actual = self._infer(stmt.value)
                if self._return_collector is not None:
                    self._return_collector.append(actual)
            elif self._return_collector is not None:
                self._return_collector.append(NIL)
            self._error(
                stmt.keyword,
                "Function returning Never can't return.",
                code=Code.RETURN_PATH,
            )
            return

        if stmt.value is None:
            if self._return_collector is not None:
                self._return_collector.append(NIL)

            if (
                self._current_return is not None
                and not is_nilable(self._current_return)
                and self._current_return not in (ANY, NEVER, ERROR)
            ):
                self._error(
                    stmt.keyword,
                    f"Expected {display(self._current_return)}, found Nil.",
                    code=Code.TYPE_MISMATCH,
                )
            return

        if self._in_initializer:
            self._error(
                stmt.keyword,
                "Can't return a value from an initializer.",
                code=Code.INVALID_CHECKER_DECLARATION,
            )
            return

        if self._current_return is not None:
            actual = self._check(
                stmt.value,
                self._current_return,
                stmt.keyword,
                probe_site=SITE_RETURN,
            )
        else:
            actual = self._infer(stmt.value)

        self._record_return_provenance(stmt.value)
        if self._return_collector is not None:
            self._return_collector.append(actual)

    def _record_return_provenance(self, expr: Expr) -> None:
        fn = self._current_function
        if fn is None or not self._is_view_expr(expr):
            return
        current = self._return_provenance.get(fn, _ReturnProvenance())
        self._return_provenance[fn] = current.merge(_ReturnProvenance(view=True))

    def _storage_annotation(self, ty: Ty, token: Token, what: str) -> Ty:
        """`Nil` não tem representação de slot no backend; recusa no check."""
        if ty == NIL:
            self._error(
                token,
                f"{what} of type Nil are not supported; use `Any`.",
                code=Code.INVALID_TYPE_ANNOTATION,
            )
            return ANY
        return ty

    def visit_var_stmt(self, stmt: Var) -> None:
        if (
            stmt.type_annotation is None
            and not stmt.mutable
            and isinstance(stmt.initializer, Lambda)
        ):
            # T4: `val f = fn(x) => x` generaliza para um esquema polimórfico.
            scheme = self._polymorphic_lambda(stmt.initializer)
            self._publish(stmt.initializer, scheme)
            self._define(stmt.name, scheme)
            return

        if stmt.type_annotation is not None:
            annotated = self._storage_annotation(
                self._resolve_type(stmt.type_annotation, stmt.name), stmt.name, "Variables"
            )
            if stmt.initializer is not None:
                self._check(stmt.initializer, annotated, stmt.name, probe_site=SITE_BINDING)
            self._define(stmt.name, annotated)
            if stmt.initializer is not None:
                site = self._key_of_token(stmt.name)
                assert site is not None
                key = (site[0], stmt.name.lexeme, ())
                is_view = self._is_view_binding_type(annotated) and self._is_view_expr(
                    stmt.initializer
                )
                if is_view:
                    self._mark_view_binding(key, annotated)
                self._record_alias_set(key, stmt.initializer, is_view=is_view)
                self._mark_alias_carrier_binding(key, annotated, stmt.initializer)
                source = self._expr_provenance(stmt.initializer, annotated)
                self._store_binding_source(key, annotated, source)
            if not stmt.mutable and stmt.initializer is not None:
                self._seed_literal_domain(stmt.name, annotated, stmt.initializer)
            return

        if stmt.initializer is None:
            self._error(
                stmt.name,
                f"Can't infer type of '{stmt.name.lexeme}'; add an annotation.",
                code=Code.MISSING_ANNOTATION,
            )
            self._define(stmt.name, ANY)
            return

        inferred = self._infer(stmt.initializer)
        if isinstance(inferred, GenericFnTy):
            self._generic_value_error(stmt.name, inferred.name)
            self._define(stmt.name, ANY)
            return
        if stmt.mutable and inferred == NIL:
            self._error(
                stmt.name,
                f"Can't infer type of '{stmt.name.lexeme}' from nil; add an annotation.",
                code=Code.MISSING_ANNOTATION,
            )
            self._define(stmt.name, ANY)
            return

        self._define(stmt.name, inferred)
        site = self._key_of_token(stmt.name)
        assert site is not None
        key = (site[0], stmt.name.lexeme, ())
        is_view = self._is_view_binding_type(inferred) and self._is_view_expr(stmt.initializer)
        if is_view:
            self._mark_view_binding(key, inferred)
        self._record_alias_set(key, stmt.initializer, is_view=is_view)
        self._mark_alias_carrier_binding(key, inferred, stmt.initializer)
        source = self._expr_provenance(stmt.initializer, inferred)
        self._store_binding_source(key, inferred, source)
        if not stmt.mutable:
            self._seed_literal_domain(stmt.name, inferred, stmt.initializer)

    def _seed_literal_domain(self, name: Token, declared: Ty, initializer: Expr) -> None:
        """`val` ligado a literal (direto/grouping/ternário) guarda o domínio para `match`.

        `var` fica de fora: o valor pode mudar depois da declaração e o domínio deixaria
        de valer. Só o mesmo tipo base registra (nada de `Int` promovido a `Float`), e a
        entrada é apagada como qualquer narrowing quando o escopo fecha.
        """
        domain = self._literal_value_domain(initializer)
        if domain is None or domain.base != declared:
            return
        found = self._key_of_token(name)
        if found is None:
            return
        self._narrowings[(found[0], name.lexeme, ())] = domain

    def _literal_value_domain(self, expr: Expr) -> LiteralSetTy | None:
        """Domínio verificável de um inicializador, sem olhar o fluxo."""
        if isinstance(expr, Grouping):
            return self._literal_value_domain(expr.expression)
        if isinstance(expr, Literal):
            return self._singleton_domain(expr.value)
        if isinstance(expr, Conditional):
            then = self._literal_value_domain(expr.then_branch)
            other = self._literal_value_domain(expr.else_branch)
            if then is None or other is None or then.base != other.base:
                return None
            return literal_set(then.base, then.values + other.values)

        return None

    def visit_error_stmt(self, stmt: ErrorStmt) -> None:
        return

    def visit_while_stmt(self, stmt: While) -> None:
        self._infer(stmt.condition)
        base = dict(self._narrowings)
        body_state: RefinementState = dict(base)
        context = LoopContext()
        self._loops.append(context)
        try:
            body_state, _ = self._check_branch(stmt.body, self._refinements(stmt.condition, True))
        finally:
            self._loops.pop()
        # A saída normal (zero iterações e fallthrough) satisfaz a condição falsa; o
        # `break` não. Refina cada saída normal em separado (descartando a impossível)
        # e só então junta os saltos (ADR-0141).
        exits = [
            state
            for state in (
                self._refine_state(base, stmt.condition, False),
                self._refine_state(body_state, stmt.condition, False),
            )
            if state is not None
        ]
        exits.extend(context.breaks)
        self._narrowings = join_exits(*exits) if exits else {}

    def visit_destructure_stmt(self, stmt: Destructure) -> None:
        names = pattern_names(stmt.pattern)
        seen: set[str] = set()
        for name in names:
            if name.lexeme in seen:
                self._error(
                    name,
                    f"Variable '{name.lexeme}' is declared twice in this destructuring.",
                    code=Code.INVALID_CHECKER_DECLARATION,
                )
            seen.add(name.lexeme)

        token = first_token(stmt.pattern)
        if stmt.type_annotation is not None:
            declared = self._resolve_type(stmt.type_annotation, token)
            self._check(stmt.initializer, declared, token, probe_site=SITE_BINDING)
            ty = declared
        else:
            ty = self._infer(stmt.initializer)
            self._record_probe(stmt.initializer, ty, SITE_BINDING, token)

        source = self._expr_provenance(stmt.initializer, ty)
        provenance = self._destructure_provenance(stmt.pattern, ty, source)
        self._bind_pattern(stmt.pattern, ty, provenance)

    def _bind_pattern(
        self,
        pattern: DestructurePattern,
        ty: Ty,
        provenance: dict[str, _PatternSource],
    ) -> None:
        if isinstance(pattern, NamePattern):
            self._define(pattern.name, ty)
            source = provenance.get(pattern.name.lexeme)
            if source is not None:
                site = self._key_of_token(pattern.name)
                assert site is not None
                key = (site[0], pattern.name.lexeme, ())
                self._bind_provenance(key, ty, source)
            return

        token = first_token(pattern)
        items = self._destructure_items(ty, token)
        if items is None or len(items) != len(pattern.elements):
            if items is not None:
                self._error(
                    token,
                    f"Destructuring expects {len(pattern.elements)} values, found {len(items)}.",
                    code=Code.ARITY_MISMATCH,
                )
            for name in pattern_names(pattern):
                self._define(name, ERROR)
            return

        for element, item in zip(pattern.elements, items, strict=True):
            self._bind_pattern(element, item, provenance)

    def _destructure_items(self, ty: Ty, token: Token) -> tuple[Ty, ...] | None:
        if ty == ANY:
            self._error(
                token,
                "Can't destructure Any; add a tuple annotation.",
                code=Code.MISSING_ANNOTATION,
            )
            return None
        if isinstance(ty, TupleTy):
            return ty.items
        if isinstance(ty, UnionTy) and all(isinstance(member, TupleTy) for member in ty.members):
            members = [member for member in ty.members if isinstance(member, TupleTy)]
            arity = len(members[0].items)
            if any(len(member.items) != arity for member in members):
                self._error(
                    token,
                    "Tuple members of the union have different arity.",
                    code=Code.TYPE_MISMATCH,
                )
                return None
            return tuple(
                union(*(member.items[position] for member in members)) for position in range(arity)
            )

        self._error(
            token, f"Can only destructure tuples, found {display(ty)}.", code=Code.TYPE_MISMATCH
        )
        return None
