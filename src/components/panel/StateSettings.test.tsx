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

function show(selected: State, models: string[] = []) {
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
      models={models}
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

    expect(screen.getByRole('checkbox', { name: 'For each' })).toBeChecked();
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

  it('B28: hides "One git worktree per run" while "For each" is unchecked', () => {
    show(subworkflow());

    expect(screen.getByRole('checkbox', { name: 'For each' })).not.toBeChecked();
    expect(screen.queryByLabelText('One git worktree per run')).toBeNull();
  });

  it('B26: checking "For each" of a sub-workflow state shows the select of the sources', async () => {
    show(subworkflow());

    await userEvent.click(screen.getByRole('checkbox', { name: 'For each' }));

    expect(screen.getByLabelText('Source')).toBeInTheDocument();
    expect(screen.getByLabelText('One git worktree per run')).toBeEnabled();
  });

  it.each<StateKind>(['agent', 'human', 'box'])('shows both fields for a box of kind %s', (kind) => {
    show(state('tasks_box', kind, { children: inner, foreach: 'tasks("ready")' }));

    expect(screen.getByRole('checkbox', { name: 'For each' })).toBeChecked();
    expect(screen.getByLabelText('One git worktree per run')).toBeEnabled();
  });

  it.each<StateKind>(['agent', 'human', 'box', 'final'])('shows no worktree checkbox for a %s state with no children', (kind) => {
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

  it('B28: "Max in parallel" is hidden for a state with no foreach', () => {
    show(subworkflow());

    expect(screen.queryByLabelText('Max in parallel')).toBeNull();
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

  it.each<StateKind>(['agent', 'box', 'human', 'subworkflow'])('shows no "Result" for a %s state', (kind) => {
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

const suggestions = (input: HTMLElement) =>
  Array.from(document.getElementById(input.getAttribute('list')!)!.querySelectorAll('option')).map(
    (option) => option.value,
  );

describe('StateSettings of the kind Box (B19)', () => {
  it('offers "Box" and not "Tool" in the Kind select', () => {
    show(state('dev', 'agent'));

    const kinds = within(screen.getByLabelText('Kind')).getAllByRole('option').map((option) => option.textContent);
    expect(kinds.some((text) => text!.endsWith(' Box'))).toBe(true);
    expect(kinds.some((text) => text!.includes('Tool'))).toBe(false);
  });

  it('picking "Box" calls update_state with the kind box', async () => {
    show(state('dev', 'agent'));
    const kind = screen.getByLabelText('Kind');
    const box = within(kind).getAllByRole('option').find((option) => option.textContent!.endsWith(' Box'))!;

    await userEvent.selectOptions(kind, box);

    expect(run).toHaveBeenLastCalledWith('kind', 'update_state', { state: 'dev', kind: 'box' });
  });

  it('shows no Model, Effort, Allowed tools nor Max turns for a box', () => {
    show(state('group', 'box', { children: inner }));

    expect(screen.getByLabelText('Kind')).toHaveValue('box');
    expect(screen.queryByLabelText('Model')).toBeNull();
    expect(screen.queryByLabelText('Effort')).toBeNull();
    expect(screen.queryByText('Allowed tools')).toBeNull();
    expect(screen.queryByLabelText('Max turns')).toBeNull();
  });
});

describe('StateSettings model inherit (B20)', () => {
  it('A2: offers inherit as the first model of an agent, before the other models', () => {
    show(state('dev', 'agent'), ['claude-sonnet-5-5', 'gpt-5']);

    expect(suggestions(screen.getByLabelText('Model'))).toEqual(['inherit', 'claude-sonnet-5-5', 'gpt-5']);
  });

  it('A2: choosing inherit calls update_state with the model inherit', async () => {
    show(state('dev', 'agent', { model: 'gpt-5' }), ['gpt-5']);
    const model = screen.getByLabelText('Model');

    await userEvent.clear(model);
    await userEvent.type(model, 'inherit{Enter}');

    expect(run).toHaveBeenLastCalledWith('model', 'update_state', { state: 'dev', model: 'inherit' });
  });
});

describe('StateSettings of the kind Script (B7, B8, B12)', () => {
  it('offers "Script" in the Kind select and picking it saves the kind', async () => {
    show(state('dev', 'agent'));
    const kind = screen.getByLabelText('Kind');
    const option = within(kind).getAllByRole('option').find((o) => o.textContent!.endsWith(' Script'))!;

    await userEvent.selectOptions(kind, option);

    expect(run).toHaveBeenLastCalledWith('kind', 'update_state', { state: 'dev', kind: 'script' });
  });

  it('shows the Language and the Code of a script step, and no Model', () => {
    show(state('sh', 'script', { language: 'bash', script: 'exit 0' }));

    expect(screen.getByLabelText('Language')).toBeInTheDocument();
    expect(screen.getByLabelText('Code')).toHaveValue('exit 0');
    expect(screen.queryByLabelText('Model')).toBeNull();
  });

  it('shows no Language for an agent step', () => {
    show(state('dev', 'agent'));

    expect(screen.queryByLabelText('Language')).toBeNull();
  });

  it('adds the transitions of a script step with the events 0, then 1', async () => {
    const { unmount } = show(state('sh', 'script'));
    await userEvent.click(screen.getByRole('button', { name: 'Add a transition' }));
    expect(run).toHaveBeenLastCalledWith('transitions', 'add_transition', { state: 'sh', event: '0', target: 'end' });
    unmount();

    show(state('sh', 'script', { transitions: [{ event: '0', target: 'end', cond: '' }] }));
    await userEvent.click(screen.getByRole('button', { name: 'Add a transition' }));
    expect(run).toHaveBeenLastCalledWith('transitions', 'add_transition', { state: 'sh', event: '1', target: 'end' });
  });
});
