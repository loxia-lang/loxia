# SPDX-License-Identifier: MIT OR Apache-2.0
"""Caminho C de produto (G3a, #648): dark launch de `exe`/`obj`.

O elemento default do CLI ainda é o lowering Python de referência (G3b troca). Estes
testes exercitam a API interna `backend="product"` do engine: THIR → compilador em
Loxia → C11 → `cc`, sem passar pelo lowering congelado e sem fallback quando o emissor
recusa.

Ficam majoritariamente no marker `backend`: o produto precisa de llvmlite (stage0),
libgc e um compilador C; o job Unit não os tem.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

from loxia.engine import PRODUCT_BACKEND, REFERENCE_BACKEND, Loxia
from tests.inprocess import run_cli
from tests.thir_support import missing_toolchain

ROOT = Path(__file__).resolve().parents[1]


def _toolchain() -> None:
    missing = missing_toolchain()
    if missing is None:
        return
    if os.environ.get("LOX_REQUIRE_LLVM") == "1":
        pytest.fail(missing, pytrace=False)
    pytest.skip(missing)


def _source(tmp_path: Path, text: str, name: str = "prog.lx") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def _product_build(
    tmp_path: Path,
    source: str,
    *,
    emit: str = "exe",
    output: Path | None = None,
    debug: bool = False,
    sandbox: bool = False,
    error_format: str = "human",
) -> tuple[bool, Path, Loxia]:
    script = _source(tmp_path, source)
    lox = Loxia(error_format=error_format, debug=debug, sandbox=sandbox)
    lox.use_file(script.name, module_root=tmp_path)
    target = output or tmp_path / ("prog.o" if emit == "obj" else "prog")
    ok = lox.build(
        source,
        emit=emit,
        output=target,
        stem="prog",
        warn_unused=False,
        sandbox=sandbox,
        backend="product",
    )
    return ok, target, lox


def _run_binary(binary: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(binary)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


@pytest.mark.backend
def test_produto_exe_bate_com_tree_e_obj_gera_objeto(tmp_path: Path) -> None:
    _toolchain()
    source = "fn soma(a: Int, b: Int) -> Int { return a + b }\nprint(soma(1, 2))\n"

    ok, binary, _lox = _product_build(tmp_path, source)
    assert ok
    assert binary.is_file()
    done = _run_binary(binary)
    tree = run_cli("--engine=tree", str(tmp_path / "prog.lx"), cwd=ROOT)
    assert (done.returncode, done.stdout, done.stderr) == (
        tree.returncode,
        tree.stdout,
        tree.stderr,
    )

    ok_obj, object_, _lox = _product_build(tmp_path, source, emit="obj")
    assert ok_obj
    assert object_.is_file()
    assert object_.stat().st_size > 0


@pytest.mark.backend
def test_produto_recusa_e4001_sem_fallback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _toolchain()
    source = """fn make() -> Int {
  class Box[T] {
    var value: T
    fn init(value: T) { this.value = value }
    fn get() -> T { return this.value }
  }
  return Box(7).get()
}
print(make())
"""

    ok, binary, _lox = _product_build(tmp_path, source)

    captured = capsys.readouterr()
    assert not ok
    assert not binary.exists(), "a recusa não pode deixar o binário (nem cair no Python)"
    assert "E4001" in captured.err


@pytest.mark.backend
def test_produto_json_tem_um_envelope_com_span(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _toolchain()
    source = """fn make() -> Int {
  class Box[T] {
    var value: T
    fn init(value: T) { this.value = value }
    fn get() -> T { return this.value }
  }
  return Box(7).get()
}
print(make())
"""

    ok, binary, _lox = _product_build(tmp_path, source, error_format="json")

    captured = capsys.readouterr()
    assert not ok
    assert not binary.exists()
    envelope = json.loads(captured.err)
    assert envelope["schema_version"] == 2
    assert envelope["success"] is False
    assert envelope["exit_code"] == 65
    assert envelope["diagnostics"][0]["code"] == "E4001"
    assert envelope["diagnostics"][0]["span"] is not None


@pytest.mark.backend
def test_produto_json_sucesso_emite_envelope(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _toolchain()
    ok, binary, _lox = _product_build(tmp_path, "print(1 + 2)\n", error_format="json")

    captured = capsys.readouterr()
    assert ok
    assert binary.is_file()
    envelope = json.loads(captured.err)
    assert envelope["schema_version"] == 2
    assert envelope["success"] is True
    assert envelope["exit_code"] == 0


@pytest.mark.backend
def test_produto_passa_debug_e_sandbox_ao_emissor(tmp_path: Path) -> None:
    _toolchain()
    overflow = "print(9223372036854775807 + 1)\n"

    ok_debug, debug_binary, _lox = _product_build(tmp_path, overflow, debug=True)
    assert ok_debug
    debug_done = _run_binary(debug_binary)
    assert debug_done.returncode == 70
    assert "Integer overflow." in debug_done.stderr

    ok_release, release_binary, _lox = _product_build(
        tmp_path, overflow, output=tmp_path / "release"
    )
    assert ok_release
    release_done = _run_binary(release_binary)
    assert release_done.returncode == 0
    assert release_done.stdout == "-9223372036854775808\n"

    sandboxed = 'print(fs.exists("."))\n'
    ok_sandbox, sandbox_binary, _lox = _product_build(tmp_path, sandboxed, sandbox=True)
    assert ok_sandbox
    sandbox_done = _run_binary(sandbox_binary)
    assert sandbox_done.returncode == 70
    assert "not available in sandbox mode" in sandbox_done.stderr


def test_stage0_e_avaliador_pinam_o_lowering_de_referencia() -> None:
    from loxia import c_backend, thir_eval

    calls: list[object] = []

    def fake_prepare(*args: object, **kwargs: object) -> bool:
        calls.append(kwargs.get("backend"))
        return True

    compiler = c_backend.Compiler()
    compiler.lox.compile_prepared = fake_prepare  # type: ignore[method-assign]
    assert compiler._build([], Path("stage0")) is None
    assert calls[-1] == "reference"

    evaluator = thir_eval.Evaluator()
    evaluator.lox.compile_prepared = fake_prepare  # type: ignore[method-assign]
    assert evaluator._build([], Path("thir-eval")) is None
    assert calls[-1] == "reference"


def test_flags_do_cache_carregam_a_identidade_do_backend() -> None:
    from loxia.cli_commands import _run_build_flags

    args = argparse.Namespace(
        max_heap=None,
        werror=False,
        sandbox=False,
        frozen=False,
        offline=False,
        cache_dir=None,
        module_path=None,
    )
    lox = Loxia()
    reference = _run_build_flags(lox, args, backend=REFERENCE_BACKEND)
    product = _run_build_flags(lox, args, backend=PRODUCT_BACKEND)

    assert "backend=reference" in reference
    assert "backend=product" in product
    assert reference != product


def test_produto_mapeia_flags_e_orcamento_para_o_compilador_e_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from loxia import c_backend

    source = "print(1 + 2)\n"
    script = _source(tmp_path, source)
    lox = Loxia(debug=True)
    lox.use_file(script.name, module_root=tmp_path)
    captured: dict[str, object] = {}

    class _Compiler:
        def ensure(self) -> Path:
            return Path("/fake-c-compiler")

    monkeypatch.setattr(c_backend, "Compiler", _Compiler)

    def _invoke(binary: Path, payload: Path, *, extra: Sequence[str] = ()) -> tuple[int, str]:
        scanned = [str(item) for item in extra]
        captured["compiler_args"] = scanned
        out = Path(scanned[scanned.index("--out") + 1])
        out.write_text("int main(void) { return 0; }\n", encoding="utf-8")
        return 0, ""

    def _link(source_text: str, target: Path, heap: int, regex: bool, depth: int) -> None:
        captured["link"] = (heap, regex, depth)
        target.write_text("", encoding="utf-8")

    monkeypatch.setattr(c_backend, "invoke_capture", _invoke)
    monkeypatch.setattr(c_backend, "link_generated_c", _link)

    heap = 64 * 1024 * 1024
    ok = lox.build(
        source,
        emit="exe",
        output=tmp_path / "app",
        stem="app",
        max_heap=heap,
        max_call_depth=321,
        sandbox=True,
        warn_unused=False,
        backend="product",
    )

    assert ok
    compiler_args = captured["compiler_args"]
    assert isinstance(compiler_args, list)
    assert "--debug" in compiler_args
    assert "--sandbox" in compiler_args
    assert captured["link"] == (heap, False, 321)
