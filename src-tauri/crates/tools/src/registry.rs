//! The registry of the tools: one definition (name, description, JSON schema of the arguments) per tool, sent
//! to the LLM, and the call of a tool by its name with JSON arguments, used by the agent and the Tauri app.

use model::{Store, ValueType};
use serde::de::DeserializeOwned;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

use crate::ToolResult;
use crate::dependencies::dependency_graph;
use crate::levels::move_state;
use crate::position_tools::{StatePosition, set_positions};
use crate::python_tools::{list_python_tools, read_python_tools, write_python_tools};
use crate::state_tools::{
    KIND_NAMES, NewState, StateChanges, add_state, delete_state, update_state,
};
use crate::transition_tools::{
    TransitionChanges, add_transition, delete_transition, update_transition,
};
use crate::workflow_tools::{
    SettingsChanges, WorkflowChanges, create_workflow, delete_workflow, get_workflow,
    rename_workflow, update_workflow, update_workflow_settings,
};
use crate::workspace_tools::{
    create_workspace, delete_workspace, list_workspaces, rename_workspace,
};

/// What the LLM is told of a tool.
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct ToolDefinition {
    pub name: &'static str,
    pub description: &'static str,
    /// The JSON schema of the arguments: an object with its properties and the required ones.
    pub schema: Value,
}

/// A tool of the registry: its definition and how it runs on JSON arguments.
struct Tool {
    name: &'static str,
    description: &'static str,
    schema: fn() -> Value,
    run: fn(&Store, &Value) -> ToolResult,
}

/// The definition of every tool.
pub fn definitions() -> Vec<ToolDefinition> {
    TOOLS
        .iter()
        .map(|tool| ToolDefinition {
            name: tool.name,
            description: tool.description,
            schema: (tool.schema)(),
        })
        .collect()
}

/// The tool `name` run with `args`; an unknown name or arguments that do not match the schema are errors.
pub fn call(store: &Store, name: &str, args: &Value) -> ToolResult {
    let tool = TOOLS
        .iter()
        .find(|tool| tool.name == name)
        .ok_or_else(|| format!("Unknown tool \"{name}\"."))?;
    (tool.run)(store, args)
}

/// The arguments of the tool `name` read from `args`, or an error that says what does not match.
fn parse<T: DeserializeOwned>(name: &str, args: &Value) -> Result<T, String> {
    serde_json::from_value(args.clone())
        .map_err(|error| format!("Invalid arguments for the tool \"{name}\": {error}."))
}

/// An error that names the first argument of `args` that is not a property of `schema`, for the tools whose
/// arguments serde cannot check itself (a flattened struct ignores unknown fields).
fn reject_unknown_fields(name: &str, args: &Value, schema: &Value) -> Result<(), String> {
    let unknown = args
        .as_object()
        .into_iter()
        .flat_map(|fields| fields.keys())
        .find(|field| schema["properties"].get(field.as_str()).is_none());
    match unknown {
        Some(field) => Err(format!(
            "Invalid arguments for the tool \"{name}\": unknown field `{field}`."
        )),
        None => Ok(()),
    }
}

// The arguments of the tools, named as in their schemas.

#[derive(Deserialize)]
struct WorkspaceArgs {
    workspace: String,
}

#[derive(Deserialize)]
struct NameArgs {
    name: String,
}

#[derive(Deserialize)]
struct WorkspaceNameArgs {
    workspace: String,
    name: String,
}

#[derive(Deserialize)]
struct WorkflowArgs {
    workspace: String,
    workflow: String,
}

#[derive(Deserialize)]
struct PositionsArgs {
    workspace: String,
    workflow: String,
    positions: Vec<StatePosition>,
}

#[derive(Deserialize)]
struct PythonToolsTextArgs {
    workspace: String,
    workflow: String,
    text: String,
}

#[derive(Deserialize)]
struct WorkflowNameArgs {
    workspace: String,
    workflow: String,
    name: String,
}

#[derive(Deserialize)]
struct SettingsArgs {
    workspace: String,
    workflow: String,
    #[serde(flatten)]
    changes: SettingsChanges,
}

