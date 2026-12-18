# SPDX-License-Identifier: MIT OR Apache-2.0
from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from loxia.engine import Loxia
from loxia_core.diagnostics.codes import Code
from loxia_core.diagnostics.error_reporter import ErrorReporter
from loxia_core.execution.interpreter import Interpreter
from loxia_core.frontend.expr import Get, Lambda, Variable
from loxia_core.frontend.parser import Parser
from loxia_core.frontend.scanner import Scanner
from loxia_core.frontend.stmt import Function
from loxia_core.frontend.ty import INT, STRING, display, is_nilable
from loxia_core.semantics.check_artifacts import CheckArtifacts
from loxia_core.semantics.checker import Checker
from loxia_core.semantics.resolver import Resolver
from tests.inprocess import run_cli


def check(source: str) -> Loxia:
    lox = Loxia()
    lox.check(source)
    return lox


def test_this_inside_local_function_is_lexical() -> None:
    lox = check(
        """
        class Foo {
          getClosure() -> fn() -> String {
            fn closure() -> String {
              return this.toString();
            }
            return closure;
          }

          toString() -> String {
            return "Foo";
          }
        }

        val f = Foo().getClosure();
        print(f());
        """
    )

    assert lox.reporter.had_error is False


def test_annotated_program_is_clean() -> None:
    source = """
    fn soma(a: Int, b: Int = 10) -> Int {
      return a + b;
    }

    val x = soma(1);
    val y: Float = 2.0;
    val nome: String? = nil;
    val rotulo = nome or "sem nome";

    class Animal {
      var nome: String;

      init(nome: String) {
        this.nome = nome;
      }

      falar() -> String {
        return this.nome;
      }
    }

    class Cachorro(Animal) {
      init(nome: String) {
        super.init(nome);
      }
    }

    val c: Cachorro = Cachorro("Rex");
    print(c.falar());
    print(rotulo);

    for i in 0..3 {
      print(i);
    }

    for ch in "abc" {
      print(ch);
    }
    """

    lox = check(source)

    assert lox.reporter.had_error is False


def test_functions_can_call_functions_declared_later() -> None:
    lox = check(
        """
        fn par(n: Int) -> Bool {
          if (n == 0) { return true; }
          return impar(n - 1);
        }

        fn impar(n: Int) -> Bool {
          if (n == 0) { return false; }
          return par(n - 1);
        }

        print(par(4));
        """
    )

    assert lox.reporter.had_error is False


def test_top_level_call_before_declaration_is_an_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        print(f());
        fn f() -> Int { return 1; }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Undefined variable 'f'." in captured.err


