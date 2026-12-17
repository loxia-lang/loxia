# SPDX-License-Identifier: MIT OR Apache-2.0
"""Kernel state, check orchestration, artifacts and diagnostics."""

from __future__ import annotations

from dataclasses import replace

from loxia_core.diagnostics.codes import Code
from loxia_core.diagnostics.diagnostic import (
    Fix,
    Label,
    Span,
)
from loxia_core.frontend.destructuring import (
    pattern_names,
)
from loxia_core.frontend.expr import (
    As,
    Call,
    Expr,
    Get,
    Grouping,
    Index,
    Lambda,
    Variable,
)
from loxia_core.frontend.source_index import SourceIndex
from loxia_core.frontend.stmt import (
    Class,
    Destructure,
    EnumDecl,
    Function,
    Stmt,
    Var,
)
from loxia_core.frontend.tokens import Token
from loxia_core.frontend.ty import (
    ANY,
    ERROR,
    FLOAT,
    INT,
    CastViewTy,
    ClassObjectTy,
    ClassTy,
    EnumTy,
    FnTy,
    GenericFnTy,
    ListTy,
    MapTy,
    TupleTy,
    Ty,
    TyVar,
    UnionTy,
    display,
    ty_sort_key,
)
from loxia_core.semantics.check_artifacts import CheckArtifacts
from loxia_core.semantics.check_mode import CheckMode
from loxia_core.semantics.check_result import (
    CheckDiagnostic,
    CheckDiagnosticPolicy,
    CheckResult,
    token_span,
)
from loxia_core.semantics.checker.contract import CheckerContract
from loxia_core.semantics.checker.model import (
    DROP_REASON_TEXT,
    DroppedRefinement,
    GenericFnInstance,
    _HeapEffectFrame,
    _index_literal_text,
    _PatternSource,
    _ReturnProvenance,
)
from loxia_core.semantics.decl_table import (
    ClassInfo,
    DeclTable,
    EnumInfo,
    FunctionSignature,
    InterfaceInfo,
)
from loxia_core.semantics.definite_assignment import check_definite_assignment
from loxia_core.semantics.flow import (
    Invalidation,
    LoopContext,
    RefinementKey,
    RefinementState,
)
from loxia_core.semantics.invariants import type_vars
from loxia_core.semantics.scope_environment import ScopeEnvironment
from loxia_core.semantics.type_instrumentation import (
    TypeInstrumentation,
)
from loxia_core.semantics.type_ops import TypeOps


def _argument_count(count: int) -> str:
    return f"{count} argument" if count == 1 else f"{count} arguments"


def _fn_arity_text(ty: FnTy) -> str:
    """Faixa de aridade aceita por um `FnTy`, para o diagnóstico de incompatibilidade (#604)."""
    if ty.variadic:
        if ty.min_params == 0:
            return "accepts any number of arguments"
        return f"accepts at least {_argument_count(ty.min_params)}"
    if ty.min_params == len(ty.params):
        return f"requires {_argument_count(ty.min_params)}"
    if len(ty.params) == 1:
        return "accepts at most 1 argument"
    return f"accepts {ty.min_params} to {len(ty.params)} arguments"


def _nested_type_path(path: str, part: str) -> str:
    return f"{part} of the {path}" if path else part


