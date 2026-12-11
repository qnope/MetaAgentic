import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { State, StateKind, Workflow } from '../../types';
import type { PanelTools } from './SettingsTab';
import { StateSettings } from './StateSettings';

vi.mock('../../api', () => ({ callTool: vi.fn().mockResolvedValue([]) }));

function state(id: string, kind: StateKind, extra: Partial<State> = {}): State {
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
    transitions: [],
    children: [],
    collapsed: false,
    ...extra,
  };
}

const inner = [state('in', 'initial'), state('dev', 'agent'), state('done', 'final')];

const run = vi.fn<PanelTools['run']>();
let errors: Record<string, string> = {};
const tools: PanelTools = {
  run,
  error: (field) => errors[field] ?? '',
  invalid: (field) => Boolean(errors[field]),
  setError: () => {},
  clearError: () => {},
};

function show(selected: State) {
  const workflow: Workflow = {
    id: 'plan-dev-review',
    name: 'Plan dev review',
    updated: 0,
    settings: { default_model: 'gpt-5', max_iterations: 10, mode: 'parallel', default_effort: null },
    states: [state('start', 'initial'), selected, state('end', 'final')],
    messages: [],
  };
  return render(
    <StateSettings
      workspace="dev"
      workflow={workflow}
      state={selected}
      onSelect={() => {}}
      workspaces={[]}
      models={[]}
      tools={tools}
    />,
  );
}

const subworkflow = (extra: Partial<State> = {}) =>
  state('tasks', 'subworkflow', { subworkflow: { workspace: 'dev', workflow: 'dev-review-task' }, ...extra });

beforeEach(() => {
  errors = {};
  run.mockReset();
  run.mockResolvedValue(true);
});

describe('StateSettings of a "for each" sub-workflow state or box (B21)', () => {
  it('A2: shows "For each" and "One git worktree per run" for a sub-workflow state', () => {
    show(subworkflow({ foreach: 'tasks("ready")', worktree: true }));

    expect(screen.getByLabelText('For each')).toHaveValue('tasks("ready")');
    const worktree = screen.getByLabelText('One git worktree per run');
    expect(worktree).toBeChecked();
    expect(worktree).toBeEnabled();
  });

  it('A2: checking "One git worktree per run" calls update_state with worktree true', async () => {
    show(subworkflow({ foreach: 'tasks("ready")' }));
    const worktree = screen.getByLabelText('One git worktree per run');
    expect(worktree).not.toBeChecked();

    await userEvent.click(worktree);

    expect(run).toHaveBeenCalledWith('worktree', 'update_state', { state: 'tasks', worktree: true });
  });

  it('A2: disables "One git worktree per run" while "For each" is empty', () => {
    show(subworkflow());

    expect(screen.getByLabelText('For each')).toHaveValue('');
    expect(screen.getByLabelText('One git worktree per run')).toBeDisabled();
  });

  it('saves the "For each" call of a sub-workflow state with update_state', async () => {
    show(subworkflow());

    await userEvent.type(screen.getByLabelText('For each'), 'tasks("ready"){Enter}');

    expect(run).toHaveBeenLastCalledWith('foreach', 'update_state', { state: 'tasks', foreach: 'tasks("ready")' });
  });

  it.each<StateKind>(['agent', 'human', 'tool'])('shows both fields for a box of kind %s', (kind) => {
    show(state('tasks_box', kind, { children: inner, foreach: 'tasks("ready")' }));

    expect(screen.getByLabelText('For each')).toHaveValue('tasks("ready")');
    expect(screen.getByLabelText('One git worktree per run')).toBeEnabled();
  });

  it.each<StateKind>(['agent', 'human', 'tool', 'final'])('shows no worktree checkbox for a %s state with no children', (kind) => {
    show(state('one', kind));

    expect(screen.queryByLabelText('One git worktree per run')).toBeNull();
  });
});

describe('StateSettings of inputs, outputs, max parallel and result (B29)', () => {
  it('shows the section "Inputs and outputs" of the selected state', () => {
    show(state('planify', 'agent', { outputs: [{ name: 'tasks', kind: 'value', type: 'list' }] }));

    const section = screen.getByRole('region', { name: 'Inputs and outputs' });
    expect(within(section).getByLabelText('Name of the output tasks')).toHaveValue('tasks');
  });

  it('A1: "Max in parallel" set to 4 calls update_state with max_parallel 4', async () => {
    show(subworkflow({ foreach: 'input("tasks")' }));
    const field = screen.getByLabelText('Max in parallel');
    expect(field).toHaveValue(null);

    await userEvent.type(field, '4{Enter}');

    expect(run).toHaveBeenLastCalledWith('max_parallel', 'update_state', { state: 'tasks', max_parallel: 4 });
  });

  it('"Max in parallel" set to 0 calls update_state with max_parallel 0, so that its error shows on the field', async () => {
    show(subworkflow({ foreach: 'input("tasks")', max_parallel: 4 }));
    const field = screen.getByLabelText('Max in parallel');

    await userEvent.clear(field);
    await userEvent.type(field, '0');
    await userEvent.tab();

    expect(run).toHaveBeenLastCalledWith('max_parallel', 'update_state', { state: 'tasks', max_parallel: 0 });
  });

  it('"Max in parallel" left empty saves null', async () => {
    show(subworkflow({ foreach: 'input("tasks")', max_parallel: 4 }));
    const field = screen.getByLabelText('Max in parallel');
    expect(field).toHaveValue(4);

    await userEvent.clear(field);
    await userEvent.tab();

    expect(run).toHaveBeenLastCalledWith('max_parallel', 'update_state', { state: 'tasks', max_parallel: null });
  });

  it('A2: "Max in parallel" is disabled for a state with no foreach', () => {
    show(subworkflow());

    expect(screen.getByLabelText('Max in parallel')).toBeDisabled();
  });

  it('A2: picking "failed" in "Result" of a Final step calls update_state with result failed', async () => {
    show(state('stop', 'final'));
    const result = screen.getByLabelText('Result');
    expect(result).toHaveValue('done');

    await userEvent.selectOptions(result, 'failed');

    expect(run).toHaveBeenLastCalledWith('result', 'update_state', { state: 'stop', result: 'failed' });
  });

  it('picking "done" in "Result" of a failed Final step calls update_state with result done', async () => {
    show(state('stop', 'final', { result: 'failed' }));

    await userEvent.selectOptions(screen.getByLabelText('Result'), 'done');

    expect(run).toHaveBeenLastCalledWith('result', 'update_state', { state: 'stop', result: 'done' });
  });

  it.each<StateKind>(['agent', 'tool', 'human', 'subworkflow'])('shows no "Result" for a %s state', (kind) => {
    show(state('one', kind));

    expect(screen.queryByLabelText('Result')).toBeNull();
  });

  it.each([
    ['max_parallel', subworkflow({ foreach: 'input("tasks")' }), 'Max in parallel'],
    ['result', state('stop', 'final'), 'Result'],
  ] as const)('shows the error of update_state on the field %s', (field, selected, label) => {
    errors = { [field]: `bad ${field}` };
    show(selected);

    expect(screen.getByLabelText(label)).toHaveClass('bad');
    expect(screen.getByText(`bad ${field}`)).toBeInTheDocument();
  });
});
