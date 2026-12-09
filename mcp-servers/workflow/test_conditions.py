"""Tests of conditions.py: conditions `function(arguments) op value`, proved by calling a Python tool."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from conditions import ConditionError, evaluate, parse  # noqa: E402


class Tool:
    """A fake tool caller: returns `value` and records each call."""

    def __init__(self, value):
        self.value = value
        self.calls = []

    def __call__(self, name, args):
        self.calls.append((name, args))
        return self.value


class EvaluateTest(unittest.TestCase):
    # B12
    def test_equality_that_holds_gives_true_and_the_tool_value(self):
        tool = Tool(0)
        self.assertEqual(evaluate('f("x") == 0', tool), (True, 0))
        self.assertEqual(tool.calls, [("f", ["x"])])

    def test_equality_that_does_not_hold_gives_false_and_the_tool_value(self):
        self.assertEqual(evaluate('f("x") == 0', Tool(2)), (False, 2))

    def test_the_condition_of_the_spec_calls_the_tool_with_its_text_argument(self):
        tool = Tool(0)
        self.assertEqual(evaluate('tdd_progress("count --not-done") == 0', tool), (True, 0))
        self.assertEqual(tool.calls, [("tdd_progress", ["count --not-done"])])

    def test_each_operator_compares_the_tool_value_with_the_literal(self):
        cases = [
            ("f() != 1", 2, True), ("f() != 1", 1, False),
            ("f() < 3", 2, True), ("f() < 3", 3, False),
            ("f() <= 3", 3, True), ("f() <= 3", 4, False),
            ("f() > 3", 4, True), ("f() > 3", 3, False),
            ("f() >= 3", 3, True), ("f() >= 3", 2, False),
        ]
        for text, value, holds in cases:
            with self.subTest(text=text, value=value):
                self.assertEqual(evaluate(text, Tool(value)), (holds, value))

    def test_true_false_none_numbers_and_texts_are_accepted_values_and_arguments(self):
        cases = [
            ("f(True) == True", True, [True]),
            ("f(False) == False", False, [False]),
            ("f(None) == None", None, [None]),
            ("f(1.5, -2) == -2.5", -2.5, [1.5, -2]),
            ("f('a', \"b\") == 'yes'", "yes", ["a", "b"]),
        ]
        for text, value, args in cases:
            with self.subTest(text=text):
                tool = Tool(value)
                self.assertEqual(evaluate(text, tool), (True, value))
                self.assertEqual(tool.calls[0][1], args)

    def test_parse_gives_the_function_the_arguments_the_operator_and_the_value(self):
        condition = parse('tdd_progress("real-test") == True')
        self.assertEqual((condition.function, condition.args, condition.op, condition.value),
                         ("tdd_progress", ["real-test"], "==", True))


class WrongFormTest(unittest.TestCase):
    # B13
    WRONG = [
        "x == 0",
        "f(y) == 0",
        "f(1+1) == 0",
        "f() and g()",
        '__import__("os").system("x") == 0',
        "f() == y",
        "f() == 0 == 0",
        "f(x=1) == 0",
        "f() == [1]",
        "f(",
        "",
    ]

    def test_another_form_is_an_error_that_shows_the_allowed_form_and_calls_no_tool(self):
        for text in self.WRONG:
            with self.subTest(text=text):
                tool = Tool(0)
                with self.assertRaises(ConditionError) as error:
                    evaluate(text, tool)
                self.assertIn("function(arguments) op value", str(error.exception))
                self.assertEqual(tool.calls, [])

    def test_parse_of_another_form_is_an_error_that_shows_the_allowed_form(self):
        for text in self.WRONG:
            with self.subTest(text=text):
                with self.assertRaises(ConditionError) as error:
                    parse(text)
                self.assertIn("function(arguments) op value", str(error.exception))

    def test_a_call_of_an_unknown_function_is_an_error_that_names_it_and_calls_no_tool(self):
        tool = Tool(0)
        with self.assertRaises(ConditionError) as error:
            evaluate('g("x") == 0', tool, functions=["tdd_progress"])
        message = str(error.exception)
        self.assertIn("g", message)
        self.assertIn("function(arguments) op value", message)
        self.assertEqual(tool.calls, [])
        with self.assertRaises(ConditionError):
            parse('g("x") == 0', functions=["tdd_progress"])

    def test_a_known_function_is_accepted(self):
        self.assertEqual(evaluate('tdd_progress("x") == 0', Tool(0), functions=["tdd_progress"]), (True, 0))


if __name__ == "__main__":
    unittest.main()
