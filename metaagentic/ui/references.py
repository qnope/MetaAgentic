"""References a step can use in its prompt or conditions, for the designer's autocompletion.

For each step: `previous`, `input`, then the steps that can run before it (those from which it
is reachable through transitions, nearest first), each as `{{id}}`, one `{{id.field}}` per field
it is known to output and `{{history.id}}`. A step's fields come from its `json_schema` when it
has one (top-level properties, also those of its `allOf`/`oneOf`/`anyOf` branches, the reserved
`transition` excepted), else `output` (plus
`prompt`/`answers` for a human step). In a condition, the step's own id is its current output,
so it is always offered there; in a prompt, only when the step is in a loop.

Works on the workflow JSON (`Workflow.to_dict`); boxes are scoped: a step inside a box only
sees the steps of that box (its `input` is the box input). The inline sub-workflow of a
`parallel_for_each` step is scoped the same way; its `input` is `{item, index}`.
"""
from __future__ import annotations

from collections import deque

from ..steps.base import OUTPUT_KEY, TRANSITION_KEY
from ..steps.foreach import RESULTS_KEY
from ..steps.human import ANSWERS_KEY, PROMPT_KEY
from ..steps.template import HISTORY_REF, INPUT_REF, PREVIOUS_REF


def fields(step: dict) -> list[str]:
    """Keys a step is known to put in its output."""
    kind = step.get("kind")
    if kind in ("initial", "final"):
        return []
    schema = step.get("json_schema")
    if isinstance(schema, dict):
        keys = [k for k in _schema_properties(schema) if k != TRANSITION_KEY]
        if keys or isinstance(schema.get("properties"), dict):
            return list(dict.fromkeys(keys))
    if kind == "parallel_for_each":
        return [RESULTS_KEY]
    if kind == "human":
        return [OUTPUT_KEY, PROMPT_KEY] + ([ANSWERS_KEY] if step.get("questions") else [])
    return [OUTPUT_KEY]


def _schema_properties(schema) -> list[str]:
    """Property names of an object schema, including those of its allOf/oneOf/anyOf branches."""
    if not isinstance(schema, dict):
        return []
    props = schema.get("properties")
    keys = list(props) if isinstance(props, dict) else []
    for group in ("allOf", "oneOf", "anyOf"):
        branches = schema.get(group)
        for branch in branches if isinstance(branches, list) else []:
            keys += _schema_properties(branch)
    return keys


def _predecessors(wf: dict, target: str) -> list[str]:
    """Step ids from which `target` is reachable, nearest first (`target` itself if in a loop)."""
    incoming: dict[str, list[str]] = {}
    for src, labels in (wf.get("transitions") or {}).items():
        for dst in labels.values():
            incoming.setdefault(dst, []).append(src)
    seen: list[str] = []
    queue = deque(incoming.get(target, []))
    while queue:
        sid = queue.popleft()
        if sid in seen:
            continue
        seen.append(sid)
        queue.extend(incoming.get(sid, []))
    return seen


def _entries(step: dict) -> list[dict]:
    sid, kind = step["id"], step.get("kind", "")
    if kind == "initial":
        return []
    out = [{"ref": sid, "info": kind}]
    out += [{"ref": f"{sid}.{f}", "info": kind} for f in fields(step)]
    out.append({"ref": f"{HISTORY_REF}.{sid}", "info": f"liste des sorties de {sid}"})
    return out


#: `input` of each run of a parallel_for_each sub-workflow.
FOR_EACH_INPUT = [{"ref": INPUT_REF, "info": "entrée de ce passage : {item, index}"},
                  {"ref": f"{INPUT_REF}.item", "info": "élément de la liste"},
                  {"ref": f"{INPUT_REF}.index", "info": "position de l'élément (0, 1, ...)"}]


def step_references(wf: dict, step_id: str, inputs: list[dict] | None = None
                    ) -> dict[str, list[dict]]:
    """`{"prompt": [...], "condition": [...]}`, each a list of `{"ref", "info"}`. `inputs`:
    the entries describing `input` (default: the workflow's or the box's input)."""
    by_id = {s["id"]: s for s in wf.get("steps", [])}
    base = [{"ref": PREVIOUS_REF, "info": "sortie de l'étape précédente"},
            *(inputs or [{"ref": INPUT_REF, "info": "entrée du workflow (ou de la box)"}])]
    before = _predecessors(wf, step_id)
    prompt = list(base)
    for sid in before:
        prompt += _entries(by_id[sid]) if sid in by_id else []
    condition = list(prompt)
    if step_id not in before and step_id in by_id:
        condition[len(base):len(base)] = _entries(by_id[step_id])
    return {"prompt": prompt, "condition": condition}


def all_references(wf: dict, prefix: str = "", inputs: list[dict] | None = None
                   ) -> dict[str, dict]:
    """References of every step, keyed like the UI positions (`box/inner_step`). The inline
    sub-workflow of a parallel_for_each step is scoped like a box, its `input` is the item."""
    out: dict[str, dict] = {}
    for step in wf.get("steps", []):
        key = prefix + step["id"]
        out[key] = step_references(wf, step["id"], inputs)
        if isinstance(step.get("workflow"), dict):
            inner = FOR_EACH_INPUT if step.get("kind") == "parallel_for_each" else None
            out.update(all_references(step["workflow"], key + "/", inner))
    return out
