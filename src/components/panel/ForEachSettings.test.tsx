import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { State, StateKind, Workflow } from '../../types';
import { ForEachSettings } from './ForEachSettings';
import type { PanelTools } from './SettingsTab';

const { callTool } = vi.hoisted(() => ({ callTool: vi.fn() }));
vi.mock('../../api', () => ({ callTool }));

const PYTHON_TOOLS = ['tdd_progress', 'lint_code'];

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

/** A planner that produces the list `tasks` and the text `notes`. */
const planner = state('planner', 'agent', {
  outputs: [
    { name: 'tasks', kind: 'value', type: 'list' },
    { name: 'notes', kind: 'value', type: 'text' },
  ],
});

/** The inputs of a developer: the list `tasks` and the text `notes` of the planner. */
const INPUTS = [
  { name: 'tasks', from: 'planner.tasks', cond: '' },
  { name: 'notes', from: 'planner.notes', cond: '' },
];

const developer = (extra: Partial<State> = {}) => state('dev', 'agent', { inputs: INPUTS, ...extra });

const run = vi.fn<PanelTools['run']>();
const errors: Record<string, string> = {};
const tools: PanelTools = {
  run,
  error: (key) => errors[key] ?? '',
  invalid: () => false,
  setError: () => {},
  clearError: () => {},
};

function show(selected: State, others: State[] = []) {
  const workflow: Workflow = {
    id: 'tdd',
    name: 'TDD',
    updated: 0,
    settings: { default_model: 'gpt-5', max_iterations: 10, mode: 'sequential', default_effort: null },
    states: [state('start', 'initial'), planner, ...others, selected, state('end', 'final')],
    messages: [],
  };
  return render(<ForEachSettings workspace="dev" workflow={workflow} state={selected} tools={tools} />);
}

const forEach = () => screen.getByRole('checkbox', { name: 'For each' });
const source = () => screen.getByLabelText('Source');
const optionTexts = (select: HTMLElement) => within(select).getAllByRole('option').map((option) => option.textContent);
const inner = [state('in', 'initial'), state('x', 'agent'), state('done', 'final')];

beforeEach(() => {
  run.mockReset();
  run.mockResolvedValue(true);
  callTool.mockReset();
  callTool.mockImplementation(async (tool: string) => (tool === 'list_python_tools' ? PYTHON_TOOLS : undefined));
});

describe('ForEachSettings checkbox (B25)', () => {
  it('shows "For each" unchecked and no source, worktree nor max for an agent with no foreach', () => {
    show(developer());

    expect(forEach()).not.toBeChecked();
    expect(screen.queryByLabelText('Source')).toBeNull();
    expect(screen.queryByLabelText('Arguments')).toBeNull();
    expect(screen.queryByLabelText('Max in parallel')).toBeNull();
  });

  it.each<[string, State]>([
    ['a human state with no children', state('check', 'human')],
    ['a box with no children', state('group', 'box')],
    ['a Final step', state('stop', 'final')],
  ])('shows no "For each" for %s', (_name, selected) => {
    show(selected);

    expect(screen.queryByRole('checkbox', { name: 'For each' })).toBeNull();
  });

  it.each<[string, State]>([
    ['a sub-workflow state', state('sub', 'subworkflow', { foreach: 'input("tasks")' })],
    ['a box with children', state('group', 'box', { children: inner, foreach: 'input("tasks")' })],
  ])('shows "For each" checked for %s with a foreach', (_name, selected) => {
    show(selected);

    expect(forEach()).toBeChecked();
  });
});

