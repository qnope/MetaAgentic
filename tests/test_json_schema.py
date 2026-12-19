import json
import subprocess
import unittest

from jsonschema import SchemaError

from metaagentic.clients import ClaudeClient, ClientError, CursorClient
from metaagentic.schema import extract_json, validate

SCHEMA = {"type": "object", "required": ["n"], "additionalProperties": False,
          "properties": {"n": {"type": "integer", "minimum": 0},
                         "tags": {"type": "array", "items": {"type": "string"}}}}


class SequenceRunner:
    def __init__(self, *outputs):
        self.outputs, self.calls = list(outputs), []

    def __call__(self, argv, input=None, timeout=None):
        self.calls.append((argv, input))
        return subprocess.CompletedProcess(argv, 0, self.outputs.pop(0), "")


class ValidateTest(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(validate({"n": 1, "tags": ["a"]}, SCHEMA), [])

    def test_errors(self):
        self.assertTrue(validate({}, SCHEMA))
        self.assertTrue(validate({"n": "1"}, SCHEMA))
        self.assertTrue(validate({"n": True}, SCHEMA))
        self.assertTrue(validate({"n": -1}, SCHEMA))
        self.assertTrue(validate({"n": 1, "x": 1}, SCHEMA))
        self.assertTrue(validate({"n": 1, "tags": [1]}, SCHEMA))

    def test_ref_and_oneof_are_enforced(self):
        schema = {"$defs": {"id": {"type": "integer"}},
                  "type": "object",
                  "properties": {"a": {"$ref": "#/$defs/id"},
                                 "b": {"oneOf": [{"type": "string"}, {"type": "null"}]}}}
        self.assertEqual(validate({"a": 1, "b": None}, schema), [])
        self.assertTrue(validate({"a": "x"}, schema))
        self.assertTrue(validate({"b": 3}, schema))

    def test_error_paths(self):
        self.assertEqual(validate({"n": 1, "tags": ["a", 2]}, SCHEMA),
                         ["$.tags[1]: 2 is not of type 'string'"])

    def test_invalid_schema_raises(self):
        with self.assertRaises(SchemaError):
            validate({}, {"type": "nope"})

    def test_extract(self):
        self.assertEqual(extract_json('{"a": 1}'), {"a": 1})
        self.assertEqual(extract_json('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(extract_json('Sure! {"a": [1]} done'), {"a": [1]})
        with self.assertRaises(ValueError):
            extract_json("nothing")


class ClaudeNativeTest(unittest.TestCase):
    def test_flag_passed_no_retry(self):
        r = SequenceRunner('{"n": 1}')
        out = ClaudeClient(runner=r).run("hi", json_schema=SCHEMA)
        self.assertEqual(out, '{"n": 1}')
        self.assertEqual(r.calls[0][0], ["claude", "-p", "--json-schema", json.dumps(SCHEMA),
                                         *ClaudeClient.trace_args])
        self.assertEqual(r.calls[0][1], "hi")


class ClaudeRetryTest(unittest.TestCase):
    def test_retries_without_injecting_schema_in_prompt(self):
        r = SequenceRunner('{"n": "x"}', '{"n": 1}')
        out = ClaudeClient(runner=r).run("hi", json_schema=SCHEMA)
        self.assertEqual(out, '{"n": 1}')
        self.assertEqual(len(r.calls), 2)
        self.assertNotIn("JSON Schema", r.calls[0][1])
        self.assertNotIn("JSON Schema", r.calls[1][1])
        self.assertIn("is not of type 'integer'", r.calls[1][1])


class CustomValidatorTest(unittest.TestCase):
    def test_validator_loops_on_errors(self):
        r = SequenceRunner("short", "long enough")
        check = lambda out: [] if len(out) > 8 else [f"too short ({len(out)})"]
        out = CursorClient(runner=r).run("hi", validator=check)
        self.assertEqual(out, "long enough")
        self.assertIn("too short (5)", r.calls[1][1])

    def test_validator_and_schema_combined(self):
        r = SequenceRunner('{"n": 1}', '{"n": 5}')
        check = lambda out: [] if '"n": 5' in out else ["n must be 5"]
        out = ClaudeClient(runner=r).run("hi", json_schema=SCHEMA, validator=check)
        self.assertEqual(out, '{"n": 5}')


class CursorLoopTest(unittest.TestCase):
    def test_valid_first_try(self):
        r = SequenceRunner('```json\n{"n": 2}\n```')
        self.assertEqual(CursorClient(runner=r).run("hi", json_schema=SCHEMA), '{"n": 2}')
        self.assertEqual(len(r.calls), 1)
        self.assertIn("JSON Schema", r.calls[0][1])

    def test_retries_until_valid(self):
        r = SequenceRunner("not json", '{"n": "x"}', '{"n": 3}')
        out = CursorClient(runner=r).run("hi", json_schema=SCHEMA)
        self.assertEqual(out, '{"n": 3}')
        self.assertEqual(len(r.calls), 3)
        self.assertIn("previous answer was invalid", r.calls[2][1])
        self.assertIn("is not of type 'integer'", r.calls[2][1])

    def test_gives_up(self):
        r = SequenceRunner("bad", "bad", "bad")
        with self.assertRaisesRegex(ClientError, "no valid output after 3 attempts"):
            CursorClient(runner=r).run("hi", json_schema=SCHEMA)
        self.assertEqual(len(r.calls), 3)

    def test_no_schema_no_loop(self):
        r = SequenceRunner("plain")
        self.assertEqual(CursorClient(runner=r).run("hi"), "plain")


if __name__ == "__main__":
    unittest.main()
