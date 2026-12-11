# SPDX-License-Identifier: MIT OR Apache-2.0
"""Congela o oráculo do front-end (ADR-0129) e do `--check` (issue #509).

Quatro superfícies sobre o corpus (`std/`, `tests/cases/`, `examples/`):

- AST JSON em arquivo único (hash canônico);
- bytes do `format_source` (formatter Python é a referência);
- diagnósticos estruturados dos casos de erro (fase/código/severidade/span/mensagem/notas);
- diagnósticos da fase checker de todo o corpus, gerados por `--check` (sem executar).

Atualizar o manifesto é uma decisão: `make oracle-update` (ou `make check-snapshot-update`).
Um diff inesperado aqui é mudança de oráculo, não flake.
"""

from __future__ import annotations

import copy
import io
import json
from contextlib import redirect_stderr
from pathlib import Path
from typing import cast

import pytest

from loxia.engine import Loxia
from loxia.formatter import format_source
from tests.corpus_manifest import COMPILE_ERRORS
from tools.oracle_snapshot import (
    MANIFEST,
    _checker_diagnostics,
    _diagnostics,
    build_manifest,
    corpus_files,
    error_cases,
    load_manifest,
    manifest_text,
)
from tools.oracle_snapshot import (
    check as oracle_check,
)

ROOT = MANIFEST.parents[2]

# Casos que o `--check` (fase checker) precisa continuar diagnosticando. A lista exata é
# congelada pelo manifesto; o teste guarda uma âncora para o conjunto não esvaziar em
# silêncio quando o contexto de módulo mudar.
KNOWN_CHECKER_DIAGNOSTIC_FILES = (
    "tests/cases/errors/any_call.lx",
    "tests/cases/errors/arity.lx",
    "tests/cases/errors/field_unknown.lx",
    "tests/cases/errors/not_callable.lx",
    "tests/cases/errors/type_mismatch_add.lx",
    "tests/cases/errors/undefined_variable.lx",
)
MIN_CHECKER_DIAGNOSTIC_FILES = 60


@pytest.fixture(scope="module")
def manifest() -> dict[str, object]:
    return build_manifest()


def _expected() -> dict[str, object]:
    assert MANIFEST.exists(), "missing tests/oracle/frontend.json; run `make oracle-update`"
    return load_manifest()


def _section(manifest: dict[str, object], name: str) -> object:
    expected = _expected()
    actual = manifest[name]
    assert actual == expected[name], (
        f"oracle section {name!r} is stale; run `make oracle-update` and review the diff"
    )
    return actual


def test_schema_version(manifest: dict[str, object]) -> None:
    assert _section(manifest, "schema_version") == 1


def test_ast_snapshot(manifest: dict[str, object]) -> None:
    ast = cast(dict[str, str], _section(manifest, "ast"))
    assert ast, "AST snapshot is empty"
    assert all(len(digest) == 64 for digest in ast.values())


def test_formatter_snapshot(manifest: dict[str, object]) -> None:
    fmt = cast(dict[str, str], _section(manifest, "fmt"))
    assert fmt, "formatter snapshot is empty"
    assert all(len(digest) == 64 for digest in fmt.values())


def test_diagnostics_snapshot(manifest: dict[str, object]) -> None:
    diagnostics = cast(dict[str, list[dict[str, object]]], _section(manifest, "diagnostics"))
    parse_errors = cast(list[str], manifest["parse_errors"])
    expected = {path.relative_to(MANIFEST.parents[2]).as_posix() for path in error_cases()}
    expected.update(parse_errors)
    assert set(diagnostics) == expected
    for path, items in diagnostics.items():
        assert items, f"{path}: empty diagnostic snapshot"
        for item in items:
            assert item["code"]
            assert item["phase"]
            assert item["severity"] == "error"
            assert item["span"] is not None
            assert item["message"], f"{path}: diagnostic without message"
            assert isinstance(item["notes"], list), f"{path}: notes is not a list"


def test_checker_diagnostics_snapshot(manifest: dict[str, object]) -> None:
    section = cast(dict[str, list[dict[str, object]]], _section(manifest, "checker_diagnostics"))
    assert section, "checker diagnostics snapshot is empty"
    corpus = {path.relative_to(ROOT).as_posix() for path in corpus_files()}
    assert set(section) <= corpus

    items_all = [item for items in section.values() for item in items]
    assert any(item["notes"] for item in items_all), "checker snapshot has no notes at all"
    for path, items in section.items():
        assert items, f"{path}: empty checker diagnostic snapshot"
        for item in items:
            assert item["phase"] == "checker", path
            assert item["code"], path
            assert item["severity"] in {"error", "warning"}, path
            assert item["span"] is not None, path
            assert item["message"], f"{path}: diagnostic without message"
            assert isinstance(item["notes"], list), f"{path}: notes is not a list"


