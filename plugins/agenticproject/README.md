# metaagentic-agenticproject

MetaAgentic plugin for [AgenticProject](https://github.com/qnope/AgenticProject): a `project`
step that reads and changes an AgenticProject project (a Markdown spec and dependency-ordered
tasks, stored under `AGENTIC_PROJECTS_PATH`, default `~/AgenticProjects`).

```bash
pip install -e plugins/agenticproject      # next to MetaAgentic; pulls agentic-project from GitHub
```

Once installed, MetaAgentic finds it through its `metaagentic.plugins` entry point: the
executor, the designer (palette, step settings, autocompletion) and its chat all know the
`project` kind.

## The `project` step

| Field | Meaning |
|-------|---------|
| `project` | Project name, a template (`"demo"`, `"{{input.project}}"`); created if missing |
| `action` | `create_spec`, `approve_spec`, `create_tasks`, `next_task`, `set_state`, `mark_done`, `status` (default) |
| `content` | `create_spec`: the spec, a template (default `{{previous}}`) |
| `tasks` | `create_tasks`: expression giving a list of `{"content", "name"?, "depends_on"?}` or strings (default `previous.tasks`); `depends_on` holds project task indexes |
| `task` | `set_state`/`mark_done`: expression giving a task index or a task (default `previous`) |
| `state` | `set_state`: the new state (anything but `Done`) |

Outputs: a task is `{"index", "name", "state", "depends_on", "content"}`. `next_task` outputs the
first available task plus `available` and `remaining`, and emits the label `task` or `done`
when the step declares it. `status` outputs `spec_state`, `specification`, `tasks`,
`available` (indexes), `remaining` and `done`.

## Example

`examples/build_project.json`: if the project's spec is not approved yet, an agent writes it,
you review it (answer `ok` or your remarks), it is saved and approved, an agent splits it into
tasks; then, until none is left, the next available task is implemented by an agent
(`auto-edit`) and marked Done. Run again, it resumes where it stopped.

```bash
python execute_workflow.py plugins/agenticproject/examples/build_project.json \
  --input '{"project": "todo", "request": "a CLI todo app in Python"}' -C path/to/repo
```

Tests: `python -m unittest discover -s plugins/agenticproject/tests -t plugins/agenticproject`.