def test_call_error_reports_the_argument_position(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        fn f(a: Int, b: String) -> Nil { return nil; }
        f(1, 2);
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Argument 2: Expected String, found Int." in captured.err


def test_function_type_parameter_and_return_are_clean() -> None:
    lox = check(
        """
        fn aplicar(f: fn(Int) -> Int, x: Int) -> Int {
          return f(x);
        }

        fn dobro(n: Int) -> Int { return n * 2; }

        val y = aplicar(dobro, 3);

        fn escolhe() -> fn(Int) -> Int { return dobro; }
        val g = escolhe();

        print(y);
        print(g(4));
        """
    )

    assert lox.reporter.had_error is False


def test_function_type_rejects_wrong_signature(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        fn aplicar(f: fn(Int) -> Int, x: Int) -> Int { return f(x); }
        fn texto(n: Int) -> String { return "x"; }
        aplicar(texto, 1);
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Argument 1: Expected fn(Int) -> Int, found fn(Int) -> String." in captured.err


def test_function_type_rejects_non_function(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        fn aplicar(f: fn(Int) -> Int, x: Int) -> Int { return f(x); }
        aplicar(1, 2);
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Argument 1: Expected fn(Int) -> Int, found Int." in captured.err


def test_function_type_checks_callback_body(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        fn aplicar(f: fn(Int) -> Int, x: Int) -> Int {
          return f("x");
        }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Argument 1: Expected Int, found String." in captured.err


def test_class_object_is_not_a_function_value() -> None:
    """ADR-0150: objeto de classe não é valor de função (sem coerção implícita)."""
    lox = check(
        """
        class Animal {
          var nome: String;

          init(nome: String) {
            this.nome = nome;
          }
        }

        fn criar(f: fn(String) -> Animal) -> Animal {
          return f("Rex");
        }

        val a: Animal = criar(Animal);
        print(a.nome);
        """
    )

    assert lox.reporter.had_error is True


def test_class_object_in_a_variable_is_callable() -> None:
    """ADR-0150: guardar a classe sem anotação de `fn` continua funcionando."""
    lox = check(
        """
        class Animal {
          var nome: String;

          init(nome: String) {
            this.nome = nome;
          }
        }

        val criar = Animal;
        val a: Animal = criar("Rex");
        print(a.nome);
        """
    )

    assert lox.reporter.had_error is False


def test_class_slot_rejects_a_plain_any() -> None:
    """#247: só um objeto de classe convertido com `as Any` reatribui um slot."""
    lox = check(
        """
        class C {
          var n: Int = 1;
        }

        var K = C;
        val a: Any = 42;
        K = a;
        """
    )

    assert lox.reporter.had_error is True


def test_class_slot_accepts_a_class_object_cast_to_any() -> None:
    """ADR-0044: `Base = OtherBase as Any` continua válido (suíte oficial)."""
    lox = check(
        """
        class A {
          var n: Int = 1;
        }

        class B {
          var n: Int = 2;
        }

        var K = A;
        K = B as Any;
        """
    )

    assert lox.reporter.had_error is False


def test_function_type_is_contravariant_in_params_and_covariant_in_return() -> None:
    lox = check(
        """
        class Animal { init() {} }
        class Dog(Animal) { init() { super.init(); } }

        fn aceitaAnimal(a: Animal) -> Animal { return a; }
        fn usaAnimal(f: fn(Dog) -> Animal) -> Nil { return nil; }
        usaAnimal(aceitaAnimal);

        fn fazDog() -> Dog { return Dog(); }
        fn usaRetorno(f: fn() -> Animal) -> Nil { return nil; }
        usaRetorno(fazDog);

        fn soma(a: Int, b: Int = 1) -> Int { return a + b; }
        fn usaUm(f: fn(Int) -> Int) -> Int { return f(1); }
        usaUm(soma);
        """
    )

    assert lox.reporter.had_error is False


def test_lambda_parameters_are_typed_from_context() -> None:
    lox = check(
        """
        fn aplicar(f: fn(Int) -> Int, x: Int) -> Int {
          return f(x);
        }

        val a = aplicar(fn(x) => x * 2, 3);
        val b = aplicar(fn(x) { return x * 2; }, 4);

        fn make(n: Int) -> fn(Int) -> Int {
          return fn(x: Int) => x + n;
        }

        val c = make(2);
        print(a);
        print(b);
        print(c(3));
        """
    )

    assert lox.reporter.had_error is False


def test_lambda_without_context_generalizes(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # T4: `val f = fn(x) => x * 2` generaliza x, mas `*` exige número.
    lox = check("val f = fn(x) => x * 2;")
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Operands must be numbers." in captured.err


def test_lambda_mixed_returns_need_an_annotation(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        val f = fn(x: Int) {
          if (x > 0) { return 1; }
          return "a";
        }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Lambda returns Int | String; annotate the return type." in captured.err


def test_lambda_annotated_mixed_returns_are_clean() -> None:
    lox = check(
        """
        val f = fn(x: Int) -> Int | String {
          if (x > 0) { return 1; }
          return "a";
        }
        print(f(1));
        """
    )

    assert lox.reporter.had_error is False


def test_lambda_missing_return_is_an_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        fn aplicar(f: fn(Int) -> Int, x: Int) -> Int {
          return f(x);
        }
        aplicar(fn(x) { print(x); }, 3);
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Lambda body must return Int." in captured.err


def test_lambda_captures_this_type() -> None:
    lox = check(
        """
        class C {
          var n: Int;

          init(n: Int) {
            this.n = n;
          }

          getter() -> fn() -> Int {
            return fn() => this.n;
          }
        }

        val c = C(9);
        val get = c.getter();
        print(get());
        """
    )

    assert lox.reporter.had_error is False


def test_lambda_wrong_signature_is_rejected(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        fn aplicar(f: fn(Int) -> Int, x: Int) -> Int {
          return f(x);
        }
        aplicar(fn(x: String) => x, 3);
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Expected fn(Int) -> Int, found fn(String) -> Int." in captured.err


def test_function_must_return_on_all_paths(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        fn f() -> Int {
          print(1);
        }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Function 'f' must return Int on all paths." in captured.err


def test_bare_return_in_non_nil_function_is_an_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        fn f() -> Int {
          return;
        }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Expected Int, found Nil." in captured.err


def test_method_must_return_on_all_paths(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        class C {
          f() -> Int {
            print(1);
          }
        }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Method 'f' must return Int on all paths." in captured.err


def test_init_must_initialize_every_field(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        class C {
          var x: Int;
          init() {}
        }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Field 'x' must be initialized." in captured.err


def test_class_without_init_must_have_field_initializers(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        class C {
          var x: Int;
        }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Field 'x' must be initialized." in captured.err


def test_init_can_assign_a_field_in_both_branches() -> None:
    lox = check(
        """
        class C {
          var x: Int;

          init(flag: Bool) {
            if (flag) {
              this.x = 1;
            } else {
              this.x = 2;
            }
          }
        }
        """
    )

    assert lox.reporter.had_error is False


def test_init_assigned_in_only_one_branch_is_an_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        class C {
          var x: Int;

          init(flag: Bool) {
            if (flag) {
              this.x = 1;
            }
          }
        }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Field 'x' must be initialized." in captured.err


def test_field_initializer_satisfies_initialization() -> None:
    lox = check(
        """
        class C {
          var x: Int = 0;
        }
        """
    )

    assert lox.reporter.had_error is False


def test_var_initialized_with_nil_needs_annotation(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check("var x = nil;")
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Can't infer type of 'x' from nil; add an annotation." in captured.err


def test_var_nil_with_annotation_can_receive_values() -> None:
    lox = check(
        """
        var x: Int? = nil;
        x = 1;
        x = nil;
        """
    )

    assert lox.reporter.had_error is False


def test_mutable_var_is_monomorphic(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        var x = 1;
        x = 2.0;
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Expected Int, found Float." in captured.err


def test_var_nil_with_any_annotation_allows_any_value() -> None:
    lox = check(
        """
        var x: Any = nil;
        x = 1;
        x = "a";
        """
    )

    assert lox.reporter.had_error is False


def test_val_initialized_with_nil_is_allowed() -> None:
    lox = check(
        """
        val x = nil;
        print(x);
        """
    )

    assert lox.reporter.had_error is False


def test_mutable_field_initialized_with_nil_needs_annotation(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        class C {
          var x = nil;
        }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Field 'x' initialized with nil needs a type annotation." in captured.err


def test_mutable_field_nil_with_annotation_is_clean() -> None:
    lox = check(
        """
        class C {
          var x: Int? = nil;
        }
        """
    )

    assert lox.reporter.had_error is False


def test_immutable_field_initialized_with_nil_is_allowed() -> None:
    lox = check(
        """
        class C {
          val x = nil;
        }
        """
    )

    assert lox.reporter.had_error is False


def test_field_redeclare_same_class(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        class C {
          var x: Int;
          var x: Int;
        }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Field 'x' already declared." in captured.err


def test_field_redeclare_superclass(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        class A {
          var x: Int;
        }
        class B(A) {
          var x: Int;
        }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Field 'x' already declared." in captured.err


def test_duplicate_methods_keep_the_last_one_and_do_not_crash(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = Loxia()
    lox.run(
        """
        class C {
          fn f(x: Int, y: Int) -> Int {
            return 1
          }
          fn f() -> Int {
            return 2
          }
        }
        print(C().f());
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is False
    assert captured.out == "2\n"


@pytest.mark.parametrize(
    "source",
    [
        # Subclasse direta de uma classe nativa.
        """
        class E(Exception) {
          val message: String
        }
        """,
        # Herança transitiva: E não declara campos, mas herda os de `Exception`.
        """
        class E(Exception) {
          fn init(m: String) { this.message = m }
        }
        class F(E) {
          var site: String
        }
        """,
    ],
)
def test_field_redeclare_builtin_superclass(
    source: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`Exception`/`RuntimeError` também têm campos para o E2007 (I1).

    Antes, o resolver só conhecia classes do fonte: `val message` numa subclasse de
    `Exception` passava no `--check` e os motores divergiam — a árvore dava `R1014` na
    declaração e o binário `R1013` na construção.
    """
    lox = check(source)
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "already declared." in captured.err
    assert "E2007" in captured.err


@pytest.mark.parametrize(
    "source,message",
    [
        (
            """
            class C {
              var x: Int;
              x() -> Nil {}
            }
            """,
            "Field 'x' conflicts with a method.",
        ),
        (
            """
            class A {
              f() -> Nil {}
            }
            class B(A) {
              var f: Int;
            }
            """,
            "Field 'f' conflicts with a method.",
        ),
        (
            """
            class A {
              var f: Int;
            }
            class B(A) {
              f() -> Nil {}
            }
            """,
            "Method 'f' conflicts with a field.",
        ),
    ],
)
def test_field_method_collision(
    source: str, message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    lox = check(source)
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert message in captured.err


def test_override_must_be_compatible(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        class A {
          f(x: Int) -> Int { return x; }
        }
        class B(A) {
          f(x: String) -> String { return x; }
        }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Method 'f' is incompatible with the superclass method" in captured.err
    assert "expected fn(Int) -> Int, found fn(String) -> String." in captured.err


def test_override_can_covary_the_return() -> None:
    lox = check(
        """
        class Animal { init() {} }
        class Dog(Animal) { init() { super.init(); } }
        class A {
          f(a: Animal) -> Animal { return a; }
        }
        class B(A) {
          f(a: Animal) -> Dog { return Dog(); }
        }
        """
    )

    assert lox.reporter.had_error is False


def test_override_is_checked_even_if_superclass_comes_later(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        class B(A) {
          f(x: String) -> String { return x; }
        }
        class A {
          f(x: Int) -> Int { return x; }
        }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Method 'f' is incompatible with the superclass method" in captured.err


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ('val x: Int = "a";', "Expected Int, found String."),
        (
            'fn f(a: Int) -> Int { return a; } f("x");',
            "Expected Int, found String.",
        ),
        (
            "fn f(a: Int) -> Int { return a; } f();",
            "Expected 1 arguments but got 0.",
        ),
        ("val x: Desconhecido = 1;", "Unknown type 'Desconhecido'."),
        (
            "fn f(a) -> Int { return a; }",
            "Parameter 'a' needs a type annotation.",
        ),
        (
            "fn f(a: Int) { return a; }",
            "Function 'f' needs a return type annotation.",
        ),
        (
            'class C { var x: Int; init() { this.x = "a"; } }',
            "Expected Int, found String.",
        ),
        (
            "class C { val x: Int; init() { this.x = 1; } } val c = C(); c.x = 2;",
            "Can't assign to immutable field 'x'.",
        ),
        (
            "class C { var x: Int; init() { this.x = 1; } } val c = C(); c.y = 2;",
            "Undefined field 'y'.",
        ),
        (
            "fn f(n: Int) -> Int { return n; } fn g() -> Int { return f(true); }",
            "Expected Int, found Bool.",
        ),
        (
            "val x: Int | Nil = nil; val y: Int = x;",
            "Expected Int, found Int | Nil.",
        ),
        (
            "for x in 42 { print(x); }",
            "Can only iterate over a range, a list, a map or a string.",
        ),
    ],
)
def test_type_errors(source: str, message: str, capsys: pytest.CaptureFixture[str]) -> None:
    lox = check(source)
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    if message:
        assert message in captured.err


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (
            "class C { fn init() {} } for x in C() {}",
            "is not iterable: define iter() returning an iterator",
        ),
        (
            "class It { fn init() {} fn next() -> Int? { return nil; } }"
            " class C { fn init() {} fn iter(x: Int) -> It { return It(); } }"
            " for x in C() {}",
            "iter() must take no arguments.",
        ),
        (
            "class C { fn init() {} fn iter() -> Int { return 1; } } for x in C() {}",
            "iter() must return an iterator with next() -> T?",
        ),
        (
            "class It { fn init() {} }"
            " class C { fn init() {} fn iter() -> It { return It(); } }"
            " for x in C() {}",
            "iter() must return an iterator with next() -> T?",
        ),
        (
            "class It { fn init() {} fn next(x: Int) -> Int? { return nil; } }"
            " class C { fn init() {} fn iter() -> It { return It(); } }"
            " for x in C() {}",
            "next() must take no arguments.",
        ),
        (
            "class It { fn init() {} fn next() -> Int { return 1; } }"
            " class C { fn init() {} fn iter() -> It { return It(); } }"
            " for x in C() {}",
            "next() must return T?",
        ),
        (
            "class It { fn init() {} fn next() -> Any? { return nil; } }"
            " class C { fn init() {} fn iter() -> It { return It(); } }"
            " for x in C() {}",
            "next() must return T? with a concrete T.",
        ),
        (
            "class It { fn init() {} fn next() -> Nil { return nil; } }"
            " class C { fn init() {} fn iter() -> It { return It(); } }"
            " for x in C() {}",
            "next() must return T? with a concrete T.",
        ),
    ],
)
def test_iterator_errors(source: str, message: str, capsys: pytest.CaptureFixture[str]) -> None:
    lox = check(source)
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert message in captured.err


def test_union_is_assignable_to_member_and_nil() -> None:
    lox = check(
        """
        fn f(flag: Bool) -> Int | Nil {
          if (flag) { return 1; }
          return nil;
        }
        val x: Int | Nil = f(true);
        print(x);
        """
    )

    assert lox.reporter.had_error is False


def test_operator_types_are_clean() -> None:
    lox = check(
        """
        val a: Int = 7 // 2
        val b: Float = 2 ** 0.5
        val c: Int = 5 & 3
        val d: Bool = ~0 == -1
        val e: Float = 2 ** 3.0
        print(a)
        print(b)
        print(c)
        print(d)
        print(e)
        """
    )

    assert lox.reporter.had_error is False


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("val x: Int = 7 // 2.0;", "Operands must be integers."),
        ("val x: Int = ~1.0;", "Operand must be an integer."),
        ("val x: Int = 1.0 & 1;", "Operands must be integers."),
        ("val x: Int = 2 ** 0.5;", "Expected Int, found Float."),
        ("val x: Bool = 5 & 3;", "Expected Bool, found Int."),
    ],
)
def test_operator_type_errors(
    source: str, message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    lox = check(source)
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert message in captured.err


def test_nil_aware_and_conditional_types_are_clean() -> None:
    lox = check(
        """
        class Pessoa {
          var nome: String

          init(nome: String) {
            this.nome = nome
          }

          tamanho() -> Int {
            return 10
          }
        }

        val p: Pessoa? = nil
        val nome: String = p?.nome ?? "sem nome"
        val tamanho: Int = p?.tamanho() ?? 0
        val escolha: Int = 1 if true else 2
        val numero: Float = 1.0 if true else 2.0
        val zero: Int = 0 ?? 1
        val falso: Bool = false ?? true
        val texto: String = "a" ?? "b"
        val nulo: Int = nil ?? 1
        print(nome)
        print(tamanho)
        print(escolha)
        print(numero)
        print(zero)
        print(falso)
        print(texto)
        print(nulo)
        """
    )

    assert lox.reporter.had_error is False


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (
            'val x: Int = 1 if true else "a";',
            "Expected Int, found Int | String.",
        ),
        (
            'class C { var nome: String; init() { this.nome = "x"; } }'
            " val c: C? = nil; val x: Int = c?.nome ?? 0;",
            "Expected Int, found Int | String.",
        ),
        ("print(1?.x);", "Only instances have properties."),
        (
            "class C { init() {} } val c: C? = nil; print(c?.naoExiste);",
            "Undefined property 'naoExiste'.",
        ),
    ],
)
def test_nil_aware_and_conditional_type_errors(
    source: str, message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    lox = check(source)
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert message in captured.err


def test_list_types_are_clean() -> None:
    lox = check(
        """
        val xs: List[Int] = [1, 2, 3]
        val ys: List[Float] = [1.0, 2.0]
        val zs: List[Int | String] = [1, "a"]
        val talvez: List[Int?] = [1, nil]
        val empty: List[Int] = []
        val qualquer: Any = []

        xs.push(4)
        val last: Int = xs.pop()
        val first: Int = xs[0]
        xs[0] = 9

        val n: Int = len(xs)
        val m: Int = len("abc")

        val maybe: List[Int]? = nil
        val p: Int? = maybe?.pop()
        val vazioOuLista: List[Int] = maybe ?? []

        fn conta(xs: List[Int]) -> Int {
          return len(xs)
        }

        val vazio = conta([])
        val tres = conta([1, 2, 3])

        for x in xs {
          print(x)
        }

        print(last)
        print(first)
        print(n)
        print(m)
        print(p)
        print(ys)
        print(zs)
        print(empty)
        print(vazio)
        print(tres)
        print(vazioOuLista)
        """
    )

    assert lox.reporter.had_error is False


def test_map_types_are_clean() -> None:
    lox = check(
        """
        val vazio: Map[String, Int] = {}
        val idades: Map[String, Int] = {"Ana": 32, "Bia": 28}
        val misto: Map[Int | String, Int] = {1: 1, "a": 2}
        val qualquer: Any = {}

        idades["Caio"] = 20
        val idade: Int = idades["Ana"]
        val talvez: Int? = idades.get("Zoe")
        val tem: Bool = idades.has("Ana")
        val chaves: List[String] = idades.keys()
        val valores: List[Int] = idades.values()
        val removida: Int = idades.remove("Ana")
        val n: Int = len(idades)

        for nome in idades {
          val chave: String = nome
          print(chave)
        }

        fn total(m: Map[String, Int]) -> Int {
          return len(m)
        }

        fn vazio() -> Map[String, Int] {
          return {}
        }

        val totalIdades = total(idades)
        val totalVazio = total({})
        val mapaVazio = vazio()
        val opcional: Map[String, Int]? = nil
        val opcionalIdade: Int? = opcional?.get("Ana")
        val opcionalTem: Bool? = opcional?.has("Ana")

        print(idade)
        print(talvez)
        print(tem)
        print(chaves)
        print(valores)
        print(removida)
        print(n)
        print(totalIdades)
        print(totalVazio)
        print(opcionalIdade)
        print(opcionalTem)
        print(misto)
        print(qualquer)
        """
    )

    assert lox.reporter.had_error is False


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (
            'val m: Map[String, Int] = {"a": "b"};',
            "Expected Int, found String.",
        ),
        (
            'val m = {"a": 1, "b": "x"};',
            "Map values must have a common type; found Int and String.",
        ),
        (
            'val m = {1: "a", "b": 2};',
            "Map keys must have a common type; found Int and String.",
        ),
        (
            'val m = {1.5: "a"};',
            "Map keys must be String, Int or Bool.",
        ),
        (
            "val m: Map[Float, Int] = {};",
            "Map keys must be String, Int or Bool.",
        ),
        (
            "val m: Map[String, Int] = {}; val n: Map[String, Any] = m;",
            "Expected Map[String, Any], found Map[String, Int].",
        ),
        (
            "val m: Map[String, Int] = {}; print(m[1]);",
            "Expected String, found Int.",
        ),
        (
            'val m: Map[String, Int] = {}; m["a"] = "x";',
            "Expected Int, found String.",
        ),
        (
            "val m: Map[String, Int] = {}; print(m.get(1));",
            "Expected String, found Int.",
        ),
        (
            "val m: Map[String, Int] = {}; for k in m { val n: Int = k; }",
            "Expected Int, found String.",
        ),
        (
            "val m = {};",
            "Can't infer the key and value types of an empty map",
        ),
        (
            "val m: Map[String, Int] = {}; print(m.foo);",
            "Undefined property 'foo'.",
        ),
        (
            "val m: Map[String, Int] = {}; print(m.get());",
            "Expected 1 arguments but got 0.",
        ),
        (
            "val m: Map[String, Int] = {}; print(m.keys(1));",
            "Expected 0 arguments but got 1.",
        ),
        (
            "val m: Map[String, Int] = {}; print(len(3));",
            "Expected a string, a list or a map, found Int.",
        ),
        (
            "val m: Map[String, Int] = {}; print(m.foo());",
            "Undefined property 'foo'.",
        ),
        (
            "val m: Map[String, Int] = {}; print(1[m]);",
            "Only lists and maps can be indexed.",
        ),
    ],
)
def test_map_type_errors(source: str, message: str, capsys: pytest.CaptureFixture[str]) -> None:
    lox = check(source)
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert message in captured.err


def test_narrowing_types_are_clean() -> None:
    lox = check(
        """
        val nome: String? = "Ana"
        if (nome != nil) {
          print(len(nome))
        } else {
          print("sem nome")
        }

        if (nome == nil) {
          print("nada")
        } else {
          print(len(nome))
        }

        if (nome) {
          print(len(nome))
        }

        if (not (nome == nil)) {
          print(len(nome))
        }

        val xs: List[Int]? = [1]
        if (xs != nil) {
          print(len(xs))
          xs.push(2)
          print(xs[0])
        }

        val mapa: Map[String, Int]? = {"a": 1}
        if (mapa != nil) {
          print(len(mapa))
          mapa["b"] = 2
          print(mapa.get("b"))
        }

        var mutavel: String? = "Bia"
        if (mutavel != nil) {
          print(len(mutavel))
        }

        fn primeiro(nome: String?) -> Int {
          if (nome == nil) { return 0 }
          return len(nome)
        }

        fn mapaTamanho(mapa: Map[String, Int]?) -> Int {
          if (mapa == nil) { return 0 }
          return len(mapa)
        }

        val a: String? = "a"
        val b: String? = "b"
        if (a != nil) {
          print(len(a))
        } elif (b != nil) {
          print(len(b))
        } else {
          print("vazio")
        }

        print(primeiro("Ana"))
        print(primeiro(nil))
        print(mapaTamanho(nil))
        print(nome)
        """
    )

    assert lox.reporter.had_error is False


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (
            'val nome: String? = "Ana"; if (nome != nil) { print(1) } else { print(len(nome)); }',
            "Expected a string, a list or a map, found Nil.",
        ),
        (
            'var nome: String? = "Ana"; if (nome != nil) { nome = nil; print(len(nome)); }',
            "Expected a string, a list or a map, found Nil.",
        ),
    ],
)
def test_narrowing_limitations(
    source: str, message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    lox = check(source)
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert message in captured.err


def test_methods_still_require_parameter_annotations(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        class C { m(x) -> Int { return 1 } }
        print(C().m(1))
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Parameter 'x' needs a type annotation." in captured.err


def test_let_polymorphic_lambda() -> None:
    lox = check(
        """
        val id = fn(x) => x
        val primeiro = fn(x, y) => x

        print(id(1))
        print(id("a"))
        print(primeiro(10, 20))
        print(primeiro("z", "w"))
        """
    )

    assert lox.reporter.had_error is False


def test_generic_lambda_is_not_a_value(capsys: pytest.CaptureFixture[str]) -> None:
    lox = check(
        """
        val id = fn(x) => x
        print(id)
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "can't be used as a value" in captured.err


def test_var_lambda_nao_generaliza(capsys: pytest.CaptureFixture[str]) -> None:
    lox = check(
        """
        var f = fn(x) => x
        print(f(1))
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "needs a type annotation" in captured.err


def test_string_ordering_and_chars() -> None:
    lox = check(
        """
        print("a" < "b")
        print("é" >= "z")
        print(len(chars("ação")))
        val letras: List[String] = chars("ab")
        print(letras[0])
        """
    )

    assert lox.reporter.had_error is False


def test_string_ordering_rejects_mixed(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check('print(1 < "a")')
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Operands must be numbers." in captured.err


def test_chars_rejects_non_string(capsys: pytest.CaptureFixture[str]) -> None:
    lox = check("print(chars(1))")
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "chars() expects a string, found Int." in captured.err


def test_narrowing_fields_and_indices() -> None:
    lox = check(
        """
        class Pessoa {
          var nome: String?;
          init(nome: String?) { this.nome = nome; }
        }

        val p = Pessoa("Ana")
        if (p.nome != nil) {
          print(len(p.nome))
        }

        val xs: List[Int?] = [1, nil]
        if (xs[0] != nil) {
          print(xs[0] + 1)
        }

        val m: Map[String, String?] = {"k": "v"}
        if (m["k"] != nil) {
          print(len(m["k"]))
        }
        """
    )

    assert lox.reporter.had_error is False


@pytest.mark.parametrize(
    "source",
    [
        # Atribuir ao campo invalida o refino.
        """
        class P {
          var nome: String?;
          init(n: String?) { this.nome = n; }
        }
        val p = P("a")
        if (p.nome != nil) {
          p.nome = nil
          print(len(p.nome))
        }
        """,
        # Atribuir à raiz invalida o caminho inteiro.
        """
        class P {
          var nome: String?;
          init(n: String?) { this.nome = n; }
        }
        var p = P("a")
        if (p.nome != nil) {
          p = P(nil)
          print(len(p.nome))
        }
        """,
        # Índice dinâmico não refina (sem aliasing).
        """
        val xs: List[Int?] = [1, nil]
        var i = 0
        if (xs[i] != nil) {
          print(len(xs[i]))
        }
        """,
        # Chamada pode mutar o campo por referência.
        """
        class P {
          var nome: String?;
          init(n: String?) { this.nome = n; }
          clear() -> Nil { this.nome = nil; }
        }
        val p = P("a")
        if (p.nome != nil) {
          p.clear()
          print(len(p.nome))
        }
        """,
        # Alias: mutar q.nome invalida o refino de p.nome.
        """
        class P {
          var nome: String?;
          init(n: String?) { this.nome = n; }
        }
        val p = P("a")
        val q = p
        if (p.nome != nil) {
          q.nome = nil
          print(len(p.nome))
        }
        """,
    ],
)
def test_narrowing_field_invalidations(source: str, capsys: pytest.CaptureFixture[str]) -> None:
    lox = check(source)
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Expected a string, a list or a map, found" in captured.err


def test_narrowing_write_of_a_subpath_keeps_the_parent_type() -> None:
    # Escrever `h.x.n` não troca a classe do objeto em `h.x` (ADR-0141).
    lox = check(
        """
        class C {
          var n: Int = 1
        }
        class H {
          var x: Any = nil
        }
        val h = H()
        h.x = C()
        if (h.x is C) {
          h.x.n = 5
          print(h.x.n)
        }
        """
    )

    assert lox.reporter.had_error is False


def test_narrowing_write_of_another_path_keeps_the_refinement() -> None:
    lox = check(
        """
        class P {
          var nome: String?;
          var apelido: String?;
          init(nome: String?, apelido: String?) {
            this.nome = nome;
            this.apelido = apelido;
          }
        }
        val p = P("Ana", "A")
        if (p.nome != nil) {
          p.apelido = nil
          print(len(p.nome))
        }
        """
    )

    assert lox.reporter.had_error is False


def test_narrowing_assignment_of_another_variable_keeps_the_refinement() -> None:
    # `q` é outra raiz; a escrita em `q` não mexe no refino de valor de `x`.
    lox = check(
        """
        var x: String? = "a"
        var q: String? = nil
        if (x != nil) {
          q = "b"
          print(len(x))
        }
        """
    )

    assert lox.reporter.had_error is False


def test_narrowing_write_same_shape_through_another_root_still_drops(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Sem aliasing, `q.nome = nil` pode ser o mesmo objeto de `p.nome`: conservador.
    lox = check(
        """
        class P {
          var nome: String?;
          init(nome: String?) { this.nome = nome; }
        }
        val p = P("a")
        val q = P("b")
        if (p.nome != nil) {
          q.nome = nil
          print(len(p.nome))
        }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Expected a string, a list or a map, found" in captured.err


def test_narrowing_write_of_a_different_field_through_an_alias_keeps_the_refinement() -> None:
    # Mesmo objeto (`q = p`), mas o campo escrito tem outro nome: o slot é outro.
    lox = check(
        """
        class P {
          var nome: String?;
          var apelido: String?;
          init(nome: String?, apelido: String?) {
            this.nome = nome;
            this.apelido = apelido;
          }
        }
        val p = P("a", "b")
        val q = p
        if (p.nome != nil) {
          q.apelido = nil
          print(len(p.nome))
        }
        """
    )

    assert lox.reporter.had_error is False


def test_narrowing_write_through_a_list_alias_drops_the_refinement(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # `p` também está em `xs[0]`: escrever pelo índice é o mesmo slot (soundness).
    lox = check(
        """
        class P {
          var nome: String?;
          init(nome: String?) { this.nome = nome; }
        }
        val p = P("a")
        val xs: List[P] = [p]
        if (p.nome != nil) {
          xs[0].nome = nil
          print(len(p.nome))
        }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Expected a string, a list or a map, found" in captured.err


def test_narrowing_write_through_an_alias_of_an_ancestor_drops_the_refinement(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # `val q = p.a`: escrever `p.a.n` substitui um ancestral de `q.n.m`.
    lox = check(
        """
        class C {
          var m: Any = nil;
          fn init(v: Any) { this.m = v; }
          fn id() -> Int { return 7; }
        }
        class Mid {
          var n: C;
          fn init(n: C) { this.n = n; }
        }
        class Root {
          var a: Mid;
          fn init(a: Mid) { this.a = a; }
        }
        val p = Root(Mid(C(C(nil))))
        val bad = C(5)
        val q = p.a
        if (q.n.m is C) {
          p.a.n = bad
          print(q.n.m.id())
        }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "the refinement of `q.n.m` (was `C`) was dropped by the field/index write" in (
        captured.err
    )


def test_narrowing_write_through_a_deep_alias_drops_the_refinement(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # `val a = A(b)` põe o mesmo objeto em outra raiz; a escrita em `a.b.c.n` alcança
    # `b.c.n` (o caminho escrito é sub-caminho contíguo do refinado).
    lox = check(
        """
        class C {
          var n: String?;
          init(n: String?) { this.n = n; }
        }
        class B {
          var c: C;
          init(c: C) { this.c = c; }
        }
        class A {
          var b: B;
          init(b: B) { this.b = b; }
        }
        val b = B(C("x"))
        val a = A(b)
        if (b.c.n != nil) {
          a.b.c.n = nil
          print(len(b.c.n))
        }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Expected a string, a list or a map, found" in captured.err


def test_narrowing_of_a_nilable_member_reports_the_dropped_refinement(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # O erro de membro (E3001) também carrega a proveniência do refino derrubado.
    lox = check(
        """
        class C {
          var n: Int = 1;
        }
        class P {
          var alvo: C?;
          init(alvo: C?) { this.alvo = alvo; }
          clear() -> Nil { this.alvo = nil; }
          peek() -> Int {
            if (this.alvo != nil) {
              this.clear()
              return this.alvo.n
            }
            return 0
          }
        }
        print(P(C()).peek())
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Only instances have properties." in captured.err
    assert "the refinement of `this.alvo` (was `C`)" in captured.err


def test_narrowing_write_with_dynamic_index_still_drops(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        val xs: List[Int?] = [1, nil]
        var i = 0
        if (xs[0] != nil) {
          xs[i] = nil
          print(xs[0] + 1)
        }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Operands must be numbers." in captured.err


def test_narrowing_write_in_another_list_over_drops_by_design(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Precisão declarada (ADR-0141): sem análise de alias, escrever `ys[0]` também derruba
    # o refino de `xs[0]` — mesmo índice literal, listas que podem ser a mesma. O caso é
    # escopo da análise de alias/escape adiada no ADR-0107; aqui ele fica fixado como
    # conservador, não como promessa de precisão. Se a fatia 2 entrar, este teste muda.
    lox = check(
        """
        val xs: List[String?] = ["a"]
        val ys: List[String?] = ["b"]
        if (xs[0] != nil) {
          ys[0] = nil
          print(len(xs[0]))
        }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Expected a string, a list or a map, found" in captured.err
    assert "the refinement of `xs[0]` (was `String`) was dropped by the field/index write" in (
        captured.err
    )


def test_narrowing_a_field_of_this() -> None:
    lox = check(
        """
        class P {
          var nome: String?;
          init(nome: String?) { this.nome = nome; }
          tamanho() -> Int {
            if (this.nome != nil) {
              return len(this.nome)
            }
            return 0
          }
        }
        print(P("abc").tamanho())
        """
    )

    assert lox.reporter.had_error is False


def test_narrowing_of_this_field_is_dropped_by_a_call(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        class P {
          var nome: String?;
          init(nome: String?) { this.nome = nome; }
          clear() -> Nil { this.nome = nil; }
          peek() -> Int {
            if (this.nome != nil) {
              this.clear()
              return len(this.nome)
            }
            return 0
          }
        }
        print(P("abc").peek())
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Expected a string, a list or a map, found" in captured.err


def test_pure_native_in_an_expected_context_keeps_the_field_refinement() -> None:
    # `val n: Int = len(...)` passa por `_check`, que antes invalidava como chamada
    # de usuário (divergia de `visit_call_expr`, ADR-0144).
    lox = check(
        """
        class C {
          var n: Int = 1
        }
        class H {
          var x: Any = nil
        }
        val h = H()
        h.x = C()
        if (h.x is C) {
          val n: Int = len("ab")
          h.x.n = 5
          print(h.x.n)
        }
        """
    )

    assert lox.reporter.had_error is False


def test_dropped_refinement_names_the_call_that_dropped_it(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        class P {
          var nome: String?;
          init(nome: String?) { this.nome = nome; }
        }
        fn clear(p: P) -> Nil {
          p.nome = nil;
        }

        val p = P("a")
        if (p.nome != nil) {
          clear(p)
          print(len(p.nome))
        }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "the refinement of `p.nome` (was `String`) was dropped by the call on line 12" in (
        captured.err
    )
    assert "re-narrow with `is`/`as` or bind it to a local" in captured.err


def test_dropped_refinement_names_the_assignment_that_dropped_it(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        class C {
          var n: Int = 1;
        }
        var s: Any = C()
        if (s is C) {
          s = nil
          print(s.n)
        }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "the refinement of `s` (was `C`) was dropped by the assignment on line 7" in (
        captured.err
    )


def test_dropped_refinement_names_capture_invalidation(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        var src: String? = "a"
        fn touch() -> Nil {
          src = nil;
        }
        if (src != nil) {
          touch()
          print(len(src))
        }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "was dropped by the call that may reassign a captured variable on line 7" in (
        captured.err
    )


def test_dropped_refinement_names_the_iteration_that_dropped_it(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        class It {
          var i: Int = 0;
          fn iter() -> It { return this; }
          fn next() -> Int? {
            if (this.i < 2) {
              this.i = this.i + 1;
              return this.i;
            }
            return nil;
          }
        }
        class C {
          var n: Int = 1;
        }
        class H {
          var x: Any = nil;
        }
        val h = H()
        h.x = C()
        val it = It()
        if (h.x is C) {
          for y in it {
            print(h.x.n)
          }
        }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "was dropped by the iteration over a user type" in captured.err


def test_dropped_refinement_names_the_write_that_dropped_it(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        class P {
          var nome: String?;
          init(nome: String?) { this.nome = nome; }
        }
        val p = P("a")
        val q = P("b")
        if (p.nome != nil) {
          q.nome = nil
          print(len(p.nome))
        }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "the refinement of `p.nome` (was `String`) was dropped by the field/index write" in (
        captured.err
    )


def test_dropped_index_refinement_renders_the_literal_path(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        val m: Map[String, String?] = {"k": "v"}
        if (m["k"] != nil) {
          m["k"] = nil
          print(len(m["k"]))
        }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert 'the refinement of `m["k"]` (was `String`)' in captured.err


def test_storage_type_ignores_narrowing() -> None:
    source = """
    val x: Int? = 1
    if (x != nil) {
      print(x)
    }
    """
    reporter = ErrorReporter()
    statements = Parser(Scanner(source, reporter).scan_tokens(), reporter=reporter).parse()
    assert statements is not None

    resolver = Resolver(Interpreter(reporter), reporter)
    resolver.resolve(statements)
    checker = Checker(scope_environment=resolver.scope_environment)
    result = checker.check(statements)

    assert not result.diagnostics
    variables = [
        node for node in checker.types if isinstance(node, Variable) and node.name.lexeme == "x"
    ]
    narrowed = [node for node in variables if checker.types[node] == INT]
    assert narrowed
    for node in narrowed:
        assert is_nilable(checker.storage_types[node])


def test_storage_type_of_narrowed_field_is_declared() -> None:
    source = """
    class P {
      var nome: String?;
      init(n: String?) { this.nome = n; }
    }
    val p = P("a")
    if (p.nome != nil) {
      print(len(p.nome))
    }
    """
    reporter = ErrorReporter()
    statements = Parser(Scanner(source, reporter).scan_tokens(), reporter=reporter).parse()
    assert statements is not None

    resolver = Resolver(Interpreter(reporter), reporter)
    resolver.resolve(statements)
    checker = Checker(scope_environment=resolver.scope_environment)
    result = checker.check(statements)

    assert not result.diagnostics
    fields = [
        node for node in checker.types if isinstance(node, Get) and node.name.lexeme == "nome"
    ]
    narrowed = [node for node in fields if checker.types[node] == STRING]
    assert narrowed
    for node in narrowed:
        assert is_nilable(checker.storage_types[node])


def test_narrowing_after_while_uses_the_false_condition(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        var x: Int? = 1
        while (x != nil) {
          x = nil
        }
        print(x + 1)
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Operands must be numbers." in captured.err


def test_narrowing_in_and_and_while() -> None:
    lox = check(
        """
        val nome: String? = "Ana"
        val outro: String? = "Bia"

        if (nome != nil and outro != nil) {
          print(len(nome))
        }

        while (nome != nil) {
          print(len(nome))
        }
        """
    )

    assert lox.reporter.had_error is False


def test_generic_functions_identity_map_filter_and_context() -> None:
    lox = check(
        """
        fn id[T](x: T) -> T {
          return x;
        }

        fn map[T, U](xs: List[T], f: fn(T) -> U) -> List[U] {
          val out: List[U] = [];
          for x in xs {
            out.push(f(x));
          }
          return out;
        }

        fn filter[T](xs: List[T], f: fn(T) -> Bool) -> List[T] {
          val out: List[T] = [];
          for x in xs {
            if (f(x)) {
              out.push(x);
            }
          }
          return out;
        }

        fn first[T](xs: List[T]) -> T? {
          for x in xs {
            return x;
          }
          return nil;
        }

        fn empty[T]() -> List[T] {
          return [];
        }

        fn identity[T](xs: List[T]) -> List[T] {
          return xs;
        }

        print(id(1));
        print(id("a"));
        print(map([1, 2, 3], fn(x) => x * 2));
        print(filter([1, 2, 3], fn(x) => x > 1));
        print(first([1, 2]));
        val vazio: Int? = first([]);
        print(vazio);
        val xs: List[Int] = empty();
        print(xs);
        val nested: List[Int] = identity(empty());
        print(nested);
        """
    )

    assert lox.reporter.had_error is False


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (
            "fn soma[T](a: T, b: T) -> T { return a + b; }",
            "Operands must be numbers.",
        ),
        (
            "fn empty[T]() -> List[T] { return []; } print(empty());",
            "Can't infer type argument(s) 'T'.",
        ),
        (
            "fn id[T](x: T) -> T { return x; } val f = id;",
            "Generic function 'id' can't be used as a value yet",
        ),
        (
            "fn id[T](x: T) -> T { return x; }"
            " fn map[T, U](xs: List[T], f: fn(T) -> U) -> List[U]"
            " { return []; }"
            " print(map([1], id));",
            "Generic function 'id' can't be used as a value yet",
        ),
        (
            "fn f[T, T](x: T) -> T { return x; }",
            "Type parameter 'T' is already declared.",
        ),
        (
            "fn f[Int](x: Int) -> Int { return x; }",
            "Type parameter can't be named 'Int'.",
        ),
        (
            "fn grow[T](x: T) -> Int { return grow([x]); } print(grow(1));",
            "Polymorphic recursion is not supported yet",
        ),
        (
            "class Box { get[T](x: T) -> T { return x; } }",
            "Generic methods aren't supported yet.",
        ),
        (
            "fn f[T](m: Map[T, Int]) -> Int { return 0; }",
            "Map keys must be String, Int or Bool.",
        ),
        (
            "fn f[T](x: T) -> T { return 1; }",
            "Expected T, found Int.",
        ),
    ],
)
def test_generic_errors(source: str, message: str, capsys: pytest.CaptureFixture[str]) -> None:
    lox = check(source)
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert message in captured.err


def test_generic_constraints_accept_ord_num_and_interfaces() -> None:
    lox = check(
        """
        fn max[T: Ord](a: T, b: T) -> T {
          return a if a > b else b;
        }

        fn twice[T: Num](x: T) -> T {
          return x + x;
        }

        fn resto[T: Num](a: T, b: T) -> T {
          return a % b;
        }

        interface Nomeavel {
          fn nome() -> String;
        }

        class Pessoa implements Nomeavel {
          fn nome() -> String { return "pessoa"; }
        }

        fn chamar[T: Nomeavel](x: T) -> String {
          return x.nome();
        }

        print(max(1, 2));
        print(max("a", "b"));
        print(twice(2.0));
        print(resto(7, 4));
        print(chamar(Pessoa()));
        """
    )

    assert lox.reporter.had_error is False


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (
            "fn f[T: Ord](a: T, b: T) -> T { return a + b; }",
            "needs a 'Num' constraint",
        ),
        (
            "fn f[T: Num](a: T, b: T) -> Bool { return a < b; }",
            "Comparisons need the same type parameter constrained by 'Ord'.",
        ),
        (
            "fn f[T: Desconhecida](x: T) -> T { return x; }",
            "Unknown constraint 'Desconhecida'.",
        ),
        (
            "fn f[T: Num](x: T) -> T { return x / x; }",
            "Operator '/' always returns Float",
        ),
        (
            "fn f[T: Ord + Ord](x: T) -> T { return x; }",
            "Constraint 'Ord' is already declared.",
        ),
        (
            "fn f[T](x: T) -> String { return x.nome(); }",
            "has no method 'nome'; add an interface bound.",
        ),
        (
            "fn max[T: Ord](a: T, b: T) -> T { return a; } print(max(true, false));",
            "doesn't satisfy constraint 'Ord'.",
        ),
        (
            'fn twice[T: Num](x: T) -> T { return x + x; } print(twice("a"));',
            "doesn't satisfy constraint 'Num'.",
        ),
        (
            "fn max[T: Ord](a: T, b: T) -> T { return a; }"
            " fn bad[T: Num](a: T, b: T) -> T { return max(a, b); }",
            "doesn't satisfy constraint 'Ord'.",
        ),
    ],
)
def test_generic_constraint_errors(
    source: str, message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    lox = check(source)
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert message in captured.err


def test_generic_function_can_recurse_with_same_type_arguments() -> None:
    lox = check(
        """
        fn length[T](xs: List[T]) -> Int {
          if (len(xs) == 0) { return 0; }
          return 1 + length(xs);
        }

        print(length([1, 2, 3]));
        """
    )

    assert lox.reporter.had_error is False


def test_is_narrows_union_and_else() -> None:
    lox = check(
        """
        fn f(x: Int | String) -> String {
          if (x is Int) {
            return "int";
          } else {
            print(len(x));
          }
          return x;
        }
        """
    )

    assert lox.reporter.had_error is False


def test_is_narrows_until_early_return() -> None:
    lox = check(
        """
        fn f(x: Int | String) -> String {
          if (x is Int) {
            return "int";
          }
          return x;
        }
        """
    )

    assert lox.reporter.had_error is False


def test_is_narrowing_does_not_promote_numbers() -> None:
    lox = check(
        """
        fn soInt(x: Int | Float) -> Int {
          if (x is Float) { return 0; }
          return x;
        }

        fn soFloat(x: Int | Float) -> Float {
          if (x is Float) { return x; }
          return 0.0;
        }
        """
    )

    assert lox.reporter.had_error is False


def test_is_gives_context_to_empty_literals() -> None:
    lox = check(
        """
        print([] is List[Int]);
        print({} is Map[String, Int]);
        """
    )

    assert lox.reporter.had_error is False


def test_is_narrows_class_to_subclass() -> None:
    lox = check(
        """
        class Animal { init() {} }
        class Dog(Animal) {
          init() { super.init(); }
          bark() -> String { return "woof"; }
        }

        fn fala(a: Animal) -> String {
          if (a is Dog) {
            return a.bark();
          }
          return "...";
        }
        """
    )

    assert lox.reporter.had_error is False


def test_is_narrows_any_to_list() -> None:
    lox = check(
        """
        val xs: Any = [1, 2];
        if (xs is List[Int]) {
          print(xs[0] + 1);
        }
        """
    )

    assert lox.reporter.had_error is False


def test_lambda_records_function_types_for_runtime_narrowing() -> None:
    lox = check("val a: fn(Int) -> Int = fn(x) => x * 2\nval b = fn(x: Int) -> Int => x\n")

    assert lox.reporter.had_error is False
    assert lox.last_checker is not None
    assert len(lox.last_checker.function_types) == 2


def test_is_accepts_function_types() -> None:
    lox = check(
        """
        fn f(x: Any) -> Bool {
          return x is fn(Int) -> Int;
        }
        """
    )

    assert lox.reporter.had_error is False


def test_as_accepts_function_types_from_any() -> None:
    lox = check(
        """
        fn dobro(x: Int) -> Int { return x * 2; }
        val f: Any = dobro;
        val g = f as fn(Int) -> Int;
        print(g(2));
        """
    )

    assert lox.reporter.had_error is False


def test_as_rejects_incompatible_function_types(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        fn texto(x: String) -> String { return x; }
        val g = texto as fn(Int) -> Int;
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Can't cast fn(String) -> String to fn(Int) -> Int." in captured.err


def test_is_result_is_bool() -> None:
    lox = check(
        """
        val b: Bool = 1 is Int;
        print(b);
        """
    )

    assert lox.reporter.had_error is False


def test_interpolation_types_are_clean() -> None:
    lox = check(
        """
        val nome = "Ana"
        val oi: String = "Oi, ${nome}!"
        val conta: String = "1 + 2 = ${1 + 2}"
        val mapa: String = "mapa: ${{"a": 1}}"
        val lista: String = "lista: ${[1, 2]}"
        val n: Int = len("${nome}")
        print(oi)
        print(conta)
        print(mapa)
        print(lista)
        print("${nome}${n}")
        print("${nil}")
        """
    )

    assert lox.reporter.had_error is False


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (
            'val i: Int = "x ${1}";',
            "Expected Int, found String.",
        ),
        (
            'print("${naoexiste}");',
            "Undefined variable 'naoexiste'.",
        ),
        (
            'print("${[1, "a"]}");',
            "List elements must have a common type; found Int and String.",
        ),
        (
            'print("${}");',
            "Expect expression.",
        ),
    ],
)
def test_interpolation_type_errors(
    source: str, message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    lox = check(source)
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert message in captured.err


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (
            "val xs: List[Int] = [1]; val ys: List[Float] = xs;",
            "Expected List[Float], found List[Int].",
        ),
        (
            "val xs: List[Int] = [1]; val ys: List[Any] = xs;",
            "Expected List[Any], found List[Int].",
        ),
        (
            'val xs = [1, "a"];',
            "List elements must have a common type; found Int and String.",
        ),
        (
            "val xs = [];",
            "Can't infer the element type of an empty list",
        ),
        (
            'val xs: List[Int] = [1]; xs.push("a");',
            "Expected Int, found String.",
        ),
        (
            'val xs: List[Int] = [1]; print(xs["a"]);',
            "List index must be an integer, found String.",
        ),
        (
            'val xs: List[Int] = [1]; xs[0] = "a";',
            "Expected Int, found String.",
        ),
        (
            "val xs: List[Int] = [1, 2.0];",
            "Expected Int, found Float.",
        ),
        (
            "print(len(3));",
            "Expected a string, a list or a map, found Int.",
        ),
        (
            "val xs: List[Int] = [1]; print(xs.foo);",
            "Undefined property 'foo'.",
        ),
        (
            "val xs: List[Int] = [1]; for x in xs { val y: String = x; }",
            "Expected String, found Int.",
        ),
        (
            'fn f(xs: List[Int]) -> Int { return len(xs); } f([1, "a"]);',
            "Expected Int, found String.",
        ),
        (
            "fn len(x: Int) -> Int { return x; }",
            "Can't redefine builtin 'len'.",
        ),
        (
            "class range {}",
            "Can't redefine builtin 'range'.",
        ),
        (
            "print(str(1, 2));",
            "Expected 1 arguments but got 2.",
        ),
    ],
)
def test_list_type_errors(source: str, message: str, capsys: pytest.CaptureFixture[str]) -> None:
    lox = check(source)
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert message in captured.err


def test_clock_is_a_regular_name_after_removal() -> None:
    lox = check("val clock = 1; print(clock);")

    assert lox.reporter.had_error is False


def test_builtin_shadowing_is_local_only() -> None:
    lox = check(
        """
        fn f(len: Int) -> Int {
          return len;
        }

        val s: String = str(1);
        val r: String = repr([1]);
        val vazio: Int = len([]);
        val misto: String = str([1, "a"]);
        print(f(3));
        print(s);
        print(r);
        print(vazio);
        print(misto);
        """
    )

    assert lox.reporter.had_error is False


def test_casts_parse_and_math_are_typed() -> None:
    lox = check(
        """
        val i = 3.9 as Int;
        val f = 3 as Float;
        val n: Int? = Int.parse("42");
        val g: Float? = Float.parse("3.5");
        val a = math.abs(-3);
        val b = math.abs(-3.5);
        val c = math.min(1, 2.0);
        val d = math.floor(3.9);
        val e = math.sqrt(9.0);
        val h = math.clamp(10, 0, 5);
        val ci: Int = math.min(1, 2);
        val cf: Float = math.min(1, 2.0);
        val cd: Int = math.floor(3.9);
        print(i); print(f); print(n); print(g);
        print(a); print(b); print(c); print(d); print(e); print(h);
        print(ci); print(cf); print(cd);
        """
    )

    assert lox.reporter.had_error is False


# --- promoção Int -> Float é só aritmética (ADR-0059) -------------------------


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("val y: Float = 2;", "Expected Float, found Int. Write `2.0` or use `2 as Float`."),
        (
            "var x: Float = 1.5; x = 2;",
            "Expected Float, found Int. Write `2.0` or use `2 as Float`.",
        ),
        (
            "fn f(x: Float) -> Int { return 0; } f(2);",
            "Argument 1: Expected Float, found Int.",
        ),
        ("fn f() -> Float { return 2; }", "Expected Float, found Int."),
        (
            "fn f(x: Float = 1) -> Float { return x; }",
            "Expected Float, found Int.",
        ),
        ("val xs: List[Float] = [1];", "Expected Float, found Int."),
        ('val m: Map[String, Float] = { "a": 1 };', "Expected Float, found Int."),
        (
            "class P { var x: Float; init() { this.x = 2; } }",
            "Expected Float, found Int.",
        ),
    ],
)
def test_int_float_promotion_is_rejected_outside_arithmetic(
    source: str, message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Kotlin-like: anotação/atribuição/argumento/retorno exigem `Float` explícito."""
    lox = check(source)
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert message in captured.err


def test_arithmetic_promotion_still_works() -> None:
    lox = check(
        """
        val a = 1 + 2.0;
        val b = 4 / 2;
        val c = 1 == 1.0;
        val d = 1 < 2.5;
        val e: Float = 2 ** 0.5;
        """
    )

    assert lox.reporter.had_error is False


def test_explicit_conversion_is_the_escape_hatch() -> None:
    lox = check(
        """
        val a: Float = 2 as Float;
        var b: Float = 1.5;
        b = 2 as Float;
        fn f(x: Float = 1.0) -> Float { return x; }
        print(a); print(b); print(f());
        """
    )

    assert lox.reporter.had_error is False


@pytest.mark.parametrize(
    "source, message",
    [
        ('val x = "1" as Int;', "Can't cast String to Int."),
        ("val x = 1 as Int | String;", "as doesn't support union types"),
        ('val x = math.abs("1");', "math.abs() expects numbers."),
        ('val x = math.floor("1");', "Expected Float, found String."),
        ("val x = Int.parse(1);", "Expected String, found Int."),
        ("val x = Float.parse(1);", "Expected String, found Int."),
    ],
)
def test_cast_parse_and_math_errors(
    source: str, message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    lox = check(source)
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert message in captured.err


def test_tuple_inference_variance_and_operations() -> None:
    lox = check(
        """
        class Animal {}
        class Dog(Animal) {}

        val dog: (Dog, Int) = (Dog(), 1)
        val animal: (Animal, Int) = dog
        print(animal[1])
        print(len((1, "a", true)))
        print((1, "a") == (1.0, "a"))
        print((1, (2, "x"))[1][1])
        """
    )

    assert lox.reporter.had_error is False


def test_tuple_destructuring_with_annotation_and_var() -> None:
    lox = check(
        """
        val (a, b) = (1, "x")
        print(a + 1)
        print(len(b))
        var (c, d): (Int, String) = (2, "y")
        c = c + 1
        print(d)
        """
    )

    assert lox.reporter.had_error is False


def test_tuple_any_can_be_destructured_with_annotation() -> None:
    lox = check(
        """
        val x: Any = (1, "a")
        val (a, b): (Int, String) = x
        print(a + 1)
        print(len(b))
        """
    )

    assert lox.reporter.had_error is False


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("print((1, 2)[2])", "Tuple index 2 out of bounds for length 2."),
        (
            "val (a, b) = (1, 2, 3)",
            "Destructuring expects 2 values, found 3.",
        ),
        (
            "val (a, b) = [1, 2]",
            "Can only destructure tuples, found List[Int].",
        ),
        (
            "val x: Any = (1, 2)\nval (a, b) = x",
            "Can't destructure Any; add a tuple annotation.",
        ),
        (
            "val (a, a) = (1, 2)",
            "Variable 'a' is declared twice in this destructuring.",
        ),
        (
            "val (a, (b, a)) = (1, (2, 3))",
            "Variable 'a' is declared twice in this destructuring.",
        ),
        (
            "val (a, (b, c)) = (1, (2, 3, 4))",
            "Destructuring expects 2 values, found 3.",
        ),
        (
            "val (a, (b, c)) = (1, 2)",
            "Can only destructure tuples, found Int.",
        ),
        (
            "val (a, (b, c)): (Int, (String, Bool)) = (1, (2, true))",
            "Expected String, found Int.",
        ),
        (
            'print((1, 2)["a"])',
            "Tuple index must be an integer, found String.",
        ),
        (
            "val (a, b): (Int, String) = (1, 2)",
            "Expected String, found Int.",
        ),
    ],
)
def test_tuple_checker_errors(
    source: str, message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    lox = check(source)
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert message in captured.err


def test_tuple_dynamic_index_is_a_union(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        val t: (Int, String) = (1, "a")
        var i = 0
        print(t[i] + 1)
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Operands must be numbers." in captured.err


def test_tuple_iteration_is_and_as() -> None:
    lox = check(
        """
        val t = (1, "a")
        for x in t { print(x) }
        print((1, "a") is (Int, String))
        val any: Any = (2, "b")
        val (n, s) = any as (Int, String)
        print(n)
        print(s)
        val x: Any = (3, "c")
        if (x is (Int, String)) { print(x[0] + 1) }
        """
    )

    assert lox.reporter.had_error is False


def test_tuple_as_incompatible_is_rejected(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check('print((1, "a") as (Int, Int))')
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Can't cast (Int, String) to (Int, Int)." in captured.err


def test_generic_class_inference_members_and_interop() -> None:
    lox = check(
        """
        class Box[T] {
          var value: T
          init(value: T) { this.value = value }
          get() -> T { return this.value }
          set(v: T) -> Nil { this.value = v }
        }
        class Pair[A, B] {
          val first: A
          val second: B
          init(first: A, second: B) { this.first = first; this.second = second }
          swap() -> Pair[B, A] { return Pair(this.second, this.first) }
        }
        fn first[T](b: Box[T]) -> T { return b.get() }
        fn make[T](x: T) -> Box[T] { return Box(x) }

        val b: Box[Int] = Box(1)
        b.set(2)
        print(b.get())
        print(first(Box(7)))
        print(make("x").get())
        val p = Pair(1, "a")
        val q: Pair[String, Int] = p.swap()
        print(q.first)
        """
    )

    assert lox.reporter.had_error is False


def test_published_generic_class_types_have_a_deterministic_order() -> None:
    """CHK-HRD.13: o contrato publica instanciações em ordem canônica, não de hash."""
    lox = check(
        """
        class Zeta[T] {
          var value: T
          init(value: T) { this.value = value }
        }
        class Alpha[T] {
          var value: T
          init(value: T) { this.value = value }
        }
        val zs = Zeta("s")
        val zi = Zeta(1)
        val ab = Alpha(true)
        """
    )
    assert lox.reporter.had_error is False, [
        item.message for item in lox.reporter.batch().diagnostics
    ]
    checker = lox.last_checker
    assert checker is not None
    artifacts = checker.artifacts()

    assert [display(ty) for ty in artifacts.generic_classes] == [
        "Alpha[Bool]",
        "Zeta[Int]",
        "Zeta[String]",
    ]
    assert checker.concrete_class_types() == artifacts.generic_classes


def test_generic_class_without_init_needs_annotation() -> None:
    lox = check(
        """
        class Empty[T] {}
        val e: Empty[Int] = Empty()
        print(e)
        """
    )

    assert lox.reporter.had_error is False


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (
            "class Box[T] { var v: T\n  init(v: T) { this.v = v } }\nval a: Box[Int] = Box(1)\n"
            "val b: Box[Any] = a",
            "Expected Box[Any], found Box[Int].",
        ),
        (
            "class Box[T] { var v: T\n  init(v: T) { this.v = v } }\nval b: Box = Box(1)",
            "Class 'Box' needs 1 type argument(s)",
        ),
        (
            "class Box[T] { var v: T\n  init(v: T) { this.v = v } }\nval b: Box[Int, String] = Box(1)",
            "Box expects 1 type argument(s), got 2.",
        ),
        (
            "class Empty[T] {}\nval e = Empty()",
            "Can't infer type argument(s) 'T' for 'Empty'",
        ),
        (
            "class Box[T] { var v: T\n  init(v: T) { this.v = v } }\nval a: Any = 1\nval b = Box(a)",
            "Can't infer type argument 'T' from Any.",
        ),
        (
            """class Box[T] { var v: T
  init(v: T) { this.v = v } }
print(Box(1) is Box[Int])""",
            "is doesn't support type arguments on classes yet.",
        ),
        (
            """class Box[T] { var v: T
  init(v: T) { this.v = v } }
print(Box(1) as Box[Int])""",
            "as doesn't support type arguments on classes yet.",
        ),
        (
            "class Box[T] {}\nclass C(Box[Int]) {}",
            "Generic superclasses aren't supported yet.",
        ),
    ],
)
def test_generic_class_errors(
    source: str, message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    lox = check(source)
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert message in captured.err


def test_enum_match_and_result() -> None:
    lox = check(
        """
        enum Cor { Vermelho, Verde, Azul }
        enum Shape { Circle(Float), Rect(Float, Float) }

        val c = Cor.Verde
        val s: Shape = Shape.Circle(2.0)
        val area = match s {
          Shape.Circle(r) => 3.14 * r * r
          Shape.Rect(w, h) => w * h
        }
        print(area)

        fn parse(n: Int) -> Result[Int, String] {
          if (n > 0) { return Result.Ok(n) }
          return Result.Err("negativo")
        }
        val r = parse(3)
        val msg = match r {
          Result.Ok(v) => "ok ${v}"
          Result.Err(e) => "erro ${e}"
        }
        print(msg)
        print(c == Cor.Verde)
        """
    )

    assert lox.reporter.had_error is False


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (
            "enum Cor { Vermelho, Verde }\nprint(match Cor.Vermelho { Cor.Vermelho => 1 })",
            "Non-exhaustive match; missing Cor.Verde.",
        ),
        (
            "enum Cor { Vermelho, Verde }\n"
            "print(match Cor.Vermelho { Cor.Vermelho => 1, Cor.Vermelho => 2 })",
            "Unreachable match arm.",
        ),
        (
            "enum Cor { Vermelho, Verde }\nprint(match Cor.Vermelho { _ => 1, Cor.Verde => 2 })",
            "Unreachable match arm.",
        ),
        (
            "enum Cor { Vermelho }\nprint(match Cor.Vermelho { Cor.Verde => 1 })",
            "Unknown variant 'Verde'.",
        ),
        (
            """enum E { A }
val x = E.A
print(x is E[Int])""",
            "Enum 'E' isn't generic.",
        ),
        (
            "enum E { A, A }",
            "Variant 'A' is already declared.",
        ),
        (
            "enum Result { A }",
            "Can't redefine builtin 'Result'.",
        ),
        (
            "val r = Result.Ok(1)",
            "Can't infer type argument(s) 'E'.",
        ),
        (
            'enum Shape { Circle(Float) }\nval s = Shape.Circle("x")',
            "Argument 1: Expected Float, found String.",
        ),
        (
            "enum Cor { Vermelho }\nprint(match Cor.Vermelho { Cor.Vermelho(x) => 1 })",
            "expects 0 binding(s), got 1.",
        ),
    ],
)
def test_enum_match_errors(source: str, message: str, capsys: pytest.CaptureFixture[str]) -> None:
    lox = check(source)
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert message in captured.err


def test_literal_match() -> None:
    lox = check(
        """
        val i = match 2 { 1 => "one", 2 => "two", _ => "many" }
        val s = match "b" { "a" => 1, "b" => 2, _ => 3 }
        val b = match true { false => 0, true => 1, _ => 2 }
        val n = match nil { nil => 1, _ => 2 }
        val neg = match -1 { -1 => 1, 0 => 2, _ => 3 }
        val exact = match 1 { 1 => "one" }
        val text = match "x" { "x" => 1 }
        val only_nil = match nil { nil => 1 }
        val flag = match true { true => 1, false => 0 }
        val literal_inferred = match 7 { 7 => "seven" }
        print(i)
        print(s)
        print(b)
        print(n)
        print(neg)
        print(exact)
        print(text)
        print(only_nil)
        print(flag)
        print(literal_inferred)
        """
    )

    assert lox.reporter.had_error is False


def test_literal_match_uses_the_valued_domain_of_a_val() -> None:
    lox = check(
        """
        val letter = "a"
        val answer = 42
        val maybe = nil
        print(match letter { "a" => "A" })
        print(match answer { 42 => "answer" })
        print(match maybe { nil => "none" })
        """
    )

    assert lox.reporter.had_error is False


def test_literal_match_narrows_by_equality() -> None:
    lox = check(
        """
        fn classify(n: Int) -> String {
          if (n == 1) {
            return match n {
              1 => "one"
            }
          }
          if (n != 2) {
            return "other"
          }
          return match n {
            2 => "two"
          }
        }

        fn flag(b: Bool) -> Int {
          return match b {
            true => 1
            false => 0
          }
        }

        print(classify(1))
        print(flag(true))
        """
    )

    assert lox.reporter.had_error is False


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("print(match 1 { 2 => 1 })", "Non-exhaustive match; missing 1."),
        ("print(match true { true => 1 })", "Non-exhaustive match; missing false."),
        (
            'print(match "a" { "b" => 1 })',
            'Non-exhaustive match; missing "a".',
        ),
        (
            "fn f(n: Int) -> Int { if (n == 1) { return match n { 2 => 1 } } return 0 }",
            "Non-exhaustive match; missing 1.",
        ),
        (
            'print(match 1 { "x" => 1, _ => 2 })',
            "Pattern of type String doesn't match Int.",
        ),
        ("print(match 1 { 1 => 1, 1 => 2, _ => 3 })", "Unreachable match arm."),
        (
            "enum C { A }\nprint(match C.A { C.A => 1, 1 => 2, _ => 3 })",
            "Literal patterns only match Int, String, Bool or nil",
        ),
        (
            "enum C { A }\nprint(match 1 { C.A => 1, _ => 2 })",
            "Enum variant patterns don't match Int",
        ),
        (
            "print(match true { 1 => 1, _ => 2 })",
            "Pattern of type Int doesn't match Bool.",
        ),
        (
            "print(match 1 { true => 1, _ => 2 })",
            "Pattern of type Bool doesn't match Int.",
        ),
        (
            "print(match false { false => 1, false => 2, _ => 3 })",
            "Unreachable match arm.",
        ),
        (
            'print(match "a" { "a" => 1, "a" => 2, _ => 3 })',
            "Unreachable match arm.",
        ),
        (
            "print(match nil { nil => 1, nil => 2, _ => 3 })",
            "Unreachable match arm.",
        ),
        (
            "val x: Int? = 1\nprint(match x { _ => 1 })",
            "match requires an enum, Int, String, Bool or nil value",
        ),
        (
            "val x = 1 as Any\nprint(match x { _ => 1 })",
            "match requires an enum, Int, String, Bool or nil value",
        ),
    ],
)
def test_literal_match_errors(
    source: str, message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    lox = check(source)
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert message in captured.err


def test_exceptions_typed_catch_and_finally() -> None:
    lox = check(
        """
        class MyError(Exception) {
          init(msg: String) { this.message = msg }
        }

        fn first() -> Int {
          try {
            raise MyError("x")
          } except MyError as e {
            return 1
          } finally {
            print("fim")
          }
        }

        try { print(1 / 0) }
        except RuntimeError as e { print(e.message); print(e.site) }

        try { raise MyError("x") }
        except RuntimeError as e { print("runtime") }
        except Exception as e { print("generico"); print(e.site) }

        print(first())
        print(Exception("base").message)
        print(Exception("base").site)
        print(RuntimeError("runtime").message)
        """
    )

    assert lox.reporter.had_error is False


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("raise 1;", "Can only raise Exception instances, found Int."),
        ("raise;", "Can't re-raise outside of an except block."),
        (
            "try { print(1) } except Foo as e { print(e) }",
            "Unknown exception type 'Foo'.",
        ),
        (
            "class X {}\nraise X();",
            "Can only raise Exception instances, found X.",
        ),
        (
            "try { print(1) } except Exception as e { print(e) } "
            "except RuntimeError as e { print(e) }",
            "Catch-all 'Exception' must be the last handler.",
        ),
        ("try { print(1) }", "Try needs at least one 'except' or 'finally'."),
    ],
)
def test_exception_errors(source: str, message: str, capsys: pytest.CaptureFixture[str]) -> None:
    lox = check(source)
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert message in captured.err


def test_interfaces_defaults_superclass_and_types_are_clean() -> None:
    lox = check(
        """
        interface Forma {
          area() -> Int
          fn nome() -> String { return "forma" }
          fn descricao() -> String { return "${this.nome()}:${this.area()}" }
        }

        interface Nomeavel {
          fn nome() -> String
        }

        class Base {
          fn nome() -> String { return "base" }
        }

        class Filho(Base) implements Forma {
          fn area() -> Int { return 7 }
        }

        class Outro implements Forma, Nomeavel {
          fn area() -> Int { return 2 }
          fn nome() -> String { return "outro" }
        }

        class Caixa[T] implements Nomeavel {
          val valor: T
          fn init(valor: T) { this.valor = valor }
          fn nome() -> String { return "caixa" }
        }

        val f: Forma = Filho()
        val g: Forma? = nil
        val xs: List[Forma] = [f, Outro()]
        val c: Nomeavel = Caixa(1)

        fn escolher(x: Forma) -> Forma { return x }

        class Concreto implements Forma {
          fn area() -> Int { return 3 }
        }

        fn fabrica() -> Forma { return Concreto() }
        var atual: Forma = fabrica()
        atual = Outro()

        val implements = 1
        """
    )

    assert lox.reporter.had_error is False


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (
            "interface I { m() -> Int }\nclass C implements I { }",
            "Class 'C' must implement method 'm' of interface 'I'.",
        ),
        (
            "interface I { m(x: Int) -> Int }\n"
            "class C implements I { fn m(x: String) -> Int { return 1 } }",
            "Method 'm' is incompatible with interface 'I'",
        ),
        (
            "interface I { m(x: Int) -> Int }\n"
            "class C implements I { fn m(x: Any) -> Int { return 1 } }",
            "Method 'm' is incompatible with interface 'I'",
        ),
        (
            "interface A { m() -> Int { return 1 } }\n"
            "interface B { m() -> Int { return 2 } }\n"
            "class C implements A, B { }",
            "Class 'C' must override 'm'",
        ),
        (
            "class C implements Nope { }",
            "Unknown interface 'Nope'.",
        ),
        (
            "interface I { m() -> Int }\nclass C implements I, I { fn m() -> Int { return 1 } }",
            "Interface 'I' is already implemented.",
        ),
        (
            """interface I { m() -> Int }
print(I)""",
            "Interface 'I' is a type, not a value.",
        ),
        (
            "fn f() -> Int { { interface I { m() -> Int } } return 1 }",
            "Interfaces must be declared at top level.",
        ),
        (
            "class C implements I { fn m() -> Int { return 1 } }\ninterface I { m() -> Int }",
            "Interface 'I' must be declared before class 'C'.",
        ),
        (
            "interface I { fn init() { } }",
            "Interfaces can't declare 'init'.",
        ),
        (
            "interface I { fn m() -> Int { return this.x } }",
            "Interface 'I' has no method 'x'.",
        ),
        (
            "interface I { fn m() -> Int { } }",
            "Method 'm' must return Int on all paths.",
        ),
        (
            "interface I { fn m() -> Int { return 1 } }\nclass C implements I { val m: Int = 1 }",
            "Field 'm' conflicts with an interface method.",
        ),
    ],
)
def test_interface_errors(source: str, message: str, capsys: pytest.CaptureFixture[str]) -> None:
    lox = check(source)
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert message in captured.err


def test_coalesce_common_type_is_the_wider_side(capsys: pytest.CaptureFixture[str]) -> None:
    lox = check(
        "interface I { fn m() -> Int }\n"
        "class C implements I {\n"
        "  fn m() -> Int { return 1 }\n"
        "  fn onlyC() -> Int { return 2 }\n"
        "}\n"
        "val maybe: I | Nil = C()\n"
        "val as_c: C = maybe ?? C()\n"
        "print((maybe ?? C()).onlyC())"
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Expected C, found I." in captured.err
    assert "Interface 'I' has no method 'onlyC'." in captured.err


def test_coalesce_keeps_the_nil_from_a_nilable_right(capsys: pytest.CaptureFixture[str]) -> None:
    lox = check("val a: String? = nil\nval b: String? = nil\nval c: String = a ?? b")
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Expected String, found String | Nil." in captured.err


def test_coalesce_common_type_accepts_the_wider_target() -> None:
    lox = check(
        "interface I { fn m() -> Int }\n"
        "class C implements I { fn m() -> Int { return 1 } }\n"
        "class D(C) {}\n"
        "val maybe: I | Nil = C()\n"
        "val as_i: I = maybe ?? C()\n"
        "val narrow: D? = nil\n"
        "val as_c: C = narrow ?? C()"
    )

    assert lox.reporter.had_error is False


def test_interface_is_and_as_are_accepted() -> None:
    lox = check(
        "interface I { fn m() -> Int { return 1 } }\n"
        "class C implements I { fn m() -> Int { return 1 } }\n"
        "print(C() is I)\n"
        "print((C() as I).m())"
    )

    assert lox.reporter.had_error is False


def test_interface_as_from_class_that_does_not_implement_it(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check("interface I { fn m() -> Int }\nclass C {}\nprint(C() as I)")
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Can't cast C to I." in captured.err


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (
            "fn f(...xs: Int = 1) -> Int { return 1; }",
            "Variadic parameter can't have a default value.",
        ),
        (
            "class C { fn init(...xs: Int) {} } val c = C(1);",
            "Variadic parameters aren't supported in 'init' yet.",
        ),
        (
            "fn f(a: Int) -> Int { return a; } val xs = [1]; print(f(...xs));",
            "Spread arguments are only supported for variadic functions.",
        ),
        (
            "fn f(a: Int, ...xs: Int) -> Int { return a; } print(f(...[1, 2]));",
            "Spread arguments only fill the variadic parameter; "
            "pass the fixed parameters explicitly.",
        ),
        (
            'fn f(...xs: Int) -> Int { return 0; } val xs = ["a"]; print(f(...xs));',
            "Expected List[Int], found List[String].",
        ),
        (
            'fn f(...xs: Int) -> Int { return 0; } print(f(1, "a"));',
            "Expected Int, found String.",
        ),
        (
            "fn f(...xs: Int) -> Int { return 0; } print(f(nil));",
            "Expected Int, found Nil.",
        ),
    ],
)
def test_variadic_errors(source: str, message: str, capsys: pytest.CaptureFixture[str]) -> None:
    lox = check(source)
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert message in captured.err


def test_type_aliases_are_transparent() -> None:
    lox = check(
        """
        type UserId = Int
        type Nomes = List[String]
        type Callback = fn(Int) -> Int
        type PessoaId = Pessoa

        class Pessoa {
          val id: UserId
          fn init(id: UserId) { this.id = id }
        }

        fn eco(id: UserId) -> UserId { return id }
        val nomes: Nomes = ["a"]
        val cb: Callback = fn(x) => x
        val p: PessoaId = Pessoa(1)
        print(eco(p.id))
        print(nomes)
        print(cb(1))
        """
    )

    assert lox.reporter.had_error is False


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (
            "type A = Int; class A { fn init() {} }",
            "Name 'A' is already declared.",
        ),
        (
            "type A = B; type B = A; val x: A = 1",
            "Type alias 'A' is recursive.",
        ),
        (
            "type A = Nope; val x: A = 1",
            "Unknown type 'Nope'.",
        ),
        (
            "type A = Int; val x: A[Int] = 1",
            "Type alias 'A' isn't generic.",
        ),
        (
            "fn f() { type A = Int }",
            "Type aliases must be declared at the top level.",
        ),
        (
            "type A = Int; fn f[T: A](x: T) -> T { return x }",
            "Type alias 'A' isn't an interface.",
        ),
    ],
)
def test_type_alias_errors(source: str, message: str, capsys: pytest.CaptureFixture[str]) -> None:
    lox = check(source)
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert message in captured.err


def test_narrowing_captured_var_is_invalidated_by_call(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        var x: String? = "a"
        val clear = fn() { x = nil }
        if (x != nil) {
          clear()
          print(len(x))
        }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Expected a string, a list or a map, found String | Nil." in captured.err


def test_narrowing_captured_var_survives_before_call(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        var x: String? = "a"
        val clear = fn() { x = nil }
        if (x != nil) {
          print(len(x))
          clear()
        }
        """
    )
    capsys.readouterr()

    assert lox.reporter.had_error is False


def test_narrowing_captured_global_is_invalidated_by_call(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        var x: String? = "a"
        fn clear() -> Nil { x = nil }
        if (x != nil) {
          clear()
          print(len(x))
        }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Expected a string, a list or a map, found String | Nil." in captured.err


def test_narrowing_native_calls_do_not_invalidate_captured_var(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        var x: String? = "a"
        val clear = fn() { x = nil }
        if (x != nil) {
          print(len(x))
          print(len(x))
        }
        """
    )
    capsys.readouterr()

    assert lox.reporter.had_error is False


def test_narrowing_merges_both_branches() -> None:
    lox = check(
        """
        fn f(x: Int | String, c: Bool) -> String {
          if (c) {
            if (x is Int) { return "i" }
          } else {
            if (x is Int) { return "j" }
          }
          return x
        }
        print(f(1, true))
        """
    )

    assert lox.reporter.had_error is False


def test_narrowing_merges_one_returning_branch() -> None:
    lox = check(
        """
        fn f(x: Int | String, c: Bool) -> String {
          if (c) { return "c" }
          if (x is Int) { return "i" }
          return x
        }
        print(f(1, true))
        """
    )

    assert lox.reporter.had_error is False


def test_narrowing_merge_keeps_union_when_branches_differ(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        fn f(var x: Int | String, c: Bool) -> String {
          if (c) {
            x = 1
          } else {
            if (x is Int) { return "j" }
          }
          return x
        }
        print(f(1, true))
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Expected String, found Int | String." in captured.err


def test_narrowing_merge_keeps_refinement_when_both_assign_string() -> None:
    lox = check(
        """
        fn f(var x: Int | String, c: Bool) -> String {
          if (c) {
            if (x is Int) { x = "a" }
          } else {
            if (x is Int) { x = "b" }
          }
          return x
        }
        print(f(1, true))
        """
    )

    assert lox.reporter.had_error is False


def test_narrowing_merge_of_field_paths() -> None:
    lox = check(
        """
        class P {
          var nome: String?
          init(n: String?) { this.nome = n }
        }
        fn f(p: P, c: Bool) -> String {
          if (c) {
            if (p.nome != nil) { return p.nome }
          } else {
            if (p.nome != nil) { return p.nome }
          }
          return "vazio"
        }
        print(f(P("a"), true))
        """
    )

    assert lox.reporter.had_error is False


def test_narrowing_captured_local_inside_function(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        fn f() -> Nil {
          var x: String? = "a"
          val clear = fn() { x = nil }
          if (x != nil) {
            clear()
            print(len(x))
          }
        }
        f()
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Expected a string, a list or a map, found String | Nil." in captured.err


def test_narrowing_only_invalidates_captured_variables(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        var x: String? = "a"
        var y: String? = "b"
        val clear = fn() { x = nil }
        if (y != nil) {
          clear()
          print(len(y))
        }
        """
    )
    capsys.readouterr()

    assert lox.reporter.had_error is False


def test_narrowing_user_iterator_invalidates_captured_var(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        var x: String? = "a"
        class It {
          fn iter() -> It { return this }
          fn next() -> Int? {
            x = nil
            return nil
          }
        }
        if (x != nil) {
          for v in It() {}
          print(len(x))
        }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Expected a string, a list or a map, found String | Nil." in captured.err


def test_narrowing_for_in_does_not_leak_body_refinement(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        var x: String? = "a"
        for i in 0..1 {
          if (x != nil) {
            print(len(x))
          }
        }
        print(len(x))
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Expected a string, a list or a map, found String | Nil." in captured.err


def test_narrowing_try_ignores_returning_handler() -> None:
    lox = check(
        """
        fn f(x: Int | String, c: Bool) -> String {
          try {
            if (c) { return "c" }
            if (x is Int) { return "i" }
          } except Exception as e {
            return "e"
          }
          return x
        }
        print(f(1, true))
        """
    )

    assert lox.reporter.had_error is False


def test_narrowing_try_joins_falling_through_handler(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(
        """
        fn f(x: Int | String) -> String {
          try {
            if (x is Int) { return "i" }
          } except Exception as e {
            print(e)
          }
          return x
        }
        print(f(1))
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Expected String, found Int | String." in captured.err


def test_any_nao_e_atribuivel_a_tipo_concreto(capsys: pytest.CaptureFixture[str]) -> None:
    """`Any` é top type; o caminho de volta exige `as` (I2/I1)."""
    lox = check(
        """
        fn f(x: Int) -> Nil { print(x) }
        val a: Any = "x"
        f(a)
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Argument 1: Expected Int, found Any." in captured.err


def test_any_nao_e_indice_sem_cast(capsys: pytest.CaptureFixture[str]) -> None:
    lox = check(
        """
        val xs = [1, 2]
        val i: Any = 0.0
        print(xs[i])
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "List index must be an integer" in captured.err


def test_nil_nao_e_tipo_de_armazenamento(capsys: pytest.CaptureFixture[str]) -> None:
    for source in (
        "val n: Nil = nil",
        "fn f(n: Nil) -> Nil { return n }",
        "class C { var n: Nil }",
    ):
        lox = check(source)
        captured = capsys.readouterr()
        assert lox.reporter.had_error is True, source
        assert "of type Nil are not supported; use `Any`." in captured.err


def test_logical_right_operand_is_narrowed_by_the_left() -> None:
    lox = check(
        "fn id(x: Int) -> Int { return x }\n"
        "fn f(c: Int?) -> Int {\n"
        "  if (c != nil and id(c) == 1) { return c }\n"
        "  return 0\n"
        "}\n"
    )

    assert lox.reporter.had_error is False, [
        item.message for item in lox.reporter.batch().diagnostics
    ]


def test_cast_from_a_union_to_one_of_its_members_is_explicit() -> None:
    lox = check("val x: Int | String = 1\nprint(x as Int)\n")

    assert lox.reporter.had_error is False, [
        item.message for item in lox.reporter.batch().diagnostics
    ]


def test_cast_to_type_parameter_is_rejected_without_a_runtime_witness() -> None:
    cases = (
        (
            "fn cast[T](a: Any) -> T { return a as T }\n"
            'val boxed: Any = "abc"\nval n: Int = cast(boxed)\nprint(n + 1)\n',
            "Can't cast Any to T.",
        ),
        (
            "fn cast[T](a: Any) -> T { return a as T }\n"
            "val original: List[Any] = []\nval boxed: Any = original\n"
            'val s: List[String] = cast(boxed)\noriginal.push(1)\nprint(s[0] + "!")\n',
            "Can't cast Any to T.",
        ),
        (
            "fn unwrap[T](a: T?) -> T { return a as T }\n",
            "Can't cast T | Nil to T.",
        ),
        (
            "fn concrete[T](a: Int) -> T { return a as T }\n",
            "Can't cast Int to T.",
        ),
    )
    for source, message in cases:
        lox = check(source)
        diagnostics = lox.reporter.batch().diagnostics

        assert lox.reporter.had_error is True, source
        assert any(
            item.code is Code.INVALID_CAST and message in item.message for item in diagnostics
        ), (source, [item.message for item in diagnostics])


def test_cast_same_type_parameter_is_still_identity(tmp_path: Path) -> None:
    source = 'fn same[T](a: T) -> T { return a as T }\nprint(same("ok"))\n'
    lox = check(source)

    assert lox.reporter.had_error is False, [
        item.message for item in lox.reporter.batch().diagnostics
    ]
    path = tmp_path / "generic_identity.lx"
    path.write_text(source, encoding="utf-8")
    ran = run_cli("--engine=tree", str(path))
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "ok\n"


def test_sets_to_list_returns_a_copy_and_keeps_the_map_key_error(tmp_path: Path) -> None:
    source = (
        "from std.sets import Set, fromList\n"
        'val s = fromList(["a", "b"])\n'
        "val out = s.toList()\n"
        'out.push("c")\n'
        "print(s.toList())\n"
        "try {\n"
        "  val bad: Set[Float] = Set()\n"
        "  bad.add(1.5)\n"
        "} except RuntimeError as e {\n"
        "  print(e.message)\n"
        "}\n"
    )
    path = tmp_path / "sets_copy.lx"
    path.write_text(source, encoding="utf-8")

    checked = run_cli("--check", str(path))
    assert checked.returncode == 0, checked.stderr
    ran = run_cli("--engine=tree", str(path))
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == '["a", "b"]\nMap keys must be strings, integers or booleans.\n'


CAST_READ_ONLY_USES = [
    'val boxed: Any = ["a"]\nval xs = boxed as List[String]\nprint(xs[0])\n',
    'val boxed: Any = {"k": "a"}\nval m = boxed as Map[String, Any]\nprint(m["k"])\n',
    'val boxed: Any = [["a"]]\nval outer = boxed as List[List[String]]\n'
    "val inner = outer[0]\nprint(inner[0])\n",
    'val boxed: Any = ["a"]\nval xs = match 1 {\n  1 => boxed as List[String]\n'
    "  _ => boxed as List[String]\n}\nprint(xs[0])\n",
    'val boxed: Any = ["a"]\nval (xs, raw) = (boxed as List[String], boxed as List[Any])\n'
    "print(xs[0])\nprint(raw)\n",
    'val boxed: Any = ["a"]\nval pair = (boxed as List[String], boxed as List[Any])\n'
    "val (xs, raw) = pair\nprint(xs[0])\nprint(raw)\n",
    'val boxed: Any = ["a"]\nval pair = (boxed as List[String], 1)\nprint(pair[0][0])\n',
]


@pytest.mark.parametrize("source", CAST_READ_ONLY_USES)
def test_cast_from_any_container_read_is_accepted(source: str) -> None:
    lox = check(source)

    assert lox.reporter.had_error is False, [
        item.message for item in lox.reporter.batch().diagnostics
    ]


CAST_VIEW_MUTATIONS = [
    # Minimal #579: the broad alias mutates through the cast view.
    'val boxed: Any = ["a"]\nval xs = boxed as List[String]\n'
    'val anys = boxed as List[Any]\nanys.push(1)\njoin(xs, ",")\n',
    # Mutation through the narrow cast itself is rejected as well.
    'val boxed: Any = ["a"]\nval xs = boxed as List[String]\nxs.push("b")\n',
    # Index write on a cast list/map.
    'val boxed: Any = ["a"]\nval xs = boxed as List[String]\nxs[0] = "b"\n',
    'val boxed: Any = {"k": "a"}\nval m = boxed as Map[String, Any]\nm["k"] = "b"\n',
    'val boxed: Any = {"k": "a"}\nval m = boxed as Map[String, Int]\nm.remove("k")\n',
    # Alias of the cast view keeps the restriction.
    'val boxed: Any = ["a"]\nval xs = boxed as List[String]\nval alias = xs\nalias.push("b")\n',
    # Nested view obtained by indexing the cast container.
    'val boxed: Any = [["a"]]\nval outer = boxed as List[List[String]]\n'
    'val inner = outer[0]\ninner.push("b")\n',
    # Optional view binding keeps the same mutation restriction.
    'fn f() -> Nil {\n  val boxed: Any = ["a"]\n'
    "  var anys: List[Any]? = boxed as List[Any]\n"
    "  if anys != nil { anys.push(1) }\n}\nf()\n",
]


@pytest.mark.parametrize("source", CAST_VIEW_MUTATIONS)
def test_cast_from_any_container_mutation_is_rejected(
    source: str, capsys: pytest.CaptureFixture[str]
) -> None:
    lox = check(source)
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Can't mutate a container obtained by casting from `Any`" in captured.err
    diagnostic = next(
        item
        for item in lox.reporter.batch().diagnostics
        if item.code is Code.ANY_ACCESS
        and "Can't mutate a container obtained by casting from `Any`" in item.message
    )
    assert diagnostic.code is Code.ANY_ACCESS


CAST_STALE_READS = [
    'val xs: List[Any] = ["a"]\nval a: Any = xs\nval strings = a as List[String]\n'
    'xs.push(1)\njoin(strings, ",")\n',
    'val m: Map[String, Any] = {"k": "a"}\nval a: Any = m\n'
    'val narrow = a as Map[String, String]\nm["k"] = 1\nprint(narrow["k"])\n',
    'val xs: List[Any] = [["a"]]\nval a: Any = xs\n'
    "val outer = a as List[List[String]]\nval inner = outer[0]\n"
    "xs[0].push(1)\nprint(inner[0])\n",
    "fn corrupt(xs: List[Any]) -> Nil { xs.push(1) }\n"
    'val boxed: Any = ["a"]\nval strings = boxed as List[String]\n'
    'corrupt(boxed as List[Any])\njoin(strings, ",")\n',
    # #579 review: virtual dispatch (base pure, subclass override writes).
    'var all: List[Any] = ["a"]\nval boxed: Any = all\n'
    "val strings = boxed as List[String]\n"
    "class Base { fn m() -> Nil {} }\n"
    "class Sub(Base) { fn m() -> Nil { all.push(1) } }\n"
    'val b: Base = Sub()\nb.m()\njoin(strings, ",")\n',
    # #579 review: interface dispatch to an implementation that writes.
    'var all: List[Any] = ["a"]\nval boxed: Any = all\n'
    "val strings = boxed as List[String]\n"
    "interface I { fn m() -> Nil }\n"
    "class C implements I { fn m() -> Nil { all.push(1) } }\n"
    'val i: I = C()\ni.m()\njoin(strings, ",")\n',
    # #579 review: non-view container alias passed to a writing function.
    "fn corrupt(xs: List[Any]) -> Nil { xs.push(1) }\n"
    'fn f() -> Nil {\n  val xs: List[Any] = ["a"]\n  val boxed: Any = xs\n'
    "  val strings = boxed as List[String]\n  corrupt(xs)\n"
    '  join(strings, ",")\n}\nf()\n',
    # #579 review: callback/closure capturing the aliased container.
    "fn apply(cb: fn() -> Nil) -> Nil { cb() }\n"
    'fn f() -> Nil {\n  val xs: List[Any] = ["a"]\n  val boxed: Any = xs\n'
    "  val strings = boxed as List[String]\n"
    "  fn corrupt() -> Nil { xs.push(1) }\n  apply(corrupt)\n"
    '  join(strings, ",")\n}\nf()\n',
    # #579 review: direct nested closure call (not via callback).
    'fn f() -> Nil {\n  val xs: List[Any] = ["a"]\n  val boxed: Any = xs\n'
    "  val strings = boxed as List[String]\n"
    "  fn corrupt() -> Nil { xs.push(1) }\n  corrupt()\n"
    '  join(strings, ",")\n}\nf()\n',
    # #579 review: local value shadows a pure top-level function.
    'fn pura() -> Nil {}\nfn f() -> Nil {\n  val xs: List[Any] = ["a"]\n'
    "  val boxed: Any = xs\n  val strings = boxed as List[String]\n"
    '  val pura = fn() => xs.push(1)\n  pura()\n  join(strings, ",")\n}\nf()\n',
    # #579 review: shadowing reaches through the function write-effect summary.
    'var all: List[Any] = ["a"]\nval boxed: Any = all\n'
    "val strings = boxed as List[String]\nfn corrupt_real() -> Nil { all.push(1) }\n"
    "fn pura() -> Nil {}\nfn f() -> Nil {\n  val pura = corrupt_real\n"
    '  pura()\n}\nf()\njoin(strings, ",")\n',
    # #579 review: local value shadows a pure builtin.
    'fn f() -> Nil {\n  val xs: List[Any] = ["a"]\n  val boxed: Any = xs\n'
    "  val strings = boxed as List[String]\n"
    "  val len = fn(_x: Any) => xs.push(1)\n  len(0)\n"
    '  join(strings, ",")\n}\nf()\n',
    # #579 review: Match arms carry cast views.
    'fn f(k: Int) -> Nil {\n  val xs: List[Any] = ["a"]\n  val boxed: Any = xs\n'
    "  val strings = match k {\n    1 => boxed as List[String]\n"
    "    _ => boxed as List[String]\n  }\n  xs.push(1)\n"
    '  join(strings, ",")\n}\nf(1)\n',
    # #579 review: destructuring a tuple literal / tuple variable carries views.
    'fn f() -> Nil {\n  val xs: List[Any] = ["a"]\n  val boxed: Any = xs\n'
    "  val (strings, anys) = (boxed as List[String], boxed as List[Any])\n"
    '  xs.push(1)\n  join(strings, ",")\n  print(anys)\n}\nf()\n',
    'fn f() -> Nil {\n  val xs: List[Any] = ["a"]\n  val boxed: Any = xs\n'
    "  val pair = (boxed as List[String], boxed as List[Any])\n"
    "  val (strings, anys) = pair\n  xs.push(1)\n"
    '  join(strings, ",")\n  print(anys)\n}\nf()\n',
    # #579 converge: function returning a cast view/alias must not lose the view.
    "fn wider(b: Any) -> List[Any] { return b as List[Any] }\n"
    "fn corrupt(xs: List[Any]) -> Nil { xs.push(1) }\n"
    'fn f() -> Nil {\n  val boxed: Any = ["a"]\n'
    "  val strings = boxed as List[String]\n  corrupt(wider(boxed))\n"
    '  join(strings, ",")\n}\nf()\n',
    "fn wider(b: Any) -> List[Any] { return b as List[Any] }\n"
    'fn f() -> Nil {\n  val boxed: Any = ["a"]\n'
    "  val strings = boxed as List[String]\n  val anys = wider(boxed)\n"
    '  anys.push(1)\n  join(strings, ",")\n}\nf()\n',
    "fn narrow(b: Any) -> List[String] { return b as List[String] }\n"
    'fn f() -> Nil {\n  val xs: List[Any] = ["a"]\n  val boxed: Any = xs\n'
    "  val strings = narrow(boxed)\n  xs.push(1)\n"
    '  join(strings, ",")\n}\nf()\n',
    "fn wider(b: Any) -> Map[String, Any] { return b as Map[String, Any] }\n"
    'fn corrupt(m: Map[String, Any]) -> Nil { m.remove("k") }\n'
    'val boxed: Any = {"k": "a"}\nval view = boxed as Map[String, String]\n'
    'corrupt(wider(boxed))\nprint(view["k"])\n',
    # Function returning a parameter preserves the view/alias of the argument.
    "fn id(xs: List[String]) -> List[String] { return xs }\n"
    'val boxed: Any = ["a"]\nval strings = boxed as List[String]\n'
    'val copy = id(strings)\ncopy.push("b")\n',
    "fn id(xs: List[Any]) -> List[Any] { return xs }\n"
    "fn corrupt(xs: List[Any]) -> Nil { xs.push(1) }\n"
    'fn f() -> Nil {\n  val xs: List[Any] = ["a"]\n  val boxed: Any = xs\n'
    "  val strings = boxed as List[String]\n  corrupt(id(xs))\n"
    '  join(strings, ",")\n}\nf()\n',
    # Callback/closure returning a view.
    "fn apply(cb: fn(Any) -> List[String], b: Any) -> List[String] { return cb(b) }\n"
    "fn narrow(b: Any) -> List[String] { return b as List[String] }\n"
    'fn f() -> Nil {\n  val xs: List[Any] = ["a"]\n  val boxed: Any = xs\n'
    "  val strings = boxed as List[String]\n  val copy = apply(narrow, boxed)\n"
    '  xs.push(1)\n  join(copy, ",")\n}\nf()\n',
    # Function returning a global view.
    'val boxed: Any = ["a"]\nval strings = boxed as List[String]\n'
    "fn get() -> List[String] { return strings }\nval copy = get()\n"
    'copy.push("b")\n',
    # Tuple index carries the view of the tuple element.
    'val boxed: Any = ["a"]\nval pair = (boxed as List[String], 1)\npair[0].push("b")\n',
    'val boxed: Any = ["a"]\nval pair = (boxed as List[String], 1)\n'
    'val inner = pair[0]\ninner.push("b")\n',
    # #579 aggregate-alias review: a tuple/optional/list/map argument can carry
    # the aliased container into the callee even when the local view did not escape
    # as a direct argument.
    "fn corrupt(pair: (List[Any], Int)) -> Nil { pair[0].push(1) }\n"
    'fn f() -> Nil {\n  val xs: List[Any] = ["a"]\n  val boxed: Any = xs\n'
    "  val strings = boxed as List[String]\n  val pair = (xs, 1)\n"
    '  corrupt(pair)\n  join(strings, ",")\n}\nf()\n',
    "fn corrupt(xs: List[Any]?) -> Nil { if xs != nil { xs.push(1) } }\n"
    'fn f() -> Nil {\n  val xs: List[Any] = ["a"]\n  val boxed: Any = xs\n'
    "  val strings = boxed as List[String]\n  var maybe: List[Any]? = xs\n"
    '  corrupt(maybe)\n  join(strings, ",")\n}\nf()\n',
    "fn corrupt(outer: List[List[Any]]) -> Nil { outer[0].push(1) }\n"
    'fn f() -> Nil {\n  val xs: List[Any] = ["a"]\n  val boxed: Any = xs\n'
    "  val strings = boxed as List[String]\n"
    "  val outer: List[List[Any]] = [xs]\n"
    '  corrupt(outer)\n  join(strings, ",")\n}\nf()\n',
    'fn corrupt(outer: Map[String, List[Any]]) -> Nil { outer["k"].push(1) }\n'
    'fn f() -> Nil {\n  val xs: List[Any] = ["a"]\n  val boxed: Any = xs\n'
    "  val strings = boxed as List[String]\n"
    '  val outer: Map[String, List[Any]] = {"k": xs}\n'
    '  corrupt(outer)\n  join(strings, ",")\n}\nf()\n',
    "fn wrap(xs: List[Any]) -> List[List[Any]] { return [xs] }\n"
    "fn corrupt(outer: List[List[Any]]) -> Nil { outer[0].push(1) }\n"
    'fn f() -> Nil {\n  val xs: List[Any] = ["a"]\n  val boxed: Any = xs\n'
    "  val strings = boxed as List[String]\n  corrupt(wrap(xs))\n"
    '  join(strings, ",")\n}\nf()\n',
    # #579 final converge: a tuple return and an optional/union binding propagate
    # the cast view; a fresh outer container carrying a view element remains mutable.
    "fn make(b: Any) -> (List[String], Int) { return (b as List[String], 1) }\n"
    'fn f() -> Nil {\n  val xs: List[Any] = ["a"]\n  val boxed: Any = xs\n'
    "  val pair = make(boxed)\n  val inner = pair[0]\n  xs.push(1)\n"
    '  print(join(inner, ","))\n}\nf()\n',
    "fn make(b: Any) -> (List[String], Int) { return (b as List[String], 1) }\n"
    'fn f() -> Nil {\n  val xs: List[Any] = ["a"]\n  val boxed: Any = xs\n'
    "  val (inner, n) = make(boxed)\n  xs.push(1)\n"
    '  print(join(inner, ","))\n}\nf()\n',
    'fn f() -> Nil {\n  val xs: List[Any] = ["a"]\n  val boxed: Any = xs\n'
    "  val strings = boxed as List[String]\n  var maybe: List[String]? = strings\n"
    '  xs.push(1)\n  if maybe != nil { print(join(maybe, ",")) }\n}\nf()\n',
    "fn maybe(b: Any) -> List[String]? { return b as List[String] }\n"
    'fn f() -> Nil {\n  val xs: List[Any] = ["a"]\n  val boxed: Any = xs\n'
    "  val strings = boxed as List[String]\n  val m = maybe(boxed)\n"
    '  xs.push(1)\n  if m != nil { print(join(m, ",")) }\n}\nf()\n',
    "fn maybe(b: Any) -> List[String]? { return b as List[String] }\n"
    'fn f() -> Nil {\n  val xs: List[Any] = ["a"]\n  val boxed: Any = xs\n'
    "  val m = maybe(boxed)\n  xs.push(1)\n"
    '  if m != nil { print(join(m, ",")) }\n}\nf()\n',
    "fn wrap(xs: List[String]) -> List[List[String]] { return [xs] }\n"
    'fn f() -> Nil {\n  val broad: List[Any] = ["a"]\n  val boxed: Any = broad\n'
    "  val strings = boxed as List[String]\n  val outer = wrap(strings)\n"
    "  val inner = outer[0]\n  broad.push(1)\n"
    '  print(join(inner, ","))\n}\nf()\n',
    "fn make(b: Any) -> ((List[String], Int), Int) { return ((b as List[String], 1), 2) }\n"
    'fn f() -> Nil {\n  val xs: List[Any] = ["a"]\n  val boxed: Any = xs\n'
    "  val pair = make(boxed)\n  val inner = pair[0][0]\n  xs.push(1)\n"
    '  print(join(inner, ","))\n}\nf()\n',
    "fn make(b: Any) -> ((List[String], Int), Int) { return ((b as List[String], 1), 2) }\n"
    'fn f() -> Nil {\n  val xs: List[Any] = ["a"]\n  val boxed: Any = xs\n'
    "  val pair = make(boxed)\n  val ip = pair[0]\n  val inner = ip[0]\n"
    "  xs.push(1)\n"
    '  print(join(inner, ","))\n}\nf()\n',
    "fn wrap(b: Any) -> List[List[Any]] { return [b as List[Any]] }\n"
    'fn f() -> Nil {\n  val boxed: Any = ["a"]\n  val strings = boxed as List[String]\n'
    "  val outer = wrap(boxed)\n  val inner = outer[0]\n"
    "  val anys = boxed as List[Any]\n  anys.push(1)\n"
    '  print(join(inner, ","))\n}\nf()\n',
    # #583: view/alias escapes through a field/object and through `is` narrowing.
    "class Box { var items: List[Any]; init() { this.items = [] } }\n"
    "fn corrupt(box: Box) -> Nil { box.items.push(1) }\n"
    'fn f() -> Nil {\n  val boxed: Any = ["a"]\n'
    "  val strings = boxed as List[String]\n  val b = Box()\n"
    "  b.items = boxed as List[Any]\n  corrupt(b)\n"
    '  join(strings, ",")\n}\nf()\n',
    "class Box { var items: List[Any]; init() { this.items = [] } }\n"
    'fn f() -> Nil {\n  val boxed: Any = ["a"]\n'
    "  val strings = boxed as List[String]\n  val b = Box()\n"
    "  b.items = boxed as List[Any]\n  b.items.push(1)\n"
    '  join(strings, ",")\n}\nf()\n',
    "class Box { var items: List[String]; init() { this.items = [] } }\n"
    'fn f() -> Nil {\n  val broad: List[Any] = ["a"]\n  val boxed: Any = broad\n'
    "  val b = Box()\n  b.items = boxed as List[String]\n  broad.push(1)\n"
    '  join(b.items, ",")\n}\nf()\n',
    'fn f() -> Nil {\n  val boxed: Any = ["a"]\n'
    "  val strings = boxed as List[String]\n"
    "  if boxed is List[Any] {\n"
    "    val anys = boxed as List[Any]\n    anys.push(1)\n  }\n"
    '  join(strings, ",")\n}\nf()\n',
    'fn f() -> Nil {\n  val boxed: Any = {"k": "a"}\n'
    "  val view = boxed as Map[String, String]\n"
    '  if boxed is Map[String, Any] {\n    boxed["k"] = 1\n  }\n'
    '  print(view["k"])\n}\nf()\n',
    # #583: view hidden in a fresh tuple/list returned as optional/union.
    "fn make(b: Any) -> (List[String], Int)? { return (b as List[String], 1) }\n"
    'fn f() -> Nil {\n  val broad: List[Any] = ["a"]\n  val boxed: Any = broad\n'
    "  val pair = make(boxed)\n  broad.push(1)\n"
    '  if pair != nil {\n    val (xs, n) = pair\n    print(join(xs, ","))\n'
    "    print(n)\n  }\n}\nf()\n",
    "fn wrap(b: Any) -> List[List[String]]? { return [b as List[String]] }\n"
    'fn f() -> Nil {\n  val broad: List[Any] = ["a"]\n  val boxed: Any = broad\n'
    "  val outer = wrap(boxed)\n  broad.push(1)\n"
    '  if outer != nil { print(join(outer[0], ",")) }\n}\nf()\n',
    "fn wrap(b: Any) -> List[List[String]] { return [b as List[String]] }\n"
    'fn f() -> Nil {\n  val broad: List[Any] = ["a"]\n  val boxed: Any = broad\n'
    "  val outer = wrap(boxed)\n  broad.push(1)\n"
    '  print(join(outer[0], ","))\n}\nf()\n',
    # #583: writer calls must stale views of fields/nested aggregates, not erase them.
    "class Box { var items: List[String]; init() { this.items = [] } }\n"
    "fn corrupt(box: Box, broad: List[Any]) -> Nil { broad.push(1) }\n"
    'fn f() -> Nil {\n  val broad: List[Any] = ["a"]\n  val boxed: Any = broad\n'
    "  val b = Box()\n  b.items = boxed as List[String]\n  corrupt(b, broad)\n"
    '  print(join(b.items, ","))\n}\nf()\n',
    "fn make(b: Any) -> (List[String], Int)? { return (b as List[String], 1) }\n"
    "fn mutate(xs: List[Any]) -> Nil { xs.push(1) }\n"
    'fn f() -> Nil {\n  val broad: List[Any] = ["a"]\n  val boxed: Any = broad\n'
    "  val pair = make(boxed)\n  mutate(broad)\n"
    '  if pair != nil {\n    val (xs, n) = pair\n    print(join(xs, ","))\n'
    "    print(n)\n  }\n}\nf()\n",
    "fn wrap(b: Any) -> List[List[String]]? { return [b as List[String]] }\n"
    "fn mutate(xs: List[Any]) -> Nil { xs.push(1) }\n"
    'fn f() -> Nil {\n  val broad: List[Any] = ["a"]\n  val boxed: Any = broad\n'
    "  val outer = wrap(boxed)\n  mutate(broad)\n"
    '  if outer != nil { print(join(outer[0], ",")) }\n}\nf()\n',
    # #583: views written through `this`/cópia/campo de objeto, including constructors.
    "class Box { var items: List[String]; init(x: Any) { this.items = x as List[String] } }\n"
    'fn f() -> Nil {\n  val broad: List[Any] = ["a"]\n  val boxed: Any = broad\n'
    '  val b = Box(boxed)\n  broad.push(1)\n  join(b.items, ",")\n}\nf()\n',
    "class Box {\n  var items: List[String]\n  init() { this.items = [] }\n"
    "  fn set(boxed: Any) -> Nil { this.items = boxed as List[String] }\n}\n"
    'fn f() -> Nil {\n  val broad: List[Any] = ["a"]\n  val boxed: Any = broad\n'
    '  val b = Box()\n  b.set(boxed)\n  broad.push(1)\n  join(b.items, ",")\n}\nf()\n',
    "class Box { var items: List[String]; init() { this.items = [] } }\n"
    'fn f() -> Nil {\n  val broad: List[Any] = ["a"]\n  val boxed: Any = broad\n'
    "  val b = Box()\n  b.items = boxed as List[String]\n  val c = b\n  broad.push(1)\n"
    '  join(c.items, ",")\n}\nf()\n',
    "class Box { var items: List[Any]; init() { this.items = [] } }\n"
    "fn corrupt(box: Box) -> Nil { box.items.push(1) }\n"
    'fn f() -> Nil {\n  val boxed: Any = ["a"]\n'
    "  val strings = boxed as List[String]\n  val b = Box()\n"
    "  b.items = boxed as List[Any]\n  val c = b\n  corrupt(c)\n"
    '  join(strings, ",")\n}\nf()\n',
    "class Box { var items: List[Any]; init() { this.items = [] } }\n"
    "fn corrupt(box: Box) -> Nil { box.items.push(1) }\n"
    'fn f() -> Nil {\n  val boxed: Any = ["a"]\n'
    "  val strings = boxed as List[String]\n  val b = Box()\n"
    "  b.items = boxed as List[Any]\n  val c = Box()\n  c.items = b.items\n"
    '  corrupt(c)\n  join(strings, ",")\n}\nf()\n',
    "class Box { var items: List[Any]; init(xs: List[Any]) { this.items = xs } }\n"
    "fn corrupt(box: Box) -> Nil { box.items.push(1) }\n"
    'fn f() -> Nil {\n  val boxed: Any = ["a"]\n'
    "  val strings = boxed as List[String]\n  val b = Box(boxed as List[Any])\n"
    '  corrupt(b)\n  join(strings, ",")\n}\nf()\n',
    "class Box { var items: List[Any]; init() { this.items = [] } }\n"
    "class Holder { var box: Box; init(b: Box) { this.box = b } }\n"
    "fn corrupt(box: Box) -> Nil { box.items.push(1) }\n"
    'fn f() -> Nil {\n  val boxed: Any = ["a"]\n'
    "  val strings = boxed as List[String]\n  val b = Box()\n"
    "  b.items = boxed as List[Any]\n  val h = Holder(b)\n  corrupt(h.box)\n"
    '  join(strings, ",")\n}\nf()\n',
    "class Box { var items: List[String]; init() { this.items = [] } }\n"
    'fn f() -> Nil {\n  val broad: List[Any] = ["a"]\n  val boxed: Any = broad\n'
    "  val b = Box()\n  b.items = boxed as List[String]\n  broad.push(1)\n"
    '  join((b).items, ",")\n}\nf()\n',
    "class Box { var items: List[String]; init() { this.items = [] } }\n"
    'fn f() -> Nil {\n  val broad: List[Any] = ["a"]\n  val boxed: Any = broad\n'
    "  val b = Box()\n  (b).items = boxed as List[String]\n  broad.push(1)\n"
    '  join(b.items, ",")\n}\nf()\n',
    'fn f() -> Nil {\n  val boxed: Any = ["a"]\n'
    "  val strings = boxed as List[String]\n"
    "  if boxed is List[Any] {\n    boxed.push(1)\n  }\n"
    '  join(strings, ",")\n}\nf()\n',
    "class Box {\n  var items: List[String]\n  init() { this.items = [] }\n"
    "  fn read() -> List[String] { return this.items }\n}\n"
    'fn f() -> Nil {\n  val broad: List[Any] = ["a"]\n  val boxed: Any = broad\n'
    "  val b = Box()\n  b.items = boxed as List[String]\n  broad.push(1)\n"
    '  val got = b.read()\n  print(join(got, ","))\n}\nf()\n',
    # #616: user iterator and native-module member names are writes in the checked summary.
    "class Mut {\n  var xs: List[Any]\n  init(xs: List[Any]) { this.xs = xs }\n"
    "  fn iter() -> Mut { this.xs.push(1); return this }\n"
    "  fn next() -> Int? { return nil }\n}\n"
    "fn drain(m: Mut) -> Nil { for v in m { } return nil }\n"
    "val original: List[Any] = []\nval boxed: Any = original\n"
    'val s = boxed as List[String]\ndrain(Mut(original))\nprint(s[0] + "!")\n',
    "class C {\n  var write: fn() -> Nil\n  init(f: fn() -> Nil) { this.write = f }\n}\n"
    "fn invoke(c: C) -> Nil { c.write(); return nil }\n"
    "val original: List[Any] = []\nval boxed: Any = original\n"
    "val s = boxed as List[String]\n"
    'val f = fn() { original.push(1) }\ninvoke(C(f))\nprint(s[0] + "!")\n',
    # #616 converge: callable fields named get/has/keys/values are not pure; class
    # receivers with no dispatched method are conservative.
    "class C {\n  var get: fn() -> Nil\n  init(f: fn() -> Nil) { this.get = f }\n}\n"
    "fn invoke(c: C) -> Nil { c.get(); return nil }\n"
    "val original: List[Any] = []\nval boxed: Any = original\n"
    "val s = boxed as List[String]\n"
    'val f = fn() { original.push(1) }\ninvoke(C(f))\nprint(s[0] + "!")\n',
    "class D { fn write() -> Nil {} }\n"
    "class C {\n  var write: fn() -> Nil\n  init(f: fn() -> Nil) { this.write = f }\n}\n"
    "fn invoke(c: C) -> Nil { c.write(); return nil }\n"
    "val original: List[Any] = []\nval boxed: Any = original\n"
    "val s = boxed as List[String]\n"
    'val f = fn() { original.push(1) }\ninvoke(C(f))\nprint(s[0] + "!")\n',
]


@pytest.mark.parametrize("source", CAST_STALE_READS)
def test_cast_from_any_container_trust_is_invalidated_by_mutation(
    source: str, capsys: pytest.CaptureFixture[str]
) -> None:
    lox = check(source)
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "is stale after a mutation; cast again with `as`" in captured.err or (
        "Can't mutate a container obtained by casting from `Any`" in captured.err
    )
    diagnostic = next(
        item for item in lox.reporter.batch().diagnostics if item.code is Code.ANY_ACCESS
    )
    assert diagnostic.code is Code.ANY_ACCESS


def test_issue_583_fresh_aggregate_and_field_views_stay_readable_before_mutation() -> None:
    for source in (
        "class Box { var items: List[String]; init() { this.items = [] } }\n"
        'fn f() -> Nil {\n  val boxed: Any = ["a"]\n  val b = Box()\n'
        '  b.items = boxed as List[String]\n  print(join(b.items, ","))\n}\nf()\n',
        "fn make(b: Any) -> (List[String], Int)? { return (b as List[String], 1) }\n"
        'fn f() -> Nil {\n  val boxed: Any = ["a"]\n  val pair = make(boxed)\n'
        '  if pair != nil {\n    val (xs, n) = pair\n    print(join(xs, ","))\n'
        "    print(n)\n  }\n}\nf()\n",
        "fn wrap(b: Any) -> List[List[String]]? { return [b as List[String]] }\n"
        'fn f() -> Nil {\n  val boxed: Any = ["a"]\n  val outer = wrap(boxed)\n'
        '  if outer != nil { print(join(outer[0], ",")) }\n}\nf()\n',
        "class Box { var items: List[String]; init(x: Any) { this.items = x as List[String] } }\n"
        'fn f() -> Nil {\n  val boxed: Any = ["a"]\n  val b = Box(boxed)\n'
        '  print(join(b.items, ","))\n}\nf()\n',
        "class Box {\n  var items: List[String]\n  init() { this.items = [] }\n"
        "  fn set(boxed: Any) -> Nil { this.items = boxed as List[String] }\n}\n"
        'fn f() -> Nil {\n  val boxed: Any = ["a"]\n  val b = Box()\n  b.set(boxed)\n'
        '  print(join(b.items, ","))\n}\nf()\n',
        "class Box { var items: List[String]; init() { this.items = [] } }\n"
        'fn f() -> Nil {\n  val boxed: Any = ["a"]\n  val b = Box()\n'
        '  b.items = boxed as List[String]\n  val c = b\n  print(join(c.items, ","))\n}\nf()\n',
    ):
        lox = check(source)
        assert lox.reporter.had_error is False, [
            item.message for item in lox.reporter.batch().diagnostics
        ]


def test_cast_can_be_reapplied_after_invalidation(tmp_path: Path) -> None:
    source = (
        'val xs: List[Any] = ["a"]\n'
        "val boxed: Any = xs\n"
        "val strings = boxed as List[String]\n"
        "print(strings[0])\n"
        'xs.push("b")\n'
        "val again = boxed as List[String]\n"
        "print(again[1])\n"
    )
    path = tmp_path / "recast.lx"
    path.write_text(source, encoding="utf-8")

    checked = run_cli("--check", str(path))
    assert checked.returncode == 0, checked.stderr

    ran = run_cli("--engine=tree", str(path))
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "a\nb\n"


def test_wrap_container_with_view_element_can_mutate_outer() -> None:
    """O container novo devolvido pode mutar; a view está no elemento, não nele."""
    lox = check(
        "fn wrap(b: Any) -> List[List[Any]] { return [b as List[Any]] }\n"
        "fn f() -> Nil {\n"
        '  val boxed: Any = ["a"]\n'
        "  val strings = boxed as List[String]\n"
        "  val outer = wrap(boxed)\n"
        "  outer.push([1])\n"
        "}\n"
        "f()\n"
    )

    assert lox.reporter.had_error is False, [
        item.message for item in lox.reporter.batch().diagnostics
    ]


def test_wrap_fresh_inner_element_can_mutate_without_aliasing_view() -> None:
    """Índice de um container retornado só é view se o elemento aliases a view."""
    lox = check(
        'fn wrap(xs: List[String]) -> List[List[String]] { return [["f"], xs] }\n'
        "fn f() -> Nil {\n"
        '  val broad: List[Any] = ["a"]\n'
        "  val boxed: Any = broad\n"
        "  val strings = boxed as List[String]\n"
        "  val outer = wrap(strings)\n"
        '  outer[0].push("x")\n'
        "}\n"
        "f()\n"
    )

    assert lox.reporter.had_error is False, [
        item.message for item in lox.reporter.batch().diagnostics
    ]


def test_optional_cast_can_be_reapplied_after_invalidation() -> None:
    """Um novo `as` em binding opcional revalida a view (não herda staleness antigo)."""
    lox = check(
        "fn f() -> Nil {\n"
        '  val xs: List[Any] = ["a"]\n'
        "  val boxed: Any = xs\n"
        "  val strings = boxed as List[String]\n"
        "  print(strings[0])\n"
        '  xs.push("b")\n'
        "  val again = boxed as List[String]\n"
        "  print(again[1])\n"
        "  var again2: List[String]? = boxed as List[String]\n"
        "  if again2 != nil { print(again2[0]) }\n"
        "}\n"
        "f()\n"
    )

    assert lox.reporter.had_error is False, [
        item.message for item in lox.reporter.batch().diagnostics
    ]


def test_cast_reapplied_after_invalidation_revalidates_at_runtime(tmp_path: Path) -> None:
    source = (
        'val xs: List[Any] = ["a"]\n'
        "val boxed: Any = xs\n"
        "val strings = boxed as List[String]\n"
        "print(strings[0])\n"
        "xs.push(1)\n"
        "val again = boxed as List[String]\n"
        "print(again[0])\n"
    )
    path = tmp_path / "recast_bad.lx"
    path.write_text(source, encoding="utf-8")

    checked = run_cli("--check", str(path))
    assert checked.returncode == 0, checked.stderr

    ran = run_cli("--engine=tree", str(path))
    assert ran.returncode == 70
    assert "error[R1011]: Can't cast value to List[String]." in ran.stderr
    assert "recast_bad.lx:6:19" in ran.stderr


def test_class_used_before_its_declaration_sees_the_methods() -> None:
    lox = check(
        "fn f() -> Int {\n  val p = P()\n  return p.m()\n}\n"
        "class P {\n  fn m() -> Int { return 1 }\n}\n"
        "print(f())\n"
    )

    assert lox.reporter.had_error is False, [
        item.message for item in lox.reporter.batch().diagnostics
    ]


def test_superclass_declared_later_is_a_checker_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # ADR-0165: the false accept used to be clean --check plus R1003 at runtime.
    lox = check("class Sub(Base) {}\nclass Base {}\n")
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Superclass 'Base' must be declared before class 'Sub'." in captured.err
    diagnostic = next(
        item for item in lox.reporter.batch().diagnostics if item.code is Code.DECLARATION_ORDER
    )
    assert diagnostic.code is Code.DECLARATION_ORDER


def test_superclass_declared_before_is_accepted() -> None:
    lox = check("class Base {}\nclass Sub(Base) {}\n")

    assert lox.reporter.had_error is False, [
        item.message for item in lox.reporter.batch().diagnostics
    ]


def test_interface_declared_later_is_E3028(capsys: pytest.CaptureFixture[str]) -> None:
    lox = check("class C implements I { }\ninterface I { fn m() -> Int }")
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Interface 'I' must be declared before class 'C'." in captured.err
    diagnostic = next(
        item for item in lox.reporter.batch().diagnostics if item.code is Code.DECLARATION_ORDER
    )
    assert diagnostic.code is Code.DECLARATION_ORDER


def test_nested_class_may_inherit_from_a_class_declared_later() -> None:
    # A class declared inside a function is created when the function runs, after the
    # flattened program; E3028 must not reject a valid superclass declared later.
    lox = check(
        "fn f() -> Int {\n"
        "  class Inner(Base) {\n"
        "    fn m() -> Int { return 1 }\n"
        "  }\n"
        "  return Inner().m()\n"
        "}\n"
        "class Base {\n"
        "}\n"
        "print(f())\n"
    )

    assert lox.reporter.had_error is False, [
        item.message for item in lox.reporter.batch().diagnostics
    ]


ANY_ESCAPES = [
    "fn f(x: Int) -> Int { return x }\nval a: Any = 1\nprint(f(a))\n",
    "fn f() -> Int {\n  val a: Any = 1\n  return a\n}\n",
    "var x: Int = 0\nval a: Any = 1\nx = a\n",
    "val a: Any = 1\nval xs: List[Int] = [a]\n",
    "val a: Any = 1\nval xs: List[Int] = [1]\nxs[0] = a\n",
    'val a: Any = "k"\nval m: Map[String, Int] = {}\nprint(m[a])\n',
    'val a: Any = "k"\nval m: Map[String, Int] = {}\nval v: Any = 1\nm[a] = v\n',
    'val a: Any = 1\nval m: Map[String, Int] = {}\nm["k"] = a\n',
]


@pytest.mark.parametrize("source", ANY_ESCAPES)
def test_any_escape_suggests_an_explicit_cast(source: str) -> None:
    lox = check(source)

    diagnostic = next(
        item for item in lox.reporter.batch().diagnostics if item.code is Code.TYPE_MISMATCH
    )
    assert diagnostic.help == "Use an explicit `as` cast to narrow `Any` before using it here."


MATCH_INFERENCE = [
    'val r: Result[Int, String] = match 1 {\n  0 => Result.Ok(1)\n  _ => Result.Err("e")\n}\n',
    "fn f(x: Int) -> Result[Int, String] {\n  return match x {\n    0 => Result.Ok(0)\n"
    "    _ => Result.Ok(x)\n  }\n}\nprint(f(2))\n",
    "val g: fn(Int) -> Result[Int, String] = fn(x) => match x {\n  0 => Result.Ok(1)\n"
    '  _ => Result.Err("e")\n}\nprint(g(0))\n',
]


@pytest.mark.parametrize("source", MATCH_INFERENCE)
def test_expected_type_reaches_match_arms(source: str) -> None:
    lox = check(source)

    assert lox.reporter.had_error is False, [
        item.message for item in lox.reporter.batch().diagnostics
    ]


def test_match_arm_still_checks_against_the_expected_type() -> None:
    lox = check(
        'val r: Result[Int, String] = match 1 {\n  0 => Result.Ok("x")\n  _ => Result.Err("e")\n}\n'
    )

    assert lox.reporter.had_error is True


def test_enum_constructor_infers_from_a_union_context() -> None:
    lox = check("val r: Result[Int, String]? = Result.Ok(1)\n")

    assert lox.reporter.had_error is False, [
        item.message for item in lox.reporter.batch().diagnostics
    ]


def test_match_in_argument_position_uses_the_parameter_type() -> None:
    lox = check(
        "fn id(r: Result[Int, String]) -> Result[Int, String] { return r }\n"
        "print(match id(match 1 {\n"
        "  0 => Result.Ok(5)\n"
        '  _ => Result.Err("e")\n'
        "}) {\n"
        "  Result.Ok(v) => v\n"
        "  Result.Err(_e) => 0\n"
        "})\n"
    )

    assert lox.reporter.had_error is False, [
        item.message for item in lox.reporter.batch().diagnostics
    ]


def test_each_bad_match_arm_reports_at_its_own_span() -> None:
    lox = check(
        "val r: Result[Int, String] = match 1 {\n"
        "  0 => Result.Err(2)\n"
        "  1 => Result.Err(3)\n"
        '  _ => Result.Err("e")\n'
        "}\n"
    )

    errors = [item for item in lox.reporter.batch().diagnostics if item.code is Code.TYPE_MISMATCH]
    assert len(errors) == 2
    assert errors[0].span != errors[1].span


def test_any_match_arm_does_not_duplicate_the_outer_error() -> None:
    lox = check(
        'val r: Result[Int, String] = match 1 {\n  0 => (1 as Any)\n  _ => Result.Err("e")\n}\n'
    )

    errors = [item for item in lox.reporter.batch().diagnostics if item.code is Code.TYPE_MISMATCH]
    assert len(errors) == 1


def test_enum_constructor_argument_uses_the_parameter_type() -> None:
    lox = check(
        "fn h(r: Result[Int, String]) -> Int {\n"
        "  return match r {\n"
        "    Result.Ok(v) => v\n"
        "    Result.Err(_e) => 0\n"
        "  }\n"
        "}\n"
        "print(h(Result.Ok(1)))\n"
        'print(h(Result.Err("e")))\n'
    )

    assert lox.reporter.had_error is False, [
        item.message for item in lox.reporter.batch().diagnostics
    ]


def test_enum_constructor_argument_checks_the_payload() -> None:
    lox = check('fn h(r: Result[Int, String]) -> Int { return 0 }\nprint(h(Result.Ok("x")))\n')

    assert lox.reporter.had_error is True


def test_enum_constructor_argument_accepts_a_nullable_parameter() -> None:
    lox = check("fn opt(r: Result[Int, String]?) -> Int { return 0 }\nprint(opt(Result.Ok(1)))\n")

    assert lox.reporter.had_error is False, [
        item.message for item in lox.reporter.batch().diagnostics
    ]


def test_enum_constructor_argument_disambiguates_a_union_by_name() -> None:
    lox = check(
        "enum Other {\n  Z(Int)\n}\n"
        "fn f(r: Result[Int, String] | Other) -> Int { return 0 }\n"
        "print(f(Result.Ok(1)))\n"
    )

    assert lox.reporter.had_error is False, [
        item.message for item in lox.reporter.batch().diagnostics
    ]


def test_enum_constructor_argument_with_a_variadic_parameter() -> None:
    lox = check(
        "fn h(a: Int, ...rs: Result[Int, String]) -> Int { return a }\nprint(h(1, Result.Ok(2)))\n"
    )

    assert lox.reporter.had_error is False, [
        item.message for item in lox.reporter.batch().diagnostics
    ]


def test_enum_constructor_rejects_a_union_without_its_enum() -> None:
    lox = check("enum Other {\n  Z(Int)\n}\nval r: Other? = Result.Ok(1)\n")

    assert lox.reporter.had_error is True


def test_generic_function_with_a_function_return_reports_unbound_vars() -> None:
    lox = check("fn make[T]() -> fn(T) -> Int { return fn(x) => 1 }\nprint(make())\n")

    assert lox.reporter.had_error is True


def test_optional_value_is_not_unified_with_a_generic_parameter() -> None:
    lox = check(
        "fn first[T](xs: List[T]) -> Int { return len(xs) }\n"
        "val ys: List[Int]? = nil\n"
        "print(first(ys))\n"
    )

    assert lox.reporter.had_error is True


def _write_effects(source: str) -> dict[Function | Lambda, bool]:
    lox = check(source)
    assert lox.reporter.had_error is False, [
        item.message for item in lox.reporter.batch().diagnostics
    ]
    checker = lox.last_checker
    assert checker is not None
    artifacts = checker.artifacts()
    assert isinstance(artifacts, CheckArtifacts)
    return artifacts.write_effects


def _effects_by_name(effects: dict[Function | Lambda, bool]) -> dict[str, bool]:
    return {
        node.name.lexeme: writes for node, writes in effects.items() if isinstance(node, Function)
    }


def test_pure_method_preserves_field_refinement() -> None:
    """ADR-0142: método provadamente puro não derruba refino de campo."""
    lox = check(
        "class P {\n"
        "  var nome: String?\n"
        "  init(nome: String?) { this.nome = nome }\n"
        "  fn registrar() -> Nil {\n"
        "    if (this.nome != nil) { print(len(this.nome)) }\n"
        "  }\n"
        "}\n"
        "fn run() -> Nil {\n"
        '  val p = P("Ana")\n'
        "  if (p.nome != nil) {\n"
        "    p.registrar()\n"
        "    print(len(p.nome))\n"
        "  }\n"
        "}\n"
        "run()\n"
    )

    assert lox.reporter.had_error is False, [
        item.message for item in lox.reporter.batch().diagnostics
    ]


def test_pure_user_and_native_calls_preserve_refinements() -> None:
    source = (
        'var g: String? = "a"\n'
        'class P { var nome: String? = "a" }\n'
        "fn leitor(p: P) -> Int {\n"
        "  if (p.nome != nil) { return len(p.nome) }\n"
        "  return 0\n"
        "}\n"
        "fn le_g() -> Int {\n"
        "  if (g != nil) { return len(g) }\n"
        "  return 0\n"
        "}\n"
        'fn write_g() -> Nil { g = "b" }\n'
        "fn nativo(xs: List[Int], m: Map[String, Int]) -> Int {\n"
        '  if (m.has("k")) { return m["k"] + len(xs) }\n'
        "  return 0\n"
        "}\n"
        "fn run() -> Nil {\n"
        "  val p = P()\n"
        "  val xs: List[Int] = [1]\n"
        '  val m: Map[String, Int] = { "k": 2 }\n'
        "  if (p.nome != nil) {\n"
        "    leitor(p)\n"
        "    nativo(xs, m)\n"
        "    print(len(p.nome))\n"
        "  }\n"
        "  if (g != nil) {\n"
        "    le_g()\n"
        "    print(len(g))\n"
        "  }\n"
        "}\n"
        "run()\n"
    )
    lox = check(source)

    assert lox.reporter.had_error is False, [
        item.message for item in lox.reporter.batch().diagnostics
    ]


def test_native_module_calls_preserve_field_refinement(tmp_path: Path) -> None:
    """#617: módulos nativos não são escritores de heap Loxia."""
    source = (
        "class C { var v: Int? = 1 }\n"
        "fn f(c: C) -> Int {\n"
        "  if (c.v != nil) {\n"
        "    print(math.sqrt(4.0))\n"
        '    val parsed = Int.parse("4")\n'
        "    if parsed != nil { print(parsed) }\n"
        "    return c.v + 1\n"
        "  }\n"
        "  return 0\n"
        "}\n"
        "print(f(C()))\n"
    )
    path = tmp_path / "native_module_refinement.lx"
    path.write_text(source, encoding="utf-8")

    checked = run_cli("--check", str(path))
    assert checked.returncode == 0, checked.stderr

    ran = run_cli("--engine=tree", str(path))
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "2.0\n4\n2\n"


def test_native_module_calls_preserve_field_cast_view() -> None:
    """#617: a view de cast em campo também sobrevive a uma chamada nativa."""
    source = (
        "class Box { var items: List[String]; init() { this.items = [] } }\n"
        "fn f(x: Any) -> String {\n"
        "  val b = Box()\n"
        "  b.items = x as List[String]\n"
        "  print(math.sqrt(4.0))\n"
        '  val parsed = Int.parse("4")\n'
        "  if parsed != nil { print(parsed) }\n"
        "  return b.items[0]\n"
        "}\n"
        'print(f(["a"]))\n'
    )
    lox = check(source)

    assert lox.reporter.had_error is False, [
        item.message for item in lox.reporter.batch().diagnostics
    ]


def test_write_effects_are_published_in_the_frozen_artifacts() -> None:
    source = (
        "class P {\n"
        "  var nome: String\n"
        "  init(nome: String) { this.nome = nome }\n"
        "  fn pure_m() -> Int { return len(this.nome) }\n"
        '  fn write_m() -> Nil { this.nome = "b" }\n'
        "}\n"
        "fn pure_fn(x: Int) -> Int { return x + 1 }\n"
        'fn writes_field(p: P) -> Nil { p.nome = "b" }\n'
        "fn writes_index(xs: List[Int]) -> Nil { xs[0] = 1 }\n"
        "fn mutates_list(xs: List[Int]) -> Nil { xs.push(1) }\n"
        "fn reads_container(xs: List[Int], m: Map[String, Int]) -> Int {\n"
        '  if (m.has("k")) { return m["k"] + len(xs) }\n'
        "  return 0\n"
        "}\n"
        "fn calls_writer(p: P) -> Nil { writes_field(p) }\n"
        "fn calls_pure(x: Int) -> Int { return pure_fn(x) }\n"
        "fn calls_pure_method(p: P) -> Int { return p.pure_m() }\n"
        "fn uses_len(x: Int) -> Int { return len([x]) }\n"
        "fn stores_lambda() -> fn(Int) -> Int { return fn(x: Int) => x + 1 }\n"
        "fn pure_default(x: Int = 1) -> Int { return x }\n"
        "val lam_pure = fn(x: Int) => x + 1\n"
        "val lam_writer = fn(xs: List[Int]) { xs.push(1) }\n"
    )
    lox = check(source)
    assert lox.reporter.had_error is False, [
        item.message for item in lox.reporter.batch().diagnostics
    ]
    checker = lox.last_checker
    assert checker is not None
    artifacts = checker.artifacts()

    assert dataclasses.is_dataclass(CheckArtifacts)
    assert "write_effects" in {field.name for field in dataclasses.fields(CheckArtifacts)}
    with pytest.raises(dataclasses.FrozenInstanceError):
        artifacts.__setattr__("write_effects", {})

    effects = artifacts.write_effects
    by_name = _effects_by_name(effects)
    assert by_name["init"] is True
    assert by_name["pure_m"] is False
    assert by_name["write_m"] is True
    assert by_name["pure_fn"] is False
    assert by_name["writes_field"] is True
    assert by_name["writes_index"] is True
    assert by_name["mutates_list"] is True
    assert by_name["reads_container"] is False
    assert by_name["calls_writer"] is True
    assert by_name["calls_pure"] is False
    assert by_name["calls_pure_method"] is False
    assert by_name["uses_len"] is False
    assert by_name["stores_lambda"] is False
    assert by_name["pure_default"] is False
    lambdas = [writes for node, writes in effects.items() if isinstance(node, Lambda)]
    assert sorted(lambdas) == [False, False, True]


_FIELD_WRITER_PRELUDE = (
    "fn run() -> Nil {\n"
    "  val p = P()\n"
    "  if (p.nome != nil) {\n"
    "    CALL\n"
    "    print(len(p.nome))\n"
    "  }\n"
    "}\n"
    "run()\n"
)


def _field_writer_source(prelude: str, call: str) -> str:
    return (
        'class P { var nome: String? = "a" }\n'
        + prelude
        + _FIELD_WRITER_PRELUDE.replace("CALL", call)
    )


FIELD_WRITER_CASES = [
    ("direct_field", 'fn writer(p: P) -> Nil { p.nome = "b" }\n', "writer(p)"),
    (
        "alias_field",
        'fn writer(p: P) -> Nil { val alias = p; alias.nome = "b" }\n',
        "writer(p)",
    ),
    (
        "index_write",
        "fn writer(xs: List[Int]) -> Nil { xs[0] = 1 }\nval xs: List[Int] = [1]\n",
        "writer(xs)",
    ),
    (
        "container_push",
        "fn writer(xs: List[Int]) -> Nil { xs.push(1) }\nval xs: List[Int] = [1]\n",
        "writer(xs)",
    ),
    (
        "container_pop",
        "fn writer(xs: List[Int]) -> Int { return xs.pop() }\nval xs: List[Int] = [1]\n",
        "writer(xs)",
    ),
    (
        "container_remove",
        'fn writer(m: Map[String, Int]) -> Int { return m.remove("k") }\n'
        'val m: Map[String, Int] = { "k": 1 }\n',
        "writer(m)",
    ),
    (
        "indirect_writer",
        'fn writer(p: P) -> Nil { p.nome = "b" }\nfn wrapper(p: P) -> Nil { writer(p) }\n',
        "wrapper(p)",
    ),
    (
        "function_value",
        'fn writer(p: P) -> Nil { p.nome = "b" }\n'
        "fn use_value(p: P) -> Nil {\n"
        "  val fnv = writer\n"
        "  fnv(p)\n"
        "}\n",
        "use_value(p)",
    ),
    (
        "lambda_value",
        "fn use_lambda(p: P) -> Nil {\n"
        '  val fnv: fn(P) -> Nil = fn(q: P) { q.nome = "b" }\n'
        "  fnv(p)\n"
        "}\n",
        "use_lambda(p)",
    ),
    (
        "callback",
        "fn apply(cb: fn(P) -> Nil, p: P) -> Nil { cb(p) }\n",
        'apply(fn(q: P) { q.nome = "b" }, p)',
    ),
    (
        "subclass_override",
        "class Base { fn m(p: P) -> Nil {} }\n"
        'class Sub(Base) { fn m(p: P) -> Nil { p.nome = "b" } }\n'
        "val base: Base = Sub()\n",
        "base.m(p)",
    ),
    (
        "interface_override",
        "interface I { fn m(p: P) -> Nil }\n"
        'class C implements I { fn m(p: P) -> Nil { p.nome = "b" } }\n'
        "val iface: I = C()\n",
        "iface.m(p)",
    ),
    (
        "constructor",
        "class Q {\n"
        "  var x: Int\n"
        "  init() { this.x = 0 }\n"
        "  fn m(p: P) -> Nil {}\n"
        "}\n"
        "fn build(p: P) -> Nil {\n"
        "  val q = Q()\n"
        "  q.m(p)\n"
        "}\n",
        "build(p)",
    ),
    (
        "generic_writer",
        'fn writer[T](p: P, x: T) -> Nil { p.nome = "b" }\n',
        "writer(p, 1)",
    ),
    (
        "interface_default_writer",
        'interface I { fn m(p: P) -> Nil { p.nome = "b" } }\n'
        "class C implements I {}\n"
        "val c = C()\n",
        "c.m(p)",
    ),
]


@pytest.mark.parametrize(("case", "prelude", "call"), FIELD_WRITER_CASES)
def test_call_of_a_writer_drops_field_refinement(case: str, prelude: str, call: str) -> None:
    lox = check(_field_writer_source(prelude, call))

    assert lox.reporter.had_error is True, case
    assert any(item.code is Code.INVALID_OPERANDS for item in lox.reporter.batch().diagnostics), (
        case
    )


def test_call_to_later_declared_function_is_conservative() -> None:
    source = (
        'class P { var nome: String? = "a" }\n'
        "fn run() -> Nil {\n"
        "  val p = P()\n"
        "  if (p.nome != nil) {\n"
        "    late(p)\n"
        "    print(len(p.nome))\n"
        "  }\n"
        "}\n"
        "fn late(p: P, _x: Int = 1) -> Nil {}\n"
        "run()\n"
    )
    lox = check(source)

    assert lox.reporter.had_error is True
    checker = lox.last_checker
    assert checker is not None
    by_name = _effects_by_name(checker.artifacts().write_effects)
    assert by_name["run"] is True
    assert by_name["late"] is False


def test_later_declared_writer_with_default_is_not_optimistic() -> None:
    source = (
        'class P { var nome: String? = "a" }\n'
        "fn run() -> Nil {\n"
        "  val p = P()\n"
        "  if (p.nome != nil) {\n"
        "    late(p)\n"
        "    print(len(p.nome))\n"
        "  }\n"
        "}\n"
        'fn late(p: P, _x: Int = 1) -> Nil { p.nome = "b" }\n'
        "run()\n"
    )
    lox = check(source)

    assert lox.reporter.had_error is True
    checker = lox.last_checker
    assert checker is not None
    by_name = _effects_by_name(checker.artifacts().write_effects)
    assert by_name["run"] is True
    assert by_name["late"] is True


def test_captured_variable_write_is_observable() -> None:
    lox = check(
        "fn run() -> Nil {\n"
        '  var x: String? = "a"\n'
        '  fn write_x() -> Nil { x = "b" }\n'
        "  if (x != nil) {\n"
        "    write_x()\n"
        "    print(len(x))\n"
        "  }\n"
        "}\n"
        "run()\n"
    )

    assert lox.reporter.had_error is True
    assert any(item.code is Code.INVALID_OPERANDS for item in lox.reporter.batch().diagnostics)


def test_global_variable_write_is_observable() -> None:
    lox = check(
        'var g: String? = "a"\n'
        'fn write_g() -> Nil { g = "b" }\n'
        "fn run() -> Nil {\n"
        "  if (g != nil) {\n"
        "    write_g()\n"
        "    print(len(g))\n"
        "  }\n"
        "}\n"
        "run()\n"
    )

    assert lox.reporter.had_error is True
    assert any(item.code is Code.INVALID_OPERANDS for item in lox.reporter.batch().diagnostics)


def test_write_effects_cover_user_iteration_super_this_and_generic_targets() -> None:
    source = (
        "class P {\n"
        '  var nome: String? = "a"\n'
        '  fn set_this() -> Nil { this.nome = "b" }\n'
        "}\n"
        "class Iter {\n"
        "  fn next() -> Int? { return nil }\n"
        "}\n"
        "class Seq {\n"
        "  fn iter() -> Iter { return Iter() }\n"
        "}\n"
        "fn loop_seq(s: Seq) -> Int {\n"
        "  var count: Int = 0\n"
        "  for _x in s { count = count + 1 }\n"
        "  return count\n"
        "}\n"
        'class Base { fn m(p: P) -> Nil { p.nome = "b" } }\n'
        "class Sub(Base) { fn n(p: P) -> Nil { super.m(p) } }\n"
        'interface I { fn m(p: P) -> Nil { p.nome = "b" } }\n'
        "class C implements I {}\n"
        'fn generic_writer[T](p: P, x: T) -> Nil { p.nome = "b" }\n'
    )
    by_name = _effects_by_name(_write_effects(source))

    assert by_name["set_this"] is True
    assert by_name["loop_seq"] is True
    assert by_name["m"] is True
    assert by_name["n"] is True
    assert by_name["generic_writer"] is True
