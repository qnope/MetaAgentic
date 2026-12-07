//! The geometry of the workflow graph of the UI (`src/graphLayout.ts`), to check that states do not overlap.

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
