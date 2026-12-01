# SPDX-License-Identifier: MIT OR Apache-2.0
"""Loader de módulos e privacidade `_` (ADR-0073)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from loxia_core.diagnostics.error_reporter import ErrorReporter
from loxia_core.diagnostics.source import SourceMap
from loxia_core.frontend.expr import Call, Variable
from loxia_core.frontend.parser import Parser
from loxia_core.frontend.scanner import Scanner
from loxia_core.frontend.stmt import Function, Return
from loxia_core.loader.loader import ModuleLoader

ROOT = Path(__file__).resolve().parents[1]
ENTRYPOINT = ROOT / "main.py"


def _run(path: Path, *flags: str) -> subprocess.CompletedProcess[str]:
    # O contrato destes testes é o do interpretador; `--check` não executa.
    engine = (
        ()
        if any(flag in {"--check", "--dump-ast"} or flag.startswith("--emit") for flag in flags)
        else ("--engine=tree",)
    )
    return subprocess.run(
        [sys.executable, str(ENTRYPOINT), *engine, *flags, str(path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def _project(tmp_path: Path) -> Path:
    (tmp_path / "dtos").mkdir()
    (tmp_path / "dtos" / "dtoA.lx").write_text(
        "class DtoA {\n"
        "  val nome: String\n"
        "  init(nome: String) { this.nome = nome }\n"
        "  fn publico() -> String { return this.nome }\n"
        '  fn _segredo() -> String { return "x" }\n'
        "}\n"
        "enum Status { Ativo, Inativo }\n"
        'fn helper() -> String { return "ok" }\n'
        'fn _oculto() -> String { return "x" }\n',
        encoding="utf-8",
    )
    return tmp_path


def test_from_importa_publicos(tmp_path: Path) -> None:
    root = _project(tmp_path)
    main = root / "main.lx"
    main.write_text(
        "from dtos.dtoA import DtoA, Status, helper\n"
        """print(DtoA("a").publico())
"""
        """print(Status.Ativo)
"""
        """print(helper())
""",
        encoding="utf-8",
    )

    result = _run(main)

    assert result.returncode == 0, result.stderr
    assert result.stdout == "a\nStatus.Ativo\nok\n"


def test_namespace_e_alias(tmp_path: Path) -> None:
    root = _project(tmp_path)
    main = root / "main.lx"
    main.write_text(
        "import dtos.dtoA as d\n"
        """print(d.DtoA("b").publico())
"""
        """print(d.helper())
""",
        encoding="utf-8",
    )

    result = _run(main)

    assert result.returncode == 0, result.stderr
    assert result.stdout == "b\nok\n"


def test_privado_e_rejeitado_em_from_e_namespace(tmp_path: Path) -> None:
    root = _project(tmp_path)
    from_main = root / "from.lx"
    from_main.write_text("from dtos.dtoA import _oculto\n", encoding="utf-8")
    ns_main = root / "ns.lx"
    ns_main.write_text(
        """import dtos.dtoA as d
