"""The references a step can use in its prompt or its conditions, for the autocompletion
of the designer.

For each step, the list holds `previous`, `input`, then the steps that can run before it
(the steps from which it can be reached through transitions, nearest first). Each of those
steps gives `{{id}}`, one `{{id.field}}` per field it is known to output, and
`{{history.id}}`.

The fields of a step come from its `json_schema` when it has one (see `fields`), else it is
`output`.

In a condition, the id of the step itself is its current output, so it is always offered
there. In a prompt it is only offered when the step is in a loop.

This module works on the workflow JSON (`Workflow.to_dict`). Boxes have their own scope: a
step inside a box only sees the steps of that box, and its `input` is the input of the box.
The inline sub-workflow of a `parallel_for_each` step is scoped the same way, and its
`input` is the element of the list.
"""
from __future__ import annotations

from collections import deque

from ..steps.base import OUTPUT_KEY, TRANSITION_KEY
from ..steps.foreach import RESULTS_KEY
from ..steps.template import HISTORY_REF, INPUT_REF, PREVIOUS_REF

SCHEMA_COMPOSITIONS = ("allOf", "oneOf", "anyOf")

# The texts under "info" are shown by the designer, written in French: it translates them
# (`referenceInfo` in `static/i18n.js`), so a change here must be made there too.
PREVIOUS_ENTRY = {"ref": PREVIOUS_REF, "info": "sortie de l'étape précédente"}
WORKFLOW_INPUT_ENTRY = {"ref": INPUT_REF, "info": "entrée du workflow (ou de la box)"}
# The `input` of each run of the sub-workflow of a parallel_for_each.
FOR_EACH_INPUT = [{"ref": INPUT_REF, "info": "élément de la liste traité par ce passage"}]


def fields(step: dict) -> list[str]:
    """The keys a step is known to put in its output:
    - nothing for an initial or final step;
    - the properties of its `json_schema` when it has one (also those of its
      `allOf`/`oneOf`/`anyOf` branches), except the reserved `transition`;
    - `results` for a parallel_for_each;
    - else `output`."""
    kind = step.get("kind")
    if kind in ("initial", "final"):
        return []
    schema = step.get("json_schema")
    if isinstance(schema, dict):
        property_names = [name for name in _schema_property_names(schema)
                          if name != TRANSITION_KEY]
        schema_declares_properties = isinstance(schema.get("properties"), dict)
        if property_names or schema_declares_properties:
            return _without_duplicates(property_names)
    if kind == "parallel_for_each":
        return [RESULTS_KEY]
    return [OUTPUT_KEY]


def _without_duplicates(names: list[str]) -> list[str]:
    return list(dict.fromkeys(names))


def _schema_property_names(schema) -> list[str]:
    """The property names of an object schema, including those of the branches of its
    `allOf`/`oneOf`/`anyOf`."""
    if not isinstance(schema, dict):
        return []
    property_names = []
    properties = schema.get("properties")
    if isinstance(properties, dict):
        property_names.extend(properties)
    for composition in SCHEMA_COMPOSITIONS:
        branches = schema.get(composition)
        if isinstance(branches, list):
            for branch in branches:
                property_names.extend(_schema_property_names(branch))
    return property_names


def _steps_that_can_run_before(workflow: dict, step_id: str) -> list[str]:
    """The ids of the steps from which `step_id` can be reached, nearest first (`step_id`
    itself is one of them when it is in a loop)."""
    sources_by_target: dict[str, list[str]] = {}
    for source_step_id, targets_by_label in (workflow.get("transitions") or {}).items():
        for target_step_id in targets_by_label.values():
            sources_by_target.setdefault(target_step_id, []).append(source_step_id)
    found_step_ids: list[str] = []
    step_ids_to_visit = deque(sources_by_target.get(step_id, []))
    while step_ids_to_visit:
        visited_step_id = step_ids_to_visit.popleft()
        if visited_step_id in found_step_ids:
            continue
        found_step_ids.append(visited_step_id)
        step_ids_to_visit.extend(sources_by_target.get(visited_step_id, []))
    return found_step_ids


def _entries_of_step(step: dict) -> list[dict]:
    """The references to one step: itself, each of its fields, its history."""
    step_id = step["id"]
    kind = step.get("kind", "")
    if kind == "initial":
        return []
    entries = [{"ref": step_id, "info": kind}]
    for field in fields(step):
        entries.append({"ref": f"{step_id}.{field}", "info": kind})
    entries.append({"ref": f"{HISTORY_REF}.{step_id}",
                    "info": f"liste des sorties de {step_id}"})
    return entries


def step_references(wf: dict, step_id: str, inputs: list[dict] | None = None
                    ) -> dict[str, list[dict]]:
    """The references the step `step_id` of the workflow JSON `wf` can use:
    `{"prompt": [...], "condition": [...]}`, each a list of `{"ref", "info"}`.

    `inputs`: the entries describing `input` (by default the input of the workflow or of
    the box)."""
    steps_by_id = {step["id"]: step for step in wf.get("steps", [])}
    entries_always_offered = [PREVIOUS_ENTRY] + (inputs or [WORKFLOW_INPUT_ENTRY])
    step_ids_before = _steps_that_can_run_before(wf, step_id)

    prompt_entries = list(entries_always_offered)
    for step_id_before in step_ids_before:
        if step_id_before in steps_by_id:
            prompt_entries.extend(_entries_of_step(steps_by_id[step_id_before]))

    step_is_in_a_loop = step_id in step_ids_before
    if step_is_in_a_loop or step_id not in steps_by_id:
        condition_entries = list(prompt_entries)
    else:
        entries_of_the_step_itself = _entries_of_step(steps_by_id[step_id])
        entries_of_steps_before = prompt_entries[len(entries_always_offered):]
        condition_entries = (entries_always_offered + entries_of_the_step_itself
                             + entries_of_steps_before)
    return {"prompt": prompt_entries, "condition": condition_entries}


def all_references(wf: dict, prefix: str = "", inputs: list[dict] | None = None
                   ) -> dict[str, dict]:
    """The references of every step of the workflow JSON `wf`, by step id prefixed like the
    positions of the designer (`box/inner_step`). The inline sub-workflow of a
    parallel_for_each step is scoped like a box, and its `input` is the element."""
    references_by_step: dict[str, dict] = {}
    for step in wf.get("steps", []):
        prefixed_step_id = prefix + step["id"]
        references_by_step[prefixed_step_id] = step_references(wf, step["id"], inputs)
        inner_workflow = step.get("workflow")
        if isinstance(inner_workflow, dict):
            inner_inputs = FOR_EACH_INPUT if step.get("kind") == "parallel_for_each" else None
            references_by_step.update(
                all_references(inner_workflow, prefixed_step_id + "/", inner_inputs))
    return references_by_step
