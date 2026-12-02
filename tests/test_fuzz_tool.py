# SPDX-License-Identifier: MIT OR Apache-2.0
"""Testes do lançador `tools/fuzz.py` (ADR-0159 §8)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools import fuzz


def test_comando_default_e_um_so() -> None:
    args = fuzz.parse([])

    command = fuzz.build_command(args)

    assert command[1].endswith("tests/thir_eval_fuzz.py")
    assert command[2:4] == ["--duration", "3600"]
    assert "--jobs" in command and command[command.index("--jobs") + 1] == "8"
    assert command[command.index("--mutator") + 1] == "ast"
    assert command[command.index("--ast-depth") + 1] == "2"
    assert command[command.index("--engine") + 1] == "thir"
    assert command[command.index("--status") + 1] == "fuzz-out/status.json"
    assert "--ledger" not in command
    assert "--max-cases" not in command


def test_comando_replay_nao_tem_duracao(tmp_path: Path) -> None:
    args = fuzz.parse(["--replay", str(tmp_path), "--engine", "native"])

    command = fuzz.build_command(args)

    assert "--replay" in command
    assert "--duration" not in command
    assert command[command.index("--engine") + 1] == "native"


def test_tui_directory_acha_o_exemplo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    package = tmp_path / "tui"
    (package / "examples/fuzz_watch").mkdir(parents=True)
    (package / "examples/fuzz_watch/main.lx").write_text("", encoding="utf-8")
    monkeypatch.setenv(fuzz.TUI_ENV, str(package))

    assert fuzz.tui_directory(None) == package


def test_tui_directory_sem_pacote_e_none(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv(fuzz.TUI_ENV, str(tmp_path / "nao-existe"))
    # O fallback procura `ROOT.parent/loxia-tui`; isola o teste de um checkout
    # irmão que exista na máquina (a suíte não pode depender dele).
    monkeypatch.setattr(fuzz, "ROOT", tmp_path / "repo")

    assert fuzz.tui_directory(None) is None


def test_status_line_resume_o_snapshot(tmp_path: Path) -> None:
    snapshot = tmp_path / "status.json"
    snapshot.write_text(
        json.dumps(
            {
                "state": "running",
                "cases": 10,
                "checked": 7,
                "divergences": 1,
                "gaps": 2,
                "elapsed_s": 3,
                "duration_s": 60,
            }
        ),
        encoding="utf-8",
    )

    line = fuzz.status_line(snapshot)

    assert "cases=10" in line
    assert "checked=7" in line
    assert "gaps=2" in line


def test_status_line_ausente_nao_quebra(tmp_path: Path) -> None:
    assert "aguardando" in fuzz.status_line(tmp_path / "nao-existe.json")
    assert fuzz.status_line(None) == ""
