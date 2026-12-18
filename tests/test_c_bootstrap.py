# SPDX-License-Identifier: MIT OR Apache-2.0
"""S8b: bootstrap stage0 → stage1 → stage2 e equivalência do corpus (marcador `c_bootstrap`).

O gate é caro (constrói o compilador em Loxia, roda o self-compile, valida C0, linka
stage1/stage2, compara os três estágios no corpus congelado e compila/roda os binários
dos estágios contra o tree); por isso fica fora de `make check`/`make test`, num alvo
próprio e serial. A sessão compartilha um único resultado; os testes são asserções sobre
ele, sobre o bloco de recusa/erro e sobre a identidade de cache.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from collections.abc import Sequence
from pathlib import Path

import pytest

from loxia_core.execution.limits import DEFAULT_HEAP_BYTES
from tests.c_backend_harness import MANIFEST
from tests.c_bootstrap_harness import (
    BootstrapBundle,
    verify,
    verify_equivalence,
)
from tests.corpus_manifest import COMPILE_ERRORS, NEGATIVE
from tests.thir_support import missing_toolchain
from tools.c_bootstrap import (
    BOOTSTRAP_HEAP_BYTES,
    CACHE_KIND,
    CACHE_VERSION,
    DECLARED_REFUSALS,
    DISPLAY_ENTRY,
    ROOT,
    BootstrapError,
    BootstrapResult,
    CanonicalPayload,
    EquivalenceResult,
    RunEvidence,
    _print_summary,
    _protocol_block,
    _stage_entries_are_distinct,
    main,
    run_measured,
    stage0_cache_flags,
    stage1_cache_key,
    stage2_cache_key,
)

pytestmark = [pytest.mark.c_bootstrap, pytest.mark.timeout(900)]

S8A_PAYLOAD_DIGEST = "2f484ba0c3112e2c60dad36203f4da691895290030c3ba5e2616d6f5e228eb68"
S8A_PAYLOAD_STATS = (3896, 518, 33)
S8B_EQUIVALENCE_COUNTS = (475, 331, 144, 324, 7, 648, 10, 0)
S8B_EQUIVALENCE_DIGEST = "08ca5737e1694f7726a72b22a44e7620b0c79bd02213c5826b6f31f20bbbf826"
S8B_CORPUS_HASH = "6e68b298c69ac7c7d76cff7869c36b054964203a517cef20d017846f418c92aa"


@pytest.fixture(scope="session")
def toolchain() -> None:
    missing = missing_toolchain()
    if missing is None:
        return
    if os.environ.get("LOX_REQUIRE_LLVM") == "1":
        pytest.fail(missing, pytrace=False)
    pytest.skip(missing)


@pytest.fixture(scope="session")
def bootstrap_bundle(tmp_path_factory: pytest.TempPathFactory, toolchain: None) -> BootstrapBundle:
    from tests.c_bootstrap_harness import run_bootstrap

    return run_bootstrap(tmp_path_factory.mktemp("c-bootstrap"))


@pytest.fixture(scope="session")
def bootstrap_result(bootstrap_bundle: BootstrapBundle) -> BootstrapResult:
    return bootstrap_bundle.result


@pytest.fixture(scope="session")
def equivalence_result(bootstrap_bundle: BootstrapBundle) -> EquivalenceResult:
    return bootstrap_bundle.equivalence


def test_stage0_c0_stage1_stage2_sao_reproduziveis(bootstrap_bundle: BootstrapBundle) -> None:
    assert verify(bootstrap_bundle.result) == ()
    assert verify_equivalence(bootstrap_bundle.equivalence) == ()


def test_payload_canonico_tem_path_relativo_e_digest(bootstrap_result: BootstrapResult) -> None:
    payload = bootstrap_result.payload
    document = json.loads(payload.text)
    assert document["source_path"] == DISPLAY_ENTRY
    assert ROOT.as_posix() not in payload.text
    assert payload.digest == hashlib.sha256(payload.text.encode("utf-8")).hexdigest()
    assert payload.digest == S8A_PAYLOAD_DIGEST
    assert (payload.decls, payload.statements, payload.files) == S8A_PAYLOAD_STATS


def test_equivalencia_do_corpus_tem_contagens_e_digest_fixados(
    equivalence_result: EquivalenceResult,
) -> None:
    result = equivalence_result
    assert (
        result.total,
        result.payloads,
        result.front_end,
        result.emitted,
        result.refusals,
        result.binaries,
        result.error_block,
        result.divergences,
    ) == S8B_EQUIVALENCE_COUNTS
    assert result.corpus_hash == S8B_CORPUS_HASH
    assert result.digest == S8B_EQUIVALENCE_DIGEST


def test_equivalencia_emite_o_manifesto_e_as_recusas_declaradas(
    equivalence_result: EquivalenceResult,
) -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))["cases"]
    emitted = {
        item.case: item.c_digest for item in equivalence_result.outcomes if item.status == "emitted"
    }
    refusals = {item.case: item for item in equivalence_result.outcomes if item.status == "refusal"}
    front_end = {item.case for item in equivalence_result.outcomes if item.status == "front_end"}
    assert emitted == manifest
    assert set(refusals) == set(DECLARED_REFUSALS)
    assert all(item.exit_code == 65 for item in refusals.values())
    assert all("error[E4001]" in item.stderr for item in refusals.values())
    assert all("Traceback" not in item.stderr for item in refusals.values())
    assert front_end <= COMPILE_ERRORS | NEGATIVE
    assert len(front_end) == equivalence_result.front_end


def test_bloco_de_protocolo_cobre_e4001_e_e4002(
    equivalence_result: EquivalenceResult,
) -> None:
    protocol = {item.name: item for item in equivalence_result.protocol}
    assert len(protocol) == equivalence_result.error_block == 10
    for item in protocol.values():
        assert item.exit_code == 65
        assert item.stdout == ""
        assert item.c_digest is None
        assert "Traceback" not in item.stderr
    assert "undeclared_slot" in protocol
    assert "untyped_node" in protocol
    assert "error[E4001]" in protocol["untyped_node"].stderr
    assert "error[E4001]" in protocol["untyped_node_short"].stderr
    assert "error[E4002]" in protocol["undeclared_slot"].stderr
    assert "error[E4002]" in protocol["truncated"].stderr
    assert protocol["undeclared_slot_short"].arguments == ("--diagnostics", "short")


def test_bloco_de_protocolo_executa_as_variantes_short(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[list[str]] = []

    def fake_run_measured(command: Sequence[str], **kwargs: object) -> RunEvidence:
        argv = [str(item) for item in command]
        seen.append(argv)
        payload = argv[-1]
        code = "E4001" if "untyped" in payload else "E4002"
        return RunEvidence(65, "", f"error[{code}]: refused.\n", None, 0.0)

    monkeypatch.setattr("tools.c_bootstrap.run_measured", fake_run_measured)
    stages = (
        ("stage0", tmp_path / "s0"),
        ("stage1", tmp_path / "s1"),
        ("stage2", tmp_path / "s2"),
    )
    protocol = _protocol_block(stages, tmp_path / "protocol", measure=False)
    assert len(protocol) == 10
    short_calls = [argv for argv in seen if "--diagnostics" in argv]
    assert len(short_calls) == 6  # two short payloads x three stages
    assert all("short" in argv for argv in short_calls)
    assert all(argv.index("--diagnostics") < argv.index("--out") for argv in short_calls)


def test_isolamento_de_stage_no_fallback(tmp_path: Path) -> None:
    assert not _stage_entries_are_distinct(tmp_path / "stage1", tmp_path / "stage1", tmp_path)
    assert not _stage_entries_are_distinct(
        tmp_path / "key" / "stage1", tmp_path / "key" / "stage2", tmp_path
    )
    assert _stage_entries_are_distinct(tmp_path / "stage1", tmp_path / "stage2", None)
    assert _stage_entries_are_distinct(tmp_path / "stage1", tmp_path / "stage2", tmp_path / "cache")
    assert _stage_entries_are_distinct(
        tmp_path / "key1" / "stage1", tmp_path / "key2" / "stage2", tmp_path
    )


def test_stage2_deriva_do_c1_e_tem_cache_proprio(bootstrap_result: BootstrapResult) -> None:
    result = bootstrap_result
    assert result.c1_digest == result.c0_digest
    assert result.stage2_emission_digest == result.c0_digest
    assert result.stage2.is_file()
    assert result.stage2 != result.stage1
    assert [name for name, _ in result.checks] == [
        "stage1",
        "stage1-repeat",
        "stage2",
        "stage2-repeat",
        "O0",
        "ubsan",
    ]
    assert {name for name, _ in result.evidence} >= {"stage0", "stage1", "stage2"}


def test_determinismo_de_emissao_entre_cwd_e_payload(
    bootstrap_result: BootstrapResult, tmp_path: Path
) -> None:
    """stage1/stage2 emitem o mesmo C do C0 com outro payload e outro cwd (I3)."""
    payload_a = tmp_path / "a" / "compiler.thir.json"
    payload_b = tmp_path / "b" / "renamed.thir.json"
    payload_a.parent.mkdir(parents=True)
    payload_b.parent.mkdir(parents=True)
    payload_a.write_text(bootstrap_result.payload.text, encoding="utf-8")
    payload_b.write_text(bootstrap_result.payload.text, encoding="utf-8")
    c0_bytes = bootstrap_result.c0.read_bytes()
    for stage in (bootstrap_result.stage1, bootstrap_result.stage2):
        for payload_path, cwd in (
            (payload_a, ROOT),
            (payload_b, tmp_path),
        ):
            output = tmp_path / f"{stage.name}-{payload_path.parent.name}.c"
            result = run_measured(
                [str(stage), "--out", str(output), str(payload_path)],
                cwd=cwd,
                timeout=180,
            )
            assert result.returncode == 0, result.stderr
            assert result.stdout == ""
            assert result.stderr == ""
            assert output.read_bytes() == c0_bytes
            text = output.read_text(encoding="utf-8")
            assert str(ROOT) not in text
            assert str(tmp_path) not in text
            assert f"stage={stage.name}" not in text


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
    bootstrap_result: BootstrapResult,
    equivalence_result: EquivalenceResult,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _print_summary(bootstrap_result, equivalence_result, measure=False)
    output = capsys.readouterr().out
    assert "payload sha256=" in output
    assert "C0 sha256=" in output
    assert "stage1 emission sha256=" in output
    assert "stage2 emission sha256=" in output
    assert "equivalence cases=475" in output
    assert f"digest={S8B_EQUIVALENCE_DIGEST}" in output
    assert "peak_rss" not in output
    assert "elapsed" not in output
    assert "evidence" not in output


def test_resumo_com_measure_tem_evidencia_volatil(
    bootstrap_result: BootstrapResult,
    equivalence_result: EquivalenceResult,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _print_summary(bootstrap_result, equivalence_result, measure=True)
    output = capsys.readouterr().out
    assert "evidence stage0 " in output
    assert "evidence stage1 " in output
    assert "evidence stage2 " in output
    assert "peak_rss_kb=" in output
    assert "elapsed_seconds=" in output
    assert "equivalence_evidence " in output


def test_compiler_do_produto_mantem_default() -> None:
    from loxia import c_backend

    compiler = c_backend.Compiler()
    assert compiler._max_heap is None
    assert compiler._cache_kind == c_backend.CACHE_KIND
    assert compiler._cache_flags == ()


def _payload() -> CanonicalPayload:
    return CanonicalPayload(
        text="",
        digest="a" * 64,
        decls=1,
        statements=1,
        files=1,
        sources_digest="b" * 64,
    )


def test_chaves_de_stage1_e_stage2_sao_por_conteudo_e_isoladas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("tools.c_bootstrap.runtime_digest", lambda: "runtime-a")
    monkeypatch.setattr("loxia.native_cache.toolchain_stamp", lambda: "toolchain-a")
    monkeypatch.setattr("tools.c_bootstrap._harness_identity", lambda: {"source": "harness-a"})
    monkeypatch.setattr("loxia_core.backend.driver.runtime_flags", lambda heap_bytes: ("flag-a",))
    payload = _payload()
    source = "c" * 64
    stage1 = stage1_cache_key(
        c0_digest=source,
        payload=payload,
        heap_bytes=BOOTSTRAP_HEAP_BYTES,
        regex=False,
    )
    stage2 = stage2_cache_key(
        c1_digest=source,
        payload=payload,
        heap_bytes=BOOTSTRAP_HEAP_BYTES,
        regex=False,
    )

    assert len(stage1) == len(stage2) == 32
    # The same C digest and payload cannot alias stage1 and stage2.
    assert stage1 != stage2

    def stage2_with(**overrides: object) -> str:
        values: dict[str, object] = {
            "c1_digest": source,
            "payload": payload,
            "heap_bytes": BOOTSTRAP_HEAP_BYTES,
            "regex": False,
        }
        values.update(overrides)
        return stage2_cache_key(**values)  # type: ignore[arg-type]

    assert stage2 != stage2_with(c1_digest="d" * 64)
    assert stage2 != stage2_with(
        payload=CanonicalPayload(
            text="",
            digest="e" * 64,
            decls=1,
            statements=1,
            files=1,
            sources_digest="b" * 64,
        )
    )
    assert stage2 != stage2_with(
        payload=CanonicalPayload(
            text="",
            digest="a" * 64,
            decls=1,
            statements=1,
            files=1,
            sources_digest="f" * 64,
        )
    )
    assert stage2 != stage2_with(regex=True)
    assert stage2 != stage2_with(heap_bytes=DEFAULT_HEAP_BYTES)
    monkeypatch.setattr("tools.c_bootstrap.runtime_digest", lambda: "runtime-b")
    runtime_changed = stage2_with()
    assert runtime_changed != stage2
    monkeypatch.setattr("loxia.native_cache.toolchain_stamp", lambda: "toolchain-b")
    toolchain_changed = stage2_with()
    assert toolchain_changed != runtime_changed
    monkeypatch.setattr("tools.c_bootstrap._harness_identity", lambda: {"source": "harness-b"})
    harness_changed = stage2_with()
    assert harness_changed != toolchain_changed
    monkeypatch.setattr("loxia_core.backend.driver.runtime_flags", lambda heap_bytes: ("flag-b",))
    assert stage2_with() != harness_changed
    monkeypatch.setattr("tools.c_bootstrap.CACHE_VERSION", CACHE_VERSION + 1)
    assert stage2_with() != harness_changed
    monkeypatch.setattr("tools.c_bootstrap._regex_digest", lambda: "regex-a")
    regex_a = stage2_with(regex=True)
    monkeypatch.setattr("tools.c_bootstrap._regex_digest", lambda: "regex-b")
    assert stage2_with(regex=True) != regex_a


def test_chave_do_stage0_e_por_conteudo() -> None:
    from loxia import c_backend

    payload = _payload()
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


def test_stage0_stage1_stage2_tem_caminhos_distintos(
    bootstrap_result: BootstrapResult,
) -> None:
    result = bootstrap_result
    assert result.stage0 != result.stage1
    assert result.stage1 != result.stage2
    assert result.stage0.is_file()
    assert result.stage1.is_file()
    assert result.stage2.is_file()
