//! The geometry of the workflow graph of the UI (`src/graphLayout.ts`), to check that states do not overlap.
#![allow(dead_code)]

use model::{State, StateKind};

const NODE_WIDTH: f64 = 150.0;
const NODE_HEIGHT: f64 = 54.0;
const INITIAL_SIZE: f64 = 20.0;
const BOX_HEADER: f64 = 34.0;
const BOX_MARGIN: f64 = 24.0;

/// The width and height of the element of a state: a circle, a node (also a collapsed box) or a box around its
/// children.
fn size(state: &State) -> (f64, f64) {
    if state.kind == StateKind::Initial {
        return (INITIAL_SIZE, INITIAL_SIZE);
    }
    if state.children.is_empty() || state.collapsed {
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
pub fn rect(state: &State) -> (f64, f64, f64, f64) {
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

type Point = (f64, f64);

fn center((x, y, width, height): (f64, f64, f64, f64)) -> Point {
    (x + width / 2.0, y + height / 2.0)
}

/// The point where the line from the center of `rect` towards (dx, dy) leaves it, as `clip` of the UI.
fn border((x, y, width, height): (f64, f64, f64, f64), dx: f64, dy: f64) -> Point {
    let t = (if dx == 0.0 {
        f64::INFINITY
    } else {
        width / 2.0 / dx.abs()
    })
    .min(if dy == 0.0 {
        f64::INFINITY
    } else {
        height / 2.0 / dy.abs()
    });
    let (cx, cy) = center((x, y, width, height));
    (cx + dx * t, cy + dy * t)
}

fn inside((px, py): Point, (x, y, width, height): (f64, f64, f64, f64)) -> bool {
    px > x && px < x + width && py > y && py < y + height
}

/// Whether the segment from `a` to `b` runs through the rectangle.
fn crosses_rect(a: Point, b: Point, rect: (f64, f64, f64, f64)) -> bool {
    (0..=200).any(|step| {
        let t = f64::from(step) / 200.0;
        inside((a.0 + (b.0 - a.0) * t, a.1 + (b.1 - a.1) * t), rect)
    })
}

fn orientation(a: Point, b: Point, c: Point) -> f64 {
    (b.0 - a.0) * (c.1 - a.1) - (b.1 - a.1) * (c.0 - a.0)
}

/// Whether the two segments cross each other.
fn crosses_segment(a: Point, b: Point, c: Point, d: Point) -> bool {
    orientation(a, b, c) * orientation(a, b, d) < 0.0
        && orientation(c, d, a) * orientation(c, d, b) < 0.0
}

/// The arrow of a transition of a level drawn straight, as the UI draws it: from the border of its source to the
/// border of its target, with its label `<event>` or `<event> [<cond>]` on a background around its middle.
struct Arrow {
    name: String,
    target: String,
    start: Point,
    end: Point,
    label: (f64, f64, f64, f64),
}

fn arrows(level: &[State]) -> Vec<Arrow> {
    level
        .iter()
        .filter(|source| source.kind != StateKind::Initial)
        .flat_map(|source| {
            source.transitions.iter().filter_map(move |transition| {
                let target = level.iter().find(|state| state.id == transition.target)?;
                let (from, to) = (rect(source), rect(target));
                let ((ax, ay), (bx, by)) = (center(from), center(to));
                let start = border(from, bx - ax, by - ay);
                let end = border(to, ax - bx, ay - by);
                let text = if transition.cond.is_empty() {
                    transition.event.clone()
                } else {
                    format!("{} [{}]", transition.event, transition.cond)
                };
                let width = text.chars().count() as f64 * 6.2 + 8.0;
                let middle = ((start.0 + end.0) / 2.0, (start.1 + end.1) / 2.0);
                Some(Arrow {
                    name: format!("{} -> {} \"{text}\"", source.name, target.name),
                    target: target.id.clone(),
                    start,
                    end,
                    label: (middle.0 - width / 2.0, middle.1 - 8.0, width, 16.0),
                })
            })
        })
        .collect()
}

/// Why the Initial step of `level` or its arrow lies on another arrow of the level or on its label, or ends on
/// the same point of the first step as another arrow; empty when it does not.
pub fn initial_on_arrows(level: &[State]) -> Vec<String> {
    let Some(initial) = level.iter().find(|state| state.kind == StateKind::Initial) else {
        return vec![];
    };
    let Some(first) = initial
        .transitions
        .first()
        .and_then(|transition| level.iter().find(|state| state.id == transition.target))
    else {
        return vec![];
    };
    let circle = rect(initial);
    let (cx, cy) = center(circle);
    let (fx, fy) = center(rect(first));
    let end = border(rect(first), cx - fx, cy - fy);
    let mut conflicts = Vec::new();
    for arrow in arrows(level) {
        if crosses_rect(arrow.start, arrow.end, circle) {
            conflicts.push(format!(
                "the arrow {} runs through the Initial step",
                arrow.name
            ));
        }
        let (lx, ly, lw, lh) = arrow.label;
        let (ix, iy, iw, ih) = circle;
        let circle_on_label = ix < lx + lw && lx < ix + iw && iy < ly + lh && ly < iy + ih;
        if circle_on_label || crosses_rect((cx, cy), end, arrow.label) {
            conflicts.push(format!(
                "the Initial step or its arrow lies on the label of {}",
                arrow.name
            ));
        }
        if crosses_segment((cx, cy), end, arrow.start, arrow.end) {
            conflicts.push(format!(
                "the arrow of the Initial step crosses the arrow {}",
                arrow.name
            ));
        }
        let (ex, ey) = arrow.end;
        if arrow.target == first.id && (ex - end.0).hypot(ey - end.1) < 16.0 {
            conflicts.push(format!(
                "the arrow of the Initial step ends where the arrow {} ends",
                arrow.name
            ));
        }
    }
    conflicts
}
