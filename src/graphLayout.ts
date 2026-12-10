// The geometry of the workflow graph.
// A position is the top-left corner of its element, relative to the box of the parent state
// (or to the canvas for the top level).
import type { State, Transition } from './types';

/** The size of a node. */
export const NW = 150;
export const NH = 54;
/** The diameter of the circle of an Initial step. */
export const INITIAL_SIZE = 20;
/** The height of the header of a box. */
export const BOX_HEADER = 34;
/** The space between the children of a box and its right and bottom borders. */
export const BOX_MARGIN = 24;
/** How far the arrows of two reverse transitions bend away from each other. */
export const REVERSE_BEND = 30;
/** How far apart the arrows of several transitions with the same source and target bend. */
export const PARALLEL_BEND = 40;
/** How far each card or frame of a stack is shifted from the one in front of it, and the cards behind the front one. */
export const STACK_SHIFT = 5;
export const STACK_DEPTH = [2, 1];

export interface Point {
  x: number;
  y: number;
}

export interface Size {
  width: number;
  height: number;
}

export type Rect = Point & Size;

/** The arrow of a transition, in the coordinates of its level. */
export interface Edge {
  from: string;
  idx: number;
  /** The SVG path of the arrow. */
  d: string;
  /** The center and the size of the label, with its background: on the middle of the curve. */
  lx: number;
  ly: number;
  lw: number;
  lh: number;
  /** Empty for the arrow of an Initial step. */
  label: string;
  initial: boolean;
  /** The rectangle holding the arrow and its label (not the empty label of the arrow of an Initial step). */
  bounds: Rect;
}

/** A state drawn as a box holding its child graph: it has children and is not collapsed. */
export function isBox(state: State): boolean {
  return state.children.length > 0 && !state.collapsed;
}

/**
 * The sizes of the states already computed during the current outermost call of `stateSize` or `levelEdges`: the
 * size of a box depends on the arrows of its children, which depend on the sizes of the children. Dropped at the
 * end of the call, as the states may change between two calls.
 */
let sizes: Map<State, Size> | null = null;

function withSizes<T>(compute: () => T): T {
  if (sizes) return compute();
  sizes = new Map();
  try {
    return compute();
  } finally {
    sizes = null;
  }
}

/**
 * The size of the element of a state: a circle, a node, or a box that fits its children, the badges of their
 * stacks, and the arrows between them with their labels, with a margin.
 */
export function stateSize(state: State): Size {
  return withSizes(() => {
    const known = sizes!.get(state);
    if (known) return known;
    const size = computeSize(state);
    sizes!.set(state, size);
    return size;
  });
}

function computeSize(state: State): Size {
  if (state.kind === 'initial') return { width: INITIAL_SIZE, height: INITIAL_SIZE };
  if (!isBox(state)) return { width: NW, height: NH };
  const arrows = levelEdges(state.children).map((edge) => edge.bounds);
  const right = Math.max(...state.children.map((child) => rightOf(child)), ...arrows.map((r) => r.x + r.width));
  const bottom = Math.max(
    ...state.children.map((child) => child.position.y + stateSize(child).height),
    ...arrows.map((r) => r.y + r.height),
  );
  return {
    width: Math.max(NW, right + BOX_MARGIN),
    height: Math.max(BOX_HEADER + NH, bottom + BOX_MARGIN),
  };
}

/** The rectangle of the element of a state, in the coordinates of its level. */
export function stateRect(state: State): Rect {
  return { ...state.position, ...stateSize(state) };
}

/**
 * The "for each" call of a sub-workflow state or of a state with children, whose items each open a child run at the
 * same time; null for any other state, drawn as a single node or box.
 */
export function parallelCall(state: State): string | null {
  const runsChildren = state.kind === 'subworkflow' || state.children.length > 0;
  return runsChildren && state.foreach ? state.foreach : null;
}

