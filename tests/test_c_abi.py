# SPDX-License-Identifier: MIT OR Apache-2.0
"""ABI do compilador F4: tabela gerada, asserts vivos e selftest do modelo.

O header é a fonte única (ADR-0171 §2). O teste de perturbação prova que o
`_Static_assert` do C gerado não é decoração: mudar um campo de `LoxStr` numa cópia
isolada do header tem de quebrar a compilação.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
from pathlib import Path

import pytest

from loxia_core.native_build import compiler_binary
from tools import c_abi

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "runtime"
SOURCE = ROOT / "loxia_core" / "c_backend" / "abi_gen.lx"


def _skip_or_fail(reason: str) -> None:
    if os.environ.get("LOX_REQUIRE_LLVM") == "1":
        pytest.fail(reason, pytrace=False)
    pytest.skip(reason)


def _compiler() -> str:
    found = compiler_binary()
    if found is None:
        _skip_or_fail("nenhum compilador C encontrado (cc, clang ou gcc)")
        raise AssertionError("unreachable")
    return found


def _compile(compiler: str, source: Path, includes: list[Path]) -> subprocess.CompletedProcess[str]:
    command = [compiler, "-std=c11", "-fsyntax-only"]
    for include in includes:
        command.extend(("-I", str(include)))
    command.append(str(source))
    return subprocess.run(command, capture_output=True, text=True, check=False)


@pytest.mark.backend
def test_abi_gen_esta_atualizado() -> None:
    compiler = _compiler()
    try:
        expected = c_abi.generated(compiler)
    except c_abi.ToolchainMissing as error:
        _skip_or_fail(f"ABI do F4 indisponível: {error}")
        return

    assert SOURCE.exists(), "rode `make c-abi`"
    assert SOURCE.read_text(encoding="utf-8") == expected, "rode `make c-abi`"


@pytest.mark.backend
def test_asserts_do_c_gerado_aparecem() -> None:
    from tests.c_backend_harness import emit

    result = emit(ROOT / "tests" / "cases" / "comments.lx")

    assert result.returncode == 0, result.stderr
    assert '_Static_assert(sizeof(LoxStr) == (size_t)56, "ABI: sizeof(LoxStr)");' in result.stdout
    assert "offsetof(LoxTryFrame, handler_stack)" in result.stdout
    assert "ABI: instance.header" in result.stdout


@pytest.mark.backend
def test_header_perturbado_quebra_o_assert(tmp_path: Path) -> None:
    compiler = _compiler()
    try:
        measured = c_abi.measure(compiler)
    except c_abi.ToolchainMissing as error:
        _skip_or_fail(f"ABI do F4 indisponível: {error}")
        return
    lines = c_abi.asserts(measured)
    source = tmp_path / "abi_probe.c"
    source.write_text(
        '#include "lox_runtime.h"\n' + "\n".join(lines) + "\nint main(void) { return 0; }\n",
        encoding="utf-8",
    )

    good = _compile(compiler, source, [RUNTIME])
    assert good.returncode == 0, good.stderr

    perturbed = tmp_path / "perturbed"
    perturbed.mkdir()
    text = (RUNTIME / "lox_runtime.h").read_text(encoding="utf-8")
    marker = "typedef struct LoxStr {\n"
    assert marker in text
    text = text.replace(marker, marker + "    int64_t abi_probe_extra;\n", 1)
    (perturbed / "lox_runtime.h").write_text(text, encoding="utf-8")

    broken = _compile(compiler, source, [perturbed, RUNTIME])
    assert broken.returncode != 0
    assert "ABI: sizeof(LoxStr)" in broken.stderr


@pytest.mark.backend
def test_selftest_do_modelo() -> None:
    if importlib.util.find_spec("llvmlite") is None:
        _skip_or_fail("llvmlite não instalado; rode `uv sync --extra llvm`")
    from loxia import c_backend

    binary = c_backend.Compiler().ensure()
    assert binary is not None
    result = subprocess.run(
        [str(binary), "--selftest"], capture_output=True, text=True, check=False
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
