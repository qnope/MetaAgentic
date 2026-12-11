"""The built-in condition functions of a workflow, computed from the run data. Standard library only.

This file is loaded by conditions.py under the module name `workflow_builtins` (the name `builtins` is the module
of the Python built-ins): import its names from conditions.py.

The built-ins:
- `ready(item)`: True when every id in the `depends` of the current item has the status `done` (an item with no
  `depends` is ready).
- `output("state.name")`: the last value written for the output `name` of the state `state` in the run, `None` when
  it was never written.
- `items(input, status)`: the number of items of the input `input` of the current "for each" with the status
  `todo`, `running`, `done` or `failed`.

API:
- `NAMES`: the names of the built-ins; `STATUSES`: the statuses of an item.
- `ITEM`: the value of the name `item` in the arguments of a condition, replaced by the current item at the call.
- `RunData(outputs=None, statuses=None, item=None)`: the run data the built-ins read, given by the caller.
  `outputs` = `{"state.name": last value written}` for the outputs of the run;
  `statuses` = `{input name: {item id: status}}` for the items of the current "for each";
  `item` = the current item (a dict with `id` and maybe `depends`), or `None` outside a "for each".
- `RunData.call(function, args)`: the value of the built-in `function` called with `args`, `ITEM` replaced by the
  current item. Raises `BuiltinError` on an unknown status or input, wrong arguments, or no current item.
"""

NAMES = ("ready", "output", "items")
STATUSES = ("todo", "running", "done", "failed")


class BuiltinError(ValueError):
    """A built-in called with wrong arguments, or on run data that lacks what it reads."""


class _Item:
    """The name `item` in a condition: the current item of the "for each"."""

    def __repr__(self):
        return "item"


ITEM = _Item()


class RunData:
    def __init__(self, outputs=None, statuses=None, item=None):
        self.outputs = outputs or {}
        self.statuses = statuses or {}
        self.item = item

    def call(self, function, args):
        if function not in NAMES:
            raise BuiltinError(f'"{function}" is not a built-in: the built-ins are {", ".join(NAMES)}')
        args = [self.current_item() if arg is ITEM else arg for arg in args]
        return getattr(self, function)(*_arguments(function, args))

    def current_item(self):
        if self.item is None:
            raise BuiltinError('"item" is used outside a "for each": there is no current item')
        return self.item

    def ready(self, item):
        if not isinstance(item, dict):
            raise BuiltinError(f"ready(item) needs an item, not {item!r}")
        return all(self._status(dependency) == "done" for dependency in item.get("depends") or [])

    def output(self, name):
        return self.outputs.get(name)

    def items(self, input_name, status):
        if status not in STATUSES:
            raise BuiltinError(f'"{status}" is not a status of an item: the statuses are {", ".join(STATUSES)}')
        if input_name not in self.statuses:
            raise BuiltinError(f'"{input_name}" is not an input of the current "for each"')
        return sum(1 for value in self.statuses[input_name].values() if value == status)

    def _status(self, item_id):
        for statuses in self.statuses.values():
            if item_id in statuses:
                return statuses[item_id]
        return None


SIGNATURES = {"ready": (object,), "output": (str,), "items": (str, str)}
USAGES = {"ready": "ready(item)", "output": 'output("state.name")', "items": 'items("input", "status")'}


def _arguments(function, args):
    types = SIGNATURES[function]
    if len(args) != len(types) or not all(isinstance(arg, kind) for arg, kind in zip(args, types)):
        raise BuiltinError(f"{function} is called as {USAGES[function]}, not with {args!r}")
    return args
