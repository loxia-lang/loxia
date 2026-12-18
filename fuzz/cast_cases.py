# SPDX-License-Identifier: MIT OR Apache-2.0
"""Deterministic edge-case generators for the checker fuzz (#619).

Every generator takes an explicit ``random.Random`` (or the structurally compatible
Atheris adapter exposing ``choice``/``randrange``/``randint``). There is no clock, PID,
process-global random state or hash-order choice, so the same seed always produces the
same source (I3).

Coverage:

- generic ``as T`` casts (``Any -> T``, ``T? -> T`` and concrete ``Int -> T``) in return,
  argument and value positions (negative target: rejected by the checker after #615);
- casts ``Any -> List/Map`` tracked through local, field, container, tuple, optional,
  function-return and user-iterator aliases;
- ``for-in`` over a user iterator with a write effect;
- method/field calls whose names collide with native-module members
  (``write``, ``read``, ``open``, ``close``, ``flush``, ``remove``, ``get``, ``has``,
  ``keys``, ``values``);
- pure native-module calls inside field, cast-field, global and index refinement guards.

Out of scope: token/syntax mutation (``checker_cases.mutate_tokens``), backend lowering
and execution, and the type-instrumentation probes (covered by their own harnesses).
"""

from __future__ import annotations

import random
from collections.abc import Callable

GENERIC_CAST_POSITIONS = ("return", "argument", "value")
GENERIC_CAST_SOURCES = ("any", "union", "concrete")
CAST_ALIAS_KINDS = ("local", "field", "container", "tuple", "optional", "return", "iterator")
CAST_CONTAINER_KINDS = ("list", "map")
NATIVE_MEMBER_NAMES = (
    "write",
    "read",
    "open",
    "close",
    "flush",
    "remove",
    "get",
    "has",
    "keys",
    "values",
)
NATIVE_MEMBER_STYLES = ("field", "method")
NATIVE_REFINEMENT_KINDS = ("field", "cast_field", "global", "index")

_ANY_LITERALS = (
    ('"abc"', "Int"),
    ("1", "String"),
    ('["a"]', "List[String]"),
)
_UNION_LITERALS = (
    ('"ok"', "String"),
    ('["a"]', "List[String]"),
)

_ANY_CAST_TEMPLATES = {
    "return": (
        "fn cast[T](a: Any) -> T {\n"
        "  return a as T\n"
        "}\n"
        "val boxed: Any = $LITERAL\n"
        "val out: $EXPECTED = cast(boxed)\n"
        "print(out)\n"
    ),
    "argument": (
        "fn take[T](value: T) -> T {\n"
        "  return value\n"
        "}\n"
        "fn cast[T](a: Any) -> T {\n"
        "  return take(a as T)\n"
        "}\n"
        "val boxed: Any = $LITERAL\n"
        "val out: $EXPECTED = cast(boxed)\n"
        "print(out)\n"
    ),
    "value": (
        "fn cast[T](a: Any) -> T {\n"
        "  val value: T = a as T\n"
        "  return value\n"
        "}\n"
        "val boxed: Any = $LITERAL\n"
        "val out: $EXPECTED = cast(boxed)\n"
        "print(out)\n"
    ),
}

_UNION_CAST_TEMPLATES = {
    "return": (
        "fn cast[T](a: T?) -> T {\n"
        "  return a as T\n"
        "}\n"
        "val maybe: $EXPECTED? = $LITERAL\n"
        "val out: $EXPECTED = cast(maybe)\n"
        "print(out)\n"
    ),
    "argument": (
        "fn take[T](value: T) -> T {\n"
        "  return value\n"
        "}\n"
        "fn cast[T](a: T?) -> T {\n"
        "  return take(a as T)\n"
        "}\n"
        "val maybe: $EXPECTED? = $LITERAL\n"
        "val out: $EXPECTED = cast(maybe)\n"
        "print(out)\n"
    ),
    "value": (
        "fn cast[T](a: T?) -> T {\n"
        "  val value: T = a as T\n"
        "  return value\n"
        "}\n"
        "val maybe: $EXPECTED? = $LITERAL\n"
        "val out: $EXPECTED = cast(maybe)\n"
        "print(out)\n"
    ),
}

