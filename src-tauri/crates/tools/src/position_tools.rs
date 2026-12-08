//! The tool `set_positions`: the positions of several states, at any depth, saved in one write, as the auto
//! layout of the UI computes them.

use model::{Position, Store};
use serde::Deserialize;

use crate::ToolResult;
use crate::levels::find_mut;
use crate::workflow_tools::{load_workflow, save};

/// The position of a state, relative to the box of its parent.
#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct StatePosition {
    pub state: String,
    pub x: f64,
    pub y: f64,
}

/// The workflow with every position given, saved in one write; an unknown state is an error and nothing is
/// saved. Returns the saved workflow.
pub fn set_positions(
    store: &Store,
    workspace_id: &str,
    workflow_id: &str,
    positions: &[StatePosition],
) -> ToolResult {
    let mut workflow = load_workflow(store, workspace_id, workflow_id)?;
    for position in positions {
        let state = find_mut(&mut workflow.states, &position.state)
            .ok_or_else(|| format!("The state \"{}\" does not exist.", position.state))?;
        state.position = Position {
            x: position.x,
            y: position.y,
        };
    }
    save(store, workspace_id, workflow)
}
