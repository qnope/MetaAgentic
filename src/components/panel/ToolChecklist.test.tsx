import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { callTool } = vi.hoisted(() => ({ callTool: vi.fn() }));
vi.mock('../../api', () => ({ callTool }));

import { ToolChecklist } from './ToolChecklist';

const BUILT_IN_AND_PROGRESS = ['Read', 'Write', 'Edit', 'Bash', 'WebSearch', 'Git', 'run_start', 'run_event', 'run_status', 'run_next', 'run_branch_done', 'run_cancel', 'run_input', 'run_output'];

const boxNames = () => screen.getAllByRole('checkbox').map((box) => box.parentElement!.textContent);

function renderChecklist(tools: string[] = [], onChange = vi.fn(), workflow = 'tdd') {
  return render(<ToolChecklist workspace="dev" workflow={workflow} tools={tools} onChange={onChange} />);
}

beforeEach(() => {
  callTool.mockReset();
});

describe('ToolChecklist', () => {
  it('shows the 6 built-in tools and the 8 progress tools when the workflow has no tools file', async () => {
    callTool.mockResolvedValue([]);
    renderChecklist();

    await waitFor(() => expect(callTool).toHaveBeenCalledWith('list_python_tools', { workspace: 'dev', workflow: 'tdd' }));
    expect(boxNames()).toEqual(BUILT_IN_AND_PROGRESS);
  });

  it('shows the 6 built-in tools and the 8 progress tools when list_python_tools fails', async () => {
    callTool.mockRejectedValue(new Error('no workflow'));
    renderChecklist();

    await waitFor(() => expect(callTool).toHaveBeenCalled());
    expect(boxNames()).toEqual(BUILT_IN_AND_PROGRESS);
  });

  it('shows the Python tools after the progress tools, in their order', async () => {
    callTool.mockResolvedValue(['lint', 'deploy']);
    renderChecklist();

    await screen.findByLabelText('deploy');
    expect(boxNames()).toEqual([...BUILT_IN_AND_PROGRESS, 'lint', 'deploy']);
  });

  it('checks the boxes of the tools of the state', async () => {
    callTool.mockResolvedValue(['lint']);
    renderChecklist(['Read', 'lint']);

    expect(await screen.findByLabelText('lint')).toBeChecked();
    expect(screen.getByLabelText('Read')).toBeChecked();
    expect(screen.getByLabelText('Write')).not.toBeChecked();
  });

  it('calls onChange with the tools of the state plus a checked tool', async () => {
    callTool.mockResolvedValue(['lint', 'deploy']);
    const onChange = vi.fn();
    renderChecklist(['Read'], onChange);

    await userEvent.click(await screen.findByLabelText('lint'));

    expect(onChange).toHaveBeenCalledWith(['Read', 'lint']);
  });

  it('calls onChange with the tools of the state without an unchecked tool', async () => {
    callTool.mockResolvedValue(['lint']);
    const onChange = vi.fn();
    renderChecklist(['Read', 'run_start', 'lint'], onChange);

    await userEvent.click(screen.getByLabelText('run_start'));

    expect(onChange).toHaveBeenCalledWith(['Read', 'lint']);
  });

  it('still shows, checked, a tool of the state that is not in the list any more', async () => {
    callTool.mockResolvedValue(['lint']);
    const onChange = vi.fn();
    renderChecklist(['gone', 'Read'], onChange);

    await screen.findByLabelText('lint');
    expect(boxNames()).toEqual([...BUILT_IN_AND_PROGRESS, 'lint', 'gone']);
    expect(screen.getByLabelText('gone')).toBeChecked();

    await userEvent.click(screen.getByLabelText('gone'));
    expect(onChange).toHaveBeenCalledWith(['Read']);
  });

  it('reads the Python tools again when the workflow changes', async () => {
    callTool.mockImplementation((_name: string, args: { workflow: string }) =>
      Promise.resolve(args.workflow === 'tdd' ? ['lint'] : ['deploy']),
    );
    const { rerender } = renderChecklist();
    await screen.findByLabelText('lint');

    rerender(<ToolChecklist workspace="dev" workflow="other" tools={[]} onChange={vi.fn()} />);

    await screen.findByLabelText('deploy');
    expect(screen.queryByLabelText('lint')).toBeNull();
    expect(callTool).toHaveBeenLastCalledWith('list_python_tools', { workspace: 'dev', workflow: 'other' });
  });
});
