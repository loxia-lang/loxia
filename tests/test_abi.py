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
import importlib.util
import os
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
# Sítios `_function` cujo nome é montado em runtime (variável/f-string). A AST não
# consegue provar o nome, então a assinatura é fixada aqui e a lista de expressões
# dinâmicas é fechada abaixo: um sítio novo falha até entrar na tabela. A lista casa
# (arquivo, texto da expressão); mudar as chaves de um dict já listado exige atualizar
# `_DYNAMIC_DECLARATIONS` à mão (o guard de `_function` e o corpus continuam de rede).
# A exceção é `primitive.c_symbol`: `runtime/kernel_gen.h` nasce da mesma tabela de
# primitivas e o `kernel.c` inclui o header gerado, então a assinatura já tem fonte única.
_DYNAMIC_DECLARATIONS: dict[str, tuple[str, tuple[str, ...]]] = {
    "lox_int_add_checked": ("int", ("int", "int", "int", "int")),
    "lox_int_sub_checked": ("int", ("int", "int", "int", "int")),
    "lox_int_mul_checked": ("int", ("int", "int", "int", "int")),
    "lox_int_div": ("int", ("int", "int", "int", "int")),
    "lox_int_div_checked": ("int", ("int", "int", "int", "int")),
    "lox_int_mod": ("int", ("int", "int", "int", "int")),
    "lox_int_mod_checked": ("int", ("int", "int", "int", "int")),
    "lox_int_pow": ("int", ("int", "int", "int", "int")),
    "lox_int_pow_checked": ("int", ("int", "int", "int", "int")),
    "lox_math_floor": ("int", ("float", "int", "int")),
    "lox_math_ceil": ("int", ("float", "int", "int")),
    "lox_math_round": ("int", ("float", "int", "int")),
    "lox_math_trunc": ("int", ("float", "int", "int")),
    "lox_parse_int": ("struct", ("pointer",)),
    "lox_parse_float": ("struct", ("pointer",)),
    "lox_map_keys": ("pointer", ("pointer",)),
    "lox_map_values": ("pointer", ("pointer",)),
    "lox_list_version": ("int", ("pointer",)),
    "lox_map_version": ("int", ("pointer",)),
    "lox_bytes_from_hex": ("pointer", ("pointer",)),
    "lox_bytes_from_base64": ("pointer", ("pointer",)),
}
_DYNAMIC_EXPRESSIONS = frozenset(
    {
        ("lower.py", "div_name"),
        ("lower.py", "helper"),
        ("lower.py", "mod_name"),
        ("lower.py", "pow_name"),
        ("lower_bytes.py", "function"),
        ("lower_calls.py", "primitive.c_symbol"),
        ("lower_containers.py", "function"),
        ("lower_math.py", "function"),
        ("lower_math.py", "f'lox_math_{name}'"),
        ("lower_range.py", "getter"),
    }
)


def _skip_or_fail(reason: str) -> None:
    """Toolchain ausente: skip local, falha no CI que exige o backend nativo."""
    if os.environ.get("LOX_REQUIRE_LLVM") == "1":
        pytest.fail(reason, pytrace=False)
    pytest.skip(reason)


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


def _header_declarations() -> tuple[dict[str, Declaration], list[str]]:
    declarations: dict[str, Declaration] = {}
    conflicts: list[str] = []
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
            candidate = Declaration(name, _class(ret), params)
            previous = declarations.get(name)
            if previous is None:
                declarations[name] = candidate
            elif previous.signature != candidate.signature:
                conflicts.append(
                    f"{header.relative_to(ROOT)}: `{name}` declarado como "
                    f"{previous.signature} e como {candidate.signature}"
                )
    return declarations, conflicts


