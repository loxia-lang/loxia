# SPDX-License-Identifier: MIT OR Apache-2.0
"""CHK-P0.2 (#512): lattice de atribuição definitiva de locais.

O passe roda depois do type check; aqui o `--check` estrito é o caminho público.
Os casos de aceitação cobrem o join de `if`/`match`/`try`/captura e os de recusa
cobrem os caminhos que não dominam a leitura.
"""

from __future__ import annotations

import pytest

from loxia.engine import Loxia
from loxia_core.diagnostics.codes import Code


def check(source: str) -> Loxia:
    lox = Loxia(max_errors=0)
    lox.use_file("definite.lx")
    lox.check(source)
    return lox


def _uses_before_assignment(lox: Loxia) -> list[str]:
    return [
        diagnostic.message
        for diagnostic in lox.reporter.batch().diagnostics
        if diagnostic.code is Code.USE_BEFORE_ASSIGNMENT
    ]


ACCEPTED: list[tuple[str, str]] = [
    (
        "both_if_branches_assign",
        "fn f(flag: Bool) -> Int {\n"
        "  var x: Int\n"
        "  if flag {\n"
        "    x = 1\n"
        "  } else {\n"
        "    x = 2\n"
        "  }\n"
        "  return x\n"
        "}\n"
        "print(f(true))\n",
    ),
    (
        "returning_branch_does_not_hide_the_other",
        "fn f(flag: Bool) -> Int {\n"
        "  var x: Int\n"
        "  if flag {\n"
        "    return 0\n"
        "  } else {\n"
        "    x = 1\n"
        "  }\n"
        "  return x\n"
        "}\n"
        "print(f(false))\n",
    ),
    (
        "try_finally_assigns",
        "fn f() -> Int {\n"
        "  var x: Int\n"
        "  try {\n"
        "    x = 1\n"
        "  } finally {\n"
        "    x = 2\n"
        "  }\n"
        "  return x\n"
        "}\n"
        "print(f())\n",
    ),
    (
        "try_body_and_handler_assign",
        "fn f() -> Int {\n"
        "  var x: Int\n"
        "  try {\n"
        "    x = 1\n"
        "  } except Exception as e {\n"
        "    x = 2\n"
        "  }\n"
        "  return x\n"
        "}\n"
        "print(f())\n",
    ),
    (
        "match_every_arm_assigns",
        "fn f(k: Int) -> Int {\n"
        "  var x: Int\n"
        "  val r = match k {\n"
        "    0 => (x = 1)\n"
        "    _ => (x = 2)\n"
        "  }\n"
        "  return x\n"
        "}\n"
        "print(f(1))\n",
    ),
    (
        "capture_after_assignment",
        "fn f() -> Int {\n  var x: Int = 1\n  val g = fn() => x + 1\n  return g()\n}\nprint(f())\n",
    ),
    (
        "parameter_is_assigned",
        "fn f(x: Int) -> Int {\n  return x\n}\nprint(f(1))\n",
    ),
    (
        "global_with_initializer",
        "var x: Int = 1\nprint(x)\n",
    ),
    (
        "global_assigned_before_read",
        "var x: Int\nx = 1\nprint(x)\nvar y: Int\ny = x\nprint(y)\n",
    ),
    (
        "optional_global_reads_nil",
        "var x: Int?\nprint(x)\nprint(x == nil)\n",
    ),
    (
        "function_reads_initialized_global",
        "var x: Int = 1\nfn f() -> Int {\n  return x\n}\nprint(f())\n",
    ),
    (
        "function_created_after_top_level_assignment",
        "var x: Int\nx = 1\nfn f() -> Int {\n  return x\n}\nprint(f())\n",
    ),
    (
        "optional_function_global_narrowed",
        "var f: (fn(Int) -> Int)? = nil\n"
        "if f != nil {\n"
        "  print(f(1))\n"
        "}\n"
        "fn dobro(x: Int) -> Int {\n"
        "  return x * 2\n"
        "}\n"
        "f = dobro\n"
        "print(f(1))\n",
    ),
    (
        "top_level_block_local_shadows_uninitialized_global",
        "var x: Int\n{\n  val x = 1\n  print(x)\n}\n{\n  var y: Int\n  y = 2\n  print(y)\n}\n",
    ),
    (
        "top_level_block_assigns_before_typed_read",
        "fn take(x: Int) -> Int {\n  return x\n}\n{\n  var x: Int\n  x = 1\n  print(take(x))\n}\n",
    ),
    (
        "interface_default_assigns_before_typed_read",
        "fn take(x: Int) -> Int {\n"
        "  return x\n"
        "}\n"
        "interface I {\n"
        "  fn f() -> Nil {\n"
        "    var x: Int\n"
        "    x = 2\n"
        "    print(take(x))\n"
        "  }\n"
        "}\n"
        "class C implements I { init() {} }\n"
        "C().f()\n",
    ),
    (
        "alias_optional_global_reads_nil",
        "type MaybeInt = Int?\nvar g: MaybeInt\nprint(g)\n",
    ),
    (
        "alias_any_global_reads_nil",
        "type AnyAlias = Any\nvar g: AnyAlias\nprint(g)\n",
    ),
    (
        "alias_optional_local_reads_nil",
        "type MaybeInt = Int?\nfn f() -> Nil {\n  var g: MaybeInt\n  print(g)\n}\nf()\n",
    ),
    (
        "alias_any_local_reads_nil",
        "type AnyAlias = Any\nfn f() -> Nil {\n  var g: AnyAlias\n  print(g)\n}\nf()\n",
    ),
    (
        "optional_local_reads_nil",
        "fn f() -> Nil {\n  var g: Int?\n  print(g)\n}\nf()\n",
    ),
    (
        "any_local_reads_nil",
        "fn f() -> Nil {\n  var g: Any\n  print(g)\n}\nf()\n",
    ),
]


