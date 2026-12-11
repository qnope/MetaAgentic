import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { callTool } from '../api';
import type { Selection, State, StateKind, Transition, Workflow } from '../types';
import { WorkflowGraph } from './WorkflowGraph';

vi.mock('../api', () => ({ callTool: vi.fn() }));

function state(id: string, kind: StateKind, x: number, y: number, fields: Partial<State> = {}): State {
  return {
    id,
    name: id,
    kind,
    position: { x, y },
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

function draw(states: State[], selection: Selection = null) {
  const onSelect = vi.fn();
  const onOpen = vi.fn();
  const view = render(
    <WorkflowGraph workspace="dev" workflow={workflow(states)} selection={selection} onSelect={onSelect} onOpen={onOpen} />,
  );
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

// A1 and A2 of workflow-editor-fixes: init -> plan -> dev -> review, three 150×54 agents on one row.
function planDevReview(devTransitions: Transition[] = [to('review', 'dev.done')]): State[] {
  return [
    state('init', 'initial', 20, 300, { transitions: [to('plan')] }),
    state('plan', 'agent', 100, 100, { name: 'Plan', transitions: [{ event: 'plan.done', target: 'dev', cond: 'ready() == True' }] }),
    state('dev', 'agent', 400, 100, { name: 'Dev', transitions: devTransitions }),
    state('review', 'agent', 700, 100, { name: 'Review', transitions: [to('end', 'ok')] }),
    state('end', 'final', 1000, 100, { name: 'End' }),
  ];
}

/** The head of the arrow of the transition `idx` of `from`, and its place on the canvas (its level is the top one). */
function head(container: HTMLElement, from: string, idx = 0): { grip: Element; at: [number, number] } {
  const grip = container.querySelector(`.arrow-head[data-from="${from}"][data-idx="${idx}"]`);
  if (!grip) throw new Error(`no head of ${from}#${idx}`);
  return { grip, at: [Number(grip.getAttribute('cx')), Number(grip.getAttribute('cy'))] };
}

/** The canvas place of the head of an arrow drawn in a box: its level origin plus its place in the level. */
function headIn(container: HTMLElement, from: string, origin: [number, number]) {
  const { grip, at } = head(container, from);
  return { grip, at: [origin[0] + at[0], origin[1] + at[1]] as [number, number] };
}

const handle = (container: HTMLElement, id: string) => element(container, id).querySelector(':scope > .arrow-handle');

describe('WorkflowGraph moving the head of an arrow (B6, B7)', () => {
  it('B6: sets the target of the transition to the sibling under the drop, and selects the transition (A1)', async () => {
    const { container, onSelect } = draw(planDevReview());
    const { grip, at } = head(container, 'plan');
    drag(grip, at, [775, 127]);
    expect(callTool).toHaveBeenCalledTimes(1);
    expect(callTool).toHaveBeenCalledWith('update_transition', {
      workspace: 'dev',
      workflow: 'tdd',
      state: 'plan',
      index: 0,
      target: 'review',
    });
    await waitFor(() => expect(onSelect).toHaveBeenLastCalledWith({ type: 'transition', from: 'plan', idx: 0 }));
    fireEvent.click(container.querySelector('svg.workflow-graph')!);
    expect(onSelect).toHaveBeenCalledTimes(1);
  });

  it('B6: does not move the source nor the target state during the drag of the head', () => {
    const { container } = draw(planDevReview());
    const { grip, at } = head(container, 'plan');
    drag(grip, at, [775, 127], false);
    expect(element(container, 'dev').getAttribute('transform')).toBe('translate(400,100)');
    expect(element(container, 'plan').getAttribute('transform')).toBe('translate(100,100)');
    fireEvent.mouseUp(window, { clientX: 775, clientY: 127 });
    expect(callTool).not.toHaveBeenCalledWith('update_state', expect.anything());
  });

  it.each([
    ['the empty canvas', [300, 500]],
    ['its own source', [175, 127]],
    ['an Initial step', [30, 310]],
  ] as [string, [number, number]][])('B7: calls no tool and selects nothing when the head is dropped on %s', (_, point) => {
    const { container, onSelect } = draw(planDevReview());
    const { grip, at } = head(container, 'plan');
    drag(grip, at, point);
    fireEvent.click(container.querySelector('svg.workflow-graph')!);
    expect(callTool).not.toHaveBeenCalled();
    expect(onSelect).not.toHaveBeenCalled();
  });

  it('B7: calls no tool when the head is dropped on a state of another level', () => {
    const { container } = draw(developerWorkflow());
    // write-test -> write-code is drawn in the box developer at (200,40); end is a top-level state at (1200,100).
    const { grip, at } = headIn(container, 'write-test', [200, 40]);
    drag(grip, at, [1275, 127]);
    expect(callTool).not.toHaveBeenCalled();
  });

  it('B7: calls no tool when the head is dropped on a state inside a sibling box', () => {
    const { container } = draw(developerWorkflow());
    const { grip, at } = head(container, 'init');
    // lint is inside write-code, inside developer: at (580,250) on the canvas.
    drag(grip, at, [650, 270]);
    expect(callTool).not.toHaveBeenCalled();
  });
});

describe('WorkflowGraph handle of a state (B8)', () => {
  it('draws a handle on the right border of a selected agent', () => {
    const { container } = draw(planDevReview(), { type: 'state', id: 'dev' });
    const circle = handle(container, 'dev');
    expect(circle).not.toBeNull();
    expect(circle!.getAttribute('cx')).toBe('150');
    expect(handle(container, 'plan')).toBeNull();
  });

  it('draws a handle on a selected box', () => {
    const { container } = draw(developerWorkflow(), { type: 'state', id: 'developer' });
    expect(handle(container, 'developer')).not.toBeNull();
  });

  it.each(['init', 'end'])('draws no handle on the selected %s step', (id) => {
    const { container } = draw(planDevReview(), { type: 'state', id });
    expect(container.querySelector('.arrow-handle')).toBeNull();
  });

  it('draws a handle on a hovered state, and none once the mouse leaves it', () => {
    const { container } = draw(planDevReview());
    fireEvent.mouseOver(element(container, 'plan'));
    expect(handle(container, 'plan')).not.toBeNull();
    fireEvent.mouseOver(container.querySelector('svg.workflow-graph')!);
    expect(handle(container, 'plan')).toBeNull();
  });

  it('draws no handle on a hovered Final step', () => {
    const { container } = draw(planDevReview());
    fireEvent.mouseOver(element(container, 'end'));
    expect(container.querySelector('.arrow-handle')).toBeNull();
  });
});

describe('WorkflowGraph drawing a transition with the handle (B9, B10)', () => {
  it('B9: adds a transition new.event to the sibling under the drop, and selects it (A2)', async () => {
    const { container, onSelect } = draw(planDevReview(), { type: 'state', id: 'dev' });
    drag(handle(container, 'dev')!, [550, 127], [175, 127]);
    expect(callTool).toHaveBeenCalledTimes(1);
    expect(callTool).toHaveBeenCalledWith('add_transition', {
      workspace: 'dev',
      workflow: 'tdd',
      state: 'dev',
      event: 'new.event',
      target: 'plan',
    });
    await waitFor(() => expect(onSelect).toHaveBeenLastCalledWith({ type: 'transition', from: 'dev', idx: 1 }));
    fireEvent.click(container.querySelector('svg.workflow-graph')!);
    expect(onSelect).toHaveBeenCalledTimes(1);
  });

  it('B9: takes the first free event new.event2 when new.event is used', () => {
    const { container } = draw(planDevReview([to('review', 'new.event')]), { type: 'state', id: 'dev' });
    drag(handle(container, 'dev')!, [550, 127], [175, 127]);
    expect(callTool).toHaveBeenCalledWith('add_transition', expect.objectContaining({ event: 'new.event2', target: 'plan' }));
  });

  it('B9: does not move the state during the drag of its handle', () => {
    const { container } = draw(planDevReview(), { type: 'state', id: 'dev' });
    drag(handle(container, 'dev')!, [550, 127], [175, 127], false);
    expect(element(container, 'dev').getAttribute('transform')).toBe('translate(400,100)');
    fireEvent.mouseUp(window, { clientX: 175, clientY: 127 });
    expect(callTool).not.toHaveBeenCalledWith('update_state', expect.anything());
  });

  it.each([
    ['the empty canvas', [300, 500]],
    ['the state itself', [475, 127]],
    ['an Initial step', [30, 310]],
  ] as [string, [number, number]][])('B10: adds no transition when the handle is dropped on %s (A2)', (_, point) => {
    const { container, onSelect } = draw(planDevReview(), { type: 'state', id: 'dev' });
    drag(handle(container, 'dev')!, [550, 127], point);
    fireEvent.click(container.querySelector('svg.workflow-graph')!);
    expect(callTool).not.toHaveBeenCalled();
    expect(onSelect).not.toHaveBeenCalled();
  });

  it('B10: adds no transition when the handle is dropped on a state of another level', () => {
    const { container } = draw(developerWorkflow(), { type: 'state', id: 'write-test' });
    // write-test is at (260,90) on the canvas: its handle at (410,117); end is a top-level state at (1200,100).
    drag(handle(container, 'write-test')!, [410, 117], [1275, 127]);
    expect(callTool).not.toHaveBeenCalled();
  });
});
