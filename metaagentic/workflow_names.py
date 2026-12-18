"""Names of the workflows of a directory, as the designer and the ai_tools MCP server use
them: `<name>` for the file `<directory>/<name>.json`, `<folder>/<name>` for the file
`<directory>/<folder>/<name>.json` (one level of folders, shown as a tree by the designer)."""
from __future__ import annotations

import re

FOLDER_SEPARATOR = "/"
# A folder or file name: no leading dot (hidden files, `..`), no separator.
VALID_NAME_PART = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")
# A workflow name holds the file name, and at most one folder before it.
MAX_NAME_PARTS = 2


def is_valid_workflow_name(name: str) -> bool:
    parts = name.split(FOLDER_SEPARATOR)
    if len(parts) > MAX_NAME_PARTS:
        return False
    return all(VALID_NAME_PART.match(part) for part in parts)
