# SPDX-License-Identifier: MIT OR Apache-2.0
"""CHK-HRD.9 (#534): varredura dos fixes `safe` do corpus.

Para cada diagnóstico do corpus (golden, `std/` e `examples/`) que carrega um `Fix`
`Applicability.SAFE`, aplica o fix numa cópia em memória, reparseia e roda o check
de novo. Exige que o resultado parseie, que o número de diagnósticos caia
estritamente, que nenhum diagnóstico novo (código/mensagem/site) apareça e que o
diagnóstico que carregava o fix deixe de existir. Fixes `UNSAFE` nunca são
aplicados: são contados, e os fixtures conferem que continuam intocados.

Arquivos que não parseiam ficam fora (o reparo é de programas parseáveis); programas
parseáveis com erro de resolver/checker continuam no sweep. Arquivos `# requires:`
também entram, porque a varredura só faz parse/check em Python, sem executar nem
buildar nada. O `site` dos diagnósticos restantes é mapeado de volta pelos offsets
dos bytes das edições, para que uma edição anterior não faça um site antigo parecer
novo.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest

from loxia.engine import Loxia
from loxia_core.diagnostics.codes import Code
from loxia_core.diagnostics.diagnostic import (
    Applicability,
    Diagnostic,
    Edit,
    Fix,
    Position,
    Severity,
    Span,
)
from loxia_core.diagnostics.error_reporter import ErrorReporter
from loxia_core.frontend.parser import Parser
from loxia_core.frontend.scanner import Scanner
from tests.runner import CASES_DIR, ROOT

Site = tuple[str, int | None, int | None]
DiagKey = tuple[str, str, str, str, Site | None]


@dataclass(frozen=True)
class _ByteEdit:
    start: int
    end: int
    text: bytes


@dataclass(frozen=True)
class AppliedFix:
    """Um fix `safe` aplicado numa cópia isolada do fonte."""

    file: str
    code: Code
    title: str
    source: str


@dataclass(frozen=True)
class SourceSweep:
    parseable: bool
    initial_diagnostics: int
    safe: tuple[AppliedFix, ...]
    unsafe: tuple[Code, ...]
    foreign_safe: int = 0


@dataclass(frozen=True)
class CorpusSweep:
    files: int
    checked: int
    skipped: tuple[str, ...]
    files_with_diagnostics: int
    safe_fixes: int
    unsafe_fixes: int
    files_with_safe: int
    files_with_unsafe: int
    foreign_safe: int = 0


def _diagnostics(file: str, module_root: Path, source: str) -> tuple[Diagnostic, ...]:
    lox = Loxia(max_errors=0)
    lox.use_file(file, module_root=module_root)
    lox.check(source, emit=False)
    return tuple(lox.reporter.batch().diagnostics)


def _parses(file: str, source: str) -> bool:
    reporter = ErrorReporter(max_errors=0)
    reporter.file = file
    tokens = Scanner(source, reporter).scan_tokens()
    statements = Parser(tokens, reporter=reporter).parse()
    return statements is not None and not reporter.had_error


def _byte_edits(source: str, fix: Fix, *, file: str) -> tuple[_ByteEdit, ...]:
    data = source.encode("utf-8")
    edits: list[_ByteEdit] = []
    for edit in fix.edits:
        if edit.span.file != file:
            raise AssertionError(
                f"{file}: safe fix {fix.message!r} edits another file ({edit.span.file!r})"
            )
        start = edit.span.start.offset
        end = edit.span.end.offset
        if start is None or end is None:
            raise AssertionError(f"{file}: safe fix {fix.message!r} has an offsetless span")
        if start < 0 or end < start or end > len(data):
            raise AssertionError(
                f"{file}: safe fix {fix.message!r} has an out-of-range span ({start}, {end})"
            )
        edits.append(_ByteEdit(start, end, edit.new_text.encode("utf-8")))
    if not edits:
        raise AssertionError(f"{file}: safe fix {fix.message!r} has no edits")
    ordered = sorted(edits, key=lambda item: (item.start, item.end))
    previous_end = 0
    for item in ordered:
        if item.start < previous_end:
            raise AssertionError(f"{file}: safe fix {fix.message!r} has overlapping edits")
        previous_end = item.end
    return tuple(ordered)


def _apply_edits(source: str, edits: tuple[_ByteEdit, ...]) -> str:
    data = source.encode("utf-8")
    for edit in reversed(edits):
        data = data[: edit.start] + edit.text + data[edit.end :]
    return data.decode("utf-8")


def _inverse_offset(offset: int, edits: tuple[_ByteEdit, ...]) -> int | None:
    delta = 0
    for edit in edits:
        after_start = edit.start + delta
        after_end = after_start + len(edit.text)
        if offset < after_start:
            return offset - delta
        if offset < after_end:
            if offset == after_start:
                return offset - delta
            return None
        delta += len(edit.text) - (edit.end - edit.start)
    return offset - delta


def _diag_key(
    diagnostic: Diagnostic,
    mapper: tuple[str, Callable[[int], int | None]] | None = None,
) -> DiagKey:
    span: Span | None = diagnostic.span
    site: Site | None = None
    if span is not None:
        start_offset = span.start.offset
        end_offset = span.end.offset
        if start_offset is not None and end_offset is not None:
            mapped_start: int | None = start_offset
            mapped_end: int | None = end_offset
            if mapper is not None and span.file == mapper[0]:
                mapped_start = mapper[1](start_offset)
                mapped_end = mapper[1](end_offset)
            if mapped_start is None or mapped_end is None:
                site = (span.file, None, None)
            else:
                site = (span.file, mapped_start, mapped_end)
    return (
        diagnostic.code.name,
        diagnostic.phase.value,
        diagnostic.severity.value,
        diagnostic.message,
        site,
    )


def _assert_improves(
    file: str,
    before: tuple[Diagnostic, ...],
    after: tuple[Diagnostic, ...],
    diagnostic: Diagnostic,
    fix: Fix,
    fixed_source: str,
    edits: tuple[_ByteEdit, ...],
) -> None:
    context = f"{file}: {diagnostic.code.name} {fix.message!r}"
    if not _parses(file, fixed_source):
        raise AssertionError(f"{context}: fixed source does not parse:\n{fixed_source}")
    if len(after) >= len(before):
        raise AssertionError(
            f"{context}: expected fewer diagnostics ({len(before)} -> {len(after)})"
        )
    before_errors = sum(1 for item in before if item.severity is Severity.ERROR)
    after_errors = sum(1 for item in after if item.severity is Severity.ERROR)
    if after_errors > before_errors:
        raise AssertionError(
            f"{context}: error count increased ({before_errors} -> {after_errors})"
        )
    if diagnostic.severity is Severity.ERROR and after_errors >= before_errors:
        raise AssertionError(
            f"{context}: error count did not decrease ({before_errors} -> {after_errors})"
        )
    before_counts = Counter(_diag_key(item) for item in before)

    def inverse(offset: int) -> int | None:
        return _inverse_offset(offset, edits)

    after_counts = Counter(_diag_key(item, (file, inverse)) for item in after)
    introduced = after_counts - before_counts
    if introduced:
        raise AssertionError(f"{context}: introduced diagnostics: {tuple(introduced.elements())!r}")
    fixed_key = _diag_key(diagnostic)
    if after_counts[fixed_key] >= before_counts[fixed_key]:
        raise AssertionError(f"{context}: fixed diagnostic is still present: {fixed_key!r}")


def sweep_source(file: str, source: str, *, module_root: Path) -> SourceSweep:
    """Aplica cada fix `safe` do fonte isoladamente e valida o reparo."""
    before = _diagnostics(file, module_root, source)
    if not _parses(file, source):
        if any(diagnostic.fixes for diagnostic in before):
            raise AssertionError(f"{file}: unparseable source carries diagnostics with fixes")
        return SourceSweep(False, len(before), (), ())
    safe: list[AppliedFix] = []
    unsafe: list[Code] = []
    foreign_safe = 0
    for diagnostic in before:
        for fix in diagnostic.fixes:
            in_scope = (diagnostic.span is not None and diagnostic.span.file == file) or any(
                edit.span.file == file for edit in fix.edits
            )
            if not in_scope:
                if fix.applicability is Applicability.SAFE:
                    foreign_safe += 1
                continue
            if fix.applicability is Applicability.UNSAFE:
                unsafe.append(diagnostic.code)
                continue
            if fix.applicability is not Applicability.SAFE:
                raise AssertionError(f"{file}: unknown applicability {fix.applicability!r}")
            edits = _byte_edits(source, fix, file=file)
            fixed_source = _apply_edits(source, edits)
            after = _diagnostics(file, module_root, fixed_source)
            _assert_improves(file, before, after, diagnostic, fix, fixed_source, edits)
            safe.append(AppliedFix(file, diagnostic.code, fix.message, fixed_source))
    return SourceSweep(True, len(before), tuple(safe), tuple(unsafe), foreign_safe)


MODULE_SOURCE = """fn used() -> Int {
  return 1
}
fn unused() -> Int {
  return 2
}
"""


@dataclass(frozen=True)
class Fixture:
    name: str
    files: dict[str, str]
    entry: str
    safe: tuple[Code, ...]
    unsafe: tuple[Code, ...]


FIXTURES = (
    Fixture(
        "unused_local_utf8",
        {"case.lx": 'fn f() -> Nil {\n  print("café")\n  val unused = 1\n}\nf()\n'},
        "case.lx",
        (Code.UNUSED_LOCAL,),
        (),
    ),
    Fixture(
        "unused_import",
        {
            "mod.lx": MODULE_SOURCE,
            "case.lx": "from mod import unused;\nprint(1)\n",
        },
        "case.lx",
        (Code.UNUSED_IMPORT,),
        (),
    ),
    Fixture(
        "local_annotation",
        {
            "case.lx": (
                "fn outer() -> Int {\n"
                "  fn inner(x = 1) { return 2 }\n"
                "  return inner()\n"
                "}\n"
                "print(outer())\n"
            )
        },
        "case.lx",
        (Code.MISSING_ANNOTATION, Code.MISSING_ANNOTATION),
        (),
    ),
    Fixture(
        "wire_existing_parameter",
        {"case.lx": 'class C {\n  val x: Int\n\n  fn init(x: Int) { print("hi") }\n}\n'},
        "case.lx",
        (Code.MISSING_INITIALIZATION,),
        (Code.MISSING_INITIALIZATION,),
    ),
    Fixture(
        "typo_mixed",
        {"case.lx": 'fn f() -> Nil {\n  val unused = 1\n  prin("x")\n}\n'},
        "case.lx",
        (Code.UNUSED_LOCAL,),
        (Code.UNDEFINED_NAME,),
    ),
    Fixture(
        "public_annotation_unsafe",
        {"case.lx": "fn f(x = 1) -> Int { return x }\nprint(f())\n"},
        "case.lx",
        (),
        (Code.MISSING_ANNOTATION,),
    ),
    Fixture(
        "immutable_assignment_unsafe",
        {"case.lx": "fn f() -> Int {\n  val x = 1\n  x = 2\n  return x\n}\n"},
        "case.lx",
        (),
        (Code.IMMUTABLE_ASSIGNMENT,),
    ),
)


def _write_fixture(tmp_path: Path, fixture: Fixture) -> Path:
    root = tmp_path / fixture.name
    root.mkdir()
    for name, text in fixture.files.items():
        (root / name).write_text(text, encoding="utf-8")
    return root


@pytest.mark.parametrize("fixture", FIXTURES, ids=[item.name for item in FIXTURES])
def test_targeted_safe_fixtures_improve_and_skip_unsafe(tmp_path: Path, fixture: Fixture) -> None:
    root = _write_fixture(tmp_path, fixture)

    sweep = sweep_source(fixture.entry, fixture.files[fixture.entry], module_root=root)

    assert sweep.parseable
    assert tuple(item.code for item in sweep.safe) == fixture.safe
    assert sweep.unsafe == fixture.unsafe


def test_sweep_leaves_the_unsafe_fix_untouched(tmp_path: Path) -> None:
    fixture = next(item for item in FIXTURES if item.name == "typo_mixed")
    root = _write_fixture(tmp_path, fixture)

    sweep = sweep_source(fixture.entry, fixture.files[fixture.entry], module_root=root)

    assert len(sweep.safe) == 1
    fixed = sweep.safe[0].source
    assert "val _unused_" in fixed
    assert "val unused = 1" not in fixed
    assert 'prin("x")' in fixed
    remaining = _diagnostics(fixture.entry, root, fixed)
    assert [item.code for item in remaining] == [Code.UNDEFINED_NAME]


def test_sweep_does_not_apply_an_unsafe_sibling_fix(tmp_path: Path) -> None:
    fixture = next(item for item in FIXTURES if item.name == "wire_existing_parameter")
    root = _write_fixture(tmp_path, fixture)

    sweep = sweep_source(fixture.entry, fixture.files[fixture.entry], module_root=root)

    assert len(sweep.safe) == 1
    fixed = sweep.safe[0].source
    assert "this.x = x" in fixed
    assert "val x: Int = 0" not in fixed
    assert _diagnostics(fixture.entry, root, fixed) == ()


_IDEMPOTENT_FIXTURES = tuple(item for item in FIXTURES if len(item.safe) == 1)


@pytest.mark.parametrize(
    "fixture",
    _IDEMPOTENT_FIXTURES,
    ids=[item.name for item in _IDEMPOTENT_FIXTURES],
)
def test_single_safe_fix_fixture_is_idempotent(tmp_path: Path, fixture: Fixture) -> None:
    root = _write_fixture(tmp_path, fixture)

    first = sweep_source(fixture.entry, fixture.files[fixture.entry], module_root=root)
    assert len(first.safe) == 1
    again = sweep_source(fixture.entry, first.safe[0].source, module_root=root)

    assert again.safe == ()


def _corpus_files() -> tuple[Path, ...]:
    return (
        *sorted(CASES_DIR.rglob("*.lx")),
        *sorted((ROOT / "std").glob("*.lx")),
        *sorted((ROOT / "examples").rglob("*.lx")),
    )


def collect_corpus_sweep() -> CorpusSweep:
    """Varre golden + std + examples; só arquivos que parseiam entram."""
    files = _corpus_files()
    skipped: list[str] = []
    checked = 0
    files_with_diagnostics = 0
    safe_fixes = 0
    unsafe_fixes = 0
    files_with_safe = 0
    files_with_unsafe = 0
    foreign_safe = 0
    for path in files:
        source = path.read_text(encoding="utf-8")
        key = path.relative_to(ROOT).as_posix()
        result = sweep_source(key, source, module_root=path.resolve().parent)
        if not result.parseable:
            skipped.append(key)
            continue
        checked += 1
        if result.initial_diagnostics:
            files_with_diagnostics += 1
        safe_fixes += len(result.safe)
        unsafe_fixes += len(result.unsafe)
        if result.safe:
            files_with_safe += 1
        if result.unsafe:
            files_with_unsafe += 1
        foreign_safe += result.foreign_safe
    return CorpusSweep(
        files=len(files),
        checked=checked,
        skipped=tuple(skipped),
        files_with_diagnostics=files_with_diagnostics,
        safe_fixes=safe_fixes,
        unsafe_fixes=unsafe_fixes,
        files_with_safe=files_with_safe,
        files_with_unsafe=files_with_unsafe,
        foreign_safe=foreign_safe,
    )


def test_corpus_safe_fixes_improve_diagnostics() -> None:
    sweep = collect_corpus_sweep()

    assert sweep.files == sweep.checked + len(sweep.skipped)
    for key in sweep.skipped:
        assert key.startswith("tests/cases/"), key
        assert "# expect error:" in (ROOT / key).read_text(encoding="utf-8"), key
    assert sweep.checked >= 450, sweep.checked
    assert sweep.files_with_diagnostics >= 100, sweep.files_with_diagnostics
    assert sweep.files_with_safe >= 15, sweep.files_with_safe
    assert sweep.safe_fixes >= 30, sweep.safe_fixes
    assert sweep.files_with_unsafe >= 8, sweep.files_with_unsafe
    assert sweep.unsafe_fixes >= 10, sweep.unsafe_fixes
    assert len(sweep.skipped) >= 20, len(sweep.skipped)
    assert sweep.foreign_safe == 0, sweep.foreign_safe


def test_multi_edit_helpers_apply_and_map_offsets() -> None:
    source = "abcdefghij"

    def span(start: int, end: int) -> Span:
        return Span(
            "case.lx",
            Position(1, start + 1, start),
            Position(1, end + 1, end),
        )

    fix = Fix(
        Applicability.SAFE,
        "multi-edit",
        (Edit(span(2, 4), "XY"), Edit(span(8, 9), "")),
    )
    edits = _byte_edits(source, fix, file="case.lx")
    fixed = _apply_edits(source, edits)

    assert fixed == "abXYefghj"
    assert _inverse_offset(7, edits) == 7
    assert _inverse_offset(8, edits) == 9
    assert _inverse_offset(2, edits) == 2
    assert _inverse_offset(3, edits) is None
