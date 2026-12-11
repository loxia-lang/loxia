# SPDX-License-Identifier: MIT OR Apache-2.0
"""`loxia run` AOT: cache, canais e flags (ADR-0149, #244).

O objeto aqui é o **processo**: o binário herda o stdio do CLI, então a captura
in-process (`tests/inprocess.py`) não vale. Cada teste usa um `LOX_BUILD_CACHE`
próprio para não herdar binário de outro nem poluir o cache da máquina.
"""

from __future__ import annotations

import json
import os
import select
import signal
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("llvmlite")

ROOT = Path(__file__).resolve().parents[1]
ENTRYPOINT = ROOT / "main.py"
TIMEOUT_SECONDS = 180

pytestmark = pytest.mark.backend


@pytest.fixture
def cache(tmp_path: Path) -> Path:
    return tmp_path / "cache"


def _environment(cache: Path, env: dict[str, str] | None = None) -> dict[str, str]:
    merged = dict(os.environ)
    merged["LOX_BUILD_CACHE"] = str(cache)
    merged.setdefault("NO_COLOR", "1")
    merged.update(env or {})
    return merged


def _spawn(arguments: list[str], environment: dict[str, str]) -> subprocess.Popen[str]:
    """Abre o CLI num subprocesso com SIGINT no default.

    `exec` preserva `SIG_IGN`, mas reseta handler para `SIG_DFL`. Se o runner (ou um
    wrapper) ignora SIGINT, o filho herdaria o ignore e o teste de Ctrl-C nunca
    terminaria — foi assim que a lane nativa ficou vermelha no CI. Restaurar o default
    no filho testa o contrato do CLI (sair 130), não a disposição herdada.
    """

    def _restore_sigint() -> None:
        signal.signal(signal.SIGINT, signal.SIG_DFL)
        # A máscara também é herdada: se o runner/xdist bloqueou SIGINT no worker, o
        # filho a herdaria bloqueada e o sinal ficaria pendente para sempre (flake).
        if hasattr(signal, "pthread_sigmask"):
            signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGINT})

    return subprocess.Popen(
        [sys.executable, str(ENTRYPOINT), *arguments],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=environment,
        preexec_fn=_restore_sigint if os.name == "posix" else None,
    )