_CONCRETE_CAST_TEMPLATES = {
    "return": (
        "fn cast[T](a: Int) -> T {\n  return a as T\n}\nval out: String = cast(1)\nprint(out)\n"
    ),
    "argument": (
        "fn take[T](value: T) -> T {\n"
        "  return value\n"
        "}\n"
        "fn cast[T](a: Int) -> T {\n"
        "  return take(a as T)\n"
        "}\n"
        "val out: String = cast(1)\n"
        "print(out)\n"
    ),
    "value": (
        "fn cast[T](a: Int) -> T {\n"
        "  val value: T = a as T\n"
        "  return value\n"
        "}\n"
        "val out: String = cast(1)\n"
        "print(out)\n"
    ),
}

_ITERATOR_CLASSES = (
    "class Iter {\n"
    "  val items: List[String]\n"
    "  var i: Int\n"
    "  init(items: List[String]) { this.items = items; this.i = 0 }\n"
    "  fn next() -> String? {\n"
    "    if this.i >= len(this.items) { return nil }\n"
    "    val value = this.items[this.i]\n"
    "    this.i = this.i + 1\n"
    "    return value\n"
    "  }\n"
    "}\n"
    "class Source {\n"
    "  val items: List[String]\n"
    "  init(items: List[String]) { this.items = items }\n"
    "  fn iter() -> Iter { return Iter(this.items) }\n"
    "}\n"
)


def _fill(template: str, **values: str) -> str:
    result = template
    for key in sorted(values, key=len, reverse=True):
        result = result.replace(f"${key}", values[key])
    return result


def generate_generic_cast_program(rng: random.Random) -> str:
    """Generate a generic ``as T`` cast in return, argument or value position.

    After #615 these programs are rejected by the strict checker (``E3013``); they are
    negative targets for the crash-safety fuzz, not expected to pass ``--check``.
    """
    position = rng.choice(GENERIC_CAST_POSITIONS)
    source = rng.choice(GENERIC_CAST_SOURCES)
    if source == "any":
        literal, expected = rng.choice(_ANY_LITERALS)
        return _fill(
            _ANY_CAST_TEMPLATES[position],
            LITERAL=literal,
            EXPECTED=expected,
        )
    if source == "concrete":
        return _CONCRETE_CAST_TEMPLATES[position]
    literal, expected = rng.choice(_UNION_LITERALS)
    return _fill(
        _UNION_CAST_TEMPLATES[position],
        LITERAL=literal,
        EXPECTED=expected,
    )


# The alias templates are split by container type and selected by `kind` below.
_LIST_ALIASES = {
    "local": ('val boxed: Any = ["a"]\nval view = boxed as List[String]\nprint(view[0])\n'),
    "field": (
        "class Box {\n"
        "  var value: List[String]\n"
        '  init() { this.value = ["a"] }\n'
        "}\n"
        'val boxed: Any = ["a"]\n'
        "val box = Box()\n"
        "box.value = boxed as List[String]\n"
        "print(box.value[0])\n"
    ),
    "container": (
        'val boxed: Any = ["a"]\n'
        "val outer: List[Any] = [boxed]\n"
        "val view = outer[0] as List[String]\n"
        "print(view[0])\n"
    ),
    "tuple_index": (
        'val boxed: Any = ["a"]\nval pair = (boxed as List[String], 1)\nprint(pair[0][0])\n'
    ),
    "tuple_destructure": (
        'val boxed: Any = ["a"]\n'
        "val pair = (boxed as List[String], 1)\n"
        "val (view, n) = pair\n"
        "print(view[0])\n"
        "print(n)\n"
    ),
    "optional": (
        'val boxed: Any = ["a"]\n'
        "var maybe: List[String]? = boxed as List[String]\n"
        "if maybe != nil { print(maybe[0]) }\n"
    ),
    "return": (
        "fn narrow(b: Any) -> List[String] { return b as List[String] }\n"
        'val boxed: Any = ["a"]\n'
        "val view = narrow(boxed)\n"
        "print(view[0])\n"
    ),
    "iterator": (
        _ITERATOR_CLASSES + 'val boxed: Any = ["a"]\n'
        "val view = boxed as List[String]\n"
        'var seen: String = ""\n'
        "for s in Source(view) { seen = s }\n"
        "print(seen)\n"
    ),
}