/** The space between the last card or frame of a stack and its badge, and the size of the 10 px text of the badge. */
const BADGE_GAP = 8;
const BADGE_ASCENT = 10;
const BADGE_HEIGHT = 13;
/** The baseline of the badge of a node (its middle) and of a box (its header). */
const NODE_BADGE_BASELINE = NH / 2 + 4;
const BOX_BADGE_BASELINE = 22;

/** The badge `∥ for each <call>` of a stack, right of its cards or frames, where the arrows of its top and bottom do not cross it. */
export interface Badge extends Rect {
  call: string;
  worktree: boolean;
  /** The baseline of its text, relative to the state. */
  baseline: number;
}

/** The badge of a stack, relative to its state; null for a state drawn as a single node or box. */
export function foreachBadge(state: State): Badge | null {
  const call = parallelCall(state);
  if (!call) return null;
  const worktree = Boolean(state.worktree);
  const text = `∥ for each ${call}${worktree ? ' · worktree' : ''}`;
  const baseline = isBox(state) ? BOX_BADGE_BASELINE : NODE_BADGE_BASELINE;
  return {
    x: stateSize(state).width + STACK_DEPTH[0] * STACK_SHIFT + BADGE_GAP,
    y: baseline - BADGE_ASCENT,
    width: text.length * SMALL_CHAR_WIDTH,
    height: BADGE_HEIGHT,
    call,
    worktree,
    baseline,
  };
}

/** The badge of a stack in the coordinates of its level; null for a state drawn as a single node or box. */
export function badgeRect(state: State): Rect | null {
  const badge = foreachBadge(state);
  return badge && { x: state.position.x + badge.x, y: state.position.y + badge.y, width: badge.width, height: badge.height };
}

/** The x of the right end of the element of a state, its badge included. */
export function rightOf(state: State): number {
  const badge = badgeRect(state);
  return Math.max(state.position.x + stateSize(state).width, badge ? badge.x + badge.width : -Infinity);
}

/** A name of more than 17 characters cut to 16 characters and "…". */
export function shortName(name: string): string {
  return name.length > 17 ? `${name.slice(0, 16)}…` : name;
}

/** A generous width of a character of the 11 px texts of a node, so that a text cut to fit never overflows. */
const SMALL_CHAR_WIDTH = 6.2;

/** The text cut with "…" so that it fits in `width` px at 11 px. */
export function fitText(text: string, width: number): string {
  const max = Math.floor(width / SMALL_CHAR_WIDTH);
  return text.length > max ? `${text.slice(0, max - 1)}…` : text;
}

/** The number of direct children, except the Initial and Final steps. */
export function innerCount(state: State): number {
  return state.children.filter((child) => child.kind !== 'initial' && child.kind !== 'final').length;
}

/** The height of the label of an arrow, and the space around its text. */
const LABEL_HEIGHT = 16;
const LABEL_PADDING = 4;
/** How far the middle of a curve lies inside the border of the label put beside it. */
const LABEL_INSET = 4;

/** The size of the label of an arrow with its background. */
export function labelSize(label: string): Size {
  return { width: label.length * SMALL_CHAR_WIDTH + 2 * LABEL_PADDING, height: LABEL_HEIGHT };
}

/** `<event>` or `<event> [<cond>]`. */
function transitionLabel(transition: Transition): string {
  return transition.cond ? `${transition.event} [${transition.cond}]` : transition.event;
}

/** The shape of an element that an arrow leaves or enters: a rectangle, or the circle of an Initial step. */
export interface Shape extends Rect {
  round?: boolean;
}

const centerOf = (shape: Shape): Point => ({ x: shape.x + shape.width / 2, y: shape.y + shape.height / 2 });

/** The point where the line from the center of `shape` towards (dx, dy) leaves the shape grown by `pad`. */
function clip(shape: Shape, dx: number, dy: number, pad: number): Point {
  const center = centerOf(shape);
  const t = shape.round
    ? (shape.width / 2 + pad) / (Math.hypot(dx, dy) || 1)
    : Math.min(
        dx ? (shape.width / 2 + pad) / Math.abs(dx) : Infinity,
        dy ? (shape.height / 2 + pad) / Math.abs(dy) : Infinity,
      );
  return { x: center.x + dx * t, y: center.y + dy * t };
}