def _run(
    args: list[str],
    *,
    cache: Path,
    stdin: str | None = None,
    env: dict[str, str] | None = None,
    cwd: Path = ROOT,
    timeout: int = TIMEOUT_SECONDS,
) -> subprocess.CompletedProcess[str]:
    merged = _environment(cache, env)
    return subprocess.run(
        [sys.executable, str(ENTRYPOINT), *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=timeout,
        input=stdin,
        env=merged,
        check=False,
    )


def _write(tmp_path: Path, source: str, name: str = "caso.lx") -> Path:
    path = tmp_path / name
    path.write_text(source, encoding="utf-8")
    return path


def _binaries(cache: Path) -> dict[Path, int]:
    """Binários de `run` no cache com `mtime_ns` (prova de que não houve rebuild).

    Só `run/`: as unidades de runtime têm cache próprio na mesma raiz.
    """
    found: dict[Path, int] = {}
    base = cache / "run"
    if not base.is_dir():
        return found
    for path in base.rglob("*"):
        if path.is_file() and not path.name.startswith("."):
            found[path] = path.stat().st_mtime_ns
    return found


def _annotated(tmp_path: Path, value: int = 3) -> Path:
    return _write(
        tmp_path,
        f"""fn soma(a: Int, b: Int) -> Int {{
  return a + b
}}
print(soma({value}, 4))
""",
    )


# -- caminho padrão e cache ------------------------------------------------


def test_run_compila_e_executa_por_padrao(tmp_path: Path, cache: Path) -> None:
    script = _annotated(tmp_path)

    result = _run(["run", str(script)], cache=cache)

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"
    assert _binaries(cache), "o run padrão não deixou binário no cache"


def test_cache_hit_nao_recompila(tmp_path: Path, cache: Path) -> None:
    script = _annotated(tmp_path)
    first = _run(["run", str(script)], cache=cache)
    assert first.returncode == 0, first.stderr
    snapshot = _binaries(cache)
    assert snapshot

    second = _run(["run", str(script)], cache=cache)

    assert second.returncode == 0, second.stderr
    assert second.stdout == first.stdout
    assert _binaries(cache) == snapshot, "o hit reescreveu o binário"


def test_cache_invalida_quando_a_fonte_muda(tmp_path: Path, cache: Path) -> None:
    script = _annotated(tmp_path)
    assert _run(["run", str(script)], cache=cache).stdout == "7\n"

    script.write_text(
        "fn soma(a: Int, b: Int) -> Int {\n  return a + b\n}\nprint(soma(10, 4))\n",
        encoding="utf-8",
    )
    result = _run(["run", str(script)], cache=cache)

    assert result.returncode == 0, result.stderr
    assert result.stdout == "14\n"


def test_cache_invalida_quando_um_modulo_muda(tmp_path: Path, cache: Path) -> None:
    module = _write(tmp_path, "fn valor() -> Int { return 1 }\n", "dep.lx")
    entry = _write(
        tmp_path,
        "import dep\nprint(dep.valor())\n",
        "main.lx",
    )
    first = _run(["run", str(entry)], cache=cache)
    assert first.returncode == 0, first.stderr
    assert first.stdout == "1\n"

    module.write_text("fn valor() -> Int { return 2 }\n", encoding="utf-8")
    second = _run(["run", str(entry)], cache=cache)

    assert second.returncode == 0, second.stderr
    assert second.stdout == "2\n"


def test_no_cache_nao_escreve_no_cache(tmp_path: Path, cache: Path) -> None:
    script = _annotated(tmp_path)

    first = _run(["run", "--no-cache", str(script)], cache=cache)
    second = _run(["run", "--no-cache", str(script)], cache=cache)

    assert first.returncode == second.returncode == 0
    assert first.stdout == second.stdout == "7\n"
    assert _binaries(cache) == {}, "com --no-cache nenhum binário pode ficar no cache"


def test_flag_de_build_muda_a_chave(tmp_path: Path, cache: Path) -> None:
    script = _annotated(tmp_path)

    assert _run(["run", str(script)], cache=cache).returncode == 0
    default = len(_binaries(cache))
    assert default == 1

    assert _run(["run", "--max-heap", "128M", str(script)], cache=cache).returncode == 0
    assert len(_binaries(cache)) == 2, "--max-heap precisa gerar outra entrada"


# -- aceitação e flags que voltam ao tree-walk ------------------------------


def test_sem_anotacao_recusa_com_dica(tmp_path: Path, cache: Path) -> None:
    script = _write(
        tmp_path,
        "fn soma(a, b) {\n  return a + b\n}\nprint(soma(1, 2))\n",
    )

    strict = _run(["run", str(script)], cache=cache)

    assert strict.returncode == 65
    assert "E3004" in strict.stderr
    assert "--engine=tree" in strict.stderr

    interpreted = _run(["run", "--engine=tree", str(script)], cache=cache)
    assert interpreted.returncode == 0
    assert interpreted.stdout == "3\n"


def test_json_roda_no_nativo(tmp_path: Path, cache: Path) -> None:
    """`--json` agora compila no nativo (ADR-0169); o THIR fica no `--engine=thir`."""
    script = _write(
        tmp_path, "fn soma(a: Int, b: Int) -> Int {\n  return a + b\n}\nprint(soma(1, 2))\n"
    )

    result = _run(["run", "--json", str(script)], cache=cache)
    tree = _run(["run", "--engine=tree", "--json", str(script)], cache=cache)

    assert result.returncode == 0, result.stderr
    assert tree.returncode == 0, tree.stderr
    assert result.stdout == "3\n"
    native_payload = json.loads(result.stderr)
    tree_payload = json.loads(tree.stderr)
    assert native_payload["schema_version"] == 2
    assert native_payload["engine"] == "native"
    assert tree_payload["engine"] == "tree"
    assert native_payload["success"] is True
    assert _binaries(cache)


def test_sandbox_no_nativo_usa_a_mesma_mensagem(tmp_path: Path, cache: Path) -> None:
    script = _write(tmp_path, 'print(fs.exists("."))\n')

    plain = _run(["run", str(script)], cache=cache)
    sandboxed = _run(["run", "--sandbox", str(script)], cache=cache)
    tree = _run(["run", "--engine=tree", "--sandbox", str(script)], cache=cache)

    assert plain.returncode == 0
    assert plain.stdout == "true\n"
    assert sandboxed.returncode == tree.returncode == 70
    assert sandboxed.stderr == tree.stderr
    assert "not available in sandbox mode" in sandboxed.stderr
    # O perfil de build entra na chave: os dois binários convivem no cache.
    assert len(_binaries(cache)) >= 2


def test_stdin_no_nativo(tmp_path: Path, cache: Path) -> None:
    source = "fn soma(a: Int, b: Int) -> Int {\n  return a + b\n}\nprint(soma(1, 2))\n"

    result = _run(["run", "--stdin", "--file-name", "demo.lx"], cache=cache, stdin=source)
    tree = _run(
        ["run", "--engine=tree", "--stdin", "--file-name", "demo.lx"],
        cache=cache,
        stdin=source,
    )

    second = _run(["run", "--stdin", "--file-name", "demo.lx"], cache=cache, stdin="print(4)\n")

    assert result.returncode == tree.returncode == 0
    assert result.stdout == tree.stdout == "3\n"
    assert second.returncode == 0
    assert second.stdout == "4\n"
    assert _binaries(cache)


def test_json_nativo_paridade_de_nucleo_com_tree_e_thir(tmp_path: Path, cache: Path) -> None:
    script = _write(
        tmp_path,
        "fn f(n: Int) -> Float {\n"
        "  if n == 0 { return 1 / 0 }\n"
        "  return g(n - 1)\n"
        "}\n"
        "fn g(n: Int) -> Float {\n"
        "  return f(n)\n"
        "}\n"
        "print(f(3))\n",
    )

    runs = {
        engine: _run(["run", f"--engine={engine}", "--json", str(script)], cache=cache)
        for engine in ("tree", "thir", "native")
    }

    def core(payload: dict[str, object]) -> list[tuple[object, ...]]:
        diagnostics = payload["diagnostics"]
        assert isinstance(diagnostics, list)
        result: list[tuple[object, ...]] = []
        for item in diagnostics:
            assert isinstance(item, dict)
            span = item["span"] or {}
            start = span.get("start") or {}
            result.append(
                (
                    item["code"],
                    item["phase"],
                    item["message"],
                    span.get("file"),
                    start.get("line"),
                    start.get("column"),
                    item["trace"],
                )
            )
        return result

    payloads = {engine: json.loads(run.stderr) for engine, run in runs.items()}
    assert {payload["engine"] for payload in payloads.values()} == {"tree", "thir", "native"}
    assert core(payloads["native"]) == core(payloads["tree"]) == core(payloads["thir"])


def test_json_nativo_com_json_out_e_erro_de_runtime(tmp_path: Path, cache: Path) -> None:
    script = _write(tmp_path, "print(1 / 0)\n")
    envelope = tmp_path / "envelope.json"

    result = _run(["run", "--json", "--json-out", str(envelope), str(script)], cache=cache)

    assert result.returncode == 70
    assert result.stdout == ""
    assert result.stderr == ""
    payload = json.loads(envelope.read_text(encoding="utf-8"))
    assert payload["engine"] == "native"
    assert payload["diagnostics"][0]["code"] == "R1002"


def test_lacuna_pending_recusa_declarada(cache: Path) -> None:
    # A S7c emite `bytes_method_value` no C, mas `run` ainda usa o lowering Python
    # congelado, que recusa o caso; a recusa declarada continua sendo o contrato.
    case = ROOT / "tests" / "cases" / "bytes" / "bytes_method_value.lx"

    strict = _run(["run", str(case)], cache=cache)

    assert strict.returncode == 65
    assert "not supported by the backend yet" in strict.stderr


# -- paridade de canais ----------------------------------------------------

PARITY_CASES = {
    "sucesso": ("print(1 + 2)\n", None, None),
    "erro-de-runtime": (
        "fn boom(x: Int) -> Int {\n  return x // 0\n}\nprint(boom(1))\n",
        None,
        None,
    ),
    "entry-err": (
        'fn main() -> Result[Nil, String] {\n  return Result.Err("boom")\n}\n',
        None,
        None,
    ),
    "args-e-stdin": (
        "print(args())\nprint(io.readAll())\n",
        "x y",
        "hello\n",
    ),
}


@pytest.mark.parametrize("name", sorted(PARITY_CASES))
def test_paridade_de_canais_com_o_interpretador(name: str, tmp_path: Path, cache: Path) -> None:
    source, script_args, stdin = PARITY_CASES[name]
    script = _write(tmp_path, source)
    arguments = ["run", str(script)]
    if script_args:
        arguments.extend(["--", script_args])
    interpreted = ["run", "--engine=tree", str(script)]
    if script_args:
        interpreted.extend(["--", script_args])

    compiled = _run(arguments, cache=cache, stdin=stdin)
    oracle = _run(interpreted, cache=cache, stdin=stdin)

    assert compiled.returncode == oracle.returncode
    assert compiled.stdout == oracle.stdout
    assert compiled.stderr == oracle.stderr


def test_warnings_nao_vazam_no_aot(tmp_path: Path, cache: Path) -> None:
    """`run` não emite warnings: o stderr tem que bater com o interpretador (I1)."""
    script = _write(
        tmp_path,
        "fn f() -> Int {\n  val unused = 1\n  return 2\n}\nprint(f())\n",
    )

    compiled = _run(["run", str(script)], cache=cache)
    oracle = _run(["run", "--engine=tree", str(script)], cache=cache)
    strict = _run(["run", "-Werror", str(script)], cache=cache)

    assert compiled.returncode == oracle.returncode == 0
    assert compiled.stdout == oracle.stdout == "2\n"
    assert compiled.stderr == oracle.stderr == ""
    assert strict.returncode == 0 and strict.stderr == ""


def test_debug_muda_a_aceitacao_e_a_chave(tmp_path: Path, cache: Path) -> None:
    script = _write(tmp_path, "print(9223372036854775807 + 1)\n")

    wrapped = _run(["run", str(script)], cache=cache)
    checked = _run(["run", "--debug", str(script)], cache=cache)
    oracle = _run(["run", "--engine=tree", "--debug", str(script)], cache=cache)

    assert wrapped.returncode == 0
    assert wrapped.stdout.strip() == "-9223372036854775808"
    assert checked.returncode == 70
    assert "Integer overflow." in checked.stderr
    assert checked.returncode == oracle.returncode
    assert checked.stderr == oracle.stderr


def test_cc_invalido_recusa_com_e4004(tmp_path: Path, cache: Path) -> None:
    script = _annotated(tmp_path)

    result = _run(
        ["run", "--no-cache", str(script)],
        cache=cache,
        env={"CC": str(tmp_path / "nao-existe")},
    )

    assert result.returncode == 65
    assert "E4004" in result.stderr
    assert "cannot run" in result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.timeout(600)
@pytest.mark.skipif(sys.platform == "win32", reason="SIGINT/POSIX")
def test_sigint_sai_130_nos_dois_motores(tmp_path: Path, cache: Path) -> None:
    # Aquece as unidades de runtime com um programa trivial: o build frio do runtime
    # passa de 60 s sob xdist e faria o `select` do teste estourar antes do programa
    # chegar a executar. O programa do teste em si continua barato depois disso.
    warm = _write(tmp_path, 'print("warm")\n', name="warm.lx")
    _run(["run", str(warm)], cache=cache, timeout=300)

    # `io.writeErr` chega sem buffer: a linha "ready" prova que o programa já está
    # executando (build/parse concluídos) quando o SIGINT chega — sem `sleep` corrido.
    script = _write(tmp_path, 'io.writeErr("ready\\n")\nwhile (true) {\n}\n')
    environment = _environment(cache)

    for arguments in (["run", str(script)], ["run", "--engine=tree", str(script)]):
        process = _spawn(arguments, environment)
        assert process.stderr is not None
        ready, _, _ = select.select([process.stderr], [], [], 240)
        if not ready:
            process.kill()
            process.communicate()
            pytest.fail(f"{arguments}: o programa não chegou a executar em 60 s")
        assert process.stderr.readline() == "ready\n"

        # Um runner carregado pode perder o primeiro SIGINT (janela de startup ou
        # máscara herdada); o contrato é a saída 130, não "o primeiro sinal basta".
        # No `run` nativo, o binário pode ficar vivo numa sessão própria segurando os
        # pipes herdados; quando o CLI já saiu, fechamos as pontas em vez de esperar
        # EOF para sempre (o `communicate()` sem timeout era o hang do CI).
        stderr = ""
        exited = False
        for _attempt in range(5):
            process.send_signal(signal.SIGINT)
            try:
                _stdout, stderr = process.communicate(timeout=5)
                exited = True
                break
            except subprocess.TimeoutExpired:
                if process.poll() is not None:
                    exited = True
                    break
                continue
        if not exited:
            process.kill()
        process.wait(timeout=10)
        for stream in (process.stdout, process.stderr):
            if stream is not None:
                stream.close()
        if process.returncode != 130:
            pytest.fail(f"{arguments}: SIGINT não encerrou o CLI (rc={process.returncode})")
        assert "KeyboardInterrupt" not in stderr


def test_default_de_interface_com_corpo_vazio(tmp_path: Path, cache: Path) -> None:
    """Regressão do converge: `fn m() {}` é default no-op, não assinatura.

    Antes de `TFunction.abstract`, o lowering tratava corpo vazio como assinatura e o
    programa (check-limpo) morria com `E4002` só no motor nativo.
    """
    script = _write(
        tmp_path,
        "interface Named {\n"
        "  fn greet() -> Nil {}\n"
        "}\n"
        "class A implements Named {}\n"
        "A().greet()\n"
        'print("ok")\n',
    )

    interpreted = _run(["run", "--engine=tree", str(script)], cache=cache)
    compiled = _run(["run", str(script)], cache=cache)

    assert compiled.returncode == 0, compiled.stderr
    assert (compiled.stdout, compiled.stderr) == (interpreted.stdout, interpreted.stderr)
    assert compiled.stdout == "ok\n"


def test_timeout_mata_o_binario_com_124(tmp_path: Path, cache: Path) -> None:
    script = _write(tmp_path, "while (true) {\n}\n")

    result = _run(["run", "--timeout", "300", str(script)], cache=cache)

    assert result.returncode == 124
    assert "Execution timed out after 300 ms." in result.stderr


def test_sem_toolchain_recusa_com_dica(tmp_path: Path, cache: Path) -> None:
    script = _annotated(tmp_path)
    empty = tmp_path / "sem-cc"
    empty.mkdir()

    result = _run(["run", "--no-cache", str(script)], cache=cache, env={"PATH": str(empty)})

    # Sem `cc` no PATH o build falha, mas a mensagem é acionável (E4004 + hint),
    # nunca um traceback nem "internal lowering error".
    assert result.returncode == 65
    assert "E4004" in result.stderr
    assert "--engine=tree" in result.stderr
    assert "Traceback" not in result.stderr
    assert "internal lowering error" not in result.stderr


def test_determinismo_do_run_aot(tmp_path: Path, cache: Path) -> None:
    script = _write(tmp_path, "print(1 + 2)\n")

    first = _run(["run", str(script)], cache=cache, env={"PYTHONHASHSEED": "1"})
    second = _run(["run", str(script)], cache=cache, env={"PYTHONHASHSEED": "2"})

    assert first.returncode == second.returncode == 0
    assert first.stdout == second.stdout == "3\n"
    assert str(cache) not in first.stdout + first.stderr


@pytest.mark.parametrize(
    "source",
    [
        'print(fs.exists("."))',
        'io.readFile("README.md")',
        'io.writeFile("x", "y")',
        'process.spawn(["true"])',
        "term.size()",
    ],
)
def test_sandbox_no_nativo_nega_as_mesmas_primitivas(
    source: str, tmp_path: Path, cache: Path
) -> None:
    script = _write(tmp_path, source + "\n")
    name = source.removeprefix("print(").split("(")[0]

    runs = {
        engine: _run(["run", f"--engine={engine}", "--sandbox", str(script)], cache=cache)
        for engine in ("tree", "thir", "native")
    }

    assert {run.returncode for run in runs.values()} == {70}
    assert runs["native"].stderr == runs["tree"].stderr == runs["thir"].stderr
    assert f"{name}() is not available in sandbox mode." in runs["native"].stderr


def test_short_e_cor_juntos_nao_colorem_o_runtime(tmp_path: Path, cache: Path) -> None:
    script = _write(tmp_path, "print(1 / 0)\n")

    runs = {
        engine: _run(
            [
                "run",
                f"--engine={engine}",
                "--error-format=short",
                "--color=always",
                str(script),
            ],
            cache=cache,
        )
        for engine in ("tree", "thir", "native")
    }

    assert {run.returncode for run in runs.values()} == {70}
    assert runs["native"].stderr == runs["tree"].stderr == runs["thir"].stderr
    assert "\x1b[" not in runs["native"].stderr


def test_sem_toolchain_json_emite_e4004(tmp_path: Path, cache: Path) -> None:
    script = _annotated(tmp_path)
    empty = tmp_path / "sem-cc-json"
    empty.mkdir()

    result = _run(
        ["run", "--no-cache", "--json", str(script)], cache=cache, env={"PATH": str(empty)}
    )

    assert result.returncode == 65
    payload = json.loads(result.stderr)
    assert payload["engine"] == "native"
    assert payload["diagnostics"][0]["code"] == "E4004"
    assert "--engine=tree" not in result.stderr


def test_json_lines_nativo_emite_start_diagnostico_e_summary(tmp_path: Path, cache: Path) -> None:
    script = _write(tmp_path, "print(1 / 0)\n")

    result = _run(["run", "--json-lines", str(script)], cache=cache)

    assert result.returncode == 70
    events = [json.loads(line) for line in result.stderr.splitlines()]
    assert [event["event"] for event in events] == ["start", "diagnostic", "summary"]
    assert events[1]["code"] == "R1002"
    assert events[2]["engine"] == "native"


@pytest.mark.parametrize("flag", ["--error-format=short", "--color=always"])
def test_short_e_cor_nativos_batem_com_tree_e_thir(flag: str, tmp_path: Path, cache: Path) -> None:
    script = _write(tmp_path, "print(1 / 0)\n")

    runs = {
        engine: _run(["run", f"--engine={engine}", flag, str(script)], cache=cache)
        for engine in ("tree", "thir", "native")
    }

    assert {run.returncode for run in runs.values()} == {70}
    assert runs["native"].stderr == runs["tree"].stderr == runs["thir"].stderr
    assert "\x1b[" not in runs["native"].stderr


@pytest.mark.parametrize(
    ("source", "code"),
    [
        ('fn f() -> Nil {\n  raise Exception("boom")\n}\nf()\n', "R1010"),
        ('fn main() -> Result[Int, String] {\n  return Result.Err("boom")\n}\n', "R1016"),
        ('fn main() -> Result[Int, String] {\n  return Result.Err("")\n}\n', "R1016"),
    ],
)
def test_json_nativo_r1010_r1016_batem_com_o_tree(
    source: str, code: str, tmp_path: Path, cache: Path
) -> None:
    script = _write(tmp_path, source)

    native = _run(["run", "--json", str(script)], cache=cache)
    tree = _run(["run", "--engine=tree", "--json", str(script)], cache=cache)

    assert native.returncode == tree.returncode == 70
    native_payload = json.loads(native.stderr)
    tree_payload = json.loads(tree.stderr)
    native_diagnostic = native_payload["diagnostics"][0]
    tree_diagnostic = tree_payload["diagnostics"][0]

    def span_core(span: object) -> tuple[object, object, object] | None:
        if not isinstance(span, dict):
            return None
        start = span.get("start") or {}
        assert isinstance(start, dict)
        return (span.get("file"), start.get("line"), start.get("column"))

    assert native_diagnostic["code"] == tree_diagnostic["code"] == code
    assert native_diagnostic["message"] == tree_diagnostic["message"]
    assert span_core(native_diagnostic["span"]) == span_core(tree_diagnostic["span"])
    assert native_diagnostic["trace"] == tree_diagnostic["trace"]


def test_json_nativo_os_exit_emite_envelope_vazio(tmp_path: Path, cache: Path) -> None:
    script = _write(tmp_path, "os.exit(65)\n")

    result = _run(["run", "--json", str(script)], cache=cache)

    assert result.returncode == 65
    payload = json.loads(result.stderr)
    assert payload["engine"] == "native"
    assert payload["diagnostics"] == []


@pytest.mark.parametrize("file_name", ["demo.lx", None])
def test_stdin_nativo_usa_o_display_path(
    file_name: str | None, tmp_path: Path, cache: Path
) -> None:
    source = "print(1 / 0)\n"
    arguments = ["run", "--stdin", "--json"]
    if file_name is not None:
        arguments += ["--file-name", file_name]

    native = _run([*arguments], cache=cache, stdin=source)
    tree = _run(["run", "--engine=tree", *arguments[1:]], cache=cache, stdin=source)

    assert native.returncode == tree.returncode == 70
    native_span = json.loads(native.stderr)["diagnostics"][0]["span"]
    tree_span = json.loads(tree.stderr)["diagnostics"][0]["span"]
    assert native_span["file"] == tree_span["file"] == (file_name or "<stdin>")
    assert native_span["start"]["line"] == tree_span["start"]["line"] == 1
    assert native_span["start"]["column"] == tree_span["start"]["column"]


def test_json_nativo_oom_emite_r1000(tmp_path: Path, cache: Path) -> None:
    script = _write(tmp_path, "var xs: List[Int] = []\nwhile (true) {\n  xs.push(1)\n}\n")

    result = _run(["run", "--json", "--max-heap", "32M", str(script)], cache=cache, timeout=120)

    assert result.returncode == 70
    payload = json.loads(result.stderr)
    diagnostic = payload["diagnostics"][0]
    assert diagnostic["code"] == "R1000"
    assert diagnostic["message"] == "Out of memory."
    assert payload["engine"] == "native"


def test_json_nativo_r1015_bate_com_o_tree(cache: Path) -> None:
    case = ROOT / "tests" / "cases" / "stack_overflow.lx"

    native = _run(["run", "--json", str(case)], cache=cache, timeout=120)
    tree = _run(["run", "--engine=tree", "--json", str(case)], cache=cache, timeout=120)

    assert native.returncode == tree.returncode == 70
    native_diagnostic = json.loads(native.stderr)["diagnostics"][0]
    tree_diagnostic = json.loads(tree.stderr)["diagnostics"][0]
    assert native_diagnostic["code"] == tree_diagnostic["code"] == "R1015"
    assert native_diagnostic["message"] == tree_diagnostic["message"] == "Stack overflow."
    assert native_diagnostic["trace"] == tree_diagnostic["trace"]
    assert native_diagnostic["span"]["start"]["line"] == tree_diagnostic["span"]["start"]["line"]


def test_json_nativo_escapa_aspas_newline_e_barra(tmp_path: Path, cache: Path) -> None:
    script = _write(
        tmp_path,
        'fn f() -> Nil {\n  raise Exception("a\\"b\\nc\\td\\\\e")\n}\nf()\n',
    )

    native = _run(["run", "--json", str(script)], cache=cache, timeout=120)
    tree = _run(["run", "--engine=tree", "--json", str(script)], cache=cache, timeout=120)

    assert native.returncode == tree.returncode == 70
    native_message = json.loads(native.stderr)["diagnostics"][0]["message"]
    tree_message = json.loads(tree.stderr)["diagnostics"][0]["message"]
    assert native_message == tree_message
    assert '"' in native_message and "\n" in native_message and "\t" in native_message


def test_json_nativo_timeout_emite_c0001(tmp_path: Path, cache: Path) -> None:
    script = _write(tmp_path, "while (true) {}\n")

    result = _run(["run", "--json", "--timeout=50", str(script)], cache=cache, timeout=60)

    assert result.returncode == 124
    payload = json.loads(result.stderr)
    assert payload["engine"] == "native"
    assert payload["diagnostics"][0]["code"] == "C0001"
