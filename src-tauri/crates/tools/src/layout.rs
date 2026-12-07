//! The places of the states in the graph of the UI (`src/graphLayout.ts`): a state that enters a level without a
//! position gets a free spot with room for a readable arrow to its neighbors, a box that grows over its siblings
//! pushes them aside, and the Initial step of a level sits left of its first step, so that no state hides
//! another one or an arrow.

use model::{Position, State, StateKind, Workflow};

use crate::levels::{find, level_mut, parent_of};

const NODE_WIDTH: f64 = 150.0;
const NODE_HEIGHT: f64 = 54.0;
const INITIAL_SIZE: f64 = 20.0;
/// The height of the header of a box.
pub(crate) const BOX_HEADER: f64 = 34.0;
/// The space between the children of a box and its right and bottom borders.
const BOX_MARGIN: f64 = 24.0;
/// The space kept between a placed state and the others, side by side and one over the other: room for an arrow
/// with its head and a label such as "plan.ready".
const SPACING_X: f64 = 100.0;
const SPACING_Y: f64 = 60.0;
/// The distance between two free spots tried in a row, and between two rows.
const COLUMN_STEP: f64 = NODE_WIDTH + SPACING_X;
const ROW_STEP: f64 = NODE_HEIGHT + SPACING_Y;
const COLUMNS: u32 = 4;
/// The length of the arrow from an Initial step to its first step.
const INITIAL_ARROW: f64 = 30.0;
/// The space kept between an Initial step, or its arrow, and the other states.
const INITIAL_CLEARANCE: f64 = 10.0;

/// The first free spot tried at the top level, with room for the Initial step on its left.
const TOP_LEVEL_ORIGIN: Position = Position {
    x: 30.0 + INITIAL_SIZE + INITIAL_ARROW,
    y: 40.0,
};
/// The first free spot tried in a box: under its header, with room for the Initial step on its left.
const BOX_ORIGIN: Position = Position {
    x: 20.0 + INITIAL_SIZE + INITIAL_ARROW,
    y: BOX_HEADER + 10.0,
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

    /// Whether the two rectangles, this one grown by `gap_x` on its left and right and by `gap_y` on its top
    /// and bottom, overlap.
    fn overlaps(&self, other: &Rect, gap_x: f64, gap_y: f64) -> bool {
        self.x - gap_x < other.x + other.width
            && other.x < self.x + self.width + gap_x
            && self.y - gap_y < other.y + other.height
            && other.y < self.y + self.height + gap_y
    }

    /// Whether the two rectangles are too close for a readable arrow between them.
    fn crowds(&self, other: &Rect) -> bool {
        self.overlaps(other, SPACING_X, SPACING_Y)
    }

    /// The smallest rectangle that holds both.
    fn union(&self, other: &Rect) -> Rect {
        let x = self.x.min(other.x);
        let y = self.y.min(other.y);
        Rect {
            x,
            y,
            width: (self.x + self.width).max(other.x + other.width) - x,
            height: (self.y + self.height).max(other.y + other.height) - y,
        }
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
            others.clone().all(|other| !rect.crowds(&Rect::of(other)))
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

/// Moves every state of `level` too close to the rectangle of `box_id` to a free spot of the level, then puts
/// the Initial step back left of its first step if one of them moved.
fn push_aside(level: &mut [State], box_id: &str, rect: Rect, top_level: bool) {
    let mut moved = false;
    for index in 0..level.len() {
        let state = &level[index];
        if state.id == box_id || state.kind == StateKind::Initial || !rect.crowds(&Rect::of(state))
        {
            continue;
        }
        let spot = free_spot(
            level.iter().filter(|other| other.id != state.id),
            state,
            top_level,
        );
        level[index].position = spot;
        moved = true;
    }
    let initial_covered = level
        .iter()
        .any(|state| state.kind == StateKind::Initial && rect.overlaps(&Rect::of(state), 0.0, 0.0));
    if moved || initial_covered {
        place_initial(level, top_level);
    }
}

/// Puts the Initial step of `level` on a free spot left of its first step, level with its middle, so that
/// neither it nor its arrow lies on another state; above or under the first step when the left side is taken,
/// and on any free spot of the level when every side is.
pub(crate) fn place_initial(level: &mut [State], top_level: bool) {
    let Some(index) = level
        .iter()
        .position(|state| state.kind == StateKind::Initial)
    else {
        return;
    };
    let Some(target) = level[index]
        .transitions
        .first()
        .map(|transition| &transition.target)
    else {
        return;
    };
    let Some(first) = level.iter().find(|state| &state.id == target).map(Rect::of) else {
        return;
    };
    let others: Vec<Rect> = level
        .iter()
        .filter(|state| &state.id != target && state.kind != StateKind::Initial)
        .map(Rect::of)
        .collect();
    let top = if top_level { 0.0 } else { BOX_HEADER };
    let middle_x = first.x + (first.width - INITIAL_SIZE) / 2.0;
    let middle_y = first.y + (first.height - INITIAL_SIZE) / 2.0;
    let candidates = [
        Position {
            x: first.x - INITIAL_ARROW - INITIAL_SIZE,
            y: middle_y,
        },
        Position {
            x: middle_x,
            y: first.y - INITIAL_ARROW - INITIAL_SIZE,
        },
        Position {
            x: middle_x,
            y: first.y + first.height + INITIAL_ARROW,
        },
    ];
    let spot = candidates
        .into_iter()
        .find(|spot| {
            let way = initial_way(*spot, &first);
            spot.x >= 0.0
                && spot.y >= top
                && others
                    .iter()
                    .all(|other| !way.overlaps(other, INITIAL_CLEARANCE, INITIAL_CLEARANCE))
        })
        .unwrap_or_else(|| {
            free_spot(
                level
                    .iter()
                    .filter(|state| state.kind != StateKind::Initial),
                &level[index],
                top_level,
            )
        });
    level[index].position = spot;
}

/// The place of an Initial step at `spot` and of its arrow to the first step `first`: from the circle to the
/// border of the first step that faces it.
fn initial_way(spot: Position, first: &Rect) -> Rect {
    let circle = Rect::at(spot, (INITIAL_SIZE, INITIAL_SIZE));
    let contact = Position {
        x: spot.x.clamp(first.x, first.x + first.width - INITIAL_SIZE),
        y: spot.y.clamp(first.y, first.y + first.height - INITIAL_SIZE),
    };
    circle.union(&Rect::at(contact, (INITIAL_SIZE, INITIAL_SIZE)))
}