/**
 * The center of a label of `size` on the middle `middle` of a curve bent towards `normal` (a unit vector). On a
 * straight line, the label is centered on it. On a curve, the label lies on the outer side, its border just past
 * the middle of the curve: moved sideways or up or down, whichever keeps it farther from the reverse curve.
 */
function labelCenter(middle: Point, normal: Point, bent: boolean, size: Size): Point {
  if (!bent) return middle;
  const across = { x: Math.abs(normal.x), y: Math.abs(normal.y) };
  const sideways = LABEL_INSET * across.x + (size.height / 2) * across.y;
  const upOrDown = LABEL_INSET * across.y + (size.width / 2) * across.x;
  return sideways <= upOrDown
    ? { x: middle.x + Math.sign(normal.x) * (size.width / 2 - LABEL_INSET), y: middle.y }
    : { x: middle.x, y: middle.y + Math.sign(normal.y) * (size.height / 2 - LABEL_INSET) };
}

/** How far a curve routed around a sibling keeps from it, and the step of the search of its bend. */
const CLEARANCE = 8;
const DETOUR_STEP = 8;
const DETOUR_LIMIT = 4000;
/** The number of points of a curve checked against the siblings in its way. */
const SAMPLES = 40;

interface Curve {
  p0: Point;
  control: Point;
  p2: Point;
  /** The unit vector across the line from `a` to `b`, to the side the curve bends to. */
  normal: Point;
  bent: boolean;
  label: Point;
}

/** The point of the curve at `t`, from 0 (its start) to 1 (its end). */
function pointAt({ p0, control, p2 }: Pick<Curve, 'p0' | 'control' | 'p2'>, t: number): Point {
  const u = 1 - t;
  return { x: u * u * p0.x + 2 * u * t * control.x + t * t * p2.x, y: u * u * p0.y + 2 * u * t * control.y + t * t * p2.y };
}

/** The rectangle of a label of `size` centered on `center`. */
const labelBox = (center: Point, size: Size): Rect => ({ x: center.x - size.width / 2, y: center.y - size.height / 2, ...size });

/** The curve from `a` to `b`, bent by `bend` px to the left of its direction, and the center of its label. */
function curve(a: Shape, b: Shape, bend: number, label: Size): Curve {
  const ca = centerOf(a);
  const cb = centerOf(b);
  const dx = cb.x - ca.x;
  const dy = cb.y - ca.y;
  const length = Math.hypot(dx, dy) || 1;
  const leave = clip(a, dx, dy, 0);
  const enter = clip(b, -dx, -dy, 0);
  const control = {
    x: (leave.x + enter.x) / 2 + (-dy / length) * bend,
    y: (leave.y + enter.y) / 2 + (dx / length) * bend,
  };
  const p0 = clip(a, control.x - ca.x, control.y - ca.y, 1);
  const p2 = clip(b, control.x - cb.x, control.y - cb.y, 5);
  const normal = { x: (-dy / length) * Math.sign(bend), y: (dx / length) * Math.sign(bend) };
  const bent = bend !== 0;
  return { p0, control, p2, normal, bent, label: labelCenter(pointAt({ p0, control, p2 }, 0.5), normal, bent, label) };
}

const grow = (rect: Rect, by: number): Rect => ({
  x: rect.x - by,
  y: rect.y - by,
  width: rect.width + 2 * by,
  height: rect.height + 2 * by,
});

const strictlyInside = (p: Point, r: Rect) => p.x > r.x && p.x < r.x + r.width && p.y > r.y && p.y < r.y + r.height;

const overlap = (a: Rect, b: Rect) =>
  a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;

/** Whether a point of the curve, its ends excluded, is inside one of the rectangles. */
function crosses(c: Curve, rects: Rect[]): boolean {
  for (let i = 1; i < SAMPLES; i++) {
    const point = pointAt(c, i / SAMPLES);
    if (rects.some((rect) => strictlyInside(point, rect))) return true;
  }
  return false;
}

