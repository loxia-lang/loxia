# SPDX-License-Identifier: MIT OR Apache-2.0
"""CHK-HRD.3 (#518): instrumentação transiente de tipos e ratchet do corpus.

A instrumentação liga por `LOX_TYPE_INSTRUMENT=1` (nunca flag pública) e observa os
pontos em que o checker aplica `assignable`/`_check`. A varredura roda os programas
aceitos do corpus no tree-walk in-process e compara as falhas observadas com
`checker_type_instrumentation_allow.toml` (monotônico: falha não listada e entrada
obsoleta quebram o teste).
"""

from __future__ import annotations

import contextlib
import io
import os
import tomllib
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import pytest

from loxia.engine import Loxia
from loxia_core.frontend.expr import Literal
from loxia_core.frontend.token_type import TokenType
from loxia_core.frontend.tokens import Token
from loxia_core.frontend.ty import (
    ANY,
    ERROR,
    INT,
    NEVER,
    STRING,
    ClassObjectTy,
    ClassTy,
    EnumObjectTy,
    EnumTy,
    FnTy,
    GenericFnTy,
    InterfaceTy,
    ListTy,
    MapTy,
    NativeFnTy,
    NativeModuleTy,
    TupleTy,
    TyVar,
    literal_set,
    union,
)
from loxia_core.semantics.type_instrumentation import (
    ENV_VAR,
    PROBE_SITES,
    SITE_BINDING,
    SITE_CAST,
    SITE_VIEW,
    TypeFailure,
    TypeInstrumentation,
    is_probeable,
)
from tests.runner import CASES_DIR, ROOT, parse_expectations, requirements

ALLOW_PATH = Path(__file__).with_name("checker_type_instrumentation_allow.toml")
CORPUS_ROOTS = (CASES_DIR, ROOT / "std", ROOT / "examples")
ALLOW_KEYS = frozenset({"case", "line", "column", "site", "expected", "actual", "issue", "reason"})


@contextmanager
def instrumentation_env(enabled: bool = True) -> Iterator[None]:
    """Isola/restaura `LOX_TYPE_INSTRUMENT` (o teste não vaza a env var)."""
    previous = os.environ.get(ENV_VAR)
    if enabled:
        os.environ[ENV_VAR] = "1"
    else:
        os.environ.pop(ENV_VAR, None)
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop(ENV_VAR, None)
        else:
            os.environ[ENV_VAR] = previous


@dataclass(frozen=True)
class Outcome:
    lox: Loxia
    stdout: str
    stderr: str
    exit_code: int

    def diagnostics(self) -> tuple[tuple[str, str], ...]:
        return tuple(
            (item.code.name, item.message) for item in self.lox.reporter.batch().diagnostics
        )


def _run(key: str, source: str, module_root: Path) -> Outcome:
    lox = Loxia(max_errors=0)
    lox.use_file(key, module_root=module_root)
    stdout = io.StringIO()
    stderr = io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        try:
            lox.run(source)
            exit_code: object = lox.exit_code()
        except SystemExit as exit_:
            exit_code = exit_.code
    code = exit_code if isinstance(exit_code, int) else 0
    return Outcome(lox, stdout.getvalue(), stderr.getvalue(), code)


def _covered(outcome: Outcome) -> bool:
    instrumentation = outcome.lox.type_instrumentation
    return instrumentation is not None and not outcome.lox.reporter.had_fatal_error


def _run_corpus_source(path: Path) -> tuple[bool, Outcome]:
    key = path.relative_to(ROOT).as_posix()
    source = path.read_text(encoding="utf-8")
    outcome = _run(key, source, path.resolve().parent)
    return _covered(outcome), outcome


@dataclass(frozen=True)
class AllowEntry:
    case: str
    line: int
    column: int
    site: str
    expected: str
    actual: str
    issue: int
    reason: str

    def key(self) -> tuple[str, int, int, str, str, str]:
        return (self.case, self.line, self.column, self.site, self.expected, self.actual)


