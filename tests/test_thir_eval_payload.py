# SPDX-License-Identifier: MIT OR Apache-2.0
"""Robustez do payload do THIR eval (ADR-0159 §8, F3/#284).

Suíte separada do contador do I1: um payload corrompido, legado ou com tipo errado
tem que morrer no contrato (`E4001`/`E4002`, exit 65), nunca em crash, traceback ou
`R1008`. O avaliador é executado direto (sem o CLI), porque o objeto do teste é o
leitor do payload, não a rota do `run`.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from loxia import thir_eval
from tests.thir_support import missing_toolchain

_MISSING_TOOLCHAIN = missing_toolchain()

pytestmark = [
    pytest.mark.backend,
    pytest.mark.skipif(_MISSING_TOOLCHAIN is not None, reason=_MISSING_TOOLCHAIN or ""),
]


@pytest.fixture(scope="module")
def evaluator_binary() -> Path:
    binary = thir_eval.Evaluator().ensure()
    if binary is None:
        pytest.skip("THIR evaluator build failed")
    return Path(binary)


def _run(binary: Path, path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(binary), str(path)],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )


@pytest.mark.parametrize(
    ("payload", "code", "expected"),
    [
        ("{}", "E4002", "has no 'k'"),
        ('{"k":"TModule"}', "E4002", "has no schema_version"),
        ('{"k":"TModule","schema_version":1}', "E4002", "has no statement list"),
        (
            '{"k":"TModule","schema_version":2,"statements":[]}',
            "E4002",
            "unsupported THIR schema_version 2",
        ),
        (
            '{"k":"TModule","schema_version":1,"statements":[],"decls":[],"entry":7}',
            "E4002",
            "entry does not name a function",
        ),
        ('{"k":', "E4002", "invalid THIR payload"),
        ('{"k":1}', "E4002", "does not describe a TModule"),
        (
            '{"k":"TModule","schema_version":1,"statements":"x","decls":[],"entry":null}',
            "E4002",
            "has no statement list",
        ),
        (
            '{"k":"TModule","schema_version":1,"statements":[{"k":"TNoSuchNode"}],'
            '"decls":[],"entry":null}',
            "E4001",
            "TNoSuchNode",
        ),
    ],
)
def test_payload_invalido_e_erro_de_contrato(
    evaluator_binary: Path,
    tmp_path: Path,
    payload: str,
    code: str,
    expected: str,
) -> None:
    path = tmp_path / "payload.json"
    path.write_text(payload, encoding="utf-8")

    done = _run(evaluator_binary, path)

    assert done.returncode == 65, done.stderr
    assert f"error[{code}]" in done.stderr, done.stderr
    assert expected in done.stderr, done.stderr
    assert "R1008" not in done.stderr
    assert "Traceback" not in done.stderr
    assert str(path) not in done.stderr


def test_payload_minimo_valido_executa(evaluator_binary: Path, tmp_path: Path) -> None:
    path = tmp_path / "payload.json"
    path.write_text(
        '{"k":"TModule","schema_version":1,"statements":[],"decls":[],"entry":null,'
        '"source_path":"mini.lx"}',
        encoding="utf-8",
    )

    done = _run(evaluator_binary, path)

    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
