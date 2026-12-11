import { describe, expect, it } from 'vitest';
import { autoLayout, statePositions } from './autoLayout';
import { BOX_HEADER, levelEdges, stateRect, stateSize, type Rect } from './graphLayout';
import type { State, StateKind } from './types';

/** A state at (0, 0) with a transition to each target, named by its event. */
function state(id: string, kind: StateKind, targets: [string, string][] = [], children: State[] = []): State {
  return {
    id,
    name: id,
    kind,
    position: { x: 0, y: 0 },
    model: null,
    tools: [],
    max_turns: null,
    effort: null,
    prompt: '',
    subworkflow: null,
    transitions: targets.map(([event, target]) => ({ event, target, cond: '' })),
    children,
    collapsed: false,
  };
}

const rectsById = (level: State[]) => new Map(level.map((s) => [s.id, stateRect(s)]));
const bottom = (rect: Rect) => rect.y + rect.height;

function overlap(a: Rect, b: Rect): boolean {
  return a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
}

/** Every pair of states of a level, at every depth, whose rectangles overlap. */
function overlaps(level: State[]): string[] {
  const found: string[] = [];
  level.forEach((a, i) =>
    level.slice(i + 1).forEach((b) => {
      if (overlap(stateRect(a), stateRect(b))) found.push(`${a.id}/${b.id}`);
    }),
  );
  return [...found, ...level.flatMap((s) => overlaps(s.children))];
}

