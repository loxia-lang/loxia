# SPDX-License-Identifier: MIT OR Apache-2.0
"""Calibração do orçamento de pilha do avaliador THIR (ADR-0163).

O contrato da linguagem é 10.000 chamadas Lox, mas o avaliador é um programa Loxia e cada
chamada Lox custa ~6 frames de host. Este teste compila um probe com a **mesma forma** do
avaliador (6 frames por nível) e prova as duas metades do orçamento:

- com o default do produto (10.000 frames de host), o probe não hospeda 120.000 frames:
  `R1015` — é por isso que o avaliador pede um orçamento próprio;
- com `thir_eval.MAX_CALL_DEPTH`, os mesmos 120.000 frames rodam e saem 0.

A calibração tem duas metades: este probe (120.000 frames de host, a forma do avaliador) e o
diferencial de 10.000 chamadas (`stack_depth_ok.lx`/`stack_overflow.lx`), que fecha a conta
10.000 x 6-10 no G1. O probe falha se o orçamento do host voltar ao default ou se o avaliador
perder a margem.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from loxia import thir_eval
from loxia.engine import Loxia
from loxia_core.execution.limits import MAX_CALL_DEPTH

pytestmark = pytest.mark.backend

ROOT = Path(__file__).resolve().parents[1]

# 6 ativações de host por nível: a forma medida do avaliador (execBlock → execStmt →
# evalExpr → evalCall → userCall → execBlock).
PROBE = """
class Frame {
  val name: String
  val file: String
  var line: Int
  var slots: Map[Int, Any]

  fn init(name: String, file: String, line: Int) {
    this.name = name
    this.file = file
    this.line = line
    this.slots = {}
  }
}

fn execBlock(n: Int) -> Int {
  val frame = Frame("f", "probe.lx", n)
  frame.slots[0] = n
  if n <= 0 {
    return 0
  }
  return execStmt(n - 1)
}

fn execStmt(n: Int) -> Int { return evalExpr(n) }
fn evalExpr(n: Int) -> Int { return evalCall(n) }
fn evalCall(n: Int) -> Int { return userCall(n) }
fn userCall(n: Int) -> Int { return execBlock(n) }

print(execBlock(20000))
"""

_COMPILER = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")
if _COMPILER is None:  # pragma: no cover - ambiente sem cc
    pytestmark = pytest.mark.skip(reason="nenhum compilador C encontrado")


def _build_probe(tmp_path: Path, *, max_call_depth: int) -> Path:
    lox = Loxia(check_on_run=False)
    lox.use_file("probe.lx", module_root=tmp_path)
    output = tmp_path / f"probe-{max_call_depth}"
    assert lox.build(
        PROBE,
        emit="exe",
        output=output,
        stem="probe",
        max_call_depth=max_call_depth,
        warn_unused=False,
    )
    return output


def test_orcamento_do_produto_nao_hospeda_a_forma_do_avaliador(tmp_path: Path) -> None:
    """120.000 frames de host no default (10.000) estouram: R1015, exit 70."""
    binary = _build_probe(tmp_path, max_call_depth=MAX_CALL_DEPTH)
    done = subprocess.run([str(binary)], capture_output=True, text=True, timeout=120)

    assert done.returncode == 70
    assert "R1015" in done.stderr
    assert "Stack overflow." in done.stderr


def test_orcamento_do_avaliador_hospeda_a_forma_do_avaliador(tmp_path: Path) -> None:
    """Com o orçamento do avaliador, os 120.000 frames rodam (margem de ~2x vs 10k Lox)."""
    assert thir_eval.MAX_CALL_DEPTH >= 100_000
    binary = _build_probe(tmp_path, max_call_depth=thir_eval.MAX_CALL_DEPTH)
    done = subprocess.run([str(binary)], capture_output=True, text=True, timeout=120)

    assert done.returncode == 0, done.stderr
    assert done.stdout == "0\n"