_MAP_ALIASES = {
    "local": (
        'val boxed: Any = {"k": "a"}\nval view = boxed as Map[String, String]\nprint(view["k"])\n'
    ),
    "field": (
        "class Box {\n"
        "  var value: Map[String, String]\n"
        '  init() { this.value = {"k": "a"} }\n'
        "}\n"
        'val boxed: Any = {"k": "a"}\n'
        "val box = Box()\n"
        "box.value = boxed as Map[String, String]\n"
        'print(box.value["k"])\n'
    ),
    "container": (
        'val boxed: Any = {"k": "a"}\n'
        'val outer: Map[String, Any] = {"k": boxed}\n'
        'val view = outer["k"] as Map[String, String]\n'
        'print(view["k"])\n'
    ),
    "tuple_index": (
        'val boxed: Any = {"k": "a"}\n'
        "val pair = (boxed as Map[String, String], 1)\n"
        'print(pair[0]["k"])\n'
    ),
    "tuple_destructure": (
        'val boxed: Any = {"k": "a"}\n'
        "val pair = (boxed as Map[String, String], 1)\n"
        "val (view, n) = pair\n"
        'print(view["k"])\n'
        "print(n)\n"
    ),
    "optional": (
        'val boxed: Any = {"k": "a"}\n'
        "var maybe: Map[String, String]? = boxed as Map[String, String]\n"
        'if maybe != nil { print(maybe["k"]) }\n'
    ),
    "return": (
        "fn narrow(b: Any) -> Map[String, String] {\n"
        "  return b as Map[String, String]\n"
        "}\n"
        'val boxed: Any = {"k": "a"}\n'
        "val view = narrow(boxed)\n"
        'print(view["k"])\n'
    ),
    "iterator": (
        _ITERATOR_CLASSES + 'val boxed: Any = {"k": "a"}\n'
        "val view = boxed as Map[String, String]\n"
        'var seen: String = ""\n'
        "for k in Source(view.keys()) { seen = k }\n"
        "print(seen)\n"
    ),
}


def generate_cast_alias_program(rng: random.Random) -> str:
    """Generate a clean ``Any -> List/Map`` cast view through an alias path."""
    kind = rng.choice(CAST_ALIAS_KINDS)
    container = rng.choice(CAST_CONTAINER_KINDS)
    table = _LIST_ALIASES if container == "list" else _MAP_ALIASES
    if kind == "tuple":
        kind = rng.choice(("tuple_index", "tuple_destructure"))
    return table[kind]


def generate_user_iterator_write_program(rng: random.Random) -> str:
    """Generate a ``for-in`` over a user iterator whose ``iter()`` mutates a list."""
    class_name = rng.choice(("Mut", "Writer", "DrainIter"))
    drain = rng.choice(("drain", "consume", "walk"))
    write = rng.choice(("this.xs.push(1)", "this.xs[0] = 1"))
    return (
        f"class {class_name} {{\n"
        "  var xs: List[Any]\n"
        "  init(xs: List[Any]) { this.xs = xs }\n"
        f"  fn iter() -> {class_name} {{ {write}; return this }}\n"
        "  fn next() -> Int? { return nil }\n"
        "}\n"
        f"fn {drain}(m: {class_name}) -> Nil {{\n"
        "  var total: Int = 0\n"
        "  for v in m { total = total + v }\n"
        "  print(total)\n"
        "  return nil\n"
        "}\n"
        "val original: List[Any] = []\n"
        "val boxed: Any = original\n"
        "val view = boxed as List[String]\n"
        f"{drain}({class_name}(original))\n"
        'print(view[0] + "!")\n'
    )


