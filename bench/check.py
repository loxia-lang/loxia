# SPDX-License-Identifier: MIT OR Apache-2.0
"""Harness de benchmark do `--check` (CHK-HRD.8, issue #522).

Uso:
    uv run python bench/check.py                 # mede e compara com check_baseline.json
    uv run python bench/check.py --update        # regrava o baseline (intencional)
    uv run python bench/check.py --repeat 7 --tolerance 1.35
    uv run python bench/check.py --json

Por que medir o processo inteiro: o alvo é o CLI real (`main.py --check arquivo.lx`),
então o tempo inclui boot do Python (~40 ms). O caso sintético é gerado em runtime
(1500 funções, determinístico) para exercitar união/join/flow/coleções/classes sem
versionar um arquivo grande; ele deve custar bem acima do boot (~0,5 s ou mais).
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import cast

ROOT = Path(__file__).resolve().parents[1]
BASELINE_PATH = Path(__file__).resolve().parent / "check_baseline.json"
ENTRYPOINT = ROOT / "main.py"

DEFAULT_REPEAT = 5
DEFAULT_TOLERANCE = 1.35
DEFAULT_FUNCTIONS = 1500
DEFAULT_CLASSES = 16
CASE_NAME = "synthetic_1500"
TIMEOUT_SECONDS = 120


@dataclass(frozen=True)
class Measurement:
    name: str
    median_ms: float
    min_ms: float


def generate_source(function_count: int = DEFAULT_FUNCTIONS) -> str:
    """Gera o caso sintético do `--check`, determinístico byte a byte.

    `function_count` é a quantidade de funções de topo (default 1500); cada uma
    cai num de cinco corpos que exercitam fluxo (`if`/`else`, `while`), `val`/`var`,
    união com narrowing, opcional, listas/mapas e classes com campos/métodos.
    """
    if function_count < 1:
        raise ValueError("function_count must be >= 1")

    class_count = min(DEFAULT_CLASSES, function_count)
    lines = [
        "# Synthetic --check workload: deterministic, generated in memory.",
        f"# {class_count} classes and {function_count} annotated functions.",
        "",
    ]
    for c in range(class_count):
        lines += [
            f"class BenchRecord{c} {{",
            "  var a: Int = 0",
            "  var b: Int = 0",
            '  var tag: String = "record"',
            "",
            "  fn sum() -> Int {",
            "    return this.a + this.b",
            "  }",
            "",
            "  fn pick(flag: Bool) -> Int {",
            "    if flag {",
            "      return this.a",
            "    } else {",
            "      return this.b",
            "    }",
            "  }",
            "}",
            "",
        ]

    for index in range(function_count):
        kind = index % 5
        name = f"bench_{kind}_{index:04d}"
        if kind == 0:
            lines += [
                f"fn {name}(a: Int, b: Int) -> Int {{",
                "  val total: Int = a + b * 3",
                "  var acc: Int = 0",
                "  if total > 0 {",
                "    acc = total - a",
                "  } else {",
                "    acc = b - total",
                "  }",
                "  var i: Int = 0",
                "  while i < 3 {",
                "    acc = acc + i",
                "    i = i + 1",
                "  }",
                "  return acc",
                "}",
            ]
        elif kind == 1:
            lines += [
                f"fn {name}(flag: Bool, n: Int) -> Int {{",
                "  var value: Int | String = n",
                "  if flag {",
                '    value = "v" + str(n)',
                "  } else {",
                "    value = n + 1",
                "  }",
                "  if value is Int {",
                "    return value + 1",
                "  }",
                "  return len(value)",
                "}",
            ]
        elif kind == 2:
            lines += [
                f"fn {name}(flag: Bool, n: Int) -> Int {{",
                "  var maybe: Int? = nil",
                "  if flag {",
                "    maybe = n",
                "  }",
                "  if maybe == nil {",
                "    return 0",
                "  }",
                "  return maybe + 1",
                "}",
            ]
        elif kind == 3:
            lines += [
                f"fn {name}(a: Int, b: Int) -> Int {{",
                "  val xs: List[Int] = [a, b, a + b, a - b]",
                '  val m: Map[String, Int] = { "a": a, "b": b, "sum": a + b }',
                "  var total: Int = 0",
                "  for item in xs {",
                "    total = total + item",
                "  }",
                '  if m.has("sum") {',
                '    total = total + m["sum"]',
                "  }",
                "  return total",
                "}",
            ]
        else:
            cls = f"BenchRecord{index % class_count}"
            lines += [
                f"fn {name}(flag: Bool, n: Int) -> Int {{",
                f"  val rec: {cls} = {cls}()",
                "  rec.a = n",
                "  rec.b = n + 1",
                "  if flag {",
                "    rec.a = rec.a + rec.b",
                "  } else {",
                "    rec.b = rec.b - rec.a",
                "  }",
                "  return rec.sum() + rec.pick(flag)",
                "}",
            ]
        lines.append("")

    return "\n".join(lines)


def ratio(current_ms: float, baseline_ms: float) -> float:
    if baseline_ms <= 0:
        raise ValueError("baseline must be positive")
    return current_ms / baseline_ms


def classify(ratio_value: float, tolerance: float) -> str:
    if tolerance <= 0:
        raise ValueError("tolerance must be positive")
    if ratio_value > tolerance:
        return "REGRESSÃO"
    if ratio_value < 1.0 / tolerance:
        return "mais rápido"
    return "ok"


def compare(
    measurement: Measurement,
    baseline: dict[str, float],
    tolerance: float,
) -> tuple[float | None, str]:
    reference = baseline.get(measurement.name)
    if reference is None:
        return None, "sem baseline"
    ratio_value = ratio(measurement.median_ms, reference)
    return ratio_value, classify(ratio_value, tolerance)


def result_payload(
    measurement: Measurement,
    baseline: dict[str, float],
    tolerance: float,
) -> dict[str, object]:
    reference = baseline.get(measurement.name)
    ratio_value, status = compare(measurement, baseline, tolerance)
    return {
        "caso": measurement.name,
        "mediana_ms": round(measurement.median_ms, 2),
        "minimo_ms": round(measurement.min_ms, 2),
        "baseline_ms": round(reference, 2) if reference is not None else None,
        "razao": round(ratio_value, 4) if ratio_value is not None else None,
        "tolerancia": tolerance,
        "status": status,
    }


def _updated_payload(measurement: Measurement, tolerance: float) -> dict[str, object]:
    return {
        "caso": measurement.name,
        "mediana_ms": round(measurement.median_ms, 2),
        "minimo_ms": round(measurement.min_ms, 2),
        "baseline_ms": round(measurement.median_ms, 2),
        "razao": 1.0,
        "tolerancia": tolerance,
        "status": "baseline atualizado",
    }


def run_once(path: Path) -> float:
    return _run_timed(
        [sys.executable, str(ENTRYPOINT), "--check", str(path)],
        f"caso {path.name}",
    )


def _run_timed(command: list[str], label: str) -> float:
    start = time.perf_counter()
    process = subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )
    elapsed = time.perf_counter() - start

    if process.returncode != 0:
        raise SystemExit(f"{label} falhou (exit {process.returncode}):\n{process.stderr}")
    diagnostics = process.stdout.strip() or process.stderr.strip()
    if diagnostics:
        raise SystemExit(f"{label} emitiu diagnóstico:\n{diagnostics}")

    return elapsed * 1000.0


def measure(
    path: Path,
    repeat: int,
    runner: Callable[[Path], float] = run_once,
    name: str = CASE_NAME,
) -> Measurement:
    if repeat < 1:
        raise ValueError("repeat must be >= 1")
    runner(path)  # aquecimento: cache de página, imports, etc.

    samples = [runner(path) for _ in range(repeat)]
    return Measurement(
        name=name,
        median_ms=statistics.median(samples),
        min_ms=min(samples),
    )


def load_baseline(path: Path = BASELINE_PATH) -> dict[str, float]:
    if not path.exists():
        return {}

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise SystemExit(f"baseline inválido em {path}: {error}") from None
    if not isinstance(raw, dict):
        raise SystemExit(f"baseline inválido em {path}: esperado objeto JSON")
    data = cast(dict[str, object], raw)
    cases = data.get("cases", {})
    if not isinstance(cases, dict):
        raise SystemExit(f"baseline inválido em {path}: `cases` deve ser objeto")
    entries = cast(dict[object, object], cases)

    result: dict[str, float] = {}
    for name, value in entries.items():
        if not isinstance(name, str):
            raise SystemExit(f"baseline inválido em {path}: nome de caso não é string")
        match value:
            case bool():
                raise SystemExit(f"baseline inválido em {path}: {name!r} não é número")
            case int() | float():
                result[name] = float(value)
            case _:
                raise SystemExit(f"baseline inválido em {path}: {name!r} não é número")
    return result


def save_baseline(path: Path, measurement: Measurement, tolerance: float) -> None:
    payload: dict[str, object] = {
        "schema": 1,
        "gerado_em": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "python": platform.python_version(),
        "plataforma": platform.platform(),
        "caso": measurement.name,
        "funcoes": DEFAULT_FUNCTIONS,
        "tolerancia": tolerance,
        "cases": {measurement.name: round(measurement.median_ms, 2)},
    }
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _display_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def print_report(
    measurements: list[Measurement],
    baseline: dict[str, float],
    tolerance: float,
) -> int:
    if not measurements:
        print("nenhum caso", file=sys.stderr)
        return 1

    name_width = max(len(m.name) for m in measurements)
    header = f"{'caso':<{name_width}}  {'mediana':>10}  {'mínimo':>10}  {'vs base':>8}  status"
    print(header)
    print("-" * len(header))

    regressions = 0
    for measurement in measurements:
        ratio_value, status = compare(measurement, baseline, tolerance)
        ratio_text = f"{ratio_value:.2f}x" if ratio_value is not None else "—"
        if status in {"REGRESSÃO", "sem baseline"}:
            regressions += 1
        print(
            f"{measurement.name:<{name_width}}  "
            f"{measurement.median_ms:>8.1f}ms  "
            f"{measurement.min_ms:>8.1f}ms  "
            f"{ratio_text:>8}  {status}"
        )

    if regressions:
        print(
            f"\n{regressions} caso(s) acima da tolerância de {tolerance:.2f}x. "
            "Se a piora for intencional, rode `make bench-check-baseline`."
        )

    return 1 if regressions else 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="bench/check.py", description="Benchmark do --check")
    parser.add_argument("--repeat", type=int, default=DEFAULT_REPEAT, help="medidas do caso")
    parser.add_argument(
        "--tolerance",
        type=float,
        default=DEFAULT_TOLERANCE,
        help="fator máximo aceitável vs baseline (default 1.35)",
    )
    parser.add_argument("--update", action="store_true", help="regrava o baseline (intencional)")
    parser.add_argument("--json", action="store_true", help="imprime resultado em JSON")

    return parser.parse_args(argv)


def main(
    argv: list[str] | None = None,
    *,
    baseline_path: Path = BASELINE_PATH,
    source_factory: Callable[[], str] = generate_source,
    runner: Callable[[Path], float] = run_once,
) -> int:
    args = parse_args(argv)

    if args.repeat < 1:
        print("--repeat deve ser >= 1", file=sys.stderr)
        return 2
    if args.tolerance <= 0:
        print("--tolerance deve ser > 0", file=sys.stderr)
        return 2

    source = source_factory()
    with tempfile.TemporaryDirectory(prefix="lox-bench-check-") as directory:
        path = Path(directory) / f"{CASE_NAME}.lx"
        path.write_text(source, encoding="utf-8")
        measurement = measure(path, args.repeat, runner=runner)

    if args.update:
        save_baseline(baseline_path, measurement, args.tolerance)
        if args.json:
            payload = _updated_payload(measurement, args.tolerance)
            print(json.dumps([payload], indent=2, ensure_ascii=False))
        else:
            print(f"baseline atualizado em {_display_path(baseline_path)}")
        return 0

    baseline = load_baseline(baseline_path)
    if not baseline:
        print(
            "sem baseline: rode com `make bench-check-baseline` para criar",
            file=sys.stderr,
        )

    if args.json:
        payload = result_payload(measurement, baseline, args.tolerance)
        print(json.dumps([payload], indent=2, ensure_ascii=False))
        return 1 if payload["status"] in {"REGRESSÃO", "sem baseline"} else 0

    return print_report([measurement], baseline, args.tolerance)


if __name__ == "__main__":
    raise SystemExit(main())
