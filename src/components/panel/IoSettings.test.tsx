import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { State, StateKind, Workflow } from '../../types';
import { IoSettings } from './IoSettings';
import type { PanelTools } from './SettingsTab';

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

const run = vi.fn<PanelTools['run']>();
let errors: Record<string, string> = {};
const tools: PanelTools = {
  run,
  error: (field) => errors[field] ?? '',
  invalid: (field) => Boolean(errors[field]),
  setError: () => {},
  clearError: () => {},
};

function show(selected: State, others: State[] = []) {
  const workflow: Workflow = {
    id: 'plan-dev-review',
    name: 'Plan dev review',
    updated: 0,
    settings: {
      default_model: 'gpt-5',
      max_iterations: 10,
      mode: 'parallel',
      default_effort: null,
    },
    states: [state('start', 'initial'), ...others, selected, state('end', 'final')],
    messages: [],
  };
  render(<IoSettings workflow={workflow} state={selected} tools={tools} />);
  return screen.getByRole('region', { name: 'Inputs and outputs' });
}

const planify = (extra: Partial<State> = {}) => state('planify', 'agent', extra);

const withOutputs = () =>
  planify({
    outputs: [
      { name: 'tasks', kind: 'value', type: 'list' },
      { name: 'spec', kind: 'file', path: '~/work/{run}/spec.md' },
    ],
  });

beforeEach(() => {
  errors = {};
  run.mockReset();
  run.mockResolvedValue(true);
});

describe('IoSettings lists the inputs and outputs (B29)', () => {
  it('lists the outputs with their kind, type or path', () => {
    const section = show(withOutputs());

    expect(within(section).getByLabelText('Name of the output tasks')).toHaveValue('tasks');
    expect(within(section).getByLabelText('Kind of the output tasks')).toHaveValue('value');
    expect(within(section).getByLabelText('Type of the output tasks')).toHaveValue('list');
    expect(within(section).queryByLabelText('Path of the output tasks')).toBeNull();
    expect(within(section).getByLabelText('Kind of the output spec')).toHaveValue('file');
    expect(within(section).getByLabelText('Path of the output spec')).toHaveValue('~/work/{run}/spec.md');
    expect(within(section).queryByLabelText('Type of the output spec')).toBeNull();
  });

  it('lists the inputs with their from and condition', () => {
    const section = show(
      state('tasks', 'subworkflow', {
        inputs: [{ name: 'tasks', from: 'planify.tasks', cond: 'ready(item)' }],
      }),
      [withOutputs()],
    );

    expect(within(section).getByLabelText('Name of the input tasks')).toHaveValue('tasks');
    expect(within(section).getByLabelText('From of the input tasks')).toHaveValue('planify.tasks');
    expect(within(section).getByLabelText('Condition of the input tasks')).toHaveValue('ready(item)');
  });

  it('shows "None" for a state of an older file with no inputs and no outputs', () => {
    const section = show(planify());

    expect(within(section).getAllByText('None')).toHaveLength(2);
  });
});

