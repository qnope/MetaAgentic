import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { State, StateKind, Transition, Workflow } from '../types';
import StatusBar from './StatusBar';

function link(target: string, event = 'next'): Transition {
  return { event, target, cond: '' };
}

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

function workflow(states: State[]): Workflow {
  return {
    id: 'tdd',
    name: 'TDD',
    updated: 0,
    settings: { default_model: 'claude-sonnet-4-5', max_iterations: 10, mode: 'sequential', default_effort: null },
    states,
    messages: [],
  };
}

describe('StatusBar', () => {
  it('counts the states and the transitions at every depth, without the Initial and Final steps in the states', () => {
    const box = state('box', 'agent', [link('end')], [
      state('box-initial', 'initial', [link('write', '')]),
      state('write', 'agent', [link('box-end')]),
      state('review', 'human', [link('box-end')]),
      state('box-end', 'final'),
    ]);
    const states = [
      state('initial', 'initial', [link('plan', '')]),
      state('plan', 'agent', [link('box')]),
      box,
      state('run', 'tool'),
      state('end', 'final'),
    ];

    render(<StatusBar workflow={workflow(states)} />);

    expect(screen.getByText('5 states · 6 transitions')).toHaveClass('status');
  });

  it('counts the agent and the transition of the Initial step of a new workflow', () => {
    const states = [state('initial', 'initial', [link('end', '')]), state('end', 'final'), state('new-agent', 'agent')];

    render(<StatusBar workflow={workflow(states)} />);

    expect(screen.getByText('1 states · 1 transitions')).toBeInTheDocument();
  });
});