@dataclass(frozen=True)
class SweepDiff:
    offenders: tuple[tuple[str, int, int, str, str, str], ...]
    resolved: tuple[AllowEntry, ...]

    @property
    def ok(self) -> bool:
        return not self.offenders and not self.resolved


@dataclass(frozen=True)
class CorpusSweep:
    golden_covered: int
    std_covered: int
    examples_covered: int
    golden_requires: int
    golden_error_expected: int
    golden_unexecuted: int
    std_skipped: tuple[str, ...]
    examples_skipped: tuple[str, ...]
    failures: tuple[TypeFailure, ...]


def _entry_error(path: Path, index: int, message: str) -> ValueError:
    return ValueError(f"{path.name}: allow[{index}]: {message}")


def _text(entry: dict[str, object], key: str, *, path: Path, index: int) -> str:
    value = entry[key]
    if not isinstance(value, str):
        raise _entry_error(path, index, f"`{key}` must be a string")
    return value


def _positive_int(entry: dict[str, object], key: str, *, path: Path, index: int) -> int:
    value = entry[key]
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise _entry_error(path, index, f"`{key}` must be a positive integer")
    return value


def _case_key(value: object, *, path: Path, index: int) -> str:
    if not isinstance(value, str):
        raise _entry_error(path, index, "`case` must be a string")
    candidate = (ROOT / value).resolve()
    if Path(value).is_absolute() or ".." in Path(value).parts:
        raise _entry_error(path, index, f"case must be repo-relative: {value!r}")
    if not any(candidate.is_relative_to(root.resolve()) for root in CORPUS_ROOTS):
        raise _entry_error(path, index, f"case must live in the corpus: {value!r}")
    if not candidate.is_file():
        raise _entry_error(path, index, f"case does not exist: {value!r}")
    canonical = candidate.relative_to(ROOT.resolve()).as_posix()
    if canonical != value:
        raise _entry_error(path, index, f"case must be the canonical path: {canonical!r}")
    return value


def load_allow(path: Path = ALLOW_PATH) -> tuple[AllowEntry, ...]:
    """Lê e valida a allow-list; qualquer entrada malformada levanta `ValueError`."""
    with path.open("rb") as handle:
        data = tomllib.load(handle)
    unknown = set(data) - {"allow"}
    if unknown:
        raise ValueError(f"{path.name}: unknown top-level keys: {sorted(unknown)}")
    raw = data.get("allow")
    if not isinstance(raw, list):
        raise ValueError(f"{path.name}: `allow` must be an array of tables")

    entries: list[AllowEntry] = []
    seen: set[tuple[str, int, int, str, str, str]] = set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise _entry_error(path, index, "must be a table")
        keys = set(item)
        if missing := ALLOW_KEYS - keys:
            raise _entry_error(path, index, f"missing keys: {sorted(missing)}")
        if extra := keys - ALLOW_KEYS:
            raise _entry_error(path, index, f"unknown keys: {sorted(extra)}")

        case = _case_key(item["case"], path=path, index=index)
        line = _positive_int(item, "line", path=path, index=index)
        column = _positive_int(item, "column", path=path, index=index)
        site = _text(item, "site", path=path, index=index)
        if site not in PROBE_SITES:
            raise _entry_error(path, index, f"unknown probe site: {site!r}")
        expected = _text(item, "expected", path=path, index=index)
        actual = _text(item, "actual", path=path, index=index)
        issue = _positive_int(item, "issue", path=path, index=index)
        reason = _text(item, "reason", path=path, index=index)
        if not expected.strip():
            raise _entry_error(path, index, "`expected` must not be empty")
        if not actual.strip():
            raise _entry_error(path, index, "`actual` must not be empty")
        if not reason.strip():
            raise _entry_error(path, index, "`reason` must not be empty")

        entry = AllowEntry(case, line, column, site, expected, actual, issue, reason)
        if entry.key() in seen:
            raise _entry_error(path, index, f"duplicate entry for {case!r} at {line}:{column}")
        seen.add(entry.key())
        entries.append(entry)

    return tuple(entries)


