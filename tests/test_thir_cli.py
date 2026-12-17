# SPDX-License-Identifier: MIT OR Apache-2.0
"""`run --engine=thir`: a superfície do THIR eval na F3 (ADR-0157, #284/S1).

O avaliador é um binário: o contrato de três canais só é observável num processo de
verdade, então o smoke e a recusa rodam por `subprocess`; a validação de flags e a
higiene do payload (modo `0600`, forma `canonical`) rodam in-process.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from loxia_core.thir.model import THIR_SCHEMA_VERSION
from tests.inprocess import run_cli
from tests.thir_support import missing_toolchain

ROOT = Path(__file__).resolve().parents[1]
ENTRYPOINT = ROOT / "main.py"

pytestmark = pytest.mark.backend

_MISSING_TOOLCHAIN: str | None = missing_toolchain()

requires_toolchain = pytest.mark.skipif(
    _MISSING_TOOLCHAIN is not None, reason=_MISSING_TOOLCHAIN or ""
)


def _cli(
    *args: str, timeout: int = 120, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """CLI num processo real: o avaliador é um filho e escreve nos fds do processo."""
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
    oracle = run_cli("--engine=tree", case)

    assert (thir.returncode, thir.stdout, thir.stderr) == (
        oracle.returncode,
        oracle.stdout,
        oracle.stderr,
    )


@requires_toolchain
def test_engine_thir_reproduz_erro_de_runtime_com_exit_70() -> None:
    case = "tests/cases/errors/division_by_zero.lx"
    thir = _cli("run", "--engine=thir", case)
    oracle = run_cli("--engine=tree", case)

    assert thir.returncode == 70
    assert (thir.stdout, thir.stderr) == (oracle.stdout, oracle.stderr)


@requires_toolchain
def test_raise_nao_tratado_imprime_o_trace_como_o_oraculo(tmp_path: Path) -> None:
    """Regressão do fuzz: o R1010 de um `raise` não tratado precisa do `at ...`."""
    case = tmp_path / "raise_trace.lx"
    case.write_text(
        "from std.property import forAll, intRange\n"
        "from std.test import expect\n"
        "forAll(intRange(0, 5), fn(n: Int) {\n"
        "  expect(n < 0).toBe(true)\n"
        "})\n",
        encoding="utf-8",
    )
    thir = _cli("run", "--engine=thir", str(case))
    oracle = run_cli("--engine=tree", str(case))

    assert thir.returncode == 70
    assert (thir.stdout, thir.stderr) == (oracle.stdout, oracle.stderr)
    assert "  at forAll (" in thir.stderr


@requires_toolchain
def test_field_nao_inicializado_sem_site_como_o_oraculo(tmp_path: Path) -> None:
    """Regressão do fuzz: R1013 sem token não leva `<unknown>:0:1:` no THIR."""
    case = tmp_path / "field_site.lx"
    case.write_text(
        'class E(Exception) {\n  fn init(m: String) {\n  }\n}\nE("x")\n',
        encoding="utf-8",
    )
    thir = _cli("run", "--engine=thir", str(case))
    oracle = run_cli("--engine=tree", str(case))

    assert thir.returncode == 70
    assert (thir.stdout, thir.stderr) == (oracle.stdout, oracle.stderr)
    assert "error[R1013]: Field 'message' must be initialized." in thir.stderr
    assert "<unknown>" not in thir.stderr


@requires_toolchain
def test_var_depois_de_val_redeclara_immutable(tmp_path: Path) -> None:
    """Regressão do fuzz: o `val` no meio de `var`/`val`/`var` precisa virar imutável."""
    case = tmp_path / "var_val_var.lx"
    case.write_text("var fuzz = 0\nval fuzz = 0\nvar fuzz = 0\n", encoding="utf-8")
    thir = _cli("run", "--engine=thir", str(case))
    oracle = run_cli("--engine=tree", str(case))

    assert thir.returncode == 70
    assert (thir.stdout, thir.stderr) == (oracle.stdout, oracle.stderr)
    assert ":3:5: error[R1009]" in thir.stderr


@requires_toolchain
def test_val_redeclarado_aponta_a_segunda_declaracao(tmp_path: Path) -> None:
    """Regressão do fuzz: o R1009 aponta a primeira redeclaração, não a última."""
    case = tmp_path / "redeclare.lx"
    case.write_text("val x = 0\nval x = 1\nval x = 2\n", encoding="utf-8")
    thir = _cli("run", "--engine=thir", str(case))
    oracle = run_cli("--engine=tree", str(case))

    assert thir.returncode == 70
    assert (thir.stdout, thir.stderr) == (oracle.stdout, oracle.stderr)
    assert ":2:5: error[R1009]" in thir.stderr


@requires_toolchain
def test_engine_thir_atribuicao_indefinida_e_r1003() -> None:
    """Regressão do S7 (#284): `UNRESOLVED` é R1003 (undefined), não R1009 (immutable).

    O `state.lx` caía no fallback de imutabilidade para qualquer storage que não fosse
    LOCAL/CAPTURE/GLOBAL; o tree-walk e o lowering respondem R1003 no mesmo site.
    """
    case = "tests/cases/errors/undefined_assignment.lx"
    thir = _cli("run", "--engine=thir", case)
    oracle = run_cli("--engine=tree", case)

    assert (thir.returncode, thir.stdout, thir.stderr) == (
        oracle.returncode,
        oracle.stdout,
        oracle.stderr,
    )
    assert "R1003" in thir.stderr
    assert "R1009" not in thir.stderr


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
    oracle = run_cli("--engine=tree", case)

    assert (thir.returncode, thir.stdout, thir.stderr) == (
        oracle.returncode,
        oracle.stdout,
        oracle.stderr,
    )
    document = json.loads(payload.read_text(encoding="utf-8"))
    assert document["k"] == "TModule"
    assert document["schema_version"] == THIR_SCHEMA_VERSION
    # O caminho de exibição do payload é o do programa, nunca o do temporário (I3).
    assert document["source_path"] == case


@requires_toolchain
@pytest.mark.skipif(
    os.name != "posix" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="precisa de permissões POSIX efetivas (root ignora o diretório)",
)
def test_cache_nao_gravavel_roda_pelo_fallback(tmp_path: Path) -> None:
    """#419: o `store` cai no scratch quando o cache não é gravável; o binário sobrevive."""
    cache = tmp_path / "cache"
    kind = cache / "thir-eval"
    kind.mkdir(parents=True)
    kind.chmod(0o555)
    try:
        thir = _cli(
            "run",
            "--engine=thir",
            "tests/cases/int_division.lx",
            env={"LOX_BUILD_CACHE": str(cache)},
        )
    finally:
        kind.chmod(0o755)
    oracle = run_cli("--engine=tree", "tests/cases/int_division.lx")

    assert (thir.returncode, thir.stdout, thir.stderr) == (
        oracle.returncode,
        oracle.stdout,
        oracle.stderr,
    )
    # O cache é desempenho: um diretório somente-leitura não pode virar erro de execução.
    assert not any(kind.glob("*")), "o fallback não publica no cache"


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
    oracle = _cli("--engine=tree", str(source), "--", "a", "b")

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
    oracle = _cli("--engine=tree", str(source))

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
    oracle = _cli("--engine=tree", str(source), "--", "a")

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
    oracle = _cli("--engine=tree", str(source))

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
    oracle = _cli("--engine=tree", str(source))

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
        "try {\n"
        "  print(term.size())\n"
        "} except RuntimeError as error {\n"
        "  print(error.message)\n"
        "}\n"
        'io.write("fim\\n")\n',
        encoding="utf-8",
    )

    oracle = _cli("run", "--engine=tree", "--sandbox", str(program))
    thir = _cli("run", "--engine=thir", "--sandbox", str(program))

    assert (thir.returncode, thir.stdout, thir.stderr) == (
        oracle.returncode,
        oracle.stdout,
        oracle.stderr,
    )
    assert "fs.exists() is not available in sandbox mode." in thir.stdout
    assert "io.readFile() is not available in sandbox mode." in thir.stdout
    assert "term.size() is not available in sandbox mode." in thir.stdout
    assert "nil" in thir.stdout