#[derive(Deserialize)]
struct WorkflowChangesArgs {
    workspace: String,
    workflow: String,
    #[serde(flatten)]
    changes: WorkflowChanges,
}

#[derive(Deserialize)]
struct NewStateArgs {
    workspace: String,
    workflow: String,
    #[serde(flatten)]
    state: NewState,
}

#[derive(Deserialize)]
struct StateArgs {
    workspace: String,
    workflow: String,
    state: String,
}

#[derive(Deserialize)]
struct StateChangesArgs {
    workspace: String,
    workflow: String,
    state: String,
    #[serde(flatten)]
    changes: StateChanges,
}

#[derive(Deserialize)]
struct MoveArgs {
    workspace: String,
    workflow: String,
    state: String,
    #[serde(default)]
    parent: Option<String>,
}

#[derive(Deserialize)]
struct NewTransitionArgs {
    workspace: String,
    workflow: String,
    state: String,
    event: String,
    target: String,
    #[serde(default)]
    cond: String,
}

#[derive(Deserialize)]
struct TransitionArgs {
    workspace: String,
    workflow: String,
    state: String,
    index: usize,
}

#[derive(Deserialize)]
struct TransitionChangesArgs {
    workspace: String,
    workflow: String,
    state: String,
    index: usize,
    #[serde(flatten)]
    changes: TransitionChanges,
}

// The schemas of the arguments.

/// An object schema with `properties` (name → schema) and its `required` names.
fn object(properties: Value, required: &[&str]) -> Value {
    json!({"type": "object", "properties": properties, "required": required})
}

fn text(description: &str) -> Value {
    json!({"type": "string", "description": description})
}

const WORKSPACE: &str = "The id of the workspace (its folder name), as given by list_workspaces.";
const WORKFLOW: &str = "The id of the workflow in the workspace, as given by list_workspaces.";
const STATE: &str = "The id of the state, unique in the whole workflow at every depth.";
const CONDITION: &str = "The condition of the transition, empty for none, of the form function(arguments) op value: a call of a Python tool of the workflow, an operator ==, !=, <, <=, > or >=, and a value; the arguments and the value are Python literals (text in quotes, number, True, False, None), such as tdd_progress(\"count --not-done\") == 0.";
const INDEX: &str = "The index of the transition in the transitions of its source state, from 0.";

/// The properties `workspace` and `workflow` with `more` added.
fn in_workflow(more: Value) -> Value {
    let mut properties = json!({"workspace": text(WORKSPACE), "workflow": text(WORKFLOW)});
    if let (Some(properties), Value::Object(more)) = (properties.as_object_mut(), more) {
        properties.extend(more);
    }
    properties
}

fn position(description: &str) -> Value {
    json!({
        "type": "object",
        "description": description,
        "properties": {
            "x": {"type": "number", "description": "Horizontal coordinate, in pixels."},
            "y": {"type": "number", "description": "Vertical coordinate, in pixels."},
        },
        "required": ["x", "y"],
    })
}

fn kind(description: &str, kinds: &[&str]) -> Value {
    json!({"type": "string", "description": description, "enum": kinds})
}

/// The reasoning effort, or null for none of its own.
fn effort(description: &str) -> Value {
    json!({
        "type": ["string", "null"],
        "description": description,
        "enum": ["minimal", "low", "medium", "high", "max", null],
    })
}

const NEW_KINDS: [&str; 6] = ["agent", "box", "human", "subworkflow", "script", "final"];

fn no_arguments() -> Value {
    object(json!({}), &[])
}

fn create_workspace_schema() -> Value {
    object(
        json!({"name": text("The name of the new workspace, unique in any case.")}),
        &["name"],
    )
}

fn rename_workspace_schema() -> Value {
    object(
        json!({"workspace": text(WORKSPACE), "name": text("The new name, unique in any case.")}),
        &["workspace", "name"],
    )
}

fn workspace_schema() -> Value {
    object(json!({"workspace": text(WORKSPACE)}), &["workspace"])
}

fn workflow_schema() -> Value {
    object(in_workflow(json!({})), &["workspace", "workflow"])
}

