import os
import sys
import tempfile
import unittest
import warnings
from pathlib import Path
from unittest import mock

from metaagentic import plugins
from metaagentic.steps import available_steps, create_step
from metaagentic.ui.chat import plugin_kinds
from metaagentic.ui.references import fields
from metaagentic.ui.server import step_ui

PLUGIN = '''
from metaagentic.steps import Step, register_step


@register_step
class EchoStep(Step):
    kind = "test_echo"
    ui_fields = [["word"]]
    ui_defaults = {"word": "hi"}
    ai_description = "word (text echoed)."

    def __init__(self, id, word=""):
        super().__init__(id)
        self.word = word

    def options(self):
        return {"word": self.word}

    @classmethod
    def output_fields(cls, data):
        return ["echo"]

    def run(self, input, context=None):
        return {"echo": self.word}
'''


class PluginTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        Path(cls.tmp.name, "ma_test_plugin.py").write_text(PLUGIN, "utf-8")
        Path(cls.tmp.name, "ma_broken_plugin.py").write_text("raise ImportError('boom')", "utf-8")
        sys.path.insert(0, cls.tmp.name)
        with mock.patch.dict(os.environ,
                             {plugins.ENV: "ma_test_plugin, ma_broken_plugin"}):
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                plugins.load_plugins(force=True)
        cls.warning = " ".join(str(w.message) for w in caught)

    @classmethod
    def tearDownClass(cls):
        sys.path.remove(cls.tmp.name)
        cls.tmp.cleanup()

    def test_env_plugin_registers_its_kind(self):
        self.assertIn("ma_test_plugin", plugins.load_plugins())
        self.assertNotIn("ma_broken_plugin", plugins.load_plugins())
        self.assertIn("test_echo", available_steps())
        self.assertEqual(create_step({"kind": "test_echo", "id": "e", "word": "yo"}).run({}),
                         {"echo": "yo"})

    def test_broken_plugin_warns(self):
        self.assertIn("boom", self.warning)

    def test_designer_metadata(self):
        self.assertEqual(step_ui()["test_echo"], {"fields": [["word"]], "defaults": {"word": "hi"}})
        self.assertNotIn("agentic", step_ui())
        self.assertIn('"test_echo" steps: word (text echoed).', plugin_kinds())
        self.assertEqual(fields({"kind": "test_echo", "id": "e"}), ["echo"])
        self.assertEqual(fields({"kind": "unknown_kind", "id": "e"}), ["output"])

