"""The `project` step: reads and changes an AgenticProject project (spec and tasks)."""
from __future__ import annotations

import agentic_project as ap

from metaagentic.steps import OUTPUT_KEY, TRANSITION_KEY, Data, Step, StepError, register_step
from metaagentic.steps import condition, template

CREATE_SPEC = "create_spec"
APPROVE_SPEC = "approve_spec"
CREATE_TASKS = "create_tasks"
NEXT_TASK = "next_task"
SET_STATE = "set_state"
MARK_DONE = "mark_done"
STATUS = "status"
ACTIONS = (CREATE_SPEC, APPROVE_SPEC, CREATE_TASKS, NEXT_TASK, SET_STATE, MARK_DONE, STATUS)

#: Labels `next_task` emits when the step declares them: a task is available / none is left.
TASK_LABEL = "task"
DONE_LABEL = "done"

TASK_FIELDS = ["index", "name", "state", "depends_on", "content"]
SPEC_FIELDS = ["project", "spec_state", "specification", OUTPUT_KEY]
OUTPUT_FIELDS = {
    CREATE_SPEC: SPEC_FIELDS,
    APPROVE_SPEC: SPEC_FIELDS,
    CREATE_TASKS: ["project", "tasks", OUTPUT_KEY],
    NEXT_TASK: ["project", "available", "remaining", *TASK_FIELDS, OUTPUT_KEY],
    SET_STATE: ["project", *TASK_FIELDS, OUTPUT_KEY],
    MARK_DONE: ["project", *TASK_FIELDS, OUTPUT_KEY],
    STATUS: ["project", "spec_state", "specification", "tasks", "available", "remaining",
             "done", OUTPUT_KEY],
}


