# SPDX-License-Identifier: MIT OR Apache-2.0
"""Matriz de modos do checker (CHK-ARQ.2, #525; ADR-0142)."""

from __future__ import annotations

import inspect

import pytest

from loxia.check_report import check_policy, report_check_result
from loxia_core.diagnostics.codes import Code
from loxia_core.diagnostics.diagnostic import Severity
from loxia_core.diagnostics.error_reporter import ErrorReporter
from loxia_core.execution.interpreter import Interpreter
from loxia_core.frontend.parser import Parser
from loxia_core.frontend.scanner import Scanner
from loxia_core.semantics.check_mode import (
    CheckMode,
    LowerablePolicy,
    MissingAnnotationPolicy,
)
from loxia_core.semantics.checker import Checker
from loxia_core.semantics.resolver import Resolver

UNANNOTATED = "fn f(x) { return x }\nprint(f(1))\n"
ANY_TO_CONCRETE = "fn f(x: Int) -> Int { return x }\nfn g(y) { return y }\nprint(f(g(1)))\n"
UNBOUND_GENERIC = "fn empty[T]() -> List[T] { return [] }\nval xs = empty()\nprint(len(xs))\n"
TYPE_ERROR = 'fn f(x: Int) -> Int { return x }\nprint(f("a"))\n'
LOWERABLE = "print(1 + true)\n"


def _check(source: str, mode: CheckMode, *, defer_lowerable: bool = False) -> ErrorReporter:
    reporter = ErrorReporter(max_errors=0)
    reporter.defer_lowerable = defer_lowerable
    statements = Parser(Scanner(source, reporter).scan_tokens(), reporter=reporter).parse()
    assert statements is not None
    assert not reporter.had_error
    resolver = Resolver(Interpreter(reporter), reporter)
    resolver.resolve(statements)
    assert not reporter.had_error
    checker = Checker(
        mode=mode,
        diagnostic_policy=check_policy(reporter, mode),
        scope_environment=resolver.scope_environment,
    )
    report_check_result(checker.check(statements), reporter=reporter, mode=mode)
    return reporter


EXPECTED_MATRIX = {
    CheckMode.STRICT: (
        False,
        MissingAnnotationPolicy.ERROR,
        True,
        LowerablePolicy.ERROR,
        False,
    ),
    CheckMode.RUN: (
        True,
        MissingAnnotationPolicy.SILENT,
        True,
        LowerablePolicy.DEFERRED,
        True,
    ),
    CheckMode.CHECK_GRADUAL: (
        True,
        MissingAnnotationPolicy.WARNING,
        True,
        LowerablePolicy.ERROR,
        False,
    ),
    CheckMode.ADVISORY: (
        True,
        MissingAnnotationPolicy.WARNING,
        False,
        LowerablePolicy.WARNING,
        False,
    ),
}


@pytest.mark.parametrize(("mode", "expected"), list(EXPECTED_MATRIX.items()))
def test_check_mode_matrix(mode: CheckMode, expected: tuple[object, ...]) -> None:
    assert (
        mode.any_consistent,
        mode.missing_annotation,
        mode.blocking,
        mode.lowerable,
        mode.defer_lowerable,
    ) == expected


def test_checker_constructor_has_no_mode_booleans() -> None:
    parameters = inspect.signature(Checker.__init__).parameters
    assert parameters["mode"].default is CheckMode.STRICT
    assert "reporter" not in parameters
    for removed in ("gradual", "warn_missing", "warn_only"):
        assert removed not in parameters


@pytest.mark.parametrize(
    ("mode", "severity"),
    [
        (CheckMode.STRICT, Severity.ERROR),
        (CheckMode.RUN, None),
        (CheckMode.CHECK_GRADUAL, Severity.WARNING),
        (CheckMode.ADVISORY, Severity.WARNING),
    ],
)
def test_missing_annotation_policy_across_modes(mode: CheckMode, severity: Severity | None) -> None:
    reporter = _check(UNANNOTATED, mode)
    diagnostics = reporter.batch().diagnostics
    missing = [item for item in diagnostics if item.code is Code.MISSING_ANNOTATION]
    if severity is None:
        assert not diagnostics
    else:
        assert missing
        assert all(item.severity is severity for item in missing)
    assert reporter.had_error is (severity is Severity.ERROR)


@pytest.mark.parametrize(
    ("mode", "rejected"),
    [
        (CheckMode.STRICT, True),
        (CheckMode.RUN, False),
        (CheckMode.CHECK_GRADUAL, False),
        (CheckMode.ADVISORY, False),
    ],
)
def test_any_consistency_policy_across_modes(mode: CheckMode, rejected: bool) -> None:
    reporter = _check(ANY_TO_CONCRETE, mode)
    assert reporter.had_error is rejected


@pytest.mark.parametrize(
    ("mode", "rejected"),
    [
        (CheckMode.STRICT, True),
        (CheckMode.RUN, False),
        (CheckMode.CHECK_GRADUAL, False),
        (CheckMode.ADVISORY, False),
    ],
)
def test_unbound_generic_policy_across_modes(mode: CheckMode, rejected: bool) -> None:
    reporter = _check(UNBOUND_GENERIC, mode)
    assert reporter.had_error is rejected


@pytest.mark.parametrize(
    ("mode", "warning_only"),
    [
        (CheckMode.STRICT, False),
        (CheckMode.RUN, False),
        (CheckMode.CHECK_GRADUAL, False),
        (CheckMode.ADVISORY, True),
    ],
)
def test_blocking_policy_across_modes(mode: CheckMode, warning_only: bool) -> None:
    reporter = _check(TYPE_ERROR, mode)
    diagnostics = reporter.batch().diagnostics
    assert reporter.had_error is not warning_only
    assert diagnostics
    if warning_only:
        assert all(item.severity is Severity.WARNING for item in diagnostics)
    else:
        assert any(item.severity is Severity.ERROR for item in diagnostics)


@pytest.mark.parametrize(
    ("mode", "error"),
    [
        (CheckMode.STRICT, True),
        (CheckMode.RUN, True),
        (CheckMode.CHECK_GRADUAL, True),
        (CheckMode.ADVISORY, False),
    ],
)
def test_lowerable_policy_across_modes(mode: CheckMode, error: bool) -> None:
    reporter = _check(LOWERABLE, mode)
    diagnostics = reporter.batch().diagnostics
    assert reporter.had_error is error
    assert diagnostics
    if error:
        assert any(item.severity is Severity.ERROR for item in diagnostics)
    else:
        assert all(item.severity is Severity.WARNING for item in diagnostics)


def test_run_mode_defers_lowerable_when_reporter_flag_is_enabled() -> None:
    reporter = _check(LOWERABLE, CheckMode.RUN, defer_lowerable=True)
    assert reporter.had_error is True
    reporter.release_deferred()
    assert reporter.had_error is False
    assert reporter.batch().diagnostics == ()
