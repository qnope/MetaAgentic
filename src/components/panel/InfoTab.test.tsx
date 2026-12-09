import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { Selection, State, StateKind, Workflow } from '../../types';
import type { DependencyGraphResult } from '../DependencyGraph';
import { InfoTab } from './InfoTab';

function state(id: string, name: string, kind: StateKind, extra: Partial<State> = {}): State {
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
    children: [],
    collapsed: false,
    ...extra,
  };
}

function to(target: string, event = '', cond = '') {
  return { event, target, cond };
}

function workflow(id: string, name: string, states: State[]): Workflow {
  return {
    id,
    name,
    updated: 0,
    settings: { default_model: 'claude-sonnet-5-5', max_iterations: 10, mode: 'sequential', default_effort: null },
    states,
    messages: [],
  };
}

const triage = workflow('triage', 'Triage', [
  state('start', 'Start', 'initial', { transitions: [to('classify')] }),
  state('classify', 'Classify', 'agent', {
    model: 'claude-sonnet-5-5',
    tools: ['Read', 'Bash'],
    prompt: 'You classify tickets.\nBe short.\nAnswer bug or done.',
    transitions: [to('fix', 'bug', 'severity > 2'), to('end', 'done'), to('abandoned', 'wontfix')],
    children: [
      state('c-start', 'Begin', 'initial', { transitions: [to('read')] }),
      state('read', 'Read ticket', 'tool', { transitions: [to('c-end', 'ok')] }),
      state('orphan', 'Orphan', 'human'),
      state('c-end', 'Classified', 'final'),
    ],
  }),
  state('fix', 'Fix', 'subworkflow', {
    subworkflow: { workspace: 'development', workflow: 'tdd-bugfix' },
    transitions: [to('end', 'fixed')],
  }),
  state('end', 'End', 'final'),
  state('abandoned', 'Abandoned', 'final'),
]);

const bugfix = workflow('tdd-bugfix', 'TDD-bugfix', [
  state('b-start', 'Start', 'initial', { transitions: [to('b-end')] }),
  state('b-end', 'End', 'final'),
]);

const graph: DependencyGraphResult = {
  nodes: [
    { id: 'triage', name: 'Triage', workspace_id: 'ticketing', workspace_name: 'Ticketing' },
    { id: 'tdd-bugfix', name: 'TDD-bugfix', workspace_id: 'development', workspace_name: 'Development' },
    { id: 'release', name: 'Release', workspace_id: 'development', workspace_name: 'Development' },
  ],
  edges: [
    {
      from: { workspace: 'ticketing', workflow: 'triage' },
      to: { workspace: 'development', workflow: 'tdd-bugfix' },
      state: 'Fix',
    },
    {
      from: { workspace: 'development', workflow: 'release' },
      to: { workspace: 'ticketing', workflow: 'triage' },
      state: 'Triage',
    },
  ],
};

function renderTab(selection: Selection, open: Workflow = triage, workspace = 'ticketing') {
  const onSelect = vi.fn();
  const onOpen = vi.fn();
  const view = render(
    <InfoTab
      workspace={workspace}
      workflow={open}
      selection={selection}
      graph={graph}
      onSelect={onSelect}
      onOpen={onOpen}
    />,
  );
  return { ...view, onSelect, onOpen };
}

/** The value next to the label `label`. */
function field(label: string): HTMLElement {
  return screen.getByText(label, { selector: 'dt' }).nextElementSibling as HTMLElement;
}

/** The ids of the state chips of an element, in order. */
function chips(element: HTMLElement): string[] {
  return Array.from(element.querySelectorAll('[data-ref]')).map((chip) => chip.getAttribute('data-ref') ?? '');
}