def _fn_arity_note(expected: Ty, actual: Ty, path: str = "") -> str | None:
    """Explica a diferença de aridade/defaults, inclusive dentro de tipos compostos."""
    if isinstance(expected, FnTy) and isinstance(actual, FnTy):
        expected_text = _fn_arity_text(expected)
        actual_text = _fn_arity_text(actual)
        if expected_text != actual_text:
            subject = path or "type"
            return f"The expected {subject} {expected_text}; the found {subject} {actual_text}."
        for index, (expected_param, actual_param) in enumerate(
            zip(expected.params, actual.params, strict=False), start=1
        ):
            note = _fn_arity_note(
                expected_param,
                actual_param,
                _nested_type_path(path, f"parameter {index} type"),
            )
            if note is not None:
                return note
        return _fn_arity_note(
            expected.ret,
            actual.ret,
            _nested_type_path(path, "return type"),
        )
    if isinstance(expected, ListTy) and isinstance(actual, ListTy):
        return _fn_arity_note(
            expected.element,
            actual.element,
            _nested_type_path(path, "element type"),
        )
    if isinstance(expected, MapTy) and isinstance(actual, MapTy):
        note = _fn_arity_note(
            expected.key,
            actual.key,
            _nested_type_path(path, "key type"),
        )
        if note is not None:
            return note
        return _fn_arity_note(
            expected.value,
            actual.value,
            _nested_type_path(path, "value type"),
        )
    if isinstance(expected, TupleTy) and isinstance(actual, TupleTy):
        for index, (expected_item, actual_item) in enumerate(
            zip(expected.items, actual.items, strict=False), start=1
        ):
            note = _fn_arity_note(
                expected_item,
                actual_item,
                _nested_type_path(path, f"item {index} type"),
            )
            if note is not None:
                return note
        return None
    if isinstance(expected, UnionTy) and isinstance(actual, UnionTy):
        for index, (expected_member, actual_member) in enumerate(
            zip(expected.members, actual.members, strict=False), start=1
        ):
            note = _fn_arity_note(
                expected_member,
                actual_member,
                _nested_type_path(path, f"union member {index} type"),
            )
            if note is not None:
                return note
        return None
    if isinstance(expected, GenericFnTy) and isinstance(actual, GenericFnTy):
        return _fn_arity_note(
            expected.fn,
            actual.fn,
            _nested_type_path(path, "function signature"),
        )
    if isinstance(expected, ClassTy) and isinstance(actual, ClassTy):
        for index, (expected_arg, actual_arg) in enumerate(
            zip(expected.args, actual.args, strict=False), start=1
        ):
            note = _fn_arity_note(
                expected_arg,
                actual_arg,
                _nested_type_path(path, f"type argument {index}"),
            )
            if note is not None:
                return note
        return None
    if isinstance(expected, EnumTy) and isinstance(actual, EnumTy):
        for index, (expected_arg, actual_arg) in enumerate(
            zip(expected.args, actual.args, strict=False), start=1
        ):
            note = _fn_arity_note(
                expected_arg,
                actual_arg,
                _nested_type_path(path, f"type argument {index}"),
            )
            if note is not None:
                return note
        return None
    return None


