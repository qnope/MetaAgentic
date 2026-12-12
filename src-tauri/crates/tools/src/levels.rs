//! The rules of levels: a level (the top level of a workflow, or the children of a state) holds exactly one
//! Initial step, whose transition targets the first step of the level, and at least one Final step.

use model::{Position, State, StateKind, StepResult, Store, Transition, Workflow};

use crate::layout::{boxes_around, free_spot, make_room, place_initial};
use crate::workflow_tools::{load_workflow, save};
use crate::{ToolResult, to_json, unique_slug};

pub(crate) const NO_STATE: &str = "This state does not exist.";
pub(crate) const ONE_INITIAL: &str = "A level has exactly one Initial step.";
pub(crate) const NEED_FINAL: &str = "A level needs at least one Final step.";
pub(crate) const FIRST_STEP: &str =
    "This is the first step of its level. Point the Initial step to another step first.";

pub(crate) const INITIAL_FIXED: &str = "The Initial step cannot be changed.";

pub(crate) const INSIDE_ITSELF: &str = "A state cannot be moved inside itself.";

const END_NAME: &str = "End";

/// The position of a new state before it is placed in its level.
pub(crate) const UNPLACED: Position = Position { x: 0.0, y: 0.0 };

fn kind_label(kind: StateKind) -> &'static str {
    match kind {
        StateKind::Initial => "Initial",
        StateKind::Agent => "Agent",
        StateKind::Box => "Box",
        StateKind::Human => "Human validation",
        StateKind::Subworkflow => "Sub-workflow",
        StateKind::Script => "Script",
        StateKind::Final => "Final",
    }
}

pub(crate) fn can_contain(kind: StateKind) -> bool {
    matches!(kind, StateKind::Agent | StateKind::Box | StateKind::Human)
}

/// The error of a state of this kind that would hold a level.
pub(crate) fn cannot_contain(kind: StateKind) -> String {
    format!("A {} state cannot contain states.", kind_label(kind))
}

/// The state `id`, at any depth.
pub(crate) fn find<'a>(states: &'a [State], id: &str) -> Option<&'a State> {
    states.iter().find_map(|state| {
        if state.id == id {
            Some(state)
        } else {
            find(&state.children, id)
        }
    })
}

pub(crate) fn find_mut<'a>(states: &'a mut [State], id: &str) -> Option<&'a mut State> {
    states.iter_mut().find_map(|state| {
        if state.id == id {
            Some(state)
        } else {
            find_mut(&mut state.children, id)
        }
    })
}

/// The id of the parent of the state `id` (`None` for the top level), or `None` when there is no such state.
pub(crate) fn parent_of(states: &[State], id: &str) -> Option<Option<String>> {
    if states.iter().any(|state| state.id == id) {
        return Some(None);
    }
    states.iter().find_map(|state| {
        if state.children.iter().any(|child| child.id == id) {
            Some(Some(state.id.clone()))
        } else {
            parent_of(&state.children, id)
        }
    })
}

/// Every state at any depth, with the id of its parent (`None` for the top level).
pub(crate) fn all_states(states: &[State]) -> Vec<(&State, Option<&str>)> {
    let mut found = Vec::new();
    collect(states, None, &mut found);
    found
}

fn collect<'a>(
    states: &'a [State],
    parent: Option<&'a str>,
    found: &mut Vec<(&'a State, Option<&'a str>)>,
) {
    for state in states {
        found.push((state, parent));
        collect(&state.children, Some(&state.id), found);
    }
}

/// The states of the level under `parent` (the top level for `None`).
pub(crate) fn level<'a>(workflow: &'a Workflow, parent: Option<&str>) -> Option<&'a [State]> {
    match parent {
        None => Some(&workflow.states),
        Some(id) => find(&workflow.states, id).map(|state| state.children.as_slice()),
    }
}

pub(crate) fn level_mut<'a>(
    workflow: &'a mut Workflow,
    parent: Option<&str>,
) -> Option<&'a mut Vec<State>> {
    match parent {
        None => Some(&mut workflow.states),
        Some(id) => find_mut(&mut workflow.states, id).map(|state| &mut state.children),
    }
}

/// The state `id`, unless it is an Initial step, which no tool on states changes.
pub(crate) fn changeable<'a>(workflow: &'a Workflow, id: &str) -> Result<&'a State, String> {
    let state = find(&workflow.states, id).ok_or(NO_STATE)?;
    if state.kind == StateKind::Initial {
        return Err(INITIAL_FIXED.to_string());
    }
    Ok(state)
}

