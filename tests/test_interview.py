"""The interview example (examples/interview.json), with a fake agent and a fake user."""
import dataclasses
import json
import unittest
from pathlib import Path

from metaagentic.ask_user import Asker
from metaagentic.clients import Client
from metaagentic.steps import condition
from metaagentic.workflow import Workflow

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "interview.json"
REQUEST = "A todo app"
ANSWER_LIMIT = 50
DOCUMENT = "# Todo app\n\nThe document."
DATABASE_QUESTION = {"question": "Which database?", "choices": ["SQLite", "PostgreSQL"]}
USERS_QUESTION = {"question": "Who uses it?"}
OFFLINE_QUESTION = {"question": "Must it work offline?", "choices": ["Yes", "No"]}


class FakeAgent(Client):
    """Answers the `ask` step with `rounds` in order (each one `{"known", "questions"}`) and
    the `compile` step with `DOCUMENT`. Records every prompt it receives."""
    name = "fake"

    def __init__(self, rounds: list[dict]):
        self.rounds = iter(rounds)
        self.ask_prompts: list[str] = []
        self.compile_prompts: list[str] = []

    def complete(self, prompt, system_prompt=None, model=None, effort=None, json_schema=None):
        if json_schema is None:
            self.compile_prompts.append(prompt)
            return DOCUMENT
        self.ask_prompts.append(prompt)
        return json.dumps(next(self.rounds))


def fake_user(typed_lines: list[str]):
    """An `Asker` answering in the terminal with `typed_lines` in order, and the list of
    the prompts it was shown."""
    remaining_lines = iter(typed_lines)
    shown_prompts: list[str] = []

    def read_line(prompt: str) -> str:
        shown_prompts.append(prompt)
        return next(remaining_lines)

    return Asker(read_line), shown_prompts


def interview(rounds: list[dict], typed_lines: list[str]):
    """Runs the example with a fake agent giving `rounds` and a user typing `REQUEST` when
    asked for the request (step `prompt`), then `typed_lines` to the questions. Returns (the
    result of the workflow, the fake agent, the prompts of the questions shown to the
    user)."""
    workflow = Workflow.load(str(EXAMPLE))
    agent = FakeAgent(rounds)
    for step_id in ("ask", "compile"):
        step = workflow.steps[step_id]
        step.agent = dataclasses.replace(step.agent, client=agent)
    workflow.steps["prompt"].asker, _ = fake_user([REQUEST])
    workflow.steps["answer"].asker, shown_prompts = fake_user(typed_lines)
    result = workflow.run({})
    return result, agent, shown_prompts


class InterviewExampleTest(unittest.TestCase):
    def test_it_asks_until_the_agent_has_no_more_questions(self):
        rounds = [{"known": "- a todo app", "questions": [DATABASE_QUESTION, USERS_QUESTION]},
                  {"known": "- a todo app\n- SQLite, for me", "questions": [OFFLINE_QUESTION]},
                  {"known": "- a todo app\n- SQLite, for me\n- offline", "questions": []}]
        result, agent, shown_prompts = interview(rounds, ["a", "Only me", ""])
        self.assertEqual(result, {"output": DOCUMENT})
        self.assertTrue(shown_prompts[0].startswith(
            "(1/2) Which database?\n  a. SQLite\n  b. PostgreSQL\n"))
        self.assertEqual(len(shown_prompts), 3)

        first_prompt, second_prompt, third_prompt = agent.ask_prompts
        self.assertIn(f"Request:\n{REQUEST}", first_prompt)
        self.assertNotIn("SQLite", first_prompt)
        # Each round gets the notes of the round before and the answers just given.
        self.assertIn("- a todo app", second_prompt)
        self.assertIn("Which database?\nSQLite\n\nWho uses it?\nOnly me", second_prompt)
        self.assertIn("- SQLite, for me", third_prompt)
        self.assertIn("Must it work offline?\n(no answer)", third_prompt)
        self.assertNotIn("Which database?", third_prompt)

        (compile_prompt,) = agent.compile_prompts
        self.assertIn("- a todo app\n- SQLite, for me\n- offline", compile_prompt)
        self.assertIn("Only me", compile_prompt)
        self.assertIn(f"Request:\n{REQUEST}", compile_prompt)

    def test_the_user_can_stop_the_questions(self):
        rounds = [{"known": "- a todo app", "questions": [DATABASE_QUESTION, USERS_QUESTION]}]
        result, agent, shown_prompts = interview(rounds, ["b", "/stop"])
        self.assertEqual(result, {"output": DOCUMENT})
        self.assertEqual(len(agent.ask_prompts), 1)
        # The answers given before stopping reach the document through the history.
        (compile_prompt,) = agent.compile_prompts
        self.assertIn("PostgreSQL", compile_prompt)
        self.assertIn("- a todo app", compile_prompt)

    def test_a_large_request_can_take_a_hundred_questions(self):
        ten_questions = [{"question": f"Decision {number}?"} for number in range(10)]
        rounds = [{"known": "- [ ] tree", "questions": ten_questions}] * 10
        rounds.append({"known": "- [x] tree", "questions": []})
        result, agent, shown_prompts = interview(rounds, ["yes"] * 100)
        self.assertEqual(result, {"output": DOCUMENT})
        self.assertEqual(len(shown_prompts), 100)

    def test_it_stops_after_fifty_answers(self):
        is_done = Workflow.load(str(EXAMPLE)).steps["ask"].conditions["done"]
        still_asking = {"questions": [USERS_QUESTION]}

        def context_after(rounds_answered: int) -> dict:
            return {"ask": still_asking, "history": {"answer": [{}] * rounds_answered}}

        self.assertFalse(condition.evaluate(is_done, context_after(ANSWER_LIMIT - 1)))
        self.assertTrue(condition.evaluate(is_done, context_after(ANSWER_LIMIT)))


if __name__ == "__main__":
    unittest.main()
