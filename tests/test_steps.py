import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from metaagentic.agent import Agent
from metaagentic.clients import Client, ClientError
from metaagentic.steps import (AgenticStep, FinalStep, InitialStep, ScriptStep, Step,
                               StepError, available_steps, create_step, register_step)
from metaagentic.steps.script import CONTEXT_ENV
from metaagentic.workflow import Workflow


class Echo(Client):
    name = "echo"

    def __init__(self):
        self.prompts = []

    def complete(self, prompt, system_prompt=None, model=None, effort=None, json_schema=None):
        self.prompts.append(prompt)
        return "answer"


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

    def test_agentic_harness_failure_names_the_step(self):
        def fail(*arguments, **options):
            raise ClientError("echo: exit code 1: overloaded")
        client = Echo()
        client.complete = fail
        with self.assertRaisesRegex(StepError, "agentic step 'review': echo: exit code 1"):
            AgenticStep("review", Agent("a", "sys", client)).run({})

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

    def test_script_python_prelude(self):
        """json, sys, AgenticProject and `context` are there without importing them, and
        tracebacks keep the script's own line numbers."""
        step = create_step({"kind": "script", "id": "s", "script": (
            "d = json.load(sys.stdin)\n"
            "print(json.dumps({'in': d['a'], 'prev': context['previous']['a'],\n"
            "                  'lib': create_or_get_project is agentic_project.create_or_get_project,\n"
            "                  'done': DONE}))")})
        self.assertEqual(step.run({"a": 1}), {"in": 1, "prev": 1, "lib": True, "done": "Done"})
        broken = create_step({"kind": "script", "id": "b", "script": "x = 1\nraise ValueError('bad')"})
        with self.assertRaisesRegex(StepError, r'(?s)"<script>", line 2.*ValueError: bad'):
            broken.run({})

    def test_script_context_and_agentic_project(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        wf = Workflow.from_dict({"steps": [
            {"kind": "initial", "id": "i", "transitions": ["next"]},
            {"kind": "script", "id": "plan", "transitions": ["next"], "script":
                "print(json.dumps({'tasks': ['# One', '# Two']}))"},
            {"kind": "script", "id": "add", "transitions": ["next"], "script":
                "p = create_or_get_project(context['input']['project'])\n"
                "for c in context['plan']['tasks']:\n"
                "    p.create_task(c)\n"
                "print(json.dumps({'names': [t.name for t in p.available_tasks]}))"},
            {"kind": "final", "id": "f"}],
            "transitions": {"i": {"next": "plan"}, "plan": {"next": "add"}, "add": {"next": "f"}}})
        with mock.patch.dict(os.environ, {"AGENTIC_PROJECTS_PATH": tmp}):
            self.assertEqual(wf.run({"project": "demo"}), {"names": ["One", "Two"]})
        self.assertTrue(os.path.exists(os.path.join(tmp, "demo", "tasks", "task_1.md")))

    def test_script_context_file_for_other_languages(self):
        seen = {}

        def runner(argv, **kw):
            with open(kw["env"][CONTEXT_ENV], encoding="utf-8") as f:
                seen.update(json.load(f))
            return subprocess.CompletedProcess(argv, 0, "ok", "")
        ScriptStep("s", "cat $METAAGENTIC_CONTEXT", "bash", runner=runner).run({"k": "é"})
        self.assertEqual(seen, {"input": {"k": "é"}, "previous": {"k": "é"}})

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

    def test_registry(self):
        self.assertLessEqual({"agentic", "final", "initial", "script"},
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