class BaseMixin(CheckerContract):
    """Kernel state, check orchestration, artifacts and diagnostics."""

    def __init__(
        self,
        *,
        captured_mutables: set[Token] | None = None,
        captured_globals: set[str] | None = None,
        source_index: SourceIndex | None = None,
        mode: CheckMode = CheckMode.STRICT,
        diagnostic_policy: CheckDiagnosticPolicy | None = None,
        source_file: str = "<stdin>",
        decls: DeclTable | None = None,
        seed_globals: dict[str, Ty] | None = None,
        scope_environment: ScopeEnvironment | None = None,
        alias_targets: dict[str, Ty] | None = None,
        alias_resolved: dict[str, Ty] | None = None,
        entry_file: str | None = None,
        instrumentation: TypeInstrumentation | None = None,
    ) -> None:
        # CHK-HRD.3 (#518): instrumentação de debug, independente do veredito.
        self._instrumentation = instrumentation
        # Arquivo de entrada do `run`/`build`: só o `main` de topo dele é o entry
        # point (ADR-0148). `None` no REPL e em quem checa uma árvore solta.
        self._entry_file = entry_file
        self.entry: Function | None = None
        self._source_index = source_index
        self._predeclaring = False
        # Modo de checagem (ADR-0142, emenda #525): as políticas vivem no enum.
        self._mode = mode
        # Os guardas internos consultam esta política pura; a emissão/severidade
        # fica na borda (`loxia/check_report.py`).
        self._policy = diagnostic_policy or CheckDiagnosticPolicy(mode=mode)
        self._source_file = source_file
        self._diagnostics: list[CheckDiagnostic] = []
        self._diagnostic_keys: dict[tuple[Code, Span | None], int] = {}
        self._had_error = False
        self._error_count = 0
        # CHK-ARQ.6 (#529): the single lexical scope authority. The resolver fills the
        # expression bindings and declaration sites; the checker only records types here.
        self._scope_environment = (
            scope_environment if scope_environment is not None else ScopeEnvironment()
        )
        self._captured_mutables: set[Token] = set(captured_mutables or ())
        self._captured_globals: set[str] = set(captured_globals or ())
        self._narrowings: RefinementState = {}
        # Nós de expressão que produzem container mutável a partir de um `as` de `Any`.
        self._cast_view_nodes: set[Expr] = set()
        # Chamadas que devolvem container novo cujos elementos carregam view/alias.
        self._element_view_nodes: set[Expr] = set()
        # Resumo sintático conservador de efeitos de escrita em container (para não
        # invalidar views de cast em chamadas sabidamente puras, como `len`/`field`).
        self._write_effects: dict[Function, bool] = {}
        # Resumo de `escreve_heap` (#519) acumulado no passe do corpo e publicado em
        # `CheckArtifacts.write_effects`. `_write_effects` acima continua sendo o
        # resumo de containers que o #579 usa para views de cast.
        self._heap_effects: dict[Function | Lambda, bool] = {}
        self._heap_frames: list[_HeapEffectFrame] = []
        self._functions_by_name: dict[str, list[Function]] = {}
        self._class_inits: dict[str, Function] = {}
        self._methods_by_name: dict[str, list[Function]] = {}
        self._methods_by_class: dict[tuple[str, str], list[Function]] = {}
        self._enum_variants: set[str] = set()
        self._nested_functions: set[Function] = set()
        self._class_supers: dict[str, str | None] = {}
        self._class_implements: dict[str, tuple[str, ...]] = {}
        # Alias de containers: `val boxed: Any = xs` guarda xs no conjunto de `boxed`;
        # um cast de `boxed` marca xs como container aliado de uma view. Serve para
        # saber que passar `xs` a uma chamada escritora pode alcançar a view.
        self._alias_sets: dict[RefinementKey, set[RefinementKey]] = {}
        self._top_level_value_names: set[str] = set()
        self._view_aliases: set[RefinementKey] = set()
        self._cast_view_aliases: dict[Expr, set[RefinementKey]] = {}
        self._alias_carrier_nodes: set[Expr] = set()
        self._alias_carrier_keys: set[RefinementKey] = set()
        # Views de cast guardadas em campos são por declaração de campo (o objeto
        # pode escapar por cópia/construtor/método); o caminho local continua mais
        # preciso e tem precedência na leitura.
        self._field_view_states: dict[Token, CastViewTy] = {}
        self._return_provenance: dict[Function, _ReturnProvenance] = {}
        self._tuple_provenance: dict[RefinementKey, _PatternSource] = {}
        self._current_function: Function | None = None
        self._current_function_params: tuple[Token, ...] = ()
        # Proveniência dos refinos derrubados: só alimenta a mensagem (ADR-0141).
        self._dropped: dict[RefinementKey, DroppedRefinement] = {}
        self._loops: list[LoopContext] = []
        self._journals: list[list[Invalidation]] = []
        self._decls = decls if decls is not None else DeclTable()
        self._types = TypeOps(
            self._decls,
            any_consistent=mode.any_consistent,
            error=self._error,
            native_signature=self._native_signature,
        )
        self._current_class: ClassInfo | None = None
        self._current_interface: InterfaceInfo | None = None
        # #564/#574: globais de topo declarados por `val`/`var`/destructuring
        # (nome -> token). Corpos diferidos só leem os que já estão no escopo.
        self._module_globals: dict[str, Token] = {}
        self._current_return: Ty | None = None
        self._in_initializer = False
        # Corpo diferido corrente (função/método/lambda/default de interface) para
        # diagnosticar leitura de global declarado depois (#564/#574).
        self._deferred_body: tuple[str, str | None] | None = None
        self._signatures: dict[Function, FunctionSignature] = {}
        self.function_types: dict[Function | Lambda, FnTy] = {}
        self._predeclared_by_name: dict[str, FunctionSignature] = {}
        self._type_param_witnesses: dict[Function | Class | EnumDecl, tuple[TyVar, ...]] = {}
        self._type_param_scopes: list[dict[str, TyVar]] = []
        self._next_type_var_id = 0
        self._generic_context: list[tuple[str, tuple[TyVar, ...]]] = []
        # Proveniência da inferência genérica (CHK-P0.4): qual argumento (1-based)
        # ligou cada `TyVar`. Fora de uma inferência os dois são `None`; uma chamada
        # genérica aninhada salva e restaura o contexto externo. Só alimenta nota de
        # diagnóstico — não muda nenhum vínculo.
        self._generic_bindings: dict[TyVar, Ty] | None = None
        self._generic_origins: dict[TyVar, int] | None = None
        self._alias_targets: dict[str, Ty] = dict(alias_targets or {})
        self._alias_tokens: dict[str, Token] = {}
        self._alias_resolved: dict[str, Ty] = dict(alias_resolved or {})
        self._alias_resolving: set[str] = set()
        self._native_modules: dict[str, dict[str, Ty]] = {}
        self._except_depth = 0
        # Tipos inferidos por nó, consumidos pelo backend (ADR-0031, decisão 7).
        # `types` é o tipo de fluxo (com narrowing); `storage_types` é o tipo de
        # representação (declarado, sem narrowing) — ADR-0045.
        self.types: dict[Expr, Ty] = {}
        self.storage_types: dict[Expr, Ty] = {}
        self.generic_fn_instances: dict[Call, GenericFnInstance] = {}
        self.generic_classes: set[ClassTy] = set()
        self.generic_class_sites: dict[Call, ClassTy] = {}
        self._function_depth = 0
        self._return_collector: list[Ty] | None = None
        self._define_builtins()
        # Sessões (REPL) enxergam os nomes declarados em snippets anteriores.
        for name, ty in (seed_globals or {}).items():
            self._scope_environment.seed_global(name, ty)

    def concrete_class_types(self) -> tuple[ClassTy, ...]:
        """Todas as instanciações de classe concretas, em ordem estável de publicação."""
        result = {ty for ty in self.generic_classes if not self._contains_type_var(ty)}
        for ty in self.storage_types.values():
            if isinstance(ty, ClassTy) and ty.args and not self._contains_type_var(ty):
                result.add(ty)
        return tuple(sorted(result, key=ty_sort_key))

    @property
    def global_scope(self) -> dict[str, Ty]:
        return self._scope_environment.global_scope()

    def artifacts(self) -> CheckArtifacts:
        """Publica as tabelas do checker como um contrato único (#517)."""
        return CheckArtifacts(
            storage_types=self.storage_types,
            flow_types=self.types,
            generic_instances=self.generic_fn_instances,
            generic_classes=self.concrete_class_types(),
            generic_class_sites=self.generic_class_sites,
            type_aliases=self.type_aliases(),
            function_types=self.function_types,
            type_param_witnesses=dict(self._type_param_witnesses),
            write_effects=self._heap_effects,
            entry=self.entry,
            globals_scope=self.global_scope,
        )

    @property
    def alias_targets(self) -> dict[str, Ty]:
        return dict(self._alias_targets)

    @property
    def alias_resolved(self) -> dict[str, Ty]:
        return dict(self._alias_resolved)

    @property
    def _classes(self) -> dict[str, ClassInfo]:
        return self._decls.classes

    @property
    def _enums(self) -> dict[str, EnumInfo]:
        return self._decls.enums

    @property
    def _interfaces(self) -> dict[str, InterfaceInfo]:
        return self._decls.interfaces

    def check(self, statements: list[Stmt]) -> CheckResult:
        self._diagnostics = []
        self._diagnostic_keys = {}
        self._had_error = False
        self._error_count = 0
        self._module_globals = {}
        for statement in statements:
            if isinstance(statement, Var):
                self._module_globals[statement.name.lexeme] = statement.name
            elif isinstance(statement, Destructure):
                for token in pattern_names(statement.pattern):
                    self._module_globals[token.lexeme] = token
        self._predeclare_classes(statements)
        self._predeclare_interfaces(statements)
        self._predeclare_enums(statements)
        self._predeclare_aliases(statements)
        self._check_duplicate_declarations(statements)
        self._predeclare_functions(statements)
        self._compute_write_effects(statements)
        self._compute_return_provenance(statements)
        self._detect_entry(statements)
        for statement in statements:
            self._check_stmt(statement)

        self._check_overrides()

        # CHK-P0.2 (#512): leitura de local antes da atribuição. Roda depois do
        # type check e só com a árvore limpa — um programa que já tem erro de
        # tipo não precisa de um segundo diagnóstico em cascata. Em modo
        # advisory (REPL) `_error` já rebaixa para warning; nos demais é erro.
        if not self._had_error:
            check_definite_assignment(
                statements,
                lambda token, message: self._error(
                    token,
                    message,
                    code=Code.USE_BEFORE_ASSIGNMENT,
                ),
                self.type_aliases(),
            )
        return CheckResult(artifacts=self.artifacts(), diagnostics=tuple(self._diagnostics))

    def _error(
        self,
        token: Token,
        message: str,
        *,
        code: Code,
        lowerable: bool = False,
        notes: tuple[str, ...] = (),
        help: str | None = None,
        label_tokens: tuple[tuple[Token, str], ...] = (),
        fixes: tuple[Fix, ...] = (),
    ) -> None:
        """Acumula um diagnóstico cru; a política fica na borda (CHK-ARQ.3, #526).

        O sink deduplica por `(código, span primário)` (CHK-HRD.11, #536): a primeira
        ocorrência vence (mensagem, span, help, labels, fixes), mas as notas distintas de
        ocorrências posteriores são preservadas na primeira e `lowerable` só continua
        verdadeiro se todas as ocorrências forem rebaixáveis.
        """
        if self._predeclaring:
            # Assinaturas são pré-declaradas sem diagnóstico: a passagem real reporta.
            return
        diagnostic = CheckDiagnostic(
            code=code,
            message=message,
            span=token_span(token, self._source_file),
            labels=tuple(
                Label(token_span(label_token, self._source_file), text)
                for label_token, text in label_tokens
            ),
            notes=notes,
            help=help,
            fixes=fixes,
            lowerable=lowerable,
        )
        key = (diagnostic.code, diagnostic.span)
        previous_index = self._diagnostic_keys.get(key)
        if previous_index is not None:
            previous = self._diagnostics[previous_index]
            extra_notes = tuple(note for note in diagnostic.notes if note not in previous.notes)
            merged = replace(
                previous,
                notes=previous.notes + extra_notes,
                # Uma duplicata fatal não pode ser escondida atrás de uma ocorrência
                # rebaixável: o `run`/`build` adia o rebaixável, mas a restrição fatal
                # continua bloqueando.
                lowerable=previous.lowerable and diagnostic.lowerable,
            )
            if merged != previous:
                self._diagnostics[previous_index] = merged
                if self._policy.counts_for_error_count(
                    merged
                ) and not self._policy.counts_for_error_count(previous):
                    self._error_count += 1
            return
        self._diagnostic_keys[key] = len(self._diagnostics)
        self._diagnostics.append(diagnostic)
        if self._policy.counts_as_error(diagnostic):
            self._had_error = True
        if self._policy.counts_for_error_count(diagnostic):
            self._error_count += 1

    def _mismatch_message(self, expected: Ty, actual: Ty) -> str:
        if (
            isinstance(expected, ClassTy)
            and isinstance(actual, ClassObjectTy)
            and expected.name == actual.name
        ):
            return f"Expected an instance of {expected.name}, found the class {actual.name}."
        if isinstance(expected, FnTy) and isinstance(actual, ClassObjectTy):
            # ADR-0150: objeto de classe não é valor de função; não há coerção
            # implícita nem `Type[C]` para recuperar a forma chamável.
            return (
                f"Expected a function {display(expected)}, found the class {actual.name}. "
                f"Class objects aren't function values; drop the annotation or wrap the "
                f"construction in a function."
            )
        if isinstance(expected, ClassObjectTy) and actual == ANY:
            return f"Expected the class object {expected.name}, found `Any`."
        if expected == FLOAT and actual == INT:
            return "Expected Float, found Int. Write `2.0` or use `2 as Float`."
        if display(expected) == display(actual):
            # #604: `display(FnTy)` omite `min_params`; sem isto um alvo com defaults
            # e uma origem de aridade diferente viram "esperado X, encontrado X".
            note = _fn_arity_note(expected, actual)
            if note is not None:
                return f"Expected {display(expected)}, found {display(actual)}. {note}"

        return f"Expected {display(expected)}, found {display(actual)}."

    def _any_cast_help(self, expected: Ty, actual: Ty) -> str | None:
        if isinstance(expected, ClassObjectTy) and actual == ANY:
            # ADR-0044/0150: o rebinding só aceita um objeto de classe convertido
            # explicitamente; não existe `as` para recuperar classe de um `Any`
            # arbitrário (#247).
            return (
                "A class slot can only be rebound from a class object cast to `Any` "
                "(`Base = OtherBase as Any`)."
            )
        if actual == ANY and expected != ANY and expected != ERROR:
            return "Use an explicit `as` cast to narrow `Any` before using it here."
        return None

    def _assignable_value(self, expected: Ty, actual: Ty, expr: Expr) -> bool:
        """`assignable` com a exceção de rebinding de classe (ADR-0044/0150).

        Um slot de objeto de classe aceita `Any` apenas quando o valor é um objeto de
        classe convertido explicitamente (`Base = OtherBase as Any`, ADR-0044). Um
        `Any` arbitrário faria o binário guardar num slot `CLASS` um payload que não é
        descritor — o tree-walk guardava o valor e os motores divergiam (#247).
        """
        if (
            isinstance(expected, ClassObjectTy)
            and actual == ANY
            and not self._is_class_object_cast(expr)
        ):
            return False
        return self._assignable(expected, actual)

    def _is_class_object_cast(self, expr: Expr) -> bool:
        """`X as Any` com `X` de tipo objeto de classe (o escape do ADR-0044)."""
        while isinstance(expr, Grouping):
            expr = expr.expression
        if not isinstance(expr, As) or self.types.get(expr) != ANY:
            return False
        left = self.types.get(expr.left)
        return isinstance(left, ClassObjectTy) or (
            isinstance(left, UnionTy)
            and all(isinstance(member, ClassObjectTy) for member in left.members)
        )

    def _provenance_notes(self, expression: Expr, token: Token) -> tuple[str, ...]:
        """Nota de proveniência do valor, se a expressão tem nome/caminho.

        O diagnóstico costuma apontar o *destino* (nome da variável, parêntese da
        chamada); a nota aponta de onde o valor veio (ADR-0099). Literais e
        expressões compostas ficam de fora: para eles a nota só repetiria o caret.
        """
        if self._source_index is None:
            return ()
        if not self._is_named_value(expression):
            return ()
        span = self._source_index.span_of(expression)
        if span is None:
            return ()
        if (token.offset or 0) == span.start:
            return ()
        text = self._source_index.text_of(span)
        line = self._source_index.line_of(span)
        if text is None or line is None:
            return ()
        snippet = " ".join(text.split())
        if not snippet:
            return ()
        if len(snippet) > 80:
            snippet = snippet[:77] + "..."
        return (f"the value comes from `{snippet}` (line {line})",)

    def _is_named_value(self, expression: Expr) -> bool:
        if isinstance(expression, Grouping):
            return self._is_named_value(expression.expression)
        return isinstance(expression, (Variable, Get, Index, Call))

    def _narrowing_notes(self, expression: Expr) -> tuple[str, ...]:
        """Explica por que o refino de um caminho não vale mais neste uso (ADR-0141).

        Quando o usuário estreita um caminho e um uso posterior volta ao tipo declarado,
        `E3025`/`E3007` sozinho não conta o que aconteceu. A nota nomeia a chamada/escrita
        que derrubou o refino, o tipo que ele tinha e a saída barata (`is`/`as` ou ligar o
        valor a um local).
        """
        key = self._refinement_path(expression)
        if key is None:
            return ()
        dropped = self._dropped.get(key)
        if dropped is None:
            return ()
        path = self._path_text(key)
        ty = display(dropped.ty)
        reason = DROP_REASON_TEXT.get(dropped.reason, DROP_REASON_TEXT["call"])
        where = f" on line {dropped.token.line}" if dropped.token is not None else ""
        if key[2]:
            fix = f"re-narrow with `is`/`as` or bind it to a local: `val v = {path} as {ty}`"
        else:
            fix = "re-check it (`is`/`!= nil`) or copy it to a local inside the guard"
        return (
            f"the refinement of `{path}` (was `{ty}`) was dropped by the {reason}{where}; {fix}",
        )

    def _path_text(self, key: RefinementKey) -> str:
        """Caminho legível da chave de refinamento (`h.x`, `xs[0]`, `m["k"]`)."""
        text = key[1]
        for kind, value in key[2]:
            if kind == "field":
                text += f".{value}"
            else:
                text += f"[{_index_literal_text(value)}]"
        return text

    def _argument_notes(self, call: Call | None, index: int, token: Token) -> tuple[str, ...]:
        if call is None or not 1 <= index <= len(call.arguments):
            return ()
        argument = call.arguments[index - 1]
        return self._provenance_notes(argument, token) + self._narrowing_notes(argument)

    def _argument_error(
        self,
        token: Token,
        index: int,
        expected: Ty,
        actual: Ty,
        *,
        call: Call | None = None,
        notes: tuple[str, ...] = (),
    ) -> None:
        """Um único ponto para argumento de tipo errado (código e proveniência)."""
        self._error(
            token,
            f"Argument {index}: {self._mismatch_message(expected, actual)}",
            code=Code.TYPE_MISMATCH,
            notes=self._argument_notes(call, index, token) + notes,
            help=self._any_cast_help(expected, actual),
        )

    def _record_origins(self, bindings: dict[TyVar, Ty], before: set[TyVar], index: int) -> None:
        """Marca como originário do argumento `index` cada `TyVar` ligado agora.

        `before` é o conjunto de vínculos no início da checagem do argumento; o que
        apareceu desde então nasceu dele. Vínculos de contexto (retorno esperado) já
        existiam e por isso nunca ganham origem de argumento.
        """
        if self._generic_bindings is not bindings or self._generic_origins is None:
            return
        for variable in bindings:
            if variable not in before and variable not in self._generic_origins:
                self._generic_origins[variable] = index

    def _origin_notes(self, template: Ty | None) -> tuple[str, ...]:
        """Explica de qual argumento veio o vínculo de um `TyVar` do template.

        `template` é o parâmetro **não substituído** (ex.: `T` mesmo quando o
        argumento é checado contra `Int`). Variáveis ligadas pelo contexto esperado
        não têm origem de argumento e ficam de fora — a nota apontaria o lugar errado.
        """
        if template is None or self._generic_bindings is None or self._generic_origins is None:
            return ()
        notes: list[str] = []
        seen: set[TyVar] = set()
        for variable in type_vars(template):
            if variable in seen:
                continue
            seen.add(variable)
            origin = self._generic_origins.get(variable)
            bound = self._generic_bindings.get(variable)
            if origin is None or bound is None:
                continue
            notes.append(
                f"Type parameter '{variable.name}' was inferred as {display(bound)} "
                f"from argument {origin}."
            )
        return tuple(notes)