print(d._oculto)
""",
        encoding="utf-8",
    )

    for main in (from_main, ns_main):
        result = _run(main)
        assert result.returncode == 65
        assert "private" in result.stderr


def test_pasta_nao_e_modulo(tmp_path: Path) -> None:
    root = _project(tmp_path)
    main = root / "main.lx"
    main.write_text("from dtos import dtoA\n", encoding="utf-8")

    result = _run(main)

    assert result.returncode == 65
    assert "Module 'dtos' not found." in result.stderr


def test_ciclo_de_funcoes_e_permitido(tmp_path: Path) -> None:
    # ADR-0165: the evaluator split needs mutually recursive modules; the shared
    # types stay in a leaf module so field lookup never crosses the cycle.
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
    main = tmp_path / "principal.lx"
    main.write_text(
        "from avaliador import avalia\n"
        "from valores import Estado, Valor\n"
        "\n"
        "print(avalia(Estado(), Valor(4)))\n",
        encoding="utf-8",
    )

    checked = _run(main, "--check")
    assert checked.returncode == 0, checked.stderr

    first = _run(main)
    second = _run(main)
    assert first.returncode == 0, first.stderr
    assert first.stdout == second.stdout == "10\n"
    assert first.stderr == second.stderr == ""

    dumped = _run(main, "--dump-ast")
    assert dumped.returncode == 0, dumped.stderr
    functions = [line.split()[1] for line in dumped.stdout.splitlines() if line.startswith("(fn ")]
    assert functions.index("executor$executa") < functions.index("avaliador$avalia")
    assert dumped.stdout.splitlines()[-1].startswith("(expr ")


def test_ordem_achatada_e_pos_ordem(tmp_path: Path) -> None:
    (tmp_path / "c.lx").write_text("fn c() -> Int { return 1 }\n", encoding="utf-8")
    (tmp_path / "a.lx").write_text("import c\n\nfn a() -> Int { return c.c() }\n", encoding="utf-8")
    (tmp_path / "b.lx").write_text("import c\n\nfn b() -> Int { return c.c() }\n", encoding="utf-8")
    main = tmp_path / "principal.lx"
    main.write_text("import a\nimport b\n\nprint(a.a() + b.b())\n", encoding="utf-8")

    checked = _run(main, "--check")
    assert checked.returncode == 0, checked.stderr
    interpreted = _run(main)
    assert interpreted.returncode == 0, interpreted.stderr
    assert interpreted.stdout == "2\n"

    dumped = _run(main, "--dump-ast")
    assert dumped.returncode == 0, dumped.stderr
    declarations = [
        line.split()[1]
        for line in dumped.stdout.splitlines()
        if line.startswith("(fn ") or line.startswith("(class ")
    ]
    assert declarations == ["c$c", "a$a", "b$b"]
    assert dumped.stdout.splitlines()[-1].startswith("(expr ")


def test_ciclo_superclasse_fora_de_ordem(tmp_path: Path) -> None:
    (tmp_path / "base.lx").write_text(
        "import sub\n\nclass Base {\n  var b: Int = 1\n}\n",
        encoding="utf-8",
    )
    (tmp_path / "sub.lx").write_text(
        "from base import Base\n\nclass Sub(Base) {\n  var s: Int = 2\n}\n",
        encoding="utf-8",
    )
    main = tmp_path / "principal.lx"
    # Importing `base` first puts `sub` before `base` in the flattened program.
    main.write_text(
        "from base import Base\nfrom sub import Sub\n\nprint(Sub().b)\n",
        encoding="utf-8",
    )

    result = _run(main, "--check")

    assert result.returncode == 65
    assert "error[E3028]" in result.stderr
    assert "Superclass 'Base' must be declared before class 'Sub'." in result.stderr
    assert "R1003" not in result.stderr


def test_campo_cross_ciclo_aponta_folha(tmp_path: Path) -> None:
    (tmp_path / "avaliador.lx").write_text(
        "import executor\n"
        "\n"
        "class Estado {\n"
        "  var n: Int = 0\n"
        "}\n"
        "\n"
        "fn avalia(e: Estado) -> Int {\n"
        "  return executor.executa(e)\n"
        "}\n",
        encoding="utf-8",
    )
    (tmp_path / "executor.lx").write_text(
        "from avaliador import Estado\n\nfn executa(e: Estado) -> Int {\n  return e.n\n}\n",
        encoding="utf-8",
    )
    main = tmp_path / "principal.lx"
    main.write_text(
        "from avaliador import Estado, avalia\n\nprint(avalia(Estado()))\n",
        encoding="utf-8",
    )

    result = _run(main, "--check")

    assert result.returncode == 65
    assert "Undefined property 'n'." in result.stderr
    assert "move it to a module outside the cycle" in result.stderr


def test_modulo_so_declara(tmp_path: Path) -> None:
    (tmp_path / "m.lx").write_text(
        """print(1)
""",
        encoding="utf-8",
    )
    main = tmp_path / "main.lx"
    main.write_text("import m\n", encoding="utf-8")

    result = _run(main)

    assert result.returncode == 65
    assert "only imports, functions, classes, interfaces, enums and type aliases" in result.stderr


def test_importa_type_alias(tmp_path: Path) -> None:
    (tmp_path / "types.lx").write_text(
        "type UserId = Int\ntype Nomes = List[String]\nfn eco(x: UserId) -> UserId { return x }\n",
        encoding="utf-8",
    )
    main = tmp_path / "main.lx"
    main.write_text(
        "from types import UserId, Nomes, eco\n"
        "val id: UserId = 7\n"
        'val nomes: Nomes = ["a"]\n'
        """print(eco(id))
