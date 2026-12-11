//! The tools on whole workflows: `get_workflow`, `create_workflow`, `rename_workflow`, `delete_workflow`,
//! `update_workflow`, `update_workflow_settings`.

use std::fs;

use model::{
    Effort, Mode, Position, State, StateKind, Store, Transition, Workflow, WorkflowOutput,
    WorkflowSettings,
};
use serde::Deserialize;
use serde_json::json;

use crate::dependencies::{check_unused, workflow_ref};
use crate::io_tools::checked_workflow_outputs;
use crate::layout::place_initial;
use crate::levels::{UNPLACED, step};
use crate::state_ids::follow_names;
use crate::state_tools::change_to_null;
use crate::workspace_tools::load_workspace;
use crate::{ToolResult, file_error, now, required_name, same_name, to_json, unique_slug};

const DEFAULT_MODEL: &str = "claude-sonnet-5-5";
const DEFAULT_MAX_ITERATIONS: u32 = 30;
/// The file of the workspace is `workspace.json`: no workflow may take this id.
const RESERVED_ID: &str = "workspace";

/// The settings that `update_workflow_settings` changes; a missing one keeps its value.
#[derive(Debug, Clone, Default, PartialEq, Deserialize)]
pub struct SettingsChanges {
    pub default_model: Option<String>,
    pub max_iterations: Option<u32>,
    pub mode: Option<Mode>,
    /// `Some(None)` for an explicit null: the workflow then has no default effort.
    #[serde(default, deserialize_with = "change_to_null")]
    pub default_effort: Option<Option<Effort>>,
}

/// The fields of a workflow that `update_workflow` changes; a missing one keeps its value.
#[derive(Debug, Clone, Default, PartialEq, Deserialize)]
pub struct WorkflowChanges {
    /// The outputs exposed to the workflows that run this one as a sub-workflow; replaces them all.
    #[serde(default)]
    pub outputs: Option<Vec<WorkflowOutput>>,
}

/// The workflow; one whose state ids do not follow the names of the states gets new ids and is saved.
pub fn get_workflow(store: &Store, workspace_id: &str, workflow_id: &str) -> ToolResult {
    let mut workflow = load_workflow(store, workspace_id, workflow_id)?;
    if follow_names(&mut workflow) {
        return save(store, workspace_id, workflow);
    }
    to_json(&workflow)
}

/// A new workflow whose top level holds an Initial step linked to a Final step "End".
pub fn create_workflow(store: &Store, workspace_id: &str, name: &str) -> ToolResult {
    let name = free_name(store, workspace_id, name, None)?;
    let id = unique_slug(name, "workflow", |candidate| {
        candidate == RESERVED_ID || store.workflow_file(workspace_id, candidate).exists()
    });
    let workflow = Workflow {
        id,
        name: name.to_string(),
        updated: now(),
        settings: WorkflowSettings {
            default_model: DEFAULT_MODEL.to_string(),
            max_iterations: DEFAULT_MAX_ITERATIONS,
            mode: Mode::Sequential,
            default_effort: None,
        },
        states: first_level(),
        messages: vec![],
        outputs: vec![],
    };
    save(store, workspace_id, workflow)
}

/// The workflow renamed; its id and file do not change.
pub fn rename_workflow(
    store: &Store,
    workspace_id: &str,
    workflow_id: &str,
    name: &str,
) -> ToolResult {
    let mut workflow = load_workflow(store, workspace_id, workflow_id)?;
    workflow.name = free_name(store, workspace_id, name, Some(workflow_id))?.to_string();
    save(store, workspace_id, workflow)
}

/// The file of the workflow removed, unless another workflow references it.
pub fn delete_workflow(store: &Store, workspace_id: &str, workflow_id: &str) -> ToolResult {
    load_workflow(store, workspace_id, workflow_id)?;
    let deleted = workflow_ref(workspace_id, workflow_id);
    check_unused(store, |used| *used == deleted, |user| *user != deleted)?;
    let file = store.workflow_file(workspace_id, workflow_id);
    fs::remove_file(&file).map_err(|error| file_error(&file, error))?;
    Ok(json!({"deleted": workflow_id}))
}

/// The workflow with the changes given; an output that comes from no output of a state is refused.
pub fn update_workflow(
    store: &Store,
    workspace_id: &str,
    workflow_id: &str,
    changes: &WorkflowChanges,
) -> ToolResult {
    let mut workflow = load_workflow(store, workspace_id, workflow_id)?;
    if let Some(outputs) = &changes.outputs {
        workflow.outputs = checked_workflow_outputs(store, &workflow, outputs)?;
    }
    save(store, workspace_id, workflow)
}

pub fn update_workflow_settings(
    store: &Store,
    workspace_id: &str,
    workflow_id: &str,
    changes: &SettingsChanges,
) -> ToolResult {
    let mut workflow = load_workflow(store, workspace_id, workflow_id)?;
    let settings = &mut workflow.settings;
    if let Some(default_model) = &changes.default_model {
        settings.default_model = default_model.clone();
    }
    if let Some(max_iterations) = changes.max_iterations {
        settings.max_iterations = max_iterations;
    }
    if let Some(mode) = changes.mode {
        settings.mode = mode;
    }
    if let Some(default_effort) = changes.default_effort {
        settings.default_effort = default_effort;
    }
    save(store, workspace_id, workflow)
}

pub(crate) fn load_workflow(
    store: &Store,
    workspace_id: &str,
    workflow_id: &str,
) -> Result<Workflow, String> {
    if workflow_id == RESERVED_ID || !store.workflow_file(workspace_id, workflow_id).is_file() {
        return Err("This workflow does not exist.".to_string());
    }
    store
        .load_workflow(workspace_id, workflow_id)
        .map_err(|error| error.to_string())
}

/// Writes the workflow with its time of change and the state ids that follow the names, and returns it.
pub(crate) fn save(store: &Store, workspace_id: &str, mut workflow: Workflow) -> ToolResult {
    follow_names(&mut workflow);
    workflow.updated = now();
    store
        .save_workflow(workspace_id, &workflow)
        .map_err(|error| error.to_string())?;
    to_json(&workflow)
}

/// The name, trimmed, when no workflow of the workspace but `renamed` has it already, in any case.
fn free_name<'name>(
    store: &Store,
    workspace_id: &str,
    name: &'name str,
    renamed: Option<&str>,
) -> Result<&'name str, String> {
    load_workspace(store, workspace_id)?;
    let name = required_name(name)?;
    let used = store
        .load()
        .workspaces
        .iter()
        .filter(|loaded| loaded.workspace.id == workspace_id)
        .flat_map(|loaded| &loaded.workflows)
        .any(|workflow| Some(workflow.id.as_str()) != renamed && same_name(&workflow.name, name));
    if used {
        return Err(format!(
            r#"A workflow named "{name}" already exists in this workspace."#
        ));
    }
    Ok(name)
}

/// The top level of a new workflow: a Final step "End", and an Initial step left of it, linked to it.
fn first_level() -> Vec<State> {
    let end = step(
        "end".to_string(),
        "End",
        StateKind::Final,
        Position { x: 400.0, y: 200.0 },
    );
    let initial = State {
        transitions: vec![Transition {
            event: String::new(),
            target: end.id.clone(),
            cond: String::new(),
        }],
        ..step(
            "initial".to_string(),
            "Initial",
            StateKind::Initial,
            UNPLACED,
        )
    };
    let mut level = vec![initial, end];
    place_initial(&mut level, true);
    level
}
