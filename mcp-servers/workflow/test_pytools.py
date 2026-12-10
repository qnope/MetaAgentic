"""Tests of pytools.py: the public functions of the tools file of a workflow, as MCP tools."""
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from pytools import ToolCallError, call_tool, load_tools, state_file  # noqa: E402


class PyToolsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def tools(self, source):
        path = self.folder / "flow.py"
        path.write_text(textwrap.dedent(source), encoding="utf-8")
        return {tool.name: tool for tool in load_tools(path)}

    def test_typed_function_is_a_tool_with_its_docstring_and_schema(self):
        tools = self.tools('''
            def f(name: str, n: int, x: float, flag: bool, items: list, opts: dict = None):
                """Does f."""
                return name
        ''')
        self.assertEqual(list(tools), ["f"])
        tool = tools["f"]
        self.assertEqual(tool.description, "Does f.")
        self.assertEqual(tool.input_schema["type"], "object")
        properties = tool.input_schema["properties"]
        self.assertEqual({key: value["type"] for key, value in properties.items()}, {
            "name": "string", "n": "integer", "x": "number", "flag": "boolean", "items": "array", "opts": "object",
        })
        self.assertEqual(tool.input_schema["required"], ["name", "n", "x", "flag", "items"])

    def test_private_and_imported_functions_are_no_tools(self):
        tools = self.tools('''
            from os.path import join

            def _hidden():
                return 1

            def shown():
                return 2
        ''')
        self.assertEqual(list(tools), ["shown"])

    def test_missing_tools_file_gives_no_tool(self):
        self.assertEqual(load_tools(self.folder / "missing.py"), [])

    def test_call_returns_the_value_as_json_text(self):
        tools = self.tools('''
            def f():
                return {"a": 1}
        ''')
        self.assertEqual(call_tool(tools["f"], {}), '{"a": 1}')

    def test_call_passes_the_arguments(self):
        tools = self.tools('''
            def add(a: int, b: int = 1):
                return a + b
        ''')
        self.assertEqual(call_tool(tools["add"], {"a": 2}), "3")

    def test_exception_of_the_function_is_a_tool_error_with_its_message(self):
        tools = self.tools('''
            def f():
                raise ValueError("bad")
        ''')
        with self.assertRaises(ToolCallError) as caught:
            call_tool(tools["f"], {})
        self.assertIn("bad", str(caught.exception))

    # B16
    def test_state_file_parameter_is_replaced_by_a_required_run_property(self):
        tools = self.tools('''
            def f(command: str, state_file: str):
                return command
        ''')
        schema = tools["f"].input_schema
        self.assertEqual(set(schema["properties"]), {"command", "run"})
        self.assertEqual(schema["properties"]["run"]["type"], "string")
        self.assertEqual(sorted(schema["required"]), ["command", "run"])

    def test_function_without_state_file_has_no_run_property(self):
        tools = self.tools('''
            def f(command: str, n: int = 1):
                return command
        ''')
        self.assertEqual(tools["f"].input_schema,
                         {"type": "object", "properties": {"command": {"type": "string"}, "n": {"type": "integer"}},
                          "required": ["command"]})

    # B7
    def test_state_file_of_a_child_run_is_the_state_file_of_its_root_run(self):
        self.assertEqual(state_file(self.folder, "feat/T1"), str(self.folder / "feat.tools.json"))
        self.assertEqual(state_file(self.folder, "feat"), str(self.folder / "feat.tools.json"))


if __name__ == "__main__":
    unittest.main()
