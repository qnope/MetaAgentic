import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { callTool } from '../api';
import type { State, StateKind, Transition, Workflow } from '../types';
import { WorkflowGraph } from './WorkflowGraph';

vi.mock('../api', () => ({ callTool: vi.fn() }));

function state(id: string, kind: StateKind, x: number, y: number, fields: Partial<State> = {}): State {
  return {
    id,
    name: id,
    kind,
    position: { x, y },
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
    ...fields,
  };
}

const to = (target: string, event = ''): Transition => ({ event, target, cond: '' });

function workflow(states: State[]): Workflow {
  return {
    id: 'tdd',
    name: 'TDD',
    updated: 0,
    settings: { default_model: 'gpt-5', max_iterations: 30, mode: 'sequential', default_effort: null },
    states,
    messages: [],
  };
}

function draw(states: State[]) {
  const onSelect = vi.fn();
  const onOpen = vi.fn();
  const view = render(<WorkflowGraph workspace="dev" workflow={workflow(states)} onSelect={onSelect} onOpen={onOpen} />);
  return { ...view, onSelect, onOpen };
}

function element(container: HTMLElement, id: string): Element {
  const found = container.querySelector(`[data-id="${id}"]`);
  if (!found) throw new Error(`no element ${id}`);
  return found;
}

const header = (container: HTMLElement, id: string) => element(container, id).querySelector(':scope > .box-h')!;

/** Presses the mouse on `target` at `from`, moves it to `to`, and releases it there. */
function drag(target: Element, from: [number, number], to: [number, number], release = true) {
  fireEvent.mouseDown(target, { clientX: from[0], clientY: from[1], button: 0 });
  fireEvent.mouseMove(window, { clientX: (from[0] + to[0]) / 2, clientY: (from[1] + to[1]) / 2 });
  fireEvent.mouseMove(window, { clientX: to[0], clientY: to[1] });
  if (release) fireEvent.mouseUp(window, { clientX: to[0], clientY: to[1] });
}

// A1: top level init -> developer -> end; developer (a box at 200,40, 798×528) holds init-2 -> write-test -> write-code -> end-2;
// write-code (a box at 500,200 absolute, 474×128) holds init-3 -> lint -> end-3.
function developerWorkflow(): State[] {
  const writeCode = state('write-code', 'agent', 300, 160, {
    name: 'Write code',
    transitions: [to('end-2', 'code.written')],
    children: [
      state('init-3', 'initial', 20, 60, { transitions: [to('lint')] }),
      state('lint', 'tool', 80, 50, { name: 'Lint', transitions: [to('end-3', 'lint.ok')] }),
      state('end-3', 'final', 300, 50, { name: 'End' }),
    ],
  });
  const developer = state('developer', 'agent', 200, 40, {
    name: 'Developer',
    transitions: [to('end', 'done')],
    children: [
      state('init-2', 'initial', 20, 60, { transitions: [to('write-test')] }),
      state('write-test', 'agent', 60, 50, { name: 'Write test', transitions: [to('write-code', 'test.written')] }),
      writeCode,
      state('end-2', 'final', 300, 450, { name: 'End' }),
    ],
  });
  return [
    state('init', 'initial', 40, 100, { transitions: [to('developer')] }),
    developer,
    state('end', 'final', 1200, 100, { name: 'End' }),
  ];
}

beforeEach(() => {
  vi.mocked(callTool).mockReset();
  vi.mocked(callTool).mockResolvedValue(null);
});

describe('WorkflowGraph selection (B49)', () => {
  it('selects the state of a clicked node', () => {
    const { container, onSelect } = draw(developerWorkflow());
    fireEvent.click(element(container, 'lint'));
    expect(onSelect).toHaveBeenLastCalledWith({ type: 'state', id: 'lint' });
  });

  it('selects the state of a clicked box header', () => {
    const { container, onSelect } = draw(developerWorkflow());
    fireEvent.click(header(container, 'write-code'));
    expect(onSelect).toHaveBeenLastCalledWith({ type: 'state', id: 'write-code' });
  });

  it('selects the transition of a clicked arrow', () => {
    const { container, onSelect } = draw(developerWorkflow());
    fireEvent.click(container.querySelector('.edge[data-from="lint"][data-idx="0"] path.hit')!);
    expect(onSelect).toHaveBeenLastCalledWith({ type: 'transition', from: 'lint', idx: 0 });
  });

  it('clears the selection on a click on the empty canvas', () => {
    const { container, onSelect } = draw(developerWorkflow());
    fireEvent.click(container.querySelector('svg.workflow-graph')!);
    expect(onSelect).toHaveBeenCalledTimes(1);
    expect(onSelect).toHaveBeenLastCalledWith(null);
  });

  it('opens the referenced workflow on a double click on a sub-workflow node', () => {
    const { container, onOpen } = draw([
      state('fix', 'subworkflow', 0, 0, { name: 'Fix bug', subworkflow: { workspace: 'tools', workflow: 'tdd-bugfix' } }),
    ]);
    fireEvent.doubleClick(element(container, 'fix'));
    expect(onOpen).toHaveBeenCalledWith({ workspace: 'tools', workflow: 'tdd-bugfix' });
  });
});

