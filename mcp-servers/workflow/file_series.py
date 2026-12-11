"""The series of numbered files of a `files` output. Standard library only.

A `files` output has a path with `{N}`, for example `tasks_{N}.md`: the step writes one file per item, with `{N}`
replaced by 0, 1, 2, ... The series is the files of the folder of the path whose name matches.

API:
- `read_series(path, run, folder, home=None)`: the items `{id: N, value: absolute path of the file}` of the files
  that match `path` (expanded as the path of a file output: `~`, `$HOME`, `{run}`, relative to `folder`), in
  numeric order of `N`; empty when the folder does not exist or holds no match. Only the name of the file holds
  `{N}`; the files of sub-folders are not in the series.
"""
import re
from pathlib import Path


def read_series(path, run, folder, home=None):
    """The items of the series of `path`, in numeric order."""
    from outputs import expand_path  # here, not at the top: outputs.py imports this module

    expanded = Path(expand_path(path, run, folder, home=home))
    pattern = re.compile("(\\d+)".join(re.escape(part) for part in expanded.name.split("{N}")), re.ASCII)
    if not expanded.parent.is_dir():
        return []
    items = []
    for file in expanded.parent.iterdir():
        match = pattern.fullmatch(file.name)
        if match and file.is_file():
            items.append({"id": int(match.group(1)), "value": str(file)})
    return sorted(items, key=lambda item: item["id"])
