import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ScxmlTab } from './ScxmlTab';
import type { State, StateKind, Transition, Workflow } from '../../types';

function state(id: string, kind: StateKind, transitions: Transition[] = [], children: State[] = []): State {
  return {
    id,
    name: id,
    kind,
    position: { x: 0, y: 0 },
    model: null,
    temperature: null,
    tools: [],
    max_turns: null,
    effort: null,
    prompt: '',
    subworkflow: null,
    transitions,
    children,
    collapsed: false,
  };
}

const to = (target: string, event = ''): Transition => ({ event, target, cond: '' });

const workflow: Workflow = {
  id: 'tdd-loop',
  name: 'TDD loop',
  updated: 0,
  settings: { default_model: 'claude-sonnet-4-5', max_iterations: 10, mode: 'sequential', default_effort: null },
  states: [
    state('init', 'initial', [to('developer')]),
    state('developer', 'agent', [to('end', 'done')], [
      state('dev-init', 'initial', [to('write')]),
      state('write', 'agent', [to('dev-end', 'written')]),
      state('dev-end', 'final'),
    ]),
    state('end', 'final'),
  ],
  messages: [],
};

const lineOf = (text: string) => screen.getByText((_, element) => element?.classList.contains('ln') === true && element.textContent === text);
const highlighted = (container: HTMLElement) => Array.from(container.querySelectorAll('.ln.hl')).map((line) => line.textContent);

describe('ScxmlTab', () => {
  const scrollIntoView = vi.fn();

  beforeEach(() => {
    scrollIntoView.mockClear();
    Element.prototype.scrollIntoView = scrollIntoView;
  });

  it('shows the SCXML of the workflow, one line per element, with the tags, attributes and values highlighted', () => {
    const { container } = render(<ScxmlTab workflow={workflow} selection={null} onSelect={() => {}} />);

    expect(container.querySelector('pre.scxml')).not.toBeNull();
    const line = lineOf('    <initial><transition target="write"/></initial>');
    expect(Array.from(line.querySelectorAll('.tag')).map((tag) => tag.textContent)).toEqual(['initial', 'transition', 'initial']);
    expect(line.querySelector('.attr')).toHaveTextContent('target');
    expect(line.querySelector('.val')).toHaveTextContent('"write"');
    expect(highlighted(container)).toEqual([]);
  });

  it('highlights the lines of the selected state and scrolls to them', () => {
    const { container } = render(
      <ScxmlTab workflow={workflow} selection={{ type: 'state', id: 'developer' }} onSelect={() => {}} />,
    );

    expect(highlighted(container)).toEqual([
      '  <state id="developer">',
      '    <transition event="done" target="end"/>',
      '  </state>',
    ]);
    expect(scrollIntoView).toHaveBeenCalledTimes(1);
    expect(scrollIntoView.mock.contexts[0]).toBe(container.querySelector('.ln.hl'));
  });

  it('highlights the source state of a selected transition', () => {
    const { container } = render(
      <ScxmlTab workflow={workflow} selection={{ type: 'transition', from: 'write', idx: 0 }} onSelect={() => {}} />,
    );

    expect(highlighted(container)).toEqual([
      '    <state id="write">',
      '      <transition event="written" target="dev-end"/>',
      '    </state>',
    ]);
  });

  it('selects the state of a clicked line', () => {
    const onSelect = vi.fn();
    render(<ScxmlTab workflow={workflow} selection={null} onSelect={onSelect} />);

    fireEvent.click(lineOf('    <transition event="done" target="end"/>'));
    expect(onSelect).toHaveBeenLastCalledWith({ type: 'state', id: 'developer' });

    fireEvent.click(lineOf('    <final id="dev-end"/>'));
    expect(onSelect).toHaveBeenLastCalledWith({ type: 'state', id: 'dev-end' });
    expect(onSelect).toHaveBeenCalledTimes(2);
  });

  it('selects nothing on a click on a line of no state', () => {
    const onSelect = vi.fn();
    render(<ScxmlTab workflow={workflow} selection={null} onSelect={onSelect} />);

    fireEvent.click(lineOf('</scxml>'));
    expect(onSelect).not.toHaveBeenCalled();
  });
});