def _failure_key(failure: TypeFailure) -> tuple[str, int, int, str, str, str]:
    return (
        failure.file,
        failure.line,
        failure.column,
        failure.site,
        failure.expected,
        failure.actual,
    )


def compare_sweep(allow: Iterable[AllowEntry], observed: Iterable[TypeFailure]) -> SweepDiff:
    """Compara o ratchet com as falhas observadas; obsoleta e nova falham."""
    entries = tuple(allow)
    allowed = {entry.key() for entry in entries}
    observed_keys = {_failure_key(failure) for failure in observed}
    return SweepDiff(
        offenders=tuple(sorted(observed_keys - allowed)),
        resolved=tuple(
            sorted(
                (entry for entry in entries if entry.key() not in observed_keys),
                key=lambda item: item.key(),
            )
        ),
    )


def collect_corpus_sweep() -> CorpusSweep:
    """Roda golden aceitos + std + examples no tree-walk com a instrumentação ligada."""
    failures: set[TypeFailure] = set()
    golden_covered = 0
    golden_requires = 0
    golden_error_expected = 0
    golden_unexecuted = 0
    std_covered = 0
    std_skipped: list[str] = []
    examples_covered = 0
    examples_skipped: list[str] = []

    with instrumentation_env(True):
        for path in sorted(CASES_DIR.rglob("*.lx")):
            source = path.read_text(encoding="utf-8")
            expectations = parse_expectations(source)
            if requirements(source):
                golden_requires += 1
                continue
            if expectations.error is not None or expectations.exit_code != 0:
                golden_error_expected += 1
                continue
            covered, outcome = _run_corpus_source(path)
            if not covered:
                golden_unexecuted += 1
                continue
            golden_covered += 1
            assert outcome.lox.type_instrumentation is not None
            failures.update(outcome.lox.type_instrumentation.failures)

        for path in sorted((ROOT / "std").glob("*.lx")):
            covered, outcome = _run_corpus_source(path)
            if not covered:
                std_skipped.append(path.relative_to(ROOT).as_posix())
                continue
            std_covered += 1
            assert outcome.lox.type_instrumentation is not None
            failures.update(outcome.lox.type_instrumentation.failures)

        for path in sorted((ROOT / "examples").rglob("*.lx")):
            covered, outcome = _run_corpus_source(path)
            if not covered:
                examples_skipped.append(path.relative_to(ROOT).as_posix())
                continue
            examples_covered += 1
            assert outcome.lox.type_instrumentation is not None
            failures.update(outcome.lox.type_instrumentation.failures)

    return CorpusSweep(
        golden_covered=golden_covered,
        std_covered=std_covered,
        examples_covered=examples_covered,
        golden_requires=golden_requires,
        golden_error_expected=golden_error_expected,
        golden_unexecuted=golden_unexecuted,
        std_skipped=tuple(std_skipped),
        examples_skipped=tuple(examples_skipped),
        failures=tuple(
            sorted(
                failures,
                key=lambda item: (
                    item.file,
                    item.line,
                    item.column,
                    item.site,
                    item.expected,
                    item.actual,
                ),
            )
        ),
    )


# --- (a) positivo: os cinco pontos de checagem detectam o valor dinâmico errado ---

