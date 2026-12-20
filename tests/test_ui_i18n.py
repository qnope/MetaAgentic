"""Every French text of the designer has its English translation (`static/i18n.js`)."""

import re
import unittest
from pathlib import Path

from metaagentic.ui import references

STATIC = Path(references.__file__).parent / "static"

# A key of the ENGLISH dictionary: a quoted string at the start of a line, followed by `:`.
TRANSLATION_KEY = re.compile(r'^\s*"((?:[^"\\]|\\.)*)":', re.MULTILINE)
# A call `t("...")`, or `t(condition ? "..." : "...")` for a plural.
TRANSLATED_TEXT = re.compile(r'\bt\((?:[^"()]*\?\s*)?"((?:[^"\\]|\\.)*)"(?:\s*:\s*"((?:[^"\\]|\\.)*)")?')
REFERENCE_INFOS = [references.PREVIOUS_ENTRY["info"], references.WORKFLOW_INPUT_ENTRY["info"],
                   references.FOR_EACH_INPUT[0]["info"], "liste des sorties de {step}"]


def english_keys() -> set[str]:
    source = (STATIC / "i18n.js").read_text(encoding="utf-8")
    dictionary = source[source.index("export const ENGLISH"):]
    return {key.replace("\\'", "'") for key in TRANSLATION_KEY.findall(dictionary)}


# Files of the front end whose texts go through `t(...)`.
TRANSLATED_FILES = ["app.js", "launch.js", "folders.js"]


def translated_texts() -> set[str]:
    texts = set()
    for file_name in TRANSLATED_FILES:
        source = (STATIC / file_name).read_text(encoding="utf-8")
        for first, second in TRANSLATED_TEXT.findall(source):
            texts.update(text for text in (first, second) if text)
    return texts


class TranslationTest(unittest.TestCase):
    def test_app_texts_are_translated(self):
        texts = translated_texts()
        self.assertGreater(len(texts), 50)
        self.assertEqual(sorted(texts - english_keys()), [])

    def test_reference_infos_are_translated(self):
        self.assertEqual(sorted(set(REFERENCE_INFOS) - english_keys()), [])

    def test_history_info_matches_the_server(self):
        entries = references._entries_of_step({"kind": "script", "id": "answer"})
        infos = [entry["info"] for entry in entries]
        self.assertIn("liste des sorties de answer", infos)


if __name__ == "__main__":
    unittest.main()
