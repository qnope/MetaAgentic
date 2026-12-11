// The grips that draw arrows by hand: the head of an arrow, and the handle on the right border of a state.
import type { MouseEvent } from 'react';
import type { Edge } from '../graphLayout';
import type { State } from '../types';
import { handlePlace, pathEnds, type ArrowGrip, type LiveArrow } from './useArrowDrag';

const GRIP_COLOR = '#5b7cfa';
const HEAD_RADIUS = 6;
const HANDLE_RADIUS = 5;

type StartGrip = (grip: ArrowGrip, event: MouseEvent) => void;

/** An invisible circle on the head of an arrow: dragged onto a state, it changes the target of the transition. */
export function ArrowHead({ edge, onStart }: { edge: Edge; onStart: StartGrip }) {
  const { start, end } = pathEnds(edge.d);
  return (
    <circle
      className="arrow-head"
      data-from={edge.from}
      data-idx={edge.idx}
      cx={end.x}
      cy={end.y}
      r={HEAD_RADIUS}
      fill="transparent"
      cursor="crosshair"
      onMouseDown={(event) => onStart({ from: edge.from, idx: edge.idx, start }, event)}
    />
  );
}

/** The small circle on the right border of a state: dragged onto a sibling, it draws a new transition to it. */
export function ArrowHandle({ state, onStart }: { state: State; onStart: StartGrip }) {
  const place = handlePlace(state);
  return (
    <circle
      className="arrow-handle"
      cx={place.x}
      cy={place.y}
      r={HANDLE_RADIUS}
      fill="#12151c"
      stroke={GRIP_COLOR}
      strokeWidth={2}
      cursor="crosshair"
      onMouseDown={(event) => onStart({ from: state.id, start: { x: state.position.x + place.x, y: state.position.y + place.y } }, event)}
      onClick={(event) => event.stopPropagation()}
    />
  );
}

/** The dashed arrow that follows the mouse during the drag of a head or of a handle. */
export function LiveArrowLine({ arrow }: { arrow: LiveArrow }) {
  const { from, to } = arrow;
  return (
    <path
      className="live-arrow"
      d={`M${from.x},${from.y} L${to.x},${to.y}`}
      fill="none"
      stroke={GRIP_COLOR}
      strokeWidth={1.6}
      strokeDasharray="5 4"
      markerEnd="url(#arrS)"
      pointerEvents="none"
    />
  );
}
