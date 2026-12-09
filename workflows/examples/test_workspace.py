"""The reference workspace `workflows/examples/` of MetaAgentic: its `workspace.json` reads as a workspace."""
import json
import unittest
from pathlib import Path

FOLDER = Path(__file__).resolve().parent


class WorkspaceFileTest(unittest.TestCase):
    def test_workspace_file_names_the_folder(self):
        workspace = json.loads((FOLDER / "workspace.json").read_text(encoding="utf-8"))
        self.assertEqual(workspace["id"], FOLDER.name)
        self.assertTrue(workspace["name"])


if __name__ == "__main__":
    unittest.main()