fn create_workflow_schema() -> Value {
    object(
        json!({
            "workspace": text(WORKSPACE),
            "name": text("The name of the new workflow, unique in its workspace in any case."),
        }),
        &["workspace", "name"],
    )
}

fn rename_workflow_schema() -> Value {
    object(
        in_workflow(json!({"name": text("The new name, unique in its workspace in any case.")})),
        &["workspace", "workflow", "name"],
    )
}

fn update_workflow_settings_schema() -> Value {
    object(
        in_workflow(json!({
            "default_model": text("The model given to each new agent state."),
            "max_iterations": {
                "type": "integer",
                "minimum": 0,
                "description": "The maximum number of iterations of a run of the workflow.",
            },
            "mode": {
                "type": "string",
                "enum": ["sequential", "parallel"],
                "description": "Whether the states run one after the other or at the same time.",
            },
            "default_effort": effort("The reasoning effort of the agent states that have none of their own; null for the default of the model."),
        })),
        &["workspace", "workflow"],
    )
}

/// An output of another state, named `<state id>.<output name>`.
const FROM: &str = "The output read, as <state id>.<output name>: an output of a state of the workflow, or of the sub-workflow of a sub-workflow state, such as planify.tasks.";

fn update_workflow_schema() -> Value {
    object(
        in_workflow(json!({
            "outputs": {
                "type": "array",
                "description": "The outputs that the workflow exposes to the workflows that run it as a sub-workflow; replaces them all. Each comes from an output of a state of the workflow.",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": text("The name of the output, unique in the workflow."),
                        "from": text(FROM),
                    },
                    "required": ["name", "from"],
                },
            },
        })),
        &["workspace", "workflow"],
    )
}

fn inputs() -> Value {
    json!({
        "type": "array",
        "description": "The outputs of other states that the state consumes; replaces them all. The state does not start while the condition of an input is false.",
        "items": {
            "type": "object",
            "properties": {
                "name": text("The name of the input, unique in the state."),
                "from": text(FROM),
                "cond": text("The condition under which the state may start, empty for none, such as ready(item) (the dependencies of the item are done), output(\"review.verdict\") == \"ok\" or items(\"tasks\", \"failed\") > 0."),
            },
            "required": ["name", "from"],
        },
    })
}

fn outputs() -> Value {
    json!({
        "type": "array",
        "description": "What the state produces; replaces them all: a value written with run_output, or a file at a path, or a series of files.",
        "items": {
            "type": "object",
            "properties": {
                "name": text("The name of the output, unique in the state."),
                "kind": {"type": "string", "enum": ["value", "file", "files"], "description": "A value written with run_output, a file, or a series of numbered files (the path contains {N})."},
                "type": {"type": "string", "enum": ValueType::NAMES, "description": "The type of a value output; text when missing. A list holds items with an id and the ids they depend on."},
                "path": text("The path of a file output, required for one: ~ is the home folder, {run} the run name, {item} the item id; for a files output it must contain {N}, replaced by 0, 1, 2, ...; a relative path is relative to the working folder of the run."),
            },
            "required": ["name", "kind"],
        },
    })
}

fn add_state_schema() -> Value {
    object(
        in_workflow(json!({
            "kind": kind("The kind of the new state; a level has exactly one Initial step, already there.", &NEW_KINDS),
            "name": text("The name of the new state, unique in the workflow in any case (Final steps of different levels may share one)."),
            "parent": text("The id of the state that holds the new one; the top level when missing."),
            "position": position("The position of the new state, relative to the box of its parent; a free spot of the level when missing."),
        })),
        &["workspace", "workflow", "kind", "name"],
    )
}

