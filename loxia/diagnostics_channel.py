# SPDX-License-Identifier: MIT OR Apache-2.0
"""Canal privado de diagnósticos do motor para o CLI (ADR-0169).

O motor (runtime C, avaliador THIR) escreve **um objeto JSON por linha** num
arquivo temporário; o CLI lê, valida e converte cada registro para o formato do
envelope v2. O formato é privado e não versionado: a chave do cache rebuilda o
motor quando o runtime/avaliador muda, então CLI e motor não ficam em versões
diferentes. O contrato público é só o envelope (`schema/diagnostics-v2.json`).
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Mapping
from pathlib import Path

from loxia_core.diagnostics.diagnostic import Phase, Severity
from loxia_core.diagnostics.source import display_path

RECORD_KINDS = frozenset({"diagnostic", "exit", "start"})
_PHASES = frozenset(phase.value for phase in Phase)
_SEVERITIES = frozenset(severity.value for severity in Severity)
_CODE = re.compile(r"^[A-Z][0-9]{4}$")


class RecordError(ValueError):
    """Registro inválido: o envelope recebe um `E4002` interno, nunca silêncio."""


def _text(record: Mapping[str, object], key: str) -> str:
    value = record.get(key)
    if not isinstance(value, str) or not value:
        raise RecordError(f"missing or invalid '{key}'.")
    return value


def _message(record: Mapping[str, object]) -> str:
    """A mensagem pode ser vazia (`main -> Err("")`); o schema aceita `""`."""
    value = record.get("message")
    if not isinstance(value, str):
        raise RecordError("missing or invalid 'message'.")
    return value


def _positive_int(record: Mapping[str, object], key: str) -> int:
    value = record.get(key)
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise RecordError(f"A positive '{key}' is required.")
    return value


def _non_negative_int(record: Mapping[str, object], key: str) -> int:
    value = record.get(key, 0)
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise RecordError(f"invalid '{key}'.")
    return value


def _span(record: Mapping[str, object]) -> dict[str, object] | None:
    file = record.get("file")
    line = record.get("line")
    if file is None and line is None:
        return None
    if not isinstance(file, str) or not file:
        raise RecordError("missing or invalid 'file'.")
    start: dict[str, int] = {"line": _positive_int(record, "line")}
    column = record.get("column")
    if column is not None:
        start["column"] = _positive_int(record, "column")
    # O motor já escreve o caminho de exibição; um caminho absoluto de um motor
    # com bug não pode furar o I3 (ADR-0169).
    display = display_path(file) if os.path.isabs(file) else file
    return {"file": display, "start": start}


def _frame(raw: object) -> dict[str, object]:
    if not isinstance(raw, dict):
        raise RecordError("invalid trace frame.")
    file = _text(raw, "file")
    display = display_path(file) if os.path.isabs(file) else file
    return {
        "name": _text(raw, "name"),
        "file": display,
        "line": _positive_int(raw, "line"),
        "column": _positive_int(raw, "column"),
    }


def _trace(record: Mapping[str, object]) -> dict[str, object] | None:
    raw = record.get("trace")
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise RecordError("invalid 'trace'.")
    return {
        "frames": [_frame(frame) for frame in raw],
        "omitted": _non_negative_int(record, "omitted"),
        "head": _non_negative_int(record, "head"),
    }


def _diagnostic(
    *,
    code: str,
    phase: str,
    severity: str,
    message: str,
    span: dict[str, object] | None,
    trace: dict[str, object] | None,
    help: str | None = None,
) -> dict[str, object]:
    return {
        "code": code,
        "phase": phase,
        "severity": severity,
        "message": message,
        "span": span,
        "labels": [],
        "notes": [],
        "help": help,
        "trace": trace,
        "fixes": [],
    }


def record_to_diagnostic(record: Mapping[str, object]) -> dict[str, object]:
    """Converte um registro privado no formato do envelope v2."""
    kind = record.get("kind")
    if kind not in RECORD_KINDS:
        raise RecordError("unknown record kind.")
    code = _text(record, "code")
    if _CODE.match(code) is None:
        raise RecordError("invalid 'code'.")
    message = _message(record)
    help_value = record.get("help")
    if help_value is not None and not isinstance(help_value, str):
        raise RecordError("invalid 'help'.")
    if kind == "exit":
        return _diagnostic(
            code=code,
            phase=Phase.RUNTIME.value,
            severity=Severity.ERROR.value,
            message=message,
            span=None,
            trace=None,
        )
    phase = _text(record, "phase")
    if phase not in _PHASES:
        raise RecordError("invalid 'phase'.")
    severity = _text(record, "severity")
    if severity not in _SEVERITIES:
        raise RecordError("invalid 'severity'.")
    return _diagnostic(
        code=code,
        phase=phase,
        severity=severity,
        message=message,
        span=_span(record),
        trace=_trace(record),
        help=help_value,
    )


def internal_diagnostic(message: str) -> dict[str, object]:
    """Diagnóstico `E4002` para uma falha do próprio canal (sem caminho/temporário)."""
    return _diagnostic(
        code="E4002",
        phase=Phase.BACKEND.value,
        severity=Severity.ERROR.value,
        message=message,
        span=None,
        trace=None,
    )


def read_diagnostics(path: Path) -> list[dict[str, object]]:
    """Lê e valida os registros do motor; ausência de arquivo é lista vazia."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError) as error:
        reason = getattr(error, "strerror", None) or "invalid UTF-8"
        raise RecordError(f"cannot read diagnostics ({reason}).") from None
    lines = text.splitlines()
    # Um kill pode cortar a última escrita no meio; um registro completo sem \n fica.
    if text and not text.endswith("\n") and lines:
        try:
            json.loads(lines[-1])
        except json.JSONDecodeError:
            lines = lines[:-1]
    diagnostics: list[dict[str, object]] = []
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            raise RecordError(f"line {number}: invalid JSON.") from None
        if not isinstance(record, dict):
            raise RecordError(f"line {number}: record is not an object.")
        if record.get("kind") == "start":
            continue
        diagnostics.append(record_to_diagnostic(record))
    return diagnostics


class DiagnosticsSink:
    """Arquivo temporário `0600` que o motor preenche e o CLI lê depois do processo.

    `env()` é o contrato do binário nativo (o argv é do programa); `argv()` é o do
    avaliador THIR (prefixo privado antes do payload). O CLI sempre apaga o arquivo.
    """

    def __init__(self) -> None:
        handle, name = tempfile.mkstemp(prefix="lox-diag-", suffix=".jsonl")
        os.close(handle)
        os.chmod(name, 0o600)
        self._path = Path(name)

    @property
    def path(self) -> Path:
        return self._path

    def env(self) -> dict[str, str]:
        return {
            "LOX_DIAGNOSTICS": "json",
            "LOX_DIAGNOSTICS_FILE": str(self._path),
        }

    def argv(self) -> tuple[str, ...]:
        return (
            "--diagnostics",
            "json",
            "--diagnostics-file",
            str(self._path),
        )

    def diagnostics(self) -> list[dict[str, object]]:
        return read_diagnostics(self._path)

    def close(self) -> None:
        self._path.unlink(missing_ok=True)

    def __enter__(self) -> DiagnosticsSink:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