describe('IoSettings edits the outputs (A1)', () => {
  it('A1: adds the value output tasks of type list', async () => {
    show(planify());

    await userEvent.type(screen.getByLabelText('Name of the new output'), 'tasks');
    await userEvent.selectOptions(screen.getByLabelText('Type of the new output'), 'list');
    await userEvent.click(screen.getByRole('button', { name: 'Add an output' }));

    expect(run).toHaveBeenCalledWith('outputs', 'update_state', {
      state: 'planify',
      outputs: [{ name: 'tasks', kind: 'value', type: 'list' }],
    });
  });

  it('adds a file output with its path after the outputs already there', async () => {
    show(planify({ outputs: [{ name: 'tasks', kind: 'value', type: 'list' }] }));

    await userEvent.type(screen.getByLabelText('Name of the new output'), 'spec');
    await userEvent.selectOptions(screen.getByLabelText('Kind of the new output'), 'file');
    expect(screen.queryByLabelText('Type of the new output')).toBeNull();
    await userEvent.type(screen.getByLabelText('Path of the new output'), '~/work/{{run}/spec.md');
    await userEvent.click(screen.getByRole('button', { name: 'Add an output' }));

    expect(run).toHaveBeenCalledWith('outputs', 'update_state', {
      state: 'planify',
      outputs: [
        { name: 'tasks', kind: 'value', type: 'list' },
        { name: 'spec', kind: 'file', path: '~/work/{run}/spec.md' },
      ],
    });
  });

  it('renames an output', async () => {
    show(withOutputs());

    const name = screen.getByLabelText('Name of the output tasks');
    await userEvent.clear(name);
    await userEvent.type(name, 'items{Enter}');

    expect(run).toHaveBeenLastCalledWith('outputs', 'update_state', {
      state: 'planify',
      outputs: [
        { name: 'items', kind: 'value', type: 'list' },
        { name: 'spec', kind: 'file', path: '~/work/{run}/spec.md' },
      ],
    });
  });

  it('changes the type of a value output', async () => {
    show(withOutputs());

    await userEvent.selectOptions(screen.getByLabelText('Type of the output tasks'), 'json');

    expect(run).toHaveBeenLastCalledWith('outputs', 'update_state', {
      state: 'planify',
      outputs: [
        { name: 'tasks', kind: 'value', type: 'json' },
        { name: 'spec', kind: 'file', path: '~/work/{run}/spec.md' },
      ],
    });
  });

  it('changes the path of a file output', async () => {
    show(withOutputs());

    const path = screen.getByLabelText('Path of the output spec');
    await userEvent.clear(path);
    await userEvent.type(path, 'spec.md{Enter}');

    expect(run).toHaveBeenLastCalledWith('outputs', 'update_state', {
      state: 'planify',
      outputs: [
        { name: 'tasks', kind: 'value', type: 'list' },
        { name: 'spec', kind: 'file', path: 'spec.md' },
      ],
    });
  });

  it('turns a value output into a file output with a path named after it', async () => {
    show(withOutputs());

    await userEvent.selectOptions(screen.getByLabelText('Kind of the output tasks'), 'file');

    expect(run).toHaveBeenLastCalledWith('outputs', 'update_state', {
      state: 'planify',
      outputs: [
        { name: 'tasks', kind: 'file', path: 'tasks.md' },
        { name: 'spec', kind: 'file', path: '~/work/{run}/spec.md' },
      ],
    });
  });

  it('removes an output', async () => {
    show(withOutputs());

    await userEvent.click(screen.getByRole('button', { name: 'Remove the output tasks' }));

    expect(run).toHaveBeenCalledWith('outputs', 'update_state', {
      state: 'planify',
      outputs: [{ name: 'spec', kind: 'file', path: '~/work/{run}/spec.md' }],
    });
  });
});

describe('IoSettings edits the inputs (A1)', () => {
  const tasks = (extra: Partial<State> = {}) => state('tasks', 'subworkflow', extra);

  it('A1: adds the input tasks from planify.tasks with the condition ready(item)', async () => {
    show(tasks(), [withOutputs()]);

    await userEvent.type(screen.getByLabelText('Name of the new input'), 'tasks');
    await userEvent.type(screen.getByLabelText('From of the new input'), 'planify.tasks');
    await userEvent.type(screen.getByLabelText('Condition of the new input'), 'ready(item)');
    await userEvent.click(screen.getByRole('button', { name: 'Add an input' }));

    expect(run).toHaveBeenCalledWith('inputs', 'update_state', {
      state: 'tasks',
      inputs: [{ name: 'tasks', from: 'planify.tasks', cond: 'ready(item)' }],
    });
  });

  it('offers the outputs of the other states as the from of a new input', () => {
    show(tasks(), [withOutputs()]);

    const list = screen.getByLabelText('From of the new input').getAttribute('list');
    const offered = [...document.querySelectorAll(`datalist[id="${list}"] option`)].map((option) =>
      option.getAttribute('value'),
    );
    expect(offered).toEqual(['planify.tasks', 'planify.spec']);
  });

  it('edits the condition of an input', async () => {
    show(tasks({ inputs: [{ name: 'tasks', from: 'planify.tasks', cond: '' }] }), [withOutputs()]);

    await userEvent.type(screen.getByLabelText('Condition of the input tasks'), 'ready(item){Enter}');

    expect(run).toHaveBeenLastCalledWith('inputs', 'update_state', {
      state: 'tasks',
      inputs: [{ name: 'tasks', from: 'planify.tasks', cond: 'ready(item)' }],
    });
  });

  it('removes an input', async () => {
    show(
      tasks({
        inputs: [{ name: 'tasks', from: 'planify.tasks', cond: 'ready(item)' }],
      }),
      [withOutputs()],
    );

    await userEvent.click(screen.getByRole('button', { name: 'Remove the input tasks' }));

    expect(run).toHaveBeenCalledWith('inputs', 'update_state', {
      state: 'tasks',
      inputs: [],
    });
  });
});

describe('IoSettings shows the errors of update_state', () => {
  it('shows the error of the outputs', () => {
    errors = { outputs: 'duplicate output name "tasks"' };
    const section = show(withOutputs());

    expect(within(section).getByText('duplicate output name "tasks"')).toBeInTheDocument();
  });

  it('shows the error of the inputs', () => {
    errors = { inputs: '"nobody.tasks" names no output' };
    const section = show(state('tasks', 'subworkflow'));

    expect(within(section).getByText('"nobody.tasks" names no output')).toBeInTheDocument();
  });
});

