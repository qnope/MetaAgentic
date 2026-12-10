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
import type { Edge } from './graphLayout';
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
    tools: [],
    max_turns: null,
    effort: null,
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

/** The ends and the control point of a path `M x0,y0 Q cx,cy x2,y2`. */
function quadratic(d: string) {
  const [x0, y0, cx, cy, x2, y2] = (d.match(/-?[\d.]+/g) ?? []).map(Number);
  return { start: { x: x0, y: y0 }, control: { x: cx, y: cy }, end: { x: x2, y: y2 } };
}

/** `steps - 1` points along a path `M x0,y0 Q cx,cy x2,y2`, its ends excluded. */
function along(d: string, steps = 20): { x: number; y: number }[] {
  const { start, control, end } = quadratic(d);
  return Array.from({ length: steps - 1 }, (_, i) => {
    const t = (i + 1) / steps;
    const u = 1 - t;
    return {
      x: u * u * start.x + 2 * u * t * control.x + t * t * end.x,
      y: u * u * start.y + 2 * u * t * control.y + t * t * end.y,
    };
  });
}

type Box = { x: number; y: number; width: number; height: number };

const inside = (p: { x: number; y: number }, r: Box) => p.x > r.x && p.x < r.x + r.width && p.y > r.y && p.y < r.y + r.height;

/** The distance from a point outside a rectangle to its border. */
function toBorder(p: { x: number; y: number }, r: Box): number {
  const dx = Math.max(r.x - p.x, 0, p.x - (r.x + r.width));
  const dy = Math.max(r.y - p.y, 0, p.y - (r.y + r.height));
  return Math.hypot(dx, dy);
}

/** Whether the last part of the path heads into the rectangle: from the control point toward the end, then on. */
function headsInto(d: string, r: Box): boolean {
  const { control, end } = quadratic(d);
  const length = Math.hypot(end.x - control.x, end.y - control.y);
  const ahead = { x: end.x + ((end.x - control.x) / length) * 8, y: end.y + ((end.y - control.y) / length) * 8 };
  return inside(ahead, r);
}

describe('levelEdges between a node and a box (B48)', () => {
  // The remark: Planner, then the box Developer 40 px to its right, much wider than a node, with its own
  // Initial step pointing at the box "Write test".
  const red = state('red', 'agent', 70, 44);
  const writeTest = state('write-test', 'agent', 70, 50, [to('write-code', 'test.written')], [
    state('init-3', 'initial', 20, 61, [to('red')]),
    red,
    state('end-3', 'final', 320, 44),
  ]);
  const developer = state('developer', 'agent', 230, 40, [to('planner', 'redo')], [
    state('init-2', 'initial', 20, 61, [to('write-test')]),
    writeTest,
    state('write-code', 'agent', 600, 300),
    state('end-2', 'final', 600, 450),
  ]);
  const planner = state('planner', 'agent', 41, 52, [to('developer', 'plan.ready')]);
  const top = [planner, developer];
  const boxRect = { ...developer.position, ...stateSize(developer) };
  const plannerRect = { ...planner.position, width: NW, height: NH };

  it('ends the arrow to a box on its border, heading into it, without entering it', () => {
    const [ready, redo] = levelEdges(top);
    for (const [edge, target, source] of [
      [ready, boxRect, plannerRect],
      [redo, plannerRect, boxRect],
    ] as const) {
      const { start, end } = quadratic(edge.d);
      expect(toBorder(start, source)).toBeLessThanOrEqual(6);
      expect(inside(start, source)).toBe(false);
      expect(toBorder(end, target)).toBeLessThanOrEqual(6);
      expect(inside(end, target)).toBe(false);
      expect(headsInto(edge.d, target)).toBe(true);
      for (const point of along(edge.d)) {
        expect(inside(point, target)).toBe(false);
        expect(inside(point, source)).toBe(false);
      }
      expect(inside({ x: edge.lx, y: edge.ly }, target)).toBe(false);
      expect(inside({ x: edge.lx, y: edge.ly }, source)).toBe(false);
    }
  });

  it('starts the arrow of an Initial step on its circle and ends it on the border of the box it points at', () => {
    const [initial] = levelEdges(developer.children);
    const circle = { x: 30, y: 71 };
    const target = { ...writeTest.position, ...stateSize(writeTest) };
    const { start, end } = quadratic(initial.d);
    expect(Math.hypot(start.x - circle.x, start.y - circle.y)).toBeCloseTo(INITIAL_SIZE / 2 + 1, 0);
    expect(toBorder(end, target)).toBeLessThanOrEqual(6);
    expect(inside(end, target)).toBe(false);
    expect(headsInto(initial.d, target)).toBe(true);
    for (const point of along(initial.d)) expect(inside(point, target)).toBe(false);
  });

  it('starts an arrow that leaves an Initial step at an angle on its circle, not on the corner of its square', () => {
    const [initial] = levelEdges([state('i', 'initial', 0, 0, [to('a')]), state('a', 'agent', 200, 200)]);
    const { start } = quadratic(initial.d);
    expect(Math.hypot(start.x - 10, start.y - 10)).toBeCloseTo(INITIAL_SIZE / 2 + 1, 0);
  });
});

