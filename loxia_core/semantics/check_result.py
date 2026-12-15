# SPDX-License-Identifier: MIT OR Apache-2.0
"""Resultado puro do checker: artefatos + diagnósticos (CHK-ARQ.3, #526).

O `Checker` não conhece `ErrorReporter`: acumula pedidos de diagnóstico com span,
labels e `lowerable` já resolvidos. A política de severidade/silêncio do `CheckMode`
e o adiamento do reporter ficam na borda (`loxia/check_report.py`).
"""

from __future__ import annotations

from dataclasses import dataclass

from loxia_core.diagnostics.codes import CODE_PHASE, Code
from loxia_core.diagnostics.diagnostic import (
    Diagnostic,
    Fix,
    Label,
    Position,
    Severity,
    Span,
)
from loxia_core.frontend.tokens import Token
from loxia_core.semantics.check_artifacts import CheckArtifacts
from loxia_core.semantics.check_mode import CheckMode, MissingAnnotationPolicy


def token_span(token: Token, fallback_file: str) -> Span:
    """Span do token com o mesmo cálculo do `ErrorReporter` (inclusive multi-linha)."""
    start = Position(token.line, token.column, token.offset)
    column = start.column if start.column is not None else 1
    offset = start.offset if start.offset is not None else 0
    byte_length = len(token.lexeme.encode("utf-8"))
    if "\n" not in token.lexeme:
        end = Position(start.line, column + len(token.lexeme), offset + byte_length)
    else:
        last_line = token.lexeme.rsplit("\n", 1)[-1]
        end = Position(
            start.line + token.lexeme.count("\n"),
            len(last_line) + 1,
            offset + byte_length,
        )
    return Span(token.file or fallback_file, start, end)


@dataclass(frozen=True)
class CheckDiagnostic:
    """Diagnóstico cru do kernel; a borda decide severidade e adiamento."""

    code: Code
    message: str
    span: Span | None = None
    labels: tuple[Label, ...] = ()
    notes: tuple[str, ...] = ()
    help: str | None = None
    fixes: tuple[Fix, ...] = ()
    lowerable: bool = False

    def to_diagnostic(self, *, severity: Severity) -> Diagnostic:
        return Diagnostic(
            code=self.code,
            phase=CODE_PHASE[self.code],
            severity=severity,
            message=self.message,
            span=self.span,
            labels=self.labels,
            notes=self.notes,
            help=self.help,
            fixes=self.fixes,
        )


@dataclass(frozen=True)
class CheckResult:
    artifacts: CheckArtifacts
    diagnostics: tuple[CheckDiagnostic, ...]


@dataclass(frozen=True)
class CheckDiagnosticPolicy:
    """Política pura consultada pelos guardas internos do kernel.

    Emissão/severidade continuam na borda; o kernel só pergunta se um diagnóstico
    conta como erro (`had_error`) ou como entrada da contagem de erros
    (`error_count`). Reproduz o estado que o `ErrorReporter` tinha antes de #526.
    """

    mode: CheckMode = CheckMode.STRICT
    werror: bool = False
    defer_lowerable: bool = False

    def severity(self, diagnostic: CheckDiagnostic) -> Severity | None:
        if not self.mode.blocking:
            return Severity.WARNING
        if diagnostic.code is Code.MISSING_ANNOTATION:
            policy = self.mode.missing_annotation
            if policy is MissingAnnotationPolicy.WARNING:
                return Severity.WARNING
            if policy is MissingAnnotationPolicy.SILENT:
                return None
        return Severity.ERROR

    def counts_as_error(self, diagnostic: CheckDiagnostic) -> bool:
        severity = self.severity(diagnostic)
        if severity is Severity.WARNING:
            return self.werror
        return severity is Severity.ERROR

    def counts_for_error_count(self, diagnostic: CheckDiagnostic) -> bool:
        severity = self.severity(diagnostic)
        if severity is None:
            return False
        if severity is Severity.WARNING:
            return self.werror
        return not (diagnostic.lowerable and self.defer_lowerable)

    def is_fatal(self, diagnostic: CheckDiagnostic) -> bool:
        """Equivalente ao antigo `ErrorReporter.had_fatal_error` para um diagnóstico."""
        severity = self.severity(diagnostic)
        if severity is None:
            return False
        if severity is Severity.WARNING:
            return self.werror
        return not diagnostic.lowerable