describe('IoSettings outputs of kind files (B16, B17)', () => {
  const optionsOf = (select: HTMLElement) =>
    [...select.querySelectorAll('option')].map((option) => option.getAttribute('value'));

  it('B16: offers value, file and files for an existing output and for the new one', () => {
    show(withOutputs());

    expect(optionsOf(screen.getByLabelText('Kind of the output tasks'))).toEqual(['value', 'file', 'files']);
    expect(optionsOf(screen.getByLabelText('Kind of the new output'))).toEqual(['value', 'file', 'files']);
  });

  it('B16: adds the new output tasks of kind files with the default path', async () => {
    show(planify());

    await userEvent.type(screen.getByLabelText('Name of the new output'), 'tasks');
    await userEvent.selectOptions(screen.getByLabelText('Kind of the new output'), 'files');
    expect(screen.queryByLabelText('Type of the new output')).toBeNull();
    expect(screen.getByLabelText('Path of the new output')).toHaveValue('tasks_{N}.md');
    await userEvent.click(screen.getByRole('button', { name: 'Add an output' }));

    expect(run).toHaveBeenCalledWith('outputs', 'update_state', {
      state: 'planify',
      outputs: [{ name: 'tasks', kind: 'files', path: 'tasks_{N}.md' }],
    });
  });

  it('A1: saves a typed path of a new files output', async () => {
    show(planify());

    await userEvent.type(screen.getByLabelText('Name of the new output'), 'tasks');
    await userEvent.selectOptions(screen.getByLabelText('Kind of the new output'), 'files');
    const path = screen.getByLabelText('Path of the new output');
    await userEvent.clear(path);
    await userEvent.type(path, '~/work/{{run}/tasks_{{N}.md');
    await userEvent.click(screen.getByRole('button', { name: 'Add an output' }));

    expect(run).toHaveBeenCalledWith('outputs', 'update_state', {
      state: 'planify',
      outputs: [{ name: 'tasks', kind: 'files', path: '~/work/{run}/tasks_{N}.md' }],
    });
  });

  it('B16: changing an existing output to files gives the path named after it', async () => {
    show(withOutputs());

    await userEvent.selectOptions(screen.getByLabelText('Kind of the output tasks'), 'files');

    expect(run).toHaveBeenLastCalledWith('outputs', 'update_state', {
      state: 'planify',
      outputs: [
        { name: 'tasks', kind: 'files', path: 'tasks_{N}.md' },
        { name: 'spec', kind: 'file', path: '~/work/{run}/spec.md' },
      ],
    });
  });

  it('shows the path of a files output in a text field, not the type select', () => {
    show(planify({ outputs: [{ name: 'tasks', kind: 'files', path: '~/work/{run}/tasks_{N}.md' }] }));

    expect(screen.getByLabelText('Kind of the output tasks')).toHaveValue('files');
    expect(screen.getByLabelText('Path of the output tasks')).toHaveValue('~/work/{run}/tasks_{N}.md');
    expect(screen.queryByLabelText('Type of the output tasks')).toBeNull();
  });

  it('B17: shows the error of update_state under the field and marks it invalid', () => {
    errors = { outputs: 'the path of a files output must contain {N}' };
    const section = show(planify({ outputs: [{ name: 'tasks', kind: 'files', path: '~/work/tasks.md' }] }));

    expect(within(section).getByText('the path of a files output must contain {N}')).toBeInTheDocument();
    expect(screen.getByLabelText('Path of the output tasks')).toHaveClass('bad');
  });

  it('B16: shows the saved default path in the field after a kind change that follows a refused path', async () => {
    errors = { outputs: 'the path of a files output must contain {N}' };
    const files = planify({ outputs: [{ name: 'tasks', kind: 'files', path: 'tasks_{N}.md' }] });
    const workflow: Workflow = {
      id: 'w',
      name: 'W',
      updated: 0,
      settings: { default_model: 'gpt-5', max_iterations: 10, mode: 'parallel', default_effort: null },
      states: [state('start', 'initial'), files, state('end', 'final')],
      messages: [],
    };
    const view = (selected: State) => <IoSettings workflow={workflow} state={selected} tools={tools} />;
    const { rerender } = render(view(files));

    const path = screen.getByLabelText('Path of the output tasks');
    await userEvent.clear(path);
    await userEvent.type(path, '~/bad.md');
    await userEvent.tab();
    expect(screen.getByLabelText('Path of the output tasks')).toHaveValue('~/bad.md');

    await userEvent.selectOptions(screen.getByLabelText('Kind of the output tasks'), 'file');
    rerender(view(planify({ outputs: [{ name: 'tasks', kind: 'file', path: 'tasks.md' }] })));
    await userEvent.selectOptions(screen.getByLabelText('Kind of the output tasks'), 'files');
    rerender(view(planify({ outputs: [{ name: 'tasks', kind: 'files', path: 'tasks_{N}.md' }] })));

    expect(screen.getByLabelText('Path of the output tasks')).toHaveValue('tasks_{N}.md');
  });
});