@requires_toolchain
def test_engine_thir_ignora_sandbox_do_ambiente(tmp_path: Path) -> None:
    program = tmp_path / "ambient.lx"
    program.write_text('print(fs.exists("."))\n', encoding="utf-8")
    environment = dict(os.environ, LOX_THIR_SANDBOX="1")

    oracle = subprocess.run(
        [sys.executable, str(ENTRYPOINT), "run", "--engine=tree", str(program)],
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

    oracle = _cli("run", "--engine=tree", str(program))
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
    oracle = _cli("run", "--engine=tree", str(entry))

    assert (thir.returncode, thir.stdout, thir.stderr) == (
        oracle.returncode,
        oracle.stdout,
        oracle.stderr,
    )
    assert thir.stdout == "10\n"


@requires_toolchain
def test_engine_thir_term_size_is_a_list(tmp_path: Path) -> None:
    program = tmp_path / "term_size.lx"
    program.write_text(
        "fn main() -> Result[Nil, String] {\n"
        "  val dimensions = term.size()\n"
        "  print(len(dimensions))\n"
        "  print(dimensions[0])\n"
        "  print(dimensions[1])\n"
        "  return Result.Ok(nil)\n"
        "}\n",
        encoding="utf-8",
    )
    result = _cli("run", "--engine=thir", str(program))
    assert result.returncode == 0, result.stderr
    assert result.stdout == "2\n0\n0\n"


@requires_toolchain
def test_superclasse_indefinida_e_r1003_no_site_da_variavel(tmp_path: Path) -> None:
    """Fuzz 2026-12-01: `class B(A)` com `A` fora de escopo é R1003, não R1014.

    O `declareClass` consultava o registro de classes por nome e dobrava "nome não
    ligado" em `nil`, respondendo R1014 "Superclass must be a class."; o tree-walk
    avalia a variável (R1003) e só depois exige que seja classe. O caso não entra no
    corpus: o backend recusa herança de superclasse não resolvida (E4001, lacuna).
    """
    case = tmp_path / "undefined_superclass.lx"
    case.write_text(
        "if true {\n  class Doughnut {\n  }\n}\nclass BostonCream(Doughnut) {\n}\n",
        encoding="utf-8",
    )
    thir = _cli("run", "--engine=thir", str(case))
    oracle = run_cli("--engine=tree", str(case))

    assert (thir.returncode, thir.stdout, thir.stderr) == (
        oracle.returncode,
        oracle.stdout,
        oracle.stderr,
    )
    assert "R1003" in thir.stderr
    assert "Undefined variable 'Doughnut'." in thir.stderr
    assert "R1014" not in thir.stderr


@requires_toolchain
def test_cast_para_classe_de_modulo_usa_o_nome_local() -> None:
    """Fuzz 2026-12-01: o R1011 vazava `std$jsonrpc$RpcFailure` no lugar de `RpcFailure`.

    O `tyDisplay` do avaliador lia o nome do tipo cru; o `ty.display` do checker usa o
    nome local (`_short_name`), que é o que o programa escreveu.
    """
    case = "tests/cases/cast_module_class.lx"
    thir = _cli("run", "--engine=thir", case)
    oracle = run_cli("--engine=tree", case)

    assert (thir.returncode, thir.stdout, thir.stderr) == (
        oracle.returncode,
        oracle.stdout,
        oracle.stderr,
    )
    assert "Can't cast value to RpcFailure." in thir.stdout
    assert "$" not in thir.stdout


def _json_core(payload: dict[str, Any]) -> list[tuple[Any, ...]]:
    """Núcleo do envelope (ADR-0169): sem `end`/`offset`, que o THIR não tem."""
    core: list[tuple[Any, ...]] = []
    for item in payload["diagnostics"]:
        span = item["span"] or {}
        start = span.get("start") or {}
        core.append(
            (
                item["code"],
                item["phase"],
                item["message"],
                span.get("file"),
                start.get("line"),
                start.get("column"),
                item["trace"],
            )
        )
    return core


@requires_toolchain
def test_engine_thir_json_emits_the_v2_envelope() -> None:
    result = _cli("run", "--engine=thir", "--json", "tests/cases/int_division.lx")

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stderr)
    assert payload["schema_version"] == 2
    assert payload["engine"] == "thir"
    assert payload["success"] is True
    assert payload["diagnostics"] == []


