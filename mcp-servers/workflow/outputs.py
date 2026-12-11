"""The outputs written in a run: value types, task lists and the paths of file outputs. Standard library only.

An output declaration is `{name, kind: "value"|"file", type: "text"|"json"|"list"}` for a value, or
`{name, kind: "file", path}` for a file. A value output is written with `run_output`; a file output is a file
that the step writes at its path. Every function is pure: it changes no argument and touches no file but to
test whether a file output exists.

API:
- `record(values, declared, name, value)`: a new dict of the values of a state, `values` with `name` set to
  `value`. Raises `OutputError` when `name` is not a value output of `declared` (the declarations of the state),
  or `value` is not of its type: `text` is a `str`, `json` any JSON value, `list` a list of items
  `{id, depends: [ids], ...}` with unique ids, known `depends` and no cycle. The error names the items.
- `check_items(items)`: raises `OutputError` when the items of a list output are not valid, as above.
- `expand_path(path, run, folder, item=None, home=None)`: the path of a file output, with `~` and `$HOME` as
  `home` (default: the home folder of the user), `{run}` as the name of the root run and `{item}` as the item id; a relative
  path is under `folder`, the working folder of the run (its worktree for a child run with one, else the
  project root).
- `missing(declared, values, run, folder, item=None, home=None)`: the names, in declaration order, of the
  outputs of `declared` that are missing: a value output not in `values`, a file output whose file does not
  exist, a `files` output with no file that matches its path (see `file_series.py`).
"""
import json
from pathlib import Path

from file_series import read_series

TYPES = ("text", "json", "list")


class OutputError(ValueError):
    """An output that is not declared, or a value that is not of its type."""


def record(values, declared, name, value):
    """`values` with `name` set to `value`, once the value is checked against its declaration."""
    declaration = next((output for output in declared if output.get("name") == name), None)
    if declaration is None:
        names = ", ".join(output.get("name", "?") for output in declared) or "none"
        raise OutputError(f"the state declares no output '{name}' (its outputs: {names})")
    if declaration.get("kind") != "value":
        raise OutputError(f"the output '{name}' is a file output: write its file at its path, not a value")
    _check_type(name, declaration.get("type"), value)
    return {**values, name: value}


def check_items(items):
    """Raises `OutputError` unless every item has a unique `id`, its `depends` are known ids and there is no cycle."""
    ids = []
    for index, item in enumerate(items):
        if not isinstance(item, dict) or not isinstance(item.get("id"), (str, int)):
            raise OutputError(f"the item {index + 1} has no 'id' (a text or a number): {_show(item)}")
        if not isinstance(item.get("depends", []), (list, type(None))):
            raise OutputError(f"the 'depends' of the item '{item['id']}' is not a list of ids")
        if item["id"] in ids:
            raise OutputError(f"the id '{item['id']}' is repeated in the list")
        ids.append(item["id"])
    depends = {item["id"]: list(item.get("depends") or []) for item in items}
    for item_id, needed in depends.items():
        unknown = [other for other in needed if other not in depends]
        if unknown:
            raise OutputError(f"the item '{item_id}' depends on unknown ids: {', '.join(map(str, unknown))}")
    cycle = _cycle(depends)
    if cycle:
        raise OutputError(f"the items have a cycle of dependencies: {' -> '.join(map(str, cycle))}")


def expand_path(path, run, folder, item=None, home=None):
    """The path of a file output, expanded for the run `run` and the item `item` and made absolute: `{run}` is the
    name of the root run, also in a child run `<root run>/<item id>`."""
    home = str(home if home is not None else Path.home())
    if path == "~" or path.startswith("~/"):
        path = home + path[1:]
    elif path == "$HOME" or path.startswith("$HOME/"):
        path = home + path[len("$HOME"):]
    path = path.replace("{run}", run.split("/")[0])
    if item is not None:
        path = path.replace("{item}", str(item))
    return str(Path(folder) / path)


def missing(declared, values, run, folder, item=None, home=None):
    """The names of the outputs of `declared` never written (a value) or that do not exist (a file)."""
    return [output["name"] for output in declared if not _present(output, values, run, folder, item, home)]


def _present(output, values, run, folder, item, home):
    if output.get("kind") == "files":
        return bool(read_series(output["path"], run, folder, home))
    if output.get("kind") == "file":
        return Path(expand_path(output["path"], run, folder, item, home)).exists()
    return output["name"] in values


def _show(value):
    """`value` as JSON, or its Python form when it is not JSON."""
    return json.dumps(value, default=repr)


def _check_type(name, kind, value):
    if kind == "text" and not isinstance(value, str):
        raise OutputError(f"the output '{name}' is of type text: {_show(value)} is not a text")
    if kind == "list":
        if not isinstance(value, list):
            raise OutputError(f"the output '{name}' is of type list: {_show(value)} is not a list")
        check_items(value)
    if kind == "json":
        try:
            json.dumps(value)
        except (TypeError, ValueError):
            raise OutputError(f"the output '{name}' is of type json: {value!r} is not a JSON value") from None
    if kind not in TYPES:
        raise OutputError(f"the output '{name}' has the type '{kind}', not one of {', '.join(TYPES)}")


def _cycle(depends):
    """The ids of one cycle of `depends`, first id repeated at the end, or None. Depth first, in list order."""
    done, path = set(), []

    def visit(item_id):
        if item_id in path:
            return path[path.index(item_id):] + [item_id]
        if item_id in done:
            return None
        path.append(item_id)
        for other in depends[item_id]:
            found = visit(other)
            if found:
                return found
        path.pop()
        done.add(item_id)
        return None

    for item_id in depends:
        found = visit(item_id)
        if found:
            return found
    return None
