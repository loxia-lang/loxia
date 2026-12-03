# SPDX-License-Identifier: MIT OR Apache-2.0
"""Schema do THIR v1: contrato versionado, lock por versão e cobertura do modelo."""

from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path

import jsonschema  # type: ignore[import-untyped]
import pytest

import tools.thir_schema as thir_schema
from loxia_core.frontend import ty as ty_module
from loxia_core.thir import model
from loxia_core.thir.model import THIR_SCHEMA_VERSION
from loxia_core.thir.serialize import to_payload
from tests.test_thir_serialization import GENERIC
from tests.thir_support import module_for_case, module_for_source
from tools.thir_schema import SCHEMA_PATH, TY_CLASSES, VERSIONS_PATH, build_schema

REPRESENTATIVE_CASES = (
    "tests/cases/generic_class.lx",
    "tests/cases/nested_destructure.lx",
    "tests/cases/result_nil.lx",
    "tests/cases/break_continue.lx",
    "tests/cases/any_field_layout.lx",
    "tests/cases/tuples.lx",
)


def _schema() -> dict[str, object]:
    payload = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    assert isinstance(payload, dict)
    return payload


def _locked_versions() -> dict[str, str]:
    payload = json.loads(VERSIONS_PATH.read_text(encoding="utf-8"))
    assert isinstance(payload, dict)
    versions = payload["versions"]
    assert isinstance(versions, dict)
    return {str(version): str(digest) for version, digest in versions.items()}


def test_schema_pins_the_version() -> None:
    """Um consumidor valida versão pelo schema, não só pelo `from_payload`."""
    definitions = _schema()["$defs"]
    assert isinstance(definitions, dict)
    module_schema = definitions["TModule"]
    assert isinstance(module_schema, dict)
    properties = module_schema["properties"]
    assert isinstance(properties, dict)
    assert properties["schema_version"] == {"const": THIR_SCHEMA_VERSION}


def test_schema_refuses_a_payload_from_another_version() -> None:
    module = module_for_case("tests/cases/arithmetic.lx")
    payload = to_payload(module)
    payload["schema_version"] = THIR_SCHEMA_VERSION + 1
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(payload, _schema())