POSITIVE_CASES: tuple[tuple[str, str, str, str], ...] = (
    (
        'val bad: Any = "s"\nval n: Int = bad\n',
        "binding",
        "Int",
        "String",
    ),
    (
        'val bad: Any = "s"\nvar n: Int = 0\nn = bad\n',
        "binding",
        "Int",
        "String",
    ),
    (
        'val bad: Any = "s"\nfn take(n: Int) -> Int { return 0 }\ntake(bad)\n',
        "argument",
        "Int",
        "String",
    ),
    (
        'val bad: Any = "s"\nfn give() -> Int { return bad }\nprint(give())\n',
        "return",
        "Int",
        "String",
    ),
    (
        "class Box {\n  var n: Int\n  init() { this.n = 0 }\n}\n"
        'val b = Box()\nval bad: Any = "s"\nb.n = bad\n',
        "field_write",
        "Int",
        "String",
    ),
    (
        'val xs: List[Int] = [1]\nval bad: Any = "s"\nxs[0] = bad\n',
        "index_write",
        "Int",
        "String",
    ),
)


@pytest.mark.parametrize(("source", "site", "expected", "actual"), POSITIVE_CASES)
def test_enabled_instrumentation_reports_each_check_point(
    source: str, site: str, expected: str, actual: str
) -> None:
    with instrumentation_env(True):
        outcome = _run("positive.lx", source, ROOT)

    instrumentation = outcome.lox.type_instrumentation
    assert instrumentation is not None
    failures = instrumentation.failures
    assert any(
        failure.file == "positive.lx"
        and failure.site == site
        and failure.expected == expected
        and failure.actual == actual
        for failure in failures
    ), instrumentation.report()
    assert any(
        f"positive.lx:{failure.line}:{failure.column}: {failure.site}: "
        f"expected {expected}, found {actual}" == failure.format()
        for failure in failures
    )


def test_map_index_write_probes_both_key_and_value() -> None:
    source = 'val m: Map[String, Int] = {"a": 1}\nval bad: Any = 2.0\nm[bad] = bad\n'
    with instrumentation_env(True):
        outcome = _run("map_index.lx", source, ROOT)

    instrumentation = outcome.lox.type_instrumentation
    assert instrumentation is not None
    at_index = [failure for failure in instrumentation.failures if failure.site == "index_write"]
    assert {failure.expected for failure in at_index} == {"String", "Int"}
    assert all(failure.actual == "Float" for failure in at_index)


# --- (b) negativo/off: nada muda em saída, diagnóstico ou exit code ---


def test_disabled_instrumentation_keeps_verdict_and_output() -> None:
    source = 'val bad: Any = "s"\nval n: Int = bad\nprint("ok")\n'

    with instrumentation_env(False):
        off = _run("off.lx", source, ROOT)
    assert off.lox.type_instrumentation is None

    with instrumentation_env(True):
        on = _run("off.lx", source, ROOT)
    instrumentation = on.lox.type_instrumentation
    assert instrumentation is not None
    assert instrumentation.failures

    assert on.stdout == off.stdout == "ok\n"
    assert on.stderr == off.stderr == ""
    assert on.exit_code == off.exit_code == 0
    assert on.diagnostics() == off.diagnostics() == ()
    assert off.lox.reporter.had_error is False


def test_disabled_instrumentation_keeps_a_nonzero_exit_code() -> None:
    source = 'val bad: Int = "s"\n'

    with instrumentation_env(False):
        off = _run("off_err.lx", source, ROOT)
    with instrumentation_env(True):
        on = _run("off_err.lx", source, ROOT)

    assert off.exit_code == on.exit_code == 65
    assert off.diagnostics() == on.diagnostics()
    assert on.lox.type_instrumentation is not None


def test_env_context_restores_previous_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_VAR, "0")
    with instrumentation_env(True):
        assert os.environ[ENV_VAR] == "1"
    assert os.environ[ENV_VAR] == "0"

    monkeypatch.delenv(ENV_VAR, raising=False)
    with instrumentation_env(False):
        assert ENV_VAR not in os.environ
    assert ENV_VAR not in os.environ


# --- (c) representações e limites ---


