"""Workflow -> SCXML (the text form of the graph, shown by the designer)."""
from __future__ import annotations

from xml.etree import ElementTree

from ..workflow import Workflow

SCXML_NAMESPACE = "http://www.w3.org/2005/07/scxml"
META_NAMESPACE = "https://metaagentic/ns"


def _scxml_tag(name: str) -> str:
    """The name of an SCXML element, as ElementTree writes names with a namespace."""
    return f"{{{SCXML_NAMESPACE}}}{name}"


def _add_steps(parent: ElementTree.Element, workflow: Workflow) -> None:
    """Adds one element per step of `workflow` inside `parent`."""
    for step in workflow.steps.values():
        tag_name = "final" if step.kind == "final" else "state"
        attributes = {"id": step.id, f"{{{META_NAMESPACE}}}kind": step.kind}
        step_element = ElementTree.SubElement(parent, _scxml_tag(tag_name), attributes)
        inner_workflow = getattr(step, "workflow", None)
        if isinstance(inner_workflow, Workflow):
            step_element.set("initial", inner_workflow.initial)
            _add_steps(step_element, inner_workflow)
        for label, target_step_id in workflow.wiring.get(step.id, {}).items():
            transition_attributes = {"event": label, "target": target_step_id}
            if label in step.conditions:
                transition_attributes["cond"] = step.conditions[label]
            ElementTree.SubElement(step_element, _scxml_tag("transition"),
                                   transition_attributes)


def to_scxml(workflow: Workflow) -> str:
    """The SCXML text of `workflow`:
    - a step is a `<state>` (a final step a `<final>`), its kind in the `meta:kind`
      attribute;
    - a transition label is a `<transition event=...>`, with `cond` when the label has a
      condition;
    - a box (or a parallel_for_each with an inline sub-workflow) is a state that contains
      the states of its inner steps."""
    ElementTree.register_namespace("", SCXML_NAMESPACE)
    ElementTree.register_namespace("meta", META_NAMESPACE)
    root_attributes = {"version": "1.0", "initial": workflow.initial,
                       "name": workflow.name or "workflow"}
    root = ElementTree.Element(_scxml_tag("scxml"), root_attributes)
    _add_steps(root, workflow)
    ElementTree.indent(root)
    return ElementTree.tostring(root, encoding="unicode")
