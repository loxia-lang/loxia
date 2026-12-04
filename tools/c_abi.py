# SPDX-License-Identifier: MIT OR Apache-2.0
"""ABI do compilador F4: gera `loxia_core/c_backend/abi_gen.lx` do header C.

O header `runtime/lox_runtime.h` é a fonte única do ABI (ADR-0171 §2). O compilador em
Loxia não pode rodar `sizeof`/`offsetof`: ele é um programa Loxia. A tabela de valores
esperados nasce de um probe C compilado com o header real e é **gerada** para uma fonte
Loxia; o C gerado emite `_Static_assert` desses valores. Se o header mudar, o probe muda,
`--check` falha e o build do C gerado falha até a tabela ser regerada — que é o tripwire.

`--check` compara a fonte gerada com a medição; `--update` regrava. O tool não escreve
nada além de `abi_gen.lx` e só roda com `cc` + `libgc` (o header inclui `<gc.h>`).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIME_DIR = ROOT / "runtime"
TARGET = ROOT / "loxia_core" / "c_backend" / "abi_gen.lx"

# Formas do header, na ordem em que o contrato as declara. O probe usa esta lista para
# `sizeof`/`offsetof`; o C gerado repete os mesmos valores em `_Static_assert`.
SHAPES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("LoxStr", ("byte_len", "cp_len", "flat", "cp_offsets", "hash", "left", "right")),
    ("LoxFrame", ("name", "file", "call_file", "call_line", "call_column")),
    (
        "LoxFnSig",
        ("min_arity", "max_arity", "variadic", "n_params", "params", "ret"),
    ),
    (
        "LoxClosure",
        ("fn", "env", "display", "min_arity", "max_arity", "signature"),
    ),
    (
        "LoxClassDescRuntime",
        (
            "super",
            "id",
            "name",
            "vtable",
            "field_count",
            "init",
            "init_min",
            "init_max",
            "interface_count",
            "interfaces",
        ),
    ),
    ("LoxInterfaceEntryRuntime", ("interface_id", "itab")),
    ("LoxRange", ("start", "end", "step", "inclusive")),
    ("LoxValue", ("tag", "payload")),
    ("LoxList", ("count", "capacity", "items", "version", "raw", "kind")),
    ("LoxMapEntry", ("key", "value")),
    (
        "LoxMap",
        ("count", "capacity", "entries", "version", "index", "index_capacity"),
    ),
    ("LoxTuple", ("count", "items")),
    ("LoxBytes", ("len", "data")),
    (
        "LoxEnumValue",
        ("enum_id", "enum_name", "variant_name", "count", "payload"),
    ),
    ("LoxTypeDesc", ("kind", "a", "b", "count", "items", "sig")),
    ("LoxTypeCache", ("text", "desc", "next")),
    (
        "LoxException",
        (
            "type_name",
            "instance",
            "message",
            "code",
            "file",
            "line",
            "column",
            "trace_depth",
            "site",
        ),
    ),
    (
        "LoxTryFrame",
        ("env", "previous", "exception", "active", "depth", "handler_stack"),
    ),
    ("LoxBuffer", ("data", "length", "capacity", "active", "active_depth")),
)

HEADER = "lox_runtime.h"


class ToolchainMissing(RuntimeError):
    """`cc`/`libgc` ausente: o probe não compila."""


def probe_source() -> str:
    """Programa C que imprime `sizeof`/`offsetof` de todas as formas."""
    lines = [
        "#include <stddef.h>",
        "#include <stdint.h>",
        "#include <stdio.h>",
        '#include "lox_runtime.h"',
        "int main(void) {",
    ]
    for name, fields in SHAPES:
        lines.append(f'printf("{name} %zu\\n", sizeof({name}));')
        for field in fields:
            lines.append(f'printf("{name}.{field} %zu\\n", offsetof({name}, {field}));')
    lines.append('printf("instance.header %zu\\n", sizeof(void *) + sizeof(int64_t));')
    lines.append("return 0;")
    lines.append("}")
    return "\n".join(lines) + "\n"


def measure(compiler: str) -> dict[str, int]:
    """Compila e roda o probe; devolve `shape[.field] -> valor`."""
    with tempfile.TemporaryDirectory(prefix="lox-c-abi-") as directory:
        source = Path(directory) / "abi_probe.c"
        binary = Path(directory) / "abi_probe"
        source.write_text(probe_source(), encoding="utf-8")
        build = subprocess.run(
            [compiler, "-std=c11", "-I", str(RUNTIME_DIR), str(source), "-o", str(binary)],
            capture_output=True,
            text=True,
            check=False,
        )
        if build.returncode != 0:
            stderr = build.stderr
            if "gc.h" in stderr and ("No such file" in stderr or "not found" in stderr):
                raise ToolchainMissing("libgc ausente (header gc.h)")
            raise ToolchainMissing(f"o probe de ABI não compilou:\n{stderr}")
        run = subprocess.run([str(binary)], capture_output=True, text=True, check=False)
        if run.returncode != 0:
            raise ToolchainMissing(f"o probe de ABI não executou: {run.stderr}")
    measured: dict[str, int] = {}
    for line in run.stdout.splitlines():
        key, _, value = line.partition(" ")
        measured[key] = int(value)
    return measured


def asserts(measured: dict[str, int]) -> list[str]:
    """Linhas de `_Static_assert` do C gerado, na ordem determinística do header."""
    lines: list[str] = []
    for name, fields in SHAPES:
        size = measured.get(name)
        if size is None:
            raise ToolchainMissing(f"o probe não mediu `{name}`")
        lines.append(f'_Static_assert(sizeof({name}) == (size_t){size}, "ABI: sizeof({name})");')
        for field in fields:
            key = f"{name}.{field}"
            offset = measured.get(key)
            if offset is None:
                raise ToolchainMissing(f"o probe não mediu `{key}`")
            lines.append(
                f'_Static_assert(offsetof({name}, {field}) == (size_t){offset}, "ABI: {key}");'
            )
    header = measured.get("instance.header")
    if header is None:
        raise ToolchainMissing("o probe não mediu o header da instância")
    lines.append(
        "_Static_assert(sizeof(void *) + sizeof(int64_t) == "
        f'(size_t){header}, "ABI: instance.header");'
    )
    return lines


def module_text(lines: list[str]) -> str:
    """Fonte Loxia gerada com a lista de asserts (determinística)."""
    rendered = [json.dumps(line, ensure_ascii=True) for line in lines]
    body = "\n".join(f"    {item}," for item in rendered)
    return (
        "# SPDX-License-Identifier: MIT OR Apache-2.0\n"
        "# Generated by tools/c_abi.py from runtime/lox_runtime.h -- DO NOT EDIT.\n"
        "#\n"
        "# _Static_assert de sizeof/offsetof das formas do ABI (ADR-0171 §2, #390).\n"
        "# O header é a fonte única: regenere com `make c-abi` quando ele mudar.\n"
        "\n"
        "fn abiAssertsData() -> List[String] {\n"
        "  return [\n"
        f"{body}\n"
        "  ]\n"
        "}\n"
    )


def generated(compiler: str) -> str:
    return module_text(asserts(measure(compiler)))


def compiler() -> str:
    from loxia_core.native_build import compiler_binary

    found = compiler_binary()
    if found is None:
        raise ToolchainMissing("nenhum compilador C encontrado (cc, clang ou gcc)")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true", help="confere a fonte gerada")
    group.add_argument("--update", action="store_true", help="regrava abi_gen.lx")
    args = parser.parse_args(argv)

    try:
        text = generated(compiler())
    except ToolchainMissing as error:
        print(f"error: ABI do F4 indisponível: {error}", file=sys.stderr)
        return 2

    if args.update:
        TARGET.write_text(text, encoding="utf-8")
        print(f"wrote {TARGET.relative_to(ROOT)}")
        return 0

    current = TARGET.read_text(encoding="utf-8") if TARGET.exists() else ""
    if current != text:
        print(
            "error: loxia_core/c_backend/abi_gen.lx está desatualizado; rode `make c-abi`",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
