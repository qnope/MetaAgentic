import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { Selection, State, StateKind, Workflow } from '../../types';

const { callTool } = vi.hoisted(() => ({ callTool: vi.fn() }));
// The Python tools of the workflow come from their own call, out of the calls checked by the tests.
const PYTHON_TOOLS = ['lint_code', 'tdd_progress'];
vi.mock('../../api', () => ({
  callTool: (tool: string, args: Record<string, unknown>) =>
    tool === 'list_python_tools' ? Promise.resolve(PYTHON_TOOLS) : callTool(tool, args),
}));

import { SettingsTab } from './SettingsTab';

function state(id: string, name: string, kind: StateKind, extra: Partial<State> = {}): State {
  return {
    id,
    name,
    kind,
    position: { x: 0, y: 0 },
    model: kind === 'agent' ? 'claude-sonnet-5-5' : null,
    tools: kind === 'agent' ? ['Read'] : [],
    max_turns: kind === 'agent' ? 8 : null,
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
  settings: { default_model: 'claude-sonnet-5-5', max_iterations: 10, mode: 'sequential', default_effort: 'medium' },
  states: [
    state('start', 'Start', 'initial', { transitions: [{ event: '', target: 'dev', cond: '' }] }),
    state('dev', 'Developer', 'agent', {
      effort: 'max',
      transitions: [{ event: 'done', target: 'end', cond: '' }],
      children: [
        state('inner-start', 'Start', 'initial', { transitions: [{ event: '', target: 'reviewer', cond: '' }] }),
        state('reviewer', 'Reviewer', 'agent', {
          effort: 'low',
          transitions: [{ event: 'done', target: 'planner', cond: '' }],
        }),
        state('planner', 'Planner', 'agent', { foreach: 'tdd_progress("tasks")' }),
        state('check', 'Check', 'human'),
        state('inner-end', 'Done', 'final'),
      ],
    }),
    state('lint', 'Lint', 'box'),
    state('sub', 'Review step', 'subworkflow', { subworkflow: { workspace: 'lib', workflow: 'review' } }),
    state('end', 'End', 'final'),
  ],
  messages: [],
};

const workspaces = [
  { id: 'dev', name: 'Dev', workflows: [{ id: 'tdd', name: 'TDD' }] },
  {
    id: 'lib',
    name: 'Library',
    workflows: [
      { id: 'review', name: 'Review' },
      { id: 'lint-flow', name: 'Lint flow' },
    ],
  },
];

const onSelect = vi.fn();

function renderTab(selection: Selection) {
  return render(
    <SettingsTab
      workspace="dev"
      workflow={workflow}
      selection={selection}
      onSelect={onSelect}
      workspaces={workspaces}
      models={['claude-sonnet-5-5', 'gpt-5']}
    />,
  );
}

const ids = { workspace: 'dev', workflow: 'tdd' };
const optionTexts = (select: HTMLElement) => within(select).getAllByRole('option').map((option) => option.textContent);
const ALLOWED_TOOLS = ['Read', 'Write', 'Edit', 'Bash', 'WebSearch', 'Git', 'run_start', 'run_event', 'run_status', 'run_next', 'run_branch_done', 'run_cancel', 'run_input', 'run_output', 'lint_code', 'tdd_progress'];
const EFFORT_CHOICES = ['Default', 'minimal', 'low', 'medium', 'high', 'max'];
const indent = (depth: number) => '  '.repeat(depth);

const suggestions = (input: HTMLElement) =>
  Array.from(document.getElementById(input.getAttribute('list')!)!.querySelectorAll('option')).map(
    (option) => option.value,
  );

beforeEach(() => {
  callTool.mockReset();
  callTool.mockResolvedValue(undefined);
  onSelect.mockReset();
});

describe('SettingsTab with no selection', () => {
  it('shows the workflow name, default model, max iterations and mode, and no initial state field', () => {
    renderTab(null);

    expect(screen.getByLabelText('Workflow name')).toHaveValue('TDD');
    expect(screen.getByLabelText('Default model')).toHaveValue('claude-sonnet-5-5');
    expect(screen.getByLabelText('Max iterations')).toHaveValue(10);
    const mode = screen.getByLabelText('Mode');
    expect(mode).toHaveValue('sequential');
    expect(optionTexts(mode)).toEqual(['Sequential', 'Parallel']);
    expect(screen.queryByLabelText(/initial/i)).toBeNull();
  });

  it('renames the workflow with rename_workflow', async () => {
    renderTab(null);
    const name = screen.getByLabelText('Workflow name');

    await userEvent.clear(name);
    await userEvent.type(name, 'X{Enter}');

    expect(callTool).toHaveBeenCalledTimes(1);
    expect(callTool).toHaveBeenCalledWith('rename_workflow', { ...ids, name: 'X' });
  });

  it('shows "The workflow name is required." for an empty name and calls nothing', async () => {
    renderTab(null);
    const name = screen.getByLabelText('Workflow name');

    await userEvent.clear(name);
    await userEvent.keyboard('{Enter}');

    expect(name).toHaveClass('bad');
    expect(within(name.closest('.field') as HTMLElement).getByText('The workflow name is required.')).toBeInTheDocument();
    expect(callTool).not.toHaveBeenCalled();
  });

  it('saves the default model, the max iterations and the mode with update_workflow_settings', async () => {
    renderTab(null);

    const model = screen.getByLabelText('Default model');
    await userEvent.clear(model);
    await userEvent.type(model, 'gpt-5{Enter}');
    expect(callTool).toHaveBeenLastCalledWith('update_workflow_settings', { ...ids, default_model: 'gpt-5' });

    fireEvent.change(screen.getByLabelText('Max iterations'), { target: { value: '20' } });
    fireEvent.blur(screen.getByLabelText('Max iterations'));
    expect(callTool).toHaveBeenLastCalledWith('update_workflow_settings', { ...ids, max_iterations: 20 });

    await userEvent.selectOptions(screen.getByLabelText('Mode'), 'Parallel');
    expect(callTool).toHaveBeenLastCalledWith('update_workflow_settings', { ...ids, mode: 'parallel' });
  });

  it('B21: offers inherit as the first default model and saves it with update_workflow_settings', async () => {
    renderTab(null);
    const model = screen.getByLabelText('Default model');
    expect(suggestions(model)).toEqual(['inherit', 'claude-sonnet-5-5', 'gpt-5']);

    await userEvent.clear(model);
    await userEvent.type(model, 'inherit{Enter}');

    expect(callTool).toHaveBeenLastCalledWith('update_workflow_settings', { ...ids, default_model: 'inherit' });
  });
});

describe('SettingsTab with a selected agent', () => {
  it('shows its name, kind without Initial, parent, model, the allowed tools and max turns', async () => {
    renderTab({ type: 'state', id: 'reviewer' });

    expect(screen.getByLabelText('Name')).toHaveValue('Reviewer');
    const kind = screen.getByLabelText('Kind');
    expect(kind).toHaveValue('agent');
    expect(optionTexts(kind)).toEqual(['◆ Agent', '▢ Box', '☺ Human validation', '↪ Sub-workflow', '❯ Script', '■ Final']);
    expect(screen.getByLabelText('Parent')).toHaveValue('dev');
    expect(screen.getByLabelText('Model')).toHaveValue('claude-sonnet-5-5');
    await screen.findByRole('checkbox', { name: 'lint_code' });
    const allowedTools = within(screen.getByText('Allowed tools').nextElementSibling as HTMLElement).getAllByRole('checkbox');
    expect(allowedTools.map((box) => box.parentElement!.textContent)).toEqual(ALLOWED_TOOLS);
    for (const box of allowedTools) {
      expect((box as HTMLInputElement).checked).toBe(box.parentElement!.textContent === 'Read');
    }
    expect(screen.getByLabelText('Max turns')).toHaveValue(8);
  });

  it('saves each field with update_state', async () => {
    renderTab({ type: 'state', id: 'reviewer' });
    const reviewer = { ...ids, state: 'reviewer' };

    const name = screen.getByLabelText('Name');
    await userEvent.clear(name);
    await userEvent.type(name, 'Critic{Enter}');
    expect(callTool).toHaveBeenLastCalledWith('update_state', { ...reviewer, name: 'Critic' });

    await userEvent.selectOptions(screen.getByLabelText('Kind'), '▢ Box');
    expect(callTool).toHaveBeenLastCalledWith('update_state', { ...reviewer, kind: 'box' });

    const model = screen.getByLabelText('Model');
    await userEvent.clear(model);
    await userEvent.type(model, 'gpt-5{Enter}');
    expect(callTool).toHaveBeenLastCalledWith('update_state', { ...reviewer, model: 'gpt-5' });

    await userEvent.click(screen.getByRole('checkbox', { name: 'Bash' }));
    expect(callTool).toHaveBeenLastCalledWith('update_state', { ...reviewer, tools: ['Read', 'Bash'] });

    await userEvent.click(screen.getByRole('checkbox', { name: 'Read' }));
    expect(callTool).toHaveBeenLastCalledWith('update_state', { ...reviewer, tools: [] });

    fireEvent.change(screen.getByLabelText('Max turns'), { target: { value: '12' } });
    fireEvent.blur(screen.getByLabelText('Max turns'));
    expect(callTool).toHaveBeenLastCalledWith('update_state', { ...reviewer, max_turns: 12 });
  });

  it('B3: shows no temperature field for an agent state', async () => {
    renderTab({ type: 'state', id: 'reviewer' });
    await screen.findByRole('checkbox', { name: 'lint_code' });

    expect(screen.queryByLabelText(/temperature/i)).toBeNull();
  });

  it('B19: shows no model, effort, allowed tools, max turns nor temperature for a box', () => {
    renderTab({ type: 'state', id: 'lint' });

    expect(screen.getByLabelText('Kind')).toHaveValue('box');
    expect(screen.queryByLabelText('Model')).toBeNull();
    expect(screen.queryByLabelText('Effort')).toBeNull();
    expect(screen.queryByText('Allowed tools')).toBeNull();
    expect(screen.queryByLabelText('Max turns')).toBeNull();
    expect(screen.queryByLabelText(/temperature/i)).toBeNull();
  });

  it('B20: offers inherit as the first model suggestion and saves it with update_state', async () => {
    renderTab({ type: 'state', id: 'reviewer' });
    const model = screen.getByLabelText('Model');
    expect(suggestions(model)).toEqual(['inherit', 'claude-sonnet-5-5', 'gpt-5']);

    await userEvent.clear(model);
    await userEvent.type(model, 'inherit{Enter}');

    expect(callTool).toHaveBeenLastCalledWith('update_state', { ...ids, state: 'reviewer', model: 'inherit' });
  });

  it('shows no model, tools nor max turns for a human state', () => {
    renderTab({ type: 'state', id: 'check' });

    expect(screen.getByLabelText('Name')).toHaveValue('Check');
    expect(screen.queryByLabelText('Model')).toBeNull();
    expect(screen.queryAllByRole('checkbox')).toHaveLength(0);
    expect(screen.queryByLabelText('Max turns')).toBeNull();
  });
});

describe('SettingsTab parent select', () => {
  it('lists the top level, then every agent, box or human state except the state, indented by depth', () => {
    renderTab({ type: 'state', id: 'reviewer' });

    expect(optionTexts(screen.getByLabelText('Parent'))).toEqual([
      'Top level',
      '◆ Developer',
      `${indent(1)}◆ Planner`,
      `${indent(1)}☺ Check`,
      '▢ Lint',
    ]);
  });

  it('leaves out the descendants of the selected state', () => {
    renderTab({ type: 'state', id: 'dev' });

    const parent = screen.getByLabelText('Parent');
    expect(parent).toHaveValue('');
    expect(optionTexts(parent)).toEqual(['Top level', '▢ Lint']);
  });

  it('moves the state with move_state', async () => {
    renderTab({ type: 'state', id: 'reviewer' });

    await userEvent.selectOptions(screen.getByLabelText('Parent'), 'Top level');
    expect(callTool).toHaveBeenLastCalledWith('move_state', { ...ids, state: 'reviewer', parent: null });

    await userEvent.selectOptions(screen.getByLabelText('Parent'), '▢ Lint');
    expect(callTool).toHaveBeenLastCalledWith('move_state', { ...ids, state: 'reviewer', parent: 'lint' });
  });
});

describe('SettingsTab with a selected sub-workflow state', () => {
  it('shows a select of every workflow as "Workspace / Workflow" and no model', () => {
    renderTab({ type: 'state', id: 'sub' });

    const target = screen.getByLabelText('Workflow');
    expect(target).toHaveValue('lib/review');
    expect(optionTexts(target)).toEqual(['Dev / TDD', 'Library / Review', 'Library / Lint flow']);
    expect(screen.queryByLabelText('Model')).toBeNull();
  });

  it('saves the referenced workflow with update_state', async () => {
    renderTab({ type: 'state', id: 'sub' });

    await userEvent.selectOptions(screen.getByLabelText('Workflow'), 'Library / Lint flow');

    expect(callTool).toHaveBeenLastCalledWith('update_state', {
      ...ids,
      state: 'sub',
      subworkflow: { workspace: 'lib', workflow: 'lint-flow' },
    });
  });
});

describe('SettingsTab transitions', () => {
  it('lists the outgoing transitions and deletes one with ×', async () => {
    renderTab({ type: 'state', id: 'reviewer' });

    expect(screen.getByText('↳ done')).toBeInTheDocument();
    await userEvent.click(screen.getByText('×'));

    expect(callTool).toHaveBeenCalledWith('delete_transition', { ...ids, state: 'reviewer', index: 0 });
  });

  it('adds a transition to a sibling, the Initial step and the state itself left out of the targets', async () => {
    renderTab({ type: 'state', id: 'reviewer' });

    const target = screen.getByLabelText('Target of the new transition');
    expect(optionTexts(target)).toEqual(['Planner', 'Check', 'Done']);
    await userEvent.selectOptions(target, 'Check');
    await userEvent.click(screen.getByRole('button', { name: 'Add a transition' }));

    expect(callTool).toHaveBeenCalledWith('add_transition', {
      ...ids,
      state: 'reviewer',
      event: 'new.event',
      target: 'check',
    });
  });

  it('shows no transitions, no × and no "Add a transition" for a Final step', () => {
    renderTab({ type: 'state', id: 'inner-end' });

    expect(screen.getByLabelText('Name')).toHaveValue('Done');
    expect(screen.queryByText('×')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Add a transition' })).toBeNull();
    expect(screen.queryByLabelText('Target of the new transition')).toBeNull();
  });
});

describe('SettingsTab delete', () => {
  it('deletes the state with delete_state and clears the selection', async () => {
    renderTab({ type: 'state', id: 'reviewer' });

    await userEvent.click(screen.getByRole('button', { name: 'Delete state' }));

    expect(callTool).toHaveBeenCalledWith('delete_state', { ...ids, state: 'reviewer' });
    expect(onSelect).toHaveBeenCalledWith(null);
  });
});

describe('SettingsTab errors', () => {
  it('shows a tool error on the name under the field, which is marked bad', async () => {
    callTool.mockImplementation(async (_tool: string, args: { name?: string }) => {
      if (args.name === 'Planner') throw new Error('A state named "Planner" already exists.');
    });
    renderTab({ type: 'state', id: 'reviewer' });
    const name = screen.getByLabelText('Name');

    await userEvent.clear(name);
    await userEvent.type(name, 'Planner{Enter}');

    const field = name.closest('.field') as HTMLElement;
    expect(await within(field).findByText('A state named "Planner" already exists.')).toBeInTheDocument();
    expect(name).toHaveClass('bad');
    expect(name).toHaveValue('Planner');
  });

  it('shows a tool error of "Delete state" next to the button', async () => {
    const message = 'This is the first step of its level. Point the Initial step to another step first.';
    callTool.mockRejectedValue(new Error(message));
    renderTab({ type: 'state', id: 'reviewer' });
    const button = screen.getByRole('button', { name: 'Delete state' });

    await userEvent.click(button);

    expect(await within(button.parentElement as HTMLElement).findByText(message)).toHaveClass('err');
    expect(onSelect).not.toHaveBeenCalled();
  });

  it('shows a tool error of "Add a transition" next to the button', async () => {
    const message = 'The state "Reviewer" already has a transition "new.event".';
    callTool.mockRejectedValue(new Error(message));
    renderTab({ type: 'state', id: 'reviewer' });
    const button = screen.getByRole('button', { name: 'Add a transition' });

    await userEvent.click(button);

    expect(await within(button.closest('.trs') as HTMLElement).findByText(message)).toHaveClass('err');
  });

  it('saves the name only when it is committed: Enter or leaving the field, not each key', async () => {
    renderTab({ type: 'state', id: 'reviewer' });
    const name = screen.getByLabelText('Name');

    await userEvent.clear(name);
    await userEvent.type(name, 'Critic');
    expect(callTool).not.toHaveBeenCalled();

    await userEvent.tab();
    expect(callTool).toHaveBeenCalledTimes(1);
    expect(callTool).toHaveBeenCalledWith('update_state', { ...ids, state: 'reviewer', name: 'Critic' });
  });

  it('T14 A1: typing a taken name saves no intermediate name, and the refused name saves nothing', async () => {
    callTool.mockImplementation(async (_tool: string, args: { name?: string }) => {
      if (args.name === 'Planner') throw new Error('A state named "Planner" already exists.');
    });
    renderTab({ type: 'state', id: 'reviewer' });
    const name = screen.getByLabelText('Name');

    await userEvent.clear(name);
    await userEvent.type(name, 'Planner{Enter}');
    await userEvent.tab();

    expect(await screen.findByText('A state named "Planner" already exists.')).toBeInTheDocument();
    expect(callTool.mock.calls.map(([, args]) => args.name)).toEqual(['Planner']);
    expect(name).toHaveClass('bad');
  });

  it('B61: a successful change clears the error of a refused field, which shows the saved value again', async () => {
    callTool.mockImplementation(async (_tool: string, args: { name?: string }) => {
      if (args.name === 'Planner') throw new Error('A state named "Planner" already exists.');
    });
    renderTab({ type: 'state', id: 'reviewer' });
    const name = screen.getByLabelText('Name');
    await userEvent.clear(name);
    await userEvent.type(name, 'Planner{Enter}');
    expect(await screen.findByText('A state named "Planner" already exists.')).toBeInTheDocument();

    await userEvent.selectOptions(screen.getByLabelText('Kind'), '▢ Box');

    await waitFor(() => expect(screen.queryByText('A state named "Planner" already exists.')).toBeNull());
    expect(name).not.toHaveClass('bad');
    expect(name).toHaveValue('Reviewer');
  });

  it('A1: a taken name turns red, the parent moves the state and any model text is saved', async () => {
    callTool.mockImplementation(async (_tool: string, args: { name?: string }) => {
      if (args.name === 'Planner') throw new Error('A state named "Planner" already exists.');
    });
    renderTab({ type: 'state', id: 'reviewer' });

    const name = screen.getByLabelText('Name');
    await userEvent.clear(name);
    await userEvent.type(name, 'Planner{Enter}');
    expect(await screen.findByText('A state named "Planner" already exists.')).toBeInTheDocument();
    expect(name).toHaveClass('bad');

    await userEvent.selectOptions(screen.getByLabelText('Parent'), '▢ Lint');
    expect(callTool).toHaveBeenLastCalledWith('move_state', { ...ids, state: 'reviewer', parent: 'lint' });

    const model = screen.getByLabelText('Model');
    await userEvent.clear(model);
    await userEvent.type(model, 'llama3{Enter}');
    expect(callTool).toHaveBeenLastCalledWith('update_state', { ...ids, state: 'reviewer', model: 'llama3' });
  });
});

describe('SettingsTab fields back to their saved value (B61)', () => {
  it('clears the error of the state name once the saved name is typed back, calling no tool', async () => {
    callTool.mockImplementation(async (_tool: string, args: { name?: string }) => {
      if (args.name === 'Planner') throw new Error('A state named "Planner" already exists.');
    });
    renderTab({ type: 'state', id: 'reviewer' });
    const name = screen.getByLabelText('Name');
    await userEvent.clear(name);
    await userEvent.type(name, 'Planner{Enter}');
    expect(await screen.findByText('A state named "Planner" already exists.')).toBeInTheDocument();

    await userEvent.clear(name);
    await userEvent.type(name, 'Reviewer');
    await userEvent.tab();

    expect(screen.queryByText('A state named "Planner" already exists.')).toBeNull();
    expect(name).not.toHaveClass('bad');
    expect(name).toHaveValue('Reviewer');
    expect(callTool).toHaveBeenCalledTimes(1);
  });

  it('clears "The workflow name is required." once the saved name is typed back', async () => {
    renderTab(null);
    const name = screen.getByLabelText('Workflow name');
    await userEvent.clear(name);
    await userEvent.tab();
    expect(screen.getByText('The workflow name is required.')).toBeInTheDocument();

    await userEvent.type(name, 'TDD');
    await userEvent.tab();

    expect(screen.queryByText('The workflow name is required.')).toBeNull();
    expect(name).not.toHaveClass('bad');
    expect(name).toHaveValue('TDD');
    expect(callTool).not.toHaveBeenCalled();
  });

  it('clears refused max turns once the saved max turns are typed back', async () => {
    callTool.mockRejectedValue(new Error('The max turns must be at most 100.'));
    renderTab({ type: 'state', id: 'reviewer' });
    const turns = screen.getByLabelText('Max turns');
    fireEvent.change(turns, { target: { value: '500' } });
    fireEvent.blur(turns);
    expect(await screen.findByText('The max turns must be at most 100.')).toBeInTheDocument();

    fireEvent.change(turns, { target: { value: '8' } });
    fireEvent.blur(turns);

    expect(screen.queryByText('The max turns must be at most 100.')).toBeNull();
    expect(turns).not.toHaveClass('bad');
    expect(callTool).toHaveBeenCalledTimes(1);
  });
});

describe('SettingsTab effort', () => {
  it('B9: shows an "Effort" select with Default and the 5 efforts, showing the effort of an agent state', () => {
    const { unmount } = renderTab({ type: 'state', id: 'reviewer' });
    const agentEffort = screen.getByLabelText('Effort');
    expect(optionTexts(agentEffort)).toEqual(EFFORT_CHOICES);
    expect(agentEffort).toHaveValue('low');
    unmount();

    renderTab({ type: 'state', id: 'dev' });
    expect(screen.getByLabelText('Effort')).toHaveValue('max');
  });

  it('B9: shows "Default" for a state with no effort of its own', () => {
    renderTab({ type: 'state', id: 'planner' });

    const effort = screen.getByLabelText('Effort') as HTMLSelectElement;
    expect(effort.selectedOptions[0].textContent).toBe('Default');
  });

  it.each(['check', 'sub', 'inner-end', 'lint'])('B10: shows no "Effort" select for the state %s', (id) => {
    renderTab({ type: 'state', id });

    expect(screen.getByLabelText('Name')).toBeInTheDocument();
    expect(screen.queryByLabelText('Effort')).toBeNull();
  });

  it('A1: saves high, then null for Default, with update_state', async () => {
    renderTab({ type: 'state', id: 'reviewer' });

    await userEvent.selectOptions(screen.getByLabelText('Effort'), 'high');
    expect(callTool).toHaveBeenLastCalledWith('update_state', { ...ids, state: 'reviewer', effort: 'high' });

    await userEvent.selectOptions(screen.getByLabelText('Effort'), 'Default');
    expect(callTool).toHaveBeenLastCalledWith('update_state', { ...ids, state: 'reviewer', effort: null });
  });

  it('B11: shows a "Default effort" select of the workflow and saves low with update_workflow_settings', async () => {
    renderTab(null);
    const effort = screen.getByLabelText('Default effort');
    expect(optionTexts(effort)).toEqual(EFFORT_CHOICES);
    expect(effort).toHaveValue('medium');

    await userEvent.selectOptions(effort, 'low');
    expect(callTool).toHaveBeenLastCalledWith('update_workflow_settings', { ...ids, default_effort: 'low' });

    await userEvent.selectOptions(effort, 'Default');
    expect(callTool).toHaveBeenLastCalledWith('update_workflow_settings', { ...ids, default_effort: null });
  });
});

describe('SettingsTab allowed tools (B37)', () => {
  it('A2: checking run_event saves the tools of the state with it, with update_state', async () => {
    renderTab({ type: 'state', id: 'reviewer' });

    await userEvent.click(screen.getByRole('checkbox', { name: 'run_event' }));
    expect(callTool).toHaveBeenLastCalledWith('update_state', { ...ids, state: 'reviewer', tools: ['Read', 'run_event'] });

    await userEvent.click(await screen.findByRole('checkbox', { name: 'lint_code' }));
    expect(callTool).toHaveBeenLastCalledWith('update_state', { ...ids, state: 'reviewer', tools: ['Read', 'lint_code'] });
  });
});

describe('SettingsTab for each (B25, B26, B27, B28)', () => {
  const forEach = () => screen.getByRole('checkbox', { name: 'For each' });

  it('B27: checks "For each" of an agent state with a call, selects its tool and fills its arguments', async () => {
    renderTab({ type: 'state', id: 'planner' });

    expect(forEach()).toBeChecked();
    await screen.findAllByRole('option', { name: 'lint_code' });
    expect(screen.getByLabelText('Source')).toHaveValue('tdd_progress');
    expect(screen.getByLabelText('Arguments')).toHaveValue('"tasks"');
  });

  it('B25: leaves "For each" unchecked for an agent state with no call, with no source', () => {
    renderTab({ type: 'state', id: 'reviewer' });

    expect(forEach()).not.toBeChecked();
    expect(screen.queryByLabelText('Source')).toBeNull();
  });

  it('A1: checking, picking tdd_progress and typing "ready" saves the call with update_state', async () => {
    renderTab({ type: 'state', id: 'reviewer' });

    await userEvent.click(forEach());
    await screen.findAllByRole('option', { name: 'tdd_progress' });
    await userEvent.selectOptions(screen.getByLabelText('Source'), 'tdd_progress');
    await userEvent.type(screen.getByLabelText('Arguments'), '"ready"{Enter}');

    expect(callTool).toHaveBeenLastCalledWith('update_state', { ...ids, state: 'reviewer', foreach: 'tdd_progress("ready")' });
  });

  it('B28: unchecking saves foreach null with update_state', async () => {
    renderTab({ type: 'state', id: 'planner' });

    await userEvent.click(forEach());

    expect(callTool).toHaveBeenLastCalledWith('update_state', { ...ids, state: 'planner', foreach: null });
    expect(screen.queryByLabelText('Max in parallel')).toBeNull();
  });

  it.each([
    ['box with no children', 'lint'],
    ['human', 'check'],
    ['Final', 'inner-end'],
  ])('shows no "For each" for a %s state', (_kind, id) => {
    renderTab({ type: 'state', id });

    expect(screen.getByLabelText('Name')).toBeInTheDocument();
    expect(screen.queryByRole('checkbox', { name: 'For each' })).toBeNull();
  });

  it('shows an error of update_state on foreach under the source, the arguments marked bad', async () => {
    const message = 'The arguments of tdd_progress are not valid.';
    callTool.mockImplementation(async (_tool: string, args: { foreach?: string }) => {
      if (args.foreach === 'tdd_progress(nope)') throw new Error(message);
    });
    renderTab({ type: 'state', id: 'planner' });
    const argumentsField = screen.getByLabelText('Arguments');

    await userEvent.clear(argumentsField);
    await userEvent.type(argumentsField, 'nope{Enter}');

    expect(await screen.findByText(message)).toHaveClass('err');
    expect(argumentsField).toHaveClass('bad');
  });
});
