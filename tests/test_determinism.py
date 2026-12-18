# SPDX-License-Identifier: MIT OR Apache-2.0
"""Portão do invariante I3 (ADR-0014): mesma entrada ⇒ mesmos bytes.

A garantia de determinismo observável é parte da identidade da linguagem — não é
"nice to have". Este teste roda o CLI de verdade em subprocesso, com
`PYTHONHASHSEED` diferentes, e exige **igualdade byte a byte** de stdout, stderr e
exit code. Qualquer vazamento de ordem de hash, endereço, timestamp, PID ou
caminho absoluto quebra aqui, e não no usuário.

Ver `docs/spec/garantias.md` (I3) e `docs/adr/0014-identidade-e-invariantes.md`.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ENTRYPOINT = ROOT / "main.py"
TIMEOUT_SECONDS = 30

# Caminhos relativos: se um caminho absoluto vazar para a saída, ele aparece aqui.
CASES = [
    "examples/classes.lx",
    "examples/closures.lx",
    "examples/fib.lx",
    "examples/fizzbuzz.lx",
    "examples/primes.lx",
    "examples/quicksort.lx",
    "tests/cases/class_fields.lx",
    "tests/cases/for_in.lx",
    "tests/cases/inheritance.lx",
    "tests/cases/interpolation.lx",
    "tests/cases/list_iteration.lx",
    "tests/cases/list_stringify.lx",
    "tests/cases/map_iteration.lx",
    "tests/cases/map_stringify.lx",
    "tests/cases/nil_aware.lx",
    "tests/cases/str_repr.lx",
    "tests/cases/strings.lx",
    "tests/cases/typed_functions.lx",
    "tests/cases/errors/undefined_variable.lx",
    "tests/cases/errors/type_mismatch_add.lx",
    "tests/cases/errors/division_by_zero.lx",
]

# Sementes diferentes: ordem de `set`/`dict` sobre strings muda com o hash.
SEEDS = ("0", "12345")

VOLATILE = [
    (re.compile(r"0x[0-9a-fA-F]{6,}"), "endereço de memória"),
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-"), "UUID"),
    (re.compile(r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}"), "timestamp ISO"),
    (re.compile(r"\b(?:pid|PID)\s*[=:]\s*\d+"), "PID"),
]


def run_cli(path: str, seed: str, *flags: str) -> subprocess.CompletedProcess[bytes]:
    env = dict(os.environ, PYTHONHASHSEED=seed)
    return subprocess.run(
        [sys.executable, str(ENTRYPOINT), "--engine=tree", *flags, path],
        cwd=ROOT,
        env=env,
        capture_output=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )


def assert_deterministic(path: str, *flags: str) -> subprocess.CompletedProcess[bytes]:
    first = run_cli(path, SEEDS[0], *flags)
    second = run_cli(path, SEEDS[1], *flags)

    assert first.returncode == second.returncode, (
        f"{path} {flags}: exit code mudou entre execuções "
        f"({first.returncode} vs {second.returncode})"
    )
    assert first.stdout == second.stdout, (
        f"{path} {flags}: stdout não é determinístico\n"
        f"seed=0:     {first.stdout!r}\nseed=12345: {second.stdout!r}"
    )
    assert first.stderr == second.stderr, (
        f"{path} {flags}: stderr não é determinístico\n"
        f"seed=0:     {first.stderr!r}\nseed=12345: {second.stderr!r}"
    )

    return first


def assert_no_volatile_output(path: str, result: subprocess.CompletedProcess[bytes]) -> None:
    text = (result.stdout + result.stderr).decode("utf-8", errors="replace")

    for pattern, kind in VOLATILE:
        assert not pattern.search(text), f"{path}: {kind} vazou para a saída:\n{text}"

    assert str(ROOT) not in text, f"{path}: caminho absoluto vazou para a saída:\n{text}"


@pytest.mark.parametrize("path", CASES)
def test_execution_is_byte_identical_across_hash_seeds(path: str) -> None:
    result = assert_deterministic(path)
    assert_no_volatile_output(path, result)


@pytest.mark.parametrize("path", CASES)
def test_check_output_is_deterministic(path: str) -> None:
    result = assert_deterministic(path, "--check")
    assert_no_volatile_output(path, result)


@pytest.mark.parametrize("path", ["tests/cases/typed_functions.lx", "examples/classes.lx"])
def test_dump_ast_is_deterministic(path: str) -> None:
    result = assert_deterministic(path, "--dump-ast")
    assert_no_volatile_output(path, result)


def test_same_script_twice_is_byte_identical_even_with_different_cwd() -> None:
    """O caminho absoluto de execução não pode influenciar o resultado (I3)."""
    path = "examples/fib.lx"
    from_root = run_cli(path, SEEDS[0])

    process = subprocess.run(
        [sys.executable, str(ENTRYPOINT), "--engine=tree", str(ROOT / path)],
        cwd=ROOT / "examples",
        env=dict(os.environ, PYTHONHASHSEED=SEEDS[0]),
        capture_output=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )

    assert (process.returncode, process.stdout) == (from_root.returncode, from_root.stdout)
    assert str(ROOT) not in (process.stdout + process.stderr).decode("utf-8", errors="replace")


DIAGNOSTIC_CASES = [
    "tests/cases/errors/redeclaration.lx",
    "tests/cases/errors/undefined_variable.lx",
]


@pytest.mark.parametrize("path", DIAGNOSTIC_CASES)
def test_short_diagnostics_are_deterministic(path: str) -> None:
    result = assert_deterministic(path, "--error-format=short")
    assert_no_volatile_output(path, result)


@pytest.mark.parametrize("path", DIAGNOSTIC_CASES)
def test_json_diagnostics_are_deterministic_on_check(path: str) -> None:
    result = assert_deterministic(path, "--check", "--error-format=json")
    assert_no_volatile_output(path, result)


@pytest.mark.parametrize("path", ["tests/cases/errors/undefined_variable.lx"])
def test_json_runtime_diagnostics_are_deterministic(path: str) -> None:
    result = assert_deterministic(path, "--error-format=json")
    assert_no_volatile_output(path, result)


def test_color_always_is_byte_identical() -> None:
    path = "tests/cases/errors/redeclaration.lx"
    result = assert_deterministic(path, "--color=always")
    assert "\x1b[" in result.stderr.decode("utf-8")


def test_diagnostico_nao_depende_do_cwd(tmp_path: Path) -> None:
    """I3: o mesmo arquivo absoluto deve gerar os mesmos bytes em CWDs diferentes."""
    script = tmp_path / "erro.lx"
    script.write_text("print(1 // 0)\n", encoding="utf-8")

    env = dict(os.environ, PYTHONHASHSEED="0")
    from_root = subprocess.run(
        [sys.executable, str(ENTRYPOINT), "--engine=tree", str(script)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )
    from_elsewhere = subprocess.run(
        [sys.executable, str(ENTRYPOINT), "--engine=tree", str(script)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )

    assert from_root.returncode == from_elsewhere.returncode
    assert from_root.stdout == from_elsewhere.stdout
    assert from_root.stderr == from_elsewhere.stderr


def test_arquivo_inexistente_nao_vaza_caminho_absoluto() -> None:
    missing = ROOT / "tests" / "nao_existe_de_verdade.lx"
    result = subprocess.run(
        [sys.executable, str(ENTRYPOINT), str(missing)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )

    assert result.returncode == 66
    assert str(ROOT) not in result.stderr
    assert "tests/nao_existe_de_verdade.lx" in result.stderr


def test_emit_ll_nao_depende_do_cwd(tmp_path: Path) -> None:
    """O caminho embutido no IR não pode mudar com o CWD de build (I3)."""
    script = tmp_path / "um.lx"
    script.write_text("print(1)\n", encoding="utf-8")
    first = tmp_path / "root.ll"
    second = tmp_path / "sub.ll"
    env = dict(os.environ, PYTHONHASHSEED="0")

    from_root = subprocess.run(
        [
            sys.executable,
            str(ENTRYPOINT),
            "--emit=ll",
            "-o",
            str(first),
            str(script),
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )
    from_sub = subprocess.run(
        [
            sys.executable,
            str(ENTRYPOINT),
            "--emit=ll",
            "-o",
            str(second),
            str(script),
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )

    assert from_root.returncode == 0, from_root.stderr
    assert from_sub.returncode == 0, from_sub.stderr
    assert first.read_bytes() == second.read_bytes()


C_EMISSION_CASES = [
    "examples/fizzbuzz.lx",
    "tests/cases/class_fields.lx",
    "tests/cases/map_iteration.lx",
    "tests/cases/std_sets.lx",
    "tests/cases/native_module_value.lx",
    "tests/cases/bytes/bytes_method_value.lx",
    "tests/cases/container_method_values.lx",
]

C_DISPLAY_CASES = [
    "tests/cases/native_module_value.lx",
    "tests/cases/bytes/bytes_method_value.lx",
    "tests/cases/container_method_values.lx",
]

C_RUNTIME_DETERMINISM_CASES = [
    "tests/cases/map_iteration.lx",
    "tests/cases/std_sets.lx",
]


def _require_c_toolchain() -> None:
    from tests.thir_support import missing_toolchain

    missing = missing_toolchain()
    if missing is not None:
        pytest.skip(missing)


def _emit_c(path: Path | str, seed: str, cwd: Path = ROOT) -> subprocess.CompletedProcess[bytes]:
    env = dict(os.environ, PYTHONHASHSEED=seed)
    return subprocess.run(
        [sys.executable, str(ENTRYPOINT), "build", "--emit=c", str(path)],
        cwd=cwd,
        env=env,
        capture_output=True,
        timeout=120,
        check=False,
    )


@pytest.mark.backend
@pytest.mark.parametrize("path", C_EMISSION_CASES)
def test_emissao_c_e_deterministica_entre_hash_seeds(path: str) -> None:
    """I3 no caminho C: a emissão é igual byte a byte com `PYTHONHASHSEED` diferentes."""
    _require_c_toolchain()

    first = _emit_c(path, SEEDS[0])
    second = _emit_c(path, SEEDS[1])

    assert first.returncode == second.returncode == 0, first.stderr
    assert first.stdout == second.stdout
    assert first.stderr == second.stderr
    assert str(ROOT) not in (first.stdout + first.stderr).decode("utf-8")


@pytest.mark.backend
def test_emissao_c_nao_depende_do_cwd(tmp_path: Path) -> None:
    """I3: o C emitido não muda com o CWD nem vaza o caminho absoluto."""
    _require_c_toolchain()
    script = tmp_path / "um.lx"
    script.write_text("print(1)\n", encoding="utf-8")

    from_root = _emit_c(script, SEEDS[0], cwd=ROOT)
    from_elsewhere = _emit_c(script, SEEDS[0], cwd=tmp_path)

    assert from_root.returncode == from_elsewhere.returncode == 0, from_root.stderr
    assert from_root.stdout == from_elsewhere.stdout
    text = from_root.stdout.decode("utf-8")
    assert str(ROOT) not in text
    assert str(tmp_path) not in text


@pytest.mark.backend
@pytest.mark.parametrize("path", C_DISPLAY_CASES)
def test_display_c_sem_endereco_e_deterministico(path: str, tmp_path: Path) -> None:
    """I3: módulo nativo/method value imprimem o display fixo, não um endereço."""
    _require_c_toolchain()
    from tests.c_backend_harness import Toolchain

    built = _emit_c(path, SEEDS[0])
    assert built.returncode == 0, built.stderr
    binary = Toolchain(tmp_path).build(built.stdout.decode("utf-8"), "-O2")

    def run(seed: str) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(
            [str(binary)],
            input=b"",
            env=dict(os.environ, PYTHONHASHSEED=seed),
            capture_output=True,
            timeout=TIMEOUT_SECONDS,
            check=False,
        )

    first = run(SEEDS[0])
    second = run(SEEDS[1])
    assert (first.stdout, first.stderr, first.returncode) == (
        second.stdout,
        second.stderr,
        second.returncode,
    )
    text = (first.stdout + first.stderr).decode("utf-8", errors="replace")
    assert str(ROOT) not in text
    assert re.search(r"0x[0-9a-fA-F]{10,}", text) is None, text
    if "native_module_value" in path:
        assert "<native module digest>" in text
    else:
        assert "<native fn>" in text


@pytest.mark.backend
def test_binario_c_e_repetivel_e_ignora_pythonhashseed(tmp_path: Path) -> None:
    """I3: o binário C não lê `PYTHONHASHSEED` e repete os mesmos bytes.

    A emissão entre seeds está nos testes de emissão (incluindo `std_sets.lx`);
    aqui a mesma emissão vira um binário e roda duas vezes com seeds diferentes,
    provando que a ordem/PID/endereço do runtime não depende do ambiente do Python.
    """
    _require_c_toolchain()
    from tests.c_backend_harness import Toolchain

    toolchain = Toolchain(tmp_path)
    for path in C_RUNTIME_DETERMINISM_CASES:
        built = _emit_c(path, SEEDS[0])
        assert built.returncode == 0, (path, built.stderr)
        binary = toolchain.build(built.stdout.decode("utf-8"), "-O2")
        results = []
        for seed in SEEDS:
            results.append(
                subprocess.run(
                    [str(binary)],
                    input=b"",
                    env=dict(os.environ, PYTHONHASHSEED=seed),
                    capture_output=True,
                    timeout=TIMEOUT_SECONDS,
                    check=False,
                )
            )
        first, second = results
        assert (first.stdout, first.stderr, first.returncode) == (
            second.stdout,
            second.stderr,
            second.returncode,
        ), path
        text = (first.stdout + first.stderr).decode("utf-8", errors="replace")
        assert str(ROOT) not in text