def test_probeable_types_skip_the_undecidable_ones() -> None:
    variable = TyVar("T", 1)
    assert not is_probeable(ANY)
    assert not is_probeable(NEVER)
    assert not is_probeable(ERROR)
    assert not is_probeable(variable)
    assert not is_probeable(ListTy(variable))
    assert not is_probeable(GenericFnTy("id", (variable,), FnTy((variable,), variable, 1)))
    assert not is_probeable(NativeFnTy("len"))
    assert not is_probeable(NativeModuleTy("math"))
    assert not is_probeable(EnumObjectTy("Cor"))
    assert is_probeable(INT)
    assert is_probeable(STRING)
    assert is_probeable(ListTy(STRING))
    assert is_probeable(MapTy(STRING, INT))
    assert is_probeable(TupleTy((INT, STRING)))
    assert is_probeable(union(INT, STRING))
    assert is_probeable(ClassTy("C"))
    assert is_probeable(ClassObjectTy("C"))
    assert is_probeable(InterfaceTy("I"))
    assert is_probeable(EnumTy("E"))
    assert is_probeable(FnTy((INT,), INT, 1))
    # LiteralSetTy é interno e é ampliado para o base antes de qualquer teste.
    assert is_probeable(literal_set(INT, (1,)))


def test_literal_domain_is_erased_before_the_probe() -> None:
    expr = Literal(1)
    token = Token(TokenType.NUMBER, "1", 1, 5, 1)
    instrumentation = TypeInstrumentation()
    instrumentation.record(expr, literal_set(INT, (1,)), SITE_BINDING, token, "case.lx")
    assert instrumentation.probe_count == 1
    instrumentation.observe(expr, 1)
    assert instrumentation.failures == ()
    instrumentation.observe(expr, "x")
    failures: tuple[TypeFailure, ...] = instrumentation.failures
    assert tuple(item.expected for item in failures) == ("Int",)


REPRESENTATION_FAILURES: tuple[tuple[str, str, str], ...] = (
    (
        'type MyInt = Int\nval bad: Any = "s"\nval n: MyInt = bad\n',
        "Int",
        "String",
    ),
    (
        "val bad: Any = 2.0\nval n: Int | String = bad\n",
        "Int | String",
        "Float",
    ),
    (
        "val bad: Any = [1, 2]\nval xs: List[String] = bad\n",
        "List[String]",
        "List",
    ),
    (
        'val bad: Any = {"a": "x"}\nval m: Map[String, Int] = bad\n',
        "Map[String, Int]",
        "Map",
    ),
    (
        "class A {}\nclass B {}\nval bad: Any = B()\nval a: A = bad\n",
        "A",
        "Instance B",
    ),
    (
        "interface I { fn m() -> Int }\n"
        "class C implements I { fn m() -> Int { return 1 } }\n"
        "val bad: Any = 1\nval i: I = bad\n",
        "I",
        "Int",
    ),
    (
        "fn f(x: String) -> Int { return 1 }\nval bad: Any = f\nval g: fn(Int) -> Int = bad\n",
        "fn(Int) -> Int",
        "Function",
    ),
)


@pytest.mark.parametrize(("source", "expected", "actual"), REPRESENTATION_FAILURES)
def test_representation_matrix_reports_the_expected_dynamic_type(
    source: str, expected: str, actual: str
) -> None:
    with instrumentation_env(True):
        outcome = _run("repr.lx", source, ROOT)

    instrumentation = outcome.lox.type_instrumentation
    assert instrumentation is not None
    assert any(
        failure.site == "binding" and failure.expected == expected and failure.actual == actual
        for failure in instrumentation.failures
    ), instrumentation.report()


ACCEPTED_REPRESENTATIONS: tuple[str, ...] = (
    "val bad: Any = nil\nval n: Int? = bad\n",
    "class Base {}\nclass Sub(Base) {}\nval b: Base = Sub()\n",
    "interface I { fn m() -> Int }\n"
    "class C implements I { fn m() -> Int { return 1 } }\n"
    "val i: I = C()\n",
    "fn f(x: Int) -> Int { return x }\nval g: fn(Int) -> Int = f\n",
    "val g: fn(Any) -> Int = len\n",
    "val a: Any = 1\nval b: Any = a\n",
    'fn id[T](x: T) -> T { return x }\nval s = id("a")\n',
)


