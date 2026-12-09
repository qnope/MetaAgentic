import { renderHook, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { callTool } = vi.hoisted(() => ({ callTool: vi.fn() }));
vi.mock('./api', () => ({ callTool }));

import type { State, StateKind, Workflow, WorkflowRef } from './types';
import { useAutoLayout } from './useAutoLayout';

function state(id: string, kind: StateKind, targets: [string, string][] = [], children: State[] = []): State {
  return {
    id,
    name: id,
    kind,
    position: { x: 0, y: 0 },
    model: null,
    temperature: null,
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

function workflow(states: State[]): Workflow {
  return {
    id: 'tdd',
    name: 'TDD',
    updated: 0,
    settings: { default_model: 'm', max_iterations: 10, mode: 'sequential', default_effort: null },
    states,
    messages: [],
  };
}

const ref: WorkflowRef = { workspace: 'dev', workflow: 'tdd' };
const base = () => [
  state('initial', 'initial', [['', 'a']]),
  state('a', 'agent', [['done', 'end']], [state('in-initial', 'initial', [['', 'x']]), state('x', 'agent')]),
  state('end', 'final'),
];
const setPositionsCalls = () => callTool.mock.calls.filter(([name]) => name === 'set_positions');

function render(states: State[]) {
  return renderHook((props: { ref: WorkflowRef | null; workflow: Workflow | null }) => useAutoLayout(props.ref, props.workflow), {
    initialProps: { ref, workflow: workflow(states) },
  });
}

beforeEach(() => {
  callTool.mockReset();
  callTool.mockResolvedValue(null);
});

describe('useAutoLayout', () => {
  it('lays out and saves every state once when a reload of workflow-changed brings a new state (B16)', async () => {
    const { rerender } = render(base());

    rerender({ ref, workflow: workflow([...base(), state('b', 'tool')]) });

    await waitFor(() => expect(setPositionsCalls()).toHaveLength(1));
    const [, args] = setPositionsCalls()[0];
    expect(args.workspace).toBe('dev');
    expect(args.workflow).toBe('tdd');
    expect(args.positions.map((p: { state: string }) => p.state).sort()).toEqual(
      ['a', 'b', 'end', 'in-initial', 'initial', 'x'],
    );
    for (const p of args.positions) {
      expect(typeof p.x).toBe('number');
      expect(typeof p.y).toBe('number');
    }
  });

  it('lays out again when a transition is added or deleted (B16)', async () => {
    const { rerender } = render(base());
    const withTransition = base();
    withTransition[1].children[1].transitions.push({ event: 'loop', target: 'in-initial', cond: '' });

    rerender({ ref, workflow: workflow(withTransition) });
    await waitFor(() => expect(setPositionsCalls()).toHaveLength(1));
    rerender({ ref, workflow: workflow(base()) });
    await waitFor(() => expect(setPositionsCalls()).toHaveLength(2));
  });

  it('keeps a position moved by hand: no layout when only a position changes (B17)', async () => {
    const { rerender } = render(base());
    const moved = base();
    moved[1].position = { x: 400, y: 300 };
    moved[1].children[1].position = { x: 80, y: 90 };

    rerender({ ref, workflow: workflow(moved) });
    // A later structural change shows that the move itself saved nothing.
    rerender({ ref, workflow: workflow([...moved, state('b', 'tool')]) });

    await waitFor(() => expect(setPositionsCalls()).toHaveLength(1));
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(setPositionsCalls()).toHaveLength(1);
  });

  it('does not lay out a workflow on its first load', async () => {
    const { rerender } = render(base());
    const other = { workspace: 'dev', workflow: 'other' };

    rerender({ ref: other, workflow: { ...workflow([state('initial', 'initial')]), id: 'other' } });
    rerender({ ref: other, workflow: { ...workflow([state('initial', 'initial'), state('b', 'tool')]), id: 'other' } });

    await waitFor(() => expect(setPositionsCalls()).toHaveLength(1));
    expect(setPositionsCalls()[0][1].workflow).toBe('other');
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(setPositionsCalls()).toHaveLength(1);
  });
});
