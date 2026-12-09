import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { Selection, State, StateKind, Workflow } from '../../types';

const { callTool } = vi.hoisted(() => ({ callTool: vi.fn() }));
vi.mock('../../api', () => ({ callTool }));

import { SettingsTab } from './SettingsTab';

function state(id: string, name: string, kind: StateKind, extra: Partial<State> = {}): State {
  return {
    id,
    name,
    kind,
    position: { x: 0, y: 0 },
    model: null,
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
        state('dev-start', 'Start', 'initial', { transitions: [{ event: '', target: 'plan', cond: '' }] }),
        state('plan', 'Plan', 'agent', { transitions: [{ event: 'plan.ready', target: 'code', cond: '' }] }),
        state('code', 'Write code', 'agent', { transitions: [{ event: 'code.written', target: 'test', cond: '' }] }),
        state('test', 'Run tests', 'tool', {
          transitions: [
            { event: 'tests.failed', target: 'code', cond: 'exit_code != 0' },
            { event: 'tests.ok', target: 'dev-end', cond: 'exit_code == 0' },
          ],
        }),
        state('dev-end', 'Done', 'final'),
      ],
    }),
    state('end', 'End', 'final'),
  ],
  messages: [],
};

const onSelect = vi.fn();

function renderTab(selection: Selection) {
  return render(
    <SettingsTab
      workspace="dev"
      workflow={workflow}
      selection={selection}
      onSelect={onSelect}
      workspaces={[]}
      models={[]}
    />,
  );
}

const ids = { workspace: 'dev', workflow: 'tdd' };
/** The steps of the box "Developer" except its Initial step. */
const devTargets = ['Plan', 'Write code', 'Run tests', 'Done'];
const optionTexts = (select: HTMLElement) => within(select).getAllByRole('option').map((option) => option.textContent);

beforeEach(() => {
  callTool.mockReset();
  callTool.mockResolvedValue(undefined);
  onSelect.mockReset();
});

describe('SettingsTab with a selected Initial step', () => {
  it('shows only a "First step" select of its siblings except itself', () => {
    renderTab({ type: 'state', id: 'dev-start' });

    const first = screen.getByLabelText('First step');
    expect(first).toHaveValue('plan');
    expect(optionTexts(first)).toEqual(devTargets);
    expect(screen.getAllByRole('combobox')).toHaveLength(1);
    expect(screen.queryAllByRole('textbox')).toHaveLength(0);
    expect(screen.queryAllByRole('button')).toHaveLength(0);
  });

  it('points the Initial step to the picked step with update_transition', async () => {
    renderTab({ type: 'state', id: 'dev-start' });

    await userEvent.selectOptions(screen.getByLabelText('First step'), 'Write code');

    expect(callTool).toHaveBeenCalledTimes(1);
    expect(callTool).toHaveBeenCalledWith('update_transition', { ...ids, state: 'dev-start', index: 0, target: 'code' });
  });
});

