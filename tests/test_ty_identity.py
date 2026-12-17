# SPDX-License-Identifier: MIT OR Apache-2.0
"""`Ty` values are compared by equality, never by identity (CHK-ARQ.7, #530).

The lint walks the Python AST of production modules and rejects `is`/`is not`
between a `Ty`-typed value or primitive singleton and another non-`None` value.
`frontend/ty.py` is the type module where the canonical primitive singletons live;
comparisons there are allowed.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOTS = (
    ROOT / "loxia_core",
    ROOT / "loxia",
    ROOT / "runtime",
    ROOT / "tools",
)
ALLOWED = {ROOT / "loxia_core" / "frontend" / "ty.py"}
PRIMITIVE_NAMES = frozenset(
    {"ANY", "BOOL", "BYTES", "ERROR", "FLOAT", "INT", "NEVER", "NIL", "RANGE", "STRING"}
)
TY_VALUE_FIELDS = frozenset({"base", "element", "fn", "key", "ret", "value"})


def _is_ty_annotation(annotation: ast.expr | None) -> bool:
    if annotation is None:
        return False
    if isinstance(annotation, ast.Name):
        return annotation.id == "Ty"
    if isinstance(annotation, ast.Attribute):
        return annotation.attr == "Ty"
    if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
        return _is_ty_annotation(annotation.left) or _is_ty_annotation(annotation.right)
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        return annotation.value.strip() == "Ty"
    return False


def _annotation_has_ty(annotation: ast.expr | None) -> bool:
    if annotation is None:
        return False
    for node in ast.walk(annotation):
        if isinstance(node, ast.Name) and node.id == "Ty":
            return True
        if isinstance(node, ast.Attribute) and node.attr == "Ty":
            return True
    return False


def _primitive_imports(tree: ast.AST) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "loxia_core.frontend.ty":
            for item in node.names:
                if item.name in PRIMITIVE_NAMES:
                    found.add(item.asname or item.name)
    return found


def _ty_function_names(tree: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and _is_ty_annotation(
            node.returns
        ):
            names.add(node.name)
    return names


class _TyFacts:
    def __init__(self) -> None:
        self.names: set[str] = set()
        self.attrs: set[str] = set()
        self.containers: set[str] = set()
        self.functions: set[str] = set()

    def add_annotation(
        self,
        annotation: ast.expr | None,
        *,
        name: str | None = None,
        attr: str | None = None,
    ) -> None:
        if _is_ty_annotation(annotation):
            if attr is not None:
                self.attrs.add(attr)
            if name is not None:
                self.names.add(name)
        elif _annotation_has_ty(annotation):
            if attr is not None:
                self.containers.add(attr)
            if name is not None:
                self.containers.add(name)


def _collect_ty_facts(tree: ast.AST) -> _TyFacts:
    facts = _TyFacts()
    facts.names.update(_primitive_imports(tree))
    facts.functions.update(_ty_function_names(tree))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]
            for arg in args:
                facts.add_annotation(arg.annotation, name=arg.arg)
            if node.args.vararg is not None:
                facts.add_annotation(node.args.vararg.annotation, name=node.args.vararg.arg)
            if node.args.kwarg is not None:
                facts.add_annotation(node.args.kwarg.annotation, name=node.args.kwarg.arg)
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name):
                facts.add_annotation(node.annotation, name=node.target.id)
            elif isinstance(node.target, ast.Attribute):
                facts.add_annotation(node.annotation, attr=node.target.attr)
        elif isinstance(node, ast.ClassDef):
            for statement in node.body:
                if isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name):
                    facts.add_annotation(statement.annotation, attr=statement.target.id)

    changed = True
    while changed:
        changed = False
        for node in ast.walk(tree):
            if not isinstance(node, ast.Assign):
                continue
            if not _expr_is_ty(node.value, facts):
                continue
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id not in facts.names:
                    facts.names.add(target.id)
                    changed = True
                elif isinstance(target, ast.Attribute) and target.attr not in facts.attrs:
                    facts.attrs.add(target.attr)
                    changed = True
    return facts


def _is_ty_container(node: ast.expr, facts: _TyFacts) -> bool:
    if isinstance(node, ast.Name):
        return node.id in facts.containers
    if isinstance(node, ast.Attribute):
        return node.attr in facts.containers
    return False


def _expr_is_ty(node: ast.expr, facts: _TyFacts) -> bool:
    if isinstance(node, ast.Name):
        return node.id in facts.names
    if isinstance(node, ast.Attribute):
        if node.attr in facts.attrs:
            return True
        return node.attr in TY_VALUE_FIELDS and _expr_is_ty(node.value, facts)
    if isinstance(node, ast.Subscript):
        return _is_ty_container(node.value, facts)
    if isinstance(node, ast.Call):
        callee = node.func
        if isinstance(callee, ast.Name):
            return callee.id in facts.functions
        if isinstance(callee, ast.Attribute):
            if callee.attr in facts.functions:
                return True
            return callee.attr == "get" and _is_ty_container(callee.value, facts)
    return False


def _violations(path: Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    facts = _collect_ty_facts(tree)
    source_lines = path.read_text(encoding="utf-8").splitlines()
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Compare):
            continue
        operands = [node.left, *node.comparators]
        for index, operator in enumerate(node.ops):
            if not isinstance(operator, (ast.Is, ast.IsNot)):
                continue
            left = operands[index]
            right = operands[index + 1]
            if isinstance(left, ast.Constant) or isinstance(right, ast.Constant):
                continue
            if _expr_is_ty(left, facts) or _expr_is_ty(right, facts):
                text = source_lines[node.lineno - 1].strip()
                found.append((node.lineno, text))
    return found


def _production_files() -> list[Path]:
    files: list[Path] = []
    for root in SOURCE_ROOTS:
        files.extend(sorted(root.rglob("*.py")))
    return [path for path in files if path not in ALLOWED]


def test_no_identity_comparison_on_ty_outside_type_module() -> None:
    files = _production_files()
    assert len(files) > 100, f"lint walk is too small: {len(files)} files"
    violations = [
        f"{path.relative_to(ROOT)}:{line}: {text}"
        for path in files
        for line, text in _violations(path)
    ]
    assert not violations, "use `==`/`!=` for Ty instead of identity (CHK-ARQ.7):\n" + "\n".join(
        violations
    )


def test_lint_rejects_identity_comparison_on_ty(tmp_path: Path) -> None:
    sample = tmp_path / "sample.py"
    sample.write_text(
        "from loxia_core.frontend.ty import INT\ndef f(ty: Ty) -> bool:\n    return ty is INT\n",
        encoding="utf-8",
    )
    assert _violations(sample) == [(3, "return ty is INT")]


def test_lint_ignores_metadata_attribute_on_ty(tmp_path: Path) -> None:
    sample = tmp_path / "metadata.py"
    sample.write_text(
        "def f(ty: Ty, tok: object) -> bool:\n    return ty.token is tok\n",
        encoding="utf-8",
    )
    assert _violations(sample) == []


def test_lint_rejects_typed_attributes_and_subscripts(tmp_path: Path) -> None:
    attributes = tmp_path / "attributes.py"
    attributes.write_text(
        "class C:\n"
        "    left: Ty\n"
        "    right: Ty\n"
        "    def f(self) -> bool:\n"
        "        return self.left is self.right\n",
        encoding="utf-8",
    )
    assert _violations(attributes) == [(5, "return self.left is self.right")]

    subscript = tmp_path / "subscript.py"
    subscript.write_text(
        "class C:\n"
        "    types: dict[int, Ty]\n"
        "    def f(self, a: int, b: int) -> bool:\n"
        "        return self.types[a] is self.types[b]\n",
        encoding="utf-8",
    )
    assert _violations(subscript) == [(4, "return self.types[a] is self.types[b]")]
