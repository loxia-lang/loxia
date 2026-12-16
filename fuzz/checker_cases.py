# SPDX-License-Identifier: MIT OR Apache-2.0
"""Casos e oráculos compartilhados do fuzz do checker (CHK-HRD.7, #533).

`fuzz/fuzz_checker.py` envolve este módulo em `atheris.instrument_imports()` para o
alvo coverage-guided; `tests/test_fuzz_checker.py` importa as mesmas funções sem
depender de `atheris`.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from loxia.engine import Loxia
from loxia_core.diagnostics.error_reporter import ErrorReporter
from loxia_core.frontend.scanner import Scanner
from loxia_core.frontend.token_type import TokenType

_TYPES = ("Int", "Bool", "String")
_STRING_LITERALS = ('"a"', '"b"', '"lox"', '""')
_MAX_DEPTH = 2

# Programa-sementes de mutação. Todos passam no `--check` estrito; os tokens
# preservam construções que o checker analisa (funções, classes, listas, laços).
SEED_PROGRAMS: tuple[str, ...] = (
    """
    fn soma(a: Int, b: Int) -> Int {
      return (a + b);
    }
    val total: Int = soma(1, 2);
    print(total);
    """,
    """
    class Ponto {
      var x: Int;
      var y: Int;

      fn init(x: Int, y: Int) {
        this.x = x;
        this.y = y;
      }

      fn soma() -> Int {
        return (this.x + this.y);
      }
    }
    val ponto: Ponto = Ponto(1, 2);
    print(ponto.soma());
    """,
    """
    val numeros: List[Int] = [1, 2, 3];
    var total: Int = 0;
    for numero in numeros {
      total = total + numero;
    }
    print(total);
    """,
    """
    fn escolhe(condicao: Bool) -> Int {
      if condicao {
        return 1;
      } else {
        return 2;
      }
    }
    print(escolhe(true));
    """,
)

_TOKENS = (
    "1",
    "1.5",
    '"x"',
    '"${x}"',
    "true",
    "false",
    "nil",
    "x",
    "print",
    "if",
    "else",
    "elif",
    "while",
    "for",
    "in",
    "fn",
    "val",
    "var",
    "class",
    "this",
    "super",
    "return",
    "import",
    "from",
    "as",
    "match",
    "enum",
    "interface",
    "type",
    "try",
    "except",
    "finally",
    "raise",
    "not",
    "and",
    "or",
    "is",
    "+",
    "-",
    "*",
    "/",
    "//",
    "%",
    "**",
    "==",
    "!=",
    "<",
    ">",
    "<=",
    ">=",
    "..",
    "?",
    "??",
    "?.",
    "=>",
    "=",
    "(",
    ")",
    "{",
    "}",
    "[",
    "]",
    ",",
    ".",
    ":",
    ";",
    "\n",
    "_",
)


@dataclass(frozen=True)
class _FunctionSignature:
    name: str
    params: tuple[str, ...]
    result: str


def _literal(rng: random.Random, ty: str) -> str:
    if ty == "Int":
        return str(rng.randint(-9, 9))
    if ty == "Bool":
        return rng.choice(("true", "false"))
    return rng.choice(_STRING_LITERALS)


def _expression(
    rng: random.Random,
    ty: str,
    env: list[tuple[str, str]],
    functions: list[_FunctionSignature],
    depth: int,
) -> str:
    variables = [name for name, variable_ty in env if variable_ty == ty]
    choices = ["literal"]
    if variables:
        choices.append("variable")
    if depth > 0:
        if ty == "Int":
            choices.extend(("add", "sub", "mul", "neg"))
        elif ty == "Bool":
            choices.extend(("eq", "ne", "lt", "and", "or"))
        else:
            choices.append("concat")
        if any(function.result == ty for function in functions):
            choices.append("call")

    kind = rng.choice(choices)
    if kind == "literal":
        return _literal(rng, ty)
    if kind == "variable":
        return rng.choice(variables)
    if kind == "call":
        candidates = [function for function in functions if function.result == ty]
        function = rng.choice(candidates)
        arguments = ", ".join(
            _expression(rng, param, env, functions, depth - 1) for param in function.params
        )
        return f"{function.name}({arguments})"
    if kind == "neg":
        return f"(-{_expression(rng, 'Int', env, functions, depth - 1)})"
    if kind == "add":
        left = _expression(rng, "Int", env, functions, depth - 1)
        right = _expression(rng, "Int", env, functions, depth - 1)
        return f"({left} + {right})"
    if kind == "sub":
        left = _expression(rng, "Int", env, functions, depth - 1)
        right = _expression(rng, "Int", env, functions, depth - 1)
        return f"({left} - {right})"
    if kind == "mul":
        left = _expression(rng, "Int", env, functions, depth - 1)
        right = _expression(rng, "Int", env, functions, depth - 1)
        return f"({left} * {right})"
    if kind == "lt":
        left = _expression(rng, "Int", env, functions, depth - 1)
        right = _expression(rng, "Int", env, functions, depth - 1)
        return f"({left} < {right})"
    if kind in {"and", "or"}:
        operator = "and" if kind == "and" else "or"
        left = _expression(rng, "Bool", env, functions, depth - 1)
        right = _expression(rng, "Bool", env, functions, depth - 1)
        return f"({left} {operator} {right})"
    if kind == "concat":
        left = _expression(rng, "String", env, functions, depth - 1)
        right = _expression(rng, "String", env, functions, depth - 1)
        return f"({left} + {right})"
    # `eq`/`ne`: os dois lados têm o mesmo tipo, escolhido entre os primitivos.
    operand_type = rng.choice(_TYPES)
    left = _expression(rng, operand_type, env, functions, depth - 1)
    right = _expression(rng, operand_type, env, functions, depth - 1)
    operator = "==" if kind == "eq" else "!="
    return f"({left} {operator} {right})"


def generate_well_typed_program(rng: random.Random) -> str:
    """Gera um programa anotado e total que o `--check` estrito deve aceitar."""
    env: list[tuple[str, str]] = []
    functions: list[_FunctionSignature] = []
    lines: list[str] = []
    for index in range(rng.randint(1, 5)):
        kind = rng.choice(("val", "fn", "print"))
        if kind == "val":
            ty = rng.choice(_TYPES)
            name = f"v{index}"
            expression = _expression(rng, ty, env, functions, _MAX_DEPTH)
            lines.append(f"val {name}: {ty} = {expression};")
            env.append((name, ty))
        elif kind == "fn":
            param_types = tuple(rng.choice(_TYPES) for _ in range(rng.randint(0, 2)))
            result = rng.choice(_TYPES)
            name = f"f{index}"
            body_env = [
                *env,
                *(("p" + str(position), param) for position, param in enumerate(param_types)),
            ]
            body = _expression(rng, result, body_env, functions, _MAX_DEPTH)
            params = ", ".join(
                f"p{position}: {param}" for position, param in enumerate(param_types)
            )
            lines.append(f"fn {name}({params}) -> {result} {{\n  return {body};\n}}")
            functions.append(_FunctionSignature(name, param_types, result))
        else:
            ty = rng.choice(_TYPES)
            expression = _expression(rng, ty, env, functions, _MAX_DEPTH)
            lines.append(f"print({expression});")
    return "\n".join(lines)


def mutate_tokens(source: str, rng: random.Random) -> str:
    """Aplica mutações de inserção/remoção/substituição/duplicação/permuta a tokens."""
    reporter = ErrorReporter()
    tokens = Scanner(source, reporter).scan_tokens()
    lexemes = [token.lexeme for token in tokens if token.type is not TokenType.EOF]
    for _ in range(rng.randint(1, 6)):
        if not lexemes:
            lexemes.append(rng.choice(_TOKENS))
            continue
        kind = rng.randrange(5)
        index = rng.randrange(len(lexemes))
        if kind == 0:
            lexemes.insert(index, rng.choice(_TOKENS))
        elif kind == 1:
            lexemes.pop(index)
        elif kind == 2:
            lexemes[index] = rng.choice(_TOKENS)
        elif kind == 3:
            lexemes.insert(index, lexemes[index])
        else:
            other = rng.randrange(len(lexemes))
            lexemes[index], lexemes[other] = lexemes[other], lexemes[index]
    return " ".join(lexemes)


def check_program(source: str) -> Loxia:
    """Roda o caminho estrito do CLI (parse -> resolver -> checker) sem emitir saída."""
    lox = Loxia()
    lox.check(source, emit=False)
    return lox