describe('SettingsTab with a selected transition', () => {
  const testsOk: Selection = { type: 'transition', from: 'test', idx: 1 };

  it('shows its event, condition, source chip, target select and "Delete transition"', () => {
    renderTab(testsOk);

    expect(screen.getByLabelText('Event')).toHaveValue('tests.ok');
    expect(screen.getByLabelText('Condition')).toHaveValue('exit_code == 0');
    const source = screen.getByText('Run tests', { selector: '.chip' });
    expect(source).toHaveAttribute('data-ref', 'test');
    const target = screen.getByLabelText('Target');
    expect(target).toHaveValue('dev-end');
    expect(optionTexts(target)).toEqual(devTargets);
    expect(screen.getByRole('button', { name: 'Delete transition' })).toBeInTheDocument();
  });

  it('selects the source state when its chip is clicked', async () => {
    renderTab(testsOk);

    await userEvent.click(screen.getByText('Run tests', { selector: '.chip' }));

    expect(onSelect).toHaveBeenCalledWith({ type: 'state', id: 'test' });
  });

  it('saves the event, the condition and the target with update_transition', async () => {
    renderTab(testsOk);
    const transition = { ...ids, state: 'test', index: 1 };

    const event = screen.getByLabelText('Event');
    await userEvent.clear(event);
    await userEvent.type(event, 'x{Enter}');
    expect(callTool).toHaveBeenLastCalledWith('update_transition', { ...transition, event: 'x' });

    const cond = screen.getByLabelText('Condition');
    await userEvent.clear(cond);
    await userEvent.type(cond, 'y{Enter}');
    expect(callTool).toHaveBeenLastCalledWith('update_transition', { ...transition, cond: 'y' });

    await userEvent.selectOptions(screen.getByLabelText('Target'), 'Write code');
    expect(callTool).toHaveBeenLastCalledWith('update_transition', { ...transition, target: 'code' });
  });

  it('deletes the transition with delete_transition and selects its source', async () => {
    renderTab(testsOk);

    await userEvent.click(screen.getByRole('button', { name: 'Delete transition' }));

    expect(callTool).toHaveBeenCalledWith('delete_transition', { ...ids, state: 'test', index: 1 });
    expect(onSelect).toHaveBeenCalledWith({ type: 'state', id: 'test' });
  });

  it('shows a delete_transition error next to the button and keeps the selection', async () => {
    callTool.mockRejectedValue(new Error('The Initial step has exactly one transition.'));
    renderTab(testsOk);
    const button = screen.getByRole('button', { name: 'Delete transition' });

    await userEvent.click(button);

    const error = await within(button.parentElement as HTMLElement).findByText('The Initial step has exactly one transition.');
    expect(error).toHaveClass('err');
    expect(onSelect).not.toHaveBeenCalled();
  });

  it('B61: clears "The event is required." under the event field after a successful condition change', async () => {
    callTool.mockImplementation(async (_tool: string, args: { event?: string }) => {
      if (args.event === '') throw new Error('The event is required.');
    });
    renderTab(testsOk);
    const event = screen.getByLabelText('Event');
    await userEvent.clear(event);
    await userEvent.keyboard('{Enter}');
    expect(await screen.findByText('The event is required.')).toBeInTheDocument();

    const cond = screen.getByLabelText('Condition');
    await userEvent.clear(cond);
    await userEvent.type(cond, 'exit_code == 1{Enter}');

    await waitFor(() => expect(screen.queryByText('The event is required.')).toBeNull());
    expect(event).not.toHaveClass('bad');
    expect(event).toHaveValue('tests.ok');
  });

  it('shows only the target select for the transition of an Initial step', async () => {
    renderTab({ type: 'transition', from: 'dev-start', idx: 0 });

    const target = screen.getByLabelText('Target');
    expect(target).toHaveValue('plan');
    expect(optionTexts(target)).toEqual(devTargets);
    expect(screen.getAllByRole('combobox')).toHaveLength(1);
    expect(screen.queryAllByRole('textbox')).toHaveLength(0);
    expect(screen.queryAllByRole('button')).toHaveLength(0);

    await userEvent.selectOptions(target, 'Write code');
    expect(callTool).toHaveBeenCalledWith('update_transition', { ...ids, state: 'dev-start', index: 0, target: 'code' });
  });

  it('shows "The event is required." under the event field, marked bad, when update_transition rejects it', async () => {
    callTool.mockRejectedValue(new Error('The event is required.'));
    renderTab(testsOk);
    const event = screen.getByLabelText('Event');

    await userEvent.clear(event);
    await userEvent.keyboard('{Enter}');

    expect(callTool).toHaveBeenCalledWith('update_transition', { ...ids, state: 'test', index: 1, event: '' });
    const field = event.closest('.field') as HTMLElement;
    expect(await within(field).findByText('The event is required.')).toHaveClass('err');
    expect(event).toHaveClass('bad');
    expect(event).toHaveValue('');
  });
});

describe('T17 acceptance', () => {
  it('A1: the Initial step of "Developer" points to "Write code"; an empty event of "tests.ok" is required', async () => {
    const { unmount } = renderTab({ type: 'state', id: 'dev-start' });
    await userEvent.selectOptions(screen.getByLabelText('First step'), 'Write code');
    expect(callTool).toHaveBeenLastCalledWith('update_transition', { ...ids, state: 'dev-start', index: 0, target: 'code' });
    unmount();

    callTool.mockRejectedValue(new Error('The event is required.'));
    renderTab({ type: 'transition', from: 'test', idx: 1 });
    const event = screen.getByLabelText('Event');
    await userEvent.clear(event);
    await userEvent.keyboard('{Enter}');

    expect(await within(event.closest('.field') as HTMLElement).findByText('The event is required.')).toBeInTheDocument();
    expect(event).toHaveClass('bad');
  });
});

describe('SettingsTab transition event back to its saved value (B61)', () => {
  it('clears "The event is required." once the saved event is typed back, calling no other tool', async () => {
    callTool.mockImplementation(async (_tool: string, args: { event?: string }) => {
      if (args.event === '') throw new Error('The event is required.');
    });
    renderTab({ type: 'transition', from: 'test', idx: 1 });
    const event = screen.getByLabelText('Event');
    await userEvent.clear(event);
    await userEvent.tab();
    expect(await screen.findByText('The event is required.')).toBeInTheDocument();

    await userEvent.type(event, 'tests.ok');
    await userEvent.tab();

    expect(screen.queryByText('The event is required.')).toBeNull();
    expect(event).not.toHaveClass('bad');
    expect(event).toHaveValue('tests.ok');
    expect(callTool).toHaveBeenCalledTimes(1);
  });
});
