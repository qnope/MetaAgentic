//! The places of the states in the graph of the UI (`src/graphLayout.ts`): a state that enters a level without a
//! position gets a free spot, and a box that grows over its siblings pushes them aside, so that no state hides
//! another one.

use model::{Position, State, StateKind, Workflow};

use crate::levels::{find, level_mut, parent_of};

const NODE_WIDTH: f64 = 150.0;
const NODE_HEIGHT: f64 = 54.0;
const INITIAL_SIZE: f64 = 20.0;
/// The height of the header of a box.
pub(crate) const BOX_HEADER: f64 = 34.0;
/// The space between the children of a box and its right and bottom borders.
const BOX_MARGIN: f64 = 24.0;
/// The space kept between a placed state and the others.
const GAP: f64 = 16.0;
/// The distance between two free spots tried in a row, and between two rows.
const COLUMN_STEP: f64 = NODE_WIDTH + 40.0;
const ROW_STEP: f64 = NODE_HEIGHT + 46.0;
const COLUMNS: u32 = 4;

/// The first free spot tried at the top level.
const TOP_LEVEL_ORIGIN: Position = Position { x: 40.0, y: 40.0 };
/// The first free spot tried in a box: right of its Initial step, under its header.
const BOX_ORIGIN: Position = Position {
    x: 60.0,
    y: BOX_HEADER + 10.0,
};
/// The place of the Initial step of a box, level with the middle of the first spot.
pub(crate) const BOX_INITIAL: Position = Position {
    x: 20.0,
    y: BOX_ORIGIN.y + (NODE_HEIGHT - INITIAL_SIZE) / 2.0,
};

#[derive(Debug, Clone, Copy)]
struct Rect {
    x: f64,
    y: f64,
    width: f64,
    height: f64,
}

impl Rect {
    fn at(position: Position, (width, height): (f64, f64)) -> Self {
        Self {
            x: position.x,
            y: position.y,
            width,
            height,
        }
    }

    fn of(state: &State) -> Self {
        Self::at(state.position, size(state))
    }

    /// Whether the two rectangles, this one grown by `gap` on every side, overlap.
    fn overlaps(&self, other: &Rect, gap: f64) -> bool {
        self.x - gap < other.x + other.width
            && other.x < self.x + self.width + gap
            && self.y - gap < other.y + other.height
            && other.y < self.y + self.height + gap
    }
}

/// The size of the element of a state drawn expanded: a circle, a node, or a box that fits its children.
fn size(state: &State) -> (f64, f64) {
    if state.kind == StateKind::Initial {
        return (INITIAL_SIZE, INITIAL_SIZE);
    }
    if state.children.is_empty() {
        return (NODE_WIDTH, NODE_HEIGHT);
    }
    let (right, bottom) =
        state
            .children
            .iter()
            .map(Rect::of)
            .fold((0.0_f64, 0.0_f64), |(right, bottom), rect| {
                (
                    right.max(rect.x + rect.width),
                    bottom.max(rect.y + rect.height),
                )
            });
    (
        NODE_WIDTH.max(right + BOX_MARGIN),
        (BOX_HEADER + NODE_HEIGHT).max(bottom + BOX_MARGIN),
    )
}

/// The first spot of the level, row by row, where `state` overlaps none of `others`.
pub(crate) fn free_spot<'a>(
    others: impl Iterator<Item = &'a State> + Clone,
    state: &State,
    top_level: bool,
) -> Position {
    let origin = if top_level {
        TOP_LEVEL_ORIGIN
    } else {
        BOX_ORIGIN
    };
    let state_size = size(state);
    (0..)
        .flat_map(|row| (0..COLUMNS).map(move |column| (row, column)))
        .map(|(row, column)| Position {
            x: origin.x + f64::from(column) * COLUMN_STEP,
            y: origin.y + f64::from(row) * ROW_STEP,
        })
        .find(|&spot| {
            let rect = Rect::at(spot, state_size);
            others
                .clone()
                .all(|other| !rect.overlaps(&Rect::of(other), GAP))
        })
        .expect("an endless list of spots has a free one")
}

/// After the box `id` changed, pushes aside the siblings it now covers, then does the same for every box that
/// holds it, up to the top level.
pub(crate) fn make_room(workflow: &mut Workflow, id: &str) {
    let mut current = Some(id.to_string());
    while let Some(box_id) = current {
        let parent = parent_of(&workflow.states, &box_id).flatten();
        let Some(rect) = find(&workflow.states, &box_id).map(Rect::of) else {
            return;
        };
        if let Some(level) = level_mut(workflow, parent.as_deref()) {
            push_aside(level, &box_id, rect, parent.is_none());
        }
        current = parent;
    }
}

/// Moves every state of `level` that overlaps the rectangle of `box_id` to a free spot of the level.
fn push_aside(level: &mut [State], box_id: &str, rect: Rect, top_level: bool) {
    for index in 0..level.len() {
        if level[index].id == box_id || !rect.overlaps(&Rect::of(&level[index]), 0.0) {
            continue;
        }
        let spot = free_spot(
            level.iter().filter(|other| other.id != level[index].id),
            &level[index],
            top_level,
        );
        level[index].position = spot;
    }
}
