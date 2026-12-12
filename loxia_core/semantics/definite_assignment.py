# SPDX-License-Identifier: MIT OR Apache-2.0
"""Atribuição definitiva de locais (CHK-P0.2, issue #512).

O checker tipa ``var x: Int`` sem inicializador como ``Int``, mas o slot guarda
``nil`` em runtime: uma leitura antes da atribuição passa no ``--check`` e morre
com ``R1006`` no oráculo. Este passe recusa a leitura (I2: nada implícito) do
mesmo jeito que o [ADR-0023] já fez para campos.

Escopo desta fatia: **locais de função/método/lambda**. Statements de topo são
globais e continuam com o comportamento anterior até a fatia #512b; o passe nem
os visita para declarar. O estado é um conjunto de *binding ids* (cada declaração
local ganha um id único), o que resolve sombreamento sem comparar nomes.

O contrato de fluxo é o conservador: um binding só conta como atribuído quando
**todos** os caminhos que chegam ao uso o atribuíram. ``if``/ternário/``match``/
``and``/``or``/``try`` fazem interseção; laços podem executar zero vezes;
``return``/``raise``/``break``/``continue`` encerram o caminho. Lambda e função
aninhada analisam o corpo com o estado de captura do **ponto de criação** e não
propagam atribuições para fora (regra documentada na ADR-0174).

[ADR-0023]: ../docs/adr/0023-soundness-do-checker.md
"""

from __future__ import annotations

from collections.abc import Callable

from loxia_core.frontend import expr as ast
from loxia_core.frontend import stmt as ast_stmt
from loxia_core.frontend.destructuring import pattern_names
from loxia_core.frontend.expr import Expr
from loxia_core.frontend.stmt import Param, Stmt
from loxia_core.frontend.tokens import Token

State = frozenset[int]
"""Bindings locais definitivamente atribuídos num ponto do programa."""

Report = Callable[[Token, str], None]


def _join(left: State | None, right: State | None) -> State | None:
    """Interseção de dois caminhos; ``None`` é o caminho que não continua."""
    if left is None:
        return right
    if right is None:
        return left
    return left & right


def _intersect(states: list[State]) -> State | None:
    if not states:
        return None
    result = states[0]
    for state in states[1:]:
        result &= state
    return result


