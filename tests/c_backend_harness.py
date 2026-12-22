# SPDX-License-Identifier: MIT OR Apache-2.0
"""Harness de verificação do compilador F4, S2-S6 (ADR-0171 §8).

O harness é o substituto do verificador do LLVM: ele classifica o corpus inteiro e, para
cada caso que o compilador aceita, compara o binário C com o oráculo tree-walk nos três
canais. Além disso, o C gerado passa por `-Wall -Wextra -Wconversion -Werror`, UBSan e o
diferencial `-O0`/`-O2`; o digest do `.c` prova o determinismo.

Nada aqui escreve na árvore: quem anexa ao ledger é `tools/c_measure.py`, no fechamento da
fatia. O harness é caro de propósito e roda via `make c-harness` (marcador `c_harness`),
fora de `make check`/`make test`.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Iterator, Sequence
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from loxia_core.execution.limits import DEFAULT_HEAP_BYTES
from loxia_core.native_build import compiler_binary, static_library
from tests.corpus_manifest import COMPILE_ERRORS, LEVELS, NEGATIVE
from tests.inprocess import Result, run_cli
from tests.runner import requirements

ROOT = Path(__file__).resolve().parents[1]
CASES: tuple[Path, ...] = tuple(sorted((ROOT / "tests" / "cases").rglob("*.lx")))
DIFFERENTIAL: tuple[Path, ...] = tuple(
    sorted({ROOT / case for level in LEVELS.values() for case in level})
)
# Registro dos construtos do emissor (ADR-0171, ladder de 31): 17 da S2 + 4 da S3 +
# 4 da S4a + `functions` da S4b + `classes`/`enums`/`interfaces` da S5 +
# `exceptions`/`entry` da S6. O fixture marca
# cada um com `# construct: <nome>`; a contagem `constructs` vem do fixture e o
# denominador `constructs_total` é `len(CONSTRUCTS)`, nunca um número solto.
CONSTRUCTS: tuple[str, ...] = (
    "module",
    "global",
    "local",
    "assign",
    "const-nil",
    "const-bool",
    "const-int",
    "const-float",
    "const-string",
    "unary",
    "arithmetic",
    "comparison",
    "equality",
    "logical",
    "native-call",
    "control",
    "discard",
    "interp",
    "conditional",
    "optional-any",
    "bytes",
    "containers",
    "index",
    "method-call",
    "for-in",
    "functions",
    "classes",
    "enums",
    "interfaces",
    "exceptions",
    "entry",
)
CONSTRUCT_MARKER = re.compile(r"^#\s*construct:\s*(\S+)\s*$", re.MULTILINE)
CONSTRUCT_FIXTURE = ROOT / "tests" / "c_backend" / "constructs.lx"
MANIFEST = ROOT / "tests" / "c_backend" / "manifest.json"

RUNTIME_DIR = ROOT / "runtime"
WARNING_FLAGS = ("-Wall", "-Wextra", "-Wconversion", "-Werror")
# O compile `-O0` faz codegen e emite avisos que `-fsyntax-only` não via; `-Wclobbered`
# (gcc) acusaria C válido do emissor num gate que nunca o checou. Clang não tem o aviso
# nem aceita a opção, então ela só entra quando o `cc` não é clang.
STRICT_GCC_FLAGS = ("-Wno-clobbered",)
STRICT_FLAGS = (
    "-std=c11",
    "-I",
    str(RUNTIME_DIR),
    "-fsyntax-only",
    *WARNING_FLAGS,
)
BASE_FLAGS = ("-std=c11", "-I", str(RUNTIME_DIR))
SANITIZE = ("-fsanitize=undefined", "-fno-sanitize-recover=undefined")

# Chamada real que o despacho nomeado de `regex_engine.*` escreve no `.c` (S7d). O
# casamento exige o parêntese: o nome do arquivo aparece em `lox_init("...")`/`#line` e
# não é uso da capacidade (um build sem regex não pode pagar a unidade nem o archive).
REGEX_CALL = re.compile(r"\blox_regex_engine_(?:compile|find|group_names|free)\s*\(")


def emitted_uses_regex(text: str) -> bool:
    """`True` quando o C emitido tem uma chamada real de `regex_engine.*`.

    O emissor só escreve esses símbolos no despacho nomeado do THIR; no harness esta é a
    decisão de link para o `.c` já emitido. `classify()` usa antes a regra do produto
    (`thir_uses.uses_regex` no THIR) e cai aqui só quando o caso não passa no check estrito.
    """
    return REGEX_CALL.search(text) is not None


def case_uses_regex(case: Path, emitted: str) -> bool:
    """Uso nomeado de `regex_engine.*` no THIR do caso, a regra do produto.

    O caso do corpus é classificado pelo `thir_uses.uses_regex` (o mesmo de
    `build --emit=exe`); os dois casos lowerable que o check estrito rejeita e o emissor
    aceita caem no scan de chamadas do `.c`, que não confunde o nome do arquivo.
    """
    if not emitted_uses_regex(emitted):
        return False
    # Só o programa que emitiu uma chamada paga a construção do THIR; o negativo é o
    # caminho comum (439 dos 442 casos) e não pode custar uma passada de loader/checker.
    try:
        from loxia_core.thir_uses import uses_regex
        from tests.thir_support import module_for_case

        name = case.resolve().relative_to(ROOT).as_posix()
        return uses_regex(module_for_case(name))
    except AssertionError:
        # Caso lowerable que o check estrito rejeita: a chamada emitida é a evidência.
        return True


@dataclass(frozen=True)
class Outcome:
    """Classificação de um caso: idêntico (emitido ou front-end), recusa ou divergência."""

    case: str
    status: str  # "identical" | "refusal" | "divergence" | "front_end"
    emitted: bool = False
    detail: str = ""


@dataclass(frozen=True)
class Measurement:
    total: int
    identical: int
    emitted: int
    front_end: int
    refusals: int
    divergences: int
    constructs: int
    corpus_hash: str
    findings: tuple[str, ...]

    def ledger_entry(
        self, *, date: str, commit: str, slice_name: str, notes: str
    ) -> dict[str, object]:
        return {
            "date": date,
            "slice": slice_name,
            "measured": True,
            "commit": commit,
            "cases_total": self.total,
            "cases_identical": self.identical,
            "cases_emitted": self.emitted,
            "front_end": self.front_end,
            "refusals": self.refusals,
            "divergences": self.divergences,
            "constructs": self.constructs,
            "constructs_total": len(CONSTRUCTS),
            "corpus_hash": self.corpus_hash,
            "notes": notes,
        }


def corpus_hash() -> str:
    """Hash do corpus: caminho relativo + bytes, na ordem determinística."""
    digest = hashlib.sha256()
    for case in CASES:
        relative = case.relative_to(ROOT).as_posix()
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(case.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def oracle(case: Path) -> Result:
    """Oráculo normativo: o tree-walk congelado.

    Casos `# requires: rust` rodam num processo novo: o binding `ctypes` do motor de
    regex é global e handles de um programa sobreviveriam ao próximo (#239).
    """
    if "rust" in requirements(case.read_text(encoding="utf-8")):
        completed = subprocess.run(
            [sys.executable, str(ROOT / "main.py"), "--engine=tree", str(case)],
            capture_output=True,
            text=True,
            cwd=ROOT,
            timeout=180,
            check=False,
        )
        return Result(completed.returncode, completed.stdout, completed.stderr)
    return run_cli("--engine=tree", str(case), cwd=ROOT)


def emit_debug(case: Path) -> Result:
    """`--emit=c --debug` (superfície legada): aritmética checada (`lox_int_*_checked`)."""
    completed = subprocess.run(
        [sys.executable, str(ROOT / "main.py"), "--emit=c", "--debug", str(case)],
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=180,
        check=False,
    )
    return Result(completed.returncode, completed.stdout, completed.stderr)


def emit(case: Path) -> Result:
    """`build --emit=c` num processo real.

    O compilador é um binário em Loxia e escreve o diagnóstico no fd 2 herdado; o
    `run_cli` in-process só captura o `sys.stderr` do Python, então o caminho C precisa
    de um processo de verdade (como os testes e2e da S1).
    """
    completed = subprocess.run(
        [sys.executable, str(ROOT / "main.py"), "build", "--emit=c", str(case)],
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=180,
        check=False,
    )
    return Result(completed.returncode, completed.stdout, completed.stderr)


def _compiler_version(compiler: str) -> str:
    try:
        completed = subprocess.run(
            [compiler, "--version"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return completed.stdout.splitlines()[0] if completed.stdout else ""


def _runtime_cache_dir() -> Path | None:
    """Base do cache por usuário; `LOX_BUILD_CACHE` isola (testes e CI)."""
    configured = os.environ.get("LOX_BUILD_CACHE")
    if configured:
        base = Path(configured)
    else:
        user = str(os.getuid()) if hasattr(os, "getuid") else "user"
        base = Path(tempfile.gettempdir()) / f"loxia-build-{user}"
    try:
        base.mkdir(mode=0o700, parents=True, exist_ok=True)
        if hasattr(os, "getuid") and base.stat().st_uid != os.getuid():
            return None
    except OSError:
        return None
    return base


@contextmanager
def _cache_lock(directory: Path) -> Iterator[None]:
    """Serializa o primeiro build de uma variante do runtime entre processos."""
    try:
        handle = os.open(directory / ".lock", os.O_CREAT | os.O_RDWR, 0o600)
    except OSError:
        yield
        return
    try:
        try:
            import fcntl
        except ImportError:
            yield
            return
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)
    finally:
        os.close(handle)


def _runtime_cache_key(
    cc: str,
    cc_version: str,
    optimize: str,
    sanitize: bool,
    regex: bool,
    heap_bytes: int,
    flags: Sequence[str],
    sources: Sequence[Path],
) -> str:
    """Chave content-addressed da variante do runtime compilada pelo harness.

    O driver de produção tem o cache dele, mas só compila o runtime nas flags padrão.
    Aqui entram optimize/sanitize/regex/heap e a identidade do `cc`; sem isso um objeto de
    `-O0` poderia ser linkado num build UBSan ou por outro compilador.
    """
    from loxia_core import native_link

    digest = hashlib.sha256()
    digest.update(b"c-harness-runtime-v1\0")
    for part in (
        cc,
        cc_version,
        optimize,
        "ubsan" if sanitize else "plain",
        "regex" if regex else "noregex",
        str(heap_bytes),
        " ".join(flags),
        os.environ.get("CPATH", ""),
    ):
        digest.update(part.encode("utf-8"))
        digest.update(b"\0")
    for path in (*sources, *native_link.RUNTIME_HEADERS):
        digest.update(path.name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
    if regex:
        for path in (native_link.REGEX_ABI_HEADER, native_link.REGEX_CRATE_LOCK):
            digest.update(path.name.encode("utf-8"))
            digest.update(b"\0")
            digest.update(path.read_bytes())
    return digest.hexdigest()[:32]


class Toolchain:
    """Compila o C gerado com o runtime real; unidades do runtime cacheadas por flags."""

    def __init__(self, directory: Path, *, cc: str | None = None) -> None:
        if cc is None:
            cc = compiler_binary()
        if cc is None:
            raise RuntimeError("no C compiler found (tried cc, clang and gcc)")
        self.cc: str = cc
        self._cc_version: str = _compiler_version(cc)
        self.directory = directory
        self.directory.mkdir(parents=True, exist_ok=True)
        self._runtime: dict[tuple[str, bool, bool, int], tuple[Path, ...]] = {}

    def _run(self, command: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            cwd=ROOT,
            timeout=120,
            check=False,
        )

    def _compile_runtime_unit(
        self,
        source: Path,
        object_: Path,
        flags: Sequence[str],
        optimize: str,
        sanitize: bool,
    ) -> None:
        command = [self.cc, *flags, optimize]
        if sanitize:
            command.extend(SANITIZE)
        command.extend(("-c", str(source), "-o", str(object_)))
        result = self._run(command)
        if result.returncode != 0:
            raise RuntimeError(f"runtime unit failed: {source.name}\n{result.stderr}")

    def _shared_runtime_objects(
        self,
        flags: Sequence[str],
        sources: Sequence[Path],
        optimize: str,
        sanitize: bool,
        regex: bool,
        heap_bytes: int,
    ) -> tuple[Path, ...] | None:
        cache = _runtime_cache_dir()
        if cache is None:
            return None
        try:
            key = _runtime_cache_key(
                self.cc,
                self._cc_version,
                optimize,
                sanitize,
                regex,
                heap_bytes,
                flags,
                sources,
            )
            directory = cache / f"c-harness-runtime-{key}"
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            with _cache_lock(directory):
                for source in sources:
                    object_ = directory / f"{source.stem}.o"
                    if object_.is_file() and object_.stat().st_size > 0:
                        continue
                    temporary = directory / f"{source.stem}.{os.getpid()}.tmp.o"
                    try:
                        self._compile_runtime_unit(source, temporary, flags, optimize, sanitize)
                        os.replace(temporary, object_)
                    finally:
                        temporary.unlink(missing_ok=True)
            objects = tuple(directory / f"{source.stem}.o" for source in sources)
            if all(object_.is_file() and object_.stat().st_size > 0 for object_ in objects):
                return objects
        except (OSError, RuntimeError):
            pass
        return None

    def runtime_objects(
        self,
        optimize: str,
        sanitize: bool,
        *,
        regex: bool = False,
        heap_bytes: int = DEFAULT_HEAP_BYTES,
    ) -> tuple[Path, ...]:
        """Unidades base e, só com `regex`, `regex.c`.

        A chave content-addressed separa compilador, flags, optimize, sanitize, regex e
        heap. O cache é compartilhado entre workers e execuções; se ele não estiver
        disponível, o build cai nas unidades privadas do diretório do `Toolchain`.
        """
        from loxia_core import native_link

        key = (optimize, sanitize, regex, heap_bytes)
        cached = self._runtime.get(key)
        if cached is not None:
            return cached
        flags = native_link.runtime_flags(heap_bytes=heap_bytes)
        sources = native_link.runtime_sources(regex=regex)
        shared = self._shared_runtime_objects(flags, sources, optimize, sanitize, regex, heap_bytes)
        if shared is not None:
            self._runtime[key] = shared
            return shared
        suffix = "-ubsan" if sanitize else ""
        if regex:
            suffix = suffix + "-regex"
        if heap_bytes != DEFAULT_HEAP_BYTES:
            suffix = suffix + f"-heap{heap_bytes}"
        target = self.directory / f"runtime-{optimize}{suffix}"
        target.mkdir(parents=True, exist_ok=True)
        objects: list[Path] = []
        for source in sources:
            object_ = target / f"{source.stem}.o"
            if not object_.exists():
                self._compile_runtime_unit(source, object_, flags, optimize, sanitize)
            objects.append(object_)
        self._runtime[key] = tuple(objects)
        return self._runtime[key]

    def strict(
        self, text: str, *, extra_flags: Sequence[str] = ()
    ) -> subprocess.CompletedProcess[str]:
        source = self.directory / "strict.c"
        source.write_text(text, encoding="utf-8")
        return self._run([self.cc, *STRICT_FLAGS, *extra_flags, str(source)])

    def build(
        self,
        text: str,
        optimize: str,
        *,
        sanitize: bool = False,
        regex: bool | None = None,
        heap_bytes: int = DEFAULT_HEAP_BYTES,
        output: Path | None = None,
        strict: bool = False,
    ) -> Path:
        """Compila e linka o `.c`; `regex=None` decide pela chamada emitida.

        `classify()` passa a decisão do THIR (`case_uses_regex`); chamadas avulsas usam o
        scan de chamadas reais do `.c` (não o nome do arquivo). Sem uso, a unidade e o
        archive do motor não entram no build. Com `strict`, o mesmo compile do build
        aplica os flags de warning do gate (`WARNING_FLAGS`) e devolve a falha como strict.
        """
        if regex is None:
            regex = emitted_uses_regex(text)
        source = self.directory / f"program{optimize}{'-ubsan' if sanitize else ''}.c"
        object_ = source.with_suffix(".o")
        binary = output if output is not None else source.with_suffix("")
        binary.parent.mkdir(parents=True, exist_ok=True)
        source.write_text(text, encoding="utf-8")
        command = [self.cc, *BASE_FLAGS, optimize]
        if strict:
            command.extend(WARNING_FLAGS)
            if "clang" not in self._cc_version.lower():
                command.extend(STRICT_GCC_FLAGS)
        if sanitize:
            command.extend(SANITIZE)
        command.extend(("-c", str(source), "-o", str(object_)))
        result = self._run(command)
        if result.returncode != 0:
            if strict:
                raise RuntimeError(f"strict flags failed:\n{result.stderr}")
            raise RuntimeError(f"generated C failed to compile:\n{result.stderr}")
        link = [
            self.cc,
            str(object_),
            *(
                str(item)
                for item in self.runtime_objects(
                    optimize, sanitize, regex=regex, heap_bytes=heap_bytes
                )
            ),
        ]
        if regex:
            archive, native_libs = static_library()
            link.extend((str(archive), *native_libs))
        link.extend(("-o", str(binary)))
        if sanitize:
            link.extend(SANITIZE)
        link.extend(("-lgc", "-lm"))
        result = self._run(link)
        if result.returncode != 0:
            raise RuntimeError(f"generated C failed to link:\n{result.stderr}")
        return binary

    def run(
        self, binary: Path, *, env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        child_env = None
        if env is not None:
            child_env = dict(os.environ)
            child_env.update(env)
        return subprocess.run(
            [str(binary)],
            capture_output=True,
            text=True,
            cwd=ROOT,
            timeout=120,
            check=False,
            env=child_env,
        )

    def run_bytes(
        self, binary: Path, data: bytes, *, env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[bytes]:
        """Roda o binário com stdin bytes: o caso de UTF-8 inválido não passa por str."""
        child_env = None
        if env is not None:
            child_env = dict(os.environ)
            child_env.update(env)
        return subprocess.run(
            [str(binary)],
            input=data,
            capture_output=True,
            cwd=ROOT,
            timeout=120,
            check=False,
            env=child_env,
        )


def _channels(result: Result) -> tuple[str, str, int]:
    return (result.stdout, result.stderr, result.returncode)


def _process_channels(result: subprocess.CompletedProcess[str]) -> tuple[str, str, int]:
    return (result.stdout, result.stderr, result.returncode)


def classify(case: Path, toolchain: Toolchain, digests: dict[str, str] | None = None) -> Outcome:
    """Roda o caso pelo caminho C e compara com o oráculo nos três canais.

    Quando `digests` é passado, a emissão que o classificador já faz alimenta o manifesto
    de digest (`sha256` do `.c`); assim o ledger não reemite o corpus numa segunda passada.
    """
    case = case.resolve()
    name = case.relative_to(ROOT).as_posix()
    built = emit(case)
    if digests is not None and built.returncode == 0:
        digests[name] = hashlib.sha256(built.stdout.encode("utf-8")).hexdigest()
    uses_regex = built.returncode == 0 and case_uses_regex(case, built.stdout)
    want = oracle(case)
    if built.returncode != 0:
        clean = (
            built.returncode == 65
            and built.stdout == ""
            and "error[" in built.stderr
            and "Traceback" not in built.stderr
        )
        if clean and (name in COMPILE_ERRORS or name in NEGATIVE):
            # O rótulo do manifesto é o contrato: o caso existe para o front end falhar.
            # O tree-walk roda em modo gradual e pode chegar ao runtime; o `build` usa o
            # check estrito e falha antes do compilador. Só exigimos "falha limpa".
            # O `build` deixa passar erro `lowerable` (ADR-0031): nesses casos o emissor
            # pode recusar o nó `<error>` com `E4001` (ex.: variável indefinida). Isso não
            # é lacuna declarada do emissor — o caso continua sendo de front-end, e um
            # `E4001` num programa check-limpo continua sendo recusa (ou divergência).
            return Outcome(name, "front_end")
        if "E4001" in built.stderr:
            # Recusa declarada do compilador. Se o front end já rejeitava o programa,
            # a recusa não deveria ter chegado até aqui: é divergência de contrato.
            if want.returncode == 65:
                return Outcome(
                    name,
                    "divergence",
                    detail="E4001 for a program the front end rejects",
                )
            return Outcome(name, "refusal")
        if _channels(built) == _channels(want):
            return Outcome(name, "front_end")
        return Outcome(
            name,
            "divergence",
            detail=f"front end differs: got {_channels(built)!r}, want {_channels(want)!r}",
        )
    if want.returncode == 65:
        return Outcome(
            name,
            "divergence",
            detail="the C path accepted a program the front end rejects",
        )
    for optimize, sanitize in (("-O0", False), ("-O2", False), ("-O2", True)):
        try:
            binary = toolchain.build(
                built.stdout,
                optimize,
                sanitize=sanitize,
                regex=uses_regex,
                strict=optimize == "-O0" and not sanitize,
            )
            result = toolchain.run(binary)
        except RuntimeError as error:
            return Outcome(name, "divergence", detail=str(error)[:800])
        if sanitize and "runtime error:" in result.stderr:
            return Outcome(name, "divergence", detail=f"UBSan: {result.stderr[:800]}")
        if _process_channels(result) != _channels(want):
            return Outcome(
                name,
                "divergence",
                detail=(
                    f"{optimize}{'/ubsan' if sanitize else ''} differs: "
                    f"got {_process_channels(result)!r}, want {_channels(want)!r}"
                ),
            )
    return Outcome(name, "identical", emitted=True)


_WORKER_TOOLCHAIN: Toolchain | None = None


def _worker_init(cc: str, base: str) -> None:
    global _WORKER_TOOLCHAIN
    _WORKER_TOOLCHAIN = Toolchain(Path(base) / f"w{os.getpid()}", cc=cc)


def _worker_classify(case_text: str) -> tuple[Outcome, str | None]:
    toolchain = _WORKER_TOOLCHAIN
    if toolchain is None:
        raise RuntimeError("worker toolchain was not initialized")
    local: dict[str, str] = {}
    outcome = classify(Path(case_text), toolchain, digests=local)
    return outcome, next(iter(local.values()), None)


def measure(
    toolchain: Toolchain | None = None,
    *,
    digests: dict[str, str] | None = None,
    workers: int = 1,
) -> Measurement:
    """Classifica o corpus inteiro e conta; divergência nunca é mascarada."""
    with tempfile.TemporaryDirectory(prefix="lox-c-harness-") as directory:
        if toolchain is not None or workers <= 1:
            engine = toolchain or Toolchain(Path(directory))
            outcomes = [classify(case, engine, digests) for case in CASES]
            fixture = classify(CONSTRUCT_FIXTURE, engine)
        else:
            cc = compiler_binary()
            if cc is None:
                raise RuntimeError("no C compiler found (tried cc, clang and gcc)")
            with ProcessPoolExecutor(
                max_workers=workers,
                initializer=_worker_init,
                initargs=(cc, str(Path(directory) / "workers")),
            ) as pool:
                results = list(pool.map(_worker_classify, (str(case) for case in CASES)))
            outcomes = []
            for case, (outcome, digest) in zip(CASES, results, strict=True):
                outcomes.append(outcome)
                if digests is not None and digest is not None:
                    digests[case.relative_to(ROOT).as_posix()] = digest
            fixture = classify(CONSTRUCT_FIXTURE, Toolchain(Path(directory) / "fixture", cc=cc))
    identical = sum(1 for item in outcomes if item.status == "identical")
    front_end = sum(1 for item in outcomes if item.status == "front_end")
    emitted = sum(1 for item in outcomes if item.emitted)
    refusals = sum(1 for item in outcomes if item.status == "refusal")
    divergences = [item for item in outcomes if item.status == "divergence"]
    markers = set(fixture_constructs())
    fixture_ok = (
        fixture.status == "identical"
        and fixture.emitted
        and markers == set(CONSTRUCTS)
        and len(markers) == len(CONSTRUCTS)
    )
    constructs = len(CONSTRUCTS) if fixture_ok else 0
    findings = tuple(f"{item.case}: {item.detail}" for item in divergences)
    if fixture.status == "divergence":
        findings = (*findings, f"construct fixture: {fixture.detail}")
    return Measurement(
        total=len(outcomes),
        identical=identical + front_end,
        emitted=emitted,
        front_end=front_end,
        refusals=refusals,
        divergences=len(divergences),
        constructs=constructs,
        corpus_hash=corpus_hash(),
        findings=findings,
    )


def c_digest(case: Path) -> str | None:
    """sha256 do `.c` emitido; `None` quando o caso é recusado."""
    result = emit(case)
    if result.returncode != 0:
        return None
    return hashlib.sha256(result.stdout.encode("utf-8")).hexdigest()


def fixture_constructs() -> tuple[str, ...]:
    """Marcadores `# construct:` declarados no fixture, na ordem do arquivo."""
    return tuple(CONSTRUCT_MARKER.findall(CONSTRUCT_FIXTURE.read_text(encoding="utf-8")))


def manifest() -> dict[str, str]:
    """Digest de todo caso que o compilador emite (não só os diferenciais).

    O denominador do `cases_emitted` é o corpus de 430; um caso `PENDING` aceito pelo
    emissor C também precisa de digest, senão o determinismo dele não é policiado.
    """
    digests: dict[str, str] = {}
    for case in CASES:
        digest = c_digest(case)
        if digest is not None:
            digests[case.relative_to(ROOT).as_posix()] = digest
    return digests