describe('WorkflowGraph drag in a level (B50)', () => {
  it('draws the node at the new place during the move, then calls update_state once with the new position', () => {
    const { container, onSelect } = draw([state('a', 'agent', 100, 100), state('end', 'final', 600, 400)]);
    drag(element(container, 'a'), [120, 120], [170, 120], false);
    expect(element(container, 'a').getAttribute('transform')).toBe('translate(150,100)');
    expect(callTool).not.toHaveBeenCalled();
    fireEvent.mouseUp(window, { clientX: 170, clientY: 120 });
    fireEvent.click(element(container, 'a'));
    expect(callTool).toHaveBeenCalledTimes(1);
    expect(callTool).toHaveBeenCalledWith('update_state', { workspace: 'dev', workflow: 'tdd', state: 'a', position: { x: 150, y: 100 } });
    expect(element(container, 'a').getAttribute('transform')).toBe('translate(150,100)');
    expect(onSelect).not.toHaveBeenCalled();
  });

  it('selects a clicked arrow after a drag released with no click', () => {
    const { container, onSelect } = draw(developerWorkflow());
    drag(element(container, 'write-test'), [270, 100], [270, 150]);
    const arrow = container.querySelector('.edge[data-from="lint"][data-idx="0"] path.hit')!;
    fireEvent.mouseDown(arrow, { clientX: 0, clientY: 0, button: 0 });
    fireEvent.mouseUp(arrow, { clientX: 0, clientY: 0, button: 0 });
    fireEvent.click(arrow);
    expect(onSelect).toHaveBeenCalledTimes(1);
    expect(onSelect).toHaveBeenLastCalledWith({ type: 'transition', from: 'lint', idx: 0 });
  });

  it('moves a box with all its content by its header (A1)', () => {
    const { container } = draw(developerWorkflow());
    drag(header(container, 'developer'), [210, 50], [260, 50], false);
    const developer = element(container, 'developer');
    expect(developer.getAttribute('transform')).toBe('translate(250,40)');
    expect(developer.querySelector('[data-id="write-test"]')!.getAttribute('transform')).toBe('translate(60,50)');
    expect(developer.querySelector('[data-id="lint"]')).not.toBeNull();
    fireEvent.mouseUp(window, { clientX: 260, clientY: 50 });
    expect(callTool).toHaveBeenCalledTimes(1);
    expect(callTool).toHaveBeenCalledWith('update_state', {
      workspace: 'dev',
      workflow: 'tdd',
      state: 'developer',
      position: { x: 250, y: 40 },
    });
  });

  it('moves a node inside its box with update_state when it is dropped in the same box', () => {
    const { container } = draw(developerWorkflow());
    drag(element(container, 'write-test'), [270, 100], [270, 150]);
    expect(callTool).toHaveBeenCalledTimes(1);
    expect(callTool).toHaveBeenCalledWith('update_state', {
      workspace: 'dev',
      workflow: 'tdd',
      state: 'write-test',
      position: { x: 60, y: 100 },
    });
  });
});

