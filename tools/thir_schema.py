# SPDX-License-Identifier: MIT OR Apache-2.0
"""Generate the current schema/thir-vN.json and the per-version lock from the THIR dataclasses.

O schema é contrato, não uma segunda fonte de verdade: nomes de campo e tipos vêm dos
mesmos dataclasses que `thir.serialize` grava. `--check` compara o arquivo versionado com
o gerado e com o lock; `--write` regenera a versão corrente.

`schema/thir-versions.json` trava o sha256 de cada `schema/thir-vN.json` (ADR-0154, #389):
uma versão publicada é imutável, então `--write` recusa mudar o shape de uma versão já
travada e manda incrementar `THIR_SCHEMA_VERSION` — um `schema_version` só identifica uma
forma. Um arquivo de versão sem entrada no lock também é recusado: apagar o lock não é
bump.

Diferenças em relação ao `ast_schema`: o discriminador é `k` com o **nome da classe**
(`TBinary`, `Decl`, `Ref`) e `Ty` é um objeto estruturado (`k` + campos), não a forma
`display()` — o motor não deve precisar de um parser de tipo (ADR-0154).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import types
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Union, cast, get_args, get_origin, get_type_hints

from loxia_core.diagnostics.diagnostic import Span
from loxia_core.frontend.token_type import TokenType
from loxia_core.frontend.ty import Ty, TyVar
from loxia_core.thir import model
from loxia_core.thir.model import THIR_SCHEMA_VERSION

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_DIR = ROOT / "schema"
SCHEMA_PATH = SCHEMA_DIR / f"thir-v{THIR_SCHEMA_VERSION}.json"
VERSIONS_PATH = SCHEMA_DIR / "thir-versions.json"
LOCK_DESCRIPTION = (
    "sha256 de cada schema/thir-vN.json; uma versão publicada é imutável (ADR-0154, #389)"
)


class LockError(RuntimeError):
    """O lock por versão está ausente, ilegível ou em formato desconhecido."""


def _node_classes() -> dict[str, type[object]]:
    return {
        name: value
        for name, value in vars(model).items()
        if isinstance(value, type) and is_dataclass(value) and value.__module__ == model.__name__
    }


# Toda subclasse direta de `Ty` precisa de um kind no schema e no serializador, exceto os
# tipos internos do checker (`ty.INTERNAL_TY_NAMES`, nunca serializados); o teste compara
# esta lista com `Ty.__subclasses__()` para o drift não passar silencioso.
TY_CLASSES = (
    "Prim",
    "TyVar",
    "ListTy",
    "MapTy",
    "TupleTy",
    "ClassTy",
    "EnumTy",
    "EnumObjectTy",
    "ClassObjectTy",
    "InterfaceTy",
    "NativeModuleTy",
    "UnionTy",
    "FnTy",
    "GenericFnTy",
    "NativeFnTy",
)


# Classes-base que só existem para agrupar: o payload traz o `k` da subclasse concreta,
# então o schema é um `oneOf` delas (como `$defs/node` no ast-v2).
_BASES = ("TExpr", "TStmt", "TPattern", "TDestructurePattern")


def _ref(name: str) -> dict[str, object]:
    return {"$ref": f"#/$defs/{name}"}


def _variant(kind: str, fields_: dict[str, object]) -> dict[str, object]:
    properties: dict[str, object] = {"k": {"const": kind}, **fields_}
    return {
        "type": "object",
        "additionalProperties": False,
        "required": list(properties),
        "properties": properties,
    }


def _tyvar_schema() -> dict[str, object]:
    return _variant(
        "var",
        {
            "name": _type_schema(str),
            "id": _type_schema(int),
            "bounds": {"type": "array", "items": _type_schema(str)},
        },
    )


def _ty_schema() -> dict[str, object]:
    """`Ty` é estruturado (não `display()`), então o schema é escrito por variante."""
    ty = _ref("Ty")
    return {
        "oneOf": [
            _variant("prim", {"name": _type_schema(str)}),
            _tyvar_schema(),
            _variant("list", {"element": ty}),
            _variant("map", {"key": ty, "value": ty}),
            _variant("tuple", {"items": {"type": "array", "items": ty}}),
            _variant(
                "class",
                {"name": _type_schema(str), "args": {"type": "array", "items": ty}},
            ),
            _variant(
                "enum",
                {"name": _type_schema(str), "args": {"type": "array", "items": ty}},
            ),
            _variant("enum_object", {"name": _type_schema(str)}),
            _variant("class_object", {"name": _type_schema(str)}),
            _variant("interface", {"name": _type_schema(str)}),
            _variant("native_module", {"name": _type_schema(str)}),
            _variant("union", {"members": {"type": "array", "items": ty}}),
            _variant(
                "fn",
                {
                    "params": {"type": "array", "items": ty},
                    "ret": ty,
                    "min_params": _type_schema(int),
                    "variadic": _type_schema(bool),
                },
            ),
            _variant(
                "generic_fn",
                {
                    "name": _type_schema(str),
                    "type_params": {"type": "array", "items": _ref("TyVar")},
                    "fn": ty,
                },
            ),
            _variant("native_fn", {"name": _type_schema(str)}),
        ]
    }


def _type_schema(tp: object) -> dict[str, object]:
    if tp is TyVar:
        return _ref("TyVar")
    if isinstance(tp, type) and issubclass(tp, Ty):
        return _ref("Ty")
    if isinstance(tp, type) and tp.__name__ in _BASES:
        return _ref(tp.__name__)
    if tp is Span:
        return _ref("span")
    if tp is TokenType:
        return {"type": "string", "enum": [item.name for item in TokenType]}
    if isinstance(tp, type) and issubclass(tp, Enum):
        return {"type": "string", "enum": [item.name for item in tp]}
    if tp is type(None):
        return {"type": "null"}
    if tp is bool:
        return {"type": "boolean"}
    if tp is int:
        return {"type": "integer"}
    if tp is float:
        return {"type": "number"}
    if tp is str:
        return {"type": "string"}
    if tp is object or tp is Any:
        return {}
    if isinstance(tp, type) and is_dataclass(tp):
        return _ref(cast(type[object], tp).__name__)

    origin = get_origin(tp)
    args = get_args(tp)
    if origin is Union or origin is types.UnionType:
        return {"anyOf": [_type_schema(arg) for arg in args]}
    if origin in (list, tuple):
        if origin is tuple and len(args) == 2 and args[1] is Ellipsis:
            return {"type": "array", "items": _type_schema(args[0])}
        if origin is tuple and len(args) > 1:
            return {
                "type": "array",
                "prefixItems": [_type_schema(arg) for arg in args],
                "minItems": len(args),
                "maxItems": len(args),
            }
        return {"type": "array", "items": _type_schema(args[0]) if args else {}}
    return {}


def _node_schema(cls: type[object]) -> dict[str, object]:
    hints = get_type_hints(cls)
    properties: dict[str, object] = {"k": {"const": cls.__name__}}
    required = ["k"]
    for item in fields(cast(Any, cls)):
        properties[item.name] = _type_schema(hints[item.name])
        required.append(item.name)
    return {
        "type": "object",
        "additionalProperties": False,
        "required": required,
        "properties": properties,
    }


def build_schema() -> dict[str, object]:
    definitions: dict[str, object] = {
        "position": {
            "type": "object",
            "additionalProperties": False,
            "required": ["line", "column", "offset"],
            "properties": {
                "line": {"type": "integer", "minimum": 1},
                "column": {"type": ["integer", "null"], "minimum": 1},
                "offset": {"type": ["integer", "null"], "minimum": 0},
            },
        },
        "span": {
            "type": "object",
            "additionalProperties": False,
            "required": ["file", "start", "end"],
            "properties": {
                "file": {"type": "string"},
                "start": _ref("position"),
                "end": _ref("position"),
            },
        },
        "Ty": _ty_schema(),
        "TyVar": _tyvar_schema(),
    }
    classes = _node_classes()
    for name, cls in classes.items():
        if name in _BASES:
            continue
        definitions[name] = _node_schema(cls)
    # A versão é parte do contrato: o schema pina o número, não só o tipo. Sem isso um
    # consumidor (loxvm) validaria um payload de outra versão como se fosse v1.
    module_schema = definitions["TModule"]
    assert isinstance(module_schema, dict)
    properties = module_schema["properties"]
    assert isinstance(properties, dict)
    properties["schema_version"] = {"const": THIR_SCHEMA_VERSION}
    for base in _BASES:
        parent = classes[base]
        definitions[base] = {
            "oneOf": [
                _ref(name)
                for name, cls in sorted(classes.items())
                if name != base and issubclass(cls, parent)
            ]
        }
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"https://loxia-lang.github.io/loxia/schema/thir-v{THIR_SCHEMA_VERSION}.json",
        "title": f"Loxia THIR v{THIR_SCHEMA_VERSION}",
        "description": "Contrato tipado entre o checker e os motores (ADR-0149, ADR-0154).",
        **_ref("TModule"),
        "$defs": definitions,
    }


def _json_text(payload: Mapping[str, object]) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _display(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def read_versions() -> dict[str, str]:
    """Versões travadas: número → sha256 do schema daquela versão."""
    if not VERSIONS_PATH.exists():
        return {}
    try:
        raw = VERSIONS_PATH.read_text(encoding="utf-8")
    except OSError as error:
        raise LockError(
            f"{_display(VERSIONS_PATH)}: não foi possível ler o lock ({error.strerror})"
        ) from error
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as error:
        raise LockError(f"{_display(VERSIONS_PATH)}: lock inválido ({error})") from error
    if not isinstance(payload, dict):
        raise LockError(f"{_display(VERSIONS_PATH)}: o lock deve ser um objeto JSON")
    versions = payload.get("versions")
    if not isinstance(versions, dict):
        raise LockError(f"{_display(VERSIONS_PATH)}: falta o objeto `versions`")
    locked: dict[str, str] = {}
    for version, digest in versions.items():
        if not isinstance(version, str) or not version.isascii() or not version.isdigit():
            raise LockError(f"{_display(VERSIONS_PATH)}: versão inválida {version!r}")
        if not isinstance(digest, str) or len(digest) != 64:
            raise LockError(f"{_display(VERSIONS_PATH)}: hash inválido para a v{version}")
        locked[version] = digest
    return locked


def _version_files() -> dict[str, Path]:
    """Arquivos `schema/thir-vN.json` no disco, por número (o lock não entra)."""
    found: dict[str, Path] = {}
    for path in sorted(SCHEMA_DIR.glob("thir-v*.json")):
        if path == VERSIONS_PATH:
            continue
        version = path.stem.removeprefix("thir-v")
        if version.isascii() and version.isdigit():
            found[version] = path
    return found


def _write_versions(versions: dict[str, str]) -> None:
    payload = {
        "description": LOCK_DESCRIPTION,
        "versions": dict(sorted(versions.items(), key=lambda item: int(item[0]))),
    }
    VERSIONS_PATH.write_text(_json_text(payload), encoding="utf-8")


def _read_frozen(path: Path, problems: list[str]) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as error:
        problems.append(f"{_display(path)}: não foi possível ler ({error.strerror})")
        return None


def check_schema() -> list[str]:
    """Problemas do schema versionado: arquivo defasado, lock divergente ou versão órfã."""
    problems: list[str] = []
    current = str(THIR_SCHEMA_VERSION)
    text = _json_text(build_schema())
    digest = _digest(text)
    if not SCHEMA_PATH.exists():
        problems.append(f"{_display(SCHEMA_PATH)} não existe (rode `make thir-schema`)")
    else:
        checked_in = _read_frozen(SCHEMA_PATH, problems)
        if checked_in is not None and checked_in != text:
            problems.append(f"{_display(SCHEMA_PATH)} está desatualizado; rode `make thir-schema`")

    versions = read_versions()
    locked = versions.get(current)
    if locked is None:
        problems.append(
            f"a v{current} não está travada em {_display(VERSIONS_PATH)}; rode `make thir-schema`"
        )
    elif locked != digest:
        problems.append(
            f"o schema da v{current} mudou sem incrementar THIR_SCHEMA_VERSION "
            f"(lock {locked[:12]}…, gerado {digest[:12]}…)"
        )

    expected = {str(version) for version in range(1, THIR_SCHEMA_VERSION + 1)}
    for version in sorted(expected - set(versions), key=int):
        if version != current:
            problems.append(f"a v{version} não está travada em {_display(VERSIONS_PATH)}")

    for version in sorted(versions, key=int):
        if int(version) > THIR_SCHEMA_VERSION:
            problems.append(
                f"a v{version} está no lock, mas a versão corrente é {THIR_SCHEMA_VERSION}"
            )
            continue
        if version == current:
            continue
        path = SCHEMA_DIR / f"thir-v{version}.json"
        if not path.exists():
            problems.append(f"{_display(path)} não existe, mas a v{version} está travada")
            continue
        frozen = _read_frozen(path, problems)
        if frozen is not None and _digest(frozen) != versions[version]:
            problems.append(f"{_display(path)} não bate com o hash travado da v{version}")

    for version, path in sorted(_version_files().items(), key=lambda item: int(item[0])):
        if version not in versions:
            problems.append(f"{_display(path)} não está travado em {_display(VERSIONS_PATH)}")
    return problems


def write_schema() -> int:
    """Grava a versão corrente; recusa mudar ou re-travar uma versão já publicada."""
    text = _json_text(build_schema())
    digest = _digest(text)
    current = str(THIR_SCHEMA_VERSION)
    versions = read_versions()
    locked = versions.get(current)

    if locked is None and SCHEMA_PATH.exists():
        reason = (
            f"{_display(VERSIONS_PATH)} não existe"
            if not VERSIONS_PATH.exists()
            else f"a v{current} não está travada"
        )
        sys.stderr.write(
            f"{_display(SCHEMA_PATH)} já existe e {reason}.\n"
            f"Recuso re-travar a v{current} sem incrementar THIR_SCHEMA_VERSION "
            "(ADR-0154, #389). Restaure o lock do git ou faça o bump.\n"
        )
        return 1

    on_disk = _version_files()
    orphans = sorted(
        (version for version in on_disk if version not in versions and version != current),
        key=int,
    )
    if orphans:
        sys.stderr.write(
            f"{_display(on_disk[orphans[0]])} existe sem hash no lock.\n"
            "Remova o arquivo ou registre a versão no lock (ADR-0154, #389); "
            "apagar o lock não é bump.\n"
        )
        return 1

    if locked is not None and locked != digest:
        sys.stderr.write(
            f"o schema da v{current} mudou, mas a versão está travada em "
            f"{_display(VERSIONS_PATH)}.\n"
            "Incremente THIR_SCHEMA_VERSION em loxia_core/thir/model.py e registre a nova "
            "versão; uma versão publicada é imutável (ADR-0154, #389).\n"
        )
        return 1
    try:
        SCHEMA_DIR.mkdir(parents=True, exist_ok=True)
        SCHEMA_PATH.write_text(text, encoding="utf-8")
        if locked is None:
            versions[current] = digest
            _write_versions(versions)
    except OSError as error:
        sys.stderr.write(f"não foi possível gravar o schema do THIR ({error.strerror}).\n")
        return 1
    sys.stdout.write(f"wrote {_display(SCHEMA_PATH)}\n")
    if locked is None:
        sys.stdout.write(f"wrote {_display(VERSIONS_PATH)} (v{current} travada)\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true", help="compara com o schema e o lock")
    group.add_argument("--write", action="store_true", help="regenera a versão corrente")
    args = parser.parse_args(argv)

    try:
        if args.write:
            return write_schema()
        problems = check_schema()
    except LockError as error:
        sys.stderr.write(f"{error}\n")
        return 1

    if problems:
        sys.stderr.write(
            "schema do THIR divergente:\n  " + "\n  ".join(problems) + "\n"
            "Uma versão publicada é imutável: incremente THIR_SCHEMA_VERSION e rode "
            "`make thir-schema` (ADR-0154, #389).\n"
        )
        return 1
    sys.stdout.write("thir schema is current\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