/// The target of the transition of the Initial step of the level.
fn first_step(level: &[State]) -> Option<&str> {
    level
        .iter()
        .find(|state| state.kind == StateKind::Initial)
        .and_then(|initial| initial.transitions.first())
        .map(|transition| transition.target.as_str())
}

/// The error of taking the first step `id` out of its level, unless the level is inside a state (`inside_state`)
/// and `id` is its last state other than its Initial and Final steps: the whole level then goes with it.
pub(crate) fn check_first_step(
    level: &[State],
    inside_state: bool,
    id: &str,
) -> Result<(), String> {
    let last_inner_state = inside_state
        && level.iter().all(|state| {
            state.id == id || matches!(state.kind, StateKind::Initial | StateKind::Final)
        });
    if first_step(level) == Some(id) && !last_inner_state {
        return Err(FIRST_STEP.to_string());
    }
    Ok(())
}

/// Whether `id` is the only Final step of its level.
pub(crate) fn is_last_final(level: &[State], id: &str) -> bool {
    let mut finals = level.iter().filter(|state| state.kind == StateKind::Final);
    finals.next().is_some_and(|only| only.id == id) && finals.next().is_none()
}

/// The id taken by no state of the workflow nor by `reserved`, built from `name`.
pub(crate) fn free_id(workflow: &Workflow, name: &str, reserved: &[&str]) -> String {
    unique_slug(name, "state", |candidate| {
        reserved.contains(&candidate) || find(&workflow.states, candidate).is_some()
    })
}

/// Adds `state` to the level under `parent`, at `position`, or on a free spot of the level when `None`. A state
/// that gets its first child gets an Initial step that targets this child, placed left of it, and a Final step
/// "End" too; a box that grows pushes aside the states it would crowd.
pub(crate) fn add_to_level(
    workflow: &mut Workflow,
    parent: Option<&str>,
    state: State,
    position: Option<Position>,
) -> Result<(), String> {
    let opens_level = level(workflow, parent).ok_or(NO_STATE)?.is_empty() && parent.is_some();
    let boxes = parent.map(|parent_id| boxes_around(workflow, parent_id));
    let steps = opens_level.then(|| {
        let mut reserved = subtree_ids(&state);
        let initial_id = free_id(workflow, "Initial", &reserved);
        reserved.push(&initial_id);
        let end_id = free_id(workflow, END_NAME, &reserved);
        let initial = State {
            transitions: vec![Transition {
                event: String::new(),
                target: state.id.clone(),
                cond: String::new(),
            }],
            ..step(initial_id, "Initial", StateKind::Initial, UNPLACED)
        };
        (initial, step(end_id, END_NAME, StateKind::Final, UNPLACED))
    });
    let level = level_mut(workflow, parent).ok_or(NO_STATE)?;
    let top_level = parent.is_none();
    match steps {
        Some((initial, end)) => {
            // The child first, so that the Initial step goes left of it; the Initial step stays first in the file.
            place(level, state, position, top_level);
            level.insert(0, initial);
            place_initial(level, top_level);
            place(level, end, None, top_level);
        }
        None => place(level, state, position, top_level),
    }
    if let Some(boxes) = &boxes {
        make_room(workflow, boxes);
    }
    Ok(())
}

/// Adds `state` to `level` at `position`, or on a free spot of the level when `None`.
fn place(level: &mut Vec<State>, mut state: State, position: Option<Position>, top_level: bool) {
    state.position = position.unwrap_or_else(|| free_spot(level.iter(), &state, top_level));
    level.push(state);
}

/// The ids of `state` and of every state under it.
fn subtree_ids(state: &State) -> Vec<&str> {
    all_states(std::slice::from_ref(state))
        .into_iter()
        .map(|(state, _)| state.id.as_str())
        .collect()
}