describe('InfoTab with no selection', () => {
  it('shows the state count by kind at every depth, the transition count, the first step and the Final steps of the top level', () => {
    renderTab(null);

    expect(field('States')).toHaveTextContent(
      '9 (2 initial, 1 agent, 1 tool, 1 human validation, 1 sub-workflow, 3 final)',
    );
    expect(field('Transitions')).toHaveTextContent('7');
    expect(chips(field('First step'))).toEqual(['classify']);
    expect(chips(field('Final steps'))).toEqual(['end', 'abandoned']);
  });

  it('selects a state when its chip is clicked', () => {
    const { onSelect } = renderTab(null);

    fireEvent.click(screen.getByText('Classify'));

    expect(onSelect).toHaveBeenCalledWith({ type: 'state', id: 'classify' });
  });

  it('lists a state at depth 2 that no transition of its level reaches in the unreachable states', () => {
    renderTab(null);

    expect(chips(field('Unreachable states'))).toEqual(['orphan']);
  });

  it('lists the workflows it uses and the workflows that use it, from the dependency graph', () => {
    renderTab(null);

    expect(field('Uses')).toHaveTextContent('Development / TDD-bugfix');
    expect(field('Uses')).not.toHaveTextContent('Release');
    expect(field('Used by')).toHaveTextContent('Development / Release');
    expect(field('Used by')).not.toHaveTextContent('TDD-bugfix');
  });

  it('opens a used workflow when it is clicked, and shows Used by on the used workflow', () => {
    const { onOpen } = renderTab(null);

    fireEvent.click(screen.getByText('Development / TDD-bugfix'));

    expect(onOpen).toHaveBeenCalledWith('development', 'tdd-bugfix');

    renderTab(null, bugfix, 'development');
    expect(screen.getAllByText('Ticketing / Triage', { selector: '[role="link"]' })).toHaveLength(1);
  });

  it('opens a workflow that uses it when it is clicked', () => {
    const { onOpen } = renderTab(null);

    fireEvent.click(screen.getByText('Development / Release'));

    expect(onOpen).toHaveBeenCalledWith('development', 'release');
  });

  it('shows "none" when it uses no workflow and no workflow uses it', () => {
    renderTab(null, workflow('alone', 'Alone', bugfix.states), 'development');

    expect(field('Uses')).toHaveTextContent('none');
    expect(field('Used by')).toHaveTextContent('none');
    expect(field('Unreachable states')).toHaveTextContent('none');
  });
});

describe('InfoTab with a selected state', () => {
  it('shows its SCXML id, kind, parent, children with their first step and Final steps, model, tools and prompt line count', () => {
    renderTab({ type: 'state', id: 'classify' });

    expect(field('SCXML id')).toHaveTextContent('classify');
    expect(field('Kind')).toHaveTextContent('Agent');
    expect(field('Parent')).toHaveTextContent('Top level');
    expect(chips(field('Children'))).toEqual(['c-start', 'read', 'orphan', 'c-end']);
    expect(chips(field('First step'))).toEqual(['read']);
    expect(chips(field('Final steps'))).toEqual(['c-end']);
    expect(field('Model')).toHaveTextContent('claude-sonnet-5-5');
    expect(field('Tools')).toHaveTextContent('Read, Bash');
    expect(field('System prompt')).toHaveTextContent('3 lines');
  });

  it('shows its incoming and outgoing transitions as links that select them', () => {
    const { onSelect } = renderTab({ type: 'state', id: 'classify' });

    expect(chips(field('Incoming'))).toEqual(['start']);
    expect(chips(field('Outgoing'))).toEqual(['fix', 'end', 'abandoned']);

    fireEvent.click(screen.getByText('↳ wontfix'));
    expect(onSelect).toHaveBeenLastCalledWith({ type: 'transition', from: 'classify', idx: 2 });

    fireEvent.click(field('Incoming').querySelector('[data-tsel]') as HTMLElement);
    expect(onSelect).toHaveBeenLastCalledWith({ type: 'transition', from: 'start', idx: 0 });

    fireEvent.click(screen.getByText('Abandoned'));
    expect(onSelect).toHaveBeenLastCalledWith({ type: 'state', id: 'abandoned' });
  });

  it('shows the parent of a nested state as a chip, and its incoming transitions from its level', () => {
    renderTab({ type: 'state', id: 'read' });

    expect(chips(field('Parent'))).toEqual(['classify']);
    expect(chips(field('Incoming'))).toEqual(['c-start']);
    expect(chips(field('Outgoing'))).toEqual(['c-end']);
    expect(field('Children')).toHaveTextContent('none');
    expect(field('Model')).toHaveTextContent('none');
    expect(field('Tools')).toHaveTextContent('none');
    expect(field('System prompt')).toHaveTextContent('empty');
  });
});

describe('InfoTab with a selected transition', () => {
  it('shows its source, target, event and condition', () => {
    renderTab({ type: 'transition', from: 'classify', idx: 0 });

    expect(chips(field('Source'))).toEqual(['classify']);
    expect(chips(field('Target'))).toEqual(['fix']);
    expect(field('Event')).toHaveTextContent('bug');
    expect(field('Condition')).toHaveTextContent('severity > 2');
  });

  it('shows "none" for a transition with no condition', () => {
    renderTab({ type: 'transition', from: 'classify', idx: 1 });

    expect(field('Condition')).toHaveTextContent('none');
  });

  it.each<[string, Selection]>([
    ['no selection', null],
    ['a selected state', { type: 'state', id: 'classify' }],
    ['a selected transition', { type: 'transition', from: 'classify', idx: 0 }],
  ])('shows no simulated run statistics with %s', (_, selection) => {
    const { container } = renderTab(selection);

    expect(container).not.toHaveTextContent(/simulated/i);
    expect(container).not.toHaveTextContent(/runs|duration|tokens|cost/i);
  });
});