/** The point of a path `M x0,y0 Q cx,cy x2,y2` in the middle of the curve. */
function midpoint(d: string): { x: number; y: number } {
  const { start, control, end } = quadratic(d);
  return { x: 0.25 * start.x + 0.5 * control.x + 0.25 * end.x, y: 0.25 * start.y + 0.5 * control.y + 0.25 * end.y };
}

describe('levelEdges labels of a pair of reverse transitions (B48)', () => {
  // The remark: Developer collapsed right of Planner, End and Reviewer under Planner, Developer ⇄ Reviewer.
  const developer = {
    ...state('developer', 'agent', 330, 40, [to('reviewer', 'code.done', 'tests pass')], [
      state('d-init', 'initial', 20, 61, [to('write-test')]),
      state('write-test', 'agent', 70, 44),
      state('d-end', 'final', 320, 44),
    ]),
    collapsed: true,
  };
  const level = [
    state('planner', 'agent', 80, 40, [to('developer', 'plan.ready')]),
    developer,
    state('end', 'final', 80, 154),
    state('reviewer', 'human', 80, 268, [to('end', 'approved'), to('developer', 'changes')]),
  ];
  const edges = levelEdges(level);
  const codeDone = edges.find((edge) => edge.from === 'developer')!;
  const changes = edges.find((edge) => edge.from === 'reviewer' && edge.idx === 1)!;
  const labelBox = (edge: typeof codeDone) => ({ x: edge.lx - edge.lw / 2, y: edge.ly - edge.lh / 2, width: edge.lw, height: edge.lh });

  it('sizes the label to its text', () => {
    expect(codeDone.lw).toBeGreaterThan(changes.lw);
    expect(codeDone.lh).toBeGreaterThan(10);
  });

  it('puts each label on its own curve, at its middle, clear of the reverse curve', () => {
    for (const [edge, other] of [
      [codeDone, changes],
      [changes, codeDone],
    ]) {
      const box = labelBox(edge);
      const middle = midpoint(edge.d);
      expect(toBorder(middle, box)).toBe(0);
      for (const point of along(other.d)) expect(inside(point, box)).toBe(false);
    }
  });

  it('centers the label of a lone arrow on the middle of its line', () => {
    const approved = edges.find((edge) => edge.from === 'reviewer' && edge.idx === 0)!;
    const middle = midpoint(approved.d);
    expect(approved.lx).toBeCloseTo(middle.x);
    expect(approved.ly).toBeCloseTo(middle.y);
  });
});

describe('levelEdges around a sibling in the way (B31)', () => {
  // The remark: Research above the box Implement above Approve, and the back transition Approve -> Research
  // ("no"), drawn as a straight line through the whole box.
  const implement = state('implement', 'agent', 0, 120, [to('approve', 'done')], [
    state('i-init', 'initial', 20, 50, [to('write-tests')]),
    state('write-tests', 'agent', 70, 44, [to('write-code', 'written')]),
    state('write-code', 'agent', 300, 44),
    state('i-end', 'final', 300, 200),
  ]);
  const level = [
    state('init', 'initial', 165, 0, [to('research')]),
    state('research', 'agent', 100, 40, [to('implement', 'planned')]),
    implement,
    state('approve', 'human', 100, 480, [to('research', 'no'), to('end', 'yes')]),
    state('end', 'final', 100, 600),
  ];
  const rects = Object.fromEntries(level.map((s) => [s.id, { ...s.position, ...stateSize(s) }]));
  const edges = levelEdges(level);
  const no = edges.find((edge) => edge.label === 'no')!;
  const labelBox = (edge: Edge) => ({ x: edge.lx - edge.lw / 2, y: edge.ly - edge.lh / 2, width: edge.lw, height: edge.lh });
  const overlap = (a: Box, b: Box) =>
    a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;

  it('routes the curve around the box between its two states', () => {
    expect(rects.implement.y + rects.implement.height).toBeLessThan(480);
    for (const point of along(no.d)) {
      for (const id of ['implement', 'research', 'approve', 'init', 'end']) expect(inside(point, rects[id])).toBe(false);
    }
  });

  it('keeps the curve off the labels of the other arrows', () => {
    for (const other of edges.filter((edge) => edge.label && edge !== no)) {
      for (const point of along(no.d, 200)) expect(inside(point, labelBox(other))).toBe(false);
    }
  });

  it('puts its label on the middle of the curve, outside every state', () => {
    expect(toBorder(midpoint(no.d), labelBox(no))).toBe(0);
    for (const rect of Object.values(rects)) expect(overlap(labelBox(no), rect)).toBe(false);
  });

  it('keeps straight a transition with nothing in the way', () => {
    const yes = edges.find((edge) => edge.label === 'yes')!;
    const { start, control: middle, end } = quadratic(yes.d);
    expect(middle.x).toBeCloseTo((start.x + end.x) / 2, 0);
  });
});

