"""Workflow -> SCXML (the textual form of the graph shown by the UI)."""
from __future__ import annotations

from xml.etree import ElementTree as ET

from ..workflow import Workflow

NS = "http://www.w3.org/2005/07/scxml"
META_NS = "https://metaagentic/ns"


def _fill(parent: ET.Element, workflow: Workflow) -> None:
    for step in workflow.steps.values():
        tag = "final" if step.kind == "final" else "state"
        node = ET.SubElement(parent, f"{{{NS}}}{tag}",
                             {"id": step.id, f"{{{META_NS}}}kind": step.kind})
        if isinstance(getattr(step, "workflow", None), Workflow):
            # a box (or an inline parallel_for_each) is a compound state holding its steps
            node.set("initial", step.workflow.initial)
            _fill(node, step.workflow)
        for label, target in workflow.wiring.get(step.id, {}).items():
            attrs = {"event": label, "target": target}
            if label in step.conditions:
                attrs["cond"] = step.conditions[label]
            ET.SubElement(node, f"{{{NS}}}transition", attrs)


def to_scxml(workflow: Workflow) -> str:
    """Steps become <state> (final steps <final>), labels become <transition event=...>
    (with `cond` when the label has a condition).
    Boxes and inline parallel_for_each steps are compound states containing their inner steps. The step kind is kept in the
    `meta:kind` attribute."""
    ET.register_namespace("", NS)
    ET.register_namespace("meta", META_NS)
    root = ET.Element(f"{{{NS}}}scxml", {
        "version": "1.0", "initial": workflow.initial, "name": workflow.name or "workflow"})
    _fill(root, workflow)
    ET.indent(root)
    return ET.tostring(root, encoding="unicode")
