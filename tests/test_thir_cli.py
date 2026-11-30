# SPDX-License-Identifier: MIT OR Apache-2.0
"""`run --engine=thir`: a superfície do THIR eval na F3 (ADR-0157, #284/S1).

O avaliador é um binário: o contrato de três canais só é observável num processo de
verdade, então o smoke e a recusa rodam por `subprocess`; a validação de flags e a
higiene do payload (modo `0600`, forma `canonical`) rodam in-process.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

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
@pytest.mark.parametrize(
    "case",
    [
        "tests/cases/int_division.lx",
        "tests/cases/comparison.lx",
        "tests/cases/bitwise.lx",
        "tests/cases/bitwise_precedence.lx",
        "tests/cases/functions.lx",
        "tests/cases/closures.lx",
        "tests/cases/recursion.lx",
        "tests/cases/while.lx",
        "tests/cases/for.lx",
        "tests/cases/scope_identity.lx",
        "tests/cases/equality.lx",
        "tests/cases/string_order.lx",
        "tests/cases/errors/val_redeclare_global.lx",
        "tests/cases/errors/assign_val_global.lx",
        "tests/cases/stack_depth_ok.lx",
        "tests/cases/for_in_capture.lx",
        "tests/cases/generic_local_shadow.lx",
        "tests/cases/list_literal.lx",
        "tests/cases/list_index.lx",
        "tests/cases/list_equality.lx",
        "tests/cases/list_iteration.lx",
        "tests/cases/list_stringify.lx",
        "tests/cases/list_cycle.lx",
        "tests/cases/map_equality.lx",
        "tests/cases/map_stringify.lx",
        "tests/cases/map_cycle.lx",
        "tests/cases/classes.lx",
        "tests/cases/class_fields.lx",
        "tests/cases/class_initializer.lx",
        "tests/cases/inheritance_super_init.lx",
        "tests/cases/super_with_this.lx",
        "tests/cases/fields_val_var.lx",
        "tests/cases/class_bound_method.lx",
        "tests/cases/class_identity_as.lx",
        "tests/cases/any_interface.lx",
        "tests/cases/local_class_shadow_block.lx",
        "tests/cases/closure_reassign.lx",
        "tests/cases/tuple_destructure.lx",
        "tests/cases/exceptions.lx",
        "tests/cases/exception_site.lx",
        "tests/cases/try_return_cleanup.lx",
        "tests/cases/try_finally_scope.lx",
        "tests/cases/try_handler_value_return.lx",
        "tests/cases/try_continue_cleanup.lx",
        "tests/cases/try_handler_finally_capture.lx",
        "tests/cases/stack_exception.lx",
        "tests/cases/stack_exception_user.lx",
        "tests/cases/match_literals.lx",
        "tests/cases/match_capture.lx",
        "tests/cases/result_match_inference.lx",
        "tests/cases/enums.lx",
        "tests/cases/entry_main_ok.lx",
        "tests/cases/entry_main_err.lx",
        "tests/cases/entry_main_order.lx",
        "tests/cases/entry_main_alias.lx",
        "tests/cases/stack_trace.lx",
        "tests/cases/stack_trace_cap.lx",
        "tests/cases/stack_overflow.lx",
    ],
)
def test_engine_thir_bate_com_o_oraculo_nos_tres_canais(case: str) -> None:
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


@requires_toolchain
@pytest.mark.parametrize(
    ("payload", "code", "expected"),
    [
        ("{}", "E4002", "has no 'k'"),
        ('{"k":"TModule"}', "E4002", "has no schema_version"),
        ('{"k":"TModule","schema_version":1}', "E4002", "has no statement list"),
        (
            '{"k":"TModule","schema_version":2,"statements":[]}',
            "E4002",
            "unsupported THIR schema_version 2",
        ),
        (
            '{"k":"TModule","schema_version":1,"statements":[],"decls":[],"entry":7}',
            "E4002",
            "entry does not name a function",
        ),
    ],
)
def test_payload_invalido_e_erro_de_contrato(
    tmp_path: Path, payload: str, code: str, expected: str
) -> None:
    """Payload corrompido/legado morre no contrato (E4001/E4002), nunca em R1008/traceback."""
    from loxia import thir_eval

    binary = thir_eval.Evaluator().ensure()
    assert binary is not None
    path = tmp_path / "payload.json"
    path.write_text(payload, encoding="utf-8")

    done = subprocess.run(
        [str(binary), str(path)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    assert done.returncode == 65, done.stderr
    assert f"error[{code}]" in done.stderr, done.stderr
    assert expected in done.stderr, done.stderr
    assert "R1008" not in done.stderr
    assert "Traceback" not in done.stderr


@requires_toolchain
def test_payload_minimo_valido_executa(tmp_path: Path) -> None:
    from loxia import thir_eval

    binary = thir_eval.Evaluator().ensure()
    assert binary is not None
    path = tmp_path / "payload.json"
    path.write_text(
        '{"k":"TModule","schema_version":1,"statements":[],"decls":[],"entry":null,'
        '"source_path":"mini.lx"}',
        encoding="utf-8",
    )

    done = subprocess.run(
        [str(binary), str(path)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")


@requires_toolchain
def test_bordas_numericas_e_identidade_batem_com_o_oraculo(tmp_path: Path) -> None:
    """inf/NaN, Int >= 2^53, identidade de função/builtin e `args()` (achados do converge)."""
    source = tmp_path / "bordas.lx"
    source.write_text(
        "print(1.0e400)\n"
        "print(-1.0e400)\n"
        "print(1.0e400 - 1.0e400)\n"
        "print(1.0e400 > 0.0)\n"
        "print(9007199254740993 == 9007199254740992)\n"
        "print(9007199254740993 > 9007199254740992)\n"
        "print(9007199254740993 != 9007199254740992)\n"
        "fn identidade() -> Nil {\n  return\n}\n"
        "fn com_default(a: Float = 1.0e400) -> Float {\n  return a\n}\n"
        "print(identidade == identidade)\n"
        "print(identidade == print)\n"
        "print(print == print)\n"
        "print(com_default())\n"
        "print(args())\n",
        encoding="utf-8",
    )

    thir = _cli("run", "--engine=thir", str(source), "--", "a", "b")
    oracle = _cli("--interpret", str(source), "--", "a", "b")

    assert (thir.returncode, thir.stdout, thir.stderr) == (
        oracle.returncode,
        oracle.stdout,
        oracle.stderr,
    )


@requires_toolchain
def test_engine_thir_resolve_generica_local_pelo_decl(tmp_path: Path) -> None:
    """Função genérica local é monomorfizada pelo `Decl`: o ref carrega GLOBAL e não há
    captura. O avaliador tem que achar o valor no frame da ativação — inclusive quando a
    chamada vem de uma closure aninhada, captura mutável ou recursão (regressão do #284)."""
    source = tmp_path / "generica_local.lx"
    source.write_text(
        "fn apply(f: fn() -> Int) -> Int {\n"
        "  return f()\n"
        "}\n"
        "fn outer(n: Int) -> Int {\n"
        "  fn g[T]() -> Int {\n"
        "    return n\n"
        "  }\n"
        "  fn h() -> Int {\n"
        "    return g()\n"
        "  }\n"
        "  return apply(h)\n"
        "}\n"
        "fn counter() -> Int {\n"
        "  var total = 0\n"
        "  fn bump[T](x: Int, unused: T) -> Int {\n"
        "    total = total + x\n"
        "    return total\n"
        "  }\n"
        "  bump(1, nil)\n"
        "  bump(2, nil)\n"
        "  return total\n"
        "}\n"
        "fn rec() -> Int {\n"
        "  fn loop[T](n: Int) -> Int {\n"
        "    if n <= 0 {\n"
        "      return 100\n"
        "    }\n"
        "    return loop(n - 1) + 1\n"
        "  }\n"
        "  return loop(5)\n"
        "}\n"
        "print(outer(1))\n"
        "print(outer(2))\n"
        "print(counter())\n"
        "print(rec())\n",
        encoding="utf-8",
    )

    thir = _cli("run", "--engine=thir", str(source))
    oracle = _cli("--interpret", str(source))

    assert (thir.returncode, thir.stdout, thir.stderr) == (0, "1\n2\n3\n105\n", "")
    assert (thir.returncode, thir.stdout, thir.stderr) == (
        oracle.returncode,
        oracle.stdout,
        oracle.stderr,
    )


@requires_toolchain
def test_engine_thir_containers_batem_com_o_oraculo(tmp_path: Path) -> None:
    """Ciclos, métodos, tuplas, spread/variádicas e a guarda de mutação na iteração."""
    source = tmp_path / "containers.lx"
    source.write_text(
        "val xs: List[Any] = []\n"
        "xs.push(xs)\n"
        "print(xs)\n"
        "print(xs == xs)\n"
        'val m: Map[String, Any] = {"a": 1}\n'
        'print(m.get("z"))\n'
        'print(m.has("a"))\n'
        'print(m.remove("a"))\n'
        "print(m)\n"
        'val pair = (1, "a")\n'
        "print(pair[1])\n"
        "for item in (1, 2) {\n"
        "  print(item)\n"
        "}\n"
        "fn sum(...xs: Int) -> Int {\n"
        "  var total = 0\n"
        "  for x in xs {\n"
        "    total = total + x\n"
        "  }\n"
        "  return total\n"
        "}\n"
        "print(sum(...[1, 2, 3]))\n"
        'args().push("z")\n'
        "print(args())\n"
        "val ys = [1, 2]\n"
        "for y in ys {\n"
        "  ys.push(3)\n"
        "}\n",
        encoding="utf-8",
    )

    thir = _cli("run", "--engine=thir", str(source), "--", "a")
    oracle = _cli("--interpret", str(source), "--", "a")

    expected = '[[...]]\ntrue\nnil\ntrue\n1\n{}\na\n1\n2\n6\n["a"]\n'
    assert thir.returncode == 70
    assert thir.stdout == expected
    assert "Can't modify a list while iterating over it." in thir.stderr
    assert (thir.returncode, thir.stdout, thir.stderr) == (
        oracle.returncode,
        oracle.stdout,
        oracle.stderr,
    )


@requires_toolchain
def test_engine_thir_classes_e_excecoes_nativas(tmp_path: Path) -> None:
    """Classe/instância/campo/método/`super`/`is`/`as`, e `Exception`/`RuntimeError`."""
    source = tmp_path / "classes.lx"
    source.write_text(
        "class Base {\n"
        "  var x: Int\n"
        "  fn init(x: Int) {\n"
        "    this.x = x\n"
        "  }\n"
        "  fn soma(y: Int) -> Int {\n"
        "    return this.x + y\n"
        "  }\n"
        "}\n"
        "class Sub(Base) {\n"
        "  fn init(x: Int) {\n"
        "    super.init(x)\n"
        "    this.x = this.x + 10\n"
        "  }\n"
        "  fn soma(y: Int) -> Int {\n"
        "    return super.soma(y) + 1\n"
        "  }\n"
        "}\n"
        "val s: Base = Sub(5)\n"
        "print(s.x)\n"
        "print(s.soma(1))\n"
        "print(s is Sub)\n"
        "print(Sub(1) as Base)\n"
        'val e = Exception("boom")\n'
        "print(e)\n"
        "print(e.message)\n"
        "print(e.site)\n"
        "print(e is Exception)\n"
        "print(e is RuntimeError)\n"
        'print(RuntimeError("bad") is Exception)\n'
        "class MyError(Exception) {\n"
        "  fn init() {\n"
        '    this.message = "custom"\n'
        "  }\n"
        "}\n"
        "val m = MyError()\n"
        "print(m)\n"
        "print(m is Exception)\n"
        "print(m is MyError)\n",
        encoding="utf-8",
    )

    thir = _cli("run", "--engine=thir", str(source))
    oracle = _cli("--interpret", str(source))

    assert (thir.returncode, thir.stdout, thir.stderr) == (
        oracle.returncode,
        oracle.stdout,
        oracle.stderr,
    )
    assert thir.stdout == (
        "15\n"
        "17\n"
        "true\n"
        "Sub instance\n"
        "Exception: boom\n"
        "boom\n"
        "\n"
        "true\n"
        "false\n"
        "true\n"
        "MyError: custom\n"
        "true\n"
        "true\n"
    )


@requires_toolchain
def test_engine_thir_try_raise_match_e_entry(tmp_path: Path) -> None:
    """Rethrow, finally em return/erro, match com wildcard e a borda `main -> Result`."""
    source = tmp_path / "controle.lx"
    source.write_text(
        "enum E { A, B }\n"
        "fn rethrow() -> Nil {\n"
        "  try {\n"
        '    raise Exception("x")\n'
        "  } except Exception as e {\n"
        "    raise\n"
        "  }\n"
        "}\n"
        "try {\n"
        "  rethrow()\n"
        "} except Exception as e {\n"
        "  print(e.message)\n"
        "} finally {\n"
        '  print("finally")\n'
        "}\n"
        "fn com_return() -> Int {\n"
        "  try {\n"
        "    return 1\n"
        "  } finally {\n"
        '    print("cleanup")\n'
        "  }\n"
        "}\n"
        "print(com_return())\n"
        "print(match E.A {\n"
        "  E.B => 1\n"
        "  _ => 2\n"
        "})\n"
        "print(match 7 {\n"
        '  1 => "um"\n'
        '  7 => "sete"\n'
        '  _ => "outro"\n'
        "})\n"
        "print(match nil {\n"
        '  nil => "nil"\n'
        '  _ => "outro"\n'
        "})\n"
        "fn main() -> Result[Int, String] {\n"
        '  print("main")\n'
        '  return Result.Err("entrada")\n'
        "}\n",
        encoding="utf-8",
    )

    thir = _cli("run", "--engine=thir", str(source))
    oracle = _cli("--interpret", str(source))

    assert (thir.returncode, thir.stdout, thir.stderr) == (
        oracle.returncode,
        oracle.stdout,
        oracle.stderr,
    )
    assert thir.returncode == 70
    assert thir.stdout == "x\nfinally\ncleanup\n1\n2\nsete\nnil\nmain\n"
    assert thir.stderr == "error[R1016]: entrada\n"


@requires_toolchain
def test_engine_thir_sandbox_nega_as_mesmas_primitivas(tmp_path: Path) -> None:
    program = tmp_path / "sandbox.lx"
    program.write_text(
        'print("antes")\n'
        'print(os.getenv("LOX_THIR_SANDBOX"))\n'
        "try {\n"
        '  print(fs.exists("/"))\n'
        "} except RuntimeError as error {\n"
        "  print(error.message)\n"
        "}\n"
        "try {\n"
        '  print(io.readFile("/etc/hosts"))\n'
        "} except RuntimeError as error {\n"
        "  print(error.message)\n"
        "}\n"
        'io.write("fim\\n")\n',
        encoding="utf-8",
    )

    oracle = _cli("run", "--interpret", "--sandbox", str(program))
    thir = _cli("run", "--engine=thir", "--sandbox", str(program))

    assert (thir.returncode, thir.stdout, thir.stderr) == (
        oracle.returncode,
        oracle.stdout,
        oracle.stderr,
    )
    assert "fs.exists() is not available in sandbox mode." in thir.stdout
    assert "io.readFile() is not available in sandbox mode." in thir.stdout
    assert "nil" in thir.stdout


@requires_toolchain
def test_engine_thir_ignora_sandbox_do_ambiente(tmp_path: Path) -> None:
    program = tmp_path / "ambient.lx"
    program.write_text('print(fs.exists("."))\n', encoding="utf-8")
    environment = dict(os.environ, LOX_THIR_SANDBOX="1")

    oracle = subprocess.run(
        [sys.executable, str(ENTRYPOINT), "run", "--interpret", str(program)],
        capture_output=True,
        text=True,
        cwd=ROOT,
        env=environment,
        check=False,
    )
    thir = subprocess.run(
        [sys.executable, str(ENTRYPOINT), "run", "--engine=thir", str(program)],
        capture_output=True,
        text=True,
        cwd=ROOT,
        env=environment,
        check=False,
    )

    assert (thir.returncode, thir.stdout, thir.stderr) == (
        oracle.returncode,
        oracle.stdout,
        oracle.stderr,
    )
    assert thir.stdout == "true\n"


@requires_toolchain
def test_engine_thir_renderiza_namespaces_nativos(tmp_path: Path) -> None:
    program = tmp_path / "namespaces.lx"
    program.write_text(
        "print(fs)\n"
        "print(Int)\n"
        "print(Float)\n"
        "print(math)\n"
        "print(io)\n"
        "print(os)\n"
        "print(time)\n"
        "print(digest)\n"
        "print(Bytes)\n"
        "print(regex_engine)\n"
        "print(len)\n"
        "print(Result)\n"
        "print(BytesError)\n",
        encoding="utf-8",
    )

    oracle = _cli("run", "--interpret", str(program))
    thir = _cli("run", "--engine=thir", str(program))

    assert (thir.returncode, thir.stdout, thir.stderr) == (
        oracle.returncode,
        oracle.stdout,
        oracle.stderr,
    )
    assert "<native module regex_engine>" in thir.stdout
    assert "<native module fs>" in thir.stdout
    assert "<native fn>" in thir.stdout


@requires_toolchain
def test_engine_thir_ciclo_de_modulos(tmp_path: Path) -> None:
    """ADR-0165: mutually recursive modules must run identically on the THIR route."""
    (tmp_path / "valores.lx").write_text(
        "class Estado {\n"
        "  var n: Int = 0\n"
        "}\n"
        "class Valor {\n"
        "  var v: Int\n"
        "  init(v: Int) { this.v = v }\n"
        "}\n",
        encoding="utf-8",
    )
    (tmp_path / "avaliador.lx").write_text(
        "import executor\n"
        "from valores import Estado, Valor\n"
        "\n"
        "fn avalia(e: Estado, v: Valor) -> Int {\n"
        "  return executor.executa(e, v)\n"
        "}\n",
        encoding="utf-8",
    )
    (tmp_path / "executor.lx").write_text(
        "import avaliador\n"
        "from valores import Estado, Valor\n"
        "\n"
        "fn executa(e: Estado, v: Valor) -> Int {\n"
        "  if v.v <= 0 {\n"
        "    return e.n\n"
        "  }\n"
        "  e.n = e.n + v.v\n"
        "  return avaliador.avalia(e, Valor(v.v - 1))\n"
        "}\n",
        encoding="utf-8",
    )
    entry = tmp_path / "principal.lx"
    entry.write_text(
        "from avaliador import avalia\n"
        "from valores import Estado, Valor\n"
        "\n"
        "print(avalia(Estado(), Valor(4)))\n",
        encoding="utf-8",
    )

    thir = _cli("run", "--engine=thir", str(entry))
    oracle = _cli("run", "--interpret", str(entry))

    assert (thir.returncode, thir.stdout, thir.stderr) == (
        oracle.returncode,
        oracle.stdout,
        oracle.stderr,
    )
    assert thir.stdout == "10\n"