describe('autoLayout', () => {
  it('puts the Initial step on the top row, A above B along the forward transitions and the Final step on the bottom row (B12)', async () => {
    const level = [
      state('final', 'final'),
      state('b', 'agent', [['back', 'a'], ['done', 'final']]),
      state('a', 'agent', [['go', 'b']]),
      state('initial', 'initial', [['', 'a']]),
    ];

    const r = rectsById(await autoLayout(level));

    for (const id of ['a', 'b', 'final']) expect(r.get(id)!.y).toBeGreaterThanOrEqual(bottom(r.get('initial')!));
    expect(bottom(r.get('a')!)).toBeLessThanOrEqual(r.get('b')!.y);
    for (const id of ['initial', 'a', 'b']) expect(r.get('final')!.y).toBeGreaterThanOrEqual(bottom(r.get(id)!));
  });

  it('puts every Final step on the bottom row, even one reached early (B12)', async () => {
    const level = [
      state('initial', 'initial', [['', 'a']]),
      state('a', 'agent', [['ko', 'end-early'], ['ok', 'b']]),
      state('b', 'agent', [['next', 'c']]),
      state('c', 'box', [['done', 'end']]),
      state('end-early', 'final'),
      state('end', 'final'),
    ];

    const r = rectsById(await autoLayout(level));

    expect(r.get('end-early')!.y).toBe(r.get('end')!.y);
    for (const id of ['initial', 'a', 'b', 'c']) expect(r.get('end')!.y).toBeGreaterThanOrEqual(bottom(r.get(id)!));
  });

  it('puts a Final step with no incoming transition on the bottom row, below the Initial step (B12)', async () => {
    const level = [
      state('initial', 'initial', [['', 'a']]),
      state('a', 'agent', [['done', 'end']]),
      state('end', 'final'),
      state('end-2', 'final'),
    ];

    const r = rectsById(await autoLayout(level));

    expect(r.get('end-2')!.y).toBe(r.get('end')!.y);
    for (const end of ['end', 'end-2'])
      for (const id of ['initial', 'a']) expect(r.get(end)!.y).toBeGreaterThanOrEqual(bottom(r.get(id)!));
  });

  it('puts the Final step of a box with no incoming transition on the bottom row of the box (B13)', async () => {
    const box = state('box', 'agent', [['done', 'final']], [
      state('in-initial', 'initial', [['', 'x']]),
      state('x', 'agent', [['next', 'y']]),
      state('y', 'agent'),
      state('in-final', 'final'),
    ]);
    const level = [state('initial', 'initial', [['', 'box']]), box, state('final', 'final')];

    const laidOut = (await autoLayout(level)).find((s) => s.id === 'box')!;
    const r = rectsById(laidOut.children);

    for (const id of ['x', 'y', 'in-final']) expect(r.get(id)!.y).toBeGreaterThanOrEqual(bottom(r.get('in-initial')!));
    for (const id of ['in-initial', 'x', 'y']) expect(r.get('in-final')!.y).toBeGreaterThanOrEqual(bottom(r.get(id)!));
  });

  it('lays out the children of a box the same way, under its header, and the box holds them all (B13)', async () => {
    const box = state('box', 'agent', [['done', 'final']], [
      state('in-initial', 'initial', [['', 'x']]),
      state('x', 'agent', [['next', 'y']]),
      state('y', 'box', [['done', 'in-final']]),
      state('in-final', 'final'),
    ]);
    const level = [state('initial', 'initial', [['', 'box']]), box, state('final', 'final')];

    const laidOut = (await autoLayout(level)).find((s) => s.id === 'box')!;
    const r = rectsById(laidOut.children);
    const size = stateSize(laidOut);

    expect(bottom(r.get('in-initial')!)).toBeLessThanOrEqual(r.get('x')!.y);
    expect(bottom(r.get('x')!)).toBeLessThanOrEqual(r.get('y')!.y);
    expect(bottom(r.get('y')!)).toBeLessThanOrEqual(r.get('in-final')!.y);
    for (const rect of r.values()) {
      expect(rect.y).toBeGreaterThanOrEqual(BOX_HEADER);
      expect(rect.x).toBeGreaterThanOrEqual(0);
      expect(rect.x + rect.width).toBeLessThanOrEqual(size.width);
      expect(bottom(rect)).toBeLessThanOrEqual(size.height);
    }
  });

  it('leaves no two states of a level overlapping, in a workflow of 10 states and boxes (B14)', async () => {
    const inner = state('inner', 'agent', [['done', 'b-final']], [
      state('i-initial', 'initial', [['', 'i1']]),
      state('i1', 'agent', [['ok', 'i2']]),
      state('i2', 'agent', [['back', 'i1'], ['done', 'i-final']]),
      state('i-final', 'final'),
    ]);
    const outer = state('outer', 'agent', [['done', 'tool'], ['fail', 'end-fail']], [
      state('b-initial', 'initial', [['', 'inner']]),
      inner,
      state('b-final', 'final'),
    ]);
    const level = [
      state('initial', 'initial', [['', 'plan']]),
      state('plan', 'agent', [['ok', 'outer'], ['ok2', 'human']]),
      outer,
      state('human', 'human', [['yes', 'tool'], ['no', 'plan']]),
      state('tool', 'box', [['done', 'end']]),
      state('end', 'final'),
      state('end-fail', 'final'),
    ];

    const laidOut = await autoLayout(level);

    expect(overlaps(laidOut)).toEqual([]);
  });

  it('keeps the labels of the arrows of a box apart and inside its frame (the box of the remark, arranged)', async () => {
    const box = {
      ...state('tasks-box', 'agent', [['finished', 'end']], [
        state('initial-2', 'initial', [['', 'dev']]),
        state('dev', 'agent', [['developed', 'review'], ['merged', 'end-2']]),
        state('end-2', 'final'),
        state('review', 'agent', [['approved', 'dev'], ['rejected', 'dev']]),
      ]),
      foreach: 'tasks("ready")',
      worktree: true,
    };
    const level = [
      state('initial', 'initial', [['', 'plan']]),
      state('plan', 'agent', [['planned', 'tasks-box']]),
      box,
      state('end', 'final'),
    ];

    const laidOut = (await autoLayout(level)).find((s) => s.id === 'tasks-box')!;
    const size = stateSize(laidOut);
    const labels = levelEdges(laidOut.children)
      .filter((edge) => edge.label)
      .map((edge) => ({ label: edge.label, x: edge.lx - edge.lw / 2, y: edge.ly - edge.lh / 2, width: edge.lw, height: edge.lh }));

    expect(labels.map((l) => l.label).sort()).toEqual(['approved', 'developed', 'merged', 'rejected']);
    labels.forEach((a, i) => labels.slice(i + 1).forEach((b) => expect(overlap(a, b), `${a.label}/${b.label}`).toBe(false)));
    for (const l of labels) {
      expect(l.x, l.label).toBeGreaterThanOrEqual(0);
      expect(l.y, l.label).toBeGreaterThanOrEqual(BOX_HEADER);
      expect(l.x + l.width, l.label).toBeLessThanOrEqual(size.width);
      expect(bottom(l), l.label).toBeLessThanOrEqual(size.height);
    }
  });

  it('keeps inside the frame of a box the labels of arrows bent to the left of its children', async () => {
    const box = state('box', 'agent', [], [
      state('in-initial', 'initial', [['', 'a']]),
      state('a', 'agent', [['first long label', 'b'], ['second long label', 'b'], ['third long label', 'b']]),
      state('b', 'agent', [['back again', 'a'], ['end', 'in-final']]),
      state('in-final', 'final'),
    ]);

    const [laidOut] = await autoLayout([box]);
    const size = stateSize(laidOut);

    for (const { label, bounds } of levelEdges(laidOut.children)) {
      expect(bounds.x, label).toBeGreaterThanOrEqual(0);
      expect(bounds.y, label).toBeGreaterThanOrEqual(BOX_HEADER);
      expect(bounds.x + bounds.width, label).toBeLessThanOrEqual(size.width);
      expect(bottom(bounds), label).toBeLessThanOrEqual(size.height);
    }
  });

  it('gives a position to every state of every depth', async () => {
    const level = [
      state('initial', 'initial', [['', 'box']]),
      state('box', 'agent', [], [state('in-initial', 'initial', [['', 'x']]), state('x', 'agent')]),
    ];

    const positions = statePositions(await autoLayout(level));

    expect(positions.map((p) => p.state).sort()).toEqual(['box', 'in-initial', 'initial', 'x']);
  });

  it('lays out near the top a workflow whose states are not connected, with a short Initial → End arrow (the "Rename test" of the real test)', async () => {
    const level = [
      state('initial', 'initial', [['', 'end']]),
      state('end', 'final'),
      state('writer', 'agent'),
      state('planner', 'agent'),
    ];
    const view = { width: 800, height: 408 };

    const laidOut = await autoLayout(level);

    expect(stateRect(laidOut.find((s) => s.id === 'initial')!).y).toBeLessThanOrEqual(40);
    for (const s of laidOut) {
      const rect = stateRect(s);
      expect(rect.y, s.id).toBeGreaterThanOrEqual(0);
      expect(bottom(rect), s.id).toBeLessThanOrEqual(view.height);
      expect(rect.x + rect.width, s.id).toBeLessThanOrEqual(view.width);
    }
    for (const { from, bounds } of levelEdges(laidOut)) {
      expect(bounds.x, from).toBeGreaterThanOrEqual(0);
      expect(bounds.y, from).toBeGreaterThanOrEqual(0);
      expect(bounds.x + bounds.width, from).toBeLessThanOrEqual(view.width);
      expect(bottom(bounds), from).toBeLessThanOrEqual(view.height);
    }
  });
});
