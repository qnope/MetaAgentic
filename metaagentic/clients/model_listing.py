"""Reads the list of models a harness prints."""
from __future__ import annotations

import re

# Colour codes a terminal program adds to its output.
_TERMINAL_COLOUR_CODE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_MODEL_NAME = re.compile(r"^[a-z0-9][\w.:/\[\]-]*$")
_LIST_BULLETS = "-*• "


def parse_model_list(text: str) -> list[str]:
    """The model names of a listing: the first word of each line that looks like one."""
    model_names = []
    text_without_colours = _TERMINAL_COLOUR_CODE.sub("", text)
    for line in text_without_colours.splitlines():
        line_without_bullet = line.strip().lstrip(_LIST_BULLETS)
        first_word = line_without_bullet.split(" ", 1)[0].rstrip(":,")
        if _MODEL_NAME.match(first_word) and first_word not in model_names:
            model_names.append(first_word)
    return model_names
