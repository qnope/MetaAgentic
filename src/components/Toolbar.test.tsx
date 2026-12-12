import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { callTool } = vi.hoisted(() => ({ callTool: vi.fn() }));
vi.mock('../api', () => ({ callTool }));

import { autoLayout, statePositions } from '../autoLayout';
import type { State, StateKind } from '../types';
import Toolbar from './Toolbar';

function state(id: string, name: string, kind: StateKind, children: State[] = []): State {
  return {
    id,
    name,
    kind,
    position: { x: 0, y: 0 },
    model: null,
    tools: [],
    max_turns: null,
    effort: null,
    prompt: '',
    subworkflow: null,
    transitions: [],
    children,
    collapsed: false,
  };
}

beforeEach(() => {
  callTool.mockReset();
});

describe('Toolbar', () => {
  it.each([
    ['+ Agent', 'agent', 'New agent'],
    ['+ Box', 'box', 'New box'],
    ['+ Human', 'human', 'Validation'],
    ['+ Script', 'script', 'New script'],
    ['+ Sub-workflow', 'subworkflow', 'Sub-workflow'],
    ['+ Final', 'final', 'End'],
  ])('"%s" adds a %s state named "%s" at the top level, then reports its id', async (button, kind, name) => {
    callTool.mockResolvedValue({ id: 'new-state', name, kind });
    const onAdded = vi.fn();
    render(<Toolbar workspace="dev" workflow="tdd" states={[]} onAdded={onAdded} />);

    await userEvent.click(screen.getByRole('button', { name: button }));

    expect(callTool).toHaveBeenCalledTimes(1);
    expect(callTool).toHaveBeenCalledWith('add_state', { workspace: 'dev', workflow: 'tdd', kind, name });
    expect(callTool.mock.calls[0][1]).not.toHaveProperty('parent');
    expect(onAdded).toHaveBeenCalledWith('new-state');
  });

  it('has no "+ Initial" button and no "Run" button: the six add buttons and "Arrange"', () => {
    render(<Toolbar workspace="dev" workflow="tdd" states={[]} onAdded={vi.fn()} />);

    expect(screen.getAllByRole('button')).toHaveLength(7);
    expect(screen.queryByRole('button', { name: /initial/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /run/i })).toBeNull();
  });

  it('B18: has a "+ Box" button and no "+ Tool" button', () => {
    render(<Toolbar workspace="dev" workflow="tdd" states={[]} onAdded={vi.fn()} />);

    expect(screen.getByRole('button', { name: '+ Box' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '+ Tool' })).toBeNull();
  });

  it('reports the error of add_state and selects nothing', async () => {
    callTool.mockRejectedValue(new Error('A state named "New agent" already exists.'));
    const onAdded = vi.fn();
    const onError = vi.fn();
    render(<Toolbar workspace="dev" workflow="tdd" states={[]} onAdded={onAdded} onError={onError} />);

    await userEvent.click(screen.getByRole('button', { name: '+ Agent' }));

    expect(onError).toHaveBeenCalledWith('A state named "New agent" already exists.');
    expect(onAdded).not.toHaveBeenCalled();
  });
});

describe('Toolbar "Arrange" (B18)', () => {
  it('lays out the whole workflow again and saves every position with set_positions', async () => {
    callTool.mockResolvedValue(null);
    const initial = state('initial', 'Initial', 'initial');
    initial.transitions = [{ event: '', target: 'box', cond: '' }];
    const inner = state('in-initial', 'Initial', 'initial');
    inner.transitions = [{ event: '', target: 'x', cond: '' }];
    const box = state('box', 'Box', 'agent', [inner, state('x', 'X', 'agent')]);
    box.transitions = [{ event: 'done', target: 'end', cond: '' }];
    const states = [state('end', 'End', 'final'), box, initial];
    render(<Toolbar workspace="dev" workflow="tdd" states={states} onAdded={vi.fn()} />);

    await userEvent.click(screen.getByRole('button', { name: 'Arrange' }));

    const positions = statePositions(await autoLayout(states));
    await waitFor(() =>
      expect(callTool).toHaveBeenCalledWith('set_positions', { workspace: 'dev', workflow: 'tdd', positions }),
    );
    expect(callTool).toHaveBeenCalledTimes(1);
    expect(positions.find((p) => p.state === 'end')!.y).toBeGreaterThan(positions.find((p) => p.state === 'box')!.y);
  });

  it('reports the error of set_positions', async () => {
    callTool.mockRejectedValue(new Error('The state "x" does not exist.'));
    const onError = vi.fn();
    render(<Toolbar workspace="dev" workflow="tdd" states={[state('initial', 'Initial', 'initial')]} onAdded={vi.fn()} onError={onError} />);

    await userEvent.click(screen.getByRole('button', { name: 'Arrange' }));

    await waitFor(() => expect(onError).toHaveBeenCalledWith('The state "x" does not exist.'));
  });
});

describe('Toolbar names (B52)', () => {
  /** Top level: Initial, "End", "New agent", and a box "Developer" that holds "New box 2", "Validation" and its own "End 2". */
  const states = [
    state('initial', 'Initial', 'initial'),
    state('end', 'End', 'final'),
    state('new-agent', 'New agent', 'agent'),
    state('developer', 'Developer', 'agent', [
      state('dev-initial', 'Initial', 'initial'),
      state('new-box-2', 'new BOX 2', 'box'),
      state('validation', 'Validation', 'human'),
      state('dev-end', 'End 2', 'final'),
    ]),
  ];

  it.each([
    ['+ Agent', 'agent', 'New agent 2'],
    ['+ Box', 'box', 'New box'],
    ['+ Human', 'human', 'Validation 2'],
    ['+ Sub-workflow', 'subworkflow', 'Sub-workflow'],
    ['+ Final', 'final', 'End 2'],
  ])('"%s" adds a %s state with the first name no other state takes: "%s"', async (button, kind, name) => {
    callTool.mockResolvedValue({ id: 'new-state', name, kind });
    render(<Toolbar workspace="dev" workflow="tdd" states={states} onAdded={vi.fn()} />);

    await userEvent.click(screen.getByRole('button', { name: button }));

    expect(callTool).toHaveBeenCalledWith('add_state', { workspace: 'dev', workflow: 'tdd', kind, name });
  });

  it('skips every taken number, and a Final name taken by a state that is not a Final step at any depth', async () => {
    callTool.mockResolvedValue({ id: 'new-state' });
    const taken = [
      state('end', 'End', 'final'),
      state('box', 'Box', 'agent', [state('end-2', 'End 2', 'agent'), state('box-end', 'End 3', 'final')]),
    ];
    render(<Toolbar workspace="dev" workflow="tdd" states={taken} onAdded={vi.fn()} />);

    await userEvent.click(screen.getByRole('button', { name: '+ Final' }));

    expect(callTool).toHaveBeenCalledWith('add_state', { workspace: 'dev', workflow: 'tdd', kind: 'final', name: 'End 3' });
  });
});
