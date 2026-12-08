// The geometry of the workflow graph, as in `prototype/workflow-editor.html`.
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
}

/** A state drawn as a box holding its child graph: it has children and is not collapsed. */
export function isBox(state: State): boolean {
  return state.children.length > 0 && !state.collapsed;
}

/** The size of the element of a state: a circle, a node, or a box that fits its children with a margin. */
export function stateSize(state: State): Size {
  if (state.kind === 'initial') return { width: INITIAL_SIZE, height: INITIAL_SIZE };
  if (!isBox(state)) return { width: NW, height: NH };
  const right = Math.max(...state.children.map((child) => child.position.x + stateSize(child).width));
  const bottom = Math.max(...state.children.map((child) => child.position.y + stateSize(child).height));
  return {
    width: Math.max(NW, right + BOX_MARGIN),
    height: Math.max(BOX_HEADER + NH, bottom + BOX_MARGIN),
  };
}

/** The rectangle of the element of a state, in the coordinates of its level. */
export function stateRect(state: State): Rect {
  return { ...state.position, ...stateSize(state) };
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

/**
 * The curve from `a` to `b`, bent by `bend` px to the left of its direction, and the center of its label of
 * `label` size. Its control point is the middle of the straight line between the two borders, moved by `bend`:
 * it lies between the two shapes whatever their sizes, so that the curve leaves `a` and enters `b` through their
 * borders.
 */
export function edgeGeom(
  a: Shape,
  b: Shape,
  bend: number,
  label: Size = { width: 0, height: 0 },
): { d: string; lx: number; ly: number } {
  const ca = centerOf(a);
  const cb = centerOf(b);
  const dx = cb.x - ca.x;
  const dy = cb.y - ca.y;
  const length = Math.hypot(dx, dy) || 1;
  const leave = clip(a, dx, dy, 0);
  const enter = clip(b, -dx, -dy, 0);
  const cx = (leave.x + enter.x) / 2 + (-dy / length) * bend;
  const cy = (leave.y + enter.y) / 2 + (dx / length) * bend;
  const p0 = clip(a, cx - ca.x, cy - ca.y, 1);
  const p2 = clip(b, cx - cb.x, cy - cb.y, 5);
  const middle = { x: 0.25 * p0.x + 0.5 * cx + 0.25 * p2.x, y: 0.25 * p0.y + 0.5 * cy + 0.25 * p2.y };
  const normal = { x: (-dy / length) * Math.sign(bend), y: (dx / length) * Math.sign(bend) };
  const center = labelCenter(middle, normal, bend !== 0, label);
  return { d: `M${p0.x},${p0.y} Q${cx},${cy} ${p2.x},${p2.y}`, lx: center.x, ly: center.y };
}

/** The shape of the element of a state: the circle of an Initial step, else its rectangle. */
function stateShape(state: State): Shape {
  return { ...stateRect(state), round: state.kind === 'initial' };
}

/** One arrow per transition of a level whose target is in the level, curved when the reverse transition exists. */
export function levelEdges(level: State[]): Edge[] {
  const byId = new Map(level.map((state) => [state.id, state]));
  return level.flatMap((source) =>
    source.transitions.flatMap((transition, idx) => {
      const target = byId.get(transition.target);
      if (!target) return [];
      const reverse = target.transitions.some((back) => back.target === source.id);
      const initial = source.kind === 'initial';
      const label = initial ? '' : transitionLabel(transition);
      const size = labelSize(label);
      return [
        {
          from: source.id,
          idx,
          ...edgeGeom(stateShape(source), stateShape(target), reverse ? REVERSE_BEND : 0, size),
          lw: size.width,
          lh: size.height,
          label,
          initial,
        },
      ];
    }),
  );
}