/// The state `state_id` and its subtree moved under `parent` (the top level for `None`), without its
/// transitions to and from its former siblings. The levels it leaves and enters get or lose their Initial and
/// Final steps; nothing is saved on an error.
pub fn move_state(
    store: &Store,
    workspace_id: &str,
    workflow_id: &str,
    state_id: &str,
    parent: Option<&str>,
) -> ToolResult {
    let mut workflow = load_workflow(store, workspace_id, workflow_id)?;
    let former_parent = parent_of(&workflow.states, state_id).ok_or(NO_STATE)?;
    let moved = changeable(&workflow, state_id)?;
    if former_parent.as_deref() == parent {
        return to_json(moved);
    }
    if let Some(parent_id) = parent {
        let parent_state = find(&workflow.states, parent_id).ok_or(NO_STATE)?;
        if !can_contain(parent_state.kind) {
            return Err(cannot_contain(parent_state.kind));
        }
        if find(std::slice::from_ref(moved), parent_id).is_some() {
            return Err(INSIDE_ITSELF.to_string());
        }
    }
    let former_level = level(&workflow, former_parent.as_deref()).ok_or(NO_STATE)?;
    if is_last_final(former_level, state_id) {
        return Err(NEED_FINAL.to_string());
    }
    check_first_step(former_level, former_parent.is_some(), state_id)?;

    let former_boxes = former_parent
        .as_deref()
        .map(|parent_id| boxes_around(&workflow, parent_id));
    let state = detach(&mut workflow, former_parent.as_deref(), state_id)?;
    // The room the state leaves is given back first, so that the state is then placed near the others.
    if let Some(boxes) = &former_boxes {
        make_room(&mut workflow, boxes);
    }
    add_to_level(&mut workflow, parent, state, None)?;
    let result = to_json(find(&workflow.states, state_id).ok_or(NO_STATE)?)?;
    save(store, workspace_id, workflow)?;
    Ok(result)
}

/// Takes the state `id` out of the level under `parent` with its subtree, and removes its transitions to and
/// from the states left in this level; a parent left with only its Initial and Final steps becomes a simple
/// state again.
fn detach(workflow: &mut Workflow, parent: Option<&str>, id: &str) -> Result<State, String> {
    let level = level_mut(workflow, parent).ok_or(NO_STATE)?;
    let position = level
        .iter()
        .position(|state| state.id == id)
        .ok_or(NO_STATE)?;
    let mut state = level.remove(position);
    for sibling in level.iter_mut() {
        sibling
            .transitions
            .retain(|transition| transition.target != id);
    }
    state
        .transitions
        .retain(|transition| !level.iter().any(|sibling| sibling.id == transition.target));
    if let Some(parent) = parent.and_then(|parent_id| find_mut(&mut workflow.states, parent_id)) {
        close_level_without_steps(parent);
    }
    Ok(state)
}

/// Removes the state `id` and its subtree from the level under `parent`, with every transition that targets
/// one of them; a parent left with only its Initial and Final steps becomes a simple state again.
pub(crate) fn remove_from_level(
    workflow: &mut Workflow,
    parent: Option<&str>,
    id: &str,
) -> Result<(), String> {
    let level = level_mut(workflow, parent).ok_or(NO_STATE)?;
    let position = level
        .iter()
        .position(|state| state.id == id)
        .ok_or(NO_STATE)?;
    let removed = level.remove(position);
    let removed_ids = subtree_ids(&removed);
    remove_transitions_to(&mut workflow.states, &removed_ids);
    if let Some(parent) = parent.and_then(|parent_id| find_mut(&mut workflow.states, parent_id)) {
        close_level_without_steps(parent);
    }
    Ok(())
}

fn remove_transitions_to(states: &mut [State], targets: &[&str]) {
    for state in states {
        state
            .transitions
            .retain(|transition| !targets.contains(&transition.target.as_str()));
        remove_transitions_to(&mut state.children, targets);
    }
}

/// Removes the Initial and Final steps of a state when no other child is left.
fn close_level_without_steps(parent: &mut State) {
    let only_steps = parent
        .children
        .iter()
        .all(|child| matches!(child.kind, StateKind::Initial | StateKind::Final));
    if only_steps {
        parent.children.clear();
        parent.collapsed = false;
    }
}

/// A state with no settings, no transition and no child.
pub(crate) fn step(id: String, name: &str, kind: StateKind, position: Position) -> State {
    State {
        id,
        name: name.to_string(),
        kind,
        position,
        model: None,
        effort: None,
        tools: vec![],
        max_turns: None,
        prompt: String::new(),
        subworkflow: None,
        transitions: vec![],
        children: vec![],
        collapsed: false,
        foreach: None,
        worktree: false,
        inputs: vec![],
        outputs: vec![],
        max_parallel: None,
        result: StepResult::Done,
        language: None,
        script: String::new(),
    }
}
