# SPDX-License-Identifier: MIT OR Apache-2.0
"""Fluxo do checker: política por nó de AST e soundness de saltos (ADR-0141)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from loxia.engine import Loxia
from loxia_core.diagnostics.codes import Code
from loxia_core.frontend import expr as ast_expr
from loxia_core.frontend import stmt as ast_stmt
from loxia_core.frontend.ty import INT, STRING, Ty, union
from loxia_core.semantics.flow import (
    EXPR_FLOW,
    STMT_FLOW,
    FlowPolicy,
    RefinementKey,
    join_states,
    write_affects,
)

ROOT = Path(__file__).resolve().parents[1]


def check(source: str) -> Loxia:
    lox = Loxia(max_errors=0)
    lox.use_file("flow.lx")
    lox.check(source)
    return lox


def _subclasses(base: type) -> set[type]:
    found: set[type] = set()
    pending: list[type] = [base]
    while pending:
        children: list[type] = pending.pop().__subclasses__()
        for child in children:
            if child not in found:
                found.add(child)
                pending.append(child)
    return found


def test_every_statement_has_a_flow_policy() -> None:
    missing = sorted(cls.__name__ for cls in _subclasses(ast_stmt.Stmt) - set(STMT_FLOW))
    assert missing == [], f"declare a FlowPolicy para: {missing}"


def test_every_expression_has_a_flow_policy() -> None:
    missing = sorted(cls.__name__ for cls in _subclasses(ast_expr.Expr) - set(EXPR_FLOW))
    assert missing == [], f"declare a FlowPolicy para: {missing}"


def test_flow_tables_have_no_stale_entries() -> None:
    stale = sorted(
        cls.__name__
        for table, base in ((STMT_FLOW, ast_stmt.Stmt), (EXPR_FLOW, ast_expr.Expr))
        for cls in table
        if cls not in _subclasses(base)
    )
    assert stale == []


@pytest.mark.parametrize(
    ("node", "policy"),
    [
        (ast_stmt.If, FlowPolicy.FORK),
        (ast_stmt.While, FlowPolicy.LOOP),
        (ast_stmt.ForIn, FlowPolicy.LOOP),
        (ast_stmt.Try, FlowPolicy.FORK),
        (ast_stmt.Break, FlowPolicy.JUMP),
        (ast_stmt.Continue, FlowPolicy.JUMP),
        (ast_stmt.Return, FlowPolicy.TERMINATOR),
        (ast_stmt.Raise, FlowPolicy.TERMINATOR),
        (ast_expr.Match, FlowPolicy.FORK),
        (ast_expr.Conditional, FlowPolicy.FORK),
        (ast_expr.Logical, FlowPolicy.FORK),
        (ast_expr.Lambda, FlowPolicy.ISOLATED),
    ],
)
def test_control_flow_nodes_have_the_expected_policy(node: type, policy: FlowPolicy) -> None:
    assert (STMT_FLOW.get(node) or EXPR_FLOW.get(node)) is policy


SOUNDNESS_CASES: list[tuple[str, str]] = [
    (
        "break_loop_condition",
        "var x: String? = nil\nwhile (x == nil) {\n  break\n}\nprint(len(x))\n",
    ),
    (
        "match_last_arm_leak",
        "var x: String? = nil\nval k = 1\n"
        'val r = match k {\n  0 => (x = "s")\n  _ => "t"\n}\nprint(len(x))\n',
    ),
    (
        "conditional_arm_leak",
        'var x: String? = nil\nval k = 1\nval r = (x = "s") if k == 0 else "t"\nprint(len(x))\n',
    ),
    (
        "logical_right_leak",
        'var x: String? = nil\nval k = 0\nval ok = (k == 0) and (x = "s")\nprint(len(x))\n',
    ),
    (
        "try_finally_break",
        "var x: Int? = 1\nif (x != nil) {\n  while (true) {\n    try {\n      break\n"
        "    } finally {\n      x = nil\n    }\n    x = 1\n  }\n  print(x + 1)\n}\n",
    ),
]


@pytest.mark.parametrize(("case", "source"), SOUNDNESS_CASES)
def test_check_rejects_a_program_that_would_fail_at_runtime(case: str, source: str) -> None:
    lox = check(source)
    assert lox.reporter.had_error is True, case
    assert any(item.code is Code.INVALID_OPERANDS for item in lox.reporter.batch().diagnostics), (
        case,
        [item.message for item in lox.reporter.batch().diagnostics],
    )


PRECISION_CASES: list[str] = [
    # Os dois braços atribuem String: o join mantém o refino.
    "var x: String? = nil\nval k = 1\n"
    'val r = match k {\n  0 => (x = "a")\n  _ => (x = "b")\n}\nprint(len(x))\n',
    # Sem `break`, a saída do `while` continua refinando pela condição falsa.
    'var x: String? = "a"\nwhile (x == nil) { x = "b" }\nprint(len(x))\n',
    # `break` do laço interno não desliga o refino do laço externo.
    'var x: String? = "a"\nwhile (x == nil) {\n  while (true) { break }\n  x = "b"\n}\nprint(len(x))\n',
    # Código depois do `break` é inalcançável e não contamina o estado de saída.
    'var s: String? = nil\ns = "a"\nwhile (s != nil) {\n  break\n  s = nil\n}\nprint(len(s))\n',
    # `break` sob um teste impossível (x já é nil) não contamina a saída refinada.
    "var x: String? = nil\nwhile (x == nil) {\n  if (x != nil) { break }\n"
    '  x = "a"\n}\nprint(len(x))\n',
    # Atribuir antes do `break` sobrevive ao merge (saída normal + salto).
    'var x: String? = nil\nwhile (x == nil) {\n  x = "a"\n  break\n}\nprint(len(x))\n',
    # `for-in`: `break` + código morto depois dele não alarga o estado.
    'var x: String? = nil\nx = "a"\nfor i in 0..2 {\n  break\n  x = nil\n}\nprint(len(x))\n',
]


@pytest.mark.parametrize("source", PRECISION_CASES)
def test_soundness_fix_keeps_the_common_refinement(source: str) -> None:
    lox = check(source)
    assert lox.reporter.had_error is False, [
        (item.code.name, item.message) for item in lox.reporter.batch().diagnostics
    ]


def _field_key(root: str, *names: str) -> tuple[int, str, tuple[tuple[str, object], ...]]:
    return (0, root, tuple(("field", name) for name in names))


@pytest.mark.parametrize(
    ("candidate", "written", "affects"),
    [
        # Mesmo caminho.
        (_field_key("p", "x"), _field_key("p", "x"), True),
        # Escrita num ancestral: substitui o objeto que o candidato lê.
        (_field_key("p", "x", "n"), _field_key("p", "x"), True),
        # Escrita num sub-caminho: a classe do objeto em `p.x` não muda.
        (_field_key("p", "x"), _field_key("p", "x", "n"), False),
        # Outro campo da mesma raiz.
        (_field_key("p", "nome"), _field_key("p", "apelido"), False),
        # Mesmo campo em outra raiz: aliasing é possível.
        (_field_key("a", "nome"), _field_key("b", "nome"), True),
        # Outro campo em outra raiz: o slot tem outro nome.
        (_field_key("a", "nome"), _field_key("b", "apelido"), False),
        # Alias por container: `xs[0].x` e `p.x` são o mesmo slot.
        (_field_key("p", "x"), (0, "xs", (("index", ("int", 0)), ("field", "x"))), True),
        # Sub-caminho contíguo no meio: `a.b.c.d` é trocado por `o.b.c`.
        (_field_key("p", "a", "b", "c", "d"), _field_key("o", "b", "c"), True),
        # A raiz do candidato é um objeto do caminho escrito: `val q = p.a` + `p.a.n`.
        (_field_key("q", "n", "m"), _field_key("p", "a", "n"), True),
        # A escrita é o próprio slot do candidato alcançado pela raiz aliasada.
        (_field_key("q", "n", "m"), _field_key("p", "a", "n", "m"), True),
        # `val q = p.a.n` guarda o objeto antigo: trocar `p.a.n` não muda `q`.
        (_field_key("q", "m"), _field_key("p", "a", "n"), False),
        # Trocar a referência `p.a` não muda o objeto que `q` já guarda.
        (_field_key("q", "n", "m"), _field_key("p", "a"), False),
        # Refino de variável não cai com escrita de campo.
        ((0, "p", ()), _field_key("q", "x"), False),
    ],
)
def test_write_affects(
    candidate: tuple[int, str, tuple[tuple[str, object], ...]],
    written: tuple[int, str, tuple[tuple[str, object], ...]],
    affects: bool,
) -> None:
    """A regra de escrita do ADR-0141, caso a caso."""
    assert write_affects(candidate, written) is affects


MIXED_REFINEMENT_KEYS: list[RefinementKey] = [
    (0, "x", ()),
    (0, "x", (("field", "n"),)),
    (0, "x", (("field", "m"),)),
    (0, "alpha", (("field", "items"),)),
    (0, "alpha", (("index", ("int", 1)),)),
    (0, "alpha", (("index", ("int", 2)),)),
    (0, "beta", (("index", ("string", "a")),)),
    (0, "beta", (("index", ("string", "b")),)),
    (0, "gamma", (("index", ("bool", True)),)),
    (0, "gamma", (("index", ("bool", False)),)),
    (0, "delta", (("index", ("nil", None)),)),
    (0, "delta", (("index", ("float", 1.5)),)),
    (-1, "this", (("field", "value"),)),
]


def test_join_states_insertion_order_is_stable_and_mixes_segment_types() -> None:
    """CHK-HRD.13: join ordena a interseção por chave total, sem comparar tipos mistos."""
    forward: dict[RefinementKey, Ty] = {key: INT for key in MIXED_REFINEMENT_KEYS}
    reverse: dict[RefinementKey, Ty] = {key: INT for key in reversed(MIXED_REFINEMENT_KEYS)}

    expected = list(join_states(forward, forward))
    assert list(join_states(reverse, reverse)) == expected
    assert list(join_states(forward, reverse)) == expected
    assert list(join_states(reverse, forward)) == expected
    assert set(expected) == set(MIXED_REFINEMENT_KEYS)


def test_join_states_preserves_the_merged_content() -> None:
    left: dict[RefinementKey, Ty] = {key: INT for key in MIXED_REFINEMENT_KEYS}
    right: dict[RefinementKey, Ty] = {key: STRING for key in reversed(MIXED_REFINEMENT_KEYS[:-1])}

    merged = join_states(left, right)

    assert list(merged) == [key for key in list(join_states(left, left)) if key in right]
    assert all(ty == union(INT, STRING) for ty in merged.values())


def test_join_states_order_does_not_depend_on_hash_seed() -> None:
    """Sem o sort estável, `set` da interseção vazaria ordem de hash (I3)."""
    script = (
        "from loxia_core.frontend.ty import INT\n"
        "from loxia_core.semantics.flow import join_states\n"
        f"keys = {MIXED_REFINEMENT_KEYS!r}\n"
        "state = {key: INT for key in reversed(keys)}\n"
        "print(list(join_states(state, state)))\n"
    )
    expected_state: dict[RefinementKey, Ty] = {key: INT for key in MIXED_REFINEMENT_KEYS}
    expected = repr(list(join_states(expected_state, expected_state))) + "\n"
    for seed in ("0", "12345"):
        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=ROOT,
            env=dict(os.environ, PYTHONHASHSEED=seed),
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert result.returncode == 0, result.stderr
        assert result.stdout == expected
