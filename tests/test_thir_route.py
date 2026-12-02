# SPDX-License-Identifier: MIT OR Apache-2.0
"""`--engine` e a rota THIR sem toolchain: flags, payload e o encanamento do `_run_thir`.

Esta suíte **não** é `backend`: ela cobre `loxia/cli_args.py` e `loxia/cli_commands.py` com
um avaliador falso, para o ratchet de cobertura do job Unit (que exclui `-m backend`) ver o
código novo. O smoke de três canais com o binário de verdade vive em `test_thir_cli.py`.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import pytest

import loxia.thir_eval as thir_eval_module
from loxia.cli_args import _build_subcommand_parser, _validate_engine
from loxia.cli_commands import _thir_payload
from loxia.engine import Loxia
from tests.inprocess import run_cli
from tests.thir_support import missing_toolchain

ROOT = Path(__file__).resolve().parents[1]
CASE = "tests/cases/int_division.lx"


class _FakeEvaluator:
    """Avaliador de mentira: o teste controla o binário e a ausência de toolchain."""

    def __init__(self, binary: Path | None, missing: bool = False) -> None:
        self._binary = binary
        self._missing = missing

    def ensure(self) -> Path | None:
        return self._binary

    def toolchain_missing(self) -> bool:
        return self._missing


def _fake_binary(tmp_path: Path) -> Path:
    """Executável que grava payload, modo e argv num prefixo de `THIR_STUB_OUT`."""
    script = tmp_path / "fake-thir-eval"
    script.write_text(
        "#!"
        + sys.executable
        + "\n"
        + "import os, pathlib, sys\n"
        + "args = sys.argv[1:]\n"
        + "sandbox = bool(args) and args[0] == '--sandbox'\n"
        + "offset = 2 if sandbox else 1\n"
        + "payload = pathlib.Path(args[offset - 1])\n"
        + "out = pathlib.Path(os.environ['THIR_STUB_OUT'])\n"
        + "out.with_suffix('.path').write_text(str(payload), encoding='utf-8')\n"
        + "out.with_suffix('.mode').write_text(oct(payload.stat().st_mode & 0o777), encoding='utf-8')\n"
        + "out.with_suffix('.payload').write_text(payload.read_text(encoding='utf-8'), encoding='utf-8')\n"
        + "out.with_suffix('.args').write_text('\\n'.join(args[offset:]), encoding='utf-8')\n"
        + "out.with_suffix('.sandbox').write_text('1' if sandbox else '', encoding='utf-8')\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    return script


def _process(*argv: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "main.py"), *argv],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_flags_do_engine_sao_explicitas(tmp_path: Path) -> None:
    keep = str(tmp_path / "p.json")
    cases = [
        (
            ("run", "--engine=thir", "--debug", CASE),
            "--debug requires the compiled engine",
        ),
        (
            ("run", "--engine=native", "--json", CASE),
            "--engine=native cannot be combined",
        ),
        (
            ("run", "--engine=thir", "--max-heap", "64M", CASE),
            "--max-heap requires --engine=native",
        ),
        (
            ("run", "--engine=tree", "--no-cache", CASE),
            "--no-cache requires --engine=native",
        ),
        (
            ("run", "--engine=tree", "--max-heap", "64M", CASE),
            "--max-heap requires --engine=native",
        ),
        (
            ("build", "--emit=thir", "--max-heap", "64M", CASE),
            "--max-heap requires --emit=exe",
        ),
        (
            ("run", "--interpret", "--engine=tree", CASE),
            "cannot be combined with --engine",
        ),
        (("run", "--keep-thir", keep, CASE), "--keep-thir requires"),
        (("run", "--engine=tree", "--keep-thir", keep, CASE), "--keep-thir"),
        (("run", "--engine=bogus", CASE), "invalid choice"),
        (("--engine=thir", "--check", CASE), "only supported by run"),
    ]
    for argv, expected in cases:
        result = run_cli(*argv)
        assert result.returncode == 2, (argv, result.stdout, result.stderr)
        assert expected in result.stderr, (argv, result.stderr)


def test_payload_temporario_e_0600_e_canonical() -> None:
    lox = Loxia(check_on_run=False)
    lox.use_file(CASE, module_root=Path(CASE).resolve().parent)
    args = argparse.Namespace(keep_thir=None)

    payload = _thir_payload(lox, args, Path(CASE).read_text(encoding="utf-8"))
    assert payload is not None
    try:
        mode = payload.stat().st_mode & 0o777
        assert mode == 0o600, oct(mode)
        document = json.loads(payload.read_text(encoding="utf-8"))
        assert document["k"] == "TModule"
        assert "\n" not in payload.read_text(encoding="utf-8"), "payload deve ser canonical"
    finally:
        payload.unlink(missing_ok=True)


def test_engine_thir_recusa_antes_da_toolchain() -> None:
    """Um erro de check sai 65 com o diagnóstico, sem o avaliador entrar em cena."""
    thir = run_cli("run", "--engine=thir", "tests/cases/errors/any_call.lx")

    assert thir.returncode == 65
    assert thir.stdout == ""
    assert "Can't call a value of type `Any`" in thir.stderr


def test_engine_tree_executa_o_tree_walk() -> None:
    oracle = run_cli("--engine=tree", CASE)
    subcommand = run_cli("run", "--engine=tree", CASE)

    assert (subcommand.returncode, subcommand.stdout, subcommand.stderr) == (
        oracle.returncode,
        oracle.stdout,
        oracle.stderr,
    )


def test_interpret_e_o_avaliador_thir() -> None:
    """G3: `--interpret` deixou de ser o tree-walk; é o avaliador THIR."""
    if missing_toolchain() is not None:
        pytest.skip("needs the native toolchain")
    interpret = _process("--interpret", CASE)
    thir = _process("run", "--engine=thir", CASE)
    tree = _process("--engine=tree", CASE)

    assert (interpret.returncode, interpret.stdout, interpret.stderr) == (
        thir.returncode,
        thir.stdout,
        thir.stderr,
    )
    assert interpret.stdout == tree.stdout


def test_run_thir_com_avaliador_falso(tmp_path: Path, monkeypatch: Any) -> None:
    out = tmp_path / "trace"
    binary = _fake_binary(tmp_path)
    monkeypatch.setenv("THIR_STUB_OUT", str(out))
    monkeypatch.setattr(thir_eval_module, "Evaluator", lambda: _FakeEvaluator(binary))

    result = run_cli("run", "--engine=thir", CASE)

    assert result.returncode == 0, result.stderr
    recorded = Path(out.with_suffix(".path").read_text(encoding="utf-8"))
    assert not recorded.exists(), "o payload temporário deve ser apagado"
    assert out.with_suffix(".mode").read_text(encoding="utf-8") == "0o600"
    document = json.loads(out.with_suffix(".payload").read_text(encoding="utf-8"))
    assert document["k"] == "TModule"
    assert out.with_suffix(".args").read_text(encoding="utf-8") == ""


def test_run_thir_sandbox_chega_ao_avaliador(tmp_path: Path, monkeypatch: Any) -> None:
    out = tmp_path / "trace"
    binary = _fake_binary(tmp_path)
    monkeypatch.setenv("THIR_STUB_OUT", str(out))
    monkeypatch.setattr(thir_eval_module, "Evaluator", lambda: _FakeEvaluator(binary))

    result = run_cli("run", "--engine=thir", "--sandbox", CASE)

    assert result.returncode == 0, result.stderr
    assert out.with_suffix(".sandbox").read_text(encoding="utf-8") == "1"


def test_run_thir_nao_le_sandbox_do_ambiente(tmp_path: Path, monkeypatch: Any) -> None:
    out = tmp_path / "trace"
    binary = _fake_binary(tmp_path)
    monkeypatch.setenv("THIR_STUB_OUT", str(out))
    monkeypatch.setenv("LOX_THIR_SANDBOX", "1")
    monkeypatch.setattr(thir_eval_module, "Evaluator", lambda: _FakeEvaluator(binary))

    result = run_cli("run", "--engine=thir", CASE)

    assert result.returncode == 0, result.stderr
    assert out.with_suffix(".sandbox").read_text(encoding="utf-8") == ""


def test_run_thir_com_keep_thir(tmp_path: Path, monkeypatch: Any) -> None:
    out = tmp_path / "trace"
    kept = tmp_path / "kept.json"
    binary = _fake_binary(tmp_path)
    monkeypatch.setenv("THIR_STUB_OUT", str(out))
    monkeypatch.setattr(thir_eval_module, "Evaluator", lambda: _FakeEvaluator(binary))

    result = run_cli("run", "--engine=thir", "--keep-thir", str(kept), CASE)

    assert result.returncode == 0, result.stderr
    assert kept.is_file()
    assert json.loads(kept.read_text(encoding="utf-8"))["k"] == "TModule"
    assert out.with_suffix(".path").read_text(encoding="utf-8") == str(kept)


def test_run_thir_sem_toolchain_imprime_hint(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(thir_eval_module, "Evaluator", lambda: _FakeEvaluator(None, missing=True))

    result = run_cli("run", "--engine=thir", CASE)

    assert result.returncode == 65
    assert "--engine=tree" in result.stderr
    assert "Traceback" not in result.stderr


def test_run_thir_com_falha_de_build_sem_hint(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(thir_eval_module, "Evaluator", lambda: _FakeEvaluator(None, missing=False))

    result = run_cli("run", "--engine=thir", CASE)

    assert result.returncode == 65
    assert "--engine=tree" not in result.stderr
    assert "Traceback" not in result.stderr


def test_payload_write_error_nao_vaza_caminho(monkeypatch: Any) -> None:
    """Falha de escrita vira mensagem estável: nada de `/tmp/lox-thir-*` no stderr (I3)."""

    def broken_mkstemp(*args: Any, **kwargs: Any) -> Any:
        raise OSError(13, "Permission denied", "/tmp/lox-thir-abcdef.json")

    monkeypatch.setattr("tempfile.mkstemp", broken_mkstemp)
    result = run_cli("run", "--engine=thir", CASE)

    assert result.returncode == 65
    assert "Permission denied" in result.stderr
    assert "lox-thir-" not in result.stderr
    assert "/tmp/" not in result.stderr


def test_payload_interrompido_nao_deixa_temporario(tmp_path: Path, monkeypatch: Any) -> None:
    """KeyboardInterrupt no meio da escrita remove o temporário e propaga."""
    real_mkstemp = tempfile.mkstemp

    def local_mkstemp(*args: Any, **kwargs: Any) -> Any:
        kwargs["dir"] = tmp_path
        return real_mkstemp(*args, **kwargs)

    def interrupted_write(handle: int, data: bytes) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(tempfile, "mkstemp", local_mkstemp)
    monkeypatch.setattr(os, "write", interrupted_write)
    lox = Loxia(check_on_run=False)
    lox.use_file(CASE, module_root=Path(CASE).resolve().parent)

    with pytest.raises(KeyboardInterrupt):
        _thir_payload(lox, argparse.Namespace(keep_thir=None), Path(CASE).read_text())

    assert list(tmp_path.glob("lox-thir-*")) == []


def test_run_thir_sem_toolchain_json_tem_e4004(monkeypatch: Any) -> None:
    monkeypatch.setattr(thir_eval_module, "Evaluator", lambda: _FakeEvaluator(None, missing=True))

    result = run_cli("run", "--engine=thir", "--json", CASE)

    assert result.returncode == 65
    payload = json.loads(result.stderr)
    assert payload["engine"] == "thir"
    assert payload["diagnostics"][0]["code"] == "E4004"
    assert "--engine=tree" not in result.stderr


def test_run_thir_sem_registro_com_exit_65_vira_e4002(tmp_path: Path, monkeypatch: Any) -> None:
    binary = tmp_path / "silent-eval"
    binary.write_text("#!" + sys.executable + "\nimport sys\nsys.exit(65)\n", encoding="utf-8")
    binary.chmod(0o755)
    monkeypatch.setattr(thir_eval_module, "Evaluator", lambda: _FakeEvaluator(binary))

    result = run_cli("run", "--engine=thir", "--json", CASE)

    assert result.returncode == 65
    payload = json.loads(result.stderr)
    assert payload["diagnostics"][0]["code"] == "E4002"
    assert "without a diagnostic record" in payload["diagnostics"][0]["message"]


def test_validate_engine_aceita_native_sem_flags_interpretadas() -> None:
    args = argparse.Namespace(
        engine="native",
        keep_thir=None,
        interpret=False,
        debug=False,
        stdin=False,
        sandbox=False,
        json=False,
        json_lines=False,
        error_format="human",
        color="auto",
        max_heap=None,
        no_cache=False,
    )

    _validate_engine(args, _build_subcommand_parser("run"), command="run")