/** The steps of `t` tried, away from the middle of the curve, for a label kept off the labels already placed. */
const LABEL_STEP = 0.05;
const LABEL_RANGE = 0.35;

/**
 * The center of the label of `size` on the curve: on its middle, else on the point nearest to it whose label overlaps
 * none of the `placed` labels and none of the `states`; on the middle when there is none.
 */
function placeLabel(c: Curve, size: Size, placed: Rect[], states: Rect[]): Point {
  const free = (center: Point) => {
    const box = labelBox(center, size);
    return !placed.some((other) => overlap(box, other)) && !states.some((rect) => overlap(box, rect));
  };
  if (!placed.some((other) => overlap(labelBox(c.label, size), other))) return c.label;
  for (let shift = LABEL_STEP; shift <= LABEL_RANGE + 1e-9; shift += LABEL_STEP) {
    for (const t of [0.5 + shift, 0.5 - shift]) {
      const center = labelCenter(pointAt(c, t), c.normal, c.bent, size);
      if (free(center)) return center;
    }
  }
  return c.label;
}

/**
 * The curve from `a` to `b` that goes around the `obstacles`: bent to the side that clears them all with the
 * smallest detour (only to the side of `bend` when it is not 0), with its label outside every state.
 */
function detour(a: Shape, b: Shape, bend: number, label: Size, obstacles: Rect[]): Curve | undefined {
  const grown = obstacles.map((rect) => grow(rect, CLEARANCE));
  const states = [...obstacles, a, b];
  let best: { amount: number; curve: Curve } | undefined;
  for (const side of bend ? [Math.sign(bend)] : [1, -1]) {
    for (let amount = Math.max(Math.abs(bend), DETOUR_STEP); amount <= DETOUR_LIMIT; amount += DETOUR_STEP) {
      const c = curve(a, b, side * amount, label);
      const box = labelBox(c.label, label);
      if (crosses(c, grown) || states.some((rect) => overlap(box, rect))) continue;
      if (!best || amount < best.amount) best = { amount, curve: c };
      break;
    }
  }
  return best?.curve;
}

/**
 * The curve from `a` to `b`, bent by `bend` px to the left of its direction, and the center of its label of
 * `label` size. Its control point is the middle of the straight line between the two borders, moved by `bend`:
 * it lies between the two shapes whatever their sizes, so that the curve leaves `a` and enters `b` through their
 * borders. When the curve crosses one of the `obstacles` (the other states of the level), it bends farther, around
 * them. When its label would cover one of the `placed` labels, it moves along the curve.
 */
export function edgeGeom(
  a: Shape,
  b: Shape,
  bend: number,
  label: Size = { width: 0, height: 0 },
  obstacles: Rect[] = [],
  placed: Rect[] = [],
): { d: string; lx: number; ly: number; curveBounds: Rect } {
  let c = curve(a, b, bend, label);
  if (crosses(c, obstacles)) c = detour(a, b, bend, label, obstacles) ?? c;
  const { p0, control, p2 } = c;
  const center = placeLabel(c, label, placed, [...obstacles, a, b]);
  return {
    d: `M${p0.x},${p0.y} Q${control.x},${control.y} ${p2.x},${p2.y}`,
    lx: center.x,
    ly: center.y,
    curveBounds: curveBounds(c),
  };
}

/** The smallest rectangle holding the quadratic curve: its ends and the point where it turns, on each axis. */
function curveBounds({ p0, control, p2 }: Curve): Rect {
  const extent = (a: number, c: number, b: number) => {
    const denominator = a - 2 * c + b;
    const t = denominator ? (a - c) / denominator : -1;
    const values = [a, b];
    if (t > 0 && t < 1) values.push((1 - t) * (1 - t) * a + 2 * (1 - t) * t * c + t * t * b);
    return [Math.min(...values), Math.max(...values)];
  };
  const [x0, x1] = extent(p0.x, control.x, p2.x);
  const [y0, y1] = extent(p0.y, control.y, p2.y);
  return { x: x0, y: y0, width: x1 - x0, height: y1 - y0 };
}

