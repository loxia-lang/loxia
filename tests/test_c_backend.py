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
from loxia_core.execution.primitives import is_sandbox_denied, kernel_primitives
from loxia_core.frontend.ty import BOOL, BYTES, INT, STRING, ListTy, Ty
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


def _unsupported_program(tmp_path: Path) -> Path:
    """Lacuna canônica fora do subset: classe genérica local (#636)."""
    program = tmp_path / "prog.lx"
    program.write_text(
        "fn make() -> Int {\n"
        "  class Box[T] {\n"
        "    var value: T\n"
        "    fn init(value: T) { this.value = value }\n"
        "    fn get() -> T { return this.value }\n"
        "  }\n"
        "  return Box(7).get()\n"
        "}\n"
        "print(make())\n",
        encoding="utf-8",
    )
    return program


@pytest.mark.backend
def test_emit_c_recusa_no_fora_do_subset_com_site(tmp_path: Path, toolchain: None) -> None:
    program = _unsupported_program(tmp_path)

    result = _cli("build", "--emit=c", str(program))

    assert result.returncode == 65
    assert result.stdout == ""
    assert "error[E4001]: not supported by the backend yet." in result.stderr
    assert "prog.lx:2:3:" in result.stderr
    # Uma recusa não escreve C: nenhum artefato nasce dela.
    assert not (tmp_path / "prog.c").exists()


@pytest.mark.backend
def test_emit_c_legado_tambem_recusa(tmp_path: Path, toolchain: None) -> None:
    """O modo compatível (`loxia --emit=c prog.lx`) roteia para o mesmo caminho."""
    program = _unsupported_program(tmp_path)

    result = _cli("--emit=c", str(program))

    assert result.returncode == 65
    assert "error[E4001]" in result.stderr


@pytest.mark.backend
def test_emit_c_json_tem_envelope_v2_e_span(tmp_path: Path, toolchain: None) -> None:
    program = _unsupported_program(tmp_path)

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
    assert diagnostic["span"] is not None


@pytest.mark.backend
def test_emit_c_json_lines_tem_os_tres_eventos(tmp_path: Path, toolchain: None) -> None:
    program = _unsupported_program(tmp_path)

    result = _cli("build", "--emit=c", "--json-lines", str(program))

    assert result.returncode == 65
    events = [json.loads(line) for line in result.stderr.splitlines() if line.strip()]
    assert [event["event"] for event in events] == ["start", "diagnostic", "summary"]
    assert events[0]["command"] == "build"
    assert events[1]["code"] == "E4001"
    assert events[2]["exit_code"] == 65


@pytest.mark.backend
def test_emit_c_short_nao_imprime_help(tmp_path: Path, toolchain: None) -> None:
    program = _unsupported_program(tmp_path)

    result = _cli("build", "--emit=c", "--error-format=short", str(program))

    assert result.returncode == 65
    assert "error[E4001]" in result.stderr
    assert "help:" not in result.stderr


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


def test_runtime_flags_do_harness_sao_publicas() -> None:
    from loxia_core import native_link

    flags = native_link.runtime_flags()

    assert "-O2" in flags
    assert "-std=c11" in flags
    assert any(flag.startswith("-DLOX_GC_MAX_HEAP_BYTES=") for flag in flags)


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

    first = _cli("build", "--emit=c", str(program))
    second = _cli("build", "--emit=c", str(program))

    assert first.returncode == second.returncode == 0
    assert first.stderr == second.stderr == ""
    assert first.stdout == second.stdout
    assert "lox_print_int" in first.stdout


@pytest.mark.backend
def test_emit_c_recusa_com_output_nao_cria_arquivo(tmp_path: Path, toolchain: None) -> None:
    program = _unsupported_program(tmp_path)
    out = tmp_path / "out.c"

    result = _cli("build", "--emit=c", "-o", str(out), str(program))

    assert result.returncode == 65
    assert "E4001" in result.stderr
    assert not out.exists()


@pytest.mark.backend
def test_emit_c_output_grava_arquivo(tmp_path: Path, toolchain: None) -> None:
    program = _program(tmp_path)
    out = tmp_path / "out.c"

    result = _cli("build", "--emit=c", "-o", str(out), str(program))

    assert result.returncode == 0
    assert result.stdout == ""
    assert out.exists()
    assert "int main(" in out.read_text(encoding="utf-8")
    assert "lox_print_int" in out.read_text(encoding="utf-8")


@pytest.mark.backend
def test_emit_c_legado_aceita_output_e_debug(tmp_path: Path, toolchain: None) -> None:
    """As flags do legado seguem o mesmo caminho; `--debug` vira o helper checado."""
    program = tmp_path / "prog.lx"
    program.write_text("var x = 1\nprint(x + 1)\n", encoding="utf-8")
    out = tmp_path / "out.c"

    with_output = _cli("--emit=c", "-o", str(out), str(program))
    with_debug = _cli("--emit=c", "--debug", str(program))

    assert with_output.returncode == 0
    assert out.exists()
    assert with_debug.returncode == 0
    assert "lox_int_add_checked" in with_debug.stdout