def test_checked_in_schema_matches_the_model_and_the_lock() -> None:
    current = SCHEMA_PATH.read_text(encoding="utf-8")
    expected = json.dumps(build_schema(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    assert current == expected, "schema/thir-v1.json está desatualizado; rode `make thir-schema`"
    assert (
        _locked_versions()[str(THIR_SCHEMA_VERSION)]
        == hashlib.sha256(current.encode("utf-8")).hexdigest()
    )


def test_every_published_version_is_locked_and_frozen() -> None:
    versions = _locked_versions()
    assert set(versions) == {str(version) for version in range(1, THIR_SCHEMA_VERSION + 1)}
    for version, digest in versions.items():
        path = SCHEMA_PATH.parent / f"thir-v{version}.json"
        assert path.is_file(), f"schema/thir-v{version}.json não existe"
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest, (
            f"schema/thir-v{version}.json não bate com o hash travado"
        )


def test_write_refuses_to_change_a_locked_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mudar o shape de uma versão publicada exige `THIR_SCHEMA_VERSION` novo (#389)."""
    original = json.dumps(build_schema(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    digest = hashlib.sha256(original.encode("utf-8")).hexdigest()
    schema_path = tmp_path / f"thir-v{THIR_SCHEMA_VERSION}.json"
    versions_path = tmp_path / "thir-versions.json"
    versions_path.write_text(
        json.dumps(
            {
                "description": "test",
                "versions": {str(THIR_SCHEMA_VERSION): digest},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(thir_schema, "SCHEMA_DIR", tmp_path)
    monkeypatch.setattr(thir_schema, "SCHEMA_PATH", schema_path)
    monkeypatch.setattr(thir_schema, "VERSIONS_PATH", versions_path)
    monkeypatch.setattr(thir_schema, "build_schema", lambda: {"changed": True})

    assert thir_schema.main(["--write"]) == 1
    assert not schema_path.exists(), "o gate não pode gravar um shape novo numa versão travada"
    locked = json.loads(versions_path.read_text(encoding="utf-8"))["versions"]
    assert locked == {str(THIR_SCHEMA_VERSION): digest}


def test_write_locks_a_new_version_and_check_accepts_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    schema_path = tmp_path / f"thir-v{THIR_SCHEMA_VERSION}.json"
    versions_path = tmp_path / "thir-versions.json"
    monkeypatch.setattr(thir_schema, "SCHEMA_DIR", tmp_path)
    monkeypatch.setattr(thir_schema, "SCHEMA_PATH", schema_path)
    monkeypatch.setattr(thir_schema, "VERSIONS_PATH", versions_path)
    monkeypatch.setattr(thir_schema, "build_schema", lambda: {"k": "test"})

    assert thir_schema.main(["--write"]) == 0
    assert thir_schema.main(["--check"]) == 0
    assert thir_schema.read_versions() == {
        str(THIR_SCHEMA_VERSION): hashlib.sha256(schema_path.read_bytes()).hexdigest()
    }


def test_check_detects_a_tampered_frozen_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    schema_path = tmp_path / f"thir-v{THIR_SCHEMA_VERSION}.json"
    versions_path = tmp_path / "thir-versions.json"
    monkeypatch.setattr(thir_schema, "SCHEMA_DIR", tmp_path)
    monkeypatch.setattr(thir_schema, "SCHEMA_PATH", schema_path)
    monkeypatch.setattr(thir_schema, "VERSIONS_PATH", versions_path)
    monkeypatch.setattr(thir_schema, "build_schema", lambda: {"k": "test"})
    assert thir_schema.main(["--write"]) == 0

    schema_path.write_text('{"k": "tampered"}\n', encoding="utf-8")
    assert thir_schema.main(["--check"]) == 1


def test_ty_kinds_cover_every_ty_class() -> None:
    expected = {cls.__name__ for cls in ty_module.Ty.__subclasses__()}
    assert set(TY_CLASSES) == expected, "Ty novo sem kind no schema/serializador: " + ", ".join(
        sorted(expected - set(TY_CLASSES))
    )
    definitions = _schema()["$defs"]
    assert isinstance(definitions, dict)
    ty_schema = definitions["Ty"]
    assert isinstance(ty_schema, dict)
    variants = ty_schema["oneOf"]
    assert isinstance(variants, list)
    assert len(variants) == len(TY_CLASSES)


def test_schema_defines_every_model_class() -> None:
    definitions = _schema()["$defs"]
    assert isinstance(definitions, dict)
    expected = {
        name
        for name, value in vars(model).items()
        if isinstance(value, type)
        and dataclasses.is_dataclass(value)
        and value.__module__ == model.__name__
    }
    assert expected <= set(definitions), f"fora do schema: {sorted(expected - set(definitions))}"
    assert "Ty" in definitions


@pytest.mark.parametrize("case", REPRESENTATIVE_CASES, ids=lambda case: Path(case).stem)
def test_representative_payloads_validate(case: str) -> None:
    payload = to_payload(module_for_case(case))
    jsonschema.Draft202012Validator(_schema()).validate(payload)


def test_generic_payload_validates() -> None:
    payload = to_payload(module_for_source(GENERIC))
    jsonschema.Draft202012Validator(_schema()).validate(payload)


def test_schema_rejects_unknown_kind_and_extra_fields() -> None:
    schema = _schema()
    validator = jsonschema.Draft202012Validator(schema)

    payload = to_payload(module_for_source("print(1)"))
    statements = payload["statements"]
    assert isinstance(statements, list)
    first = statements[0]
    assert isinstance(first, dict)
    first["k"] = "TBogus"
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(payload)

    payload = to_payload(module_for_source("print(1)"))
    statements = payload["statements"]
    assert isinstance(statements, list)
    first = statements[0]
    assert isinstance(first, dict)
    first["bogus"] = True
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(payload)
