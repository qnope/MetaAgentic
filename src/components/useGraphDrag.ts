// The drag of a node or a box of the workflow graph, and the hit test that finds where it is dropped.
import { useEffect, useRef, useState, type MouseEvent as ReactMouseEvent, type RefObject } from 'react';
import { isBox, stateSize, type Point } from '../graphLayout';
import { parentOf } from '../tree';
import type { State } from '../types';

/** How far the dragged state is drawn from its place, in px. */
export interface DragOffset {
  id: string;
  dx: number;
  dy: number;
}

/** A released drag: the state moved by (dx, dy), inside its own level, or dropped into another parent. */
export interface Drop {
  state: State;
  dx: number;
  dy: number;
  /** The new parent: the id of a state, null for the top level, undefined when the state stays in its level. */
  parent: string | null | undefined;
}

/** A move under this distance, in px, is a click and not a drag. */
export const DRAG_THRESHOLD = 3;

const ORIGIN: Point = { x: 0, y: 0 };

function contains(state: State, origin: Point, point: Point): boolean {
  const { width, height } = stateSize(state);
  const x = origin.x + state.position.x;
  const y = origin.y + state.position.y;
  return point.x >= x && point.x <= x + width && point.y >= y && point.y <= y + height;
}

/**
 * The innermost drawn state under `point` (canvas coordinates), apart from the state `excluded` and its content,
 * or null for the empty canvas. `origin` is the canvas place of the top-left corner of the level.
 */
export function stateAt(states: State[], point: Point, excluded: string, origin: Point = ORIGIN): State | null {
  for (const state of [...states].reverse()) {
    if (state.id === excluded || !contains(state, origin, point)) continue;
    if (!isBox(state)) return state;
    const inner = { x: origin.x + state.position.x, y: origin.y + state.position.y };
    return stateAt(state.children, point, excluded, inner) ?? state;
  }
  return null;
}

/** The canvas place of the top-left corner of the level that holds the state `id`. */
export function levelOrigin(states: State[], id: string): Point {
  const parent = parentOf(states, id);
  if (!parent) return ORIGIN;
  const origin = levelOrigin(states, parent.id);
  return { x: origin.x + parent.position.x, y: origin.y + parent.position.y };
}

interface Pressed {
  state: State;
  start: Point;
  moved: boolean;
}

/**
 * Drags the nodes and the boxes of `states` with the mouse. `offset` is the live move of the dragged state;
 * `onDrop` gets the release of a real drag; `wasDragged` tells, once, whether the click that follows a mouse up
 * ends a drag and must not select; `press` must get every mouse down on the canvas, so that a drag released with
 * no click after it does not drop the next click.
 */
export function useGraphDrag(states: State[], svgRef: RefObject<SVGSVGElement | null>, onDrop: (drop: Drop) => void) {
  const [pressed, setPressed] = useState<Pressed | null>(null);
  const [offset, setOffset] = useState<DragOffset | null>(null);
  const dragged = useRef(false);
  const latest = useRef({ states, onDrop });
  latest.current = { states, onDrop };

  useEffect(() => {
    if (!pressed) return undefined;
    const delta = (event: MouseEvent) => ({ dx: event.clientX - pressed.start.x, dy: event.clientY - pressed.start.y });

    const move = (event: MouseEvent) => {
      const { dx, dy } = delta(event);
      if (Math.abs(dx) + Math.abs(dy) > DRAG_THRESHOLD) pressed.moved = true;
      if (pressed.moved) setOffset({ id: pressed.state.id, dx, dy });
    };

    const release = (event: MouseEvent) => {
      setPressed(null);
      setOffset(null);
      if (!pressed.moved) return;
      dragged.current = true;
      const canvas = svgRef.current?.getBoundingClientRect() ?? { left: 0, top: 0 };
      const point = { x: event.clientX - canvas.left, y: event.clientY - canvas.top };
      const { states: current, onDrop: drop } = latest.current;
      const parent = parentOf(current, pressed.state.id)?.id ?? null;
      // Released over its own place, the state only moved a little: what lies under that place was hidden by it.
      const overItsPlace = contains(pressed.state, levelOrigin(current, pressed.state.id), point);
      const target = overItsPlace ? parent : (stateAt(current, point, pressed.state.id)?.id ?? null);
      drop({ state: pressed.state, ...delta(event), parent: target === parent ? undefined : target });
    };

    window.addEventListener('mousemove', move);
    window.addEventListener('mouseup', release);
    return () => {
      window.removeEventListener('mousemove', move);
      window.removeEventListener('mouseup', release);
    };
  }, [pressed, svgRef]);

  /** A new mouse down on the canvas: the drag released before it, even outside the canvas, is over. */
  const press = () => {
    dragged.current = false;
  };

  const start = (state: State, event: ReactMouseEvent) => {
    if (event.button !== 0) return;
    event.stopPropagation();
    press();
    setPressed({ state, start: { x: event.clientX, y: event.clientY }, moved: false });
  };

  const wasDragged = () => {
    const result = dragged.current;
    dragged.current = false;
    return result;
  };

  return { offset, press, start, wasDragged };
}
