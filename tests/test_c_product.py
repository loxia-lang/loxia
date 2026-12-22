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
import errno
import json
import os
import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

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
    json_lines: bool = False,
) -> tuple[bool, Path, Loxia]:
    script = _source(tmp_path, source)
    lox = Loxia(
        error_format=error_format,
        json_lines=json_lines,
        debug=debug,
        sandbox=sandbox,
    )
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


def _fake_compiler(
    monkeypatch: pytest.MonkeyPatch,
    *,
    code: int = 0,
    stderr: str = "",
) -> None:
    from loxia import c_backend

    class _Compiler:
        def ensure(self) -> Path:
            return Path("/fake-c-compiler")

    monkeypatch.setattr(c_backend, "Compiler", _Compiler)

    def _invoke(binary: Path, payload: Path, *, extra: Sequence[str] = ()) -> tuple[int, str]:
        scanned = [str(item) for item in extra]
        out = Path(scanned[scanned.index("--out") + 1])
        if code == 0:
            out.write_text("int main(void) { return 0; }\n", encoding="utf-8")
        return code, stderr

    monkeypatch.setattr(c_backend, "invoke_capture", _invoke)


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
    from loxia_core.native_build import compiler_binary

    compiler = compiler_binary()
    assert compiler is not None
    relocatable = subprocess.run(
        [compiler, "-r", str(object_), "-o", str(tmp_path / "merged.o")],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert relocatable.returncode == 0, relocatable.stderr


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
    assert str(tmp_path) not in captured.err
    assert "lox-c-product-" not in captured.err
    assert "lox-diag-" not in captured.err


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
    assert str(tmp_path) not in captured.err
    assert "lox-c-product-" not in captured.err
    assert "lox-diag-" not in captured.err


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


@pytest.mark.backend
def test_produto_canais_short_e_json_lines(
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

    ok, _binary, _lox = _product_build(tmp_path, source, error_format="short")
    short = capsys.readouterr()
    assert not ok
    assert "E4001" in short.err
    assert "help:" not in short.err
    assert "lox-c-product-" not in short.err
    assert "lox-diag-" not in short.err
    assert str(tmp_path) not in short.err

    ok, _binary, _lox = _product_build(tmp_path, source, error_format="json", json_lines=True)
    lines = capsys.readouterr()
    assert not ok
    events = [json.loads(line) for line in lines.err.splitlines() if line.strip()]
    assert [event["event"] for event in events] == ["start", "diagnostic", "summary"]
    assert events[1]["code"] == "E4001"
    assert events[2]["exit_code"] == 65
    assert events[2]["success"] is False
    assert "lox-diag-" not in lines.err


def test_produto_link_excecao_generica_vira_e4002_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from loxia import c_backend
    from loxia_core.diagnostics.errors import NativeError

    _fake_compiler(monkeypatch)

    def _boom(source_text: str, target: Path, heap: int, regex: bool, depth: int) -> None:
        raise NativeError("regex: boom")

    monkeypatch.setattr(c_backend, "link_generated_c", _boom)
    source = "print(1 + 2)\n"
    script = _source(tmp_path, source)
    lox = Loxia(error_format="json")
    lox.use_file(script.name, module_root=tmp_path)
    target = tmp_path / "app"

    ok = lox.build(
        source,
        emit="exe",
        output=target,
        stem="app",
        warn_unused=False,
        backend="product",
    )

    captured = capsys.readouterr()
    assert not ok
    assert not target.exists()
    envelope = json.loads(captured.err)
    assert envelope["exit_code"] == 65
    assert envelope["success"] is False
    assert envelope["diagnostics"][0]["code"] == "E4002"
    assert "native link failed" in envelope["diagnostics"][0]["message"]
    assert "NativeError" in envelope["diagnostics"][0]["message"]


@pytest.mark.parametrize("json_lines", [False, True])
def test_produto_compilador_com_exit_nao_65_gera_diagnostico_e_exit_65(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    json_lines: bool,
) -> None:
    _fake_compiler(monkeypatch, code=70, stderr="panic: compiler crashed\n")
    source = "print(1 + 2)\n"
    script = _source(tmp_path, source)
    lox = Loxia(error_format="json", json_lines=json_lines)
    lox.use_file(script.name, module_root=tmp_path)
    target = tmp_path / "app"

    ok = lox.build(
        source,
        emit="exe",
        output=target,
        stem="app",
        warn_unused=False,
        backend="product",
    )

    captured = capsys.readouterr()
    assert not ok
    assert not target.exists()
    assert "panic: compiler crashed" not in captured.err
    if json_lines:
        events = [json.loads(line) for line in captured.err.splitlines() if line.strip()]
        diagnostic = events[1]
        summary = events[2]
        assert summary["exit_code"] == 65
        assert diagnostic["code"] == "E4002"
        assert "exit 70" in diagnostic["message"]
    else:
        envelope = json.loads(captured.err)
        assert envelope["exit_code"] == 65
        assert envelope["diagnostics"][0]["code"] == "E4002"
        assert "exit 70" in envelope["diagnostics"][0]["message"]


def test_produto_falha_ao_criar_temporario_c(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:

    _fake_compiler(monkeypatch)
    real_mkstemp = tempfile.mkstemp

    def _mkstemp(*args: Any, **kwargs: Any) -> tuple[int, str]:
        if kwargs.get("suffix") == ".c":
            raise OSError(errno.ENOSPC, "No space left on device")
        return real_mkstemp(*args, **kwargs)

    monkeypatch.setattr(tempfile, "mkstemp", _mkstemp)
    source = "print(1 + 2)\n"
    script = _source(tmp_path, source)
    lox = Loxia(error_format="json")
    lox.use_file(script.name, module_root=tmp_path)
    target = tmp_path / "app"

    ok = lox.build(
        source,
        emit="exe",
        output=target,
        stem="app",
        warn_unused=False,
        backend="product",
    )

    captured = capsys.readouterr()
    assert not ok
    assert not target.exists()
    envelope = json.loads(captured.err)
    assert envelope["exit_code"] == 65
    assert envelope["diagnostics"][0]["code"] == "E4002"
    assert "cannot create the C output" in envelope["diagnostics"][0]["message"]


def test_write_payload_completa_escrita_parcial(monkeypatch: pytest.MonkeyPatch) -> None:
    from loxia import c_backend

    real_write = os.write
    calls: list[int] = []

    def _short_write(fd: int, data: bytes) -> int:
        calls.append(len(data))
        return real_write(fd, data[:1])

    monkeypatch.setattr(os, "write", _short_write)
    path = c_backend._write_payload('{"x": 1}')
    try:
        assert path.read_text(encoding="utf-8") == '{"x": 1}'
        assert len(calls) > 1
    finally:
        path.unlink(missing_ok=True)


def test_write_payload_limpa_em_baseexception(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from loxia import c_backend

    target = tmp_path / "payload.json"

    def _mkstemp(*args: object, **kwargs: object) -> tuple[int, str]:
        fd = os.open(target, os.O_CREAT | os.O_RDWR | os.O_EXCL, 0o600)
        return fd, str(target)

    def _interrupt(fd: int, data: bytes) -> int:
        raise KeyboardInterrupt

    monkeypatch.setattr(tempfile, "mkstemp", _mkstemp)
    monkeypatch.setattr(os, "write", _interrupt)

    with pytest.raises(KeyboardInterrupt):
        c_backend._write_payload("{}")

    assert not target.exists()


@pytest.mark.parametrize("emit", ["ll", "thir"])
def test_backend_product_recusa_emit_fora_de_exe_obj(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], emit: str
) -> None:
    source = "print(1 + 2)\n"
    script = _source(tmp_path, source)
    lox = Loxia()
    lox.use_file(script.name, module_root=tmp_path)
    target = tmp_path / f"prog.{emit}"

    ok = lox.build(
        source,
        emit=emit,
        output=target,
        stem="prog",
        warn_unused=False,
        backend="product",
    )

    captured = capsys.readouterr()
    assert not ok
    assert not target.exists()
    assert "E4002" in captured.err
    assert f"--emit={emit}" in captured.err


def test_produto_falha_ao_criar_canal_de_diagnostico_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _fake_compiler(monkeypatch)
    real_mkstemp = tempfile.mkstemp

    def _mkstemp(*args: Any, **kwargs: Any) -> tuple[int, str]:
        if kwargs.get("suffix") == ".jsonl":
            raise OSError(errno.ENOSPC, "No space left on device")
        return real_mkstemp(*args, **kwargs)

    monkeypatch.setattr(tempfile, "mkstemp", _mkstemp)
    source = "print(1 + 2)\n"
    script = _source(tmp_path, source)
    lox = Loxia(error_format="json")
    lox.use_file(script.name, module_root=tmp_path)
    target = tmp_path / "app"

    ok = lox.build(
        source,
        emit="exe",
        output=target,
        stem="app",
        warn_unused=False,
        backend="product",
    )

    captured = capsys.readouterr()
    assert not ok
    assert not target.exists()
    envelope = json.loads(captured.err)
    assert envelope["exit_code"] == 65
    assert envelope["diagnostics"][0]["code"] == "E4002"
    assert "diagnostics channel" in envelope["diagnostics"][0]["message"]


@pytest.mark.backend
def test_produto_usa_stem_quando_output_e_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _toolchain()
    monkeypatch.chdir(tmp_path)
    source = "print(1 + 2)\n"
    _source(tmp_path, source, "main.lx")

    exe_lox = Loxia()
    exe_lox.use_file("main.lx", module_root=tmp_path)
    assert exe_lox.build(
        source,
        emit="exe",
        output=None,
        stem="app",
        warn_unused=False,
        backend="product",
    )
    assert (tmp_path / "app").is_file()

    obj_lox = Loxia()
    obj_lox.use_file("main.lx", module_root=tmp_path)
    assert obj_lox.build(
        source,
        emit="obj",
        output=None,
        stem="app_obj",
        warn_unused=False,
        backend="product",
    )
    assert (tmp_path / "app_obj.o").is_file()


@pytest.mark.backend
def test_produto_e_deterministico_entre_duas_builds(tmp_path: Path) -> None:
    _toolchain()
    source = "fn soma(a: Int, b: Int) -> Int { return a + b }\nprint(soma(1, 2))\n"
    script = _source(tmp_path, source)
    results: list[tuple[int, str, str]] = []

    for name in ("primeira", "segunda"):
        lox = Loxia()
        lox.use_file(script.name, module_root=tmp_path)
        target = tmp_path / name
        assert lox.build(
            source,
            emit="exe",
            output=target,
            stem=name,
            warn_unused=False,
            backend="product",
        )
        assert b"lox-c-product-" not in target.read_bytes()
        done = _run_binary(target)
        results.append((done.returncode, done.stdout, done.stderr))

    assert results == [(0, "3\n", ""), (0, "3\n", "")]


@pytest.mark.backend
@pytest.mark.slow
def test_produto_percorre_o_corpus_declarado(tmp_path: Path) -> None:
    """O caminho C de produto bate com o tree no corpus `LEVELS` (três canais).

    Casos `# requires: rust` ficam fora (o crate lento é coberto pelo harness C e por
    `make test-backend-all`); `PENDING`/recusas são exercitados pelos testes de E4001.
    """
    _toolchain()
    from tests.corpus_manifest import LEVELS
    from tests.runner import requirements

    checked = 0
    failures: list[object] = []
    with tempfile.TemporaryDirectory(prefix="lox-c-product-corpus-") as directory:
        scratch = Path(directory)
        for case in (case for cases in LEVELS.values() for case in cases):
            path = ROOT / case
            text = path.read_text(encoding="utf-8")
            if "rust" in requirements(text):
                continue
            lox = Loxia()
            lox.use_file(case, module_root=path.resolve().parent)
            target = scratch / f"bin{checked}"
            ok = lox.build(
                text,
                emit="exe",
                output=target,
                stem=f"corpus{checked}",
                warn_unused=False,
                backend="product",
            )
            if not ok:
                failures.append((case, "build", lox.reporter.batch().diagnostics))
                continue
            done = subprocess.run(
                [str(target)],
                cwd=ROOT,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            tree = run_cli("--engine=tree", case, cwd=ROOT)
            got = (done.returncode, done.stdout, done.stderr)
            want = (tree.returncode, tree.stdout, tree.stderr)
            if got != want:
                failures.append((case, got, want))
            checked += 1

    assert checked > 300
    assert failures == []
