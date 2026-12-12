//! The tools on the states of a workflow, at any depth: `add_state`, `update_state`, `delete_state`.

use model::{
    Effort, Input, Position, ScriptLanguage, State, StateKind, StepResult, Store, Workflow,
    WorkflowRef,
};
use serde::de::{Error, IntoDeserializer};
use serde::{Deserialize, Deserializer};
use serde_json::json;

use crate::dependencies::check_cycle;
use crate::io_tools::{
    NewOutput, check_foreach_input, check_max_parallel, check_result, checked_inputs,
    checked_outputs, foreach_input,
};
use crate::layout::{boxes_around, make_room};
use crate::levels::{
    self, NEED_FINAL, NO_STATE, ONE_INITIAL, UNPLACED, add_to_level, can_contain, cannot_contain,
    changeable, check_first_step, free_id, is_last_final, remove_from_level,
};
use crate::python_tools::python_tool_names;
use crate::transition_tools::parse_call;
use crate::workflow_tools::{load_workflow, save};
use crate::{ToolResult, required_name, same_name, to_json};

/// The state that `add_state` creates.
#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct NewState {
    #[serde(deserialize_with = "kind_of_a_tool")]
    pub kind: StateKind,
    pub name: String,
    /// The id of the state that holds the new one; the top level when missing.
    #[serde(default)]
    pub parent: Option<String>,
    #[serde(default)]
    pub position: Option<Position>,
}

/// The fields that `update_state` changes; a missing one keeps its value.
#[derive(Debug, Clone, Default, PartialEq, Deserialize)]
#[serde(default)]
pub struct StateChanges {
    pub name: Option<String>,
    #[serde(deserialize_with = "changed_kind")]
    pub kind: Option<StateKind>,
    pub position: Option<Position>,
    pub model: Option<String>,
    /// `Some(None)` for an explicit null: the state then uses the default effort of the workflow.
    #[serde(deserialize_with = "change_to_null")]
    pub effort: Option<Option<Effort>>,
    pub tools: Option<Vec<String>>,
    pub max_turns: Option<u32>,
    pub prompt: Option<String>,
    /// Saved on a state with children only.
    pub collapsed: Option<bool>,
    /// The workflow that a sub-workflow state runs, by ids.
    pub subworkflow: Option<WorkflowRef>,
    /// The call `function(arguments)` whose items each open a branch of an agent state, or a child run of a
    /// sub-workflow state or a box; `Some(None)` for an explicit null, which removes it with the worktree flag.
    #[serde(deserialize_with = "change_to_null")]
    pub foreach: Option<Option<String>>,
    /// Whether each child run of the for each works in its own git worktree; for a state with a for each only.
    pub worktree: Option<bool>,
    /// The outputs of other states that the state consumes; replaces them all.
    pub inputs: Option<Vec<Input>>,
    /// What the state produces; replaces them all.
    pub outputs: Option<Vec<NewOutput>>,
    /// The most child runs of the for each open at once; `Some(None)` for an explicit null, no limit.
    #[serde(deserialize_with = "change_to_null")]
    pub max_parallel: Option<Option<u32>>,
    /// How a run that reaches the state ends; for a Final step only.
    pub result: Option<StepResult>,
    /// The language of a script step: `bash`, `powershell` or `python`.
    pub language: Option<String>,
    /// The script of a script step.
    pub script: Option<String>,
}

const SCRIPT_PLACES: &str = "Only a script step has a script and a language.";
const LANGUAGES: &str = "A script language is bash, powershell or python.";

const FOREACH_PLACES: &str = "Only an agent state, a sub-workflow state or a box (a state with children) has a for each call.";
const WORKTREE_WITHOUT_FOREACH: &str =
    "Only a state with a for each call has a git worktree per run.";

/// The tools of the client that a state may declare, besides the run tools and the Python tools.
const BUILT_IN_TOOLS: [&str; 6] = ["Read", "Write", "Edit", "Bash", "WebSearch", "Git"];

/// The tools of the workflow server that follow a run.
const RUN_TOOLS: [&str; 8] = [
    "run_start",
    "run_event",
    "run_status",
    "run_next",
    "run_branch_done",
    "run_cancel",
    "run_input",
    "run_output",
];

/// The kinds of state that the tools accept, by name; the kind `tool` of older files is read as `box` by the
/// store only.
pub const KIND_NAMES: [&str; 7] = [
    "initial",
    "agent",
    "box",
    "human",
    "subworkflow",
    "script",
    "final",
];

