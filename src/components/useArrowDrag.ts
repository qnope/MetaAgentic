// The drag of the head of an arrow onto a new target, and of the handle of a state onto the target of a new transition.
import { useEffect, useRef, useState, type MouseEvent as ReactMouseEvent, type RefObject } from 'react';
import { stateSize, type Point } from '../graphLayout';
import { parentOf } from '../tree';
import type { State } from '../types';
import { DRAG_THRESHOLD, levelOrigin, stateAt } from './useGraphDrag';

/** A pressed grip, and where the mouse was pressed, in client coordinates. */
interface Pressed {
  grip: ArrowGrip;
  client: Point;
  moved: boolean;
}

/** What is dragged: the head of the transition `idx` of `from`, or the handle of the state `from` (no `idx`). */
export interface ArrowGrip {
  from: string;
  idx?: number;
  /** Where the dragged arrow starts, in the coordinates of its level. */
  start: Point;
}

/** A released drag: the grip and the sibling of its source it was dropped on. */
export interface ArrowDrop {
  grip: ArrowGrip;
  target: State;
}

/** The arrow drawn during a drag, in canvas coordinates. */
export interface LiveArrow {
  grip: ArrowGrip;
  from: Point;
  to: Point;
}

const NEW_EVENT = 'new.event';

/**
 * The first event not used by the transitions of `state`: "new.event", "new.event2", ...; for a script step, whose
 * events are exit codes, "0", "1", "2", ...
 */
export function freeEvent(state: State): string {
  const used = new Set(state.transitions.map((transition) => transition.event));
  if (state.kind === 'script') {
    let code = 0;
    while (used.has(String(code))) code++;
    return String(code);
  }
  let event = NEW_EVENT;
  for (let n = 2; used.has(event); n++) event = `${NEW_EVENT}${n}`;
  return event;
}

/** The two ends of the SVG path `M x0,y0 Q cx,cy x1,y1` of an arrow. */
export function pathEnds(d: string): { start: Point; end: Point } {
  const numbers = d.match(/-?\d+(\.\d+)?(e-?\d+)?/g)?.map(Number) ?? [];
  const [x0 = 0, y0 = 0] = numbers;
  const [x1 = 0, y1 = 0] = numbers.slice(-2);
  return { start: { x: x0, y: y0 }, end: { x: x1, y: y1 } };
}

/** Where the handle of a state is drawn, in the coordinates of the state: the middle of its right border. */
export function handlePlace(state: State): Point {
  const { width, height } = stateSize(state);
  return { x: width, y: height / 2 };
}

/** The state under `point` that can be the target of a transition from `source`: a sibling, not itself, not an Initial step. */
function targetAt(states: State[], source: string, point: Point): State | null {
  const hit = stateAt(states, point, '');
  if (!hit || hit.id === source || hit.kind === 'initial') return null;
  return parentOf(states, hit.id)?.id === parentOf(states, source)?.id ? hit : null;
}

/**
 * Drags the head of an arrow or the handle of a state with the mouse. `live` is the arrow drawn during the drag;
 * `onDrop` gets a release over a valid target only; `wasDragged` tells, once, whether the click that follows a mouse
 * up ends a drag and must not select.
 */
export function useArrowDrag(states: State[], svgRef: RefObject<SVGSVGElement | null>, onDrop: (drop: ArrowDrop) => void) {
  const [pressed, setPressed] = useState<Pressed | null>(null);
  const [pointer, setPointer] = useState<Point | null>(null);
  const dragged = useRef(false);
  const latest = useRef({ states, onDrop });
  latest.current = { states, onDrop };

  useEffect(() => {
    if (!pressed) return undefined;
    const canvasPoint = (event: MouseEvent): Point => {
      const canvas = svgRef.current?.getBoundingClientRect() ?? { left: 0, top: 0 };
      return { x: event.clientX - canvas.left, y: event.clientY - canvas.top };
    };

    const move = (event: MouseEvent) => {
      const distance = Math.abs(event.clientX - pressed.client.x) + Math.abs(event.clientY - pressed.client.y);
      if (distance > DRAG_THRESHOLD) pressed.moved = true;
      if (pressed.moved) setPointer(canvasPoint(event));
    };

    const release = (event: MouseEvent) => {
      setPressed(null);
      setPointer(null);
      if (!pressed.moved) return;
      dragged.current = true;
      const { states: current, onDrop: drop } = latest.current;
      const target = targetAt(current, pressed.grip.from, canvasPoint(event));
      if (target) drop({ grip: pressed.grip, target });
    };

    window.addEventListener('mousemove', move);
    window.addEventListener('mouseup', release);
    return () => {
      window.removeEventListener('mousemove', move);
      window.removeEventListener('mouseup', release);
    };
  }, [pressed, svgRef]);

  /** A new mouse down on the canvas: the drag released before it is over. */
  const press = () => {
    dragged.current = false;
  };

  const start = (grip: ArrowGrip, event: ReactMouseEvent) => {
    if (event.button !== 0) return;
    event.stopPropagation();
    press();
    setPressed({ grip, client: { x: event.clientX, y: event.clientY }, moved: false });
  };

  const wasDragged = () => {
    const result = dragged.current;
    dragged.current = false;
    return result;
  };

  let live: LiveArrow | null = null;
  if (pressed && pointer) {
    const { grip } = pressed;
    const origin = levelOrigin(states, grip.from);
    live = { grip, from: { x: origin.x + grip.start.x, y: origin.y + grip.start.y }, to: pointer };
  }

  return { live, press, start, wasDragged };
}
