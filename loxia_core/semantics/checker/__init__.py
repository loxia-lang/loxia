# SPDX-License-Identifier: MIT OR Apache-2.0
"""Gradual static type checker, split by judgment/state modules (CHK-ARQ.4, #527)."""

from __future__ import annotations

from loxia_core.semantics.checker.base import BaseMixin
from loxia_core.semantics.checker.call import CallMixin
from loxia_core.semantics.checker.class_ import ClassMixin
from loxia_core.semantics.checker.enum_ import EnumMixin
from loxia_core.semantics.checker.expr import ExprMixin
from loxia_core.semantics.checker.flow_checks import FlowMixin
from loxia_core.semantics.checker.lambda_ import LambdaMixin
from loxia_core.semantics.checker.program import ProgramMixin
from loxia_core.semantics.checker.scopes import ScopesMixin
from loxia_core.semantics.checker.stmt import StmtMixin
from loxia_core.semantics.checker.types import TypesMixin
from loxia_core.semantics.checker.views import ViewsMixin


class Checker(
    ProgramMixin,
    StmtMixin,
    ExprMixin,
    CallMixin,
    ClassMixin,
    EnumMixin,
    LambdaMixin,
    ViewsMixin,
    FlowMixin,
    TypesMixin,
    ScopesMixin,
    BaseMixin,
):
    """Facade for the checker judgment mixins."""
