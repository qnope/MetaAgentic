# MetaAgentic

MetaAgentic is both an **executor** and a **designer** for agentic workflows.

- **Executor:** workflows are defined in JSON files and run by `execute_workflow`, a Python script.
- **Designer:** a way to create, edit and visualize those workflows (steps and transitions) without hand-writing the JSON. The JSON format is the shared contract between designer and executor.

The core idea: successively call `claude -p` (or an equivalent harness), feeding each run the output of the previous one. Workflows can be recursive.

## Status

Early stage. Implemented so far: the `Client` interface with `ClaudeClient`, `CursorClient` and `GrokClient`, the client registry, `Agent`, and the steps (`Initial`, `Final`, `Agentic`, `Script`, `Human`) with their registry. `Workflow` (validation, execution) with transition labels declared by steps and wired by the workflow. Workflow save/load (`Workflow.save`/`load`, `Step.to_dict`) and `execute_workflow.py`. References to step outputs (`{{plan}}`, `steps/template.py`) and transition conditions (`steps/condition.py`). The designer web UI (`metaagentic/ui/`, first version), with autocompletion of references in prompts and conditions. `WorkflowStep` and `BoxStep` (`steps/box.py`). Step history (`{{history.answer}}`) and the question/answer example `examples/interview.json`. The ai_tools MCP server, used by the designer chat. AgenticProject, as a submodule usable from Python script steps, and the example `examples/build_project.json`. `ParallelForEachStep` (`steps/foreach.py`) and the example `examples/parallel_for_each.json`.

### Layout