@requires_toolchain
def test_engine_thir_json_matches_the_tree_core() -> None:
    case = "tests/cases/errors/division_by_zero.lx"

    thir = _cli("run", "--engine=thir", "--json", case)
    tree = _cli("run", "--engine=tree", "--json", case)

    assert thir.returncode == tree.returncode == 70
    assert _json_core(json.loads(thir.stderr)) == _json_core(json.loads(tree.stderr))


@requires_toolchain
def test_engine_thir_is_gradual_like_the_tree(tmp_path: Path) -> None:
    case = tmp_path / "gradual.lx"
    case.write_text("fn soma(a, b) {\n  return a + b\n}\nprint(soma(1, 2))\n", encoding="utf-8")

    thir = _cli("run", "--engine=thir", str(case))
    tree = _cli("run", "--engine=tree", str(case))

    assert thir.returncode == tree.returncode == 0
    assert thir.stdout == tree.stdout == "3\n"


@requires_toolchain
def test_engine_thir_short_and_runtime_bytes_match_the_tree() -> None:
    """O tree não colore runtime nem com `--color=always`; o THIR também não (I1)."""
    case = "tests/cases/errors/division_by_zero.lx"

    for flag in ("--error-format=short", "--color=always"):
        thir = _cli("run", "--engine=thir", flag, case)
        tree = _cli("run", "--engine=tree", flag, case)

        assert (thir.returncode, thir.stdout, thir.stderr) == (
            tree.returncode,
            tree.stdout,
            tree.stderr,
        )
        assert "\x1b[" not in thir.stderr
        if flag == "--error-format=short":
            assert "  at " not in thir.stderr


