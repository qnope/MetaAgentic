import unittest

from metaagentic.agent import Agent
from metaagentic.clients import Client


class Recorder(Client):
    name = "recorder"

    def __init__(self):
        self.calls = []

    def complete(self, prompt, system_prompt=None, model=None, effort=None, json_schema=None):
        self.calls.append((prompt, system_prompt, model, effort, json_schema))
        return "ok"


class AgentTest(unittest.TestCase):
    def test_fields(self):
        c = Recorder()
        a = Agent("reviewer", "Be strict.", c)
        self.assertEqual((a.name, a.system_prompt), ("reviewer", "Be strict."))
        self.assertIs(a.client, c)

    def test_run_uses_system_prompt(self):
        c = Recorder()
        self.assertEqual(Agent("a", "sys", c).run("hello"), "ok")
        self.assertEqual(c.calls, [("hello", "sys", None, None, None)])

    def test_run_forwards_model_and_effort(self):
        c = Recorder()
        Agent("a", "sys", c, model="opus", effort="high").run("hello")
        self.assertEqual(c.calls, [("hello", "sys", "opus", "high", None)])


if __name__ == "__main__":
    unittest.main()
