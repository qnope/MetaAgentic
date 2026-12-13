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


def upper(d):
    return {k: v.upper() for k, v in d.items()}


class StepsTest(unittest.TestCase):
    def test_initial_final_passthrough(self):
        self.assertEqual(InitialStep("i").run({"a": 1}), {"a": 1})
        self.assertEqual(FinalStep("f").run({"a": 1}), {"a": 1})

    def test_agentic_placeholder_and_append(self):
        c = Echo()
        a = Agent("a", "sys", c)
        inp = {"code": "x=1", "n": 2}
        self.assertEqual(AgenticStep("s", a, "Review {{previous.code}} ({{input.n}})!").run(inp),
                         {"output": "answer"})
        AgenticStep("s", a, "Review").run({"code": "x"})
        AgenticStep("s", a).run({"code": "x"})
        js = '{\n  "code": "x"\n}'
        self.assertEqual(c.prompts, ["Review x=1 (2)!", "Review\n\n" + js, js])

    def test_agentic_json_output(self):
        c = Echo()
        c.complete = lambda *a, **k: '```json\n{"score": 3}\n```'
        a = Agent("a", "sys", c, json_schema={"type": "object"})
        self.assertEqual(AgenticStep("s", a).run({}), {"score": 3})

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
                            "script": "import sys, json; d = json.load(sys.stdin); print(json.dumps({k: v.upper() for k, v in d.items()}))"})
        self.assertEqual(step.run({"a": "b"}), {"a": "B"})
        text = create_step({"kind": "script", "id": "t", "script": "print('hi')"})
        self.assertEqual(text.run({}), {"output": "hi"})

    def test_script_failure_and_runner(self):
        calls = []

        def runner(argv, **kw):
            calls.append((argv, kw["input"]))
            return subprocess.CompletedProcess(argv, 2, "", "boom")
        step = ScriptStep("s", "echo hi", "bash", runner=runner)
        with self.assertRaisesRegex(StepError, "exit code 2: boom"):
            step.run({"k": "in"})
        self.assertEqual(calls, [(["bash", "-c", "echo hi"], '{"k": "in"}')])

    def test_script_unknown_language(self):
        with self.assertRaises(StepError):
            ScriptStep("s", "x", "cobol")

    def test_human(self):
        asked = []
        step = HumanStep("h", "Approve?", ask=lambda m: asked.append(m) or "yes")
        self.assertEqual(step.run({"plan": "p"}),
                         {"prompt": 'Approve?\n\n{\n  "plan": "p"\n}', "output": "yes"})
        self.assertEqual(asked, ['Approve?\n\n{\n  "plan": "p"\n}\n> '])

    def test_human_multiline(self):
        asked, lines = [], iter(["one", "two", ""])
        step = HumanStep("h", "Q?", multiline=True, ask=lambda m: asked.append(m) or next(lines))
        self.assertEqual(step.run({}), {"prompt": "Q?", "output": "one\ntwo"})
        self.assertEqual(asked, ["Q?\n(end with an empty line)\n> ", "> ", "> "])
        self.assertEqual(step.to_dict(), {"kind": "human", "id": "h", "prompt": "Q?",
                                          "multiline": True})
        with self.assertRaises(StepError):
            HumanStep("h", multiline="yes")

    def test_natural_callable_and_reference(self):
        self.assertEqual(NaturalStep("n", upper).run({"k": "a"}), {"k": "A"})
        self.assertEqual(NaturalStep("n", "tests.test_steps:upper").run({"k": "a"}), {"k": "A"})
        with self.assertRaises(StepError):
            NaturalStep("n", lambda d: "not a dict").run({})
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
                return {"v": input["v"][::-1]}
        self.assertEqual(create_step({"kind": "reverse", "id": "r"}).run({"v": "ab"}),
                         {"v": "ba"})
        with self.assertRaises(ValueError):
            register_step(type("Other", (Step,), {"kind": "reverse", "run": lambda s, i: i}))
        with self.assertRaises(StepError):
            create_step({"kind": "reverse", "id": "r", "extra": 1})


if __name__ == "__main__":
    unittest.main()