@requires_toolchain
def test_engine_thir_json_main_err_is_r1016(tmp_path: Path) -> None:
    case = tmp_path / "main_err.lx"
    case.write_text(
        'fn main() -> Result[Int, String] {\n  return Result.Err("boom")\n}\n', encoding="utf-8"
    )

    result = _cli("run", "--engine=thir", "--json", str(case))

    assert result.returncode == 70
    diagnostic = json.loads(result.stderr)["diagnostics"][0]
    assert diagnostic["code"] == "R1016"
    assert diagnostic["span"] is None


@requires_toolchain
@requires_toolchain
def test_engine_thir_trace_has_no_ansi_and_matches_the_tree(tmp_path: Path) -> None:
    case = tmp_path / "trace.lx"
    case.write_text(
        "fn f(n: Int) -> Float {\n"
        "  if n == 0 { return 1 / 0 }\n"
        "  return g(n - 1)\n"
        "}\n"
        "fn g(n: Int) -> Float {\n"
        "  return f(n)\n"
        "}\n"
        "print(f(3))\n",
        encoding="utf-8",
    )

    thir = _cli("run", "--engine=thir", "--color=always", str(case))
    tree = _cli("run", "--engine=tree", "--color=always", str(case))
    payload = _cli("run", "--engine=thir", "--json", str(case))

    assert (thir.returncode, thir.stdout, thir.stderr) == (
        tree.returncode,
        tree.stdout,
        tree.stderr,
    )
    assert "  at " in thir.stderr
    assert "\x1b[" not in thir.stderr
    assert "\x1b[" not in payload.stderr


@requires_toolchain
def test_engine_thir_json_main_err_aceita_mensagem_vazia(tmp_path: Path) -> None:
    case = tmp_path / "main_empty.lx"
    case.write_text(
        'fn main() -> Result[Int, String] {\n  return Result.Err("")\n}\n', encoding="utf-8"
    )
    tree = _cli("run", "--engine=tree", "--json", str(case))

    result = _cli("run", "--engine=thir", "--json", str(case))

    assert result.returncode == tree.returncode == 70
    thir = json.loads(result.stderr)["diagnostics"][0]
    expected = json.loads(tree.stderr)["diagnostics"][0]
    assert thir["code"] == expected["code"] == "R1016"
    assert thir["message"] == expected["message"] == ""


def test_engine_thir_json_out_keeps_program_channels(tmp_path: Path) -> None:
    case = tmp_path / "io.lx"
    case.write_text('print("out");\nio.writeErr("err\\n");\n', encoding="utf-8")
    envelope = tmp_path / "envelope.json"

    result = _cli("run", "--engine=thir", "--json", "--json-out", str(envelope), str(case))

    assert result.returncode == 0
    assert result.stdout == "out\n"
    assert result.stderr == "err\n"
    assert json.loads(envelope.read_text(encoding="utf-8"))["engine"] == "thir"


@requires_toolchain
@requires_toolchain
def test_engine_thir_json_os_exit_emits_an_empty_envelope(tmp_path: Path) -> None:
    case = tmp_path / "exit.lx"
    case.write_text("os.exit(65)\n", encoding="utf-8")

    result = _cli("run", "--engine=thir", "--json", str(case))

    assert result.returncode == 65
    payload = json.loads(result.stderr)
    assert payload["engine"] == "thir"
    assert payload["exit_code"] == 65
    assert payload["diagnostics"] == []


def test_engine_thir_json_lines_has_start_and_summary() -> None:
    case = "tests/cases/errors/division_by_zero.lx"

    result = _cli("run", "--engine=thir", "--json-lines", case)

    assert result.returncode == 70
    events = [json.loads(line) for line in result.stderr.splitlines()]
    assert [event["event"] for event in events] == ["start", "diagnostic", "summary"]
    assert events[1]["code"] == "R1002"


def test_engine_thir_debug_is_refused_by_meaning() -> None:
    result = _cli("run", "--engine=thir", "--debug", "tests/cases/int_division.lx")

    assert result.returncode == 2
    assert "--debug requires the compiled engine" in result.stderr
