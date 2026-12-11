import { render } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { Output, State } from '../types';
import { StateBox, type GraphContext } from './StateBox';

function state(fields: Partial<State> = {}): State {
  return {
    id: 'planify',
    name: 'Planify',
    kind: 'agent',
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
    ...fields,
  };
}

const context: GraphContext = {
  workflowLabel: (ref) => ref.workflow,
  onToggle: vi.fn(),
  selection: null,
  onSelect: vi.fn(),
  onOpen: vi.fn(),
  onDragStart: vi.fn(),
  offset: null,
  hovered: null,
  onHover: vi.fn(),
  onGripStart: vi.fn(),
  grip: null,
};

function draw(drawn: State) {
  return render(
    <svg>
      <StateBox state={drawn} context={context} />
    </svg>,
  );
}

const tasks = (fields: Partial<State> = {}) =>
  state({
    id: 'tasks',
    name: 'Tasks',
    kind: 'subworkflow',
    subworkflow: { workspace: 'dev', workflow: 'dev-review-task' },
    foreach: 'input("tasks")',
    ...fields,
  });

describe('StateBox inputs and outputs (B28)', () => {
  it('draws an input chip and an output chip with their distinct classes', () => {
    const { container } = draw(
      state({
        inputs: [{ name: 'spec', from: 'write.spec', cond: '' }],
        outputs: [{ name: 'tasks', kind: 'value', type: 'list' }],
      }),
    );
    const input = container.querySelector('g.chip.input')!;
    const output = container.querySelector('g.chip.output')!;
    expect(input.querySelector('text')!.textContent).toBe('spec');
    expect(output.querySelector('text')!.textContent).toBe('tasks');
    expect(input).not.toHaveClass('output');
    expect(output).not.toHaveClass('input');
  });

  it('A1: marks a conditional input chip and shows its condition in its title', () => {
    const { container } = draw(tasks({ inputs: [{ name: 'tasks', from: 'planify.tasks', cond: 'ready(item)' }] }));
    const chip = container.querySelector('g.chip.input')!;
    expect(chip).toHaveClass('cond');
    expect(chip.querySelector('title')!.textContent).toContain('ready(item)');
  });

  it('does not mark an input chip with no condition', () => {
    const { container } = draw(state({ inputs: [{ name: 'spec', from: 'write.spec', cond: '' }] }));
    expect(container.querySelector('g.chip.input')).not.toHaveClass('cond');
  });

  it('A1: shows max 4 in the badge of a for each node with max_parallel 4', () => {
    const { container } = draw(tasks({ max_parallel: 4 }));
    expect(container.querySelector('text.foreach')!.textContent).toContain('max 4');
  });

  it('shows no max in the badge of a for each node with no max_parallel', () => {
    const { container } = draw(tasks({ max_parallel: null }));
    expect(container.querySelector('text.foreach')!.textContent).not.toContain('max');
  });

  it('draws no chip for a node with no inputs and no outputs', () => {
    const { container } = draw(state({ inputs: [], outputs: [] }));
    expect(container.querySelector('.chip')).toBeNull();
  });
});

describe('StateBox label of a box (B13)', () => {
  const inner = [state({ id: 'init-2', kind: 'initial' }), state({ id: 'lint', name: 'Lint' })];

  it('shows "Box" under the name of a collapsed box, never its model', () => {
    const { container } = draw(state({ kind: 'box', model: 'gpt-5-mini', children: inner, collapsed: true }));
    const sub = container.querySelector('.node text.sub')!;
    expect(sub.textContent).toBe('Box');
    expect(container.textContent).not.toContain('gpt-5-mini');
  });

  it('shows "Box" after the name in the header of an expanded box, never its model', () => {
    const { container } = draw(state({ kind: 'box', model: 'gpt-5-mini', children: inner }));
    const header = container.querySelector('.box-h')!;
    expect(header.querySelector('tspan.sub')!.textContent).toBe('Box');
    expect(header.textContent).not.toContain('gpt-5-mini');
  });

  it('shows "Box" under the name of a box with no children', () => {
    const { container } = draw(state({ kind: 'box', model: 'gpt-5-mini' }));
    expect(container.querySelector('.node text.sub')!.textContent).toBe('Box');
  });
});

describe('StateBox badge of a collapsed box', () => {
  const box = (names: string[]) =>
    state({
      kind: 'box',
      collapsed: true,
      children: [
        state({ id: 'init-2', kind: 'initial' }),
        ...names.map((name) => state({ id: name.toLowerCase(), name })),
        state({ id: 'end-2', kind: 'final' }),
      ],
    });

  it('says "1 state" for one inner state, in the singular', () => {
    const { container } = draw(box(['Inner']));
    expect(container.querySelector('.node text.badge')!.textContent).toBe('▣ 1 state');
  });

  it('says "2 states" for two inner states', () => {
    const { container } = draw(box(['Lint', 'Test']));
    expect(container.querySelector('.node text.badge')!.textContent).toBe('▣ 2 states');
  });
});

describe('StateBox chip of a files output (B18)', () => {
  const titleOf = (output: Output) => {
    const { container } = draw(state({ outputs: [output] }));
    const chip = container.querySelector('g.chip.output')!;
    return chip.querySelector('title')!.textContent;
  };

  it('B18: the chip of a files output has the tooltip files <path>', () => {
    expect(titleOf({ name: 'tasks', kind: 'files', path: '~/work/{run}/tasks_{N}.md' })).toContain(
      'files ~/work/{run}/tasks_{N}.md',
    );
  });

  it('keeps file <path> for a file output', () => {
    const title = titleOf({ name: 'spec', kind: 'file', path: 'spec.md' });
    expect(title).toContain('file spec.md');
    expect(title).not.toContain('files');
  });
});
