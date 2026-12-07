//! The geometry of the workflow graph of the UI (`src/graphLayout.ts`), to check that states do not overlap.
#![allow(dead_code)]

use model::{State, StateKind};

const NODE_WIDTH: f64 = 150.0;
const NODE_HEIGHT: f64 = 54.0;
const INITIAL_SIZE: f64 = 20.0;
const BOX_HEADER: f64 = 34.0;
const BOX_MARGIN: f64 = 24.0;

/// The width and height of the element of a state drawn expanded: a circle, a node or a box around its children.
fn size(state: &State) -> (f64, f64) {
    if state.kind == StateKind::Initial {
        return (INITIAL_SIZE, INITIAL_SIZE);
    }
    if state.children.is_empty() {
        return (NODE_WIDTH, NODE_HEIGHT);
    }
    let (right, bottom) = state
        .children
        .iter()
        .map(|child| {
            let (width, height) = size(child);
            (child.position.x + width, child.position.y + height)
        })
        .fold((0.0_f64, 0.0_f64), |(r, b), (x, y)| (r.max(x), b.max(y)));
    (
        NODE_WIDTH.max(right + BOX_MARGIN),
        (BOX_HEADER + NODE_HEIGHT).max(bottom + BOX_MARGIN),
    )
}

fn overlap(first: &State, second: &State) -> bool {
    let (first_width, first_height) = size(first);
    let (second_width, second_height) = size(second);
    first.position.x < second.position.x + second_width
        && second.position.x < first.position.x + first_width
        && first.position.y < second.position.y + second_height
        && second.position.y < first.position.y + first_height
}

/// The names of the pairs of states of `level` whose elements overlap, at this level and inside every box.
pub fn overlapping(level: &[State]) -> Vec<(String, String)> {
    let mut pairs = Vec::new();
    for (index, first) in level.iter().enumerate() {
        for second in &level[index + 1..] {
            if overlap(first, second) {
                pairs.push((first.name.clone(), second.name.clone()));
            }
        }
        pairs.extend(overlapping(&first.children));
    }
    pairs
}

/// Whether every child of `state` lies under the header of its box, with no negative coordinate.
pub fn inside_box(state: &State) -> bool {
    state
        .children
        .iter()
        .all(|child| child.position.x >= 0.0 && child.position.y >= BOX_HEADER)
}

/// The rectangle of the element of a state: x, y, width, height.
fn rect(state: &State) -> (f64, f64, f64, f64) {
    let (width, height) = size(state);
    (state.position.x, state.position.y, width, height)
}

/// The space between two rectangles along x and along y; negative when they overlap along that axis.
pub fn gaps(first: &State, second: &State) -> (f64, f64) {
    let (x1, y1, w1, h1) = rect(first);
    let (x2, y2, w2, h2) = rect(second);
    (
        (x2 - (x1 + w1)).max(x1 - (x2 + w2)),
        (y2 - (y1 + h1)).max(y1 - (y2 + h2)),
    )
}

/// The room an arrow needs between two states to show its head and a label such as "plan.ready": side by side,
/// or one over the other.
pub const READABLE_GAP_X: f64 = 90.0;
pub const READABLE_GAP_Y: f64 = 50.0;

/// The names of the pairs of states of `level`, at this level and inside every box, with no room for a readable
/// arrow and label between them. The Initial steps are left out: their arrow has no label.
pub fn too_close(level: &[State]) -> Vec<(String, String)> {
    let mut pairs = Vec::new();
    let steps: Vec<&State> = level
        .iter()
        .filter(|state| state.kind != StateKind::Initial)
        .collect();
    for (index, first) in steps.iter().enumerate() {
        for second in &steps[index + 1..] {
            let (gap_x, gap_y) = gaps(first, second);
            if gap_x < READABLE_GAP_X && gap_y < READABLE_GAP_Y {
                pairs.push((first.name.clone(), second.name.clone()));
            }
        }
    }
    for state in level {
        pairs.extend(too_close(&state.children));
    }
    pairs
}

/// Why the Initial step of `level` is not placed left of its first step, level with it, with no other state on
/// it or on the way of its arrow; `None` when it is.
pub fn misplaced_initial(level: &[State]) -> Option<String> {
    let initial = level
        .iter()
        .find(|state| state.kind == StateKind::Initial)?;
    let target = &initial.transitions.first()?.target;
    let first = level.iter().find(|state| &state.id == target)?;
    let (ix, iy, iw, ih) = rect(initial);
    let (fx, fy, _, fh) = rect(first);
    let center_y = iy + ih / 2.0;
    if ix + iw > fx || center_y < fy || center_y > fy + fh {
        return Some(format!(
            "the Initial step at {:?} is not left of and level with its first step {} at {:?}",
            initial.position, first.name, first.position
        ));
    }
    // The way of the arrow: from the left border of the circle to the left border of the first step.
    let blocking = level.iter().find(|other| {
        let (ox, oy, ow, oh) = rect(other);
        other.id != initial.id
            && other.id != first.id
            && ox < fx
            && ix < ox + ow
            && oy < iy + ih
            && iy < oy + oh
    });
    blocking.map(|other| {
        format!(
            "{} at {:?} lies on the Initial step or its arrow to {}",
            other.name, other.position, first.name
        )
    })
}
