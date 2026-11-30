# SPDX-License-Identifier: MIT OR Apache-2.0
"""Erros do loader viram diagnóstico, nunca traceback (regressão do fuzz S7b)."""

from __future__ import annotations

from pathlib import Path

from tests.inprocess import run_cli


def test_import_depois_de_statement_e_diagnostico(tmp_path: Path) -> None:
    source = tmp_path / "late_import.lx"
    source.write_text("print(1)\nimport std.math\n", encoding="utf-8")

    result = run_cli("--check", str(source))

    assert result.returncode == 65
    assert "Imports must appear before other statements." in result.stderr
    assert "Traceback" not in result.stderr