def test_checker_diagnostics_cover_known_corpus(manifest: dict[str, object]) -> None:
    section = cast(dict[str, list[dict[str, object]]], _section(manifest, "checker_diagnostics"))
    known = set(KNOWN_CHECKER_DIAGNOSTIC_FILES)

    assert known <= set(section)
    assert len(section) >= MIN_CHECKER_DIAGNOSTIC_FILES


def test_std_is_checked_in_module_context(manifest: dict[str, object]) -> None:
    """`std/bytes.lx` é módulo: não pode vazar `E3014`/`E3006` do contexto de entrada."""
    section = cast(dict[str, list[dict[str, object]]], _section(manifest, "checker_diagnostics"))
    codes = {cast(str, item["code"]) for item in section.get("std/bytes.lx", [])}
    assert "E3014" not in codes
    assert "E3006" not in codes

    direct = _checker_diagnostics(ROOT / "std" / "bytes.lx")
    assert not {cast(str, item["code"]) for item in direct} & {"E3014", "E3006"}


def test_two_builds_are_identical(manifest: dict[str, object]) -> None:
    rebuilt = build_manifest()

    assert rebuilt == manifest
    assert manifest_text(rebuilt) == manifest_text(manifest)


def test_mutated_checker_diagnostic_fails_check(manifest: dict[str, object]) -> None:
    mutated = copy.deepcopy(manifest)
    section = cast(dict[str, list[dict[str, object]]], mutated["checker_diagnostics"])
    first = section[KNOWN_CHECKER_DIAGNOSTIC_FILES[0]][0]
    first["message"] = "mutated message"

    problems = oracle_check(mutated)

    assert problems
    assert any("checker_diagnostics" in line for line in problems)


def test_mutated_runtime_diagnostic_message_fails_check(manifest: dict[str, object]) -> None:
    mutated = copy.deepcopy(manifest)
    section = cast(dict[str, list[dict[str, object]]], mutated["diagnostics"])
    path = sorted(section)[0]
    section[path][0]["message"] = "mutated message"

    problems = oracle_check(mutated)

    assert problems
    assert any("diagnostics" in line and "checker_diagnostics" not in line for line in problems)


def test_checker_diagnostics_are_cwd_independent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    path = ROOT / "tests" / "cases" / "errors" / "any_call.lx"

    items = _checker_diagnostics(path)

    assert items
    for item in items:
        span = cast(dict[str, object], item["span"])
        assert span["file"] == "tests/cases/errors/any_call.lx"


def test_parse_error_set_is_declared(manifest: dict[str, object]) -> None:
    parse_errors = cast(list[str], _section(manifest, "parse_errors"))
    ast = cast(dict[str, str], manifest["ast"])
    fmt = cast(dict[str, str], manifest["fmt"])
    files = {path.relative_to(MANIFEST.parents[2]).as_posix() for path in corpus_files()}

    assert set(ast) == set(fmt)
    assert set(ast) | set(parse_errors) == files
    assert set(ast) & set(parse_errors) == set()


def test_diagnostics_are_cwd_independent(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    path = MANIFEST.parents[2] / "tests" / "cases" / "errors" / "division_by_zero.lx"

    items = _diagnostics(path)
    span = cast(dict[str, object], items[0]["span"])

    assert span["file"] == "tests/cases/errors/division_by_zero.lx"


def test_compile_errors_are_check_errors() -> None:
    for relative in sorted(COMPILE_ERRORS):
        path = MANIFEST.parents[2] / relative
        lox = Loxia(max_errors=0)
        lox.use_file(relative)
        with redirect_stderr(io.StringIO()):
            lox.check(path.read_text(encoding="utf-8"))

        assert lox.reporter.had_error, relative


def test_formatter_is_idempotent_over_corpus() -> None:
    parseable = 0
    for path in corpus_files():
        source = path.read_text(encoding="utf-8")
        first = format_source(source)
        if first is None:
            continue
        second = format_source(first.text)
        assert second is not None, path
        assert second.text == first.text, path
        parseable += 1

    assert parseable >= 300


def test_manifest_is_canonical_json() -> None:
    text = MANIFEST.read_text(encoding="utf-8")
    parsed = json.loads(text)

    assert text.endswith("\n")
    assert json.dumps(parsed, ensure_ascii=False, indent=2, sort_keys=True) + "\n" == text