/// A new state in the level under its parent, with the workflow default model for an agent; returns
/// it as saved, at the place it got.
pub fn add_state(
    store: &Store,
    workspace_id: &str,
    workflow_id: &str,
    new_state: &NewState,
) -> ToolResult {
    let mut workflow = load_workflow(store, workspace_id, workflow_id)?;
    if new_state.kind == StateKind::Initial {
        return Err(ONE_INITIAL.to_string());
    }
    let parent = new_state.parent.as_deref();
    if let Some(parent_id) = parent {
        let parent_state = levels::find(&workflow.states, parent_id).ok_or(NO_STATE)?;
        if !can_contain(parent_state.kind) {
            return Err(cannot_contain(parent_state.kind));
        }
    }
    let name = free_state_name(&workflow, &new_state.name, new_state.kind, parent, None)?;
    let model =
        (new_state.kind == StateKind::Agent).then(|| workflow.settings.default_model.clone());
    let language = (new_state.kind == StateKind::Script).then_some(ScriptLanguage::Bash);
    let state = State {
        model,
        language,
        ..levels::step(
            free_id(&workflow, name, &[]),
            name,
            new_state.kind,
            UNPLACED,
        )
    };
    let id = state.id.clone();
    add_to_level(&mut workflow, parent, state, new_state.position)?;
    let added = to_json(levels::find(&workflow.states, &id).ok_or(NO_STATE)?)?;
    save(store, workspace_id, workflow)?;
    Ok(added)
}

/// The state with the changes given; a state that becomes a Final step loses its transitions. A reference to
/// a workflow that does not exist or that would close a cycle of references is refused.
pub fn update_state(
    store: &Store,
    workspace_id: &str,
    workflow_id: &str,
    state_id: &str,
    changes: &StateChanges,
) -> ToolResult {
    let mut workflow = load_workflow(store, workspace_id, workflow_id)?;
    let parent = levels::parent_of(&workflow.states, state_id).ok_or(NO_STATE)?;
    let current = changeable(&workflow, state_id)?;
    let kind = changes.kind.unwrap_or(current.kind);
    if kind != current.kind {
        check_kind_change(&workflow, current, kind, parent.as_deref())?;
    }
    let name = changes.name.as_deref().unwrap_or(&current.name);
    let name =
        free_state_name(&workflow, name, kind, parent.as_deref(), Some(state_id))?.to_string();
    if let Some(target) = &changes.subworkflow {
        load_workflow(store, &target.workspace, &target.workflow)?;
    }
    let foreach = match &changes.foreach {
        Some(change) => checked_foreach(store, workspace_id, workflow_id, change.as_deref())?,
        None => current.foreach.clone(),
    };
    let may_have_foreach =
        kind == StateKind::Agent || kind == StateKind::Subworkflow || !current.children.is_empty();
    if foreach.is_some() && !may_have_foreach {
        return Err(FOREACH_PLACES.to_string());
    }
    let worktree = foreach.is_some() && changes.worktree.unwrap_or(current.worktree);
    if changes.worktree == Some(true) && foreach.is_none() {
        return Err(WORKTREE_WITHOUT_FOREACH.to_string());
    }
    if let Some(tools) = &changes.tools {
        check_tools(store, workspace_id, workflow_id, tools)?;
    }
    check_max_parallel(changes.max_parallel.flatten(), foreach.is_some())?;
    let max_parallel = match changes.max_parallel {
        Some(change) => change,
        None => current.max_parallel,
    }
    .filter(|_| foreach.is_some());
    if changes.result.is_some() {
        check_result(kind)?;
    }
    let language = checked_language(kind, changes)?;
    let outputs = changes
        .outputs
        .as_deref()
        .map(checked_outputs)
        .transpose()?;

    // A box that is collapsed or expanded changes size like one whose content changes.
    let boxes = if let Some(collapsed) = changes.collapsed {
        let boxes = boxes_around(&workflow, state_id);
        Some(if collapsed { boxes } else { boxes.opening() })
    } else {
        parent
            .as_deref()
            .filter(|_| changes.position.is_some())
            .map(|parent_id| boxes_around(&workflow, parent_id))
    };
    let state = levels::find_mut(&mut workflow.states, state_id).ok_or(NO_STATE)?;
    state.name = name;
    state.kind = kind;
    if kind == StateKind::Final {
        state.transitions.clear();
    }
    state.foreach = foreach;
    state.worktree = worktree;
    state.max_parallel = max_parallel;
    if kind != StateKind::Final {
        state.result = StepResult::Done;
    }
    if let Some(outputs) = outputs {
        state.outputs = outputs;
    }
    apply_settings(state, changes);
    if kind == StateKind::Script {
        state.language = language.or(state.language).or(Some(ScriptLanguage::Bash));
    } else {
        state.language = None;
        state.script.clear();
    }
    if kind == StateKind::Box {
        state.model = None;
    }
    check_inputs_and_foreach(store, &mut workflow, state_id, changes)?;
    if let Some(boxes) = &boxes {
        make_room(&mut workflow, boxes);
    }
    let state = levels::find(&workflow.states, state_id).ok_or(NO_STATE)?;
    check_cycle(store, workspace_id, &workflow, state)?;
    let updated = to_json(state)?;
    save(store, workspace_id, workflow)?;
    Ok(updated)
}