@pytest.mark.parametrize("source", ACCEPTED_REPRESENTATIONS)
def test_supported_and_skipped_types_do_not_produce_false_alarms(source: str) -> None:
    with instrumentation_env(True):
        outcome = _run("accepted.lx", source, ROOT)

    instrumentation = outcome.lox.type_instrumentation
    assert instrumentation is not None
    assert instrumentation.failures == (), instrumentation.report()


def test_any_expected_type_is_not_recorded() -> None:
    with instrumentation_env(True):
        outcome = _run("any.lx", "val a: Any = 1\nval b: Any = a\n", ROOT)
    instrumentation = outcome.lox.type_instrumentation
    assert instrumentation is not None
    assert instrumentation.probe_count == 0
    assert instrumentation.failures == ()


def test_variadic_and_spread_arguments_are_probed() -> None:
    variadic = 'fn soma(...xs: Int) -> Int { return 0 }\nval bad: Any = "s"\nsoma(bad)\n'
    with instrumentation_env(True):
        outcome = _run("variadic.lx", variadic, ROOT)
    instrumentation = outcome.lox.type_instrumentation
    assert instrumentation is not None
    assert any(
        failure.site == "argument" and failure.expected == "Int" and failure.actual == "String"
        for failure in instrumentation.failures
    ), instrumentation.report()

    spread = 'fn soma(...xs: Int) -> Int { return 0 }\nval bad: Any = ["s"]\nsoma(...bad)\n'
    with instrumentation_env(True):
        outcome = _run("spread.lx", spread, ROOT)
    instrumentation = outcome.lox.type_instrumentation
    assert instrumentation is not None
    assert any(
        failure.site == "argument" and failure.expected == "List[Int]" and failure.actual == "List"
        for failure in instrumentation.failures
    ), instrumentation.report()


def test_generic_container_literals_register_argument_probes() -> None:
    list_case = "fn head[T](xs: List[T]) -> T { return xs[0] }\nprint(head([1]))\n"
    map_case = 'fn key[T](m: Map[String, T]) -> T { return m["k"] }\nprint(key({"k": 1}))\n'
    for source in (list_case, map_case):
        with instrumentation_env(True):
            outcome = _run("generic_arg.lx", source, ROOT)
        instrumentation = outcome.lox.type_instrumentation
        assert instrumentation is not None
        assert instrumentation.probe_count > 0
        assert instrumentation.failures == (), instrumentation.report()


def test_native_and_math_arguments_are_probed() -> None:
    with instrumentation_env(True):
        outcome = _run("native.lx", "val bad: Any = 123\nprint(chars(bad))\n", ROOT)
    instrumentation = outcome.lox.type_instrumentation
    assert instrumentation is not None
    assert any(
        failure.site == "argument" and failure.expected == "String" and failure.actual == "Int"
        for failure in instrumentation.failures
    ), instrumentation.report()

    with instrumentation_env(True):
        outcome = _run("math.lx", 'val bad: Any = "s"\nprint(math.abs(bad))\n', ROOT)
    instrumentation = outcome.lox.type_instrumentation
    assert instrumentation is not None
    assert any(
        failure.site == "argument"
        and failure.actual == "String"
        and "Int" in failure.expected
        and "Float" in failure.expected
        for failure in instrumentation.failures
    ), instrumentation.report()


