//! The places of the states in the graph of the UI (`src/graphLayout.ts`): a state that enters a level without a
//! position gets a free spot with room for a readable arrow to its neighbors, near the top-left corner so that
//! it shows without scrolling; a box that grows over its siblings pushes them aside, just next to it, and pulls
//! them back when it shrinks again; the Initial step of a level sits left of its first step. So no state hides
//! another one or an arrow, and the graph stays compact.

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
/// The spots of a row: the first ones tried fit in a graph view of 800 px, the width of the graph column of the
/// UI in a small window.
const COLUMNS: u32 = 3;
/// How far from the spacing a state can be and still count as placed right next to a box.
const NEXT_TO: f64 = 0.5;
/// The length of the arrow from an Initial step to its first step.
const INITIAL_ARROW: f64 = 30.0;
/// How close to a box that opens a state can be and stay where it is: closer, the box covers it.
const IN_THE_WAY: f64 = 20.0;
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

    fn right(&self) -> f64 {
        self.x + self.width
    }

    fn bottom(&self) -> f64 {
        self.y + self.height
    }

    /// Whether this rectangle lies right of `other`, at the spacing, in the band where it would crowd it.
    fn is_right_next_to(&self, other: &Rect) -> bool {
        (self.x - (other.right() + SPACING_X)).abs() < NEXT_TO
            && self.y < other.bottom() + SPACING_Y
            && other.y - SPACING_Y < self.bottom()
    }

    /// Whether this rectangle lies under `other`, at the spacing, in the band where it would crowd it.
    fn is_under(&self, other: &Rect) -> bool {
        (self.y - (other.bottom() + SPACING_Y)).abs() < NEXT_TO
            && self.x < other.right() + SPACING_X
            && other.x - SPACING_X < self.right()
    }

    /// Whether this rectangle, once `old`, grew towards `other`: it is nearer to it, or it grew while it already
    /// overlapped it. A rectangle that only shrank comes closer to nothing.
    fn came_closer(&self, old: &Rect, other: &Rect) -> bool {
        let within_old = old.x <= self.x
            && old.y <= self.y
            && self.right() <= old.right()
            && self.bottom() <= old.bottom();
        let before = old.distance_to(other);
        !within_old && (before == 0.0 || self.distance_to(other) < before)
    }

    /// The length of the shortest line between the two rectangles; 0 when they overlap.
    fn distance_to(&self, other: &Rect) -> f64 {
        let dx = (other.x - self.right())
            .max(self.x - other.right())
            .max(0.0);
        let dy = (other.y - self.bottom())
            .max(self.y - other.bottom())
            .max(0.0);
        dx.hypot(dy)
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
    if state.children.is_empty() || state.collapsed {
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

/// The rectangles of a box and of every box that holds it, from the inside out, taken before a change of its
/// content, so that the change makes room around the boxes that grow and gives it back around those that shrink.
pub(crate) struct Boxes {
    rects: Vec<(String, Rect)>,
    /// Whether the change expands a collapsed box: it then opens in place and pushes aside only the states it
    /// covers, not those already near it, such as the neighbors that "Arrange" put at its spacing.
    opening: bool,
}

impl Boxes {
    /// The same boxes, for the expansion of the innermost one.
    pub(crate) fn opening(self) -> Self {
        Self {
            opening: true,
            ..self
        }
    }
}

/// The rectangles of the box `id` and of every box that holds it, as they are now.
pub(crate) fn boxes_around(workflow: &Workflow, id: &str) -> Boxes {
    let mut rects = Vec::new();
    let mut current = Some(id.to_string());
    while let Some(box_id) = current {
        let Some(state) = find(&workflow.states, &box_id) else {
            break;
        };
        rects.push((box_id.clone(), Rect::of(state)));
        current = parent_of(&workflow.states, &box_id).flatten();
    }
    Boxes {
        rects,
        opening: false,
    }
}

/// After a change of the content of the boxes `before`, from the inside out: pushes aside the siblings that a growing
/// box now crowds (or covers, for a box that opens), and pulls back next to a box that shrank the siblings it
/// had pushed aside; then puts the Initial step of the level back left of its first step if the box covers it,
/// or if its first step moved, or if a moved state lies on it or on its arrow.
pub(crate) fn make_room(workflow: &mut Workflow, before: &Boxes) {
    let (gap_x, gap_y) = if before.opening {
        (IN_THE_WAY, IN_THE_WAY)
    } else {
        (SPACING_X, SPACING_Y)
    };
    for (box_id, old) in &before.rects {
        let parent = parent_of(&workflow.states, box_id).flatten();
        let Some(new) = find(&workflow.states, box_id).map(Rect::of) else {
            return;
        };
        let top_level = parent.is_none();
        let Some(level) = level_mut(workflow, parent.as_deref()) else {
            return;
        };
        let mut moved = push_aside(level, box_id, (*old, new), (gap_x, gap_y), top_level);
        moved.extend(pull_back(level, box_id, *old, new));
        let initial_covered = level.iter().any(|state| {
            state.kind == StateKind::Initial && new.overlaps(&Rect::of(state), 0.0, 0.0)
        });
        if initial_covered || initial_disturbed(level, &moved) {
            place_initial(level, top_level);
        }
    }
}

/// Whether the states `moved` of `level` took the first step of its Initial step away, or now lie on the
/// Initial step or on the way of its arrow. An Initial step left alone stays where it is.
fn initial_disturbed(level: &[State], moved: &[String]) -> bool {
    let Some(initial) = level.iter().find(|state| state.kind == StateKind::Initial) else {
        return false;
    };
    let Some(target) = initial
        .transitions
        .first()
        .map(|transition| &transition.target)
    else {
        return false;
    };
    if moved.contains(target) {
        return true;
    }
    let Some(first) = level.iter().find(|state| &state.id == target).map(Rect::of) else {
        return false;
    };
    let way = initial_way(initial.position, &first);
    level
        .iter()
        .filter(|state| moved.contains(&state.id))
        .any(|state| way.overlaps(&Rect::of(state), INITIAL_CLEARANCE, INITIAL_CLEARANCE))
}

/// The rectangles of the states of `level` that the state at `index` must not crowd: every other one but the
/// Initial step, which is placed again after the others.
fn obstacles(level: &[State], index: usize) -> impl Iterator<Item = Rect> + '_ {
    level
        .iter()
        .enumerate()
        .filter(move |(other, state)| *other != index && state.kind != StateKind::Initial)
        .map(|(_, state)| Rect::of(state))
}

fn distance(a: Position, b: Position) -> f64 {
    (a.x - b.x).hypot(a.y - b.y)
}

/// Moves every state of `level` closer than `gap_x` and `gap_y` to the rectangle `rect` of `box_id`, that the
/// box came closer to since `old`, just next to `rect`, right of it or under it, whichever free spot is nearer,
/// else to a free spot of the level. A state the box did not come closer to stays where it is, such as the
/// neighbors that "Arrange" put nearer than the spacing to a box that collapses. Returns the ids of the states
/// moved.
fn push_aside(
    level: &mut [State],
    box_id: &str,
    (old, rect): (Rect, Rect),
    (gap_x, gap_y): (f64, f64),
    top_level: bool,
) -> Vec<String> {
    let mut moved = Vec::new();
    for index in 0..level.len() {
        let state = &level[index];
        let place = Rect::of(state);
        if state.id == box_id
            || state.kind == StateKind::Initial
            || !rect.overlaps(&place, gap_x, gap_y)
            || !rect.came_closer(&old, &place)
        {
            continue;
        }
        let from = state.position;
        let next_to_box = [
            Position {
                x: rect.right() + SPACING_X,
                y: from.y,
            },
            Position {
                x: from.x,
                y: rect.bottom() + SPACING_Y,
            },
        ];
        let spot = next_to_box
            .into_iter()
            .filter(|spot| {
                let place = Rect::at(*spot, size(state));
                obstacles(level, index).all(|other| !place.crowds(&other))
            })
            .min_by(|a, b| distance(from, *a).total_cmp(&distance(from, *b)))
            .unwrap_or_else(|| {
                free_spot(
                    level.iter().filter(|other| other.id != state.id),
                    state,
                    top_level,
                )
            });
        moved.push(level[index].id.clone());
        level[index].position = spot;
    }
    moved
}

/// Pulls back the states of `level` that the box `box_id`, which shrank from `old` to `new`, had pushed aside,
/// the nearest to the box first: each one right next to `old` slides left, and each one under it slides up,
/// until it comes next to another state or to `new` (up to the top of `new`). Returns the ids of the states
/// moved.
fn pull_back(level: &mut [State], box_id: &str, old: Rect, new: Rect) -> Vec<String> {
    let shrank_x = new.right() < old.right();
    let shrank_y = new.bottom() < old.bottom();
    if !shrank_x && !shrank_y {
        return Vec::new();
    }
    let mut order: Vec<usize> = (0..level.len())
        .filter(|&index| level[index].id != box_id && level[index].kind != StateKind::Initial)
        .collect();
    order.sort_by(|&a, &b| {
        new.distance_to(&Rect::of(&level[a]))
            .total_cmp(&new.distance_to(&Rect::of(&level[b])))
    });
    let mut moved = Vec::new();
    for index in order {
        let rect = Rect::of(&level[index]);
        let spot = if shrank_x && rect.is_right_next_to(&old) {
            let x = obstacles(level, index)
                .filter(|other| {
                    other.right() <= rect.x
                        && other.y - SPACING_Y < rect.bottom()
                        && rect.y < other.bottom() + SPACING_Y
                })
                .map(|other| other.right() + SPACING_X)
                .fold(new.right() + SPACING_X, f64::max);
            Position { x, y: rect.y }
        } else if shrank_y && rect.is_under(&old) {
            let y = obstacles(level, index)
                .filter(|other| {
                    other.bottom() <= rect.y
                        && other.x - SPACING_X < rect.right()
                        && rect.x < other.right() + SPACING_X
                })
                .map(|other| other.bottom() + SPACING_Y)
                .fold(new.y, f64::max);
            // Once up, it also slides left next to the state that now lies on its left, if any.
            let risen = Rect { y, ..rect };
            let x = obstacles(level, index)
                .filter(|other| {
                    other.right() <= rect.x
                        && other.y - SPACING_Y < risen.bottom()
                        && risen.y < other.bottom() + SPACING_Y
                })
                .map(|other| other.right() + SPACING_X)
                .fold(f64::NEG_INFINITY, f64::max);
            Position {
                x: if x.is_finite() { x.min(rect.x) } else { rect.x },
                y,
            }
        } else {
            continue;
        };
        if spot.x < rect.x || spot.y < rect.y {
            level[index].position = spot;
            moved.push(level[index].id.clone());
        }
    }
    moved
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
    let arrows = arrows(level);
    let (above, below) = (
        first.y - INITIAL_ARROW - INITIAL_SIZE,
        first.y + first.height + INITIAL_ARROW,
    );
    let left = first.x - INITIAL_ARROW - INITIAL_SIZE;
    // Left of the first step, level with it, then above, under, and the corners, ever farther.
    let candidates = [0.0, 1.0, 2.0].into_iter().flat_map(|more| {
        let (dx, dy) = (more * 40.0, more * 40.0);
        [
            Position {
                x: left - dx,
                y: middle_y,
            },
            Position {
                x: middle_x,
                y: above - dy,
            },
            Position {
                x: middle_x,
                y: below + dy,
            },
            Position {
                x: left - dx,
                y: above - dy,
            },
            Position {
                x: left - dx,
                y: below + dy,
            },
        ]
    });
    let spot = candidates
        .into_iter()
        .find(|spot| {
            let way = initial_way(*spot, &first);
            spot.x >= 0.0
                && spot.y >= top
                && others
                    .iter()
                    .all(|other| !way.overlaps(other, INITIAL_CLEARANCE, INITIAL_CLEARANCE))
                && !arrows
                    .iter()
                    .any(|arrow| arrow.hit_by_initial(*spot, target, &first))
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

type Point = (f64, f64);

/// The arrow of a transition between two states of a level, drawn straight from the border of its source to the
/// border of its target, with its label around its middle.
struct Arrow {
    target: String,
    start: Point,
    end: Point,
    label: Rect,
}

fn center(rect: &Rect) -> Point {
    (rect.x + rect.width / 2.0, rect.y + rect.height / 2.0)
}

/// Where the line from the center of `rect` towards (dx, dy) leaves it.
fn border(rect: &Rect, dx: f64, dy: f64) -> Point {
    let reach = |half: f64, delta: f64| {
        if delta == 0.0 {
            f64::INFINITY
        } else {
            half / delta.abs()
        }
    };
    let t = reach(rect.width / 2.0, dx).min(reach(rect.height / 2.0, dy));
    let (cx, cy) = center(rect);
    (cx + dx * t, cy + dy * t)
}

/// The width of a character of the label of an arrow, a little more than drawn.
const LABEL_CHAR: f64 = 6.5;
const LABEL_HEIGHT: f64 = 16.0;

fn arrows(level: &[State]) -> Vec<Arrow> {
    level
        .iter()
        .filter(|source| source.kind != StateKind::Initial)
        .flat_map(|source| {
            source.transitions.iter().filter_map(move |transition| {
                let target = level.iter().find(|state| state.id == transition.target)?;
                let (from, to) = (Rect::of(source), Rect::of(target));
                let ((ax, ay), (bx, by)) = (center(&from), center(&to));
                let start = border(&from, bx - ax, by - ay);
                let end = border(&to, ax - bx, ay - by);
                let text = transition.event.chars().count()
                    + if transition.cond.is_empty() {
                        0
                    } else {
                        transition.cond.chars().count() + 3
                    };
                let width = text as f64 * LABEL_CHAR + 8.0;
                let (mx, my) = ((start.0 + end.0) / 2.0, (start.1 + end.1) / 2.0);
                Some(Arrow {
                    target: target.id.clone(),
                    start,
                    end,
                    label: Rect {
                        x: mx - width / 2.0,
                        y: my - LABEL_HEIGHT / 2.0,
                        width,
                        height: LABEL_HEIGHT,
                    },
                })
            })
        })
        .collect()
}

fn orientation(a: Point, b: Point, c: Point) -> f64 {
    (b.0 - a.0) * (c.1 - a.1) - (b.1 - a.1) * (c.0 - a.0)
}

fn segments_cross(a: Point, b: Point, c: Point, d: Point) -> bool {
    orientation(a, b, c) * orientation(a, b, d) < 0.0
        && orientation(c, d, a) * orientation(c, d, b) < 0.0
}

/// Whether the segment from `a` to `b` runs through `rect`, grown by `gap`.
fn segment_hits(a: Point, b: Point, rect: &Rect, gap: f64) -> bool {
    (0..=100).any(|step| {
        let t = f64::from(step) / 100.0;
        let (x, y) = (a.0 + (b.0 - a.0) * t, a.1 + (b.1 - a.1) * t);
        x > rect.x - gap && x < rect.right() + gap && y > rect.y - gap && y < rect.bottom() + gap
    })
}

impl Arrow {
    /// Whether an Initial step at `spot`, with its arrow to `first`, lies on this arrow or its label, crosses
    /// it, or ends where it ends.
    fn hit_by_initial(&self, spot: Position, first_id: &str, first: &Rect) -> bool {
        let circle = Rect::at(spot, (INITIAL_SIZE, INITIAL_SIZE));
        let from = center(&circle);
        let (fx, fy) = center(first);
        let to = border(first, from.0 - fx, from.1 - fy);
        segment_hits(self.start, self.end, &circle, INITIAL_CLEARANCE / 2.0)
            || circle.overlaps(
                &self.label,
                INITIAL_CLEARANCE / 2.0,
                INITIAL_CLEARANCE / 2.0,
            )
            || segment_hits(from, to, &self.label, INITIAL_CLEARANCE / 2.0)
            || segments_cross(from, to, self.start, self.end)
            || (self.target == first_id && (self.end.0 - to.0).hypot(self.end.1 - to.1) < 24.0)
    }
}