/// The state and its subtree removed, with every transition that targets one of them.
pub fn delete_state(
    store: &Store,
    workspace_id: &str,
    workflow_id: &str,
    state_id: &str,
) -> ToolResult {
    let mut workflow = load_workflow(store, workspace_id, workflow_id)?;
    changeable(&workflow, state_id)?;
    let parent = levels::parent_of(&workflow.states, state_id).ok_or(NO_STATE)?;
    let level = levels::level(&workflow, parent.as_deref()).ok_or(NO_STATE)?;
    if is_last_final(level, state_id) {
        return Err(NEED_FINAL.to_string());
    }
    check_first_step(level, parent.is_some(), state_id)?;
    let boxes = parent
        .as_deref()
        .map(|parent_id| boxes_around(&workflow, parent_id));
    remove_from_level(&mut workflow, parent.as_deref(), state_id)?;
    if let Some(boxes) = &boxes {
        make_room(&mut workflow, boxes);
    }
    save(store, workspace_id, workflow)?;
    Ok(json!({"deleted": state_id}))
}

/// The name, trimmed, when no other state of the workflow has it in any case; Final steps of different levels
/// may share a name.
fn free_state_name<'name>(
    workflow: &Workflow,
    name: &'name str,
    kind: StateKind,
    parent: Option<&str>,
    renamed: Option<&str>,
) -> Result<&'name str, String> {
    let name = required_name(name)?;
    let used = levels::all_states(&workflow.states)
        .into_iter()
        .any(|(other, other_parent)| {
            let finals_of_different_levels = kind == StateKind::Final
                && other.kind == StateKind::Final
                && other_parent != parent;
            Some(other.id.as_str()) != renamed
                && same_name(&other.name, name)
                && !finals_of_different_levels
        });
    if used {
        return Err(format!(r#"A state named "{name}" already exists."#));
    }
    Ok(name)
}

/// The call of a for each, trimmed, when it is of the form `function(arguments)` with a Python tool of the
/// workflow.
fn checked_foreach(
    store: &Store,
    workspace_id: &str,
    workflow_id: &str,
    foreach: Option<&str>,
) -> Result<Option<String>, String> {
    let Some(call) = foreach else {
        return Ok(None);
    };
    let call = call.trim();
    if foreach_input(call).is_some() {
        return Ok(Some(call.to_string()));
    }
    let functions = python_tool_names(store, workspace_id, workflow_id)?;
    parse_call(call, Some(&functions))?;
    Ok(Some(call.to_string()))
}

/// The inputs given, checked against the workflow as changed, then the for each over an input when the inputs
/// or the for each change.
fn check_inputs_and_foreach(
    store: &Store,
    workflow: &mut Workflow,
    state_id: &str,
    changes: &StateChanges,
) -> Result<(), String> {
    if let Some(inputs) = &changes.inputs {
        let inputs = checked_inputs(store, workflow, state_id, inputs)?;
        levels::find_mut(&mut workflow.states, state_id)
            .ok_or(NO_STATE)?
            .inputs = inputs;
    }
    if changes.inputs.is_none() && changes.foreach.is_none() {
        return Ok(());
    }
    let state = levels::find(&workflow.states, state_id).ok_or(NO_STATE)?;
    match state.foreach.as_deref().and_then(foreach_input) {
        Some(input) => check_foreach_input(store, workflow, state_id, &state.inputs, input),
        None => Ok(()),
    }
}

/// An error that names each tool that is neither built in, a run tool, nor a Python tool of the workflow.
fn check_tools(
    store: &Store,
    workspace_id: &str,
    workflow_id: &str,
    tools: &[String],
) -> Result<(), String> {
    let python_tools = python_tool_names(store, workspace_id, workflow_id)?;
    let unknown: Vec<&str> = tools
        .iter()
        .map(String::as_str)
        .filter(|tool| {
            !BUILT_IN_TOOLS.contains(tool)
                && !RUN_TOOLS.contains(tool)
                && !python_tools.iter().any(|python_tool| python_tool == tool)
        })
        .collect();
    if unknown.is_empty() {
        return Ok(());
    }
    Err(format!(
        "Unknown tools: {}. A state may declare {}, {} and the Python tools of the workflow (list_python_tools).",
        unknown.join(", "),
        BUILT_IN_TOOLS.join(", "),
        RUN_TOOLS.join(", "),
    ))
}

/// The language given, when the state is a script step and the language is one of the three.
fn checked_language(
    kind: StateKind,
    changes: &StateChanges,
) -> Result<Option<ScriptLanguage>, String> {
    if kind != StateKind::Script {
        if changes.language.is_some() || changes.script.is_some() {
            return Err(SCRIPT_PLACES.to_string());
        }
        return Ok(None);
    }
    changes
        .language
        .as_deref()
        .map(|name| match name {
            "bash" => Ok(ScriptLanguage::Bash),
            "powershell" => Ok(ScriptLanguage::Powershell),
            "python" => Ok(ScriptLanguage::Python),
            _ => Err(format!("Unknown language \"{name}\". {LANGUAGES}")),
        })
        .transpose()
}

fn check_kind_change(
    workflow: &Workflow,
    current: &State,
    kind: StateKind,
    parent: Option<&str>,
) -> Result<(), String> {
    if kind == StateKind::Initial {
        return Err(ONE_INITIAL.to_string());
    }
    if !current.children.is_empty() && !can_contain(kind) {
        return Err(cannot_contain(kind));
    }
    let level = levels::level(workflow, parent).ok_or(NO_STATE)?;
    if current.kind == StateKind::Final && is_last_final(level, &current.id) {
        return Err(NEED_FINAL.to_string());
    }
    Ok(())
}

fn apply_settings(state: &mut State, changes: &StateChanges) {
    if let Some(position) = changes.position {
        state.position = position;
    }
    if let Some(model) = &changes.model {
        state.model = Some(model.clone());
    }
    if let Some(effort) = changes.effort {
        state.effort = effort;
    }
    if let Some(tools) = &changes.tools {
        state.tools = tools.clone();
    }
    if let Some(max_turns) = changes.max_turns {
        state.max_turns = Some(max_turns);
    }
    if let Some(prompt) = &changes.prompt {
        state.prompt = prompt.clone();
    }
    if let Some(subworkflow) = &changes.subworkflow {
        state.subworkflow = Some(subworkflow.clone());
    }
    if let Some(result) = changes.result {
        state.result = result;
    }
    if let Some(script) = &changes.script {
        state.script = script.clone();
    }
    if let Some(collapsed) = changes.collapsed.filter(|_| !state.children.is_empty()) {
        state.collapsed = collapsed;
    }
}

/// A field that may be cleared: absent gives `None` (with `#[serde(default)]`), null gives `Some(None)`.
pub(crate) fn change_to_null<'de, D, T>(deserializer: D) -> Result<Option<Option<T>>, D::Error>
where
    D: Deserializer<'de>,
    T: Deserialize<'de>,
{
    Option::<T>::deserialize(deserializer).map(Some)
}

/// A kind named in the arguments of a tool: one of `KIND_NAMES`, so that the old kind `tool` is refused.
fn kind_of_a_tool<'de, D: Deserializer<'de>>(deserializer: D) -> Result<StateKind, D::Error> {
    let name = String::deserialize(deserializer)?;
    if !KIND_NAMES.contains(&name.as_str()) {
        return Err(D::Error::unknown_variant(&name, &KIND_NAMES));
    }
    StateKind::deserialize(name.into_deserializer())
}

fn changed_kind<'de, D: Deserializer<'de>>(deserializer: D) -> Result<Option<StateKind>, D::Error> {
    kind_of_a_tool(deserializer).map(Some)
}