def generate_native_member_program(rng: random.Random) -> str:
    """Generate a call through a method/field named like a native-module member."""
    member = rng.choice(NATIVE_MEMBER_NAMES)
    style = rng.choice(NATIVE_MEMBER_STYLES)
    if style == "field":
        return (
            "class Holder {\n"
            f"  var {member}: fn() -> Nil\n"
            f"  init(f: fn() -> Nil) {{ this.{member} = f }}\n"
            "}\n"
            f"fn invoke(h: Holder) -> Nil {{ h.{member}(); return nil }}\n"
            "val original: List[Any] = []\n"
            "val boxed: Any = original\n"
            "val view = boxed as List[String]\n"
            "val mutate = fn() { original.push(1) }\n"
            "invoke(Holder(mutate))\n"
            'print(view[0] + "!")\n'
        )
    return (
        "var original: List[Any] = []\n"
        "class Holder {\n"
        f"  fn {member}() -> Nil {{ original.push(1) }}\n"
        "}\n"
        "val boxed: Any = original\n"
        "val view = boxed as List[String]\n"
        f"Holder().{member}()\n"
        'print(view[0] + "!")\n'
    )


def _native_snippet(rng: random.Random, indent: int) -> str:
    if rng.choice(("sqrt", "parse")) == "sqrt":
        return "print(math.sqrt(4.0))"
    return 'val parsed = Int.parse("4")\n' + " " * indent + "if parsed != nil { print(parsed) }"


def generate_native_pure_refinement_program(rng: random.Random) -> str:
    """Generate a pure native-module call inside a refinement guard."""
    kind = rng.choice(NATIVE_REFINEMENT_KINDS)
    if kind == "field":
        return _fill(
            "class C { var v: Int? = 1 }\n"
            "fn f(c: C) -> Int {\n"
            "  if (c.v != nil) {\n"
            "    $NATIVE\n"
            "    return c.v + 1\n"
            "  }\n"
            "  return 0\n"
            "}\n"
            "print(f(C()))\n",
            NATIVE=_native_snippet(rng, 4),
        )
    if kind == "cast_field":
        return _fill(
            "class Box {\n"
            "  var items: List[String]\n"
            "  init() { this.items = [] }\n"
            "}\n"
            "fn f(x: Any) -> String {\n"
            "  val b = Box()\n"
            "  b.items = x as List[String]\n"
            "  $NATIVE\n"
            "  return b.items[0]\n"
            "}\n"
            'print(f(["a"]))\n',
            NATIVE=_native_snippet(rng, 2),
        )
    if kind == "global":
        return _fill(
            'var g: String? = "a"\n'
            "fn f() -> Int {\n"
            "  if (g != nil) {\n"
            "    $NATIVE\n"
            "    return len(g)\n"
            "  }\n"
            "  return 0\n"
            "}\n"
            "print(f())\n",
            NATIVE=_native_snippet(rng, 4),
        )
    return _fill(
        "fn g(m: Map[String, Int]) -> Int {\n"
        '  if (m.has("k")) {\n'
        "    $NATIVE\n"
        '    return m["k"] + 1\n'
        "  }\n"
        "  return 0\n"
        "}\n"
        'print(g({"k": 1}))\n',
        NATIVE=_native_snippet(rng, 4),
    )


CaseGenerator = Callable[[random.Random], str]

SPECIAL_GENERATORS: tuple[tuple[str, CaseGenerator], ...] = (
    ("generic_cast", generate_generic_cast_program),
    ("cast_alias", generate_cast_alias_program),
    ("user_iterator_write", generate_user_iterator_write_program),
    ("native_member", generate_native_member_program),
    ("native_pure_refinement", generate_native_pure_refinement_program),
)
_SPECIAL_GENERATOR_FUNCTIONS: tuple[CaseGenerator, ...] = tuple(
    generator for _name, generator in SPECIAL_GENERATORS
)


def generate_special_program(rng: random.Random) -> str:
    """Choose one of the deterministic edge-case families for ``rng``."""
    return rng.choice(_SPECIAL_GENERATOR_FUNCTIONS)(rng)
