# SPDX-License-Identifier: MIT OR Apache-2.0
"""Single lexical-scope authority shared by the resolver and the checker (CHK-ARQ.6, #529).

The resolver owns the lexical scopes and records, for every locally resolved variable
expression, the declaration site it binds to. The checker only records the *type* of each
declaration site as it checks the declaration; lookups go straight from an expression to
its site, never through a name walk over a checker scope stack. When a bound declaration is
not typed yet (an initializer referring to the declaration being initialized), lookup
falls back along the resolver's lexical scope chain and the flat globals. Implicit
`this`/`super` bindings are recorded as lexical names for suggestions while their scope is
active. Global and builtin names are a single flat map in this environment (globals are not
lexically nested).

Type-parameter scopes (`TyVar`) are a separate type-level environment owned by the
checker (`_type_param_scopes`); they are not lexical variable bindings.
"""

from __future__ import annotations

from loxia_core.frontend.expr import Expr
from loxia_core.frontend.tokens import Token
from loxia_core.frontend.ty import Ty

GLOBAL_SCOPE = 0
"""Scope id of the flat global/predeclared/builtin table."""

ScopeKey = tuple[int, str]
"""Declaration-site key: unique lexical scope id + declared name."""


class ScopeEnvironment:
    """Lexical scopes and declaration sites shared by resolver and checker."""

    def __init__(self) -> None:
        # Lexical scope tree built by the resolver. Local scope ids are 1..N; they are
        # unique for the whole program, so a closed scope's keys never collide with a
        # later one (no cleanup is needed to keep declaration sites distinct).
        self._scope_depths: dict[int, int] = {GLOBAL_SCOPE: 0}
        self._scope_parents: dict[int, int] = {}
        self._scope_anchors: dict[object, int] = {}
        self._implicit_names: dict[int, set[str]] = {}
        self._next_scope = 1
        # Resolver data: expression -> declaration site, and declaration token -> site.
        self._bindings: dict[Expr, ScopeKey] = {}
        # Token equality is structural (same file/offset can be re-parsed into distinct
        # module trees), so declaration tokens are matched by identity: the resolver and
        # the checker see the same Token objects from the same AST.
        self._declaration_keys: dict[int, ScopeKey] = {}
        self._declaration_tokens: dict[ScopeKey, Token] = {}
        # Checker data: types per declaration site. Active lexical scopes are a stack
        # of resolver scope ids; the checker never keeps its own scope stack.
        self._active_scopes: list[int] = []
        self._local_types: dict[ScopeKey, Ty] = {}
        # Single flat global frame (builtins, predeclared, seeded and top-level names).
        self._globals: dict[str, Ty] = {}
        self._global_tokens: dict[str, Token] = {}

    # --- resolver side -------------------------------------------------

    def new_scope(self, parent: int, anchor: object | None = None) -> int:
        """Create a lexical scope under `parent`; `anchor` identifies it for the checker."""
        depth = self._scope_depths.get(parent)
        if depth is None:
            raise LookupError(f"unknown parent scope {parent!r}")
        if anchor is not None and anchor in self._scope_anchors:
            raise ValueError(f"scope anchor {anchor!r} was already resolved")
        scope_id = self._next_scope
        self._next_scope += 1
        self._scope_depths[scope_id] = depth + 1
        self._scope_parents[scope_id] = parent
        if anchor is not None:
            self._scope_anchors[anchor] = scope_id
        return scope_id

    def bind(self, expr: Expr, scope_id: int, name: str) -> None:
        """Record that `expr` resolved to the declaration `(scope_id, name)`."""
        self._bindings[expr] = (scope_id, name)

    def record_declaration(self, token: Token, scope_id: int, name: str) -> None:
        """Record a declaration site from the resolver's lexical walk."""
        key: ScopeKey = (scope_id, name)
        self._declaration_keys[id(token)] = key
        self._declaration_tokens[key] = token

    def record_scope_name(self, scope_id: int, name: str) -> None:
        """Record name visible in a lexical scope without a declaration token.

        Used for the resolver's implicit `this`/`super` bindings; they participate in
        suggestions exactly while their lexical scope is active.
        """
        if scope_id not in self._scope_depths:
            raise LookupError(f"unknown scope {scope_id!r}")
        self._implicit_names.setdefault(scope_id, set()).add(name)

    # --- checker side --------------------------------------------------

    def enter_scope(self, anchor: object) -> int:
        """Activate the resolver scope attached to `anchor`; returns its id."""
        scope_id = self._scope_anchors.get(anchor)
        if scope_id is None:
            raise LookupError(f"checker entered a scope without resolver data: {anchor!r}")
        self._active_scopes.append(scope_id)
        return scope_id

    def leave_scope(self) -> int:
        """Deactivate the innermost active scope (declaration sites keep their types)."""
        if not self._active_scopes:
            raise LookupError("checker left a scope that was never entered")
        return self._active_scopes.pop()

    def is_scope_active(self, scope_id: int) -> bool:
        """Whether a declaration-site scope is still lexically active (or a root)."""
        if scope_id == GLOBAL_SCOPE or scope_id < GLOBAL_SCOPE:
            return True
        return scope_id in self._active_scopes

    def in_local_scope(self) -> bool:
        return bool(self._active_scopes)

    def current_scope_depth(self) -> int:
        if not self._active_scopes:
            return 0
        return self._scope_depths[self._active_scopes[-1]]

    def key_depth(self, key: ScopeKey) -> int:
        depth = self._scope_depths.get(key[0])
        if depth is None:
            raise LookupError(f"unknown declaration scope {key[0]!r}")
        return depth

    def lookup_visible(self, scope_id: int, name: str) -> ScopeKey | None:
        """Nearest typed declaration visible from `scope_id` (or the flat global).

        This walks the resolver's lexical scope chain, never a checker-owned stack.
        It is the error-recovery fallback for expressions whose resolver declaration
        site has not been typed yet (for example an initializer referring to the
        declaration being initialized).
        """
        current: int | None = scope_id
        while current is not None and current != GLOBAL_SCOPE:
            key: ScopeKey = (current, name)
            if key in self._local_types:
                return key
            current = self._scope_parents.get(current)
        if name in self._globals:
            return (GLOBAL_SCOPE, name)
        return None

    def binding(self, expr: Expr) -> ScopeKey | None:
        """Declaration site the resolver bound `expr` to (None for globals/unresolved)."""
        return self._bindings.get(expr)

    def declaration_key(self, token: Token) -> ScopeKey | None:
        """Declaration site of a local declaration token, if the resolver declared it."""
        return self._declaration_keys.get(id(token))

    def declaration_token(self, key: ScopeKey) -> Token | None:
        """Token that declared `key`, used for capture invalidation and callee identity."""
        if key[0] == GLOBAL_SCOPE:
            return self._global_tokens.get(key[1])
        return self._declaration_tokens.get(key)

    # --- types ---------------------------------------------------------

    def set_local_type(self, key: ScopeKey, ty: Ty) -> None:
        self._local_types[key] = ty

    def local_type(self, key: ScopeKey) -> Ty | None:
        return self._local_types.get(key)

    def declared_type(self, key: ScopeKey) -> Ty | None:
        if key[0] == GLOBAL_SCOPE:
            return self._globals.get(key[1])
        return self._local_types.get(key)

    def define_global(self, name: str, ty: Ty, token: Token | None = None) -> None:
        self._globals[name] = ty
        if token is not None:
            self._global_tokens[name] = token

    def seed_global(self, name: str, ty: Ty) -> None:
        self._globals[name] = ty

    def set_global_default(self, name: str, ty: Ty) -> None:
        if name not in self._globals:
            self._globals[name] = ty

    def global_type(self, name: str) -> Ty | None:
        return self._globals.get(name)

    def has_global(self, name: str) -> bool:
        return name in self._globals

    def global_scope(self) -> dict[str, Ty]:
        return dict(self._globals)

    def active_local_names(self) -> set[str]:
        active: set[int] = set()
        for scope_id in self._active_scopes:
            current: int | None = scope_id
            while current is not None and current != GLOBAL_SCOPE:
                active.add(current)
                current = self._scope_parents.get(current)
        names = {key[1] for key in self._local_types if key[0] in active}
        for scope_id in active:
            names.update(self._implicit_names.get(scope_id, ()))
        return names
