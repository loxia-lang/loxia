# SPDX-License-Identifier: MIT OR Apache-2.0
from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import cast

import jsonschema  # type: ignore[import-untyped]
import pytest

from loxia.diagnostics_channel import (
    DiagnosticsSink,
    RecordError,
    internal_diagnostic,
    read_diagnostics,
    record_to_diagnostic,
)
from loxia_core.diagnostics.render import build_envelope

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = json.loads((ROOT / "schema" / "diagnostics-v2.json").read_text(encoding="utf-8"))


def _record(**overrides: object) -> dict[str, object]:
    record: dict[str, object] = {
        "kind": "diagnostic",
        "code": "R1002",
        "phase": "runtime",
        "severity": "error",
        "message": "Division by zero not allowed",
        "file": "demo.lx",
        "line": 1,
        "column": 8,
        "trace": [{"name": "main", "file": "demo.lx", "line": 1, "column": 1}],
        "omitted": 0,
        "head": 5,
    }
    record.update(overrides)
    return record


def test_record_to_diagnostic_maps_start_only_span_and_trace() -> None:
    diagnostic = record_to_diagnostic(_record())

    assert diagnostic == {
        "code": "R1002",
        "phase": "runtime",
        "severity": "error",
        "message": "Division by zero not allowed",
        "span": {"file": "demo.lx", "start": {"line": 1, "column": 8}},
        "labels": [],
        "notes": [],
        "help": None,
        "trace": {
            "frames": [{"name": "main", "file": "demo.lx", "line": 1, "column": 1}],
            "omitted": 0,
            "head": 5,
        },
        "fixes": [],
    }


def test_record_to_diagnostic_keeps_help_and_hides_an_absolute_file() -> None:
    diagnostic = record_to_diagnostic(
        _record(
            file=str(ROOT / "examples" / "demo.lx"),
            help="run with --engine=tree.",
            trace=[
                {
                    "name": "main",
                    "file": str(ROOT / "examples" / "demo.lx"),
                    "line": 1,
                    "column": 1,
                }
            ],
        )
    )

    assert diagnostic["help"] == "run with --engine=tree."
    span = cast(dict[str, object], diagnostic["span"])
    assert not Path(cast(str, span["file"])).is_absolute()
    trace = cast(dict[str, object], diagnostic["trace"])
    frames = cast(list[dict[str, object]], trace["frames"])
    assert not Path(cast(str, frames[0]["file"])).is_absolute()


def test_record_to_diagnostic_accepts_an_empty_message() -> None:
    diagnostic = record_to_diagnostic(_record(message=""))

    assert diagnostic["message"] == ""


def test_record_to_diagnostic_accepts_exit_records_without_a_span() -> None:
    diagnostic = record_to_diagnostic({"kind": "exit", "code": "R1016", "message": "boom"})

    assert diagnostic["span"] is None
    assert diagnostic["trace"] is None
    assert diagnostic["phase"] == "runtime"


@pytest.mark.parametrize(
    "record",
    [
        {"kind": "other", "code": "R1002", "message": "x"},
        {"kind": "diagnostic", "message": "x"},
        _record(code="r1002"),
        _record(code=""),
        _record(file=""),
        _record(phase="nope"),
        _record(severity="nope"),
        _record(line=0),
        _record(line=True),
        _record(column=0),
        _record(column=False),
        _record(trace=[{"name": "main"}]),
        _record(omitted=-1),
        _record(help=1),
    ],
)
def test_record_to_diagnostic_rejects_invalid_records(record: dict[str, object]) -> None:
    with pytest.raises(RecordError):
        record_to_diagnostic(record)


def test_read_diagnostics_skips_blank_lines(tmp_path: Path) -> None:
    path = tmp_path / "diag.jsonl"
    path.write_text(
        "\n".join(
            (
                json.dumps(_record()),
                "",
                json.dumps({"kind": "exit", "code": "R1016", "message": "x"}),
            )
        )
        + "\n",
        encoding="utf-8",
    )

    diagnostics = read_diagnostics(path)

    assert [item["code"] for item in diagnostics] == ["R1002", "R1016"]


def test_read_diagnostics_reports_invalid_json_without_the_path(tmp_path: Path) -> None:
    path = tmp_path / "diag.jsonl"
    path.write_text("{not json\n", encoding="utf-8")

    with pytest.raises(RecordError) as error:
        read_diagnostics(path)

    assert str(path) not in str(error.value)
    assert "line 1" in str(error.value)


def test_read_diagnostics_reports_invalid_utf8_without_the_path(tmp_path: Path) -> None:
    path = tmp_path / "diag.jsonl"
    path.write_bytes(b'{"kind":"exit","code":"R1016","message":"caf\xe9"}')

    with pytest.raises(RecordError) as error:
        read_diagnostics(path)

    assert str(path) not in str(error.value)
    assert "UTF-8" in str(error.value)


def test_read_diagnostics_skips_the_start_marker(tmp_path: Path) -> None:
    path = tmp_path / "diag.jsonl"
    path.write_text('{"kind":"start"}\n' + json.dumps(_record()) + "\n", encoding="utf-8")

    assert [item["code"] for item in read_diagnostics(path)] == ["R1002"]


def test_read_diagnostics_missing_file_is_empty(tmp_path: Path) -> None:
    assert read_diagnostics(tmp_path / "absent.jsonl") == []


def test_read_diagnostics_drops_a_truncated_last_line(tmp_path: Path) -> None:
    path = tmp_path / "diag.jsonl"
    path.write_text(json.dumps(_record()) + "\n" + '{"kind":"diagnostic",', encoding="utf-8")

    assert [item["code"] for item in read_diagnostics(path)] == ["R1002"]


def test_read_diagnostics_only_a_truncated_line_is_empty(tmp_path: Path) -> None:
    path = tmp_path / "diag.jsonl"
    path.write_text('{"kind":"diagnostic",', encoding="utf-8")

    assert read_diagnostics(path) == []


def test_internal_diagnostic_is_e4002() -> None:
    diagnostic = internal_diagnostic("invalid diagnostic record.")

    assert diagnostic["code"] == "E4002"
    assert diagnostic["phase"] == "backend"
    assert diagnostic["span"] is None


def test_envelope_with_a_record_diagnostic_matches_the_v2_schema() -> None:
    payload = build_envelope(
        command="run",
        success=False,
        exit_code=70,
        engine="thir",
        diagnostics=[record_to_diagnostic(_record())],
        errors=1,
        warnings=0,
        suppressed=0,
    )

    jsonschema.Draft202012Validator(SCHEMA).validate(payload)


def test_sink_creates_a_private_file_and_removes_it() -> None:
    with DiagnosticsSink() as sink:
        path = sink.path
        assert path.is_file()
        if os.name == "posix":
            assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert sink.env() == {
            "LOX_DIAGNOSTICS": "json",
            "LOX_DIAGNOSTICS_FILE": str(path),
        }
        assert sink.argv() == (
            "--diagnostics",
            "json",
            "--diagnostics-file",
            str(path),
        )
        assert sink.diagnostics() == []

    assert not path.exists()
