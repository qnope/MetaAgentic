import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { Selection, State, StateKind } from '../types';
import { RichText } from './RichText';

function state(id: string, name: string, kind: StateKind, children: State[] = []): State {
  return {
    id,
    name,
    kind,
    position: { x: 0, y: 0 },
    model: null,
    temperature: null,
    tools: [],
    max_turns: null,
    effort: null,
    prompt: '',
    subworkflow: null,
    transitions: [],
    children,
    collapsed: false,
  };
}

// `developer` is nested two levels deep: build > code > developer.
const states: State[] = [
  state('build', 'Build', 'agent', [state('code', 'Code', 'agent', [state('developer', 'Developer', 'agent')])]),
];

function renderText(text: string, selection: Selection = null, onSelect = vi.fn()) {
  const view = render(<RichText text={text} states={states} selection={selection} onSelect={onSelect} />);
  return { ...view, onSelect };
}

describe('RichText', () => {
  it('renders a nested state reference as a chip with its icon and name between the plain text', () => {
    const { container } = renderText('see {{developer}} now');
    const chip = screen.getByText('Developer').closest('.chip');
    expect(chip).not.toBeNull();
    expect(chip).toHaveTextContent('◆Developer');
    expect(container).toHaveTextContent('see ◆Developer now');
  });

  it('highlights the chip of the selected state', () => {
    renderText('see {{developer}}', { type: 'state', id: 'developer' });
    expect(screen.getByText('Developer').closest('.chip')).toHaveClass('sel');
  });

  it('does not highlight the chip of a state that is not selected', () => {
    renderText('see {{developer}}', { type: 'state', id: 'code' });
    expect(screen.getByText('Developer').closest('.chip')).not.toHaveClass('sel');
  });

  it('renders a reference to an unknown state as a "deleted state" chip', () => {
    renderText('{{gone}}');
    const chip = screen.getByText('deleted state');
    expect(chip).toHaveClass('chip', 'gone');
  });

  it('selects the state when its chip is clicked', () => {
    const { onSelect } = renderText('see {{developer}}');
    fireEvent.click(screen.getByText('Developer').closest('.chip')!);
    expect(onSelect).toHaveBeenCalledWith({ type: 'state', id: 'developer' });
  });
});
