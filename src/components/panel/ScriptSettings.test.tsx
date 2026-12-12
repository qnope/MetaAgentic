import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { LIBRARY_CALLS, snippet } from '../../libraryCalls';
import type { State } from '../../types';
import { ScriptSettings } from './ScriptSettings';
import type { PanelTools } from './SettingsTab';

function script(extra: Partial<State> = {}): State {
  return {
    id: 'run_it',
    name: 'Run it',
    kind: 'script',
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
    language: 'bash',
    script: '',
    ...extra,
  };
}

const run = vi.fn<PanelTools['run']>();
const tools: PanelTools = {
  run,
  error: () => '',
  invalid: () => false,
  setError: () => {},
  clearError: () => {},
};

beforeEach(() => {
  run.mockReset();
  run.mockResolvedValue(true);
});

describe('ScriptSettings (B8)', () => {
  it('offers Bash, PowerShell and Python and shows the language and the code of the step', () => {
    render(<ScriptSettings state={script({ language: 'python', script: 'print(1)' })} tools={tools} />);

    const language = screen.getByLabelText('Language') as HTMLSelectElement;
    expect(within(language).getAllByRole('option').map((o) => o.textContent)).toEqual(['Bash', 'PowerShell', 'Python']);
    expect(language.value).toBe('python');
    expect(screen.getByLabelText('Code')).toHaveValue('print(1)');
  });

  it('saves a change of the language with update_state', async () => {
    render(<ScriptSettings state={script()} tools={tools} />);

    await userEvent.selectOptions(screen.getByLabelText('Language'), 'powershell');

    expect(run).toHaveBeenLastCalledWith('language', 'update_state', { state: 'run_it', language: 'powershell' });
  });

  it('saves the code with update_state when the field is left', async () => {
    render(<ScriptSettings state={script()} tools={tools} />);

    await userEvent.type(screen.getByLabelText('Code'), 'exit 2');
    await userEvent.tab();

    expect(run).toHaveBeenLastCalledWith('script', 'update_state', { state: 'run_it', script: 'exit 2' });
  });
});

describe('ScriptSettings functions (B9, B10, B11)', () => {
  it('lists the nine functions with their description', () => {
    render(<ScriptSettings state={script()} tools={tools} />);

    expect(LIBRARY_CALLS).toHaveLength(9);
    for (const call of LIBRARY_CALLS) {
      expect(screen.getByRole('button', { name: call.name })).toBeInTheDocument();
      expect(screen.getByText(call.description)).toBeInTheDocument();
    }
  });

  it('inserts the Python call at the cursor and saves it', async () => {
    render(<ScriptSettings state={script({ language: 'python', script: 'ab' })} tools={tools} />);
    const code = screen.getByLabelText('Code') as HTMLTextAreaElement;
    code.focus();
    code.setSelectionRange(1, 1);

    await userEvent.click(screen.getByRole('button', { name: 'available_tasks' }));

    const text = `a${snippet('available_tasks', 'python')}b`;
    expect(code).toHaveValue(text);
    expect(run).toHaveBeenLastCalledWith('script', 'update_state', { state: 'run_it', script: text });
  });

  it('inserts the execute_workflow.py command for Bash', async () => {
    render(<ScriptSettings state={script({ language: 'bash', script: '' })} tools={tools} />);

    await userEvent.click(screen.getByRole('button', { name: 'tasks' }));

    expect(run).toHaveBeenLastCalledWith('script', 'update_state', {
      state: 'run_it',
      script: 'python3 "$METAAGENTIC_RUNNER" project tasks <project>',
    });
  });
});

describe('ScriptSettings transitions (B12)', () => {
  it('says that the event of a transition is the exit code', () => {
    render(<ScriptSettings state={script()} tools={tools} />);

    expect(screen.getByText(/event of a transition is the exit code/i)).toBeInTheDocument();
  });
});
