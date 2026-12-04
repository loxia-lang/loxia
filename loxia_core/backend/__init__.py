# SPDX-License-Identifier: MIT OR Apache-2.0
"""Backend nativo (LLVM) — contrato em [ADR-0031](../../docs/adr/0031-backend-nativo.md).

O backend é o motor padrão do `run` (ADR-0149), mas nada aqui é importado no caminho do
interpretador/oráculo: `llvmlite` só é exigido quando o programa é compilado (`run` sem
`--engine`, `build --emit`).
"""
