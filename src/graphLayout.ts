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
  /** The place of the label. */
  lx: number;
  ly: number;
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

/** `<event>` or `<event> [<cond>]`. */
function transitionLabel(transition: Transition): string {
  return transition.cond ? `${transition.event} [${transition.cond}]` : transition.event;
}

/** The point where the line from the center of `rect` towards (dx, dy) leaves the rectangle grown by `pad`. */
function clip(rect: Rect, dx: number, dy: number, pad: number): Point {
  const hw = rect.width / 2 + pad;
  const hh = rect.height / 2 + pad;
  const t = Math.min(dx ? hw / Math.abs(dx) : Infinity, dy ? hh / Math.abs(dy) : Infinity);
  return { x: rect.x + rect.width / 2 + dx * t, y: rect.y + rect.height / 2 + dy * t };
}

/** The curve from `a` to `b`, bent by `bend` px to the left of its direction, and the place of its label. */
export function edgeGeom(a: Rect, b: Rect, bend: number): { d: string; lx: number; ly: number } {
  const ax = a.x + a.width / 2;
  const ay = a.y + a.height / 2;
  const bx = b.x + b.width / 2;
  const by = b.y + b.height / 2;
  const dx = bx - ax;
  const dy = by - ay;
  const length = Math.hypot(dx, dy) || 1;
  const cx = (ax + bx) / 2 + (-dy / length) * bend;
  const cy = (ay + by) / 2 + (dx / length) * bend;
  const p0 = clip(a, cx - ax, cy - ay, 1);
  const p2 = clip(b, cx - bx, cy - by, 5);
  return {
    d: `M${p0.x},${p0.y} Q${cx},${cy} ${p2.x},${p2.y}`,
    lx: 0.25 * p0.x + 0.5 * cx + 0.25 * p2.x,
    ly: 0.25 * p0.y + 0.5 * cy + 0.25 * p2.y,
  };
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
      return [
        {
          from: source.id,
          idx,
          ...edgeGeom(stateRect(source), stateRect(target), reverse ? REVERSE_BEND : 0),
          label: initial ? '' : transitionLabel(transition),
          initial,
        },
      ];
    }),
  );
}
