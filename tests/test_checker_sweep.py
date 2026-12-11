# SPDX-License-Identifier: MIT OR Apache-2.0
"""Gate do ADR-0141: um `--check` limpo não pode esconder erro de tipo do interpretador.

Para cada caso golden que espera erro de runtime, se o `--check` está limpo, o
interpretador não pode levantar um dos erros de tipo (`R1000`/`R1001`/`R1005`/`R1006`),
exceto os casos dependentes de valor da allow-list de `checker_soundness_allow.toml`.
Casos com `# requires:` (capacidade externa) ficam fora: o desfecho deles depende do
host/toolchain, não do checker.

A allow-list é um ratchet monotônico (plano_checker.md §8 CHK-HRD.2): cada entrada tem
issue e motivo, e uma entrada que deixou de falhar quebra a varredura.
"""

from __future__ import annotations

import contextlib
import io
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

import pytest

from loxia.engine import Loxia
from loxia_core.diagnostics.codes import Code
from tests.runner import CASES_DIR, ROOT, parse_expectations, requirements

ALLOW_PATH = Path(__file__).with_name("checker_soundness_allow.toml")
ALLOW_KEYS = frozenset({"case", "code", "issue", "reason"})
TYPE_ERROR_CODES = frozenset(
    {Code.RUNTIME_ERROR, Code.RUNTIME_NOT_CALLABLE, Code.RUNTIME_ARITY, Code.RUNTIME_OPERANDS}
)
TYPE_ERROR_NAMES = ", ".join(sorted(code.name for code in TYPE_ERROR_CODES))


@dataclass(frozen=True)
class AllowEntry:
    """One tolerated soundness gap, with its tracking issue and reason."""

    case: str
    code: Code
    issue: int
    reason: str


@dataclass(frozen=True)
class SweepDiff:
    """Observed type errors versus the allow-list, both directions."""

    offenders: tuple[tuple[str, Code], ...]
    resolved: tuple[AllowEntry, ...]

    @property
    def ok(self) -> bool:
        return not self.offenders and not self.resolved


def _entry_error(path: Path, index: int, message: str) -> ValueError:
    return ValueError(f"{path.name}: allow[{index}]: {message}")


def _text(entry: Mapping[str, object], key: str, *, path: Path, index: int) -> str:
    value = entry[key]
    if not isinstance(value, str):
        raise _entry_error(path, index, f"`{key}` must be a string")
    return value


def load_allow(path: Path = ALLOW_PATH) -> tuple[AllowEntry, ...]:
    """Read and validate the allow-list; any malformed entry raises `ValueError`."""
    with path.open("rb") as handle:
        data = tomllib.load(handle)

    unknown = set(data) - {"allow"}
    if unknown:
        raise ValueError(f"{path.name}: unknown top-level keys: {sorted(unknown)}")
    raw = data.get("allow")
    if not isinstance(raw, list):
        raise ValueError(f"{path.name}: `allow` must be an array of tables")

    entries: list[AllowEntry] = []
    seen: set[tuple[str, Code]] = set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise _entry_error(path, index, "must be a table")
        keys = set(item)
        if missing := ALLOW_KEYS - keys:
            raise _entry_error(path, index, f"missing keys: {sorted(missing)}")
        if extra := keys - ALLOW_KEYS:
            raise _entry_error(path, index, f"unknown keys: {sorted(extra)}")

        case = _text(item, "case", path=path, index=index)
        code_name = _text(item, "code", path=path, index=index)
        reason = _text(item, "reason", path=path, index=index)

        try:
            code = Code[code_name]
        except KeyError:
            raise _entry_error(path, index, f"unknown diagnostic code: {code_name!r}") from None
        if code not in TYPE_ERROR_CODES:
            raise _entry_error(
                path, index, f"{code.name} is not a type-error code ({TYPE_ERROR_NAMES})"
            )

        issue = item["issue"]
        if isinstance(issue, bool) or not isinstance(issue, int) or issue <= 0:
            raise _entry_error(path, index, "`issue` must be a positive integer")
        if not reason.strip():
            raise _entry_error(path, index, "`reason` must not be empty")

        candidate = (ROOT / case).resolve()
        if (
            Path(case).is_absolute()
            or ".." in Path(case).parts
            or not candidate.is_relative_to(CASES_DIR.resolve())
        ):
            raise _entry_error(path, index, f"case must live under tests/cases/: {case!r}")
        if not candidate.is_file():
            raise _entry_error(path, index, f"case does not exist: {case!r}")
        canonical = candidate.relative_to(ROOT.resolve()).as_posix()
        if canonical != case:
            raise _entry_error(path, index, f"case must be the canonical path: {canonical!r}")

        if (case, code) in seen:
            raise _entry_error(path, index, f"duplicate entry for {case!r} and {code.name}")
        seen.add((case, code))
        entries.append(AllowEntry(case=case, code=code, issue=issue, reason=reason))

    return tuple(entries)


