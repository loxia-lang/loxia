# SPDX-License-Identifier: MIT OR Apache-2.0
"""Atribuição definitiva de locais e globais (CHK-P0.2, issue #512).

O checker tipa ``var x: Int`` sem inicializador como ``Int``, mas o slot guarda
``nil`` em runtime: uma leitura antes da atribuição passa no ``--check`` e morre
com ``R1006`` no oráculo. Este passe recusa a leitura (I2: nada implícito) do
mesmo jeito que o [ADR-0023] já fez para campos.

O escopo cobre **locais de função/método/lambda e de blocos de topo** (#512a,
#512b) e **globais/topo de módulo** (#512b). O estado é um conjunto de *binding
ids*: cada declaração local ganha um id único, e um global mantém o id entre
redeclarações; assim o sombreamento se resolve sem comparar nomes. Métodos
default de interface são corpos deferidos, como métodos de classe e
inicializadores de campo.

Uma anotação nilable (`T?`, `Any`, ou um alias resolvido para um deles) sem
inicializador é legível porque `nil` é um valor do próprio tipo, tanto em global
quanto em local. Aliases de tipo são transparentes: o passe resolve o nome antes
de decidir se a anotação é nilable.

Regra dos globais: um global tipado sem inicializador nasce não atribuído e só
pode ser lido depois de uma atribuição que domine o uso no fluxo de topo. Um
global com inicializador, ou anotado ``T?``, é legível pelo seu tipo. Dentro de
função/método/lambda (e de inicializador de campo, que roda na construção), a
leitura é recusada quando o global não está atribuído no ponto de criação ou
quando uma declaração sem inicializador do nome ainda pode rodar depois dele: o
corpo pode executar antes dessa declaração. O custo é conservador — uma função
criada antes da atribuição continua recusada mesmo chamada só depois, e uma
redeclaração sem inicializador depois da função mantém o nome desconfiado — e
está documentado na ADR-0175.

O contrato de fluxo é o conservador: um binding só conta como atribuído quando
**todos** os caminhos que chegam ao uso o atribuíram. ``if``/ternário/``match``/
``and``/``or``/``try`` fazem interseção; laços podem executar zero vezes;
``return``/``raise``/``break``/``continue`` encerram o caminho. Lambda e função
aninhada analisam o corpo com o estado de captura do **ponto de criação** e não
propagam atribuições para fora (regra documentada na ADR-0174).

[ADR-0023]: ../docs/adr/0023-soundness-do-checker.md
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from loxia_core.frontend import expr as ast
from loxia_core.frontend import stmt as ast_stmt
from loxia_core.frontend.destructuring import pattern_names
from loxia_core.frontend.expr import Expr
from loxia_core.frontend.stmt import Param, Stmt
from loxia_core.frontend.tokens import Token
from loxia_core.frontend.ty import ClassTy, Ty, UnionTy, is_nilable

State = frozenset[int]
"""Bindings (locais e globais) definitivamente atribuídos num ponto do programa."""

Report = Callable[[Token, str], None]

Aliases = Mapping[str, Ty]


def _resolve_alias_type(ty: Ty, aliases: Aliases) -> Ty:
    """Resolve um nome de alias no nível superior da anotação (aliases não são genéricos)."""
    seen: set[str] = set()
    while isinstance(ty, ClassTy) and not ty.args:
        target = aliases.get(ty.name)
        if target is None or ty.name in seen:
            break
        seen.add(ty.name)
        ty = target
    return ty


def _is_nilable(ty: Ty, aliases: Aliases) -> bool:
    """`T?`/`Any` depois de resolver aliases, inclusive dentro de uma união."""
    resolved = _resolve_alias_type(ty, aliases)
    if is_nilable(resolved):
        return True
    if isinstance(resolved, UnionTy):
        return any(_is_nilable(member, aliases) for member in resolved.members)
    return False


def _uninitialized_typed_globals(statements: list[Stmt], aliases: Aliases) -> dict[str, int]:
    """Conta os globais tipados sem inicializador que ainda restam no fluxo de topo.

    Percorre o fluxo de topo que **não** abre escopo próprio (`if`/`while` sem
    bloco), porque um `var` ali ainda é global; um `Block`/`try`/`for-in` abre
    escopo e declara local. A contagem é consumida na ordem em que o passe visita
    as declarações: num ponto qualquer ela representa as declarações sem
    inicializador que ainda podem rodar. Uma função declarada depois da última
    dessas declarações (e com o global já atribuído) pode ler o global; antes
    disso, não — a função pode rodar enquanto o slot ainda é nil.
    """
    counts: dict[str, int] = {}
    pending = list(statements)
    while pending:
        stmt = pending.pop()
        if isinstance(stmt, ast_stmt.Var):
            if (
                stmt.type_annotation is not None
                and stmt.initializer is None
                and not _is_nilable(stmt.type_annotation, aliases)
            ):
                counts[stmt.name.lexeme] = counts.get(stmt.name.lexeme, 0) + 1
        elif isinstance(stmt, ast_stmt.If):
            pending.append(stmt.then_branch)
            if stmt.else_branch is not None:
                pending.append(stmt.else_branch)
        elif isinstance(stmt, ast_stmt.While):
            pending.append(stmt.body)
    return counts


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
    """Dataflow de inicialização para locais e globais, com escopos léxicos."""

    def __init__(self, report: Report, aliases: Aliases) -> None:
        self._report = report
        self._aliases = dict(aliases)
        # Cada declaração local recebe um id; sombrear cria outro id. Um global
        # reusa o id entre redeclarações (o runtime tem um único slot por nome).
        self._next_binding = 0
        # O escopo 0 é o módulo e nunca é descartado; os demais são blocos/corpos.
        self._scopes: list[dict[str, int]] = [{}]
        self._global_bindings: set[int] = set()
        self._remaining_unsafe: dict[str, int] = {}
        # Corpos e inicializadores de campo rodam depois do ponto de criação.
        self._deferred = 0

    def run(self, statements: list[Stmt]) -> None:
        self._remaining_unsafe = _uninitialized_typed_globals(statements, self._aliases)
        self._exec_list(statements, frozenset())

    # -- escopos e bindings ------------------------------------------------

    def _at_module(self) -> bool:
        return len(self._scopes) == 1

    def _declare(self, name: Token, state: State, *, assigned: bool) -> State:
        if self._at_module():
            binding = self._scopes[0].get(name.lexeme)
            if binding is None:
                binding = self._next_binding
                self._next_binding += 1
                self._global_bindings.add(binding)
            self._scopes[0][name.lexeme] = binding
            if not assigned:
                self._consume_unsafe(name.lexeme)
            # Redeclarar sem inicializador reseta o slot para nil (o runtime
            # compartilha o slot entre as declarações do mesmo nome).
            return state | {binding} if assigned else state - {binding}
        binding = self._next_binding
        self._next_binding += 1
        self._scopes[-1][name.lexeme] = binding
        return state | {binding} if assigned else state

    def _consume_unsafe(self, name: str) -> None:
        """Marca uma declaração sem inicializador como já visitada no fluxo."""
        remaining = self._remaining_unsafe.get(name)
        if remaining is None:
            return
        if remaining <= 1:
            del self._remaining_unsafe[name]
        else:
            self._remaining_unsafe[name] = remaining - 1

    def _binding(self, name: str) -> int | None:
        for scope in reversed(self._scopes):
            found = scope.get(name)
            if found is not None:
                return found
        return None

    def _read(self, name: Token, state: State) -> None:
        binding = self._binding(name.lexeme)
        if binding is None:
            return
        # Um corpo pode rodar antes de uma declaração sem inicializador que ainda
        # está por vir; nesse caso o global não é confiável dentro dele.
        if (
            binding in self._global_bindings
            and self._deferred > 0
            and name.lexeme in self._remaining_unsafe
        ):
            self._report(
                name,
                f"Variable '{name.lexeme}' is used before it is assigned.",
            )
            return
        if binding not in state:
            self._report(
                name,
                f"Variable '{name.lexeme}' is used before it is assigned.",
            )

    def _assign(self, name: Token, state: State) -> State:
        binding = self._binding(name.lexeme)
        if binding is None:
            return state
        return state | {binding}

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
            # `T?`/`Any` sem inicializador guarda nil, que o próprio tipo admite;
            # o alias é resolvido antes da decisão.
            nilable = stmt.type_annotation is not None and _is_nilable(
                stmt.type_annotation, self._aliases
            )
            return self._declare(
                stmt.name,
                state,
                assigned=stmt.initializer is not None or nilable,
            )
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
        if isinstance(stmt, ast_stmt.Interface):
            # Métodos default rodam depois do ponto de criação, como métodos de
            # classe: analisa o corpo com a captura atual. Assinaturas abstratas
            # não têm corpo.
            for method in stmt.methods:
                if not method.abstract:
                    self._analyze_callable(method.params, method.body, state)
            return state
        if isinstance(stmt, ast_stmt.Import | ast_stmt.TypeAlias | ast_stmt.ErrorStmt):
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
        state = self._declare(stmt.name, state, assigned=True)
        self._analyze_callable(stmt.params, stmt.body, state)
        return state

    def _stmt_class(self, stmt: ast_stmt.Class, state: State) -> State:
        if stmt.superclass is not None:
            self._read(stmt.superclass.name, state)
        state = self._declare(stmt.name, state, assigned=True)
        # Inicializadores de campo e corpos de método rodam depois, num ambiente
        # próprio: leem a captura do ponto de criação e não propagam atribuições.
        # O inicializador de campo roda na construção, então vale a regra
        # conservadora dos corpos para globais não confiáveis.
        self._deferred += 1
        try:
            for field_decl in stmt.fields:
                if field_decl.initializer is not None:
                    self._expr(field_decl.initializer, state)
        finally:
            self._deferred -= 1
        for method in stmt.methods:
            self._analyze_callable(method.params, method.body, state)
        return state

    def _analyze_callable(self, params: list[Param], body: list[Stmt], state: State) -> None:
        """Analisa um corpo com o estado de captura atual, isolado do chamador."""
        saved_scopes = self._scopes
        captured = [dict(scope) for scope in self._scopes]
        self._scopes = captured
        self._deferred += 1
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
            self._scopes = saved_scopes
            self._deferred -= 1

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


def check_definite_assignment(
    statements: list[Stmt], report: Report, aliases: Aliases | None = None
) -> None:
    """Reporta toda leitura local/global que não é dominada por uma atribuição."""
    DefiniteAssignment(report, aliases or {}).run(statements)