def test_cast_and_view_sites_are_probed_without_false_alarms() -> None:
    source = 'val boxed: Any = ["a"]\nval view = boxed as List[String]\nprint(view[0])\n'
    with instrumentation_env(True):
        outcome = _run("cast_view.lx", source, ROOT)
    instrumentation = outcome.lox.type_instrumentation
    assert instrumentation is not None
    assert instrumentation.probe_count >= 2
    assert instrumentation.failures == (), instrumentation.report()

    field_source = (
        "class Box {\n"
        "  var items: List[String]\n"
        "  init() { this.items = [] }\n"
        "}\n"
        'val boxed: Any = ["a"]\n'
        "val box = Box()\n"
        "box.items = boxed as List[String]\n"
        "print(box.items[0])\n"
    )
    with instrumentation_env(True):
        field_outcome = _run("cast_field_view.lx", field_source, ROOT)
    field_instrumentation = field_outcome.lox.type_instrumentation
    assert field_instrumentation is not None
    assert field_instrumentation.probe_count >= 4
    assert field_instrumentation.failures == (), field_instrumentation.report()

    stale_source = (
        "val original: List[Any] = []\n"
        "val boxed: Any = original\n"
        "val view = boxed as List[String]\n"
        "original.push(1)\n"
        'print(view[0] + "!")\n'
    )
    with instrumentation_env(True):
        stale_outcome = _run("stale_view.lx", stale_source, ROOT)
    assert any(code == "ANY_ACCESS" for code, _message in stale_outcome.diagnostics())
    stale_instrumentation = stale_outcome.lox.type_instrumentation
    assert stale_instrumentation is not None
    assert stale_instrumentation.probe_count >= 1
    assert stale_instrumentation.failures == ()


def test_cast_and_view_site_shapes_report_wrong_dynamic_type() -> None:
    expr = Literal(1)
    token = Token(TokenType.NUMBER, "1", 1, 5, 1)
    for site in (SITE_CAST, SITE_VIEW):
        instrumentation = TypeInstrumentation()
        instrumentation.record(expr, INT, site, token, "case.lx")
        instrumentation.observe(expr, "not-an-int")
        failures = instrumentation.failures
        assert len(failures) == 1
        assert failures[0].site == site
        assert failures[0].expected == "Int"
        assert failures[0].actual == "String"


# --- (d) schema e monotonicidade do ratchet ---


def _entry(
    case: str = "tests/cases/assignment.lx",
    line: int = 1,
    column: int = 1,
    site: str = "binding",
    expected: str = "Int",
    actual: str = "String",
    issue: int = 518,
    reason: str = "test entry",
) -> AllowEntry:
    return AllowEntry(case, line, column, site, expected, actual, issue, reason)


def _failure(
    case: str = "tests/cases/assignment.lx",
    line: int = 1,
    column: int = 1,
    site: str = "binding",
    expected: str = "Int",
    actual: str = "String",
) -> TypeFailure:
    return TypeFailure(case, line, column, site, expected, actual)


def test_compare_sweep_accepts_an_exact_match() -> None:
    entry = _entry()
    diff = compare_sweep([entry], [_failure()])
    assert diff.ok
    assert diff.offenders == ()
    assert diff.resolved == ()


def test_compare_sweep_flags_a_stale_entry() -> None:
    entry = _entry()
    diff = compare_sweep([entry], [])
    assert not diff.ok
    assert diff.offenders == ()
    assert diff.resolved == (entry,)


def test_compare_sweep_flags_an_unlisted_failure() -> None:
    diff = compare_sweep([], [_failure()])
    assert not diff.ok
    assert diff.offenders == (("tests/cases/assignment.lx", 1, 1, "binding", "Int", "String"),)
    assert diff.resolved == ()


