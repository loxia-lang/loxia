# SPDX-License-Identifier: MIT OR Apache-2.0
"""S8a: bootstrap stage0 → C0 → stage1 do compilador F4 (marcador `c_bootstrap`).

O bootstrap é caro (constrói o compilador em Loxia, roda o self-compile e quatro
validações de C0); por isso fica fora de `make check`/`make test`, num alvo próprio e
serial. A sessão compartilha um único resultado; os testes são asserções sobre ele e
sobre a identidade de cache.
"""

from __future__ import annotations

import hashlib
import json
import os

import pytest

from loxia_core.execution.limits import DEFAULT_HEAP_BYTES
from tests.c_bootstrap_harness import verify
from tests.thir_support import missing_toolchain
from tools.c_bootstrap import (
    BOOTSTRAP_HEAP_BYTES,
    DISPLAY_ENTRY,
    ROOT,
    CanonicalPayload,
    stage1_cache_key,
)

pytestmark = pytest.mark.c_bootstrap


@pytest.fixture(scope="session")
def toolchain() -> None:
    missing = missing_toolchain()
    if missing is None:
        return
    if os.environ.get("LOX_REQUIRE_LLVM") == "1":
        pytest.fail(missing, pytrace=False)
    pytest.skip(missing)


@pytest.fixture(scope="session")
def bootstrap_result(tmp_path_factory: pytest.TempPathFactory, toolchain: None) -> object:
    from tests.c_bootstrap_harness import run_bootstrap

    return run_bootstrap(tmp_path_factory.mktemp("c-bootstrap"))


def test_stage0_c0_stage1_sao_reproduziveis(bootstrap_result: object) -> None:
    from tools.c_bootstrap import BootstrapResult

    assert isinstance(bootstrap_result, BootstrapResult)
    assert verify(bootstrap_result) == ()


def test_payload_canonico_tem_path_relativo_e_digest(bootstrap_result: object) -> None:
    from tools.c_bootstrap import BootstrapResult

    assert isinstance(bootstrap_result, BootstrapResult)
    payload = bootstrap_result.payload
    document = json.loads(payload.text)
    assert document["source_path"] == DISPLAY_ENTRY
    assert ROOT.as_posix() not in payload.text
    assert payload.digest == hashlib.sha256(payload.text.encode("utf-8")).hexdigest()
    assert payload.decls > 0
    assert payload.statements > 0
    assert payload.files > 0


def test_bootstrap_nao_muda_o_default_de_512_mib() -> None:
    assert DEFAULT_HEAP_BYTES == 512 * 1024 * 1024
    assert BOOTSTRAP_HEAP_BYTES > DEFAULT_HEAP_BYTES


def test_cli_recusa_heap_fora_do_orcamento() -> None:
    from tools.c_bootstrap import main

    with pytest.raises(SystemExit) as error:
        main(["--heap-mib", "1"])

    assert error.value.code == 2


def test_chave_do_stage1_e_por_conteudo() -> None:
    payload = CanonicalPayload(
        text="",
        digest="a" * 64,
        decls=1,
        statements=1,
        files=1,
        sources_digest="b" * 64,
    )
    base = stage1_cache_key(
        c0_digest="c" * 64,
        payload=payload,
        heap_bytes=BOOTSTRAP_HEAP_BYTES,
        regex=False,
    )

    assert len(base) == 32
    assert base != stage1_cache_key(
        c0_digest="d" * 64,
        payload=payload,
        heap_bytes=BOOTSTRAP_HEAP_BYTES,
        regex=False,
    )
    assert base != stage1_cache_key(
        c0_digest="c" * 64,
        payload=payload,
        heap_bytes=DEFAULT_HEAP_BYTES,
        regex=False,
    )
    assert base != stage1_cache_key(
        c0_digest="c" * 64,
        payload=CanonicalPayload(
            text="",
            digest="e" * 64,
            decls=1,
            statements=1,
            files=1,
            sources_digest="b" * 64,
        ),
        heap_bytes=BOOTSTRAP_HEAP_BYTES,
        regex=False,
    )


def test_stage0_e_stage1_tem_caminhos_distintos(bootstrap_result: object) -> None:
    from tools.c_bootstrap import BootstrapResult

    assert isinstance(bootstrap_result, BootstrapResult)
    assert bootstrap_result.stage0 != bootstrap_result.stage1
    assert bootstrap_result.stage0.is_file()
    assert bootstrap_result.stage1.is_file()