def compare_sweep(allow: Iterable[AllowEntry], observed: Mapping[str, Iterable[Code]]) -> SweepDiff:
    """Pure ratchet comparison between the allow-list and the observed type errors.

    An observed `(case, code)` pair without an entry is an offender; an entry whose pair
    was not observed is resolved (stale) and also fails the ratchet.
    """
    entries = tuple(allow)
    allowed = {(entry.case, entry.code) for entry in entries}
    observed_pairs = {(case, code) for case, codes in observed.items() for code in codes}
    return SweepDiff(
        offenders=tuple(sorted(observed_pairs - allowed, key=lambda pair: (pair[0], pair[1].name))),
        resolved=tuple(
            entry for entry in entries if (entry.case, entry.code) not in observed_pairs
        ),
    )


def _display(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def _check_is_clean(path: Path, source: str) -> bool:
    display = _display(path)
    lox = Loxia(max_errors=0)
    lox.use_file(display, module_root=path.resolve().parent)
    return lox.check(source, emit=False) == 0


def test_a_clean_check_never_hides_a_type_error() -> None:
    allow = load_allow()
    checked = 0
    observed: dict[str, set[Code]] = {}

    for path in sorted(CASES_DIR.rglob("*.lx")):
        source = path.read_text(encoding="utf-8")
        expectations = parse_expectations(source)
        if expectations.error is None or expectations.exit_code != 70:
            continue
        if requirements(source):
            continue
        if not _check_is_clean(path, source):
            continue
        checked += 1
        display = _display(path)
        runner = Loxia(max_errors=0)
        runner.use_file(display, module_root=path.resolve().parent)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            runner.run(source)
        codes = {
            item.code
            for item in runner.reporter.batch().diagnostics
            if item.code in TYPE_ERROR_CODES
        }
        if codes:
            observed[display] = codes

    # A varredura não pode virar vazia por um filtro errado.
    assert checked >= 20, checked
    diff = compare_sweep(allow, observed)
    assert diff.offenders == (), diff.offenders
    assert diff.resolved == (), diff.resolved


def _entry(
    case: str = "tests/cases/errors/any_slot_len.lx",
    code: Code = Code.RUNTIME_ERROR,
    issue: int = 388,
    reason: str = "test entry",
) -> AllowEntry:
    return AllowEntry(case=case, code=code, issue=issue, reason=reason)


def test_compare_sweep_accepts_an_exact_match() -> None:
    entry = _entry()

    diff = compare_sweep([entry], {entry.case: {entry.code}})

    assert diff.ok
    assert diff.offenders == ()
    assert diff.resolved == ()


def test_compare_sweep_flags_a_resolved_entry() -> None:
    entry = _entry()

    diff = compare_sweep([entry], {})

    assert not diff.ok
    assert diff.offenders == ()
    assert diff.resolved == (entry,)


def test_compare_sweep_flags_an_unexpected_code_for_a_listed_case() -> None:
    entry = _entry(code=Code.RUNTIME_ERROR)

    diff = compare_sweep([entry], {entry.case: {Code.RUNTIME_OPERANDS}})

    assert not diff.ok
    assert diff.offenders == ((entry.case, Code.RUNTIME_OPERANDS),)
    assert diff.resolved == (entry,)


def test_compare_sweep_flags_an_observed_error_without_an_entry() -> None:
    hole = "tests/cases/errors/new_hole.lx"

    diff = compare_sweep([], {hole: {Code.RUNTIME_NOT_CALLABLE}})

    assert not diff.ok
    assert diff.offenders == ((hole, Code.RUNTIME_NOT_CALLABLE),)
    assert diff.resolved == ()


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (
            """
            [[allow]]
            case = "tests/cases/errors/any_slot_len.lx"
            code = "RUNTIME_ERROR"
            reason = "tracked gap"
            """,
            "missing keys",
        ),
        (
            """
            [[allow]]
            case = "tests/cases/errors/any_slot_len.lx"
            code = "RUNTIME_ERROR"
            issue = 388
            reason = "   "
            """,
            "reason",
        ),
        (
            """
            [[allow]]
            case = "tests/cases/errors/any_slot_len.lx"
            code = "R9999"
            issue = 388
            reason = "tracked gap"
            """,
            "unknown diagnostic code",
        ),
        (
            """
            [[allow]]
            case = "tests/cases/errors/any_slot_len.lx"
            code = "SYNTAX_UNEXPECTED"
            issue = 388
            reason = "tracked gap"
            """,
            "not a type-error code",
        ),
        (
            """
            [[allow]]
            case = "tests/cases/errors/does_not_exist.lx"
            code = "RUNTIME_ERROR"
            issue = 388
            reason = "tracked gap"
            """,
            "does not exist",
        ),
        (
            """
            [[allow]]
            case = "tests/cases/errors/any_slot_len.lx"
            code = "RUNTIME_ERROR"
            issue = 0
            reason = "tracked gap"
            """,
            "positive integer",
        ),
        (
            """
            [[allow]]
            case = "tests/cases/errors/any_slot_len.lx"
            code = "RUNTIME_ERROR"
            issue = 388
            reason = "tracked gap"
            note = "extra"
            """,
            "unknown keys",
        ),
        (
            """
            [[allow]]
            case = "tests/cases/errors/any_slot_len.lx"
            code = "RUNTIME_ERROR"
            issue = 388
            reason = "first"
            [[allow]]
            case = "tests/cases/errors/any_slot_len.lx"
            code = "RUNTIME_ERROR"
            issue = 388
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


MIGRATED = {
    "tests/cases/bytes/bytes_from_list_error_site.lx": Code.RUNTIME_ERROR,
    "tests/cases/errors/any_slot_index.lx": Code.RUNTIME_OPERANDS,
    "tests/cases/errors/any_slot_index_set.lx": Code.RUNTIME_OPERANDS,
    "tests/cases/errors/any_slot_len.lx": Code.RUNTIME_ERROR,
    "tests/cases/errors/fn_uninitialized_call.lx": Code.RUNTIME_NOT_CALLABLE,
    "tests/cases/errors/negative_int_exponent.lx": Code.RUNTIME_OPERANDS,
    "tests/cases/errors/pow_invalid_domain.lx": Code.RUNTIME_OPERANDS,
    "tests/cases/errors/range_step_zero.lx": Code.RUNTIME_ERROR,
    "tests/cases/errors/shift_count.lx": Code.RUNTIME_OPERANDS,
}


def test_on_disk_allow_list_has_the_nine_migrated_entries() -> None:
    entries = load_allow()

    assert len(entries) == 9, entries
    assert {entry.case: entry.code for entry in entries} == MIGRATED
    assert {entry.issue for entry in entries} == {388, 511}
    assert all(entry.reason.strip() for entry in entries)
