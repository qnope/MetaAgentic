import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import GraphViewToggle from './GraphViewToggle';

describe('GraphViewToggle', () => {
  it('calls onChange with "dependencies" on a click on "Dependencies"', async () => {
    const onChange = vi.fn();
    render(<GraphViewToggle view="workflow" onChange={onChange} />);

    await userEvent.click(screen.getByRole('button', { name: 'Dependencies' }));

    expect(onChange).toHaveBeenCalledWith('dependencies');
  });

  it('calls onChange with "workflow" on a click on "Workflow"', async () => {
    const onChange = vi.fn();
    render(<GraphViewToggle view="dependencies" onChange={onChange} />);

    await userEvent.click(screen.getByRole('button', { name: 'Workflow' }));

    expect(onChange).toHaveBeenCalledWith('workflow');
  });

  it('gives the "on" class to the button of the active view only', () => {
    render(<GraphViewToggle view="dependencies" onChange={() => {}} />);

    expect(screen.getByRole('button', { name: 'Dependencies' })).toHaveClass('on');
    expect(screen.getByRole('button', { name: 'Workflow' })).not.toHaveClass('on');
  });
});
