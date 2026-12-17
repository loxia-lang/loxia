# SPDX-License-Identifier: MIT OR Apache-2.0
"""Seeded regressions for the checker fuzz findings (#615-#619).

The repros from #615/#616/#617/#618 are seeded here with fixed sources and with the
deterministic generators from `fuzz/cast_cases.py`. The assertions describe the
**post-fix** behavior required by those issues:

- #615: generic `Any/T? -> T` casts are rejected with `E3013`;
- #616: stale cast views after user iteration or a native-member-named call are rejected
  with `E3025`;
- #617: pure native-module calls inside refinement guards are accepted;
- #618: the stale-view repro emits only the primary `E3025` diagnostic.

This branch is based before the sibling fixes land, so those tests carry strict `xfail`
markers: they fail today (XFAIL) and become XPASS after the fixes are merged. Remove the
marker of each issue in the same PR that brings its fix in; leaving it in place keeps the
suite red on purpose. The independent-errors test is not `xfail` and already holds today.
"""

from __future__ import annotations

import contextlib
import io
import random

import pytest

from fuzz.cast_cases import (
    generate_generic_cast_program,
    generate_native_member_program,
    generate_native_pure_refinement_program,
    generate_user_iterator_write_program,
)
from loxia.engine import Loxia
from loxia_core.diagnostics.codes import Code

# Exact repros from the issues. They stay here even after the fixes because they are the
# smallest seeds that fail if the corresponding bug reappears.
ISSUE_615_REPROS = (
    (
        "any-return",
        "fn cast[T](a: Any) -> T { return a as T }\n"
        'val boxed: Any = "abc"\n'
        "val n: Int = cast(boxed)\n"
        "print(n + 1)\n",
    ),
    (
        "any-alias",
        "fn cast[T](a: Any) -> T { return a as T }\n"
        "val original: List[Any] = []\n"
        "val boxed: Any = original\n"
        "val s: List[String] = cast(boxed)\n"
        "original.push(1)\n"
        'print(s[0] + "!")\n',
    ),
    (
        "union-return",
        'fn unwrap[T](a: T?) -> T { return a as T }\nprint(unwrap("ok"))\n',
    ),
)

ISSUE_616_REPROS = (
    (
        "user-iterator",
        "class Mut {\n"
        "  var xs: List[Any]\n"
        "  init(xs: List[Any]) { this.xs = xs }\n"
        "  fn iter() -> Mut { this.xs.push(1); return this }\n"
        "  fn next() -> Int? { return nil }\n"
        "}\n"
        "fn drain(m: Mut) -> Nil { for v in m { } return nil }\n"
        "val original: List[Any] = []\n"
        "val boxed: Any = original\n"
        "val s = boxed as List[String]\n"
        "drain(Mut(original))\n"
        'print(s[0] + "!")\n',
    ),
    (
        "native-member-name",
        "class C {\n"
        "  var write: fn() -> Nil\n"
        "  init(f: fn() -> Nil) { this.write = f }\n"
        "}\n"
        "fn invoke(c: C) -> Nil { c.write(); return nil }\n"
        "val original: List[Any] = []\n"
        "val boxed: Any = original\n"
        "val s = boxed as List[String]\n"
        "val f = fn() { original.push(1) }\n"
        "invoke(C(f))\n"
        'print(s[0] + "!")\n',
    ),
)

ISSUE_617_REPROS = (
    (
        "field-refinement",
        "class C { var v: Int? = 1 }\n"
        "fn f(c: C) -> Int {\n"
        "  if (c.v != nil) {\n"
        "    print(math.sqrt(4.0))\n"
        "    return c.v + 1\n"
        "  }\n"
        "  return 0\n"
        "}\n"
        "print(f(C()))\n",
    ),
    (
        "cast-field-view",
        "class Box { var items: List[String]; init() { this.items = [] } }\n"
        "fn f(x: Any) -> String {\n"
        "  val b = Box()\n"
        "  b.items = x as List[String]\n"
        '  val parsed = Int.parse("4")\n'
        "  if parsed != nil { print(parsed) }\n"
        "  return b.items[0]\n"
        "}\n"
        'print(f(["a"]))\n',
    ),
)

ISSUE_618_REPRO = (
    "val original: List[Any] = []\n"
    "val boxed: Any = original\n"
    "val s = boxed as List[String]\n"
    "original.push(1)\n"
    'print(s[0] + "!")\n'
)


def _check(source: str) -> Loxia:
    lox = Loxia()
    lox.check(source, emit=False)
    return lox


def _diagnostics(source: str) -> tuple[Code, ...]:
    return tuple(diagnostic.code for diagnostic in _check(source).reporter.batch().diagnostics)


@pytest.mark.xfail(
    strict=True, reason="#615: generic casts to T must be rejected (remove after fix)"
)
def test_issue_615_generic_casts_are_rejected_with_the_primary_diagnostic() -> None:
    sources = [source for _name, source in ISSUE_615_REPROS]
    sources.extend(generate_generic_cast_program(random.Random(seed)) for seed in range(24))

    for source in sources:
        diagnostics = _check(source).reporter.batch().diagnostics
        errors = [item for item in diagnostics if item.code is Code.INVALID_CAST]
        assert errors, (source, [item.message for item in diagnostics])
        assert any(
            item.message.startswith("Can't cast ") and item.message.endswith(" to T.")
            for item in errors
        ), (source, [item.message for item in diagnostics])


@pytest.mark.xfail(
    strict=True,
    reason="#616: stale views after user iteration/native-named calls (remove after fix)",
)
def test_issue_616_stale_cast_views_are_rejected_with_the_primary_diagnostic() -> None:
    sources = [source for _name, source in ISSUE_616_REPROS]
    sources.extend(generate_user_iterator_write_program(random.Random(seed)) for seed in range(8))
    sources.extend(generate_native_member_program(random.Random(seed)) for seed in range(24))

    for source in sources:
        diagnostics = _check(source).reporter.batch().diagnostics
        stale = [
            item
            for item in diagnostics
            if item.code is Code.ANY_ACCESS
            and "is stale after a mutation; cast again with `as`" in item.message
        ]
        assert stale, (source, [item.message for item in diagnostics])


@pytest.mark.xfail(
    strict=True,
    reason="#617: pure native-module calls must preserve refinements (remove after fix)",
)
def test_issue_617_native_module_calls_preserve_refinements() -> None:
    sources = [source for _name, source in ISSUE_617_REPROS]
    sources.extend(
        generate_native_pure_refinement_program(random.Random(seed)) for seed in range(16)
    )

    for source in sources:
        checked = _check(source)
        assert checked.reporter.had_error is False, (
            source,
            [item.message for item in checked.reporter.batch().diagnostics],
        )
        runner = Loxia()
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            runner.run(source, engine="tree")
        assert runner.exit_code() == 0, (source, stdout.getvalue(), stderr.getvalue())


@pytest.mark.xfail(
    strict=True, reason="#618: stale-view E3025 must not cascade into E3007 (remove after fix)"
)
def test_issue_618_stale_view_emits_only_the_primary_diagnostic() -> None:
    diagnostics = _check(ISSUE_618_REPRO).reporter.batch().diagnostics

    assert [item.code for item in diagnostics] == [Code.ANY_ACCESS], [
        item.message for item in diagnostics
    ]


def test_independent_errors_are_still_reported_after_error_recovery() -> None:
    assert _diagnostics('val a: Int = "x"\nval b: String = 1\n') == (
        Code.TYPE_MISMATCH,
        Code.TYPE_MISMATCH,
    )
