# SPDX-License-Identifier: MIT OR Apache-2.0
"""`build --emit=c`: o pipe da S1 — payload, driver, cache e recusa (ADR-0171/ADR-0173).

O compilador é um binário em Loxia: o contrato observável (três canais, exit 65, envelope)
só existe num processo de verdade, então os casos de ponta a ponta rodam por `subprocess`.
A S1 não emite C — todo módulo é `E4001`, e o teste fixa exatamente isso para a cobertura
não poder "subir" por acidente antes do S2.

O driver (cache, exit code do compilador, canal de diagnóstico do stage0) é exercitado
in-process, sem toolchain, para o job Unit do CI cobrir a lógica que não depende de linkar.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from loxia import c_backend
from tests.inprocess import run_cli
from tests.thir_support import missing_toolchain

ROOT = Path(__file__).resolve().parents[1]
ENTRYPOINT = ROOT / "main.py"

_MISSING_TOOLCHAIN: str | None = missing_toolchain()


@pytest.fixture
def toolchain() -> None:
    """Toolchain nativa: skip sem ela, falha quando o job a exige (policy do backend)."""
    if _MISSING_TOOLCHAIN is None:
        return
    if os.environ.get("LOX_REQUIRE_LLVM") == "1":
        pytest.fail(_MISSING_TOOLCHAIN, pytrace=False)
    pytest.skip(_MISSING_TOOLCHAIN)


def _cli(
    *args: str, timeout: int = 180, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """CLI num processo real: o compilador é um filho e escreve nos fds do processo."""
    child_env = None
    if env is not None:
        child_env = dict(os.environ)
        child_env.update(env)
    return subprocess.run(
        [sys.executable, str(ENTRYPOINT), *args],
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=timeout,
        env=child_env,
        check=False,
    )


def _program(tmp_path: Path) -> Path:
    program = tmp_path / "prog.lx"
    program.write_text("print(1 + 2)\n", encoding="utf-8")
    return program


@pytest.mark.backend
def test_emit_c_recusa_todo_modulo_com_e4001(tmp_path: Path, toolchain: None) -> None:
    program = _program(tmp_path)

    result = _cli("build", "--emit=c", str(program))

    assert result.returncode == 65
    assert result.stdout == ""
    assert result.stderr == "error[E4001]: not supported by the backend yet.\n"
    # A S1 não escreve C: nenhum artefato nasce de uma recusa.
    assert not (tmp_path / "prog.c").exists()


@pytest.mark.backend
def test_emit_c_legado_tambem_recusa(tmp_path: Path, toolchain: None) -> None:
    """O modo compatível (`loxia --emit=c prog.lx`) roteia para o mesmo caminho."""
    program = _program(tmp_path)

    result = _cli("--emit=c", str(program))

    assert result.returncode == 65
    assert result.stderr == "error[E4001]: not supported by the backend yet.\n"


@pytest.mark.backend
def test_emit_c_json_tem_envelope_v2_e_sem_span(tmp_path: Path, toolchain: None) -> None:
    program = _program(tmp_path)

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
def test_emit_c_json_lines_tem_os_tres_eventos(tmp_path: Path, toolchain: None) -> None:
    program = _program(tmp_path)

    result = _cli("build", "--emit=c", "--json-lines", str(program))

    assert result.returncode == 65
    events = [json.loads(line) for line in result.stderr.splitlines() if line.strip()]
    assert [event["event"] for event in events] == ["start", "diagnostic", "summary"]
    assert events[0]["command"] == "build"
    assert events[1]["code"] == "E4001"
    assert events[2]["exit_code"] == 65


@pytest.mark.backend
def test_emit_c_short_nao_imprime_help(tmp_path: Path, toolchain: None) -> None:
    program = _program(tmp_path)

    result = _cli("build", "--emit=c", "--error-format=short", str(program))

    assert result.returncode == 65
    assert result.stderr == "error[E4001]: not supported by the backend yet.\n"


@pytest.mark.backend
def test_falha_do_stage0_mantem_o_canal_json(tmp_path: Path, toolchain: None) -> None:
    """`CC=/bin/false` derruba o build do compilador: stderr tem que ser UM envelope."""
    program = _program(tmp_path)

    result = _cli("build", "--emit=c", "--json", str(program), env={"CC": "/bin/false"})

    assert result.returncode == 65
    envelope: dict[str, Any] = json.loads(result.stderr)
    assert envelope["success"] is False
    assert envelope["diagnostics"], "the stage0 failure must reach the envelope"
    assert envelope["diagnostics"][0]["code"].startswith("E4")


def test_recusa_de_check_vem_antes_do_compilador(tmp_path: Path) -> None:
    """`--check` limpo é a entrada: um erro de tipo morre no CLI, não vira E4001."""
    program = tmp_path / "prog.lx"
    program.write_text('val x: Int = "s"\n', encoding="utf-8")

    result = _cli("build", "--emit=c", str(program))

    assert result.returncode == 65
    assert "E3001" in result.stderr
    assert "E4001" not in result.stderr


@pytest.mark.backend
def test_emit_c_e_deterministico(tmp_path: Path, toolchain: None) -> None:
    program = _program(tmp_path)

    first = _cli("build", "--emit=c", "--json", str(program))
    second = _cli("build", "--emit=c", "--json", str(program))

    assert first.returncode == second.returncode == 65
    assert first.stderr == second.stderr
    assert first.stdout == second.stdout == ""


def test_emit_c_recusa_output_antes_do_s2(tmp_path: Path) -> None:
    """`-o` sem emissor é recusa de argparse: roda no job Unit, sem toolchain."""
    program = _program(tmp_path)

    result = _cli("build", "--emit=c", "-o", str(tmp_path / "out.c"), str(program))

    assert result.returncode == 2
    assert "requires the C emitter (S2)" in result.stderr
    assert not (tmp_path / "out.c").exists()


def test_emit_c_legado_recusa_output_e_debug(tmp_path: Path) -> None:
    program = _program(tmp_path)
    out = tmp_path / "out.c"

    with_output = _cli("--emit=c", "-o", str(out), str(program))
    with_debug = _cli("--emit=c", "--debug", str(program))

    assert with_output.returncode == 2
    assert "requires the C emitter (S2)" in with_output.stderr
    assert with_debug.returncode == 2
    assert "--debug is not supported by --emit=c yet" in with_debug.stderr
    assert not out.exists()


@pytest.mark.backend
def test_payload_contrato_e4002(tmp_path: Path, toolchain: None) -> None:
    """Payload truncado, não-objeto, não-módulo ou schema errado é E4002, nunca crash."""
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
def test_sem_payload_e_e4002(tmp_path: Path, toolchain: None) -> None:
    binary = c_backend.Compiler().ensure()
    assert binary is not None

    result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=60, check=False)

    assert result.returncode == 65
    assert result.stderr == "error[E4002]: the C compiler needs a THIR payload path.\n"


@pytest.mark.backend
def test_cache_do_compilador_e_por_closure(
    tmp_path: Path, toolchain: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Dois compiladores (mesmo fonte) reusam um binário: a chave nunca é o programa."""
    monkeypatch.setenv("LOX_BUILD_CACHE", str(tmp_path / "cache"))

    first = c_backend.Compiler().ensure()
    second = c_backend.Compiler().ensure()

    assert first is not None
    assert first == second
    binaries = [path for path in (tmp_path / "cache" / "c-backend").rglob("*") if path.is_file()]
    assert len(binaries) == 1, binaries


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
    program = _program(tmp_path)
    helper = _exit_helper(tmp_path, 7)
    monkeypatch.setattr(c_backend.Compiler, "ensure", lambda self: helper)

    result = run_cli("build", "--emit=c", str(program))

    assert result.returncode == 7
    assert result.stderr == ""


@pytest.mark.skipif(os.name != "posix", reason="precisa de um helper POSIX")
def test_sucesso_sem_c_e_erro_interno(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """S1 não emite: um compilador que diz "ok" sem C é falha de contrato, não build verde."""
    program = _program(tmp_path)
    helper = _exit_helper(tmp_path, 0)
    monkeypatch.setattr(c_backend.Compiler, "ensure", lambda self: helper)

    result = run_cli("build", "--emit=c", str(program))

    assert result.returncode == 65
    assert "reported success without emitting C" in result.stderr


@pytest.mark.skipif(os.name != "posix", reason="precisa de um helper POSIX")
def test_compilador_que_nao_executa_e_erro_interno(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    program = _program(tmp_path)
    missing = tmp_path / "nao-existe"
    monkeypatch.setattr(c_backend.Compiler, "ensure", lambda self: missing)

    result = run_cli("build", "--emit=c", str(program))

    assert result.returncode == 65
    assert "cannot execute the C compiler" in result.stderr
