# SPDX-License-Identifier: MIT OR Apache-2.0
"""`loxia fix`: só `safe`, dry-run/apply, idempotência e unsafe preservado."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

from tests.inprocess import Result, run_cli

UNUSED = """fn f() -> Int {
  val unused = 1
  return 41 + 1
}
print(f())
"""

TYPO = """fn f() -> Nil {
  val unused = 1
  prin("x")
}
"""


def run_fix(path: Path, *args: str) -> Result:
    return run_cli("fix", str(path), *args)


def run_program(path: Path) -> Result:
    return run_cli("run", "--engine=tree", str(path))


def test_dry_run_nao_escreve(tmp_path: Path) -> None:
    path = tmp_path / "unused.lx"
    path.write_text(UNUSED, encoding="utf-8")
    result = run_fix(path)
    assert result.returncode == 0, result.stderr
    assert "aplicaria" in result.stdout
    assert path.read_text(encoding="utf-8") == UNUSED


def test_apply_renomeia_e_preserva_comportamento(tmp_path: Path) -> None:
    path = tmp_path / "unused.lx"
    path.write_text(UNUSED, encoding="utf-8")
    before = run_program(path)
    result = run_fix(path, "--apply")
    assert result.returncode == 0, result.stderr
    fixed = path.read_text(encoding="utf-8")
    assert "val _unused_" in fixed
    assert "val unused" not in fixed
    after = run_program(path)
    assert after.stdout == before.stdout
    again = run_fix(path, "--apply", "--json")
    payload = json.loads(again.stdout)
    assert payload["applied"] == 0


def test_unsafe_nao_e_aplicado(tmp_path: Path) -> None:
    path = tmp_path / "typo.lx"
    path.write_text(TYPO, encoding="utf-8")
    result = run_fix(path, "--apply")
    assert result.returncode == 1
    assert "unsafe" in result.stderr
    fixed = path.read_text(encoding="utf-8")
    assert 'prin("x")' in fixed
    assert "val _unused_" in fixed


def test_json_resume(tmp_path: Path) -> None:
    path = tmp_path / "unused.lx"
    path.write_text(UNUSED, encoding="utf-8")
    result = run_fix(path, "--apply", "--json")
    payload = json.loads(result.stdout)
    assert payload["schema_version"] == 1
    assert payload["applied"] == 1
    assert payload["remaining_errors"] == 0


MODULE = """fn used() -> Int {
  return 1
}
fn unused() -> Int {
  return 2
}
"""


def test_w1002_remove_unused_import(tmp_path: Path) -> None:
    module = tmp_path / "mod.lx"
    module.write_text(MODULE, encoding="utf-8")
    entry = tmp_path / "main.lx"
    entry.write_text("from mod import unused;\nprint(1)\n", encoding="utf-8")
    before = run_program(entry)
    assert before.returncode == 0
    check = run_cli("check", "--json", str(entry))
    assert '"W1002"' in check.stdout
    assert '"applicability": "safe"' in check.stdout
    result = run_fix(entry, "--apply")
    assert result.returncode == 0, result.stderr
    assert "from mod import" not in entry.read_text(encoding="utf-8")
    after = run_program(entry)
    assert after.stdout == before.stdout


def test_w1002_nao_marca_uso_em_tipo(tmp_path: Path) -> None:
    module = tmp_path / "types.lx"
    module.write_text(
        "class Thing {\n  val value: Int\n  init(value: Int) { this.value = value }\n}\n",
        encoding="utf-8",
    )
    entry = tmp_path / "main.lx"
    entry.write_text(
        "from types import Thing\nval thing: Thing = Thing(1)\nprint(thing.value)\n",
        encoding="utf-8",
    )
    check = run_cli("check", "--json", str(entry))
    assert check.returncode == 0, check.stdout
    assert '"W1002"' not in check.stdout


def test_run_nao_emite_w1002(tmp_path: Path) -> None:
    module = tmp_path / "mod.lx"
    module.write_text(MODULE, encoding="utf-8")
    entry = tmp_path / "main.lx"
    entry.write_text("from mod import unused;\nprint(1)\n", encoding="utf-8")
    result = run_program(entry)
    assert result.returncode == 0
    assert result.stderr == ""


def test_e2002_e_e2009_nao_sao_aplicados(tmp_path: Path) -> None:
    local = tmp_path / "local.lx"
    local.write_text(
        "fn f() -> Int {\n  val x = 1\n  x = 2\n  return x\n}\n",
        encoding="utf-8",
    )
    field = tmp_path / "field.lx"
    field.write_text(
        "class C {\n  val value: Int\n  init() { this.value = 1 }\n"
        "  fn bump() -> Nil { this.value = 2 }\n}\n",
        encoding="utf-8",
    )
    for path in (local, field):
        result = run_fix(path, "--apply")
        assert result.returncode == 1
        assert "unsafe" in result.stderr
        assert "val " in path.read_text(encoding="utf-8")


def test_e3004_local_e_safe_e_aplicado(tmp_path: Path) -> None:
    source = """fn outer() -> Int {
  fn inner(x = 1) { return 2 }
  return inner()
}
print(outer())
"""
    path = tmp_path / "annotation.lx"
    path.write_text(source, encoding="utf-8")
    before = run_program(path)
    result = run_fix(path, "--apply")
    assert result.returncode == 0, result.stderr
    fixed = path.read_text(encoding="utf-8")
    assert "fn inner(x: Int = 1) -> Int" in fixed
    after = run_program(path)
    assert after.stdout == before.stdout


def test_e3004_publico_e_unsafe_nao_e_aplicado(tmp_path: Path) -> None:
    source = "fn f(x = 1) -> Int { return x }\nprint(f())\n"
    path = tmp_path / "annotation_public.lx"
    path.write_text(source, encoding="utf-8")
    result = run_fix(path, "--apply")
    assert result.returncode == 1
    assert "unsafe" in result.stderr
    assert path.read_text(encoding="utf-8") == source


def test_e3004_sem_tipo_exato_nao_ganha_fix(tmp_path: Path) -> None:
    source = "fn f(x) -> Int { return x }\nprint(f(1))\n"
    path = tmp_path / "annotation_unknown.lx"
    path.write_text(source, encoding="utf-8")
    checked = run_cli("check", "--json", str(path))
    payload = json.loads(checked.stdout)
    diagnostic = next(item for item in payload["diagnostics"] if item["code"] == "E3004")
    assert diagnostic["fixes"] == []


def _apply_fix_edits(source: str, fix: dict[str, object]) -> str:
    data = source.encode("utf-8")
    edits = cast(list[dict[str, Any]], fix["edits"])
    for edit in sorted(
        edits,
        key=lambda item: cast(dict[str, Any], item["span"])["start"]["offset"],
        reverse=True,
    ):
        span = cast(dict[str, Any], edit["span"])
        start = span["start"]["offset"]
        end = span["end"]["offset"]
        data = data[:start] + cast(str, edit["new_text"]).encode() + data[end:]
    return data.decode("utf-8")


def test_fixes_unsafe_produzem_codigo_valido(tmp_path: Path) -> None:
    cases = {
        "duplicate": (
            "fn f() -> Int {\n  val x = 1\n  val x = 2\n  return x\n}\n",
            "E2001",
        ),
        "field": ("class C {\n  val x: Int\n}\n", "E3016"),
        "return": (
            "fn f() -> Int {\n  if (true) {\n    return 1\n  }\n}\n",
            "E3018",
        ),
        "arity": ("fn f(a: Int) -> Int { return a }\nprint(f(1, 2, 3))\n", "E3002"),
        "override": (
            "class A {\n  fn m(x: Int) -> Int { return x }\n}\n"
            "class B(A) {\n  fn m() -> Int { return 1 }\n}\n",
            "E3015",
        ),
        "annotation": (
            "fn f(x = 1) -> Int { return x }\nprint(f())\n",
            "E3004",
        ),
    }
    for name, (source, code) in cases.items():
        path = tmp_path / f"{name}.lx"
        path.write_text(source, encoding="utf-8")
        checked = run_cli("check", "--json", str(path))
        payload = json.loads(checked.stdout)
        diagnostic = next(item for item in payload["diagnostics"] if item["code"] == code)
        fixed = _apply_fix_edits(source, diagnostic["fixes"][0])
        path.write_text(fixed, encoding="utf-8")
        after = run_cli("check", str(path))
        assert after.returncode == 0, (name, fixed, after.stdout)


def _e3016_fixes(source: str, tmp_path: Path, name: str = "case.lx") -> tuple[Path, dict[str, Any]]:
    path = tmp_path / name
    path.write_text(source, encoding="utf-8")
    checked = run_cli("check", "--json", str(path))
    payload = json.loads(checked.stdout)
    diagnostic = next(item for item in payload["diagnostics"] if item["code"] == "E3016")
    return path, diagnostic


SAFE_WIRE = (
    "class User {\n"
    "  val id: Int\n"
    "  val name: String\n"
    "\n"
    "  fn init(id: Int, name: String) {\n"
    "    this.id = id\n"
    "  }\n"
    "}\n"
)


def test_e3016_wire_existing_parameter_is_safe(tmp_path: Path) -> None:
    path, diagnostic = _e3016_fixes(SAFE_WIRE, tmp_path)

    assert diagnostic["fixes"][0]["applicability"] == "safe"
    assert "Wire parameter 'name'" in diagnostic["fixes"][0]["message"]

    result = run_fix(path, "--apply")

    assert result.returncode == 0, result.stderr
    fixed = path.read_text(encoding="utf-8")
    assert "this.name = name" in fixed
    assert run_cli("check", str(path)).returncode == 0
    assert run_cli("fmt", "--check", str(path)).returncode == 0
    again = run_fix(path, "--apply", "--json")
    assert json.loads(again.stdout)["applied"] == 0


USER_ADD = (
    "class User {\n"
    "  val id: Int\n"
    "  val name: String\n"
    "\n"
    "  fn init(id: Int) {\n"
    "    this.id = id\n"
    "  }\n"
    "}\n"
)


def test_e3016_generate_parameter_is_unsafe(tmp_path: Path) -> None:
    path, diagnostic = _e3016_fixes(USER_ADD, tmp_path)
    fix = diagnostic["fixes"][0]

    assert fix["applicability"] == "unsafe"
    assert "Add parameter 'name'" in fix["message"]
    result = run_fix(path, "--apply")
    assert result.returncode == 1
    assert path.read_text(encoding="utf-8") == USER_ADD

    fixed = _apply_fix_edits(USER_ADD, fix)
    path.write_text(fixed, encoding="utf-8")
    assert "fn init(id: Int, name: String)" in fixed
    assert "this.name = name" in fixed
    assert run_cli("check", str(path)).returncode == 0
    assert run_cli("fmt", "--check", str(path)).returncode == 0


NO_INIT = "class C {\n  val x: Int\n}\n"


def test_e3016_generate_init_when_missing(tmp_path: Path) -> None:
    path, diagnostic = _e3016_fixes(NO_INIT, tmp_path)
    fix = diagnostic["fixes"][0]

    assert fix["applicability"] == "unsafe"
    assert "Generate 'init' with 'x'" in fix["message"]
    fixed = _apply_fix_edits(NO_INIT, fix)
    path.write_text(fixed, encoding="utf-8")
    assert "fn init(x: Int)" in fixed
    assert "this.x = x" in fixed
    assert run_cli("check", str(path)).returncode == 0
    assert run_cli("fmt", "--check", str(path)).returncode == 0


def test_e3016_does_not_generate_init_with_super_init(tmp_path: Path) -> None:
    source = (
        "class A {\n"
        "  val x: Int\n"
        "\n"
        "  fn init(x: Int) {\n"
        "    this.x = x\n"
        "  }\n"
        "}\n"
        "\n"
        "class B(A) {\n"
        "  val y: Int\n"
        "}\n"
    )
    _path, diagnostic = _e3016_fixes(source, tmp_path, "b.lx")

    assert all("Generate" not in fix["message"] for fix in diagnostic["fixes"])
    assert any("Initialize" in fix["message"] for fix in diagnostic["fixes"])


def test_e3016_multi_return_has_no_wiring_fix(tmp_path: Path) -> None:
    source = (
        "class C {\n"
        "  val x: Int\n"
        "\n"
        "  fn init() {\n"
        "    if (true) {\n"
        "      return\n"
        "    }\n"
        "    this.x = 1\n"
        "  }\n"
        "}\n"
    )
    _path, diagnostic = _e3016_fixes(source, tmp_path, "multi.lx")

    assert all(fix["applicability"] == "unsafe" for fix in diagnostic["fixes"])
    assert all("Initialize" in fix["message"] for fix in diagnostic["fixes"])


def test_e3016_reassigned_parameter_has_no_safe_fix(tmp_path: Path) -> None:
    source = "class C {\n  val y: Int\n\n  fn init(var y: Int) {\n    y = 2\n  }\n}\n"
    _path, diagnostic = _e3016_fixes(source, tmp_path, "reassigned.lx")

    assert all(fix["applicability"] != "safe" for fix in diagnostic["fixes"])


def test_e3016_top_level_binding_has_no_generated_parameter(tmp_path: Path) -> None:
    source = "class C {\n  val y: Int\n\n  fn init() {\n    val y = 1\n  }\n}\n"
    _path, diagnostic = _e3016_fixes(source, tmp_path, "shadowed.lx")

    assert all("Add parameter" not in fix["message"] for fix in diagnostic["fixes"])
    assert all(fix["applicability"] != "safe" for fix in diagnostic["fixes"])


def test_e3016_type_mismatch_has_no_safe_fix(tmp_path: Path) -> None:
    source = "class C {\n  val y: String\n\n  fn init(y: Int) {\n  }\n}\n"
    _path, diagnostic = _e3016_fixes(source, tmp_path, "type.lx")

    assert all(fix["applicability"] != "safe" for fix in diagnostic["fixes"])


def test_e3016_add_parameter_before_optional(tmp_path: Path) -> None:
    source = "class C {\n  val y: Int\n\n  fn init(a: Int = 1) {}\n}\n"
    path, diagnostic = _e3016_fixes(source, tmp_path, "optional.lx")
    fix = diagnostic["fixes"][0]

    assert "Add parameter 'y'" in fix["message"]
    fixed = _apply_fix_edits(source, fix)
    path.write_text(fixed, encoding="utf-8")
    assert "fn init(y: Int, a: Int = 1)" in fixed
    assert run_cli("check", str(path)).returncode == 0
    assert run_cli("fmt", "--check", str(path)).returncode == 0


def test_e3016_same_line_init_body_stays_parseable(tmp_path: Path) -> None:
    source = 'class C {\n  val x: Int\n\n  fn init(x: Int) { print("hi") }\n}\n'
    path = tmp_path / "inline.lx"
    path.write_text(source, encoding="utf-8")

    result = run_fix(path, "--apply")

    assert result.returncode == 0, result.stderr
    fixed = path.read_text(encoding="utf-8")
    assert "this.x = x" in fixed
    assert run_cli("check", str(path)).returncode == 0
    assert run_fix(path, "--apply", "--json").returncode == 0


def test_e3016_trailing_comma_init_gets_a_valid_parameter(tmp_path: Path) -> None:
    source = (
        "class C {\n  val x: Int\n  val y: Int\n\n  fn init(x: Int,) {\n    this.x = x\n  }\n}\n"
    )
    path, diagnostic = _e3016_fixes(source, tmp_path, "trailing.lx")
    fix = diagnostic["fixes"][0]

    fixed = _apply_fix_edits(source, fix)
    path.write_text(fixed, encoding="utf-8")
    assert "fn init(x: Int, y: Int,)" in fixed
    assert run_cli("check", str(path)).returncode == 0


def test_e3016_generate_init_in_nested_class_is_canonical(tmp_path: Path) -> None:
    source = "fn outer() -> Nil {\n  class Inner {\n    val x: Int\n  }\n}\n"
    path, diagnostic = _e3016_fixes(source, tmp_path, "nested.lx")
    fix = diagnostic["fixes"][0]

    fixed = _apply_fix_edits(source, fix)
    path.write_text(fixed, encoding="utf-8")
    assert "fn init(x: Int)" in fixed
    assert run_cli("check", str(path)).returncode == 0
    assert run_cli("fmt", "--check", str(path)).returncode == 0


def test_e3016_two_safe_wires_stay_in_declaration_order(tmp_path: Path) -> None:
    source = "class C {\n  val a: Int\n  val b: String\n\n  fn init(a: Int, b: String) {}\n}\n"
    path = tmp_path / "two.lx"
    path.write_text(source, encoding="utf-8")

    result = run_fix(path, "--apply")

    assert result.returncode == 0, result.stderr
    fixed = path.read_text(encoding="utf-8")
    assert fixed.index("this.a = a") < fixed.index("this.b = b")
    assert run_cli("check", str(path)).returncode == 0
    assert run_cli("fmt", "--check", str(path)).returncode == 0


def test_e3016_variadic_init_gets_no_add_parameter_fix(tmp_path: Path) -> None:
    source = "class C {\n  val x: Int\n\n  fn init(a: Int, ...rest: Int) {\n  }\n}\n"
    _path, diagnostic = _e3016_fixes(source, tmp_path, "variadic.lx")

    assert all("Add parameter" not in fix["message"] for fix in diagnostic["fixes"])


def test_e3016_branch_assigned_field_gets_no_wiring_fix(tmp_path: Path) -> None:
    source = (
        "class C {\n"
        "  val x: Int\n"
        "\n"
        "  fn init(x: Int) {\n"
        "    if (true) {\n"
        "      this.x = x\n"
        "    }\n"
        "  }\n"
        "}\n"
    )
    _path, diagnostic = _e3016_fixes(source, tmp_path, "branch.lx")

    assert all(fix["applicability"] != "safe" for fix in diagnostic["fixes"])


def test_e3016_return_missing_field_gets_no_wiring_fix(tmp_path: Path) -> None:
    source = (
        "class C {\n  val x: Int\n\n  fn init() {\n    if (true) {\n      return\n    }\n  }\n}\n"
    )
    _path, diagnostic = _e3016_fixes(source, tmp_path, "return.lx")

    assert all(
        "Wire parameter" not in fix["message"]
        and "Add parameter" not in fix["message"]
        and "Generate" not in fix["message"]
        for fix in diagnostic["fixes"]
    )


def test_e3016_fixes_are_deterministic(tmp_path: Path) -> None:
    path = tmp_path / "deterministic.lx"
    path.write_text(USER_ADD, encoding="utf-8")

    first = json.loads(run_cli("check", "--json", str(path)).stdout)
    second = json.loads(run_cli("check", "--json", str(path)).stdout)
    first_fixes = next(item["fixes"] for item in first["diagnostics"] if item["code"] == "E3016")
    second_fixes = next(item["fixes"] for item in second["diagnostics"] if item["code"] == "E3016")

    assert first_fixes == second_fixes


def test_e3016_generate_init_fields_sequentially(tmp_path: Path) -> None:
    source = "class C {\n  val a: Int\n  val b: String\n}\n"
    path = tmp_path / "sequential.lx"
    path.write_text(source, encoding="utf-8")

    _path, first = _e3016_fixes(source, tmp_path, "sequential.lx")
    first_fix = first["fixes"][0]
    first_source = _apply_fix_edits(source, first_fix)
    path.write_text(first_source, encoding="utf-8")

    _path, second = _e3016_fixes(first_source, tmp_path, "sequential.lx")
    second_fix = second["fixes"][0]
    second_source = _apply_fix_edits(first_source, second_fix)
    path.write_text(second_source, encoding="utf-8")

    assert "fn init(a: Int, b: String)" in second_source
    assert "this.a = a" in second_source
    assert "this.b = b" in second_source
    assert run_cli("check", str(path)).returncode == 0
    assert run_cli("fmt", "--check", str(path)).returncode == 0


def _three_wire_classes() -> str:
    return "".join(
        f"class C{index} {{\n  val x: Int\n\n  fn init(x: Int) {{}}\n}}\n" for index in range(3)
    )


def test_fix_rechecks_after_the_last_round(tmp_path: Path) -> None:
    path = tmp_path / "remaining.lx"
    path.write_text(_three_wire_classes(), encoding="utf-8")

    result = run_fix(path, "--apply", "--max-iterations", "1", "--json")
    payload = json.loads(result.stdout)

    assert payload["applied"] == 1
    assert payload["remaining_errors"] == 2
    assert run_cli("check", str(path)).returncode != 0


def test_fix_max_iterations_zero_reports_the_real_remainder(tmp_path: Path) -> None:
    source = _three_wire_classes()
    path = tmp_path / "zero.lx"
    path.write_text(source, encoding="utf-8")

    result = run_fix(path, "--apply", "--max-iterations", "0", "--json")
    payload = json.loads(result.stdout)

    assert payload["applied"] == 0
    assert payload["remaining_errors"] == 3
    assert path.read_text(encoding="utf-8") == source


def test_fix_default_handles_more_than_ten_safe_diagnostics(tmp_path: Path) -> None:
    source = "\n".join(
        f"class C{index} {{\n  val x: Int\n\n  fn init(x: Int) {{}}\n}}\n" for index in range(12)
    )
    path = tmp_path / "twelve.lx"
    path.write_text(source, encoding="utf-8")

    result = run_fix(path, "--apply", "--json")
    payload = json.loads(result.stdout)

    assert payload["applied"] == 12
    assert run_cli("check", str(path)).returncode == 0
    assert run_cli("fmt", "--check", str(path)).returncode == 0