def test_compare_sweep_flags_a_changed_failure_at_the_same_site() -> None:
    entry = _entry()
    diff = compare_sweep([entry], [_failure(actual="Float")])
    assert not diff.ok
    assert len(diff.offenders) == 1
    assert diff.resolved == (entry,)


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (
            """
            [[allow]]
            case = "tests/cases/assignment.lx"
            line = 1
            column = 1
            site = "binding"
            expected = "Int"
            issue = 518
            reason = "tracked gap"
            """,
            "missing keys",
        ),
        (
            """
            [[allow]]
            case = "tests/cases/assignment.lx"
            line = 1
            column = 1
            site = "binding"
            expected = "Int"
            actual = "String"
            issue = 518
            reason = "   "
            """,
            "reason",
        ),
        (
            """
            [[allow]]
            case = "tests/cases/assignment.lx"
            line = 1
            column = 1
            site = "bogus"
            expected = "Int"
            actual = "String"
            issue = 518
            reason = "tracked gap"
            """,
            "unknown probe site",
        ),
        (
            """
            [[allow]]
            case = "tests/cases/assignment.lx"
            line = 1
            column = 1
            site = "binding"
            expected = ""
            actual = "String"
            issue = 518
            reason = "tracked gap"
            """,
            "expected",
        ),
        (
            """
            [[allow]]
            case = "tests/cases/assignment.lx"
            line = 1
            column = 1
            site = "binding"
            expected = "Int"
            actual = "String"
            issue = 0
            reason = "tracked gap"
            """,
            "positive integer",
        ),
        (
            """
            [[allow]]
            case = "tests/cases/assignment.lx"
            line = 1
            column = 1
            site = "binding"
            expected = "Int"
            actual = "String"
            issue = 518
            reason = "tracked gap"
            note = "extra"
            """,
            "unknown keys",
        ),
        (
            """
            [[allow]]
            case = "tests/cases/does_not_exist.lx"
            line = 1
            column = 1
            site = "binding"
            expected = "Int"
            actual = "String"
            issue = 518
            reason = "tracked gap"
            """,
            "does not exist",
        ),
        (
            """
            [[allow]]
            case = "../outside.lx"
            line = 1
            column = 1
            site = "binding"
            expected = "Int"
            actual = "String"
            issue = 518
            reason = "tracked gap"
            """,
            "repo-relative",
        ),
        (
            """
            [[allow]]
            case = "tests/cases/assignment.lx"
            line = 1
            column = 1
            site = "binding"
            expected = "Int"
            actual = "String"
            issue = 518
            reason = "first"
            [[allow]]
            case = "tests/cases/assignment.lx"
            line = 1
            column = 1
            site = "binding"
            expected = "Int"
            actual = "String"
            issue = 518
            reason = "duplicate"
            """,
            "duplicate",
        ),
    ],
)
def test_malformed_allow_entry_raises(tmp_path: Path, body: str, message: str) -> None:
    path = tmp_path / "allow.toml"
    path.write_text(body, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        load_allow(path)


def test_on_disk_allow_list_loads() -> None:
    entries = load_allow()
    assert all(entry.issue > 0 and entry.reason.strip() for entry in entries)


# --- (e) determinismo e a varredura do corpus ---


def test_two_instrumented_runs_are_identical() -> None:
    source = (
        'val bad: Any = "s"\n'
        "val n: Int = bad\n"
        "class Box {\n"
        "  var x: Int = 1\n"
        "}\n"
        "val b = Box()\n"
        "b.x = bad\n"
    )
    with instrumentation_env(True):
        first = _run("det.lx", source, ROOT)
        second = _run("det.lx", source, ROOT)
    one = first.lox.type_instrumentation
    two = second.lox.type_instrumentation
    assert one is not None and two is not None
    assert one.failures == two.failures
    assert one.report() == two.report()
    assert one.probe_count == two.probe_count


def test_corpus_sweep_matches_the_ratchet() -> None:
    sweep = collect_corpus_sweep()

    assert sweep.golden_covered >= 250, sweep.golden_covered
    assert sweep.std_covered >= 25, sweep.std_covered
    assert sweep.examples_covered >= 8, sweep.examples_covered
    assert sweep.golden_unexecuted == 0, sweep.golden_unexecuted

    diff = compare_sweep(load_allow(), sweep.failures)
    assert diff.offenders == (), diff.offenders
    assert diff.resolved == (), diff.resolved
