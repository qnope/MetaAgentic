import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { Selection, State, StateKind, Workflow } from '../../types';

const { callTool } = vi.hoisted(() => ({ callTool: vi.fn() }));
vi.mock('../../api', () => ({ callTool }));

import { PromptTab } from './PromptTab';

function state(id: string, name: string, kind: StateKind, extra: Partial<State> = {}): State {
  return {
    id,
    name,
    kind,
    position: { x: 0, y: 0 },
    model: kind === 'agent' || kind === 'tool' ? 'claude-sonnet-5-5' : null,
    temperature: null,
    tools: [],
    max_turns: null,
    effort: null,
    prompt: '',
    subworkflow: null,
    transitions: [],
    children: [],
    collapsed: false,
    ...extra,
  };
}

const reviewer = state('reviewer', 'Reviewer', 'agent', { prompt: 'abc' });

const workflow: Workflow = {
  id: 'tdd',
  name: 'TDD',
  updated: 0,
  settings: { default_model: 'claude-sonnet-5-5', max_iterations: 10, mode: 'sequential', default_effort: null },
  states: [
    state('start', 'Start', 'initial', { transitions: [{ event: '', target: 'dev', cond: '' }] }),
    state('dev', 'Developer', 'agent', {
      transitions: [{ event: 'done', target: 'end', cond: '' }],
      children: [
        state('inner-start', 'Start', 'initial', { transitions: [{ event: '', target: 'reviewer', cond: '' }] }),
        reviewer,
        state('check', 'Check', 'human', { prompt: 'Validate?' }),
        state('inner-end', 'Done', 'final'),
      ],
    }),
    state('end', 'End', 'final'),
  ],
  messages: [],
};

function renderTab(selection: Selection) {
  return render(<PromptTab workspace="dev" workflow={workflow} selection={selection} />);
}

beforeEach(() => {
  callTool.mockReset();
  callTool.mockResolvedValue(undefined);
});

describe('PromptTab', () => {
  it('shows the prompt of a selected agent at any depth and its character count', () => {
    renderTab({ type: 'state', id: 'reviewer' });

    expect(screen.getByRole('textbox')).toHaveValue('abc');
    expect(screen.getByText('3 characters')).toBeInTheDocument();
    expect(screen.getByText('Reviewer')).toBeInTheDocument();
  });

  it('shows the prompt of a selected human state', () => {
    renderTab({ type: 'state', id: 'check' });

    expect(screen.getByRole('textbox')).toHaveValue('Validate?');
    expect(screen.getByText('9 characters')).toBeInTheDocument();
  });

  it('saves the typed prompt with update_state and updates the count', async () => {
    renderTab({ type: 'state', id: 'reviewer' });

    await userEvent.type(screen.getByRole('textbox'), 'd');

    expect(callTool).toHaveBeenLastCalledWith('update_state', {
      workspace: 'dev',
      workflow: 'tdd',
      state: 'reviewer',
      prompt: 'abcd',
    });
    expect(screen.getByText('4 characters')).toBeInTheDocument();
  });

  it('saves a new line typed in the prompt', () => {
    renderTab({ type: 'state', id: 'reviewer' });

    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'abc\nRefuse a diff without tests.' } });

    expect(callTool).toHaveBeenCalledWith('update_state', {
      workspace: 'dev',
      workflow: 'tdd',
      state: 'reviewer',
      prompt: 'abc\nRefuse a diff without tests.',
    });
    expect(screen.getByText('32 characters')).toBeInTheDocument();
  });

  it.each<[string, Selection, string]>([
    ['an Initial step', { type: 'state', id: 'start' }, 'An initial state has no system prompt.'],
    ['a Final step', { type: 'state', id: 'inner-end' }, 'A final state has no system prompt.'],
    ['a transition', { type: 'transition', from: 'dev', idx: 0 }, 'A transition has no system prompt.'],
    [
      'no selection',
      null,
      'Select an agent in the graph or in “Element” to write its system prompt.',
    ],
  ])('shows a message and no textarea for %s', (_, selection, message) => {
    renderTab(selection);

    expect(screen.getByText(message)).toBeInTheDocument();
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
  });
});