def _python_class(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return _LLVM_TYPES.get(node.id)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        if node.func.attr == "_any_type":
            return "struct"
        if node.func.attr == "pointer_pointer":
            return "pointer"
    return None


def _python_sites() -> tuple[list[Site], list[str], list[tuple[str, str, int]]]:
    sites: list[Site] = []
    unresolved: list[str] = []
    dynamic: list[tuple[str, str, int]] = []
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
            if not isinstance(name_node, ast.Constant):
                dynamic.append((path.name, ast.unparse(name_node), node.lineno))
                continue
            if not (
                isinstance(name_node.value, str)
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
    return sites, unresolved, dynamic


def test_runtime_declarations_match_header_externs() -> None:
    declared, conflicts = _header_declarations()
    sites, unresolved, dynamic = _python_sites()
    assert sites, 'nenhuma declaração `_function("lox_*")` encontrada'
    assert not conflicts, "protótipos conflitantes no header:\n" + "\n".join(conflicts)
    assert not unresolved, "declarações de runtime com tipo não resolvido pela AST: " + ", ".join(
        unresolved
    )

    failures: list[str] = []
    unknown_dynamic = {
        (where, expression)
        for where, expression, _ in dynamic
        if (where, expression) not in _DYNAMIC_EXPRESSIONS
    }
    failures.extend(
        f"{where}:{line}: sítio `_function({expression}, ...)` fora da whitelist; "
        "acrescente o símbolo em _DYNAMIC_DECLARATIONS/_DYNAMIC_EXPRESSIONS"
        for where, expression, line in dynamic
        if (where, expression) in unknown_dynamic
    )
    for name, signature in _DYNAMIC_DECLARATIONS.items():
        declaration = declared.get(name)
        if declaration is None:
            failures.append(f"_DYNAMIC_DECLARATIONS: `{name}` não existe no header")
        elif declaration.signature != signature:
            failures.append(
                f"_DYNAMIC_DECLARATIONS: `{name}` é {signature}, "
                f"mas o header tem {declaration.signature}"
            )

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
            lines.append(
                f'printf("{c_name}.{field.name}.size %zu\\n", '
                f"sizeof((({c_name} *)0)->{field.name}));"
            )
            lines.append(
                f'printf("{c_name}.{field.name}.type %d\\n", '
                f"_Generic((({c_name} *)0)->{field.name}, {field.c_type}: 1, default: 0));"
            )
    lines.append('printf("instance.header %zu\\n", sizeof(void *) + sizeof(int64_t));')
    for name in constants:
        lines.append(f'printf("{name} %lld\\n", (long long){name});')
    lines.append("return 0;")
    lines.append("}")
    return "\n".join(lines) + "\n"


def _llvm_layout() -> tuple[dict[str, int], dict[str, int], dict[str, int]]:
    """Tamanho, offsets e tamanho de campo que o LLVM calcula para o ABI espelhado."""
    import llvmlite.binding as binding

    from loxia_core.backend.lower_model import ABI_STRUCTS

    binding.initialize_native_target()
    # Uma struct nomeada por struct espelhada e uma por campo: o TargetData só
    # aceita o tipo vindo de um módulo (não o `ir.Type` do llvmlite).
    text = "".join(
        f"%{struct.c_name} = type {{ "
        + ", ".join(str(field.llvm) for field in struct.fields)
        + " }\n"
        for struct in ABI_STRUCTS
    )
    field_names: dict[str, str] = {}
    index = 0
    for struct in ABI_STRUCTS:
        for field in struct.fields:
            name = f"abi_field_{index}"
            text += f"%{name} = type {{ {field.llvm} }}\n"
            field_names[f"{struct.c_name}.{field.name}"] = name
            index += 1
    module = binding.parse_assembly(text)
    target_data = binding.Target.from_default_triple().create_target_machine().target_data
    sizes: dict[str, int] = {}
    offsets: dict[str, int] = {}
    field_sizes: dict[str, int] = {}
    for struct in ABI_STRUCTS:
        type_ref = module.get_struct_type(struct.c_name)
        sizes[struct.c_name] = target_data.get_abi_size(type_ref)
        for field_index, field in enumerate(struct.fields):
            key = f"{struct.c_name}.{field.name}"
            offsets[key] = target_data.get_element_offset(type_ref, field_index)
            field_sizes[key] = target_data.get_abi_size(module.get_struct_type(field_names[key]))
    return sizes, offsets, field_sizes


@pytest.mark.backend
def test_c_structs_and_constants_match_python_layout(tmp_path: Path) -> None:
    if importlib.util.find_spec("llvmlite") is None:
        _skip_or_fail("llvmlite não instalado; rode `uv sync --extra llvm`")
    compiler = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")
    if compiler is None:
        _skip_or_fail("nenhum compilador C encontrado (cc, clang ou gcc)")
        return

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
            _skip_or_fail("libgc ausente (header gc.h); o gate de ABI precisa do runtime")
        pytest.fail(f"o probe C do ABI não compilou:\n{stderr}")
    run_result = subprocess.run([str(binary)], capture_output=True, text=True, check=False)
    assert run_result.returncode == 0, run_result.stderr

    measured: dict[str, int] = {}
    for line in run_result.stdout.splitlines():
        key, _, value = line.partition(" ")
        measured[key] = int(value)

    sizes, offsets, field_sizes = _llvm_layout()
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
            if measured.get(f"{key}.size") != field_sizes[key]:
                failures.append(
                    f"{key}.size: C sizeof={measured.get(f'{key}.size')} LLVM={field_sizes[key]}"
                )
            if measured.get(f"{key}.type") != 1:
                failures.append(
                    f"{key}.type: o header não declara `{field.c_type}` "
                    "(divergência de tipo com o mesmo tamanho)"
                )

    if measured.get("instance.header") != INSTANCE_HEADER_BYTES:
        failures.append(
            "header da instância: C sizeof(void*) + sizeof(int64_t)="
            f"{measured.get('instance.header')} Python={INSTANCE_HEADER_BYTES}"
        )
    for name, expected in ABI_CONSTANTS.items():
        if measured.get(name) != expected:
            failures.append(f"{name}: C={measured.get(name)} Python={expected}")

    assert not failures, "o layout C divergiu do layout Python:\n" + "\n".join(failures)


@pytest.mark.backend
def test_function_rejects_conflicting_runtime_signature() -> None:
    if importlib.util.find_spec("llvmlite") is None:
        _skip_or_fail("llvmlite não instalado; rode `uv sync --extra llvm`")

    from loxia_core.backend import llvm_ir
    from loxia_core.backend.lower import Lowerer
    from loxia_core.backend.lower_model import BackendError

    # `_function` não depende do programa: o módulo e o cache são o estado que ele lê.
    lowerer = object.__new__(Lowerer)
    lowerer.module = llvm_ir.new_module("abi_guard")
    lowerer._runtime = {}
    i64 = llvm_ir.int_type(64)
    lowerer._function("lox_abi_probe", i64, [i64])
    with pytest.raises(BackendError, match="declared as"):
        lowerer._function("lox_abi_probe", llvm_ir.void_type(), [i64])
