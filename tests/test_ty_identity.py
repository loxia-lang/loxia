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


def _collect_ty_names(tree: ast.AST) -> set[str]:
    names = _primitive_imports(tree)
    functions = _ty_function_names(tree)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]
            for arg in args:
                if _is_ty_annotation(arg.annotation):
                    names.add(arg.arg)
            if node.args.vararg and _is_ty_annotation(node.args.vararg.annotation):
                names.add(node.args.vararg.arg)
            if node.args.kwarg and _is_ty_annotation(node.args.kwarg.annotation):
                names.add(node.args.kwarg.arg)
        elif (
            isinstance(node, ast.AnnAssign)
            and _is_ty_annotation(node.annotation)
            and isinstance(node.target, ast.Name)
        ):
            names.add(node.target.id)
    # Propagate simple assignments whose RHS is a Ty value/known Ty-returning call.
    changed = True
    while changed:
        changed = False
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                value = node.value
                derived = False
                if isinstance(value, ast.Call):
                    callee = value.func
                    if isinstance(callee, ast.Name) and callee.id in functions:
                        derived = True
                    if isinstance(callee, ast.Attribute) and callee.attr in functions:
                        derived = True
                elif (isinstance(value, ast.Name) and value.id in names) or (
                    isinstance(value, ast.Attribute) and value.attr in names
                ):
                    derived = True
                if not derived:
                    continue
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id not in names:
                        names.add(target.id)
                        changed = True
        # Propagate simple local assignments from calls/attributes whose type is Ty
        # even when the callee is not a top-level annotated function (e.g. self._infer).
    return names


def _operand_is_ty(node: ast.expr, ty_names: set[str]) -> bool:
    if isinstance(node, ast.Constant):
        return False
    return any(isinstance(sub, ast.Name) and sub.id in ty_names for sub in ast.walk(node))


def _violations(path: Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    ty_names = _collect_ty_names(tree)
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
            if _operand_is_ty(left, ty_names) or _operand_is_ty(right, ty_names):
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
