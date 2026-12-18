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
import sys
import time

import pytest

from loxia_core.execution.limits import DEFAULT_HEAP_BYTES
from tests.c_bootstrap_harness import verify
from tests.thir_support import missing_toolchain
from tools.c_bootstrap import (
    BOOTSTRAP_HEAP_BYTES,
    CACHE_KIND,
    CACHE_VERSION,
    DISPLAY_ENTRY,
    ROOT,
    BootstrapError,
    BootstrapResult,
    CanonicalPayload,
    _print_summary,
    main,
    run_measured,
    stage0_cache_flags,
    stage1_cache_key,
)

pytestmark = pytest.mark.c_bootstrap

S8A_PAYLOAD_DIGEST = "2f484ba0c3112e2c60dad36203f4da691895290030c3ba5e2616d6f5e228eb68"
S8A_PAYLOAD_STATS = (3896, 518, 33)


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
    assert isinstance(bootstrap_result, BootstrapResult)
    assert verify(bootstrap_result) == ()


def test_payload_canonico_tem_path_relativo_e_digest(bootstrap_result: object) -> None:
    assert isinstance(bootstrap_result, BootstrapResult)
    payload = bootstrap_result.payload
    document = json.loads(payload.text)
    assert document["source_path"] == DISPLAY_ENTRY
    assert ROOT.as_posix() not in payload.text
    assert payload.digest == hashlib.sha256(payload.text.encode("utf-8")).hexdigest()
    assert payload.digest == S8A_PAYLOAD_DIGEST
    assert (payload.decls, payload.statements, payload.files) == S8A_PAYLOAD_STATS


def test_bootstrap_nao_muda_o_default_de_512_mib() -> None:
    assert DEFAULT_HEAP_BYTES == 512 * 1024 * 1024
    assert BOOTSTRAP_HEAP_BYTES > DEFAULT_HEAP_BYTES


def test_cli_recusa_heap_fora_do_orcamento() -> None:
    with pytest.raises(SystemExit) as error:
        main(["--heap-mib", "1"])

    assert error.value.code == 2


def test_run_measured_respeita_timeout() -> None:
    for measure in (False, True):
        started = time.monotonic()
        with pytest.raises(BootstrapError, match="timed out"):
            run_measured(
                [sys.executable, "-c", "import time; time.sleep(5)"],
                measure=measure,
                timeout=0.2,
            )
        assert time.monotonic() - started < 4


def test_resumo_do_tool_e_deterministico(
    bootstrap_result: object, capsys: pytest.CaptureFixture[str]
) -> None:
    assert isinstance(bootstrap_result, BootstrapResult)
    _print_summary(bootstrap_result, measure=False)
    output = capsys.readouterr().out
    assert "payload sha256=" in output
    assert "C0 sha256=" in output
    assert "stage1 emission sha256=" in output
    assert "peak_rss" not in output
    assert "elapsed" not in output
    assert "evidence" not in output


def test_compiler_do_produto_mantem_default() -> None:
    from loxia import c_backend

    compiler = c_backend.Compiler()
    assert compiler._max_heap is None
    assert compiler._cache_kind == c_backend.CACHE_KIND
    assert compiler._cache_flags == ()


def test_chave_do_stage1_e_por_conteudo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("tools.c_bootstrap.runtime_digest", lambda: "runtime-a")
    monkeypatch.setattr("loxia.native_cache.toolchain_stamp", lambda: "toolchain-a")
    monkeypatch.setattr("tools.c_bootstrap._harness_identity", lambda: {"source": "harness-a"})
    monkeypatch.setattr("loxia_core.backend.driver.runtime_flags", lambda heap_bytes: ("flag-a",))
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
        c0_digest="c" * 64,
        payload=CanonicalPayload(
            text="",
            digest="a" * 64,
            decls=1,
            statements=1,
            files=1,
            sources_digest="f" * 64,
        ),
        heap_bytes=BOOTSTRAP_HEAP_BYTES,
        regex=False,
    )
    assert base != stage1_cache_key(
        c0_digest="c" * 64,
        payload=payload,
        heap_bytes=BOOTSTRAP_HEAP_BYTES,
        regex=True,
    )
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
    monkeypatch.setattr("tools.c_bootstrap.runtime_digest", lambda: "runtime-b")
    runtime_changed = stage1_cache_key(
        c0_digest="c" * 64,
        payload=payload,
        heap_bytes=BOOTSTRAP_HEAP_BYTES,
        regex=False,
    )
    assert runtime_changed != base
    monkeypatch.setattr("loxia.native_cache.toolchain_stamp", lambda: "toolchain-b")
    assert runtime_changed != stage1_cache_key(
        c0_digest="c" * 64,
        payload=payload,
        heap_bytes=BOOTSTRAP_HEAP_BYTES,
        regex=False,
    )
    monkeypatch.setattr("tools.c_bootstrap._harness_identity", lambda: {"source": "harness-b"})
    harness_changed = stage1_cache_key(
        c0_digest="c" * 64,
        payload=payload,
        heap_bytes=BOOTSTRAP_HEAP_BYTES,
        regex=False,
    )
    assert harness_changed != runtime_changed
    monkeypatch.setattr("tools.c_bootstrap.CACHE_VERSION", CACHE_VERSION + 1)
    assert harness_changed != stage1_cache_key(
        c0_digest="c" * 64,
        payload=payload,
        heap_bytes=BOOTSTRAP_HEAP_BYTES,
        regex=False,
    )


def test_chave_do_stage0_e_por_conteudo() -> None:
    from loxia import c_backend

    payload = CanonicalPayload(
        text="",
        digest="a" * 64,
        decls=1,
        statements=1,
        files=1,
        sources_digest="b" * 64,
    )
    flags = stage0_cache_flags(
        payload=payload,
        heap_bytes=BOOTSTRAP_HEAP_BYTES,
        runtime="runtime-a",
    )

    assert CACHE_KIND == "c-bootstrap"
    assert CACHE_KIND != c_backend.CACHE_KIND
    assert "stage=stage0" in flags
    assert f"cache-version={CACHE_VERSION}" in flags
    assert f"thir={payload.digest}" in flags
    assert f"sources={payload.sources_digest}" in flags
    assert "runtime=runtime-a" in flags
    assert f"heap={BOOTSTRAP_HEAP_BYTES}" in flags
    assert flags != stage0_cache_flags(
        payload=payload,
        heap_bytes=DEFAULT_HEAP_BYTES,
        runtime="runtime-a",
    )
    assert flags != stage0_cache_flags(
        payload=payload,
        heap_bytes=BOOTSTRAP_HEAP_BYTES,
        runtime="runtime-b",
    )


def test_stage0_e_stage1_tem_caminhos_distintos(bootstrap_result: object) -> None:
    assert isinstance(bootstrap_result, BootstrapResult)
    assert bootstrap_result.stage0 != bootstrap_result.stage1
    assert bootstrap_result.stage0.parent != bootstrap_result.stage1.parent
    assert bootstrap_result.stage0.is_file()
    assert bootstrap_result.stage1.is_file()
