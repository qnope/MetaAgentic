# MetaAgentic

MetaAgentic is both an **executor** and a **designer** for agentic workflows.

- **Executor:** workflows are defined in JSON files and run by `execute_workflow`, a Python script.
- **Designer:** a way to create, edit and visualize those workflows (steps and transitions) without hand-writing the JSON. The JSON format is the shared contract between designer and executor.

The core idea: successively call `claude -p` (or an equivalent harness), feeding each run the output of the previous one. Workflows can be recursive.

## Status

Early stage: the repository only contains this file and one initial commit. Update the sections below (layout, commands) as code is added.

## Core concepts

### Client

A wrapper around a harness (claude, cursor, ...). A Client takes a prompt and a system prompt, runs the harness, and returns its answer. New harnesses are added by implementing this interface, not by changing steps.

### Step

A single node of a workflow. Kinds:

| Step | Role |
|------|------|
| `InitialStep` | Entry point of a workflow or box |
| `FinalStep` | Exit point of a workflow or box |
| `AgenticStep` | Runs a Client with a prompt + system prompt |
| `ScriptStep` | Runs a script (python, bash, powershell, ...) |
| `HumanStep` | Requests input from a human |
| `NaturalStep` | Takes a Python function and executes it directly |
| `WorkflowStep` | Runs another workflow (reusable across workflows) |
| `BoxStep` | Like a workflow, but defined inline in the parent; a container of Steps (including its own initial and final) |

### Transition

Transitions must be explicitly defined to move from one step to another. Each step's output is passed to the next step as input.

### Workflow

A JSON document listing steps and transitions. Because `WorkflowStep` and `BoxStep` nest, execution must handle recursion (scoped state, clear termination, cycle detection for `WorkflowStep` references).

## Plugins

Both the designer and the executor are extensible through plugins. A plugin can contribute, for example:

- new step kinds or Clients (new harnesses),
- libraries of reusable workflows, boxes and steps,
- designer additions (palette entries, editors, visualizations).

First planned plugin: [AgenticProject](https://github.com/qnope/AgenticProject), which would be integrated as a plugin rather than into the core. Library additions are meant to be delivered the same way.

Plugin rules:

- The core must not depend on any specific plugin; plugins register themselves through a defined extension point.
- A plugin's step kinds extend the shared workflow schema, so the designer and the executor must both load the same set of plugins.

## Conventions

- Language: Python 3. Keep the executor dependency-light (stdlib first).
- Adding a step kind: define it as a class implementing the common Step interface, register it with the JSON loader, and document it in the table above.
- The workflow JSON schema is defined in a single place (JSON Schema or Python classes) and shared by the designer and the executor; never duplicate it.
- Workflow JSON should be validated on load, with clear errors (unknown step kind, missing transition, no initial/final step).
- Steps should not share hidden global state; pass data through transitions.
- Write tests for each step kind and for nested workflows.

## Commands

To fill in once the code exists (run a workflow, run tests, lint), e.g.:

```bash
python execute_workflow.py <workflow.json>
```
