# SPDX-License-Identifier: MIT OR Apache-2.0
"""`build --emit=c`: o pipe da S1 — payload, driver, cache e recusa (ADR-0171/ADR-0173).

O compilador é um binário em Loxia: o contrato observável (três canais, exit 65, envelope)
só existe num processo de verdade, então os casos de ponta a ponta rodam por `subprocess`.
A S1 não emite C — todo módulo é `E4001`, e o teste fixa exatamente isso para a cobertura
não poder "subir" por acidente antes do S2.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from tests.inprocess import run_cli
from tests.thir_support import missing_toolchain

ROOT = Path(__file__).resolve().parents[1]
ENTRYPOINT = ROOT / "main.py"

_MISSING_TOOLCHAIN: str | None = missing_toolchain()

requires_toolchain = pytest.mark.skipif(
    _MISSING_TOOLCHAIN is not None, reason=_MISSING_TOOLCHAIN or ""
)


def _cli(*args: str, timeout: int = 180) -> subprocess.CompletedProcess[str]:
    """CLI num processo real: o compilador é um filho e escreve nos fds do processo."""
    return subprocess.run(
        [sys.executable, str(ENTRYPOINT), *args],
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=timeout,
        check=False,
    )


@pytest.mark.backend
@requires_toolchain
def test_emit_c_recusa_todo_modulo_com_e4001(tmp_path: Path) -> None:
    program = tmp_path / "prog.lx"
    program.write_text("print(1 + 2)\n", encoding="utf-8")

    result = _cli("build", "--emit=c", str(program))

    assert result.returncode == 65
    assert result.stdout == ""
    assert result.stderr == "error[E4001]: not supported by the backend yet.\n"
    # A S1 não escreve C: nenhum artefato nasce de uma recusa.
    assert not (tmp_path / "prog.c").exists()


@pytest.mark.backend
@requires_toolchain
def test_emit_c_json_tem_envelope_v2_e_sem_span(tmp_path: Path) -> None:
    program = tmp_path / "prog.lx"
    program.write_text("print(1 + 2)\n", encoding="utf-8")

    result = _cli("build", "--emit=c", "--json", str(program))

    assert result.returncode == 65
    assert result.stdout == ""
    envelope: dict[str, Any] = json.loads(result.stderr)
    assert envelope["schema_version"] == 2
    assert envelope["command"] == "build"
    assert envelope["success"] is False
    assert envelope["exit_code"] == 65
    (diagnostic,) = envelope["diagnostics"]
    assert diagnostic["code"] == "E4001"
    assert diagnostic["phase"] == "backend"
    assert diagnostic["span"] is None


@pytest.mark.backend
@requires_toolchain
def test_emit_c_short_nao_imprime_help(tmp_path: Path) -> None:
    program = tmp_path / "prog.lx"
    program.write_text("print(1 + 2)\n", encoding="utf-8")

    result = _cli("build", "--emit=c", "--error-format=short", str(program))

    assert result.returncode == 65
    assert result.stderr == "error[E4001]: not supported by the backend yet.\n"


def test_recusa_de_check_vem_antes_do_compilador(tmp_path: Path) -> None:
    """`--check` limpo é a entrada: um erro de tipo morre no CLI, não vira E4001."""
    program = tmp_path / "prog.lx"
    program.write_text('val x: Int = "s"\n', encoding="utf-8")

    result = _cli("build", "--emit=c", str(program))

    assert result.returncode == 65
    assert "E3001" in result.stderr
    assert "E4001" not in result.stderr


def _exit_helper(tmp_path: Path, code: int) -> Path:
    """Executável POSIX mínimo: o contrato do driver é o exit code do compilador."""
    path = tmp_path / f"exit-{code}.sh"
    path.write_text(f"#!/bin/sh\nexit {code}\n", encoding="utf-8")
    path.chmod(0o755)
    return path


@pytest.mark.skipif(os.name != "posix", reason="precisa de um helper POSIX")
def test_exit_code_do_compilador_e_propagado(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from loxia import c_backend

    program = tmp_path / "prog.lx"
    program.write_text("print(1)\n", encoding="utf-8")
    helper = _exit_helper(tmp_path, 7)
    monkeypatch.setattr(c_backend.Compiler, "ensure", lambda self: helper)

    result = run_cli("build", "--emit=c", str(program))

    assert result.returncode == 7
    assert result.stderr == ""


@pytest.mark.skipif(os.name != "posix", reason="precisa de um helper POSIX")
def test_sucesso_sem_c_e_erro_interno(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """S1 não emite: um compilador que diz "ok" sem C é falha de contrato, não build verde."""
    from loxia import c_backend

    program = tmp_path / "prog.lx"
    program.write_text("print(1)\n", encoding="utf-8")
    helper = _exit_helper(tmp_path, 0)
    monkeypatch.setattr(c_backend.Compiler, "ensure", lambda self: helper)

    result = run_cli("build", "--emit=c", str(program))

    assert result.returncode == 65
    assert "reported success without emitting C" in result.stderr


@pytest.mark.skipif(os.name != "posix", reason="precisa de um helper POSIX")
def test_compilador_que_nao_executa_e_erro_interno(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from loxia import c_backend

    program = tmp_path / "prog.lx"
    program.write_text("print(1)\n", encoding="utf-8")
    missing = tmp_path / "nao-existe"
    monkeypatch.setattr(c_backend.Compiler, "ensure", lambda self: missing)

    result = run_cli("build", "--emit=c", str(program))

    assert result.returncode == 65
    assert "cannot execute the C compiler" in result.stderr


@pytest.mark.backend
@requires_toolchain
def test_emit_c_e_deterministico(tmp_path: Path) -> None:
    program = tmp_path / "prog.lx"
    program.write_text("print(1 + 2)\n", encoding="utf-8")

    first = _cli("build", "--emit=c", "--json", str(program))
    second = _cli("build", "--emit=c", "--json", str(program))

    assert first.returncode == second.returncode == 65
    assert first.stderr == second.stderr
    assert first.stdout == second.stdout == ""


@pytest.mark.backend
@requires_toolchain
def test_payload_contrato_e4002(tmp_path: Path) -> None:
    """Payload truncado, não-objeto, não-módulo ou schema errado é E4002, nunca crash."""
    from loxia import c_backend

    binary = c_backend.Compiler().ensure()
    assert binary is not None

    cases = {
        "truncado": '{"k": "TModule"',
        "lista": "[]",
        "nao_modulo": '{"k": "TConst"}',
        "schema_v2": '{"k": "TModule", "schema_version": 2}',
        "sem_schema": '{"k": "TModule"}',
    }
    for name, text in cases.items():
        payload = tmp_path / f"{name}.json"
        payload.write_text(text, encoding="utf-8")
        result = subprocess.run(
            [str(binary), str(payload)],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert result.returncode == 65, (name, result.stderr)
        assert "error[E4002]" in result.stderr, (name, result.stderr)
        assert "Traceback" not in result.stderr


@pytest.mark.backend
@requires_toolchain
def test_sem_payload_e_e4002(tmp_path: Path) -> None:
    from loxia import c_backend

    binary = c_backend.Compiler().ensure()
    assert binary is not None

    result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=60, check=False)

    assert result.returncode == 65
    assert result.stderr == "error[E4002]: the C compiler needs a THIR payload path.\n"