describe('ForEachSettings sources (B26)', () => {
  it('lists the list inputs of the state as input("<name>"), then the Python tools of the workflow', async () => {
    show(developer());

    await userEvent.click(forEach());

    await waitFor(() =>
      expect(optionTexts(source())).toEqual(['— Choose a source —', 'input("tasks")', 'tdd_progress', 'lint_code']),
    );
    expect(callTool).toHaveBeenCalledWith('list_python_tools', { workspace: 'dev', workflow: 'tdd' });
  });

  it('A1: checking and picking the list input tasks saves foreach input("tasks")', async () => {
    show(developer());

    await userEvent.click(forEach());
    await userEvent.selectOptions(source(), 'input("tasks")');

    expect(run).toHaveBeenLastCalledWith('foreach', 'update_state', { state: 'dev', foreach: 'input("tasks")' });
    expect(screen.queryByLabelText('Arguments')).toBeNull();
  });

  it('A1: picking the Python tool tdd_progress and the arguments "ready" saves foreach tdd_progress("ready")', async () => {
    show(developer());

    await userEvent.click(forEach());
    await screen.findByRole('option', { name: 'tdd_progress' });
    await userEvent.selectOptions(source(), 'tdd_progress');
    await userEvent.type(screen.getByLabelText('Arguments'), '"ready"{Enter}');

    expect(run).toHaveBeenLastCalledWith('foreach', 'update_state', { state: 'dev', foreach: 'tdd_progress("ready")' });
  });
});

describe('ForEachSettings of a saved foreach (B27)', () => {
  it('checks the box, selects the tool tdd_progress and fills the arguments "ready"', async () => {
    show(developer({ foreach: 'tdd_progress("ready")' }));

    expect(forEach()).toBeChecked();
    await screen.findByRole('option', { name: 'lint_code' });
    expect(source()).toHaveValue('tdd_progress');
    expect(screen.getByLabelText('Arguments')).toHaveValue('"ready"');
  });

  it('selects the list input of input("tasks"), with no arguments', () => {
    show(developer({ foreach: 'input("tasks")' }));

    expect(forEach()).toBeChecked();
    expect(source()).toHaveValue('input("tasks")');
    expect(screen.queryByLabelText('Arguments')).toBeNull();
  });
});

describe('ForEachSettings unchecked (B28)', () => {
  it('saves foreach null and hides the source, the worktree and "Max in parallel"', async () => {
    const box = state('group', 'box', { children: inner, foreach: 'input("tasks")', inputs: INPUTS });
    const { rerender } = show(box);
    expect(screen.getByLabelText('One git worktree per run')).toBeInTheDocument();
    expect(screen.getByLabelText('Max in parallel')).toBeInTheDocument();

    await userEvent.click(forEach());

    expect(run).toHaveBeenLastCalledWith('foreach', 'update_state', { state: 'group', foreach: null });
    expect(forEach()).not.toBeChecked();
    expect(screen.queryByLabelText('Source')).toBeNull();
    expect(screen.queryByLabelText('One git worktree per run')).toBeNull();
    expect(screen.queryByLabelText('Max in parallel')).toBeNull();

    const workflow: Workflow = {
      id: 'tdd',
      name: 'TDD',
      updated: 0,
      settings: { default_model: 'gpt-5', max_iterations: 10, mode: 'sequential', default_effort: null },
      states: [planner, { ...box, foreach: null }],
      messages: [],
    };
    rerender(<ForEachSettings workspace="dev" workflow={workflow} state={{ ...box, foreach: null }} tools={tools} />);
    expect(forEach()).not.toBeChecked();
  });

  it('shows no worktree for an agent with no children', () => {
    show(developer({ foreach: 'input("tasks")' }));

    expect(screen.queryByLabelText('One git worktree per run')).toBeNull();
    expect(screen.getByLabelText('Max in parallel')).toBeInTheDocument();
  });
});

describe('ForEachSettings max in parallel (B29)', () => {
  it('A1: typing 3 and committing saves max_parallel 3', async () => {
    show(developer({ foreach: 'input("tasks")' }));

    await userEvent.type(screen.getByLabelText('Max in parallel'), '3{Enter}');

    expect(run).toHaveBeenLastCalledWith('max_parallel', 'update_state', { state: 'dev', max_parallel: 3 });
  });

  it('emptying the field saves max_parallel null', async () => {
    show(developer({ foreach: 'input("tasks")', max_parallel: 3 }));
    const field = screen.getByLabelText('Max in parallel');
    expect(field).toHaveValue(3);

    await userEvent.clear(field);
    await userEvent.tab();

    expect(run).toHaveBeenLastCalledWith('max_parallel', 'update_state', { state: 'dev', max_parallel: null });
  });
});

