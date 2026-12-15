# SPDX-License-Identifier: MIT OR Apache-2.0
"""Modos de checagem do checker (CHK-ARQ.2, #525; ADR-0142).

Cada contexto real do CLI/engine escolhe um modo; as políticas que antes viviam em
três booleanos soltos (`gradual`, `warn_missing`, `warn_only`) são propriedades
deste enum. A matriz completa está na emenda #525 do ADR-0142.
"""

from __future__ import annotations

from enum import Enum, auto


class MissingAnnotationPolicy(Enum):
    """O que fazer com `E3004` (anotação ausente) num modo."""

    ERROR = auto()
    WARNING = auto()
    SILENT = auto()


class LowerablePolicy(Enum):
    """O que fazer com diagnóstico `lowerable` (erro que o runtime levantaria)."""

    ERROR = auto()
    DEFERRED = auto()
    WARNING = auto()


class CheckMode(Enum):
    STRICT = auto()
    RUN = auto()
    CHECK_GRADUAL = auto()
    ADVISORY = auto()

    @property
    def any_consistent(self) -> bool:
        """`Any` é consistente com qualquer tipo (tipagem gradual)."""
        return self is not CheckMode.STRICT

    @property
    def missing_annotation(self) -> MissingAnnotationPolicy:
        if self is CheckMode.STRICT:
            return MissingAnnotationPolicy.ERROR
        if self is CheckMode.RUN:
            return MissingAnnotationPolicy.SILENT
        return MissingAnnotationPolicy.WARNING

    @property
    def blocking(self) -> bool:
        """Diagnósticos são erros; só o REPL advisory transforma tudo em warning."""
        return self is not CheckMode.ADVISORY

    @property
    def lowerable(self) -> LowerablePolicy:
        if self is CheckMode.RUN:
            return LowerablePolicy.DEFERRED
        if self is CheckMode.ADVISORY:
            return LowerablePolicy.WARNING
        return LowerablePolicy.ERROR

    @property
    def defer_lowerable(self) -> bool:
        """Padrão do modo; build/test podem ligar o adiamento no reporter à parte."""
        return self.lowerable is LowerablePolicy.DEFERRED