@pytest.mark.backend
def test_payload_contrato_e4002(tmp_path: Path, toolchain: None) -> None:
    """Payload truncado, não-objeto, não-módulo ou schema errado é E4002, nunca crash."""
    binary = c_backend.Compiler().ensure()
    assert binary is not None

    cases = {
        "truncado": '{"k": "TModule"',
        "lista": "[]",
        "nao_modulo": '{"k": "TConst"}',
        "schema_v1": '{"k": "TModule", "schema_version": 1}',
        "sem_schema": '{"k": "TModule"}',
    }
    for name, text in cases.items():
        payload = tmp_path / f"{name}.json"
        payload.write_text(text, encoding="utf-8")
        output = tmp_path / f"{name}.c"
        result = subprocess.run(
            [str(binary), "--out", str(output), str(payload)],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert result.returncode == 65, (name, result.stderr)
        assert "error[E4002]" in result.stderr, (name, result.stderr)
        assert "Traceback" not in result.stderr


def _raw_payload(statements: list[dict[str, object]]) -> str:
    return json.dumps(
        {
            "k": "TModule",
            "schema_version": 2,
            "source_path": "p.lx",
            "statements": statements,
            "decls": [],
            "instances": [],
            "type_aliases": [],
            "entry": None,
        }
    )


def _span() -> dict[str, object]:
    return {
        "file": "p.lx",
        "start": {"line": 1, "column": 1, "offset": 0},
        "end": {"line": 1, "column": 2, "offset": 1},
    }


@pytest.mark.backend
def test_payload_com_slot_desconhecido_e_e4002(tmp_path: Path, toolchain: None) -> None:
    """Payload schema-2 com um `decl` fora de `decls`: E4002, nunca crash/C parcial."""
    binary = c_backend.Compiler().ensure()
    assert binary is not None
    ty = {"k": "prim", "name": "Int"}
    expression = {
        "k": "TVar",
        "ref": {"k": "Ref", "storage": "LOCAL", "decl": 99, "name": "x"},
        "ty": ty,
        "storage_ty": ty,
        "span": _span(),
    }
    payload = tmp_path / "slot.json"
    payload.write_text(
        _raw_payload([{"k": "TExprStmt", "expression": expression, "span": _span()}]),
        encoding="utf-8",
    )
    output = tmp_path / "slot.c"

    result = subprocess.run(
        [str(binary), "--out", str(output), str(payload)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert result.returncode == 65
    assert "E4002" in result.stderr
    assert "undeclared slot" in result.stderr
    assert "Traceback" not in result.stderr
    assert not output.exists()


@pytest.mark.backend
def test_payload_sem_tipo_e_e4001_com_site(tmp_path: Path, toolchain: None) -> None:
    """Nó sem `ty` é lacuna declarada com o site, não erro de tipo no lowering."""
    binary = c_backend.Compiler().ensure()
    assert binary is not None
    expression = {"k": "TConst", "value": 1, "span": _span()}
    payload = tmp_path / "untyped.json"
    payload.write_text(
        _raw_payload([{"k": "TExprStmt", "expression": expression, "span": _span()}]),
        encoding="utf-8",
    )
    output = tmp_path / "untyped.c"

    result = subprocess.run(
        [str(binary), "--out", str(output), str(payload)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert result.returncode == 65
    assert "E4001" in result.stderr
    assert "p.lx:1:1:" in result.stderr
    assert "Traceback" not in result.stderr
    assert not output.exists()


@pytest.mark.backend
def test_sem_payload_e_e4002(tmp_path: Path, toolchain: None) -> None:
    binary = c_backend.Compiler().ensure()
    assert binary is not None

    missing_output = subprocess.run(
        [str(binary)], capture_output=True, text=True, timeout=60, check=False
    )
    missing_payload = subprocess.run(
        [str(binary), "--out", str(tmp_path / "out.c")],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert missing_output.returncode == 65
    assert missing_output.stderr == "error[E4002]: the C compiler needs an output path.\n"
    assert missing_payload.returncode == 65
    assert missing_payload.stderr == "error[E4002]: the C compiler needs a THIR payload path.\n"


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


def test_closure_memo_reusa_ensure_e_invalida_quando_fonte_muda(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """O memo pula o parse do compilador; editar fonte do compilador ou da std invalida."""
    from loxia import native_cache

    monkeypatch.setenv("LOX_BUILD_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(native_cache, "toolchain_stamp", lambda: "stamp")
    root = tmp_path / "compiler"
    (root / "std").mkdir(parents=True)
    entry = root / "main.lx"
    entry.write_text("print(1)\n", encoding="utf-8")
    helper = root / "std" / "helper.lx"
    helper.write_text("fn h() {}\n", encoding="utf-8")

    monkeypatch.setattr(c_backend, "entry", lambda: entry)
    monkeypatch.setattr(c_backend, "bundle_dir", lambda name: root / name)
    prepares = 0

    def fake_prepare(self: c_backend.Compiler) -> tuple[list[Any], dict[str, str]]:
        nonlocal prepares
        prepares += 1
        return [], {
            "main.lx": entry.read_text(encoding="utf-8"),
            "helper.lx": helper.read_text(encoding="utf-8"),
        }

    def fake_build(self: c_backend.Compiler, statements: list[Any], target: Path) -> str | None:
        target.write_text("fake-binary\n", encoding="utf-8")
        return None

    monkeypatch.setattr(c_backend.Compiler, "_prepare", fake_prepare)
    monkeypatch.setattr(c_backend.Compiler, "_build", fake_build)

    first = c_backend.Compiler().ensure()
    second = c_backend.Compiler().ensure()

    assert first is not None
    assert second == first
    assert prepares == 1
    assert (tmp_path / "cache" / c_backend.CLOSURE_MEMO_NAME).is_file()

    helper.write_text("fn h() { 2 }\n", encoding="utf-8")
    third = c_backend.Compiler().ensure()

    assert third is not None
    assert third != first
    assert prepares == 2

    entry.write_text("print(2)\n", encoding="utf-8")
    fourth = c_backend.Compiler().ensure()

    assert fourth is not None
    assert fourth != third
    assert prepares == 3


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


def _writer_helper(tmp_path: Path) -> Path:
    """Compilador falso: escreve um C mínimo no `--out` e registra `--debug`."""
    path = tmp_path / "writer.sh"
    path.write_text(
        "#!/bin/sh\n"
        'out=""\n'
        "debug=0\n"
        "while [ $# -gt 0 ]; do\n"
        '  if [ "$1" = "--out" ]; then out="$2"; shift 2;\n'
        '  elif [ "$1" = "--debug" ]; then debug=1; shift;\n'
        "  else shift; fi\n"
        "done\n"
        'printf \'/* debug=%s */\\nint main(void) { return 0; }\\n\' "$debug" > "$out"\n'
        "exit 0\n",
        encoding="utf-8",
    )
    path.chmod(0o755)
    return path


@pytest.mark.skipif(os.name != "posix", reason="precisa de um helper POSIX")
def test_output_do_compilador_vai_para_o_arquivo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    program = _program(tmp_path)
    helper = _writer_helper(tmp_path)
    out = tmp_path / "out.c"
    monkeypatch.setattr(c_backend.Compiler, "ensure", lambda self: helper)

    result = run_cli("build", "--emit=c", "-o", str(out), str(program))

    assert result.returncode == 0
    assert result.stdout == ""
    assert "int main(void)" in out.read_text(encoding="utf-8")


@pytest.mark.skipif(os.name != "posix", reason="precisa de um helper POSIX")
def test_output_do_compilador_vai_para_stdout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    program = _program(tmp_path)
    helper = _writer_helper(tmp_path)
    monkeypatch.setattr(c_backend.Compiler, "ensure", lambda self: helper)

    result = run_cli("build", "--emit=c", str(program))

    assert result.returncode == 0
    assert "int main(void)" in result.stdout


@pytest.mark.skipif(os.name != "posix", reason="precisa de um helper POSIX")
def test_debug_e_encaminhado_ao_compilador(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    program = _program(tmp_path)
    helper = _writer_helper(tmp_path)
    monkeypatch.setattr(c_backend.Compiler, "ensure", lambda self: helper)

    result = run_cli("--emit=c", "--debug", str(program))

    assert result.returncode == 0
    assert "/* debug=1 */" in result.stdout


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


@pytest.mark.backend
def test_emit_c_val_reatribuido_vira_panic_r1009(tmp_path: Path, toolchain: None) -> None:
    program = tmp_path / "prog.lx"
    program.write_text("val x = 1\nx = 2\n", encoding="utf-8")

    result = _cli("build", "--emit=c", str(program))

    assert result.returncode == 0, result.stderr
    assert 'lox_panic(2, 1, "R1009"' in result.stdout
    assert "is immutable; declare it with 'var' to allow assignment." in result.stdout


@pytest.mark.backend
def test_emit_c_bytes_metodo_de_valor_emite(tmp_path: Path, toolchain: None) -> None:
    """S4a: `.toHex()` é chamada imediata de método de valor."""
    program = tmp_path / "prog.lx"
    program.write_text('val b = Bytes.fromText("x")\nprint(b.toHex())\n', encoding="utf-8")

    result = _cli("build", "--emit=c", str(program))

    assert result.returncode == 0, result.stderr
    assert "lox_bytes_to_hex" in result.stdout


@pytest.mark.backend
def test_emit_c_method_value_de_bytes_emite(tmp_path: Path, toolchain: None) -> None:
    """S7c: `val f = b.toHex` materializa o bound native (thunk + receptor)."""
    program = tmp_path / "prog.lx"
    program.write_text('val b = Bytes.fromText("x")\nval f = b.toHex\n', encoding="utf-8")

    result = _cli("build", "--emit=c", str(program))

    assert result.returncode == 0, result.stderr
    assert "th_vm_bytes_toHex" in result.stdout
    assert "lox_alloc_env" in result.stdout


@pytest.mark.backend
def test_emit_c_method_value_de_container_bate_com_o_tree(tmp_path: Path, toolchain: None) -> None:
    """#498: method value de List/Map emite o thunk com a coerção do `TGet.ty`."""
    from tests.c_backend_harness import Toolchain

    program = tmp_path / "prog.lx"
    program.write_text(
        "val xs = [1, 2]\n"
        "val push = xs.push\n"
        "push(3)\n"
        "print(xs)\n"
        "val pop = xs.pop\n"
        "print(pop())\n"
        'val m = {"a": 1}\n'
        "val get = m.get\n"
        'print(get("a"))\n'
        "val keys = m.keys\n"
        "print(keys())\n",
        encoding="utf-8",
    )
    built = _cli("build", "--emit=c", str(program))
    assert built.returncode == 0, built.stderr
    assert "th_vm_list_push" in built.stdout
    assert "th_vm_map_get" in built.stdout

    tree = run_cli("--engine=tree", str(program))
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    engine = Toolchain(artifacts)
    got = engine.run(engine.build(built.stdout, "-O0"))
    assert (got.stdout, got.stderr, got.returncode) == (
        tree.stdout,
        tree.stderr,
        tree.returncode,
    )


@pytest.mark.backend
@pytest.mark.parametrize(
    ("source", "site", "message"),
    [
        (
            "val xs: List[Int] = []\nval g = xs.pop\ng()\n",
            "prog.lx:2:12:",
            "Can't pop from an empty list.",
        ),
        (
            'val m: Map[String, Int] = {"a": 1}\nval g = m.remove\ng("z")\n',
            "prog.lx:2:11:",
            "Key not found in map.",
        ),
    ],
)
def test_emit_c_method_value_de_container_ancora_panic_no_binding(
    tmp_path: Path, toolchain: None, source: str, site: str, message: str
) -> None:
    """`pop`/`remove` pelo valor: o panic aponta o token do binding, como o tree."""
    from tests.c_backend_harness import Toolchain

    program = tmp_path / "prog.lx"
    program.write_text(source, encoding="utf-8")
    built = _cli("build", "--emit=c", str(program))
    assert built.returncode == 0, built.stderr

    tree = run_cli("--engine=tree", str(program))
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    engine = Toolchain(artifacts)
    got = engine.run(engine.build(built.stdout, "-O0"))
    assert (got.stdout, got.stderr, got.returncode) == (
        tree.stdout,
        tree.stderr,
        tree.returncode,
    )
    assert got.returncode == 70
    assert site in got.stderr
    assert message in got.stderr


_OS_EXIT_UNWIND_CASES = (
    pytest.param(
        "fn sai() -> Nil { os.exit(5) }\n"
        'try { sai() } except Exception as e { print("caught") } finally { print("fin") }\n',
        "fin\n",
        5,
        id="except-nao-captura",
    ),
    pytest.param(
        "var i = 0\n"
        "while i < 1 {\n"
        "  i = i + 1\n"
        "  try { os.exit(3) } finally { break }\n"
        "}\n"
        'print("after")\n',
        "after\n",
        0,
        id="break-no-finally",
    ),
    pytest.param(
        "var i = 0\n"
        "var n = 0\n"
        "while i < 2 {\n"
        "  i = i + 1\n"
        "  try { os.exit(3) } finally { continue }\n"
        "  n = n + 1\n"
        "}\n"
        "print(n)\n",
        "0\n",
        0,
        id="continue-no-finally",
    ),
    pytest.param(
        'try { try { os.exit(3) } finally { os.exit(9) } } finally { print("outer") }\n',
        "outer\n",
        9,
        id="exit-aninhado",
    ),
    pytest.param(
        "try { os.exit(300) } except RuntimeError as e { print(e.message) }\n",
        "os.exit() expects a code between 0 and 255.\n",
        0,
        id="codigo-invalido-capturado",
    ),
)


@pytest.mark.backend
@pytest.mark.parametrize(("source", "stdout", "code"), _OS_EXIT_UNWIND_CASES)
def test_emit_c_os_exit_desenrola_e_nao_e_capturado(
    tmp_path: Path, toolchain: None, source: str, stdout: str, code: int
) -> None:
    """#499: o C executa os `finally`/`break`/`continue` do exit como o tree."""
    from tests.c_backend_harness import Toolchain

    program = tmp_path / "prog.lx"
    program.write_text(source, encoding="utf-8")
    built = _cli("build", "--emit=c", str(program))
    assert built.returncode == 0, built.stderr

    tree = run_cli("--engine=tree", str(program))
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    engine = Toolchain(artifacts)
    got = engine.run(engine.build(built.stdout, "-O0"))

    assert (got.stdout, got.stderr, got.returncode) == (
        tree.stdout,
        tree.stderr,
        tree.returncode,
    )
    assert (got.stdout, got.returncode) == (stdout, code)


@pytest.mark.backend
def test_emit_c_method_value_de_container_tipos_publicados(tmp_path: Path, toolchain: None) -> None:
    """#498: `Float`/`Any`/`Int?` boxam e desboxam pela assinatura do `TGet.ty`."""
    from tests.c_backend_harness import Toolchain

    program = tmp_path / "prog.lx"
    program.write_text(
        "val xs: List[Float] = [1.5]\n"
        "val push = xs.push\n"
        "push(2.5)\n"
        "print(xs)\n"
        "val pop = xs.pop\n"
        "print(pop())\n"
        'val ys: List[Any] = [1, "x"]\n'
        "val ypush = ys.push\n"
        "ypush(true)\n"
        "print(ys)\n"
        "val ypop = ys.pop\n"
        "print(ypop())\n"
        "val zs: List[Int?] = [1, nil]\n"
        "val zpop = zs.pop\n"
        "print(zpop())\n"
        "print(zpop())\n"
        'val m: Map[String, Any] = {"a": 1, "b": "x"}\n'
        "val get = m.get\n"
        'print(get("a"))\n'
        'print(get("b"))\n'
        'print(get("z") ?? "nil")\n'
        'val mf: Map[String, Float] = {"f": 1.5}\n'
        'print(mf.get("f") ?? 0.0)\n'
        "print(push is fn(Float) -> Nil)\n"
        "print(xs.push is fn(Float) -> Nil)\n",
        encoding="utf-8",
    )
    built = _cli("build", "--emit=c", str(program))
    assert built.returncode == 0, built.stderr

    tree = run_cli("--engine=tree", str(program))
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    engine = Toolchain(artifacts)
    for optimize in ("-O0", "-O2"):
        got = engine.run(engine.build(built.stdout, optimize))
        assert (got.stdout, got.stderr, got.returncode) == (
            tree.stdout,
            tree.stderr,
            tree.returncode,
        ), optimize


@pytest.mark.backend
def test_emit_c_method_value_de_container_mantem_receptor_vivo_no_gc(
    tmp_path: Path, toolchain: None
) -> None:
    """O `env` do bound native é varrido pelo GC: o receptor não pode morrer."""
    from tests.c_backend_harness import Toolchain

    program = tmp_path / "prog.lx"
    program.write_text(
        "fn churn() -> Nil {\n"
        "  var i = 0\n"
        "  while i < 20000 {\n"
        "    val l = [i]\n"
        "    i = i + 1\n"
        "  }\n"
        "}\n"
        "val xs = [7, 8]\n"
        "val pop = xs.pop\n"
        "churn()\n"
        "print(pop())\n"
        'val m = {"a": 1}\n'
        "val get = m.get\n"
        "churn()\n"
        'print(get("a"))\n',
        encoding="utf-8",
    )
    built = _cli("build", "--emit=c", str(program))
    assert built.returncode == 0, built.stderr

    tree = run_cli("--engine=tree", str(program))
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    engine = Toolchain(artifacts)
    got = engine.run(engine.build(built.stdout, "-O0"))

    assert (got.stdout, got.stderr, got.returncode) == (
        tree.stdout,
        tree.stderr,
        tree.returncode,
    )
    assert got.stdout == "8\n1\n"


@pytest.mark.backend
@pytest.mark.parametrize(
    ("source", "name"),
    [
        ("print(io.readLine())\n", "io.readLine"),
        ("print(io.readAll())\n", "io.readAll"),
    ],
)
def test_emit_c_io_reads_rejeitam_utf8_invalido(
    tmp_path: Path, toolchain: None, source: str, name: str
) -> None:
    """#500: `site: true` em io.readLine/readAll; o panic é o R1000 do tree no par."""
    from tests.c_backend_harness import Toolchain

    program = tmp_path / "prog.lx"
    program.write_text(source, encoding="utf-8")
    built = _cli("build", "--emit=c", str(program))
    assert built.returncode == 0, built.stderr

    payload = b"ab\xffcd\n"
    tree = subprocess.run(
        [sys.executable, str(ENTRYPOINT), "--engine=tree", str(program)],
        input=payload,
        capture_output=True,
        cwd=ROOT,
        check=False,
    )
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    engine = Toolchain(artifacts)
    got = engine.run_bytes(engine.build(built.stdout, "-O0"), payload)

    assert (got.stdout, got.stderr, got.returncode) == (
        tree.stdout,
        tree.stderr,
        tree.returncode,
    )
    assert got.returncode == 70
    assert f"{name}() expects UTF-8 input.".encode() in got.stderr


@pytest.mark.backend
def test_emit_c_ctor_sem_init_confere_aridade_com_o_tree(tmp_path: Path, toolchain: None) -> None:
    """Classe sem `init` chamada com argumento: R1005 no parêntese, como o tree."""
    program = tmp_path / "prog.lx"
    program.write_text("class C {}\nC(1)\n", encoding="utf-8")

    result = _cli("build", "--emit=c", str(program))

    assert result.returncode == 0, result.stderr
    assert 'lox_panic(2, 4, "R1005", "Expected 0 arguments but got 1.");' in result.stdout


@pytest.mark.backend
def test_emit_c_default_em_metodo_nao_init_e_recusado(tmp_path: Path, toolchain: None) -> None:
    """Defaults em método não-init são a lacuna declarada do lowering Python."""
    program = tmp_path / "prog.lx"
    program.write_text(
        "class C {\n  fn f(x: Int = 1) -> Int { return x }\n}\nprint(C().f())\n",
        encoding="utf-8",
    )

    result = _cli("build", "--emit=c", str(program))

    assert result.returncode == 65
    assert result.stdout == ""
    assert "error[E4001]: not supported by the backend yet." in result.stderr
    assert "prog.lx:2:3:" in result.stderr


@pytest.mark.backend
def test_emit_c_math_clamp_low_maior_que_high_bate_com_tree(
    tmp_path: Path, toolchain: None
) -> None:
    """`math.clamp` Int com low > high: mesmo panic/site do tree (R1000)."""
    from tests.c_backend_harness import Toolchain

    program = tmp_path / "prog.lx"
    program.write_text("print(math.clamp(1, 5, 0))\n", encoding="utf-8")

    built = _cli("build", "--emit=c", str(program))
    assert built.returncode == 0, built.stderr

    tree = run_cli("--engine=tree", str(program))
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    toolchain_run = Toolchain(artifacts)
    generated = toolchain_run.build(built.stdout, "-O0")
    got = toolchain_run.run(generated)

    assert (got.stdout, got.stderr, got.returncode) == (
        tree.stdout,
        tree.stderr,
        tree.returncode,
    )


@pytest.mark.backend
def test_emit_c_var_tipado_sem_inicializador_comeca_nil(tmp_path: Path, toolchain: None) -> None:
    """`var x: Int?` começa nil: o slot optional imprime nil e aceita o valor (#512b)."""
    program = tmp_path / "prog.lx"
    program.write_text("var x: Int?\nprint(x)\nx = 1\nprint(x)\n", encoding="utf-8")

    result = _cli("build", "--emit=c", str(program))

    assert result.returncode == 0, result.stderr
    tree = run_cli("--engine=tree", str(program))
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    from tests.c_backend_harness import Toolchain

    toolchain_run = Toolchain(artifacts)
    generated = toolchain_run.build(result.stdout, "-O0")
    got = toolchain_run.run(generated)

    assert (got.stdout, got.stderr, got.returncode) == (
        tree.stdout,
        tree.stderr,
        tree.returncode,
    )


@pytest.mark.backend
def test_emit_c_redeclaracao_val_bloqueia_atribuicao(tmp_path: Path, toolchain: None) -> None:
    """`var h: Int; val h = 5; h = 1` é R1009 no tree: o slot reusado troca a mutabilidade."""
    program = tmp_path / "prog.lx"
    program.write_text("var h: Int\nval h = 5\nh = 1\n", encoding="utf-8")

    result = _cli("build", "--emit=c", str(program))

    assert result.returncode == 0, result.stderr
    tree = run_cli("--engine=tree", str(program))
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    from tests.c_backend_harness import Toolchain

    toolchain_run = Toolchain(artifacts)
    generated = toolchain_run.build(result.stdout, "-O0")
    got = toolchain_run.run(generated)

    assert (got.stdout, got.stderr, got.returncode) == (
        tree.stdout,
        tree.stderr,
        tree.returncode,
    )


@pytest.mark.backend
def test_emit_c_default_de_interface_le_global_de_topo(tmp_path: Path, toolchain: None) -> None:
    """O default de interface lê um `var` de topo: o slot é pré-declarado (#459)."""
    program = tmp_path / "prog.lx"
    program.write_text(
        "var g = 1\n"
        "interface I {\n"
        "  fn show() -> Nil {\n"
        "    print(g)\n"
        "  }\n"
        "}\n"
        "class C implements I {}\n"
        "C().show()\n",
        encoding="utf-8",
    )

    result = _cli("build", "--emit=c", str(program))

    assert result.returncode == 0, result.stderr
    tree = run_cli("--engine=tree", str(program))
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    from tests.c_backend_harness import Toolchain

    toolchain_run = Toolchain(artifacts)
    generated = toolchain_run.build(result.stdout, "-O0")
    got = toolchain_run.run(generated)

    assert (got.stdout, got.stderr, got.returncode) == (
        tree.stdout,
        tree.stderr,
        tree.returncode,
    )


@pytest.mark.backend
def test_emit_c_uniao_de_instancias_ponteiro_dinamico(tmp_path: Path, toolchain: None) -> None:
    """União nominal vira ponteiro dinâmico e pode ser comparada/coagida para interface (#462)."""
    program = tmp_path / "prog.lx"
    program.write_text(
        "interface I { fn n() -> Int }\n"
        "class A implements I { fn n() -> Int { return 1 } }\n"
        "class B implements I { fn n() -> Int { return 2 } }\n"
        "fn f(p: Bool) -> I {\n"
        "  val x = A() if p else B()\n"
        "  val y: I = x\n"
        "  val xo: A | B | Nil = x\n"
        "  val yo: I? = y\n"
        "  print(x == y)\n"
        "  print(xo == yo)\n"
        "  print(xo == y)\n"
        "  print(x == yo)\n"
        "  print(x is I)\n"
        "  return x as I\n"
        "}\n"
        "print(f(true).n())\n"
        "print(f(false).n())\n",
        encoding="utf-8",
    )

    result = _cli("build", "--emit=c", str(program))

    assert result.returncode == 0, result.stderr
    tree = run_cli("--engine=tree", str(program))
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    from tests.c_backend_harness import Toolchain

    toolchain_run = Toolchain(artifacts)
    generated = toolchain_run.build(result.stdout, "-O0")
    got = toolchain_run.run(generated)

    assert (got.stdout, got.stderr, got.returncode) == (
        tree.stdout,
        tree.stderr,
        tree.returncode,
    )


@pytest.mark.backend
def test_emit_c_chamada_indireta_com_default_nao_emite_chamada_curta(
    tmp_path: Path, toolchain: None
) -> None:
    """Indirect call without `TFunction` metadata cannot fill a default: E4001.

    The static type `fn(Int, Int) -> Int` hides the callee's real default, so the static
    `min_params` is 2; emitting the call with one argument would read garbage at runtime.
    """
    program = tmp_path / "prog.lx"
    program.write_text(
        "fn defs(a: Int, b: Int = 10) -> Int { return a + b }\n"
        "fn apply(f: fn(Int, Int) -> Int) -> Int { return f(1) }\n"
        "print(apply(defs))\n",
        encoding="utf-8",
    )

    result = _cli("build", "--emit=c", str(program))

    assert result.returncode == 65
    assert result.stdout == ""
    assert "error[E4001]: not supported by the backend yet." in result.stderr
    assert "prog.lx:2:50:" in result.stderr


@pytest.mark.backend
def test_emit_c_defaults_atravessam_anotacao_estreita(tmp_path: Path, toolchain: None) -> None:
    """`val f: fn(Int) -> Int = soma` keeps the real signature (L2: the annotation does
    not convert), so the call site fills the default instead of emitting a short call."""
    from tests.c_backend_harness import Toolchain

    program = tmp_path / "prog.lx"
    program.write_text(
        "fn soma(a: Int, b: Int = 10) -> Int { return a + b }\n"
        "val f: fn(Int) -> Int = soma\n"
        "print(f(1))\n",
        encoding="utf-8",
    )

    built = _cli("build", "--emit=c", str(program))
    assert built.returncode == 0, built.stderr

    tree = run_cli("--engine=tree", str(program))
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    toolchain_run = Toolchain(artifacts)
    generated = toolchain_run.build(built.stdout, "-O0")
    got = toolchain_run.run(generated)

    assert got.stdout == "11\n"
    assert (got.stdout, got.stderr, got.returncode) == (
        tree.stdout,
        tree.stderr,
        tree.returncode,
    )


@pytest.mark.backend
def test_emit_c_argumento_com_fn_de_aridade_maior_recusa(tmp_path: Path, toolchain: None) -> None:
    """Passing a defaulted function where `fn(Int) -> Int` is expected erases the default:
    the variance refusal (E4001) mirrors the Python backend, never a short call."""
    program = tmp_path / "prog.lx"
    program.write_text(
        "fn soma(a: Int, b: Int = 10) -> Int { return a + b }\n"
        "fn chama(f: fn(Int) -> Int) -> Int { return f(1) }\n"
        "print(chama(soma))\n",
        encoding="utf-8",
    )

    result = _cli("build", "--emit=c", str(program))

    assert result.returncode == 65
    assert result.stdout == ""
    assert "error[E4001]: not supported by the backend yet." in result.stderr
    assert "prog.lx:3:7:" in result.stderr


@pytest.mark.backend
def test_emit_c_orcamento_de_genericos_recusa_com_site(tmp_path: Path, toolchain: None) -> None:
    """A instanciação além do orçamento do ADR-0063 é `E4001` com o site, nunca C."""
    nested = "List[" * 9 + "Int" + "]" * 9
    program = tmp_path / "prog.lx"
    program.write_text(
        f"fn identidade[T](x: T) -> T {{ return x }}\nval v: {nested} = []\nprint(identidade(v))\n",
        encoding="utf-8",
    )

    result = _cli("build", "--emit=c", str(program))

    assert result.returncode == 65
    assert result.stdout == ""
    assert "error[E4001]: Generic type nesting is too deep (limit 8)" in result.stderr
    assert "prog.lx:3:7:" in result.stderr


@pytest.mark.backend
def test_emit_c_classe_generica_tem_layout_por_instancia(tmp_path: Path, toolchain: None) -> None:
    """`Box[Int]` e `Box[String]` não compartilham struct/ctor; o `.c` é determinístico.

    O layout é por chave `(Classe, tipos)`: o campo `Int` é `int64_t` e o `String` é
    `LoxStr *`, cada instância com o seu `LoxInst<id>`/`ctor<id>`/getter de descritor.
    """
    program = tmp_path / "prog.lx"
    program.write_text(
        "class Box[T] {\n"
        "  var value: T\n"
        "  fn init(value: T) { this.value = value }\n"
        "}\n"
        "print(Box(1))\n"
        'print(Box("s"))\n',
        encoding="utf-8",
    )

    first = _cli("build", "--emit=c", str(program))
    second = _cli("build", "--emit=c", str(program))

    assert first.returncode == 0, first.stderr
    assert first.stdout == second.stdout
    assert "int64_t f0; } LoxInst1;" in first.stdout
    assert "LoxStr * f0; } LoxInst2;" in first.stdout
    assert "gdesc1();" in first.stdout
    assert "gdesc2();" in first.stdout


@pytest.mark.backend
def test_emit_c_orcamento_de_classes_genericas_recusa_a_instanciacao_257(
    tmp_path: Path, toolchain: None
) -> None:
    """A 257ª instância de classe genérica é `E4001` com o site do template."""
    lines = [
        "class Box[T] {",
        "  var value: T",
        "  fn init(value: T) { this.value = value }",
        "}",
    ]
    lines.extend(f"class C{index} {{ }}" for index in range(257))
    lines.extend(f"print(Box(C{index}()))" for index in range(257))
    program = tmp_path / "prog.lx"
    program.write_text("\n".join(lines) + "\n", encoding="utf-8")

    result = _cli("build", "--emit=c", str(program))

    assert result.returncode == 65
    assert result.stdout == ""
    assert "error[E4001]: Too many generic class instantiations (limit 256)" in result.stderr
    assert "prog.lx:1:1:" in result.stderr


@pytest.mark.backend
def test_emit_c_orcamento_de_classe_generica_aninhada_recusa_com_site(
    tmp_path: Path, toolchain: None
) -> None:
    """Argumento de classe genérica com profundidade > 8 é `E4001`, como nas funções."""
    ty = "Int"
    value = "1"
    for _ in range(10):
        ty = f"Deep[{ty}]"
        value = f"Deep({value})"
    program = tmp_path / "prog.lx"
    program.write_text(
        "class Deep[T] {\n"
        "  var value: T\n"
        "  fn init(value: T) { this.value = value }\n"
        "}\n"
        f"val d: {ty} = {value}\n"
        "print(d.value)\n",
        encoding="utf-8",
    )

    result = _cli("build", "--emit=c", str(program))

    assert result.returncode == 65
    assert result.stdout == ""
    assert "error[E4001]: Generic type nesting is too deep (limit 8)" in result.stderr
    assert "prog.lx:1:1:" in result.stderr


@pytest.mark.backend
def test_emit_c_classe_generica_com_chave_acima_de_1024_bytes_recusa(
    tmp_path: Path, toolchain: None
) -> None:
    """A chave lógica da instância acima de 1024 bytes é `E4001` (ADR-0063)."""
    name = "A" * 1100
    program = tmp_path / "prog.lx"
    program.write_text(
        f"class {name} {{ }}\n"
        "class Box[T] {\n"
        "  var value: T\n"
        "  fn init(value: T) { this.value = value }\n"
        "}\n"
        f"print(Box({name}()))\n",
        encoding="utf-8",
    )

    result = _cli("build", "--emit=c", str(program))

    assert result.returncode == 65
    assert result.stdout == ""
    assert "error[E4001]: Mangled generic name is too long (limit 1024 bytes)" in result.stderr
    assert "prog.lx:2:1:" in result.stderr


@pytest.mark.backend
def test_emit_c_classe_generica_como_valor_e4001(tmp_path: Path, toolchain: None) -> None:
    """`val c = Box` não tem descritor único: `E4001` no site, nunca um slot vazio."""
    program = tmp_path / "prog.lx"
    program.write_text(
        "class Box[T] {\n"
        "  var value: T\n"
        "  fn init(value: T) { this.value = value }\n"
        "}\n"
        "val c = Box\n"
        "print(c)\n",
        encoding="utf-8",
    )

    result = _cli("build", "--emit=c", str(program))

    assert result.returncode == 65
    assert result.stdout == ""
    assert "error[E4001]: not supported by the backend yet." in result.stderr
    assert "prog.lx:5:9:" in result.stderr


@pytest.mark.backend
def test_emit_c_entry_result_ok_roda_depois_das_statements(tmp_path: Path, toolchain: None) -> None:
    """`main -> Result` (ADR-0148): alias, ordem e `Ok` no emissor C."""
    program = tmp_path / "prog.lx"
    program.write_text(
        "type Entry = Result[Int, String]\n"
        'print("top")\n'
        "fn main() -> Entry {\n"
        '  print("main")\n'
        "  return Result.Ok(42)\n"
        "}\n"
        'print("after")\n',
        encoding="utf-8",
    )

    result = _cli("build", "--emit=c", str(program))

    assert result.returncode == 0, result.stderr
    tree = run_cli("--engine=tree", str(program))
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    from tests.c_backend_harness import Toolchain

    toolchain_run = Toolchain(artifacts)
    generated = toolchain_run.build(result.stdout, "-O0")
    got = toolchain_run.run(generated)

    assert (got.stdout, got.stderr, got.returncode) == (
        tree.stdout,
        tree.stderr,
        tree.returncode,
    )


@pytest.mark.backend
def test_emit_c_entry_result_err_imprime_r1016(tmp_path: Path, toolchain: None) -> None:
    """`Result.Err` do entry: `error[R1016]: msg` no stderr e exit 70, como o tree."""
    program = tmp_path / "prog.lx"
    program.write_text(
        'fn main() -> Result[Int, String] {\n  return Result.Err("boom")\n}\n',
        encoding="utf-8",
    )

    result = _cli("build", "--emit=c", str(program))

    assert result.returncode == 0, result.stderr
    tree = run_cli("--engine=tree", str(program))
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    from tests.c_backend_harness import Toolchain

    toolchain_run = Toolchain(artifacts)
    generated = toolchain_run.build(result.stdout, "-O0")
    got = toolchain_run.run(generated)

    assert (got.stdout, got.stderr, got.returncode) == (
        tree.stdout,
        tree.stderr,
        tree.returncode,
    )


@pytest.mark.backend
def test_emit_c_entry_chama_a_declaracao_original_apos_reassign(
    tmp_path: Path, toolchain: None
) -> None:
    """`main = outro` não muda o entry: o tree chama a função **declarada** (ADR-0148)."""
    program = tmp_path / "prog.lx"
    program.write_text(
        "fn main() -> Result[Int, String] {\n"
        '  print("orig")\n'
        "  return Result.Ok(0)\n"
        "}\n"
        "fn other() -> Result[Int, String] {\n"
        '  print("other")\n'
        "  return Result.Ok(0)\n"
        "}\n"
        "main = other\n"
        "main()\n",
        encoding="utf-8",
    )

    result = _cli("build", "--emit=c", str(program))

    assert result.returncode == 0, result.stderr
    tree = run_cli("--engine=tree", str(program))
    assert tree.stdout == "other\norig\n"
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    from tests.c_backend_harness import Toolchain

    toolchain_run = Toolchain(artifacts)
    generated = toolchain_run.build(result.stdout, "-O0")
    got = toolchain_run.run(generated)

    assert (got.stdout, got.stderr, got.returncode) == (
        tree.stdout,
        tree.stderr,
        tree.returncode,
    )


def _assert_c_matches_tree(tmp_path: Path, source: str, *, repeat: int = 1) -> None:
    """Emite o C, compila e compara os três canais com o tree-walk (I1)."""
    program = tmp_path / "prog.lx"
    program.write_text(source, encoding="utf-8")

    result = _cli("build", "--emit=c", str(program))

    assert result.returncode == 0, result.stderr
    tree = run_cli("--engine=tree", str(program))
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir(exist_ok=True)
    from tests.c_backend_harness import Toolchain

    toolchain_run = Toolchain(artifacts)
    generated = toolchain_run.build(result.stdout, "-O0")
    for _ in range(repeat):
        got = toolchain_run.run(generated)

        assert (got.stdout, got.stderr, got.returncode) == (
            tree.stdout,
            tree.stderr,
            tree.returncode,
        )


@pytest.mark.backend
def test_emit_c_exception_e_runtime_error_tem_layout_e_operacoes(
    tmp_path: Path, toolchain: None
) -> None:
    """`Exception`(900)/`RuntimeError`(901) sintéticas: layout, descritor e operações."""
    _assert_c_matches_tree(
        tmp_path,
        'val e = Exception("x")\n'
        "print(e)\n"
        "print(str(e))\n"
        'print("${e}!")\n'
        "print(e.message)\n"
        'print("[" + e.site + "]")\n'
        "print(e is Exception)\n"
        "print(e is RuntimeError)\n"
        'val r = RuntimeError("y")\n'
        "print(r)\n"
        "print(r is Exception)\n"
        "print(r is RuntimeError)\n"
        "print(e == e)\n"
        "print(e == r)\n"
        "val c = e as Exception\n"
        "print(c.message)\n"
        "val C = Exception\n"
        'print(C("via binding"))\n',
    )


@pytest.mark.backend
def test_emit_c_subclasse_de_exception_imprime_nome_e_mensagem(
    tmp_path: Path, toolchain: None
) -> None:
    """`class E(Exception)` herda o prefixo `message`/`site` e imprime `E: msg`."""
    _assert_c_matches_tree(
        tmp_path,
        "class E(Exception) {\n"
        "  fn init(m: String) {\n"
        "    this.message = m\n"
        "  }\n"
        "}\n"
        'val e = E("z")\n'
        "print(e)\n"
        "print(e is Exception)\n"
        "print(e is E)\n"
        "print(e.message)\n"
        'print("[" + e.site + "]")\n',
    )


@pytest.mark.backend
def test_emit_c_super_init_em_base_sintetica_e_r1004_no_site(
    tmp_path: Path, toolchain: None
) -> None:
    """`super.init` numa base sintética não tem `init`: `R1004` no site (como o tree)."""
    _assert_c_matches_tree(
        tmp_path,
        "class E(Exception) {\n"
        "  fn init(m: String) {\n"
        "    super.init(m)\n"
        "  }\n"
        "}\n"
        'val e = E("x")\n'
        "print(e)\n",
    )


@pytest.mark.backend
def test_emit_c_exception_com_aridade_errada_e_r1005(tmp_path: Path, toolchain: None) -> None:
    """O ctor sintético é de 1 `String`: 0/2 argumentos dão `R1005` no parêntese."""
    _assert_c_matches_tree(tmp_path, "val e = Exception()\nprint(e)\n")
    _assert_c_matches_tree(tmp_path, 'val e = Exception("a", "b")\nprint(e)\n')


@pytest.mark.backend
def test_emit_c_is_exception_e_falso_para_enum(tmp_path: Path, toolchain: None) -> None:
    """`is Exception` sobre `BytesError` é `false` (o caso `bytes_result.lx`)."""
    _assert_c_matches_tree(
        tmp_path,
        'val error = BytesError.InvalidBase64("detail")\n'
        "print(error is BytesError)\n"
        "print(error is Exception)\n",
    )


@pytest.mark.backend
def test_emit_c_exception_site_no_topo_nao_herda_call_site_pendente(
    tmp_path: Path, toolchain: None
) -> None:
    """`Exception("y").site` no topo é `""`, mesmo depois de uma chamada (I1, #476).

    O ctor sintético é compartilhado; `lox_exception_site(0, 0)` no topo cairia no
    `lox_call_file`/`lox_call_line` pendente da última chamada. O tree (`current_site`
    sem frame) devolve `""`; dentro de uma chamada os dois motores devolvem o site do
    frame.
    """
    _assert_c_matches_tree(
        tmp_path,
        "fn f() -> Int { return 1 }\n"
        "print(f())\n"
        'val e = Exception("y")\n'
        'print("[" + e.site + "]")\n'
        "fn make() -> Exception {\n"
        '  return Exception("boom")\n'
        "}\n"
        'print("[" + make().site + "]")\n',
    )


@pytest.mark.backend
def test_emit_c_try_aninhado_com_return_no_finally(tmp_path: Path, toolchain: None) -> None:
    """`try`/`except`/`finally` aninhados: `return` no finally vence e roda uma vez."""
    _assert_c_matches_tree(
        tmp_path,
        "fn f(x: Int) -> Int {\n"
        "  try {\n"
        "    try {\n"
        '      if x > 0 { raise Exception("boom") }\n'
        "      return 1\n"
        "    } finally {\n"
        '      print("inner")\n'
        "    }\n"
        "  } except Exception as e {\n"
        "    print(e.message)\n"
        "    return 2\n"
        "  } finally {\n"
        '    print("outer")\n'
        "  }\n"
        "}\n"
        "print(f(1))\n"
        "print(f(0))\n",
    )


@pytest.mark.backend
def test_emit_c_break_e_continue_rodam_o_finally_do_laco(tmp_path: Path, toolchain: None) -> None:
    """`break`/`continue` só desenrolam os `finally` abertos dentro do laço."""
    _assert_c_matches_tree(
        tmp_path,
        "fn f() -> Int {\n"
        "  var total = 0\n"
        "  for i in 0..3 {\n"
        "    try {\n"
        "      if i == 1 { continue }\n"
        "      if i == 2 { break }\n"
        "      total = total + i\n"
        "    } finally {\n"
        '      print("fin ${i}")\n'
        "    }\n"
        "  }\n"
        "  return total\n"
        "}\n"
        "print(f())\n",
    )


@pytest.mark.backend
def test_emit_c_panic_capturado_e_re_raise(tmp_path: Path, toolchain: None) -> None:
    """Panic (`1 / 0`) vira `RuntimeError` no `except`; `raise;` preserva a exceção."""
    _assert_c_matches_tree(
        tmp_path,
        "fn f() -> Int {\n"
        "  try {\n"
        "    try {\n"
        "      print(1 / 0)\n"
        "    } except RuntimeError as e {\n"
        "      print(e.message)\n"
        "      raise;\n"
        "    } finally {\n"
        '      print("inner fin")\n'
        "    }\n"
        "  } except RuntimeError as e {\n"
        "    print(e.message)\n"
        "  } finally {\n"
        '    print("outer fin")\n'
        "  }\n"
        "  return 0\n"
        "}\n"
        "print(f())\n",
    )


@pytest.mark.backend
def test_emit_c_handler_binding_capturado_por_lambda(tmp_path: Path, toolchain: None) -> None:
    """O binding do `except` pode ser célula (capturado) e o finally roda no caminho normal."""
    _assert_c_matches_tree(
        tmp_path,
        "fn run() -> Nil {\n"
        "  try {\n"
        '    raise Exception("boom")\n'
        "  } except Exception as e {\n"
        '    val show = fn() => print("caught=${e.message}")\n'
        "    show()\n"
        "  } finally {\n"
        '    print("finally")\n'
        "  }\n"
        "}\n"
        "run()\n",
    )


@pytest.mark.backend
def test_emit_c_raise_this_com_message_nao_inicializado(tmp_path: Path, toolchain: None) -> None:
    """`raise this` antes de `this.message` bate com o tree capturado e não capturado.

    O binding capturado lê o bitmap (`E instance`); o não capturado também usa o
    display da instância no `lox_diag_unhandled` (#480).
    """
    _assert_c_matches_tree(
        tmp_path,
        "class E(Exception) {\n"
        "  fn init() {\n"
        "    raise this\n"
        "  }\n"
        "}\n"
        "try {\n"
        "  E()\n"
        "} except Exception as e {\n"
        "  print(e)\n"
        "}\n",
    )
    _assert_c_matches_tree(
        tmp_path,
        "class E(Exception) {\n  fn init() {\n    raise this\n  }\n}\nE()\n",
    )


@pytest.mark.backend
def test_emit_c_panic_de_indice_capturado_tem_mensagem_estavel(
    tmp_path: Path, toolchain: None
) -> None:
    """A `message` do panic formatada na pilha continua válida depois do `longjmp`.

    `containers.c::panic_index` formata num buffer local; sem a cópia para o heap GC,
    o `except` lia bytes mortos (e podia nem ser UTF-8 válido).
    """
    _assert_c_matches_tree(
        tmp_path,
        "try {\n"
        "  val xs = [1, 2]\n"
        "  print(xs[5])\n"
        "} except RuntimeError as e {\n"
        "  print(e.message)\n"
        "  print(e.site)\n"
        "}\n",
    )
    _assert_c_matches_tree(
        tmp_path,
        "try {\n  val xs = [1]\n  xs[2] = 3\n} except RuntimeError as e {\n  print(e.message)\n}\n",
    )


@pytest.mark.backend
def test_emit_c_raise_de_uniao_de_instancias_usa_o_tipo_dinamico(
    tmp_path: Path, toolchain: None
) -> None:
    """`raise e` com `e: A | B` lê nome/message/site do descritor, não de `Exception`."""
    source = (
        'class A(Exception) { fn init() { this.message = "a" } }\n'
        'class B(Exception) { fn init() { this.message = "b" } }\n'
        "fn pick(x: Bool) -> Nil { val e: A | B = A() if x else B(); raise e }\n"
    )
    _assert_c_matches_tree(tmp_path, source + "pick(false)\n")
    _assert_c_matches_tree(
        tmp_path,
        source + "try {\n"
        "  pick(true)\n"
        "} except Exception as e {\n"
        "  print(e)\n"
        "  print(e.message)\n"
        "  print(e.site)\n"
        "}\n",
    )


@pytest.mark.backend
def test_emit_c_classe_de_usuario_nao_colide_com_ids_sinteticos(
    tmp_path: Path, toolchain: None
) -> None:
    """Ids 900/901 são reservados: a 900ª classe de usuário vira 902 (#467).

    Sem o salto, `Z is Exception` seria `true` e `print(Z())` leria a palavra 2 do struct
    como `message` (o id 900 é o contrato de `runtime/strings.c`).
    """
    source = "".join(f"class C{n} {{}}\n" for n in range(1, 900))
    source += "class Z {}\nprint(Z() is Exception)\nprint(Z())\n"
    _assert_c_matches_tree(tmp_path, source)


def _host_argument(ty: Ty) -> str:
    """Literal Loxia mínimo de um parâmetro da tabela de primitivas (só emissão)."""
    if ty == STRING:
        return '"x"'
    if ty == INT:
        return "1"
    if ty == BOOL:
        return "true"
    if ty == BYTES:
        return "Bytes.empty()"
    if isinstance(ty, ListTy):
        return "[1]" if ty.element == INT else '["x"]'
    raise AssertionError(f"no host argument for {ty!r}")


@pytest.mark.backend
def test_emit_c_host_e_std_emitem_o_simbolo_da_tabela_de_primitivas(tmp_path: Path) -> None:
    """S7b: cada primitiva do kernel vira a chamada `lox_*` da tabela, com o site.

    O teste é a guarda da tabela de `emit_host.lx`: um `c_symbol`/`site` novo em
    `primitives.py` sem a linha correspondente no emissor falha aqui, em vez de virar
    `E4001` silencioso (ou um símbolo inventado). As chamadas (as 39 do S7b mais as 4 de
    `regex_engine.*` da S7d) vão num programa só (uma emissão normal e uma com
    `--sandbox`): o custo é o build do compilador, não uma invocação por primitiva — o
    que também mantém o caso abaixo do timeout do CI.
    """
    primitives = list(kernel_primitives())
    calls = []
    for primitive in primitives:
        arguments = ", ".join(_host_argument(param) for param in primitive.params)
        calls.append(f"{primitive.lox}({arguments})")
    program = tmp_path / "host.lx"
    program.write_text("\n".join(calls) + "\n", encoding="utf-8")

    result = run_cli("build", "--emit=c", str(program))

    assert result.returncode == 0, result.stderr
    sandboxed = run_cli("build", "--emit=c", "--sandbox", str(program))
    assert sandboxed.returncode == 0, sandboxed.stderr

    for index, primitive in enumerate(primitives):
        line = index + 1
        call = calls[index]
        emitted = next(
            item for item in result.stdout.splitlines() if f"{primitive.c_symbol}(" in item
        )
        if primitive.site:
            # `site: true` appenda (line, column) do parêntese de fechamento da chamada;
            # sem argumentos não existe a vírgula que separa os parâmetros.
            site = f"{line}, {len(call)})"
            if primitive.params:
                site = f", {site}"
            assert site in emitted, (primitive.lox, emitted)
        else:
            assert f", {line}, " not in emitted, (primitive.lox, emitted)

        # Perfil `--sandbox`: a negação de `is_sandbox_denied` vira o `R1000` do tree no
        # parêntese e a chamada ao host não é emitida.
        denial = f"{primitive.lox}() is not available in sandbox mode."
        if is_sandbox_denied(primitive.lox):
            assert f'lox_panic({line}, {len(call)}, "R1000", "{denial}")' in sandboxed.stdout
            assert f"{primitive.c_symbol}(" not in sandboxed.stdout, primitive.lox
        else:
            assert denial not in sandboxed.stdout, primitive.lox
            assert f"{primitive.c_symbol}(" in sandboxed.stdout, primitive.lox


_HOST_ENV = "LOX_S7B_DIR"


def _assert_host_matches_tree(tmp_path: Path, source: str) -> None:
    """Tree e binário C em diretórios isolados: o caso de host usa `LOX_S7B_DIR`.

    Diferente de `_assert_c_matches_tree`, o binário roda **antes** do tree; qualquer
    efeito no filesystem (arquivo criado, listagem) apareceria no segundo motor e a
    comparação acusaria uma diferença que não é do emissor. Cada motor recebe um
    diretório vazio próprio pelo ambiente.
    """
    program = tmp_path / "prog.lx"
    program.write_text(source, encoding="utf-8")

    result = _cli("build", "--emit=c", str(program))

    assert result.returncode == 0, result.stderr
    base = tmp_path / "isolated"
    tree_dir = base / "tree"
    c_dir = base / "c"
    tree_dir.mkdir(parents=True)
    c_dir.mkdir()
    tree = run_cli("--engine=tree", str(program), env={_HOST_ENV: str(tree_dir)})
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    from tests.c_backend_harness import Toolchain

    toolchain_run = Toolchain(artifacts)
    generated = toolchain_run.build(result.stdout, "-O0")
    got = toolchain_run.run(generated, env={_HOST_ENV: str(c_dir)})

    assert (got.stdout, got.stderr, got.returncode) == (
        tree.stdout,
        tree.stderr,
        tree.returncode,
    )


@pytest.mark.backend
def test_emit_c_host_io_fs_e_digest_batem_com_o_tree(tmp_path: Path, toolchain: None) -> None:
    """S7b: io/fs/digest/os/args com stdout/stderr/exit idênticos ao tree."""
    source = (
        'val dir = os.getenv("LOX_S7B_DIR") ?? "."\n'
        'val data = dir + "/data.txt"\n'
        "print(io.readFile(data))\n"
        'print(io.writeFile(data, "olá\\n"))\n'
        "print(io.readFile(data))\n"
        "print(fs.exists(data))\n"
        "print(fs.listDir(dir))\n"
        "val (size, _mtime, isDir) = fs.stat(data)\n"
        "print(size)\n"
        "print(isDir)\n"
        'print(io.write("A"))\n'
        "io.flush()\n"
        'print(digest.sha256("abc"))\n'
        'print(digest.sha256("ação😀"))\n'
        'print(len(digest.sha256Bytes(Bytes.fromText("abc"))))\n'
        'print(os.getenv("LOXIA_S7B_NAO_EXISTE"))\n'
        "print(args())\n"
        "time.sleep(0)\n"
    )
    _assert_host_matches_tree(tmp_path, source)


@pytest.mark.backend
def test_emit_c_host_fs_handles_batem_com_o_tree(tmp_path: Path, toolchain: None) -> None:
    """S7b: handles de `fs.open`/`read`/`readBytes`/`write`/`close` como no tree."""
    source = (
        'val dir = os.getenv("LOX_S7B_DIR") ?? "."\n'
        'val path = dir + "/handle.txt"\n'
        'val w = fs.open(path, "w")\n'
        'fs.write(w, "olá\\n")\n'
        "fs.close(w)\n"
        'val r = fs.open(path, "r")\n'
        "print(fs.read(r, 100))\n"
        "print(fs.read(r, 100))\n"
        "fs.close(r)\n"
        'val b = fs.open(path, "r")\n'
        "print(fs.readBytes(b, 3) ?? Bytes.empty())\n"
        "fs.close(b)\n"
        'val a = fs.open(path, "a")\n'
        'fs.write(a, "fim")\n'
        "fs.close(a)\n"
        "print(io.readFile(path))\n"
        "print(fs.remove(path))\n"
        "print(fs.exists(path))\n"
    )
    _assert_host_matches_tree(tmp_path, source)


@pytest.mark.backend
def test_emit_c_host_erro_de_os_tem_o_mesmo_site_e_captura(tmp_path: Path, toolchain: None) -> None:
    """Erro de host é R1000 no parêntese, catchable como RuntimeError no mesmo site."""
    path = tmp_path / "ausente.txt"
    source = (
        "fn failures() -> Nil {\n"
        f'  fs.open("{path}", "r")\n'
        "}\n"
        "try {\n"
        "  failures()\n"
        "} except RuntimeError as e {\n"
        "  print(e.message)\n"
        "}\n"
        f'fs.remove("{tmp_path}")\n'
    )
    _assert_c_matches_tree(tmp_path, source)


@pytest.mark.backend
def test_emit_c_host_aridade_avalia_argumentos_antes_do_r1005(
    tmp_path: Path, toolchain: None
) -> None:
    """S7b: o tree avalia a lista inteira antes do `R1005` de aridade da primitiva."""
    source = (
        "fn side() -> String {\n"
        '  print("S")\n'
        '  return "x"\n'
        "}\n"
        "try {\n"
        "  io.writeFile(side())\n"
        "} except RuntimeError as e {\n"
        "  print(e.message)\n"
        "}\n"
        "try {\n"
        "  digest.sha256()\n"
        "} except RuntimeError as e {\n"
        "  print(e.message)\n"
        "}\n"
    )
    _assert_c_matches_tree(tmp_path, source)


@pytest.mark.skipif(os.name != "posix", reason="spawn/pipe POSIX")
@pytest.mark.backend
def test_emit_c_host_process_bate_com_o_tree(tmp_path: Path, toolchain: None) -> None:
    """S7b: `process.*` (spawn, streams, wait, poll, close) com os três canais iguais."""
    source = (
        'val p = process.spawn(["sh", "-c", "printf hello"])\n'
        "print(p > 0)\n"
        "val out = process.stdout(p)\n"
        "print(process.read(out, 100))\n"
        "print(process.wait(p))\n"
        "process.close(p)\n"
        "print(process.poll([], 0))\n"
        'val q = process.spawn(["sh", "-c", "cat; printf done"])\n'
        "val stdin = process.stdin(q)\n"
        'print(process.write(stdin, "ping\\n"))\n'
        "process.close(stdin)\n"
        "val stdout = process.stdout(q)\n"
        "print(process.read(stdout, 100))\n"
        "print(process.wait(q))\n"
        "process.close(q)\n"
    )
    _assert_c_matches_tree(tmp_path, source)


@pytest.mark.backend
def test_emit_c_sandbox_nega_as_capacidades_ambient(tmp_path: Path, toolchain: None) -> None:
    """S7b: `--sandbox` no build vira o mesmo `R1000` no parêntese do tree/THIR."""
    program = tmp_path / "prog.lx"
    program.write_text(
        "print(1 + 2)\n"
        "try {\n"
        '  io.readFile("README.md")\n'
        "} except RuntimeError as e {\n"
        "  print(e.message)\n"
        "}\n"
        'fs.exists(".")\n',
        encoding="utf-8",
    )

    built = _cli("build", "--emit=c", "--sandbox", str(program))

    assert built.returncode == 0, built.stderr
    tree = run_cli("run", "--engine=tree", "--sandbox", str(program))
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    from tests.c_backend_harness import Toolchain

    toolchain_run = Toolchain(artifacts)
    generated = toolchain_run.build(built.stdout, "-O0")
    got = toolchain_run.run(generated)

    assert (got.stdout, got.stderr, got.returncode) == (
        tree.stdout,
        tree.stderr,
        tree.returncode,
    )


@pytest.mark.backend
@pytest.mark.slow
def test_emit_c_regex_engine_bate_com_o_tree(tmp_path: Path, toolchain: None) -> None:
    """S7d: as quatro chamadas de `regex_engine.*` batem nos três canais, sem vazar handle.

    A execução é repetida no mesmo binário: o handle de `compile` é liberado por `free` e
    a segunda execução (processo novo) tem de ver exatamente os mesmos bytes. Erro de
    handle fechado é panic `R1000` no parêntese, capturado pelo `try` como no tree.
    """
    from loxia_core.native_build import cargo_binary

    if cargo_binary() is None:
        pytest.skip("cargo não disponível")

    _assert_c_matches_tree(
        tmp_path,
        'val compiled = regex_engine.compile("([A-Za-z]+) +([0-9]+)", 0, 0)\n'
        "print(compiled)\n"
        "val handle = compiled[1]\n"
        'print(regex_engine.find(handle, "abc 42", 0))\n'
        'print(regex_engine.find(handle, "nada", 0))\n'
        "print(regex_engine.groupNames(handle))\n"
        "regex_engine.free(handle)\n"
        "regex_engine.free(handle)\n"
        "try {\n"
        '  regex_engine.find(handle, "abc 42", 0)\n'
        "} except RuntimeError as e {\n"
        "  print(e.message)\n"
        "}\n"
        "try {\n"
        '  regex_engine.compile("a", -1, 0)\n'
        "} except RuntimeError as e {\n"
        "  print(e.message)\n"
        "}\n"
        "try {\n"
        '  regex_engine.compile("a", 0, 7)\n'
        "} except RuntimeError as e {\n"
        "  print(e.message)\n"
        "}\n"
        "try {\n"
        '  regex_engine.find(1, "a", -1)\n'
        "} except RuntimeError as e {\n"
        "  print(e.message)\n"
        "}\n"
        "try {\n"
        "  regex_engine.groupNames(0)\n"
        "} except RuntimeError as e {\n"
        "  print(e.message)\n"
        "}\n"
        "try {\n"
        "  regex_engine.free(0)\n"
        "} except RuntimeError as e {\n"
        "  print(e.message)\n"
        "}\n"
        "try {\n"
        "  regex_engine.free()\n"
        "} except RuntimeError as e {\n"
        "  print(e.message)\n"
        "}\n",
        repeat=2,
    )


def test_emit_c_regex_deteccao_do_harness_nao_casa_nome_de_arquivo() -> None:
    """S7d: a detecção do harness exige a chamada real, não o nome do arquivo no `#line`."""
    from tests.c_backend_harness import emitted_uses_regex

    assert not emitted_uses_regex(
        '#line 1 "lox_regex_engine_probe.lx"\nlox_init("lox_regex_engine_probe.lx", argc, argv);\n'
    )
    assert emitted_uses_regex("value = lox_regex_engine_compile(pattern, 0, 0, 1, 2);")


@pytest.mark.backend
def test_toolchain_compartilha_runtime_entre_workers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, toolchain: None
) -> None:
    """O cache do runtime atravessa workers/execuções; `LOX_BUILD_CACHE` isola."""
    from tests.c_backend_harness import Toolchain

    cache = tmp_path / "cache"
    monkeypatch.setenv("LOX_BUILD_CACHE", str(cache))
    first = Toolchain(tmp_path / "worker-a").runtime_objects("-O0", False)
    second = Toolchain(tmp_path / "worker-b").runtime_objects("-O0", False)

    assert first == second
    assert first
    assert all(path.is_file() and path.stat().st_size > 0 for path in first)
    assert all(path.parent.is_relative_to(cache) for path in first)


def test_runtime_cache_key_separa_compilador_flags_e_capacidades() -> None:
    from loxia_core import native_link
    from tests.c_backend_harness import _runtime_cache_key

    flags = native_link.runtime_flags()
    sources = native_link.runtime_sources(regex=False)
    base = _runtime_cache_key("cc", "cc 1", "-O0", False, False, 1024, flags, sources)
    variants = [
        _runtime_cache_key("clang", "cc 1", "-O0", False, False, 1024, flags, sources),
        _runtime_cache_key("cc", "cc 2", "-O0", False, False, 1024, flags, sources),
        _runtime_cache_key("cc", "cc 1", "-O2", False, False, 1024, flags, sources),
        _runtime_cache_key("cc", "cc 1", "-O0", True, False, 1024, flags, sources),
        _runtime_cache_key("cc", "cc 1", "-O0", False, True, 1024, flags, sources),
        _runtime_cache_key("cc", "cc 1", "-O0", False, False, 2048, flags, sources),
        _runtime_cache_key("cc", "cc 1", "-O0", False, False, 1024, (*flags, "-DFOO"), sources),
    ]

    assert base not in variants
    assert len(set(variants)) == len(variants)


def test_toolchain_build_strict_anexa_warning_flags_sem_fsyntax_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.c_backend_harness import STRICT_GCC_FLAGS, WARNING_FLAGS, Toolchain

    toolchain = Toolchain(tmp_path, cc="cc")
    monkeypatch.setattr(toolchain, "_cc_version", "cc (GCC) 11.4.0")
    commands: list[list[str]] = []

    def fake_run(command: list[str]) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(toolchain, "_run", fake_run)
    monkeypatch.setattr(toolchain, "runtime_objects", lambda *args, **kwargs: ())
    toolchain.build("int main(void) { return 0; }\n", "-O0", strict=True)

    compile_command = commands[0]
    assert "-fsyntax-only" not in compile_command
    assert all(flag in compile_command for flag in WARNING_FLAGS)
    assert all(flag in compile_command for flag in STRICT_GCC_FLAGS)
    assert "-O0" in compile_command

    clang = Toolchain(tmp_path / "clang", cc="clang")
    monkeypatch.setattr(clang, "_cc_version", "Ubuntu clang version 14.0.0")
    clang_commands: list[list[str]] = []

    def fake_clang_run(command: list[str]) -> subprocess.CompletedProcess[str]:
        clang_commands.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(clang, "_run", fake_clang_run)
    monkeypatch.setattr(clang, "runtime_objects", lambda *args, **kwargs: ())
    clang.build("int main(void) { return 0; }\n", "-O0", strict=True)
    assert "-Wno-clobbered" not in clang_commands[0]

    def failing_run(command: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(command, 1, "", "warning: unused\n")

    monkeypatch.setattr(toolchain, "_run", failing_run)
    with pytest.raises(RuntimeError, match="strict flags failed"):
        toolchain.build("int main(void) { return 0; }\n", "-O0", strict=True)


def test_classify_funde_strict_no_build_o0(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """O strict vai junto com o primeiro build (`-O0`), não numa invocação à parte."""
    from tests import c_backend_harness
    from tests.inprocess import Result

    case = tmp_path / "prog.lx"
    case.write_text("print(3)\n", encoding="utf-8")
    monkeypatch.setattr(c_backend_harness, "ROOT", tmp_path)
    monkeypatch.setattr(
        c_backend_harness,
        "emit",
        lambda path: Result(0, "int main(void) { return 0; }\n", ""),
    )
    monkeypatch.setattr(c_backend_harness, "oracle", lambda path: Result(0, "3\n", ""))
    monkeypatch.setattr(c_backend_harness, "case_uses_regex", lambda path, text: False)
    builds: list[tuple[str, bool, bool]] = []

    class FakeToolchain:
        def build(
            self,
            text: str,
            optimize: str,
            *,
            sanitize: bool = False,
            regex: bool | None = None,
            heap_bytes: int = 0,
            output: Path | None = None,
            strict: bool = False,
        ) -> Path:
            builds.append((optimize, sanitize, strict))
            return tmp_path / f"{optimize}-{sanitize}"

        def run(self, binary: Path) -> Result:
            return Result(0, "3\n", "")

    toolchain: Any = FakeToolchain()
    outcome = c_backend_harness.classify(case, toolchain)

    assert outcome.status == "identical"
    assert builds == [
        ("-O0", False, True),
        ("-O2", False, False),
        ("-O2", True, False),
    ]


@pytest.mark.backend
def test_emit_c_regex_so_entra_no_build_quando_usado(tmp_path: Path, toolchain: None) -> None:
    """S7d: a unidade `regex.c` e o archive Rust só entram quando o C emitido usa regex.

    O diretório/key do cache separa builds com e sem o motor: sem essa separação, um
    `runtime-O0` populado por um caso sem regex seria reusado por um caso com regex (ou
    o contrário) e o link/execução mentiria sobre a capacidade.
    """
    from tests.c_backend_harness import Toolchain, emitted_uses_regex

    plain = _cli("build", "--emit=c", str(_program(tmp_path)))
    regex = tmp_path / "regex.lx"
    regex.write_text('regex_engine.compile("a+", 0, 0)\n', encoding="utf-8")
    with_regex = _cli("build", "--emit=c", str(regex))

    assert plain.returncode == 0, plain.stderr
    assert with_regex.returncode == 0, with_regex.stderr
    assert not emitted_uses_regex(plain.stdout)
    assert emitted_uses_regex(with_regex.stdout)

    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    toolchain_run = Toolchain(artifacts)
    base = toolchain_run.runtime_objects("-O0", False, regex=False)
    extra = toolchain_run.runtime_objects("-O0", False, regex=True)

    assert not any(object_.name == "regex.o" for object_ in base)
    assert any(object_.name == "regex.o" for object_ in extra)
    assert {object_.parent for object_ in base}.isdisjoint({object_.parent for object_ in extra})


@pytest.mark.backend
def test_emit_c_repr_de_any_e_string_opcional_bate_com_o_tree(
    tmp_path: Path, toolchain: None
) -> None:
    """`repr` de `Any` cita String (como o tree) e `String?` nil devolve "nil"."""
    _assert_c_matches_tree(
        tmp_path,
        'val dynamic: Any = "loxia"\n'
        "print(repr(dynamic))\n"
        "val absent: String? = nil\n"
        "print(repr(absent))\n"
        'val present: String? = "x"\n'
        "print(repr(present))\n"
        "print(repr(nil))\n"
        "print(repr(1))\n"
        'print(repr(Bytes.fromText("x")))\n'
        "print(repr([1, 2]))\n",
    )


@pytest.mark.backend
def test_emit_c_host_readfile_utf8_e_diretorio_bate_com_o_tree(
    tmp_path: Path, toolchain: None
) -> None:
    """S7b: `io.readFile` valida UTF-8 e trata diretório como erro, como o tree.

    O C devolvia os bytes inválidos e tratava um diretório como arquivo vazio; o tree
    devolve `nil` nos dois (só um arquivo vazio, válido, é `""`).
    """
    dirs = {}
    for name in ("tree", "c"):
        directory = tmp_path / name
        directory.mkdir()
        (directory / "bad.bin").write_bytes(b"\xff\xfe")
        (directory / "empty.bin").write_bytes(b"")
        dirs[name] = directory
    program = tmp_path / "prog.lx"
    program.write_text(
        'val dir = os.getenv("LOX_S7B_DIR") ?? "."\n'
        'print(io.readFile(dir + "/bad.bin"))\n'
        "print(io.readFile(dir))\n"
        'print(io.readFile(dir + "/missing.bin"))\n'
        'print(io.readFile(dir + "/empty.bin"))\n',
        encoding="utf-8",
    )

    built = _cli("build", "--emit=c", str(program))
    assert built.returncode == 0, built.stderr
    tree = run_cli("--engine=tree", str(program), env={_HOST_ENV: str(dirs["tree"])})
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    from tests.c_backend_harness import Toolchain

    toolchain_run = Toolchain(artifacts)
    generated = toolchain_run.build(built.stdout, "-O0")
    got = toolchain_run.run(generated, env={_HOST_ENV: str(dirs["c"])})

    assert (got.stdout, got.stderr, got.returncode) == (
        tree.stdout,
        tree.stderr,
        tree.returncode,
    )


@pytest.mark.skipif(os.name != "posix", reason="process.* é POSIX")
@pytest.mark.backend
def test_emit_c_host_term_e_restantes_batem_com_o_tree(tmp_path: Path, toolchain: None) -> None:
    """S7b: `io.writeErr`, `term.*` e `process.kill` compilam e rodam como o tree."""
    program = tmp_path / "prog.lx"
    program.write_text(
        'io.writeErr("E")\n'
        "print(term.size())\n"
        "term.raw(false)\n"
        "print(term.read(0, 4))\n"
        'val p = process.spawn(["sh", "-c", "exit 0"])\n'
        "print(process.wait(p))\n"
        "print(process.kill(p))\n"
        "process.close(p)\n"
        "print(process.poll([], 0))\n",
        encoding="utf-8",
    )

    built = _cli("build", "--emit=c", str(program))
    assert built.returncode == 0, built.stderr
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    from tests.c_backend_harness import Toolchain

    toolchain_run = Toolchain(artifacts)
    generated = toolchain_run.build(built.stdout, "-O0")
    got = subprocess.run(
        [str(generated)],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=120,
        check=False,
    )
    want = subprocess.run(
        [sys.executable, str(ENTRYPOINT), "--engine=tree", str(program)],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=120,
        check=False,
    )

    assert (got.stdout, got.stderr, got.returncode) == (
        want.stdout,
        want.stderr,
        want.returncode,
    )
