# SPDX-License-Identifier: MIT OR Apache-2.0
"""Casos e oráculos compartilhados do fuzz do checker (CHK-HRD.7, #533).

`fuzz/fuzz_checker.py` envolve este módulo em `atheris.instrument_imports()` para o
alvo coverage-guided; `tests/test_fuzz_checker.py` importa as mesmas funções sem
depender de `atheris`.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from fuzz.cast_cases import (
    CAST_ALIAS_KINDS,
    CAST_CONTAINER_KINDS,
    GENERIC_CAST_POSITIONS,
    GENERIC_CAST_SOURCES,
    NATIVE_MEMBER_NAMES,
    NATIVE_MEMBER_STYLES,
    NATIVE_REFINEMENT_KINDS,
    SPECIAL_GENERATORS,
    generate_cast_alias_program,
    generate_generic_cast_program,
    generate_native_member_program,
    generate_native_pure_refinement_program,
    generate_special_program,
    generate_user_iterator_write_program,
)
from loxia.engine import Loxia
from loxia_core.diagnostics.error_reporter import ErrorReporter
from loxia_core.frontend.scanner import Scanner
from loxia_core.frontend.token_type import TokenType

__all__ = [
    "CAST_ALIAS_KINDS",
    "CAST_CONTAINER_KINDS",
    "GENERIC_CAST_POSITIONS",
    "GENERIC_CAST_SOURCES",
    "NATIVE_MEMBER_NAMES",
    "NATIVE_MEMBER_STYLES",
    "NATIVE_REFINEMENT_KINDS",
    "SEED_PROGRAMS",
    "SPECIAL_GENERATORS",
    "check_program",
    "generate_cast_alias_program",
    "generate_generic_cast_program",
    "generate_native_member_program",
    "generate_native_pure_refinement_program",
    "generate_special_program",
    "generate_user_iterator_write_program",
    "generate_well_typed_program",
    "mutate_tokens",
]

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

_TYPE_NAMES = ("Int", "Bool", "String", "Float")
_TYPE_REPLACEMENTS = {
    name: tuple(other for other in _TYPE_NAMES if other != name) for name in _TYPE_NAMES
}
_TOKEN_REPLACEMENTS: dict[TokenType, tuple[str, ...]] = {
    TokenType.NUMBER: ("0", "1", "2", "-1", "2.0", "true", "false"),
    TokenType.STRING: ('"a"', '"b"', '""', "0", "true"),
    TokenType.TRUE: ("false",),
    TokenType.FALSE: ("true",),
    TokenType.VAL: ("var",),
    TokenType.VAR: ("val",),
    TokenType.IF: ("while",),
    TokenType.WHILE: ("if",),
    TokenType.AND: ("or",),
    TokenType.OR: ("and",),
    TokenType.PLUS: ("-", "*", "==", "<"),
    TokenType.MINUS: ("+", "*"),
    TokenType.STAR: ("+", "-"),
    TokenType.EQUAL_EQUAL: ("!=", "<", ">", "<=", ">="),
    TokenType.NOT_EQUAL: ("==", "<", ">"),
    TokenType.LESS: (">", "<=", ">=", "=="),
    TokenType.GREATER: ("<", ">=", "<=", "=="),
    TokenType.LESS_EQUAL: (">=", "<", ">", "=="),
    TokenType.GREATER_EQUAL: ("<=", ">", "<", "=="),
}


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
    """Aplica mutações de tokens, preservando a categoria na maioria das trocas.

    Substituições trocam literais, nomes de tipo e operadores por equivalentes
    sintaticamente válidos, para que a maioria dos mutantes chegue ao checker em vez
    de parar no parser. Inserção/remoção/permuta continuam presentes para o caso
    inválido e para o parser.
    """
    reporter = ErrorReporter()
    tokens = Scanner(source, reporter).scan_tokens()
    items = [(token.type, token.lexeme) for token in tokens if token.type is not TokenType.EOF]
    identifiers = sorted({lexeme for kind, lexeme in items if kind is TokenType.IDENTIFIER})

    def can_replace(kind: TokenType, lexeme: str) -> bool:
        if kind is TokenType.IDENTIFIER:
            if lexeme in _TYPE_REPLACEMENTS:
                return True
            return any(name != lexeme for name in identifiers)
        return kind in _TOKEN_REPLACEMENTS

    def replacement(kind: TokenType, lexeme: str) -> str | None:
        if kind is TokenType.IDENTIFIER:
            if lexeme in _TYPE_REPLACEMENTS:
                return rng.choice(_TYPE_REPLACEMENTS[lexeme])
            candidates = [name for name in identifiers if name != lexeme]
            return rng.choice(candidates) if candidates else None
        options = _TOKEN_REPLACEMENTS.get(kind)
        return rng.choice(options) if options else None

    for _ in range(rng.randint(1, 2)):
        if not items:
            items.append((TokenType.IDENTIFIER, rng.choice(_TOKENS)))
            continue
        operation = rng.choice(
            (
                "replace",
                "replace",
                "replace",
                "replace",
                "swap",
                "swap",
                "delete",
                "insert",
                "duplicate",
            )
        )
        if operation == "replace":
            candidates = [
                index for index, (kind, lexeme) in enumerate(items) if can_replace(kind, lexeme)
            ]
            if candidates:
                index = rng.choice(candidates)
                kind, lexeme = items[index]
                replaced = replacement(kind, lexeme)
                if replaced is not None:
                    items[index] = (kind, replaced)
                continue
            operation = "swap"
        if operation == "swap":
            if len(items) > 1:
                first = rng.randrange(len(items))
                second = rng.randrange(len(items))
                items[first], items[second] = items[second], items[first]
        elif operation == "delete":
            items.pop(rng.randrange(len(items)))
        elif operation == "insert":
            index = rng.randrange(len(items) + 1)
            items.insert(index, (TokenType.IDENTIFIER, rng.choice(_TOKENS)))
        else:
            index = rng.randrange(len(items))
            items.insert(index, items[index])
    return " ".join(lexeme for _kind, lexeme in items)


def check_program(source: str) -> Loxia:
    """Roda o caminho estrito do CLI (parse -> resolver -> checker) sem emitir saída."""
    lox = Loxia()
    lox.check(source, emit=False)
    return lox