@register_step
class ProjectStep(Step):
    """Runs one `action` on the AgenticProject project named `project` (created if missing,
    stored under `AGENTIC_PROJECTS_PATH`, default `~/AgenticProjects`).

    - `project`: the project name, a template (`"demo"`, `"{{input.project}}"`).
    - `action`:
      - `create_spec`: writes `content` (a template, default `{{previous}}`) as `spec.md`;
      - `approve_spec`: sets the spec state to Approved;
      - `create_tasks`: creates the tasks given by `tasks`, an expression like a condition
        (default `previous.tasks`) giving a list of `{"content", "name"?, "depends_on"?}`
        (or of strings); `depends_on` holds indexes of the project's tasks, so in a fresh
        project the positions in that list;
      - `next_task`: the first available task (not Done, dependencies Done); emits `task` or
        `done` when the step declares those labels, and outputs `available`/`remaining`;
      - `set_state`: sets the task given by `task` to `state` (any state but Done);
      - `mark_done`: marks the task given by `task` as Done;
      - `status`: the spec, every task, the available ones, `done` when all tasks are Done.
    - `task`: an expression giving the task index, or a task (a dict with `index`);
      default `previous`, the task the previous step passed on.

    A task is output as `{"index", "name", "state", "depends_on", "content"}`."""
    kind = "project"

    ui_fields = [["project"], ["action"], ["content", "text"], ["tasks"], ["task"], ["state"]]
    ui_defaults = {"project": "{{input.project}}", "action": STATUS}
    ai_description = (
        'AgenticProject (a spec + dependency-ordered tasks on disk). Fields: project (name, '
        'template like "{{input.project}}"), action: create_spec (content: template, default '
        '"{{previous}}"), approve_spec, create_tasks (tasks: expression giving a list of '
        '{"content", "name", "depends_on": [task indexes]}, default "previous.tasks"), '
        'next_task (emits label "task" or "done" when declared; outputs available, remaining, '
        'index, name, state, depends_on, content), set_state (task: expression giving the '
        'index or a task, default "previous"; state), mark_done (task), status (spec_state, '
        'specification, tasks, available, remaining, done).')

    def __init__(self, id: str, project: str, action: str = STATUS, content: str = "",
                 tasks: str = "", task: str = "", state: str = ""):
        super().__init__(id)
        if action not in ACTIONS:
            raise StepError(f"project step {id!r}: unknown action {action!r} "
                            f"(known: {', '.join(ACTIONS)})")
        if not isinstance(project, str) or not project.strip():
            raise StepError(f"project step {id!r}: `project` must be a non-empty name")
        for expression in (tasks, task):
            if expression:
                condition.parse(expression)
        if action == SET_STATE and not state:
            raise StepError(f"project step {id!r}: `set_state` needs a `state`")
        self.project, self.action = project, action
        self.content, self.tasks, self.task, self.state = content, tasks, task, state

    # -- JSON ------------------------------------------------------------------------------
    def options(self) -> dict:
        out = {"project": self.project, "action": self.action}
        for key in ("content", "tasks", "task", "state"):
            if getattr(self, key):
                out[key] = getattr(self, key)
        return out

    @classmethod
    def output_fields(cls, data: dict) -> list[str] | None:
        return list(OUTPUT_FIELDS.get(data.get("action", STATUS), [OUTPUT_KEY]))

    def references(self) -> set[str]:
        refs = template.references(self.project) | template.references(self.content)
        for expression in (self.tasks, self.task):
            if expression:
                refs |= condition.references(expression)
        return refs

    def rename_reference(self, old: str, new: str) -> None:
        self.project = template.rename(self.project, old, new)
        self.content = template.rename(self.content, old, new)
        if self.tasks:
            self.tasks = condition.rename(self.tasks, old, new)
        if self.task:
            self.task = condition.rename(self.task, old, new)

    # -- run -------------------------------------------------------------------------------
    def run(self, input: Data, context: dict | None = None) -> Data:
        context = context or template.default_context(input)
        try:
            name, _ = template.render(self.project, context)
            project = ap.create_or_get_project(name.strip())
            out = getattr(self, "_" + self.action)(project, context)
        except (StepError, ap.InvalidProjectError, ap.CyclicDependencyError,
                ap.SpecAlreadyExistsError, ap.TaskDoneError, ValueError, TypeError,
                OSError) as e:
            raise StepError(f"project step {self.id!r} ({self.action}): {e}") from e
        return {"project": project.name, **out}

    def _create_spec(self, project: ap.Project, context: dict) -> Data:
        content, _ = template.render(self.content or "{{previous}}", context)
        project.create_specification(content)
        return _spec(project)

    def _approve_spec(self, project: ap.Project, context: dict) -> Data:
        project.approve_specification()
        return _spec(project)

    def _create_tasks(self, project: ap.Project, context: dict) -> Data:
        items = condition.value(self.tasks or "previous.tasks", context)
        if isinstance(items, (str, dict)):
            items = [items]
        if not isinstance(items, list):
            raise StepError(f"`tasks` must give a list, got {type(items).__name__}")
        created = []
        for item in items:
            if isinstance(item, str):
                item = {"content": item}
            if not isinstance(item, dict) or not isinstance(item.get("content"), str):
                raise StepError(f"a task must be a string or a dict with `content`: {item!r}")
            created.append(project.create_task(item["content"], item.get("depends_on") or [],
                                               name=item.get("name") or None))
        tasks = [_task(t) for t in created]
        lines = [f"{t['index']}. {t['name']}" for t in tasks]
        return {"tasks": tasks, OUTPUT_KEY: "\n".join(lines)}

    def _next_task(self, project: ap.Project, context: dict) -> Data:
        available = project.available_tasks
        remaining = sum(not t.is_done for t in project.tasks)
        if not available:
            out = {"available": False, "remaining": remaining, OUTPUT_KEY: ""}
            label = DONE_LABEL
        else:
            task = _task(available[0])
            out = {"available": True, "remaining": remaining, **task, OUTPUT_KEY: task["content"]}
            label = TASK_LABEL
        if label in self.transitions:
            out[TRANSITION_KEY] = label
        return out

    def _set_state(self, project: ap.Project, context: dict) -> Data:
        task = self._target(project, context)
        task.change_state(self.state)
        return _task_out(task)

    def _mark_done(self, project: ap.Project, context: dict) -> Data:
        task = self._target(project, context)
        task.mark_as_done()
        return _task_out(task)

    def _status(self, project: ap.Project, context: dict) -> Data:
        tasks = [_task(t) for t in project.tasks]
        available = [t.index for t in project.available_tasks]
        remaining = sum(t["state"] != ap.DONE for t in tasks)
        lines = [f"Spec: {project.spec_state}"] + [
            f"{t['index']}. [{t['state']}] {t['name']}"
            + (f" (after {', '.join(map(str, t['depends_on']))})" if t["depends_on"] else "")
            for t in tasks]
        return {**_spec(project), "tasks": tasks, "available": available,
                "remaining": remaining, "done": remaining == 0, OUTPUT_KEY: "\n".join(lines)}

    def _target(self, project: ap.Project, context: dict) -> ap.Task:
        value = condition.value(self.task or "previous", context)
        if isinstance(value, dict):
            value = value.get("index")
        if isinstance(value, bool) or not isinstance(value, int):
            raise StepError(f"`task` must give a task index or a task with `index`, got {value!r}")
        tasks = project.tasks
        if not 0 <= value < len(tasks):
            raise StepError(f"no task {value} (the project has {len(tasks)})")
        return tasks[value]


def _spec(project: ap.Project) -> Data:
    spec = project.specification
    return {"spec_state": project.spec_state, "specification": spec, OUTPUT_KEY: spec or ""}


def _task(task: ap.Task) -> Data:
    return {"index": task.index, "name": task.name, "state": task.state,
            "depends_on": task.depends_on, "content": task.content}


def _task_out(task: ap.Task) -> Data:
    data = _task(task)
    return {**data, OUTPUT_KEY: f"{data['index']}. [{data['state']}] {data['name']}"}
