//! The tools on the transitions of a workflow, at any depth: `add_transition`, `update_transition`,
//! `delete_transition`. A transition belongs to its source state and links two siblings; a transition is
//! named by its source state and its index in the transitions of this state.

use model::{State, StateKind, Store, Transition, Workflow};
use serde::Deserialize;

use crate::layout::place_initial;
use crate::levels::{self, INITIAL_FIXED, NO_STATE};
use crate::workflow_tools::{load_workflow, save};
use crate::{ToolResult, to_json};

const ONE_TRANSITION: &str = "The Initial step has exactly one transition.";
const NOT_A_TARGET: &str = "The Initial step cannot be a target.";
const FINAL_NO_OUTGOING: &str = "A final state has no outgoing transition.";
const EVENT_REQUIRED: &str = "The event is required.";
const SAME_PARENT: &str = "A transition links two states of the same parent.";
const NO_TRANSITION: &str = "This transition does not exist.";

/// The fields that `update_transition` changes; a missing one keeps its value.
#[derive(Debug, Clone, Default, PartialEq, Deserialize)]
#[serde(default)]
pub struct TransitionChanges {
    pub event: Option<String>,
    pub target: Option<String>,
    pub cond: Option<String>,
}

/// A new transition from `state_id` to a sibling; returns the source state.
pub fn add_transition(
    store: &Store,
    workspace_id: &str,
    workflow_id: &str,
    state_id: &str,
    event: &str,
    target: &str,
    cond: &str,
) -> ToolResult {
    let workflow = load_workflow(store, workspace_id, workflow_id)?;
    let source = levels::find(&workflow.states, state_id).ok_or(NO_STATE)?;
    match source.kind {
        StateKind::Initial => return Err(ONE_TRANSITION.to_string()),
        StateKind::Final => return Err(FINAL_NO_OUTGOING.to_string()),
        _ => {}
    }
    let event = free_event(source, event, None)?;
    check_target(&workflow, state_id, target)?;
    let transition = Transition {
        event: event.to_string(),
        target: target.to_string(),
        cond: cond.to_string(),
    };
    change_source(store, workspace_id, workflow, state_id, |source| {
        source.transitions.push(transition)
    })
}

/// The transition `index` of `state_id` with the changes given; the transition of an Initial step only
/// changes its target, the first step of its level, and the Initial step moves left of it. Returns the source
/// state.
pub fn update_transition(
    store: &Store,
    workspace_id: &str,
    workflow_id: &str,
    state_id: &str,
    index: usize,
    changes: &TransitionChanges,
) -> ToolResult {
    let workflow = load_workflow(store, workspace_id, workflow_id)?;
    let source = levels::find(&workflow.states, state_id).ok_or(NO_STATE)?;
    let current = source.transitions.get(index).ok_or(NO_TRANSITION)?;
    let from_initial = source.kind == StateKind::Initial;
    if from_initial && (changes.event.is_some() || changes.cond.is_some()) {
        return Err(INITIAL_FIXED.to_string());
    }
    let event = match &changes.event {
        Some(event) => free_event(source, event, Some(index))?.to_string(),
        None => current.event.clone(),
    };
    let target = changes.target.as_deref().unwrap_or(&current.target);
    check_target(&workflow, state_id, target)?;
    let transition = Transition {
        event,
        target: target.to_string(),
        cond: changes.cond.clone().unwrap_or_else(|| current.cond.clone()),
    };
    let mut workflow = workflow;
    levels::find_mut(&mut workflow.states, state_id)
        .ok_or(NO_STATE)?
        .transitions[index] = transition;
    if from_initial {
        let parent = levels::parent_of(&workflow.states, state_id).ok_or(NO_STATE)?;
        let level = levels::level_mut(&mut workflow, parent.as_deref()).ok_or(NO_STATE)?;
        place_initial(level, parent.is_none());
    }
    save_source(store, workspace_id, workflow, state_id)
}

/// The transition `index` of `state_id` removed; returns the source state.
pub fn delete_transition(
    store: &Store,
    workspace_id: &str,
    workflow_id: &str,
    state_id: &str,
    index: usize,
) -> ToolResult {
    let workflow = load_workflow(store, workspace_id, workflow_id)?;
    let source = levels::find(&workflow.states, state_id).ok_or(NO_STATE)?;
    if source.kind == StateKind::Initial {
        return Err(ONE_TRANSITION.to_string());
    }
    if index >= source.transitions.len() {
        return Err(NO_TRANSITION.to_string());
    }
    change_source(store, workspace_id, workflow, state_id, |source| {
        source.transitions.remove(index);
    })
}

/// The event, trimmed, when no other transition of `source` than `changed` has it.
fn free_event<'event>(
    source: &State,
    event: &'event str,
    changed: Option<usize>,
) -> Result<&'event str, String> {
    let event = event.trim();
    if event.is_empty() {
        return Err(EVENT_REQUIRED.to_string());
    }
    let used = source
        .transitions
        .iter()
        .enumerate()
        .any(|(index, other)| Some(index) != changed && other.event == event);
    if used {
        return Err(format!(
            r#"The state "{}" already has a transition "{event}"."#,
            source.name
        ));
    }
    Ok(event)
}

/// Checks that `target` is a sibling of `source_id` other than the Initial step.
fn check_target(workflow: &Workflow, source_id: &str, target: &str) -> Result<(), String> {
    let target_state = levels::find(&workflow.states, target).ok_or(NO_STATE)?;
    if levels::parent_of(&workflow.states, target) != levels::parent_of(&workflow.states, source_id)
    {
        return Err(SAME_PARENT.to_string());
    }
    if target_state.kind == StateKind::Initial {
        return Err(NOT_A_TARGET.to_string());
    }
    Ok(())
}

/// Applies `change` to the state `state_id`, saves the workflow and returns this state.
fn change_source(
    store: &Store,
    workspace_id: &str,
    mut workflow: Workflow,
    state_id: &str,
    change: impl FnOnce(&mut State),
) -> ToolResult {
    change(levels::find_mut(&mut workflow.states, state_id).ok_or(NO_STATE)?);
    save_source(store, workspace_id, workflow, state_id)
}

/// Saves the workflow and returns the state `state_id` as saved.
fn save_source(
    store: &Store,
    workspace_id: &str,
    workflow: Workflow,
    state_id: &str,
) -> ToolResult {
    let changed = to_json(levels::find(&workflow.states, state_id).ok_or(NO_STATE)?)?;
    save(store, workspace_id, workflow)?;
    Ok(changed)
}