class DefiniteAssignment:
    """Dataflow de inicialização para locais, com escopos léxicos próprios."""

    def __init__(self, report: Report) -> None:
        self._report = report
        # Cada declaração local recebe um id; sombrear cria outro id.
        self._next_binding = 0
        self._scopes: list[dict[str, int]] = []
        # Em statements de topo (globais) nada é declarado nem reportado; a
        # análise só atravessa até um corpo de função/método/lambda.
        self._tracking = False

    def run(self, statements: list[Stmt]) -> None:
        self._exec_list(statements, frozenset())

    # -- escopos e bindings ------------------------------------------------

    def _declare(self, name: Token, state: State, *, assigned: bool) -> State:
        if not self._tracking:
            return state
        binding = self._next_binding
        self._next_binding += 1
        self._scopes[-1][name.lexeme] = binding
        return state | {binding} if assigned else state

    def _binding(self, name: str) -> int | None:
        for scope in reversed(self._scopes):
            found = scope.get(name)
            if found is not None:
                return found
        return None

    def _read(self, name: Token, state: State) -> None:
        if not self._tracking:
            return
        binding = self._binding(name.lexeme)
        if binding is not None and binding not in state:
            self._report(
                name,
                f"Variable '{name.lexeme}' is used before it is assigned.",
            )

    def _assign(self, name: Token, state: State) -> State:
        if not self._tracking:
            return state
        binding = self._binding(name.lexeme)
        return state | {binding} if binding is not None else state

    # -- statements --------------------------------------------------------

    def _exec_list(self, statements: list[Stmt], state: State) -> State | None:
        current: State | None = state
        for statement in statements:
            if current is None:
                return None
            current = self._stmt(statement, current)
        return current

    def _stmt(self, stmt: Stmt, state: State) -> State | None:
        if isinstance(stmt, ast_stmt.Expression):
            return self._expr(stmt.expression, state)
        if isinstance(stmt, ast_stmt.Block):
            self._scopes.append({})
            try:
                return self._exec_list(stmt.statements, state)
            finally:
                self._scopes.pop()
        if isinstance(stmt, ast_stmt.If):
            state = self._expr(stmt.condition, state)
            then_state = self._stmt(stmt.then_branch, state)
            else_state = state if stmt.else_branch is None else self._stmt(stmt.else_branch, state)
            return _join(then_state, else_state)
        if isinstance(stmt, ast_stmt.While):
            # A condição roda ao menos uma vez; o corpo pode rodar zero vezes e
            # atribuições de dentro dele (inclusive antes de um `break`) não são
            # definitivas na saída.
            state = self._expr(stmt.condition, state)
            self._stmt(stmt.body, state)
            return state
        if isinstance(stmt, ast_stmt.ForIn):
            state = self._expr(stmt.iterable, state)
            # O iterável pode ser vazio: o corpo nunca é obrigatório.
            self._scopes.append({})
            inner = self._declare(stmt.name, state, assigned=True)
            try:
                self._stmt(stmt.body, inner)
            finally:
                self._scopes.pop()
            return state
        if isinstance(stmt, ast_stmt.Try):
            return self._stmt_try(stmt, state)
        if isinstance(stmt, ast_stmt.Return):
            if stmt.value is not None:
                self._expr(stmt.value, state)
            return None
        if isinstance(stmt, ast_stmt.Raise):
            if stmt.value is not None:
                self._expr(stmt.value, state)
            return None
        if isinstance(stmt, ast_stmt.Break | ast_stmt.Continue):
            return None
        if isinstance(stmt, ast_stmt.Var):
            if stmt.initializer is not None:
                state = self._expr(stmt.initializer, state)
            return self._declare(stmt.name, state, assigned=stmt.initializer is not None)
        if isinstance(stmt, ast_stmt.Destructure):
            state = self._expr(stmt.initializer, state)
            for name in pattern_names(stmt.pattern):
                state = self._declare(name, state, assigned=True)
            return state
        if isinstance(stmt, ast_stmt.Function):
            return self._stmt_function(stmt, state)
        if isinstance(stmt, ast_stmt.Class):
            return self._stmt_class(stmt, state)
        if isinstance(stmt, ast_stmt.EnumDecl):
            return self._declare(stmt.name, state, assigned=True)
        if isinstance(
            stmt,
            ast_stmt.Import | ast_stmt.Interface | ast_stmt.TypeAlias | ast_stmt.ErrorStmt,
        ):
            return state
        raise AssertionError(f"definite assignment: unhandled statement {type(stmt).__name__}")

    def _stmt_try(self, stmt: ast_stmt.Try, state: State) -> State | None:
        # O corpo pode lançar em qualquer ponto: handler e `finally` partem do
        # estado anterior ao `try` (conservador e correto).
        pre = state
        self._scopes.append({})
        try:
            body_state = self._exec_list(stmt.body, state)
        finally:
            self._scopes.pop()

        outs: list[State] = [] if body_state is None else [body_state]
        for clause in stmt.handlers:
            self._scopes.append({})
            try:
                handler = self._declare(clause.binding, pre, assigned=True)
                handler_state = self._exec_list(clause.body, handler)
            finally:
                self._scopes.pop()
            if handler_state is not None:
                outs.append(handler_state)

        combined = _intersect(outs)
        if stmt.finally_body is None:
            return combined

        self._scopes.append({})
        try:
            finally_state = self._exec_list(stmt.finally_body, pre)
        finally:
            self._scopes.pop()
        if finally_state is None:
            # `return`/`raise`/`break` incondicional no `finally`: o `try` não cai.
            return None
        if combined is None:
            # Todo caminho normal terminou; não há continuação para o `finally` salvar.
            return None
        # O `finally` roda em todo caminho e suas atribuições são definitivas.
        return combined | finally_state

    def _stmt_function(self, stmt: ast_stmt.Function, state: State) -> State:
        if self._tracking:
            state = self._declare(stmt.name, state, assigned=True)
        self._analyze_callable(stmt.params, stmt.body, state)
        return state

    def _stmt_class(self, stmt: ast_stmt.Class, state: State) -> State:
        if stmt.superclass is not None:
            self._read(stmt.superclass.name, state)
        if self._tracking:
            state = self._declare(stmt.name, state, assigned=True)
        # Inicializadores de campo e corpos de método rodam depois, num ambiente
        # próprio: leem a captura do ponto de criação e não propagam atribuições.
        for field_decl in stmt.fields:
            if field_decl.initializer is not None:
                self._expr(field_decl.initializer, state)
        for method in stmt.methods:
            self._analyze_callable(method.params, method.body, state)
        return state

    def _analyze_callable(self, params: list[Param], body: list[Stmt], state: State) -> None:
        """Analisa um corpo com o estado de captura atual, isolado do chamador."""
        saved_tracking = self._tracking
        saved_scopes = self._scopes
        captured = [dict(scope) for scope in self._scopes] if saved_tracking else []
        self._tracking = True
        self._scopes = captured
        try:
            # Defaults são avaliados na chamada, mas ler a captura do ponto de
            # criação é conservador: o que não estava atribuído ali pode não estar
            # na chamada. Atribuições dentro de um default não vazam.
            for param in params:
                if param.default is not None:
                    self._expr(param.default, state)
            self._scopes.append({})
            inner = state
            for param in params:
                inner = self._declare(param.name, inner, assigned=True)
            self._exec_list(body, inner)
        finally:
            self._tracking = saved_tracking
            self._scopes = saved_scopes

    # -- expressões --------------------------------------------------------

    def _expr(self, expr: Expr, state: State) -> State:
        if isinstance(expr, ast.Variable):
            self._read(expr.name, state)
            return state
        if isinstance(expr, ast.Assign):
            state = self._expr(expr.value, state)
            return self._assign(expr.name, state)
        if isinstance(expr, ast.Grouping):
            return self._expr(expr.expression, state)
        if isinstance(expr, ast.Binary):
            return self._expr(expr.right, self._expr(expr.left, state))
        if isinstance(expr, ast.Unary):
            return self._expr(expr.right, state)
        if isinstance(expr, ast.Range):
            return self._expr(expr.end, self._expr(expr.start, state))
        if isinstance(expr, ast.Call):
            state = self._expr(expr.callee, state)
            for argument in expr.arguments:
                state = self._expr(argument, state)
            return state
        if isinstance(expr, ast.Get):
            return self._expr(expr.object, state)
        if isinstance(expr, ast.Set):
            state = self._expr(expr.object, state)
            return self._expr(expr.value, state)
        if isinstance(expr, ast.Index):
            return self._expr(expr.index, self._expr(expr.object, state))
        if isinstance(expr, ast.IndexSet):
            state = self._expr(expr.object, state)
            state = self._expr(expr.index, state)
            return self._expr(expr.value, state)
        if isinstance(expr, ast.Logical):
            # O lado direito pode não rodar: só as atribuições do esquerdo valem.
            left = self._expr(expr.left, state)
            right = self._expr(expr.right, left)
            return left & right
        if isinstance(expr, ast.Conditional):
            state = self._expr(expr.condition, state)
            then_state = self._expr(expr.then_branch, state)
            else_state = self._expr(expr.else_branch, state)
            return then_state & else_state
        if isinstance(expr, ast.ListLiteral):
            for element in expr.elements:
                state = self._expr(element, state)
            return state
        if isinstance(expr, ast.MapLiteral):
            for key, value in expr.entries:
                state = self._expr(key, state)
                state = self._expr(value, state)
            return state
        if isinstance(expr, ast.TupleLiteral):
            for element in expr.elements:
                state = self._expr(element, state)
            return state
        if isinstance(expr, ast.InterpolatedString):
            for part in expr.parts:
                if not isinstance(part, str):
                    state = self._expr(part, state)
            return state
        if isinstance(expr, ast.Is | ast.As):
            return self._expr(expr.left, state)
        if isinstance(expr, ast.Lambda):
            self._analyze_callable(expr.params, expr.body, state)
            return state
        if isinstance(expr, ast.Match):
            return self._expr_match(expr, state)
        if isinstance(expr, ast.Literal | ast.This | ast.Super | ast.ErrorExpr):
            return state
        raise AssertionError(f"definite assignment: unhandled expression {type(expr).__name__}")

    def _expr_match(self, expr: ast.Match, state: State) -> State:
        state = self._expr(expr.scrutinee, state)
        arms: list[State] = []
        for arm in expr.arms:
            arm_state = state
            pattern = arm.pattern
            scoped = isinstance(pattern, ast.VariantPattern)
            if isinstance(pattern, ast.VariantPattern):
                self._scopes.append({})
                for binding in pattern.bindings:
                    arm_state = self._declare(binding, arm_state, assigned=True)
            try:
                arms.append(self._expr(arm.body, arm_state))
            finally:
                if scoped:
                    self._scopes.pop()
        # Só um braço roda; um `match` não exaustivo lança em runtime e não cai
        # para a continuação, então a interseção dos braços é o estado seguro.
        merged = _intersect(arms)
        return state if merged is None else merged


def check_definite_assignment(statements: list[Stmt], report: Report) -> None:
    """Reporta toda leitura local que não é dominada por uma atribuição."""
    DefiniteAssignment(report).run(statements)
