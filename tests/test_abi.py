# SPDX-License-Identifier: MIT OR Apache-2.0
"""O ABI do runtime tem uma fonte só e um gate mecânico (issue #390).

O header C é a fonte única do ABI (ADR-0171): o lowering Python espelha os layouts e
as constantes.  Este módulo policia as duas metades:

- as declarações `_function("lox_*", ...)` do lowering contra os protótipos de
  `runtime/lox_runtime.h`/`runtime/kernel_gen.h` (símbolo, aridade, retorno e classes
  de parâmetro) — é o gate barato, sem toolchain;
- `sizeof`/`offsetof` das structs espelhadas e os valores das macros `LOX_*` contra o
  layout que o LLVM calcula a partir da tabela Python — precisa de `cc` e, por incluir
  o header real, da `libgc`.
"""

from __future__ import annotations

import ast
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "loxia_core" / "backend"
HEADERS = (ROOT / "runtime" / "lox_runtime.h", ROOT / "runtime" / "kernel_gen.h")

# `_function("lox_...")` também declara funções geradas; só os símbolos do runtime
# (`lox_*`) são confrontados com o header.  `setjmp` é macro da libc.
_RUNTIME_PREFIX = "lox_"
_SKIP_NAMES = frozenset({"_setjmp"})

# `_ANY`/`_any_type()` são a struct `LoxValue`; `_BOOL` só aparece em structs internas.
_LLVM_TYPES = {
    "_INT": "int",
    "_I32": "int",
    "_I64": "int",
    "_BOOL": "int",
    "_FLOAT": "float",
    "_VOID": "void",
    "_I8_PTR": "pointer",
    "_ANY": "struct",
}


@dataclass(frozen=True)
class Declaration:
    """Um protótipo de função lido do header C (classes ABI, sem `const`)."""

    name: str
    ret: str
    params: tuple[str, ...]

    @property
    def signature(self) -> tuple[str, tuple[str, ...]]:
        return (self.ret, self.params)


@dataclass(frozen=True)
class Site:
    """Uma declaração `_function(...)` com tipo resolvido pela AST."""

    name: str
    ret: str
    params: tuple[str, ...]
    where: str
    line: int

    @property
    def signature(self) -> tuple[str, tuple[str, ...]]:
        return (self.ret, self.params)


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.DOTALL)
    return re.sub(r"//[^\n]*", " ", text)


def _split_params(text: str) -> tuple[str, ...]:
    parts: list[str] = []
    depth = 0
    start = 0
    for index, char in enumerate(text):
        if char in "([":
            depth += 1
        elif char in ")]":
            depth -= 1
        elif char == "," and depth == 0:
            parts.append(text[start:index])
            start = index + 1
    parts.append(text[start:])
    cleaned = [part.strip() for part in parts if part.strip()]
    if cleaned == ["void"]:
        return ()
    return tuple(cleaned)


def _class(type_text: str, *, parameter: bool = False) -> str:
    """Classe ABI de um tipo C: `void`, `int`, `float`, `pointer` ou `struct`."""
    text = " ".join(type_text.split())
    text = text.replace("const ", "").replace("volatile ", "").replace("extern ", "")
    if parameter:
        # Parâmetros podem vir nomeados (`double value`, `char **argv`); o nome não
        # muda a classe ABI.
        text = re.sub(r"\s+[A-Za-z_]\w*(?:\[\d*\])?$", "", text)
    if text == "void":
        return "void"
    if "*" in text or "[" in text:
        return "pointer"
    if text in ("double", "float"):
        return "float"
    if text == "LoxValue" or text.startswith("struct "):
        return "struct"
    return "int"


