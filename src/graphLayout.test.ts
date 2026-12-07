import { describe, expect, it } from 'vitest';
import {
  BOX_HEADER,
  BOX_MARGIN,
  INITIAL_SIZE,
  NH,
  NW,
  edgeGeom,
  innerCount,
  levelEdges,
  shortName,
  stateSize,
} from './graphLayout';
import type { State, StateKind, Transition } from './types';

function state(
  id: string,
  kind: StateKind,
  x: number,
  y: number,
  transitions: Transition[] = [],
  children: State[] = [],
): State {
  return {
    id,
    name: id,
    kind,
    position: { x, y },
    model: null,
    temperature: null,
    tools: [],
    max_turns: null,
    prompt: '',
    subworkflow: null,
    transitions,
    children,
    collapsed: false,
  };
}

const to = (target: string, event = '', cond = ''): Transition => ({ event, target, cond });

/** The control point of the quadratic curve of a path `M x,y Q cx,cy x2,y2`. */
function control(d: string): { x: number; y: number } {
  const match = /Q\s*(-?[\d.]+),(-?[\d.]+)/.exec(d);
  if (!match) throw new Error(`no curve in ${d}`);
  return { x: Number(match[1]), y: Number(match[2]) };
}

describe('stateSize', () => {
  it('gives 150×54 to a simple state and 20×20 to an Initial step', () => {
    expect(stateSize(state('a', 'agent', 0, 0))).toEqual({ width: NW, height: NH });
    expect(stateSize(state('i', 'initial', 0, 0))).toEqual({ width: INITIAL_SIZE, height: INITIAL_SIZE });
    expect(INITIAL_SIZE).toBe(20);
  });

  it('sizes a box to fit its children with a margin, at every depth', () => {
    const inner = state('inner', 'agent', 100, 300, [], [
      state('i3', 'initial', 20, 60, [to('deep')]),
      state('deep', 'tool', 300, 60),
      state('e3', 'final', 300, 160),
    ]);
    const box = state('box', 'agent', 10, 10, [], [state('i2', 'initial', 20, 60, [to('inner')]), inner, state('e2', 'final', 500, 60)]);
    const innerSize = { width: 300 + NW + BOX_MARGIN, height: 160 + NH + BOX_MARGIN };
    expect(stateSize(inner)).toEqual(innerSize);
    expect(stateSize(box)).toEqual({ width: Math.max(500 + NW, 100 + innerSize.width) + BOX_MARGIN, height: 300 + innerSize.height + BOX_MARGIN });
  });

  it('gives a box at least the size of a node and room for its header', () => {
    const box = state('box', 'agent', 0, 0, [], [state('i', 'initial', 0, 0, [to('e')]), state('e', 'final', 0, 0)]);
    const size = stateSize(box);
    expect(size.width).toBeGreaterThanOrEqual(NW);
    expect(size.height).toBeGreaterThanOrEqual(BOX_HEADER + NH);
  });

  it('gives a collapsed box the size of a node', () => {
    const box = { ...state('box', 'agent', 0, 0, [], [state('i', 'initial', 0, 0, [to('x')]), state('x', 'tool', 400, 400)]), collapsed: true };
    expect(stateSize(box)).toEqual({ width: NW, height: NH });
  });
});

describe('shortName', () => {
  it('keeps a name of 17 characters and cuts a longer one to 16 characters and "…"', () => {
    expect(shortName('Seventeen chars!!')).toBe('Seventeen chars!!');
    expect(shortName('Eighteen characters')).toBe('Eighteen charact…');
  });
});

describe('innerCount', () => {
  it('counts the direct children except the Initial and Final steps', () => {
    const box = state('box', 'agent', 0, 0, [], [
      state('i', 'initial', 0, 0, [to('a')]),
      state('a', 'agent', 0, 0, [], [state('i2', 'initial', 0, 0, [to('b')]), state('b', 'tool', 0, 0), state('e2', 'final', 0, 0)]),
      state('h', 'human', 0, 0),
      state('e', 'final', 0, 0),
    ]);
    expect(innerCount(box)).toBe(2);
  });
});

describe('levelEdges', () => {
  const level = [
    state('init', 'initial', 0, 100, [to('a')]),
    state('a', 'agent', 100, 100, [to('b', 'go')]),
    state('b', 'tool', 400, 100, [to('a', 'back', 'exit_code != 0'), to('end', 'ok')]),
    state('end', 'final', 400, 300),
  ];

  it('gives one edge per transition, labeled with the event and the condition, none for the Initial step', () => {
    const edges = levelEdges(level);
    expect(edges.map((e) => [e.from, e.idx, e.label])).toEqual([
      ['init', 0, ''],
      ['a', 0, 'go'],
      ['b', 0, 'back [exit_code != 0]'],
      ['b', 1, 'ok'],
    ]);
    expect(edges.map((e) => e.initial)).toEqual([true, false, false, false]);
  });

  it('curves the two edges of a pair of reverse transitions and keeps the others straight', () => {
    const [, go, back, ok] = levelEdges(level);
    const centers = { a: { x: 175, y: 127 }, b: { x: 475, y: 127 }, end: { x: 475, y: 327 } };
    expect(control(go.d)).not.toEqual({ x: 325, y: 127 });
    expect(control(back.d)).not.toEqual({ x: 325, y: 127 });
    expect(control(go.d)).not.toEqual(control(back.d));
    expect(control(ok.d)).toEqual({ x: (centers.b.x + centers.end.x) / 2, y: (centers.b.y + centers.end.y) / 2 });
  });

  it('skips a transition whose target is not in the level', () => {
    expect(levelEdges([state('a', 'agent', 0, 0, [to('ghost', 'x')])])).toEqual([]);
  });
});

describe('edgeGeom', () => {
  it('starts and ends the line on the border of the two nodes', () => {
    const a = { x: 0, y: 0, width: NW, height: NH };
    const b = { x: 300, y: 0, width: NW, height: NH };
    const { d } = edgeGeom(a, b, 0);
    const [start, end] = [/M\s*(-?[\d.]+),(-?[\d.]+)/.exec(d)!, /(-?[\d.]+),(-?[\d.]+)\s*$/.exec(d)!];
    expect(Number(start[1])).toBeCloseTo(NW + 1);
    expect(Number(start[2])).toBeCloseTo(NH / 2);
    expect(Number(end[1])).toBeCloseTo(300 - 5);
    expect(Number(end[2])).toBeCloseTo(NH / 2);
  });

  it('bends the curve 30 px off the straight line', () => {
    const { d } = edgeGeom({ x: 0, y: 0, width: NW, height: NH }, { x: 300, y: 0, width: NW, height: NH }, 30);
    expect(control(d)).toEqual({ x: 225, y: 27 + 30 });
  });
});
