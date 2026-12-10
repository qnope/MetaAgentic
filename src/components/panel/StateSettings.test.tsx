import { render, screen } from '@testing-library/react';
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
const tools: PanelTools = {
  run,
  error: () => '',
  invalid: () => false,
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