def _header_declarations() -> dict[str, Declaration]:
    declarations: dict[str, Declaration] = {}
    for header in HEADERS:
        text = _strip_comments(header.read_text(encoding="utf-8"))
        # As diretivas de pré-processador (`#ifndef`, `#define`, `#include`) não
        # entram num protótipo; removê-las antes de partir por `;` evita lixo.
        text = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
        for chunk in text.split(";"):
            chunk = chunk.strip()
            if "(" not in chunk or ")" not in chunk:
                continue
            open_paren = chunk.index("(")
            before = chunk[:open_paren].strip()
            if not before:
                continue
            match = re.search(r"([A-Za-z_]\w*)\s*$", before)
            if match is None:
                continue
            name = match.group(1)
            close_paren = chunk.rindex(")")
            after = chunk[close_paren + 1 :].strip()
            # Só protótipos: depois do `)` pode vir `__attribute__`, nada de corpo.
            if "{" in after:
                continue
            ret = before[: match.start()].strip()
            if not ret:
                continue
            params = tuple(
                _class(part, parameter=True)
                for part in _split_params(chunk[open_paren + 1 : close_paren])
            )
            declarations.setdefault(
                name,
                Declaration(name, _class(ret), params),
            )
    return declarations


def _python_class(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return _LLVM_TYPES.get(node.id)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        if node.func.attr == "_any_type":
            return "struct"
        if node.func.attr == "pointer_pointer":
            return "pointer"
    return None


def _python_sites() -> tuple[list[Site], list[str]]:
    sites: list[Site] = []
    unresolved: list[str] = []
    for path in sorted(BACKEND.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "_function"
                and len(node.args) == 3
            ):
                continue
            name_node, ret_node, params_node = node.args
            if not (
                isinstance(name_node, ast.Constant)
                and isinstance(name_node.value, str)
                and (name_node.value.startswith(_RUNTIME_PREFIX) or name_node.value in _SKIP_NAMES)
            ):
                continue
            if name_node.value in _SKIP_NAMES:
                continue
            ret = _python_class(ret_node)
            param_nodes = params_node.elts if isinstance(params_node, ast.List) else []
            params = tuple(_python_class(param) for param in param_nodes)
            if ret is None or any(param is None for param in params):
                # Um símbolo de runtime com tipo dinâmico seria um furo no gate:
                # aparece como falha, não como skip silencioso.
                unresolved.append(f"{path.relative_to(ROOT)}:{node.lineno}: `{name_node.value}`")
                continue
            sites.append(
                Site(
                    name_node.value,
                    ret,
                    params,  # type: ignore[arg-type]
                    str(path.relative_to(ROOT)),
                    node.lineno,
                )
            )
    return sites, unresolved


def test_runtime_declarations_match_header_externs() -> None:
    declared = _header_declarations()
    sites, unresolved = _python_sites()
    assert sites, 'nenhuma declaração `_function("lox_*")` encontrada'
    assert not unresolved, "declarações de runtime com tipo não resolvido pela AST: " + ", ".join(
        unresolved
    )

    failures: list[str] = []
    signatures: dict[str, tuple[str, tuple[str, ...]]] = {}
    for site in sites:
        previous = signatures.setdefault(site.name, site.signature)
        if previous != site.signature:
            failures.append(
                f"{site.where}:{site.line}: `{site.name}` declarado como "
                f"{site.signature} e antes como {previous}"
            )
        declaration = declared.get(site.name)
        if declaration is None:
            failures.append(
                f"{site.where}:{site.line}: `{site.name}` não existe nos headers do runtime"
            )
            continue
        if declaration.signature != site.signature:
            failures.append(
                f"{site.where}:{site.line}: `{site.name}` no lowering é {site.signature}; "
                f"no header é {declaration.signature}"
            )

    assert not failures, "declarações de runtime divergentes do header:\n" + "\n".join(failures)


def _probe_source(structs: tuple[object, ...], constants: dict[str, int]) -> str:
    lines = [
        "#include <stddef.h>",
        "#include <stdint.h>",
        "#include <stdio.h>",
        '#include "lox_runtime.h"',
        "int main(void) {",
    ]
    for struct in structs:
        c_name = struct.c_name  # type: ignore[attr-defined]
        lines.append(f'printf("{c_name} %zu\\n", sizeof({c_name}));')
        for field in struct.fields:  # type: ignore[attr-defined]
            lines.append(
                f'printf("{c_name}.{field.name} %zu\\n", offsetof({c_name}, {field.name}));'
            )
    lines.append('printf("instance.header %zu\\n", sizeof(void *) + sizeof(int64_t));')
    for name in constants:
        lines.append(f'printf("{name} %lld\\n", (long long){name});')
    lines.append("return 0;")
    lines.append("}")
    return "\n".join(lines) + "\n"


def _llvm_layout() -> tuple[dict[str, int], dict[str, int]]:
    """Tamanho e offsets que o LLVM calcula para as structs espelhadas."""
    import llvmlite.binding as binding

    from loxia_core.backend.lower_model import ABI_STRUCTS

    binding.initialize_native_target()
    text = "".join(
        f"%{struct.c_name} = type {{ "
        + ", ".join(str(field.llvm) for field in struct.fields)
        + " }\n"
        for struct in ABI_STRUCTS
    )
    module = binding.parse_assembly(text)
    target_data = binding.Target.from_default_triple().create_target_machine().target_data
    sizes: dict[str, int] = {}
    offsets: dict[str, int] = {}
    for struct in ABI_STRUCTS:
        type_ref = module.get_struct_type(struct.c_name)
        sizes[struct.c_name] = target_data.get_abi_size(type_ref)
        for index, field in enumerate(struct.fields):
            offsets[f"{struct.c_name}.{field.name}"] = target_data.get_element_offset(
                type_ref, index
            )
    return sizes, offsets


@pytest.mark.backend
def test_c_structs_and_constants_match_python_layout(tmp_path: Path) -> None:
    compiler = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")
    if compiler is None:
        pytest.skip("nenhum compilador C encontrado (cc, clang ou gcc)")
    pytest.importorskip("llvmlite")

    from loxia_core.backend.lower_model import (
        ABI_CONSTANTS,
        ABI_STRUCTS,
        INSTANCE_HEADER_BYTES,
    )

    source = tmp_path / "abi_probe.c"
    binary = tmp_path / "abi_probe"
    source.write_text(_probe_source(ABI_STRUCTS, ABI_CONSTANTS), encoding="utf-8")
    compile_result = subprocess.run(
        [compiler, "-std=c11", "-I", str(ROOT / "runtime"), str(source), "-o", str(binary)],
        capture_output=True,
        text=True,
        check=False,
    )
    if compile_result.returncode != 0:
        stderr = compile_result.stderr
        if "gc.h" in stderr and ("No such file" in stderr or "not found" in stderr):
            pytest.skip("libgc ausente (header gc.h); o gate de ABI precisa do runtime")
        pytest.fail(f"o probe C do ABI não compilou:\n{stderr}")
    run_result = subprocess.run([str(binary)], capture_output=True, text=True, check=False)
    assert run_result.returncode == 0, run_result.stderr

    measured: dict[str, int] = {}
    for line in run_result.stdout.splitlines():
        key, _, value = line.partition(" ")
        measured[key] = int(value)

    sizes, offsets = _llvm_layout()
    failures: list[str] = []
    for struct in ABI_STRUCTS:
        if measured.get(struct.c_name) != sizes[struct.c_name]:
            failures.append(
                f"{struct.c_name}: C sizeof={measured.get(struct.c_name)} "
                f"LLVM={sizes[struct.c_name]}"
            )
        for field in struct.fields:
            key = f"{struct.c_name}.{field.name}"
            if measured.get(key) != offsets[key]:
                failures.append(f"{key}: C offsetof={measured.get(key)} LLVM={offsets[key]}")

    if measured.get("instance.header") != INSTANCE_HEADER_BYTES:
        failures.append(
            "header da instância: C sizeof(void*) + sizeof(int64_t)="
            f"{measured.get('instance.header')} Python={INSTANCE_HEADER_BYTES}"
        )
    for name, expected in ABI_CONSTANTS.items():
        if measured.get(name) != expected:
            failures.append(f"{name}: C={measured.get(name)} Python={expected}")

    assert not failures, "o layout C divergiu do layout Python:\n" + "\n".join(failures)
