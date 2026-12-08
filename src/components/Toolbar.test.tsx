import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { callTool } = vi.hoisted(() => ({ callTool: vi.fn() }));
vi.mock('../api', () => ({ callTool }));

import type { State, StateKind } from '../types';
import Toolbar from './Toolbar';

function state(id: string, name: string, kind: StateKind, children: State[] = []): State {
  return {
    id,
    name,
    kind,
    position: { x: 0, y: 0 },
    model: null,
    temperature: null,
    tools: [],
    max_turns: null,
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
    ['+ Tool', 'tool', 'New tool'],
    ['+ Human', 'human', 'Validation'],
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

  it('has no "+ Initial" button and no "Run" button', () => {
    render(<Toolbar workspace="dev" workflow="tdd" states={[]} onAdded={vi.fn()} />);

    expect(screen.getAllByRole('button')).toHaveLength(5);
    expect(screen.queryByRole('button', { name: /initial/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /run/i })).toBeNull();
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

describe('Toolbar names (B52)', () => {
  /** Top level: Initial, "End", "New agent", and a box "Developer" that holds "New tool 2", "Validation" and its own "End 2". */
  const states = [
    state('initial', 'Initial', 'initial'),
    state('end', 'End', 'final'),
    state('new-agent', 'New agent', 'agent'),
    state('developer', 'Developer', 'agent', [
      state('dev-initial', 'Initial', 'initial'),
      state('new-tool-2', 'new TOOL 2', 'tool'),
      state('validation', 'Validation', 'human'),
      state('dev-end', 'End 2', 'final'),
    ]),
  ];

  it.each([
    ['+ Agent', 'agent', 'New agent 2'],
    ['+ Tool', 'tool', 'New tool'],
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