describe('ForEachSettings sources of other states (B19, B20, B21)', () => {
  const planifier = state('planifier', 'agent', {
    outputs: [
      { name: 'tasks', kind: 'files', path: 'out/{N}.md' },
      { name: 'items', kind: 'value', type: 'list' },
      { name: 'notes', kind: 'value', type: 'text' },
      { name: 'report', kind: 'file', path: 'r.md' },
    ],
  });

  it('B19: lists the files and list outputs of other states, not the text and file outputs', async () => {
    show(state('dev', 'agent'), [planifier]);

    await userEvent.click(forEach());

    await waitFor(() =>
      expect(optionTexts(source())).toEqual([
        '— Choose a source —',
        'planner.tasks',
        'planifier.tasks',
        'planifier.items',
        'tdd_progress',
        'lint_code',
      ]),
    );
  });

  it('B19: offers neither the state itself nor its children', async () => {
    const child = state('kid', 'agent', { outputs: [{ name: 'kids', kind: 'files', path: 'k{N}' }] });
    const box = state('group', 'box', {
      children: [state('in', 'initial'), child],
      outputs: [{ name: 'mine', kind: 'files', path: 'm{N}' }],
    });
    show(box);

    await userEvent.click(forEach());

    await screen.findByRole('option', { name: 'lint_code' });
    const texts = optionTexts(source());
    expect(texts).not.toContain('group.mine');
    expect(texts).not.toContain('kid.kids');
  });

  it('B20: picking planifier.tasks saves the input and the foreach in one update_state', async () => {
    show(developer(), [planifier]);

    await userEvent.click(forEach());
    await userEvent.selectOptions(source(), 'planifier.tasks');

    expect(run).toHaveBeenCalledTimes(1);
    expect(run).toHaveBeenLastCalledWith('foreach', 'update_state', {
      state: 'dev',
      inputs: [...INPUTS, { name: 'tasks2', from: 'planifier.tasks', cond: '' }],
      foreach: 'input("tasks2")',
    });
  });

  it('B20: names the input after the output when the name is free', async () => {
    show(state('dev', 'agent'), [planifier]);

    await userEvent.click(forEach());
    await userEvent.selectOptions(source(), 'planifier.tasks');

    expect(run).toHaveBeenLastCalledWith('foreach', 'update_state', {
      state: 'dev',
      inputs: [{ name: 'tasks', from: 'planifier.tasks', cond: '' }],
      foreach: 'input("tasks")',
    });
  });

  it('B21: an output that has an input is listed once as input("<name>") and picking it saves the foreach only', async () => {
    const dev = state('dev', 'agent', { inputs: [{ name: 'tasks', from: 'planifier.tasks', cond: '' }] });
    show(dev, [planifier]);

    await userEvent.click(forEach());
    await waitFor(() => expect(optionTexts(source())).toContain('input("tasks")'));
    const texts = optionTexts(source());
    expect(texts.filter((text) => text === 'input("tasks")')).toHaveLength(1);
    expect(texts).not.toContain('planifier.tasks');
    await userEvent.selectOptions(source(), 'input("tasks")');

    expect(run).toHaveBeenLastCalledWith('foreach', 'update_state', { state: 'dev', foreach: 'input("tasks")' });
  });

  it('shows the error of the tool under the Source and no input that was not saved', async () => {
    run.mockResolvedValue(false);
    errors.foreach = 'Unknown source planifier.tasks';
    show(state('dev', 'agent'), [planifier]);

    await userEvent.click(forEach());
    await userEvent.selectOptions(source(), 'planifier.tasks');

    expect(screen.getByText('Unknown source planifier.tasks')).toBeInTheDocument();
    expect(optionTexts(source())).not.toContain('input("tasks")');
    expect(optionTexts(source())).toContain('planifier.tasks');
    delete errors.foreach;
  });
});
