# SPDX-License-Identifier: MIT OR Apache-2.0
"""Contrato do resultado puro do checker (CHK-ARQ.3, #526)."""

from __future__ import annotations

from loxia.check_report import report_check_result
from loxia_core.diagnostics.codes import Code
from loxia_core.diagnostics.diagnostic import Position, Severity, Span
from loxia_core.diagnostics.error_reporter import ErrorReporter
from loxia_core.execution.interpreter import Interpreter
from loxia_core.frontend.parser import Parser
from loxia_core.frontend.scanner import Scanner
from loxia_core.semantics.check_artifacts import CheckArtifacts
from loxia_core.semantics.check_mode import CheckMode
from loxia_core.semantics.check_result import (
    CheckDiagnostic,
    CheckDiagnosticPolicy,
    CheckResult,
)
from loxia_core.semantics.checker import Checker
from loxia_core.semantics.resolver import Resolver


def _result(
    source: str,
    *,
    mode: CheckMode = CheckMode.STRICT,
    policy: CheckDiagnosticPolicy | None = None,
) -> CheckResult:
    reporter = ErrorReporter()
    reporter.file = "case.lx"
    statements = Parser(Scanner(source, reporter).scan_tokens(), reporter=reporter).parse()
    assert statements is not None
    assert not reporter.had_error
    resolver = Resolver(Interpreter(reporter), reporter)
    resolver.resolve(statements)
    assert not reporter.had_error
    checker = Checker(
        mode=mode,
        diagnostic_policy=policy,
        source_file="case.lx",
        scope_environment=resolver.scope_environment,
    )
    return checker.check(statements)


def test_check_returns_artifacts_and_raw_diagnostics_without_reporter() -> None:
    result = _result("print(1 + true)\n")

    assert isinstance(result, CheckResult)
    assert isinstance(result.artifacts, CheckArtifacts)
    assert result.artifacts.globals_scope
    assert len(result.diagnostics) == 1
    diagnostic = result.diagnostics[0]
    assert diagnostic.code is Code.INVALID_OPERANDS
    assert diagnostic.lowerable is True
    assert diagnostic.span is not None
    assert diagnostic.span.file == "case.lx"


def test_raw_result_still_contains_silenced_missing_annotation() -> None:
    result = _result("fn f(x) { return x }\nprint(f(1))\n", mode=CheckMode.RUN)

    assert any(item.code is Code.MISSING_ANNOTATION for item in result.diagnostics)
    reporter = ErrorReporter()
    report_check_result(result, reporter=reporter, mode=CheckMode.RUN)
    assert not reporter.batch().diagnostics
    assert not reporter.had_error


def test_adapter_applies_mode_warning_and_werror_in_order() -> None:
    result = _result("fn f(x) { return x }\nprint(f(1))\n")
    reporter = ErrorReporter(werror=True)
    report_check_result(result, reporter=reporter, mode=CheckMode.CHECK_GRADUAL)

    diagnostics = reporter.batch().diagnostics
    assert diagnostics
    assert all(item.code is Code.MISSING_ANNOTATION for item in diagnostics)
    assert all(item.severity is Severity.ERROR for item in diagnostics)
    assert reporter.had_fatal_error


def test_policy_guards_match_reporter_state_rules() -> None:
    result = _result("print(1 + true)\n")
    (lowerable,) = result.diagnostics

    strict = CheckDiagnosticPolicy(mode=CheckMode.STRICT)
    assert strict.counts_as_error(lowerable)
    assert strict.counts_for_error_count(lowerable)
    assert not strict.is_fatal(lowerable)

    deferred = CheckDiagnosticPolicy(mode=CheckMode.STRICT, defer_lowerable=True)
    assert deferred.counts_as_error(lowerable)
    assert not deferred.counts_for_error_count(lowerable)

    missing = _result("fn f(x) { return x }\nprint(f(1))\n")
    annotation = next(item for item in missing.diagnostics if item.code is Code.MISSING_ANNOTATION)
    gradual = CheckDiagnosticPolicy(mode=CheckMode.CHECK_GRADUAL)
    assert not gradual.counts_as_error(annotation)
    assert not gradual.counts_for_error_count(annotation)
    warning_as_error = CheckDiagnosticPolicy(mode=CheckMode.CHECK_GRADUAL, werror=True)
    assert warning_as_error.counts_as_error(annotation)
    assert warning_as_error.counts_for_error_count(annotation)
    assert warning_as_error.is_fatal(annotation)


def test_adapter_preserves_order_dedupe_sort_and_max_errors() -> None:
    result = _result("print(1)\n")
    span_a = Span("x.lx", Position(1, 1, 0), Position(1, 2, 1))
    span_b = Span("x.lx", Position(2, 1, 2), Position(2, 2, 3))
    span_c = Span("x.lx", Position(3, 1, 4), Position(3, 2, 5))
    diagnostics = (
        CheckDiagnostic(Code.INVALID_OPERANDS, "first", span_b),
        CheckDiagnostic(Code.INVALID_OPERANDS, "duplicate-later", span_b),
        CheckDiagnostic(Code.INVALID_OPERANDS, "second", span_a),
        CheckDiagnostic(Code.INVALID_OPERANDS, "third", span_c),
    )
    reporter = ErrorReporter(max_errors=2)
    report_check_result(
        CheckResult(artifacts=result.artifacts, diagnostics=diagnostics),
        reporter=reporter,
        mode=CheckMode.STRICT,
    )

    batch = reporter.batch()
    assert [item.message for item in batch.diagnostics] == ["second", "first"]
    assert batch.suppressed == 1
