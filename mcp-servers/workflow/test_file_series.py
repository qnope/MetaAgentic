"""Tests of file_series.py: the series of numbered files of a `files` output."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from file_series import read_series  # noqa: E402


def touch(folder, *names):
    for name in names:
        path = Path(folder) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")


class ReadSeriesTest(unittest.TestCase):
    # B7
    def test_the_items_are_in_numeric_order_with_the_absolute_path_of_their_file(self):
        with tempfile.TemporaryDirectory() as folder:
            touch(folder, "tasks_10.md", "tasks_2.md", "tasks_0.md", "tasks_1.md")
            series = read_series("tasks_{N}.md", "feat", folder)
            self.assertEqual([item["id"] for item in series], [0, 1, 2, 10])
            self.assertEqual([item["value"] for item in series],
                             [str(Path(folder) / f"tasks_{n}.md") for n in (0, 1, 2, 10)])

    # B8
    def test_the_files_that_do_not_match_are_ignored(self):
        with tempfile.TemporaryDirectory() as folder:
            touch(folder, "tasks_a.md", "tasks_.md", "tasks_1.txt", "tasks_3.md.bak", "sub/tasks_4.md", "tasks_5.md")
            series = read_series("tasks_{N}.md", "feat", folder)
            self.assertEqual([item["id"] for item in series], [5])

    # B9
    def test_an_empty_or_missing_folder_gives_an_empty_series(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(read_series("tasks_{N}.md", "feat", folder), [])
            self.assertEqual(read_series("nowhere/tasks_{N}.md", "feat", folder), [])

    # B10
    def test_home_and_run_are_expanded_before_the_search(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as folder:
            touch(home, "work/feat/tasks_0.md", "work/feat/tasks_7.md", "work/feat/T1/tasks_9.md")
            series = read_series("~/work/{run}/tasks_{N}.md", "feat/T1", folder, home=home)
            self.assertEqual([item["id"] for item in series], [0, 7])
            self.assertEqual(series[0]["value"], str(Path(home) / "work/feat/tasks_0.md"))
            series = read_series("$HOME/work/{run}/tasks_{N}.md", "feat", folder, home=home)
            self.assertEqual([item["id"] for item in series], [0, 7])

    def test_a_relative_path_is_relative_to_the_folder_of_the_project(self):
        with tempfile.TemporaryDirectory() as folder:
            touch(folder, "out/t_3.md")
            series = read_series("out/t_{N}.md", "feat", folder)
            self.assertEqual(series, [{"id": 3, "value": str(Path(folder) / "out/t_3.md")}])


if __name__ == "__main__":
    unittest.main()
