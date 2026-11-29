# SPDX-License-Identifier: MIT OR Apache-2.0
"""`run --engine=thir`: a superfície do THIR eval na F3 (ADR-0157, #284/S1).

O avaliador é um binário: o contrato de três canais só é observável num processo de
verdade, então o smoke e a recusa rodam por `subprocess`; a validação de flags e a
higiene do payload (modo `0600`, forma `canonical`) rodam in-process.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from loxia.cli_commands import _thir_payload
from loxia.engine import Loxia
from tests.inprocess import run_cli

ROOT = Path(__file__).resolve().parents[1]
ENTRYPOINT = ROOT / "main.py"

pytestmark = pytest.mark.backend

_MISSING_TOOLCHAIN: str | None = None
_compiler = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")
if importlib.util.find_spec("llvmlite") is None:
    _MISSING_TOOLCHAIN = "llvmlite não instalado; rode `uv sync --extra llvm`"
elif _compiler is None:
    _MISSING_TOOLCHAIN = "nenhum compilador C encontrado (cc, clang ou gcc)"
else:
    # `libgc-dev` é exigida pelo link; probe com o compilador (mesma regra do backend).
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "probe.c"
        binary = Path(directory) / "probe"
        source.write_text("int main(void) { return 0; }\n", encoding="utf-8")
        done = subprocess.run(
            [_compiler, str(source), "-lgc", "-o", str(binary)],
            capture_output=True,
            check=False,
        )
        if done.returncode != 0:
            _MISSING_TOOLCHAIN = "libgc não encontrada (instale libgc-dev)"

requires_toolchain = pytest.mark.skipif(
    _MISSING_TOOLCHAIN is not None, reason=_MISSING_TOOLCHAIN or ""
)


def _cli(*args: str, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    """CLI num processo real: o avaliador é um filho e escreve nos fds do processo."""
    return subprocess.run(
        [sys.executable, str(ENTRYPOINT), *args],
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=timeout,
        check=False,
    )


@requires_toolchain
def test_engine_thir_bate_com_o_oraculo_nos_tres_canais() -> None:
    case = "tests/cases/int_division.lx"
    thir = _cli("run", "--engine=thir", case)
    oracle = run_cli("--interpret", case)

    assert (thir.returncode, thir.stdout, thir.stderr) == (
        oracle.returncode,
        oracle.stdout,
        oracle.stderr,
    )


@requires_toolchain
def test_engine_thir_reproduz_erro_de_runtime_com_exit_70() -> None:
    case = "tests/cases/errors/division_by_zero.lx"
    thir = _cli("run", "--engine=thir", case)
    oracle = run_cli("--interpret", case)

    assert thir.returncode == 70
    assert (thir.stdout, thir.stderr) == (oracle.stdout, oracle.stderr)


@requires_toolchain
def test_engine_thir_recusa_antes_da_toolchain() -> None:
    """Um erro de check sai 65 com o diagnóstico, sem o avaliador entrar em cena."""
    thir = _cli("run", "--engine=thir", "tests/cases/errors/any_call.lx")

    assert thir.returncode == 65
    assert thir.stdout == ""
    assert "Can't call a value of type `Any`" in thir.stderr


@requires_toolchain
def test_keep_thir_grava_o_payload_e_mantem_a_saida(tmp_path: Path) -> None:
    case = "tests/cases/int_division.lx"
    payload = tmp_path / "payload.json"
    thir = _cli("run", "--engine=thir", "--keep-thir", str(payload), case)
    oracle = run_cli("--interpret", case)

    assert (thir.returncode, thir.stdout, thir.stderr) == (
        oracle.returncode,
        oracle.stdout,
        oracle.stderr,
    )
    document = json.loads(payload.read_text(encoding="utf-8"))
    assert document["k"] == "TModule"
    assert document["schema_version"] == 1
    # O caminho de exibição do payload é o do programa, nunca o do temporário (I3).
    assert document["source_path"] == case


def test_flags_do_engine_sao_explicitas(tmp_path: Path) -> None:
    case = "tests/cases/int_division.lx"
    cases = [
        (("run", "--engine=thir", "--json", case), "--engine=thir does not support --json"),
        (("run", "--engine=thir", "--debug", case), "--engine=thir does not support --debug"),
        (("run", "--engine=native", "--json", case), "--engine=native cannot be combined"),
        (
            ("run", "--engine=thir", "--max-heap", "64M", case),
            "--max-heap requires --engine=native",
        ),
        (("run", "--interpret", "--engine=tree", case), "cannot be combined with --engine"),
        (("run", "--keep-thir", str(tmp_path / "p.json"), case), "--keep-thir requires"),
        (("run", "--engine=tree", "--keep-thir", str(tmp_path / "p.json"), case), "--keep-thir"),
    ]
    for argv, expected in cases:
        result = run_cli(*argv)
        assert result.returncode == 2, argv
        assert expected in result.stderr, (argv, result.stderr)


def test_payload_temporario_e_0600_e_canonical() -> None:
    case = "tests/cases/int_division.lx"
    lox = Loxia(check_on_run=False)
    lox.use_file(case, module_root=Path(case).resolve().parent)
    args = argparse.Namespace(keep_thir=None)

    payload = _thir_payload(lox, args, Path(case).read_text(encoding="utf-8"))
    assert payload is not None
    try:
        mode = payload.stat().st_mode & 0o777
        assert mode == 0o600, oct(mode)
        document = json.loads(payload.read_text(encoding="utf-8"))
        assert document["k"] == "TModule"
        assert "\n" not in payload.read_text(encoding="utf-8"), "payload deve ser canonical"
    finally:
        payload.unlink(missing_ok=True)
