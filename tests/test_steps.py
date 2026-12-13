import subprocess
import unittest

from metaagentic.agent import Agent
from metaagentic.clients import Client
from metaagentic.steps import (AgenticStep, FinalStep, HumanStep, InitialStep,
                               NaturalStep, ScriptStep, Step, StepError,
                               available_steps, create_step, register_step)


class Echo(Client):
    name = "echo"

    def __init__(self):
        self.prompts = []

    def complete(self, prompt, system_prompt=None, model=None, effort=None, json_schema=None):
        self.prompts.append(prompt)
        return "answer"


def upper(s):
    return s.upper()


class StepsTest(unittest.TestCase):
    def test_initial_final_passthrough(self):
        self.assertEqual(InitialStep("i").run("x"), "x")
        self.assertEqual(FinalStep("f").run("x"), "x")

    def test_agentic_placeholder_and_append(self):
        c = Echo()
        a = Agent("a", "sys", c)
        self.assertEqual(AgenticStep("s", a, "Review: {input}!").run("code"), "answer")
        AgenticStep("s", a, "Review").run("code")
        AgenticStep("s", a).run("code")
        self.assertEqual(c.prompts, ["Review: code!", "Review\n\ncode", "code"])

    def test_agentic_from_json(self):
        step = create_step({"kind": "agentic", "id": "s", "client": "claude",
                            "system_prompt": "sys", "model": "m", "prompt": "p"})
        self.assertEqual((step.agent.system_prompt, step.agent.model), ("sys", "m"))
        with self.assertRaises(StepError):
            create_step({"kind": "agentic", "id": "s", "client": "claude", "bogus": 1})
        with self.assertRaises(StepError):
            create_step({"kind": "agentic", "id": "s", "client": "nope"})

    def test_script_real_python(self):
        step = create_step({"kind": "script", "id": "s",
                            "script": "import sys; print(sys.stdin.read().upper())"})
        self.assertEqual(step.run("abc"), "ABC")

    def test_script_failure_and_runner(self):
        calls = []

        def runner(argv, **kw):
            calls.append((argv, kw["input"]))
            return subprocess.CompletedProcess(argv, 2, "", "boom")
        step = ScriptStep("s", "echo hi", "bash", runner=runner)
        with self.assertRaisesRegex(StepError, "exit code 2: boom"):
            step.run("in")
        self.assertEqual(calls, [(["bash", "-c", "echo hi"], "in")])

    def test_script_unknown_language(self):
        with self.assertRaises(StepError):
            ScriptStep("s", "x", "cobol")

    def test_human(self):
        asked = []
        step = HumanStep("h", "Approve?", ask=lambda m: asked.append(m) or "yes")
        self.assertEqual(step.run("plan"), "yes")
        self.assertEqual(asked, ["Approve?\n\nplan\n> "])

    def test_natural_callable_and_reference(self):
        self.assertEqual(NaturalStep("n", upper).run("a"), "A")
        self.assertEqual(NaturalStep("n", "tests.test_steps:upper").run("a"), "A")
        with self.assertRaises(StepError):
            NaturalStep("n", "nomodule")
        with self.assertRaises(StepError):
            NaturalStep("n", "tests.test_steps:missing")

    def test_registry(self):
        self.assertLessEqual({"agentic", "final", "human", "initial", "natural", "script"},
                             set(available_steps()))
        with self.assertRaisesRegex(StepError, "unknown step kind"):
            create_step({"kind": "zzz", "id": "x"})
        with self.assertRaisesRegex(StepError, "no `kind`"):
            create_step({"id": "x"})

    def test_register_custom_kind(self):
        @register_step
        class Reverse(Step):
            kind = "reverse"

            def run(self, input):
                return input[::-1]
        self.assertEqual(create_step({"kind": "reverse", "id": "r"}).run("ab"), "ba")
        with self.assertRaises(ValueError):
            register_step(type("Other", (Step,), {"kind": "reverse", "run": lambda s, i: i}))
        with self.assertRaises(StepError):
            create_step({"kind": "reverse", "id": "r", "extra": 1})


if __name__ == "__main__":
    unittest.main()