describe('levelEdges of transitions between the same two states', () => {
  const labelBox = (edge: Edge): Box => ({ x: edge.lx - edge.lw / 2, y: edge.ly - edge.lh / 2, width: edge.lw, height: edge.lh });
  const overlap = (a: Box, b: Box) =>
    a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
  /** The distance from the label to its own curve: 0 when the curve touches it. */
  const toCurve = (edge: Edge) => Math.min(...along(edge.d, 200).map((point) => toBorder(point, labelBox(edge))));

  function expectDistinct(edges: Edge[]) {
    for (const [i, edge] of edges.entries()) {
      expect(toCurve(edge)).toBeLessThan(1);
      for (const other of edges.slice(i + 1)) {
        expect(edge.d).not.toBe(other.d);
        expect([edge.lx, edge.ly]).not.toEqual([other.lx, other.ly]);
        expect(overlap(labelBox(edge), labelBox(other))).toBe(false);
      }
    }
  }

  it('draws two transitions from Tasks to Done as two curves, each label visible on its own curve', () => {
    // The remark: Tasks -> Done "done" and "stuck", drawn on top of each other.
    const level = [
      state('tasks', 'subworkflow', 240, 300, [
        to('done', 'done', 'tasks("count --not-done") == 0'),
        to('done', 'stuck', 'tasks("count --not-done") > 0'),
      ]),
      state('done', 'final', 240, 440),
    ];
    expectDistinct(levelEdges(level));
  });

  it('draws two transitions from Review to Dev apart from each other and from the reverse Dev -> Review', () => {
    // The remark: Review -> Dev "approved" and "rejected", only "rejected" visible.
    const level = [
      state('dev', 'agent', 240, 160, [to('review', 'developed')]),
      state('review', 'agent', 440, 300, [to('dev', 'approved'), to('dev', 'rejected')]),
    ];
    const edges = levelEdges(level);
    expect(edges).toHaveLength(3);
    expectDistinct(edges);
  });

  it('keeps the labels of Review -> Dev approved, rejected and Dev -> Review apart, whatever the distance between the states', () => {
    // The remark: in a tight box after "Arrange", "rejected" covers "approved".
    for (const gap of [0, 10, 30, 50, 80, 150, 300]) {
      const below = [
        state('dev', 'agent', 32, 104, [to('review', 'developed')]),
        state('review', 'agent', 24, 104 + NH + gap, [to('dev', 'approved'), to('dev', 'rejected')]),
      ];
      const beside = [
        state('dev', 'agent', 32, 104, [to('review', 'developed')]),
        state('review', 'agent', 32 + NW + gap, 110, [to('dev', 'approved'), to('dev', 'rejected')]),
      ];
      expectDistinct(levelEdges(below));
      expectDistinct(levelEdges(beside));
    }
  });

  it('keeps apart the labels of three transitions between two close states', () => {
    const level = [
      state('a', 'agent', 0, 0, [to('b', 'first'), to('b', 'second'), to('b', 'third')]),
      state('b', 'agent', 0, NH + 20),
    ];
    expectDistinct(levelEdges(level));
  });
});

describe('stateSize of a box with the arrows of its children', () => {
  // The remark: the box "Tasks box" after "Arrange", the label "merged" of Dev -> End on its border.
  const box = state('tasks-box', 'agent', 20, 194, [], [
    state('initial-2', 'initial', 97, 34, [to('dev')]),
    state('dev', 'agent', 32, 104, [to('review', 'developed'), to('end-2', 'merged')]),
    state('end-2', 'final', 49, 312),
    state('review', 'agent', 24, 208, [to('dev', 'approved'), to('dev', 'rejected')]),
  ]);

  it('holds every label and every arrow of its children inside its frame, under its header', () => {
    const size = stateSize(box);
    const frame = { x: 0, y: BOX_HEADER, width: size.width, height: size.height - BOX_HEADER };
    const within = (r: Box) => r.x >= frame.x && r.y >= frame.y && r.x + r.width <= frame.width && r.y + r.height <= size.height;
    const edges = levelEdges(box.children);
    for (const edge of edges.filter((e) => e.label)) {
      expect(within({ x: edge.lx - edge.lw / 2, y: edge.ly - edge.lh / 2, width: edge.lw, height: edge.lh })).toBe(true);
    }
    for (const edge of edges) for (const p of along(edge.d)) expect(within({ ...p, width: 0, height: 0 })).toBe(true);
  });
});