REJECTED: list[tuple[str, str, str]] = [
    (
        "direct_read",
        "fn f() -> Nil {\n  var x: Int\n  print(x + 1)\n}\nf()\n",
        "Variable 'x' is used before it is assigned.",
    ),
    (
        "only_one_if_branch_assigns",
        "fn f(flag: Bool) -> Int {\n"
        "  var x: Int\n"
        "  if flag {\n"
        "    x = 1\n"
        "  }\n"
        "  return x\n"
        "}\n"
        "print(f(true))\n",
        "Variable 'x' is used before it is assigned.",
    ),
    (
        "while_body_may_not_run",
        "fn f() -> Int {\n"
        "  var x: Int\n"
        "  while false {\n"
        "    x = 1\n"
        "  }\n"
        "  return x\n"
        "}\n"
        "print(f())\n",
        "Variable 'x' is used before it is assigned.",
    ),
    (
        "break_assignment_does_not_escape",
        "fn f() -> Nil {\n"
        "  var x: Int\n"
        "  while true {\n"
        "    x = 1\n"
        "    break\n"
        "  }\n"
        "  print(x + 1)\n"
        "}\n"
        "f()\n",
        "Variable 'x' is used before it is assigned.",
    ),
    (
        "for_in_body_may_not_run",
        "fn f() -> Int {\n"
        "  var x: Int\n"
        "  for i in 0..2 {\n"
        "    x = i\n"
        "  }\n"
        "  return x\n"
        "}\n"
        "print(f())\n",
        "Variable 'x' is used before it is assigned.",
    ),
    (
        "logical_right_may_not_run",
        "fn f() -> Nil {\n"
        "  var x: Int\n"
        "  val k = false\n"
        "  val ok = k and ((x = 1) == 1)\n"
        "  print(x + 1)\n"
        "}\n"
        "f()\n",
        "Variable 'x' is used before it is assigned.",
    ),
    (
        "ternary_arm_may_not_run",
        "fn f(flag: Bool) -> Nil {\n"
        "  var x: Int\n"
        "  val y = (x = 1) if flag else 2\n"
        "  print(x + 1)\n"
        "}\n"
        "f(true)\n",
        "Variable 'x' is used before it is assigned.",
    ),
    (
        "match_arm_without_assignment",
        "fn f(k: Int) -> Int {\n"
        "  var x: Int\n"
        "  val r = match k {\n"
        "    0 => (x = 1)\n"
        "    _ => 0\n"
        "  }\n"
        "  return x\n"
        "}\n"
        "print(f(1))\n",
        "Variable 'x' is used before it is assigned.",
    ),
    (
        "try_handler_may_not_assign",
        "fn f() -> Int {\n"
        "  var x: Int\n"
        "  try {\n"
        "    x = 1\n"
        "  } except Exception as e {\n"
        "    print(e)\n"
        "  }\n"
        "  return x\n"
        "}\n"
        "print(f())\n",
        "Variable 'x' is used before it is assigned.",
    ),
    (
        "return_reads_unassigned",
        "fn f() -> Int {\n  var x: Int\n  return x\n}\nprint(f())\n",
        "Variable 'x' is used before it is assigned.",
    ),
    (
        "capture_before_assignment",
        "fn f() -> Int {\n"
        "  var x: Int\n"
        "  val g = fn() => x + 1\n"
        "  x = 1\n"
        "  return g()\n"
        "}\n"
        "print(f())\n",
        "Variable 'x' is used before it is assigned.",
    ),
    (
        "shadowing_has_its_own_binding",
        "fn f() -> Nil {\n  var x: Int = 1\n  {\n    var x: Int\n    print(x)\n  }\n}\nf()\n",
        "Variable 'x' is used before it is assigned.",
    ),
    (
        "top_level_read_before_assignment",
        "var x: Int\nprint(x)\n",
        "Variable 'x' is used before it is assigned.",
    ),
    (
        "function_reads_uninitialized_global",
        "var x: Int\nfn f() -> Int {\n  return x\n}\nprint(f())\n",
        "Variable 'x' is used before it is assigned.",
    ),
    (
        "function_reads_before_top_level_assignment",
        "var x: Int\nfn f() -> Int {\n  return x\n}\nx = 1\nprint(f())\n",
        "Variable 'x' is used before it is assigned.",
    ),
    (
        "function_reads_global_before_later_redeclaration",
        "var x: Int = 1\nfn f() -> Int {\n  return x\n}\nvar x: Int\nprint(f())\n",
        "Variable 'x' is used before it is assigned.",
    ),
    (
        "top_level_block_read_before_assignment",
        "{\n  var x: Int\n  print(x + 1)\n}\n",
        "Variable 'x' is used before it is assigned.",
    ),
    (
        "interface_default_read_before_assignment",
        "interface I {\n"
        "  fn f() -> Nil {\n"
        "    var x: Int\n"
        "    print(x + 1)\n"
        "  }\n"
        "}\n"
        "class C implements I { init() {} }\n"
        "C().f()\n",
        "Variable 'x' is used before it is assigned.",
    ),
    (
        "alias_non_nilable_global_read_before_assignment",
        "type NotNil = Int\nvar g: NotNil\nprint(g)\n",
        "Variable 'g' is used before it is assigned.",
    ),
    (
        "alias_non_nilable_local_read_before_assignment",
        "type NotNil = Int\nfn f() -> Nil {\n  var g: NotNil\n  print(g)\n}\nf()\n",
        "Variable 'g' is used before it is assigned.",
    ),
]


@pytest.mark.parametrize(("case", "source"), ACCEPTED)
def test_definite_assignment_accepts_dominated_reads(case: str, source: str) -> None:
    lox = check(source)
    assert _uses_before_assignment(lox) == [], (case, lox.reporter.batch().diagnostics)
    assert lox.reporter.had_error is False, (case, lox.reporter.batch().diagnostics)


@pytest.mark.parametrize(("case", "source", "message"), REJECTED)
def test_definite_assignment_rejects_undominated_reads(
    case: str, source: str, message: str
) -> None:
    lox = check(source)
    assert _uses_before_assignment(lox) == [message], (case, lox.reporter.batch().diagnostics)
    assert lox.reporter.had_error is True