/** The smallest rectangle holding all the rectangles. */
function union(rects: Rect[]): Rect {
  const x = Math.min(...rects.map((r) => r.x));
  const y = Math.min(...rects.map((r) => r.y));
  return {
    x,
    y,
    width: Math.max(...rects.map((r) => r.x + r.width)) - x,
    height: Math.max(...rects.map((r) => r.y + r.height)) - y,
  };
}

/** The shape of the element of a state: the circle of an Initial step, else its rectangle. */
function stateShape(state: State, rects: Map<string, Rect>): Shape {
  return { ...rects.get(state.id)!, round: state.kind === 'initial' };
}

/**
 * The bend of the `rank`-th of `count` transitions from one state to another: the arrows of several such transitions
 * spread apart, on both sides of the straight line, or all on the side of their own direction when the reverse
 * transition exists.
 */
function bendOf(rank: number, count: number, reverse: boolean): number {
  return reverse ? REVERSE_BEND + rank * PARALLEL_BEND : (rank - (count - 1) / 2) * PARALLEL_BEND;
}

/** The key of the pair of states of a transition, the same in both directions. */
const pairKey = (a: string, b: string) => (a < b ? `${a}\n${b}` : `${b}\n${a}`);

/** The step by which the bend of an arrow grows until its label clears the labels of the other arrows. */
const SPREAD_STEP = 8;

/**
 * One arrow per transition of a level whose target is in the level, curved when the reverse transition exists, when
 * other transitions join the same source and target, or when another state of the level, or the badge of a stack, is
 * in its way. The labels of the arrows between the same two states are kept off each other: moved along their curve
 * when there is room, else on a curve bent farther, however close the two states are.
 */
export function levelEdges(level: State[]): Edge[] {
  return withSizes(() => {
    const byId = new Map(level.map((state) => [state.id, state]));
    const rects = new Map(level.map((state) => [state.id, stateRect(state)]));
    const badges = level.flatMap((state) => badgeRect(state) ?? []);
    const placed = new Map<string, Rect[]>();
    return level.flatMap((source) =>
      source.transitions.flatMap((transition, idx) => {
        const target = byId.get(transition.target);
        if (!target) return [];
        const reverse = target.transitions.some((back) => back.target === source.id);
        const parallel = source.transitions.filter((other) => other.target === target.id);
        const bend = bendOf(parallel.indexOf(transition), parallel.length, reverse);
        const initial = source.kind === 'initial';
        const label = initial ? '' : transitionLabel(transition);
        const size = labelSize(label);
        const obstacles = [
          ...level.filter((other) => other !== source && other !== target).map((other) => rects.get(other.id)!),
          ...badges,
        ];
        const pair = pairKey(source.id, target.id);
        const labels = placed.get(pair) ?? [];
        const shapes = [stateShape(source, rects), stateShape(target, rects)] as const;
        const geomAt = (extra: number) =>
          edgeGeom(...shapes, bend + (Math.sign(bend) || 1) * extra, size, obstacles, labels);
        const boxOf = (geom: { lx: number; ly: number }) => labelBox({ x: geom.lx, y: geom.ly }, size);
        const covers = (geom: { lx: number; ly: number }) => labels.some((other) => overlap(boxOf(geom), other));
        let geom = geomAt(0);
        for (let extra = SPREAD_STEP; covers(geom) && extra <= DETOUR_LIMIT; extra += SPREAD_STEP) geom = geomAt(extra);
        const { curveBounds, ...drawn } = geom;
        const box = boxOf(geom);
        placed.set(pair, [...labels, box]);
        const bounds = initial ? curveBounds : union([curveBounds, box]);
        return [{ from: source.id, idx, ...drawn, lw: size.width, lh: size.height, label, initial, bounds }];
      }),
    );
  });
}