fn update_state_schema() -> Value {
    object(
        in_workflow(json!({
            "state": text(STATE),
            "name": text("The new name, unique in the workflow in any case."),
            "kind": kind("The new kind of the state.", &KIND_NAMES),
            "position": position("The new position, relative to the box of its parent."),
            "model": text("The LLM model of an agent state; a box has none."),
            "effort": effort("The reasoning effort of an agent state; null to use the default effort of the workflow."),
            "tools": {
                "type": "array",
                "items": {"type": "string"},
                "description": "The names of the tools the agent may use: the built-in tools Read, Write, Edit, Bash, WebSearch, Git, the run tools run_start, run_event, run_status, run_next, run_branch_done, run_cancel, run_input, run_output, and the Python tools of the workflow (list_python_tools).",
            },
            "max_turns": {
                "type": "integer",
                "minimum": 0,
                "description": "The maximum number of turns of the agent.",
            },
            "prompt": text("The system prompt of the state."),
            "foreach": {
                "type": ["string", "null"],
                "description": "For an agent state, a sub-workflow state or a box (a state with children) only: the call function(arguments) of a Python tool of the workflow, such as tasks(\"ready\"), whose items each open a branch of an agent state, or a child run of the sub-workflow or of the level inside the box; the arguments are Python literals. For a sub-workflow state or a box, input(\"name\") instead loops over the items of its input of type list: the server opens the ready items, at most max_parallel at a time. null removes it, with its worktree flag and its max_parallel.",
            },
            "inputs": inputs(),
            "outputs": outputs(),
            "max_parallel": {
                "type": ["integer", "null"],
                "minimum": 1,
                "description": "For a state with a foreach only: the most child runs open at once; null for no limit.",
            },
            "result": {
                "type": "string",
                "enum": ["done", "failed"],
                "description": "For a Final step only: whether the run that reaches it is done or failed.",
            },
            "language": {
                "type": "string",
                "enum": ["bash", "powershell", "python"],
                "description": "For a script step only: the language of its script.",
            },
            "script": text("For a script step only: its script; its exit code chooses the transition whose event is that code."),
            "worktree": {
                "type": "boolean",
                "description": "For a state with a foreach only: whether each child run works in its own git worktree.",
            },
            "collapsed": {
                "type": "boolean",
                "description": "Whether a state with children is drawn as a simple node.",
            },
            "subworkflow": {
                "type": "object",
                "description": "The workflow that a sub-workflow state runs, in any workspace.",
                "properties": {"workspace": text(WORKSPACE), "workflow": text(WORKFLOW)},
                "required": ["workspace", "workflow"],
            },
        })),
        &["workspace", "workflow", "state"],
    )
}

fn move_state_schema() -> Value {
    object(
        in_workflow(json!({
            "state": text("The id of the state to move with its whole subtree."),
            "parent": {
                "type": ["string", "null"],
                "description": "The id of the new parent state, or null for the top level.",
            },
        })),
        &["workspace", "workflow", "state", "parent"],
    )
}

fn state_schema() -> Value {
    object(
        in_workflow(json!({"state": text(STATE)})),
        &["workspace", "workflow", "state"],
    )
}

fn add_transition_schema() -> Value {
    object(
        in_workflow(json!({
            "state": text("The id of the source state."),
            "event": text("The event that fires the transition, unique among the transitions of the source."),
            "target": text("The id of the target state, a sibling of the source."),
            "cond": text(CONDITION),
        })),
        &["workspace", "workflow", "state", "event", "target"],
    )
}

fn update_transition_schema() -> Value {
    object(
        in_workflow(json!({
            "state": text("The id of the source state."),
            "index": {"type": "integer", "minimum": 0, "description": INDEX},
            "event": text("The new event, unique among the transitions of the source."),
            "target": text("The id of the new target state, a sibling of the source."),
            "cond": text(CONDITION),
        })),
        &["workspace", "workflow", "state", "index"],
    )
}

fn delete_transition_schema() -> Value {
    object(
        in_workflow(json!({
            "state": text("The id of the source state."),
            "index": {"type": "integer", "minimum": 0, "description": INDEX},
        })),
        &["workspace", "workflow", "state", "index"],
    )
}

fn set_positions_schema() -> Value {
    object(
        in_workflow(json!({
            "positions": {
                "type": "array",
                "description": "The new positions, one per state, each relative to the box of its parent.",
                "items": {
                    "type": "object",
                    "properties": {
                        "state": text(STATE),
                        "x": {"type": "number", "description": "Horizontal coordinate, in pixels."},
                        "y": {"type": "number", "description": "Vertical coordinate, in pixels."},
                    },
                    "required": ["state", "x", "y"],
                },
            },
        })),
        &["workspace", "workflow", "positions"],
    )
}

