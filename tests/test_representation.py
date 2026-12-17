# SPDX-License-Identifier: MIT OR Apache-2.0
"""Single machine-representation table and its generated C/THIR copies (CHK-ARQ.5)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from loxia_core.frontend.ty import (
    ANY,
    BOOL,
    BYTES,
    ERROR,
    FLOAT,
    INT,
    NEVER,
    NIL,
    PRIMITIVES,
    RANGE,
    STRING,
    ClassObjectTy,
    ClassTy,
    EnumTy,
    FnTy,
    InterfaceTy,
    ListTy,
    MapTy,
    Prim,
    TupleTy,
    UnionTy,
)
from loxia_core.representation import (
    OPTIONAL_POINTER_PRIMS,
    OPTIONAL_SCALAR_REPS,
    POINTER_TYPE_NAMES,
    PRIM_REP,
    rep_code,
)
from loxia_core.thir.serialize import _decode_ty, _encode_ty

ROOT = Path(__file__).resolve().parents[1]
GENERATOR = ROOT / "runtime" / "gen_representation.py"
C_HEADER = ROOT / "runtime" / "representation_gen.h"
LX_MODULE = ROOT / "loxia_core" / "thir_eval" / "representation_gen.lx"


def test_generated_c_and_thir_tables_are_current() -> None:
    result = subprocess.run(
        [sys.executable, str(GENERATOR), "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr


def test_generated_files_expose_the_shared_table() -> None:
    c_text = C_HEADER.read_text(encoding="utf-8")
    lx_text = LX_MODULE.read_text(encoding="utf-8")

    assert "static int64_t lox_rep_code(const LoxTypeDesc *type)" in c_text
    assert "fn tyRep(ty: Any) -> Int" in lx_text
    for name, c_kind, label, code in (
        ("Int", 1, "int", 101),
        ("Float", 2, "float", 102),
        ("Bool", 3, "bool", 103),
    ):
        assert f"return {code};" in c_text
        assert f"return {code}" in lx_text
        assert f"case {c_kind}: /* {label} */" in c_text
        assert f"other->kind == {c_kind}" in c_text
        assert name in lx_text


def test_generated_tables_cover_every_grouping_entry() -> None:
    c_text = C_HEADER.read_text(encoding="utf-8")
    lx_text = LX_MODULE.read_text(encoding="utf-8")

    for shape in POINTER_TYPE_NAMES:
        assert f'kind == "{shape}"' in lx_text, shape
        assert f'otherKind == "{shape}"' in lx_text, shape
    assert "case -6: /* class object */" in c_text
    assert "other->kind == -6" in c_text
    for name, code in PRIM_REP.items():
        if code:
            assert f'name == "{name}"' in lx_text, name
    for name, code in OPTIONAL_SCALAR_REPS.items():
        assert f'otherName == "{name}"' in lx_text, name
        assert f"return {code}" in lx_text, name
    for name in OPTIONAL_POINTER_PRIMS:
        assert f'otherName == "{name}"' in lx_text, name


def test_representation_survives_thir_serialization() -> None:
    shapes = (
        ANY,
        ERROR,
        NEVER,
        NIL,
        BOOL,
        INT,
        FLOAT,
        STRING,
        BYTES,
        RANGE,
        ListTy(INT),
        MapTy(STRING, INT),
        TupleTy((INT, STRING)),
        ClassTy("C"),
        ClassTy("Box", (INT,)),
        EnumTy("E"),
        InterfaceTy("I"),
        ClassObjectTy("C"),
        FnTy((INT,), INT, 1),
        FnTy((INT,), ListTy(STRING), 0, variadic=True),
        UnionTy((INT, NIL)),
        UnionTy((STRING, NIL)),
        UnionTy((INT, STRING)),
    )

    for ty in shapes:
        payload = _encode_ty(ty)
        decoded = _decode_ty(payload)
        assert rep_code(decoded) == rep_code(ty), (ty, payload, decoded)


def test_thir_decode_uses_canonical_primitive_witnesses() -> None:
    for name, expected in PRIMITIVES.items():
        decoded = _decode_ty({"k": "prim", "name": name})
        assert decoded is expected, name
        assert decoded == expected
    assert _decode_ty(_encode_ty(ERROR)) is ERROR

    unknown = _decode_ty({"k": "prim", "name": "Future"})
    assert isinstance(unknown, Prim)
    assert unknown == Prim("Future")
    assert rep_code(unknown) == 0