"""
        """print(nomes)
""",
        encoding="utf-8",
    )

    result = _run(main)

    assert result.returncode == 0, result.stderr
    assert result.stdout == '7\n["a"]\n'


def test_display_de_classe_de_modulo_preserva_nome(tmp_path: Path) -> None:
    root = _project(tmp_path)
    main = root / "main.lx"
    main.write_text(
        "from dtos.dtoA import DtoA\n"
        """print(DtoA("a"))
""",
        encoding="utf-8",
    )

    result = _run(main)

    assert result.returncode == 0, result.stderr
    assert result.stdout == "DtoA instance\n"


def test_erro_de_checker_aponta_o_arquivo_do_modulo(tmp_path: Path) -> None:
    """ADR-0075: o span carrega a origem real, não o arquivo da entrada."""
    (tmp_path / "mod.lx").write_text('fn f() -> Int {\n  return "boom"\n}\n', encoding="utf-8")
    main = tmp_path / "main.lx"
    main.write_text("import mod\n\nprint(mod.f())\n", encoding="utf-8")

    result = _run(main, "--check")

    assert result.returncode == 65
    assert "mod.lx:2:3: error[E3001]: Expected Int, found String." in result.stderr
    assert "main.lx:2" not in result.stderr
    assert '2 |   return "boom"' in result.stderr
    assert "  |   ^" in result.stderr


def test_erro_de_checker_em_modulo_aninhado_nao_vira_basename(tmp_path: Path) -> None:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "mod.lx").write_text(
        'fn f() -> Int {\n  return "boom"\n}\n', encoding="utf-8"
    )
    main = tmp_path / "main.lx"
    main.write_text("import pkg.mod\n\nprint(pkg.mod.f())\n", encoding="utf-8")

    result = _run(main, "--check")

    assert result.returncode == 65
    assert "pkg/mod.lx:2:3: error[E3001]" in result.stderr, result.stderr


def test_erro_de_resolver_aponta_o_arquivo_do_modulo(tmp_path: Path) -> None:
    (tmp_path / "mod.lx").write_text(
        "fn f() -> Int {\n  val x = 1\n  x = 2\n  return x\n}\n",
        encoding="utf-8",
    )
    main = tmp_path / "main.lx"
    main.write_text("import mod\n\nprint(mod.f())\n", encoding="utf-8")

    result = _run(main, "--check")

    assert result.returncode == 65
    assert "mod.lx:3:3: error[E2002]" in result.stderr
    assert "3 |   x = 2" in result.stderr


def test_json_do_checker_traz_span_do_modulo(tmp_path: Path) -> None:
    (tmp_path / "mod.lx").write_text('fn f() -> Int {\n  return "boom"\n}\n', encoding="utf-8")
    main = tmp_path / "main.lx"
    main.write_text("import mod\n\nprint(mod.f())\n", encoding="utf-8")

    result = _run(main, "--check", "--error-format=json")
    payload = json.loads(result.stdout)
    span = payload["diagnostics"][0]["span"]

    assert span["file"] == "mod.lx"
    assert span["start"]["line"] == 2
    assert span["start"]["column"] == 3
    assert span["start"]["offset"] > 0


def test_rewriter_preserva_posicao_do_token(tmp_path: Path) -> None:
    """O rewriter renomeia `f` para `a$f`; posição e arquivo não podem se perder."""
    (tmp_path / "a.lx").write_text("fn f() -> Int { return 1 }\n", encoding="utf-8")
    line = "fn h() -> Int { return g(f) }"
    (tmp_path / "b.lx").write_text(
        f"from a import f\nfn g(x: Int) -> Int {{ return x }}\n{line}\n",
        encoding="utf-8",
    )

    reporter = ErrorReporter()
    reporter.file = "main.lx"
    source = "import b\n"
    statements = Parser(Scanner(source, reporter).scan_tokens(), reporter=reporter).parse()
    assert statements is not None
    loaded = ModuleLoader(reporter, SourceMap(), tmp_path).load(statements, "main.lx")
    assert loaded is not None

    function = next(
        stmt for stmt in loaded if isinstance(stmt, Function) and stmt.display_name == "h"
    )
    return_stmt = next(stmt for stmt in function.body if isinstance(stmt, Return))
    call = return_stmt.value
    assert isinstance(call, Call)
    argument = call.arguments[0]
    assert isinstance(argument, Variable)

    assert argument.name.lexeme.endswith("$f")
    assert argument.name.file == "b.lx"
    assert argument.name.column == line.index("f)") + 1
    assert argument.name.offset > 0


def test_erro_de_runtime_aponta_o_modulo_e_o_frame(tmp_path: Path) -> None:
    """ADR-0089: o runtime também usa o arquivo do módulo e mostra o call site."""
    (tmp_path / "mod.lx").write_text(
        "fn f(x: Int) -> Int {\n  return x // 0\n}\n", encoding="utf-8"
    )
    main = tmp_path / "main.lx"
    main.write_text("import mod\n\nprint(mod.f(1))\n", encoding="utf-8")

    result = _run(main)

    assert result.returncode == 70
    assert "mod.lx:2:12: error[R1002]: Division by zero not allowed" in result.stderr
    assert "  at f (main.lx:3:14)\n" in result.stderr


def _write_iface_module(root: Path) -> None:
    (root / "lib_iface.lx").write_text(
        "interface Named {\n"
        "  fn name() -> String\n"
        "}\n"
        "class C implements Named {\n"
        '  fn name() -> String { return "c" }\n'
        "}\n",
        encoding="utf-8",
    )


def _write_iface_main(root: Path) -> Path:
    main = root / "main.lx"
    main.write_text(
        "from lib_iface import Named, C\n"
        "val a: Any = C()\n"
        "print(a is Named)\n"
        "print((a as Named).name())\n",
        encoding="utf-8",
    )
    return main


def test_interface_importada_is_as(tmp_path: Path) -> None:
    _write_iface_module(tmp_path)
    interpreted = _run(_write_iface_main(tmp_path))

    assert interpreted.returncode == 0, interpreted.stderr
    assert interpreted.stdout == "true\nc\n"


@pytest.mark.backend
def test_interface_importada_is_as_no_backend(tmp_path: Path) -> None:
    _write_iface_module(tmp_path)
    main = _write_iface_main(tmp_path)
    interpreted = _run(main)
    assert interpreted.returncode == 0, interpreted.stderr

    binary = tmp_path / "app"
    built = _run(main, "--emit=exe", "-o", str(binary))
    assert built.returncode == 0, built.stderr
    native = subprocess.run([str(binary)], capture_output=True, text=True, check=False)
    assert native.returncode == 0, native.stderr
    assert native.stdout == interpreted.stdout


def test_interface_importada_diagnostico_usa_nome_local(tmp_path: Path) -> None:
    _write_iface_module(tmp_path)
    runtime = tmp_path / "runtime.lx"
    runtime.write_text(
        "from lib_iface import Named\nval a: Any = 1\nprint(a as Named)\n",
        encoding="utf-8",
    )
    interpreted = _run(runtime)
    assert interpreted.returncode == 70
    assert "Can't cast value to Named." in interpreted.stderr

    runtime_class = tmp_path / "runtime_class.lx"
    runtime_class.write_text(
        "from lib_iface import C\nval a: Any = 1\nprint(a as C)\n",
        encoding="utf-8",
    )
    interpreted_class = _run(runtime_class)
    assert interpreted_class.returncode == 70
    assert "Can't cast value to C." in interpreted_class.stderr

    static = tmp_path / "static.lx"
    static.write_text(
        "from lib_iface import Named\nclass Other {}\nprint(Other() as Named)\n",
        encoding="utf-8",
    )
    checked = _run(static, "--check")
    assert checked.returncode == 65
    assert "Can't cast Other to Named." in checked.stderr


@pytest.mark.backend
def test_interface_importada_diagnostico_no_backend(tmp_path: Path) -> None:
    _write_iface_module(tmp_path)
    runtime = tmp_path / "runtime.lx"
    runtime.write_text(
        "from lib_iface import Named\nval a: Any = 1\nprint(a as Named)\n",
        encoding="utf-8",
    )
    interpreted = _run(runtime)
    assert interpreted.returncode == 70
    assert "Can't cast value to Named." in interpreted.stderr

    binary = tmp_path / "app"
    built = _run(runtime, "--emit=exe", "-o", str(binary))
    assert built.returncode == 0, built.stderr
    native = subprocess.run([str(binary)], capture_output=True, text=True, check=False)
    assert native.returncode == 70
    assert "Can't cast value to Named." in native.stderr