fn write_python_tools_schema() -> Value {
    object(
        in_workflow(json!({
            "text": text("The whole new text of the Python tools file: its public top-level functions, with a docstring and typed parameters, are the tools."),
        })),
        &["workspace", "workflow", "text"],
    )
}

/// Every tool, in the order given to the LLM.
const TOOLS: &[Tool] = &[
    Tool {
        name: "list_workspaces",
        description: "Lists every workspace with its id, its name and its workflows.",
        schema: no_arguments,
        run: |store, _| list_workspaces(store),
    },
    Tool {
        name: "get_workflow",
        description: "Returns a workflow: its settings, its states at every depth with their transitions, and its messages.",
        schema: workflow_schema,
        run: |store, args| {
            let args: WorkflowArgs = parse("get_workflow", args)?;
            get_workflow(store, &args.workspace, &args.workflow)
        },
    },
    Tool {
        name: "create_workspace",
        description: "Creates an empty workspace.",
        schema: create_workspace_schema,
        run: |store, args| {
            let args: NameArgs = parse("create_workspace", args)?;
            create_workspace(store, &args.name)
        },
    },
    Tool {
        name: "rename_workspace",
        description: "Renames a workspace; its id does not change.",
        schema: rename_workspace_schema,
        run: |store, args| {
            let args: WorkspaceNameArgs = parse("rename_workspace", args)?;
            rename_workspace(store, &args.workspace, &args.name)
        },
    },
    Tool {
        name: "delete_workspace",
        description: "Deletes a workspace and all its workflows, unless a workflow of another workspace references one of them.",
        schema: workspace_schema,
        run: |store, args| {
            let args: WorkspaceArgs = parse("delete_workspace", args)?;
            delete_workspace(store, &args.workspace)
        },
    },
    Tool {
        name: "create_workflow",
        description: "Creates a workflow whose top level holds an Initial step linked to a Final step \"End\".",
        schema: create_workflow_schema,
        run: |store, args| {
            let args: WorkspaceNameArgs = parse("create_workflow", args)?;
            create_workflow(store, &args.workspace, &args.name)
        },
    },
    Tool {
        name: "rename_workflow",
        description: "Renames a workflow; its id does not change.",
        schema: rename_workflow_schema,
        run: |store, args| {
            let args: WorkflowNameArgs = parse("rename_workflow", args)?;
            rename_workflow(store, &args.workspace, &args.workflow, &args.name)
        },
    },
    Tool {
        name: "delete_workflow",
        description: "Deletes a workflow, unless another workflow references it.",
        schema: workflow_schema,
        run: |store, args| {
            let args: WorkflowArgs = parse("delete_workflow", args)?;
            delete_workflow(store, &args.workspace, &args.workflow)
        },
    },
    Tool {
        name: "update_workflow_settings",
        description: "Changes the settings of a workflow; a missing setting keeps its value.",
        schema: update_workflow_settings_schema,
        run: |store, args| {
            let args: SettingsArgs = parse("update_workflow_settings", args)?;
            update_workflow_settings(store, &args.workspace, &args.workflow, &args.changes)
        },
    },
    Tool {
        name: "update_workflow",
        description: "Changes the outputs of a workflow, exposed to the workflows that run it as a sub-workflow; a missing field keeps its value.",
        schema: update_workflow_schema,
        run: |store, args| {
            reject_unknown_fields("update_workflow", args, &update_workflow_schema())?;
            let args: WorkflowChangesArgs = parse("update_workflow", args)?;
            update_workflow(store, &args.workspace, &args.workflow, &args.changes)
        },
    },
    Tool {
        name: "add_state",
        description: "Adds a state to a level of a workflow: the top level, or inside a parent state. A parent with no children gets an Initial step and a Final step \"End\".",
        schema: add_state_schema,
        run: |store, args| {
            let args: NewStateArgs = parse("add_state", args)?;
            add_state(store, &args.workspace, &args.workflow, &args.state)
        },
    },
    Tool {
        name: "update_state",
        description: "Changes a state at any depth; a missing field keeps its value. A state that becomes a Final step loses its outgoing transitions.",
        schema: update_state_schema,
        run: |store, args| {
            reject_unknown_fields("update_state", args, &update_state_schema())?;
            let args: StateChangesArgs = parse("update_state", args)?;
            update_state(
                store,
                &args.workspace,
                &args.workflow,
                &args.state,
                &args.changes,
            )
        },
    },
    Tool {
        name: "move_state",
        description: "Moves a state and its whole subtree under another parent, or to the top level; its transitions to and from its former siblings are removed.",
        schema: move_state_schema,
        run: |store, args| {
            let args: MoveArgs = parse("move_state", args)?;
            move_state(
                store,
                &args.workspace,
                &args.workflow,
                &args.state,
                args.parent.as_deref(),
            )
        },
    },
    Tool {
        name: "delete_state",
        description: "Deletes a state and its whole subtree, with every transition that targets one of them.",
        schema: state_schema,
        run: |store, args| {
            let args: StateArgs = parse("delete_state", args)?;
            delete_state(store, &args.workspace, &args.workflow, &args.state)
        },
    },
    Tool {
        name: "add_transition",
        description: "Adds a transition from a state to a sibling state; returns the source state.",
        schema: add_transition_schema,
        run: |store, args| {
            let args: NewTransitionArgs = parse("add_transition", args)?;
            add_transition(
                store,
                &args.workspace,
                &args.workflow,
                &args.state,
                &args.event,
                &args.target,
                &args.cond,
            )
        },
    },
    Tool {
        name: "update_transition",
        description: "Changes a transition, named by its source state and its index; a missing field keeps its value. The transition of an Initial step only changes its target, the first step of its level. Returns the source state.",
        schema: update_transition_schema,
        run: |store, args| {
            let args: TransitionChangesArgs = parse("update_transition", args)?;
            update_transition(
                store,
                &args.workspace,
                &args.workflow,
                &args.state,
                args.index,
                &args.changes,
            )
        },
    },
    Tool {
        name: "delete_transition",
        description: "Deletes a transition, named by its source state and its index; returns the source state.",
        schema: delete_transition_schema,
        run: |store, args| {
            let args: TransitionArgs = parse("delete_transition", args)?;
            delete_transition(
                store,
                &args.workspace,
                &args.workflow,
                &args.state,
                args.index,
            )
        },
    },
    Tool {
        name: "dependency_graph",
        description: "Returns every workflow as a node and one edge per sub-workflow state that references another workflow.",
        schema: no_arguments,
        run: |store, _| dependency_graph(store),
    },
    Tool {
        name: "set_positions",
        description: "Saves the positions of several states, at any depth, in one write; an unknown state saves nothing.",
        schema: set_positions_schema,
        run: |store, args| {
            let args: PositionsArgs = parse("set_positions", args)?;
            set_positions(store, &args.workspace, &args.workflow, &args.positions)
        },
    },
    Tool {
        name: "read_python_tools",
        description: "Returns the text of the Python tools file of a workflow (<workspace folder>/<workflow id>.py), or an empty text when it does not exist.",
        schema: workflow_schema,
        run: |store, args| {
            let args: WorkflowArgs = parse("read_python_tools", args)?;
            read_python_tools(store, &args.workspace, &args.workflow)
        },
    },
    Tool {
        name: "write_python_tools",
        description: "Writes the whole text of the Python tools file of a workflow; read it first to keep its other functions.",
        schema: write_python_tools_schema,
        run: |store, args| {
            let args: PythonToolsTextArgs = parse("write_python_tools", args)?;
            write_python_tools(store, &args.workspace, &args.workflow, &args.text)
        },
    },
    Tool {
        name: "list_python_tools",
        description: "Returns the names of the Python tools of a workflow: the public top-level functions of its tools file, in file order, then those of the tools files of every workflow that runs it as a sub-workflow, at any depth.",
        schema: workflow_schema,
        run: |store, args| {
            let args: WorkflowArgs = parse("list_python_tools", args)?;
            list_python_tools(store, &args.workspace, &args.workflow)
        },
    },
];
