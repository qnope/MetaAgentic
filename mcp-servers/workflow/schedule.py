"""The scheduler of the items of a "for each" over an input. Standard library only, pure and deterministic.

Each item has an `id`, the ids it `depends` on and a `status`: `todo`, `running`, `done` or `failed`. An item is
ready when it is `todo` and every item it depends on is `done`. Ready items open (become `running`) in list order,
at most `max_parallel` running at a time (`None`: no limit). An item behind a `failed` item never opens. The
schedule is a JSON-serializable dict `{"max_parallel": n, "items": [{"id", "depends", "status"}, ...]}`, so it can
live in a run file; it depends only on the items, the limit and the order of the ends.

API:
- `limit(mode, max_parallel)`: the limit of a workflow mode; `sequential` is 1, another mode keeps `max_parallel`.
- `new_schedule(items, max_parallel=None)`: a schedule of items `{id, depends}`, all `todo`; nothing opens yet.
- `open_ready(schedule)`: `(schedule, opened ids)`: the ready items opened in list order, within the limit.
- `end_item(schedule, item_id, result)`: `(schedule, opened ids)`: the running item ends `done` (result `done`) or
  `failed` (result `failed` or `cancelled`), then the ready items open as in `open_ready`.
- `is_finished(schedule)`: true when no item is running and no item can open.
No function changes the schedule it is given: each returns a new one. Each raises `ScheduleError` on a wrong call.
"""
import copy
from typing import Any, Optional

TODO, RUNNING, DONE, FAILED = "todo", "running", "done", "failed"
STATUS_OF_RESULT = {"done": DONE, "failed": FAILED, "cancelled": FAILED}


class ScheduleError(ValueError):
    """A wrong call of the scheduler."""


def limit(mode: Optional[str], max_parallel: Optional[int]) -> Optional[int]:
    return 1 if mode == "sequential" else max_parallel


def new_schedule(items: list, max_parallel: Optional[int] = None) -> dict:
    if max_parallel is not None and max_parallel < 1:
        raise ScheduleError(f"max_parallel must be 1 or more, or None: {max_parallel}")
    return {
        "max_parallel": max_parallel,
        "items": [{"id": item["id"], "depends": list(item.get("depends") or []), "status": TODO} for item in items],
    }


def _ready(schedule: dict) -> list:
    done = {item["id"] for item in schedule["items"] if item["status"] == DONE}
    return [item for item in schedule["items"] if item["status"] == TODO and set(item["depends"]) <= done]


def _running_count(schedule: dict) -> int:
    return sum(item["status"] == RUNNING for item in schedule["items"])


def open_ready(schedule: dict) -> tuple:
    schedule = copy.deepcopy(schedule)
    max_parallel = schedule["max_parallel"]
    free = len(schedule["items"]) if max_parallel is None else max_parallel - _running_count(schedule)
    opened = _ready(schedule)[:max(free, 0)]
    for item in opened:
        item["status"] = RUNNING
    return schedule, [item["id"] for item in opened]


def end_item(schedule: dict, item_id: Any, result: str) -> tuple:
    if result not in STATUS_OF_RESULT:
        raise ScheduleError(f"unknown result {result!r}: expected one of {sorted(STATUS_OF_RESULT)}")
    schedule = copy.deepcopy(schedule)
    item = next((item for item in schedule["items"] if item["id"] == item_id), None)
    if item is None or item["status"] != RUNNING:
        raise ScheduleError(f"item {item_id!r} is not running")
    item["status"] = STATUS_OF_RESULT[result]
    return open_ready(schedule)


def is_finished(schedule: dict) -> bool:
    return _running_count(schedule) == 0 and not _ready(schedule)
