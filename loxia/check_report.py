# SPDX-License-Identifier: MIT OR Apache-2.0
"""Borda entre o resultado puro do checker e o `ErrorReporter` (CHK-ARQ.3, #526).

O `Checker` devolve `CheckResult`; aqui a política do `CheckMode`, o `-Werror` e o
adiamento de `lowerable` do reporter são aplicados na ordem original.
"""

from __future__ import annotations

from loxia_core.diagnostics.diagnostic import Severity
from loxia_core.diagnostics.error_reporter import ErrorReporter
from loxia_core.semantics.check_mode import CheckMode
from loxia_core.semantics.check_result import CheckDiagnosticPolicy, CheckResult


def check_policy(reporter: ErrorReporter, mode: CheckMode) -> CheckDiagnosticPolicy:
    """Política pura dos guardas internos, espelhando o reporter desta execução."""
    return CheckDiagnosticPolicy(
        mode=mode,
        werror=reporter.werror,
        defer_lowerable=reporter.defer_lowerable,
    )


def report_check_result(
    result: CheckResult,
    *,
    reporter: ErrorReporter,
    mode: CheckMode,
) -> None:
    """Aplica a política do modo e registra os diagnósticos crus no reporter."""
    policy = check_policy(reporter, mode)
    for diagnostic in result.diagnostics:
        severity = policy.severity(diagnostic)
        if severity is None:
            continue
        ready = diagnostic.to_diagnostic(severity=severity)
        if severity is Severity.WARNING:
            reporter.warning_diagnostic(ready)
        else:
            reporter.error_diagnostic(ready, lowerable=diagnostic.lowerable)
