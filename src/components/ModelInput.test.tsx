import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { ModelInput } from './ModelInput';

describe('ModelInput', () => {
  it('suggests the models in a datalist of the input', () => {
    render(<ModelInput value="" suggestions={['a', 'b']} onSave={vi.fn()} />);

    const input = screen.getByRole('combobox');
    const list = document.getElementById(input.getAttribute('list') ?? '');
    expect(list?.tagName).toBe('DATALIST');
    expect([...(list?.querySelectorAll('option') ?? [])].map((option) => option.value)).toEqual(['a', 'b']);
  });

  it('shows the model and saves any typed text, even one not suggested', async () => {
    const onSave = vi.fn();
    render(<ModelInput value="a" suggestions={['a', 'b']} onSave={onSave} />);
    const input = screen.getByRole('combobox');
    expect(input).toHaveValue('a');

    await userEvent.clear(input);
    await userEvent.type(input, 'llama3');
    expect(onSave).not.toHaveBeenCalled();
    await userEvent.tab();

    expect(input).toHaveValue('llama3');
    expect(onSave).toHaveBeenCalledTimes(1);
    expect(onSave).toHaveBeenLastCalledWith('llama3');
  });
});
