import unittest

from human_step import ask_event


def run_ask(answers, name="Review", prompt="Is it fine?", events=("approved", "rejected")):
    answers = iter(answers)
    shown = []
    event = ask_event(name, prompt, list(events), input_fn=lambda _p="": next(answers), output_fn=shown.append)
    return event, "\n".join(shown)


class HumanStepTest(unittest.TestCase):
    def test_number_picks_event(self):
        event, _ = run_ask(["2"])
        self.assertEqual(event, "rejected")

    def test_invalid_answers_ask_again(self):
        event, shown = run_ask(["x", "9", "1"])
        self.assertEqual(event, "approved")
        self.assertGreaterEqual(shown.count("1. approved"), 3)

    def test_text_shows_name_prompt_and_numbered_events(self):
        _, shown = run_ask(["1"])
        self.assertIn("Review", shown)
        self.assertIn("Is it fine?", shown)
        self.assertIn("1. approved", shown)
        self.assertIn("2. rejected", shown)


if __name__ == "__main__":
    unittest.main()