describe('WorkflowGraph drop into another box (B51)', () => {
  it('calls move_state with the agent node under the drop point as the new parent (A1)', () => {
    const { container } = draw([
      state('init', 'initial', 20, 20, { transitions: [to('developer')] }),
      state('developer', 'agent', 300, 40, { name: 'Developer' }),
      state('write-test', 'agent', 40, 300, { name: 'Write test' }),
      state('end', 'final', 600, 400, { name: 'End' }),
    ]);
    drag(element(container, 'write-test'), [50, 310], [350, 60]);
    expect(callTool).toHaveBeenCalledTimes(1);
    expect(callTool).toHaveBeenCalledWith('move_state', { workspace: 'dev', workflow: 'tdd', state: 'write-test', parent: 'developer' });
  });

  it('calls move_state with no parent when a node is dropped outside its box onto the canvas', () => {
    const { container } = draw(developerWorkflow());
    drag(element(container, 'write-test'), [270, 100], [1050, 650]);
    expect(callTool).toHaveBeenCalledTimes(1);
    expect(callTool).toHaveBeenCalledWith('move_state', { workspace: 'dev', workflow: 'tdd', state: 'write-test', parent: null });
  });

  it('calls move_state with the innermost box under the drop point when a node leaves its box', () => {
    const { container } = draw(developerWorkflow());
    drag(element(container, 'lint'), [590, 260], [300, 500]);
    expect(callTool).toHaveBeenCalledTimes(1);
    expect(callTool).toHaveBeenCalledWith('move_state', { workspace: 'dev', workflow: 'tdd', state: 'lint', parent: 'developer' });
  });

  it('shows the error of move_state as a banner and puts the box back at its place (A1)', async () => {
    vi.mocked(callTool).mockRejectedValue(new Error('A Final state cannot contain states.'));
    const { container } = draw(developerWorkflow());
    drag(header(container, 'developer'), [210, 50], [1210, 110]);
    expect(callTool).toHaveBeenCalledWith('move_state', { workspace: 'dev', workflow: 'tdd', state: 'developer', parent: 'end' });
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('A Final state cannot contain states.'));
    expect(element(container, 'developer').getAttribute('transform')).toBe('translate(200,40)');
  });

  it('B51: shows the banner out of the scrolling graph, so that it stays in view when the graph is scrolled', async () => {
    vi.mocked(callTool).mockRejectedValue(new Error('A Final state cannot contain states.'));
    const { container } = draw(developerWorkflow());
    drag(header(container, 'developer'), [210, 50], [1210, 110]);

    const banner = await screen.findByRole('alert');

    const scroller = container.querySelector('.graph');
    expect(scroller).toContainElement(container.querySelector('svg.workflow-graph') as HTMLElement);
    expect(scroller).not.toContainElement(banner);
  });

  it('B61: clears the banner of a failed drop once the workflow is reloaded after a successful change', async () => {
    vi.mocked(callTool).mockRejectedValue(new Error('A Final state cannot contain states.'));
    const { container, rerender } = draw(developerWorkflow());
    drag(header(container, 'developer'), [210, 50], [1210, 110]);
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('A Final state cannot contain states.'));

    rerender(<WorkflowGraph workspace="dev" workflow={workflow(developerWorkflow())} />);

    expect(screen.queryByRole('alert')).toBeNull();
  });
});

describe('WorkflowGraph short drags', () => {
  it('moves a box a little in its level instead of dropping it into a node hidden under the box', () => {
    const { container } = draw([
      state('init', 'initial', 20, 20, { transitions: [to('developer')] }),
      state('hidden', 'agent', 150, 80, { name: 'Hidden' }),
      state('developer', 'agent', 100, 40, {
        name: 'Developer',
        children: [
          state('init-2', 'initial', 20, 60, { transitions: [to('write-test')] }),
          state('write-test', 'agent', 60, 50, { name: 'Write test' }),
          state('end-2', 'final', 260, 50, { name: 'End' }),
        ],
      }),
      state('end', 'final', 800, 40, { name: 'End' }),
    ]);

    drag(header(container, 'developer'), [110, 50], [170, 100]);

    expect(callTool).toHaveBeenCalledTimes(1);
    expect(callTool).toHaveBeenCalledWith('update_state', {
      workspace: 'dev',
      workflow: 'tdd',
      state: 'developer',
      position: { x: 160, y: 90 },
    });
  });

  it('keeps a node dragged past the top-left corner of the canvas inside the canvas', () => {
    const { container } = draw([state('a', 'agent', 100, 100), state('end', 'final', 600, 400)]);

    drag(element(container, 'a'), [120, 120], [-200, 20]);

    expect(callTool).toHaveBeenCalledWith('update_state', { workspace: 'dev', workflow: 'tdd', state: 'a', position: { x: 0, y: 0 } });
  });
});