- `metaagentic/clients/`: `Client` (base, retry/validation loop in `run`), `CliClient` (CLI harnesses), `ClaudeClient`, `CursorClient`, `GrokClient`, `registry.py` (plugin extension point).
- `metaagentic/agent.py`: `Agent` (name, system prompt, client, optional model, effort, json_schema).
- `metaagentic/schema.py`: `extract_json` and `validate` (built on `jsonschema`).
- `metaagentic/ai_tools/`: scripts to edit workflows (add/update/remove steps and transitions), the same operations as functions (`tools.py`, `WorkflowTools`) and an MCP server exposing them (`mcp_server.py`: `python -m metaagentic.ai_tools.mcp_server [--workflow FILE | --directory DIR] [--http PORT]`, stdio by default or streamable HTTP at `/mcp`, built on the `mcp` SDK, optional extra `[mcp]`; with `--workflow` every tool edits only that file, with `--directory` tools take a workflow name; `start_http` runs it in a background thread).
- `metaagentic/steps/`: `Step` (base, `run(input) -> output`, `from_dict`), `registry.py` (`register_step`/`create_step`, plugin extension point), one file per built-in kind (`initial.py`, `final.py`, `agentic.py`, `script.py`, `human.py`, `box.py`, `foreach.py`).
- `metaagentic/workflow.py`: `Workflow` (`from_dict`/`from_json`, validation, `run`).
- `metaagentic/ui/`: designer web UI. `server.py` (stdlib HTTP server + JSON API over a workflows directory; sidecar `.ui/<name>.json` holds node positions and chat), `chat.py` (AI chat: it runs an `Agent`, like an agentic step: `chat_agent` builds the client by name with `client_options`, here `mcp_servers`, and puts model/effort on the agent; the harness gets the ai_tools MCP server and edits the workflow through those tools, each edit validated and saved at once; the reply is plain text and the server reloads the file afterwards. The UI starts that server itself over HTTP on `--mcp-port`, default `--port + 1`, for its workflows directory, and gives its URL to the harness (`App.mcp_url`, also in `/api/meta`); without it the harness launches a stdio server bound to the file; needs the `[mcp]` extra), `scxml.py` (workflow -> SCXML), `references.py` (per step, the references its prompt/conditions can use: steps that can run before it, their fields from `json_schema` else `output`, plus `input`/`previous`/`history`; sent as `references` in the state and offered as autocompletion after `{{` in prompts and in conditions/`questions`), and each field using references shows how it is read: a "texte {{ }}" badge for a template (prompt, system_prompt), a "ƒx expression" badge and an orange border for an expression evaluated as a whole (conditions, `questions`), whose references take no braces (`REF_MODES` in `app.js`), `static/` (React via esm.sh import map + htm, no build step; `layout.js` = "arrange"; edges leave the bottom of a step and enter the top of a target lying below, else they use the left/right sides: a curve between steps side by side, a loop through a vertical lane for a target above (`edgePath` in `app.js`); an agentic step's `json_schema` is edited visually, one row per field with "+ Champ", type, required, description, nested objects/arrays, compositions as boxes of variants: a field's kind can be `allOf`/`oneOf`/`anyOf`/`not`, an object gets "+ allOf"... groups whose variants can also require fields of that object ("exige aussi"), a schema of unknown kind is edited as JSON, with a "JSON" toggle for the raw schema; an agentic node shows its client ("agentic · claude") and, under its id, its model and effort ("modèle par défaut" when neither is set, "défaut · high" for an effort alone; truncated, full values in the node's tooltip; `agentLine` in `app.js`, taller nodes: `AGENTIC_H` in `layout.js`); an agentic step's permission flags (`client_options.flags`) are checkboxes, one per flag of its client, showing the args it maps to (`/api/meta` gives each client's `flags`); `references.py` also reads the properties of `allOf`/`oneOf`/`anyOf` branches). Three panes: workflow list, chat, graph (+ step settings). The chat pane picks its harness: client, model (free text, suggestions from `/api/clients/<name>/models` and the client's `models`) and effort (disabled when the client has none, or for Cursor until a model is set); kept in the browser's localStorage, sent with each `POST .../chat` (`client`, `model`, `effort`), `/api/meta` lists them as `chat_clients`. Assistant replies are rendered as Markdown (`marked`, sanitized by `DOMPurify`, both via the import map; links open in a new tab). Under each reply the chat lists the tools the agent used (`tools` of the assistant message, from `on_tool_call`): name, "MCP <server>" or "intégré", arguments, errors; the UI console prints them too (`[chat <workflow>] tool: ...`), and the UI's MCP server prints each call it serves (`[mcp metaagentic] add_step(...) -> ok`, `build_server(log=...)`). The "Vider" button in the chat header empties the conversation (`DELETE .../chat`): the agent only sees that stored history, so the next message starts fresh; the workflow is untouched. Run: `python -m metaagentic.ui [dir] [--port N] [--mcp-port N]`. Needs internet for the React CDN. Any new `Workflow` operation must be added to `apply_op` in `server.py`. Box steps (and `parallel_for_each` steps with an inline sub-workflow, `hasInner` in `layout.js`, shown with a "∥ for each" header and their `items`) are edited in place: ops take a `path` (chain of box ids), the graph is navigated by double-clicking a box (breadcrumb), and SCXML renders boxes as compound states.
- `vendor/AgenticProject/`: git submodule of [AgenticProject](https://github.com/qnope/AgenticProject) (projects: a Markdown spec and dependency-ordered tasks on disk, under `AGENTIC_PROJECTS_PATH`, default `~/AgenticProjects`). Its `agentic_project` package is installed with MetaAgentic (`pyproject.toml`: `packages.find` also looks in `vendor/AgenticProject/src`); clone with `--recurse-submodules` or run `git submodule update --init`.
- `examples/`: example workflows (`build_project.json`: script steps drive AgenticProject: if the spec is not approved an agent writes it, the user reviews it, it is saved and approved, an agent splits it into tasks, then each available task is implemented by an agent (`auto-edit`) and marked Done; resumable; tested with fake agents in `tests/test_build_project.py`; `interview.json`: an agent asks batches of questions, the user answers them one by one, it loops, then a prompt gathering every answer is written; `parallel_for_each.json`: an agent explains each of `input.topics`, 3 at a time, then a script gathers the `results`; `ticket.json`: a larger one with branches, loops and nested boxes, handy to check the graph rendering).
- `tests/`: unit tests (`unittest`), harnesses are faked through an injectable runner.
- `.github/workflows/ci.yml`: tests on Linux, Windows and macOS (Python 3.10 and 3.13).

### Client contract

- Implementations provide `complete(...)`, a single harness call. `Client.run(...)` wraps it: it validates the output (`json_schema` and/or a `validator` function returning a list of errors) and retries, feeding errors back, up to `max_attempts`.
- `model` and `effort` can be set on the client (defaults) and overridden per call (e.g. by an `Agent`).
- Flags (client option, e.g. `"client_options": {"flags": ["auto-edit"]}`): harness-independent names mapped by each client (`FLAGS`) to its own args; unknown flags are rejected. Without `auto-edit`, `-p` refuses every write. `auto-edit`: Claude -> `--permission-mode acceptEdits`; Cursor -> `--force` (also allows shell); Grok -> `--allow Edit --allow Write`.
- MCP servers (client option `mcp_servers`: `{name: {"command", "args", "env"}}` or `{name: {"type": "http", "url"}}`): Claude -> `--mcp-config` + `--allowedTools mcp__<name>` (pre-approved, `-p` cannot ask); Cursor -> its CLI has no option taking an MCP config and only reads `.cursor/mcp.json` from its workspace, so each call runs in a temporary workspace holding that file (`--workspace <tmp> --approve-mcps`; remote servers keep only `url`) and a `.cursor/cli.json` allowing `Mcp(<name>:*)`; `--approve-mcps` only loads the servers and print mode rejects tool calls needing approval, and Enterprise accounts (team-managed MCP) ignore that local allowlist, so the call also gets `--force` while `cli.json` denies `Shell(*)` and `Write(**)` (deny rules hold under `--force`; not denied with `auto-edit`): the agent then works on that empty folder, not on the cwd; clients with `supports_mcp = False` reject the option.
- Tool calls (client option or attribute `on_tool_call`, a callback receiving `ToolCall(name, server, input, error)`, `clients/tool_calls.py`; `server` is the MCP server, None for a tool built into the harness): when set, the client runs the harness with its streaming JSON output (`trace_args`: Claude `--output-format stream-json --verbose`, Grok `--output-format streaming-messages-json`, both parsed as `tool_use`/`tool_result` blocks; Cursor `--output-format stream-json`, `tool_call` events, MCP ones `mcpToolCall`), reports each call after the run and returns the final `result` text (output that is not such a stream is returned as is). On a non-zero exit with an empty stderr, the error shown is the one the harness wrote on stdout.
- Encoding: the default runner talks to the harness in UTF-8 both ways (`encoding="utf-8", errors="replace"`), whatever the OS locale (cp1252 on Windows garbled accents).
- Executable lookup: the default runner resolves the executable on PATH (`resolve_command`, `shutil.which`), so a Windows wrapper such as `cursor-agent.cmd` is found as well as an `.exe`. A batch file runs through cmd.exe, which mangles some arguments: arguments holding newlines, quotes or `%!&|<>^` are then refused with a clear error (e.g. a multi-line system prompt on `claude.cmd`).
- Designer metadata (class attributes): `models` (suggested names), `effort_levels` (empty = no effort), `effort_requires_model`; `list_models()` returns the models the harness offers (Cursor: `cursor-agent --list-models`, Grok: `grok models`, empty if missing). `effort_variants(models)`/`model_efforts(models)`: for a harness whose listing names one variant per effort (Cursor), the efforts of each base model; `/api/clients/<name>/models` returns `models` (base models instead of their variants) and `efforts` (per model), and the chat's effort picker offers the chosen model's efforts (none for a listed model without variants).
- Harness specifics: Claude uses `--effort` and the native `--json-schema` (schema not added to the prompt); Cursor (`cursor-agent`) always gets `--trust` (print mode exits on an untrusted folder with "Workspace Trust Required", e.g. with `execute_workflow --directory`), lists one model per effort (`claude-opus-5-5-high`, `gpt-5.5-extra-high`), so `model` + `effort` become the listed variant `--model <model>-<effort>` (`effort_model`, listing read once per client; `xhigh` also matches `-extra-high`; an effort the model lacks is refused with the ones it has; without a listing, `<model>-<effort>`), and gets the schema appended to the prompt. Grok (`grok`, Grok Build CLI) gets the prompt through a temporary `--prompt-file` (headless mode does not read stdin), the system prompt through `--rules`, `--effort` (`none`...`max`) and the schema appended to the prompt; `auto-edit` -> `--allow Edit --allow Write`; MCP servers go into `.grok/config.toml` of a temporary workspace (`--cwd <tmp>`, tools allowed by `--allow MCPTool`), with the same caveat as Cursor.

## Core concepts

### Client

A wrapper around a harness (claude, cursor, grok, ...). A Client takes a prompt and a system prompt, runs the harness, and returns its answer. New harnesses are added by implementing this interface, not by changing steps.

### Step

A single node of a workflow. Kinds:

| Step | Role |
|------|------|
| `InitialStep` | Entry point of a workflow or box |
| `FinalStep` | Exit point of a workflow or box |
| `AgenticStep` | Runs a Client with a prompt + system prompt |
| `ScriptStep` | Runs a script (python, bash, powershell, ...) |
| `HumanStep` | Requests input from a human |
| `WorkflowStep` | Runs another workflow loaded from a JSON file (`path`, relative to the cwd; reference cycles are an error) |
| `BoxStep` | Like a workflow, but defined inline in the parent (`workflow`: a workflow object with its own initial and final steps) |
| `ParallelForEachStep` | `parallel_for_each`: runs a sub-workflow once per element of a list, in threads. `items`: an expression like a condition giving the list (`plan.tasks`); the sub-workflow inline (`workflow`, edited like a box: `path`/`descend`, drawn inside the step) or from a file (`path`, cycle-checked like `WorkflowStep`); `max_parallel` (default 4). Run `i` gets element `i` as its input: a dict as is (`{{input.title}}`), another value as `{"output": element}` (`{{input}}` renders it; a dict holding only `output` renders as that value); output `{"results": [...]}` in list order. When a run fails, no new run starts, running ones finish, and the step fails listing each error. Human steps ask one at a time (lock in `human.py`); per-call client state (Cursor/Grok temporary folders) is per thread (`PerThread` in `clients/cli.py`). All runs share the cwd. |

Step I/O: `run(input: dict, context: dict | None = None) -> dict` (`Data` in `steps/base.py`). Plain-text results live under the `"output"` key (`OUTPUT_KEY`): agent answer without JSON, script stdout that is not a JSON object, human reply (a `HumanStep` also returns the text it showed under `"prompt"`; with `"questions": "ask.questions"`, an expression like a condition giving a list, it asks them one at a time and adds `"answers": [{"question", "answer"}]`; an answer can be longer than one line: `"""` alone starts a multi-line answer ended by another `"""`, `@path` answers with that file's content (relative to the cwd, `~` expanded, unreadable file -> asked again; `@@x` is the literal `@x`); the first question of a step reminds this (`ANSWER_HELP`)). `AgenticStep` and `HumanStep` prompts use references (else the input is appended as JSON); with a `json_schema` the agent's JSON object becomes the output. `ScriptStep` gets the input as JSON on stdin and a JSON-object stdout is used as is; its context (what references read) is written to a JSON file named by the env var `METAAGENTIC_CONTEXT`. A Python script runs after a prelude (`_PYTHON_PRELUDE` in `steps/script.py`) that imports `json`, `sys`, `os` and AgenticProject (`agentic_project` and `from agentic_project import *`: `create_or_get_project`, ...; skipped if missing) and loads `context`; the script is then compiled as `<script>`, so tracebacks keep its line numbers. `SCRIPT_HELP` describes all that and the AgenticProject API: it is in the designer chat's system prompt, the MCP server's instructions and the `script_help` tool, so an agent can write such scripts.

### References

`Workflow.run` keeps a context per workflow level: `input` (the workflow's input), `previous` (the current step's input), by step id the latest data each step passed on (in a loop, the most recent) and `history`: `{{history.answer}}` is the list of all the data step `answer` passed on, oldest first (empty before it runs), e.g. to gather the answers of a question/answer loop or bound it with `len(history.answer) >= 5`. Prompts read it with `{{plan}}` (a dict holding a string `output` renders as that text, other values as JSON), `{{review.score}}`, `{{review.items.0}}`, `{{input.request}}`, `{{previous}}`; `{{x?}}` renders a missing value as empty instead of failing. Rendering lives in `steps/template.py`; a step exposes its references through `references()`/`rename_reference()`, so the workflow rejects unknown step ids at load and `rename_step` rewrites them. `input`, `previous` and `history` are reserved, not valid step ids; `history.x` counts as a reference to step `x` (validated, renamed). A box has its own scope (its `input` is the box input). A step run outside a workflow gets `input` = `previous` = its input.

### Transition

Transitions must be explicitly defined to move from one step to another. Each step's output is passed to the next step as input. A transition is just a text label: a step declares the labels it can emit (`"transitions": ["approved", "rejected"]` in its JSON) and decides which one to emit by setting the reserved key `"transition"` (`TRANSITION_KEY`) in its output (an agent via its `json_schema`, a script via its JSON stdout); the key is removed before the output is passed on. A non-empty reserved key `"debug"` (`DEBUG_KEY`) in a step's output is shown by `execute_workflow.py` as `[debug] step: ...` (`on_event("debug", id, None, value)`); it stays in the output. The workflow owns the association `step id -> {label: target step id}` (top-level `"transitions"`), so a step knows nothing of its source or target and stays reusable. With a single declared label, emitting it is optional; with several, a missing or unknown label is an error. Final steps have no transitions.

A step can instead let conditions pick the label: `"conditions": {"approved": "review.score >= 7 and not review.blockers"}` (labels map to expressions over the same references, without braces; the step's own id is its current output). When the step does not set `transition`, the first declared label whose condition holds is emitted, else the single label without condition (fallback), else it is an error. Expressions (`steps/condition.py`) are parsed with `ast` and limited to literals, comparisons, `and`/`or`/`not`, arithmetic, indexing and `len()`; nothing else is evaluated. `Workflow.set_condition` edits one.

### Workflow

A JSON document `{"name", "max_steps", "steps", "transitions"}`. Validated on construction: exactly one initial step, at least one final, known step ids, no dead ends, final reachable. Cycles are allowed (`max_steps` bounds them). Because `WorkflowStep` and `BoxStep` nest, execution must handle recursion (scoped state, clear termination, cycle detection for `WorkflowStep` references).

## Plugins

Both the designer and the executor are extensible through plugins. A plugin can contribute, for example:

- new step kinds or Clients (new harnesses),
- libraries of reusable workflows, boxes and steps,
- designer additions (palette entries, editors, visualizations).

[AgenticProject](https://github.com/qnope/AgenticProject) is not a plugin: it is a submodule (`vendor/AgenticProject`) available to script steps. Library additions are meant to be delivered the same way.

Plugin rules:

- The core must not depend on any specific plugin; plugins register themselves through a defined extension point.
- A plugin's step kinds extend the shared workflow schema, so the designer and the executor must both load the same set of plugins.

## Conventions

- Language: Python 3.10+. Keep the executor dependency-light (stdlib first); the only runtime dependency so far is `jsonschema` (plus the vendored AgenticProject), declared in `pyproject.toml`. Do not hand-write what a well-known library already does.
- Adding a step kind: define it as a class implementing the common Step interface, register it with the JSON loader, and document it in the table above.
- The workflow JSON schema is defined in a single place (JSON Schema or Python classes) and shared by the designer and the executor; never duplicate it.
- Workflow JSON should be validated on load, with clear errors (unknown step kind, missing transition, no initial/final step).
- Steps should not share hidden global state; pass data through transitions.
- Write tests for each step kind and for nested workflows.

## Commands

```bash
python -m venv .venv && .venv/bin/pip install -e .[mcp]   # install (Windows: .venv\Scripts\pip); [mcp]: MCP server, needed by the designer chat
git submodule update --init   # AgenticProject (vendor/AgenticProject), before installing
.venv/bin/python -m unittest discover -s tests -t .  # run tests
python execute_workflow.py <workflow.json> [--input JSON|TEXT] [--directory DIR]  # run a workflow (plain text input: {"output": text}, {{input}} renders it; --directory/-C: folder it runs in, default the cwd: agents, scripts and relative WorkflowStep paths use it, the workflow file path stays relative to the caller)
```

## AI tools

`metaagentic/ai_tools/` holds scripts that let an agent edit workflows (add/update/remove steps and transitions). They must be updated whenever a feature is added or changed in `Workflow` or the steps (new operation, new step kind or field, ...), so they always expose the full editing surface. The same goes for `WorkflowTools` (`tools.py`, listed in `TOOLS`), which the MCP server exposes.
