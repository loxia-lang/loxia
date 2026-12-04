# SPDX-License-Identifier: MIT OR Apache-2.0
"""Frames de binding do lowering: refs sem `Decl` são erro interno (issue #290).

O THIR só entrega `Ref` com `storage` já resolvido; um `decl` ausente ou que não
está no frame correspondente é invariante quebrada, não um caminho de programa.
Estes testes policiam a mensagem e a ausência de escrita em frame errado.
"""

from __future__ import annotations

import pytest
from llvmlite import ir as llvm_ir

from loxia_core.backend.lower import BackendError, Lowerer
from loxia_core.backend.lower_model import Binding, ValueType
from loxia_core.frontend.ty import TyVar
from loxia_core.thir import Ref, Storage, TModule

pytestmark = pytest.mark.backend


def _lowering() -> Lowerer:
    module = TModule(
        source_path="<test>",
        statements=(),
        decls=(),
        instances=(),
        type_aliases=(),
        entry=None,
    )
    return Lowerer(llvm_ir.Module(name="binding-frames"), thir=module)


@pytest.mark.parametrize(
    ("storage", "decl", "name"),
    [
        (Storage.CAPTURE, None, "captured"),
        (Storage.LOCAL, 999, "local"),
        (Storage.GLOBAL, None, "global"),
        (Storage.GLOBAL, 999, "global"),
    ],
)
def test_lookup_requires_a_bound_decl(storage: Storage, decl: int | None, name: str) -> None:
    lowering = _lowering()
    with pytest.raises(BackendError, match=f"Undefined variable '{name}'"):
        lowering._lookup(Ref(storage, decl, name), 1)


def test_replace_binding_ignores_refs_without_a_slot() -> None:
    lowering = _lowering()
    binding = Binding(None, ValueType.INT)
    lowering._replace_binding(Ref(Storage.CAPTURE, None, "captured"), binding)
    lowering._replace_binding(Ref(Storage.LOCAL, None, "local"), binding)
    lowering._replace_binding(Ref(Storage.LOCAL, 7, "local"), binding)
    lowering._replace_binding(Ref(Storage.GLOBAL, None, "global"), binding)
    assert lowering._captures == {}
    assert lowering._globals == {}


def test_recursive_type_substitution_is_a_declared_gap() -> None:
    """`T -> T` no `_type_subst` é recusa explícita, nunca RecursionError (#409)."""
    lowering = _lowering()
    lowering._type_subst["T"] = TyVar("T", 1)
    with pytest.raises(BackendError, match="Recursive type parameter 'T'"):
        lowering._type_desc(TyVar("T", 1), 1)
