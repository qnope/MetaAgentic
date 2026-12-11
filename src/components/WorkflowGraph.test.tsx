import { fireEvent, render, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { callTool } from '../api';
import { BOX_MARGIN, NH, NW } from '../graphLayout';
import type { State, StateKind, Transition, Workflow } from '../types';
import { WorkflowGraph } from './WorkflowGraph';

vi.mock('../api', () => ({ callTool: vi.fn() }));

function state(
  id: string,
  kind: StateKind,
  x: number,
  y: number,
  fields: Partial<State> = {},
): State {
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

const to = (target: string, event = '', cond = ''): Transition => ({ event, target, cond });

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

function draw(states: State[], workflowLabel?: (ref: { workspace: string; workflow: string }) => string) {
  return render(<WorkflowGraph workspace="dev" workflow={workflow(states)} workflowLabel={workflowLabel} />);
}

function element(container: HTMLElement, id: string): Element {
  const found = container.querySelector(`[data-id="${id}"]`);
  if (!found) throw new Error(`no element ${id}`);
  return found;
}

/** The control point of the quadratic curve of a path `M x,y Q cx,cy x2,y2`, and the middle of its ends. */
function curve(d: string) {
  const numbers = (d.match(/-?[\d.]+/g) ?? []).map(Number);
  const [x0, y0, cx, cy, x2, y2] = numbers;
  return { control: { x: cx, y: cy }, middle: { x: (x0 + x2) / 2, y: (y0 + y2) / 2 } };
}

// A1: top level init -> developer -> end; developer holds init-2 -> write-test -> write-code -> end-2;
// write-code holds its own graph init-3 -> lint -> end-3.
function developerWorkflow(collapsed = false): State[] {
  const writeCode = state('write-code', 'agent', 300, 160, {
    name: 'Write code',
    model: 'gpt-5',
    transitions: [to('end-2', 'code.written')],
    children: [
      state('init-3', 'initial', 20, 60, { transitions: [to('lint')] }),
      state('lint', 'box', 80, 50, { name: 'Lint', model: 'gpt-5-mini', transitions: [to('end-3', 'lint.ok')] }),
      state('end-3', 'final', 300, 50, { name: 'End' }),
    ],
  });
  const developer = state('developer', 'agent', 200, 40, {
    name: 'Developer',
    model: 'claude-opus-5-5',
    collapsed,
    transitions: [to('end', 'done')],
    children: [
      state('init-2', 'initial', 20, 60, { transitions: [to('write-test')] }),
      state('write-test', 'agent', 60, 50, { name: 'Write test', model: 'gpt-5', transitions: [to('write-code', 'test.written')] }),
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

describe('WorkflowGraph nodes', () => {
  it('draws a simple agent state as a 150×54 node with its icon, its name cut and its model', () => {
    const { container } = draw([
      state('dev', 'agent', 120, 80, { name: 'A very long developer name', model: 'gpt-5' }),
      state('short', 'agent', 400, 80, { name: 'Seventeen chars!!', model: 'gpt-5' }),
    ]);
    const node = element(container, 'dev');
    expect(node).toHaveClass('node');
    expect(node.getAttribute('transform')).toBe('translate(120,80)');
    const body = node.querySelector('rect.body')!;
    expect(body.getAttribute('width')).toBe(String(NW));
    expect(body.getAttribute('height')).toBe(String(NH));
    expect(node.querySelector('text.name')!.textContent).toBe('◆ A very long deve…');
    expect(node.querySelector('text.sub')!.textContent).toBe('gpt-5');
    expect(element(container, 'short').querySelector('text.name')!.textContent).toBe('◆ Seventeen chars!!');
  });

  it('draws the icon and the kind label of a human state', () => {
    const { container } = draw([state('ok', 'human', 0, 0, { name: 'Validation' })]);
    const node = element(container, 'ok');
    expect(node.querySelector('text.name')!.textContent).toBe('☺ Validation');
    expect(node.querySelector('text.sub')!.textContent).toBe('Human validation');
  });

  it('draws an Initial step as a filled circle of 20 px with no label', () => {
    const { container } = draw([state('init', 'initial', 30, 40, { transitions: [to('end')] }), state('end', 'final', 300, 40, { name: 'End' })]);
    const initial = element(container, 'init');
    const circle = initial.querySelector('circle')!;
    expect(Number(circle.getAttribute('r')) * 2).toBe(20);
    expect(circle.getAttribute('fill')).not.toBe('none');
    expect(initial.querySelector('text')).toBeNull();
    expect(initial.querySelector('rect')).toBeNull();
  });

  it('draws a selected Initial step with the selection stroke, like the other selected nodes (B67)', () => {
    const states = [
      state('init', 'initial', 30, 40, { transitions: [to('end')] }),
      state('end', 'final', 300, 40, { name: 'End' }),
    ];
    const { container, rerender } = draw(states);
    const circle = () => element(container, 'init').querySelector('circle')!;
    expect(circle().getAttribute('stroke') ?? 'none').toBe('none');

    rerender(<WorkflowGraph workspace="dev" workflow={workflow(states)} selection={{ type: 'state', id: 'init' }} />);

    expect(circle().getAttribute('stroke')).toBe('#5b7cfa');
    expect(Number(circle().getAttribute('stroke-width'))).toBeGreaterThan(0);
  });

  it('draws a Final step as a node with a double border and its name', () => {
    const { container } = draw([state('end', 'final', 300, 40, { name: 'End' })]);
    const final = element(container, 'end');
    expect(final.querySelectorAll('rect[rx]').length).toBeGreaterThanOrEqual(2);
    const inner = final.querySelector('rect:not(.body)[fill="none"]')!;
    expect(inner.getAttribute('stroke')).toBe('#6cc28b');
    expect(final.querySelector('text.name')!.textContent).toBe('■ End');
    expect(final.querySelector('text.sub')!.textContent).toBe('Final');
  });

  it('draws the referenced "Workspace / Workflow" under the name of a sub-workflow state', () => {
    const { container } = draw(
      [state('fix', 'subworkflow', 0, 0, { name: 'Fix bug', subworkflow: { workspace: 'dev', workflow: 'tdd-bugfix' } })],
      (ref) => (ref.workspace === 'dev' && ref.workflow === 'tdd-bugfix' ? 'Dev / TDD-bugfix' : '?'),
    );
    const node = element(container, 'fix');
    expect(node.querySelector('text.name')!.textContent).toBe('↪ Fix bug');
    expect(node.querySelector('text.sub')!.textContent).toBe('Dev / TDD-bugfix');
  });
});

/** A generous width of a character of the 11 px texts of a node, in px. */
const CHAR_WIDTH = 6.2;
/** The x where the texts of a node start, and the space kept at its right border. */
const TEXT_LEFT = 14;
const TEXT_RIGHT = 8;

/** Whether the text element, of `length` characters from its x, ends inside the node. */
function fitsInNode(text: Element): boolean {
  const length = text.textContent!.length;
  return Number(text.getAttribute('x')) + length * CHAR_WIDTH <= NW - TEXT_RIGHT;
}

describe('WorkflowGraph texts inside the node (B45, B47)', () => {
  it('cuts a long sub-workflow subtitle to fit in the node, with the whole text as a tooltip', () => {
    const { container } = draw(
      [state('fix', 'subworkflow', 0, 0, { name: 'Fix bug', subworkflow: { workspace: 'dev', workflow: 'tdd-development' } })],
      () => 'Development / TDD-development',
    );
    const node = element(container, 'fix');
    const sub = node.querySelector('text.sub')!;
    expect(sub.textContent).toMatch(/^Development \/ .*…$/);
    expect(Number(sub.getAttribute('x'))).toBe(TEXT_LEFT);
    expect(fitsInNode(sub)).toBe(true);
    expect(node.querySelector(':scope > title')!.textContent).toContain('Development / TDD-development');
  });

  it('draws the badge of a collapsed node on its own line under the model, every text inside the node', () => {
    const { container } = draw([
      state('write-test', 'agent', 100, 40, {
        name: 'Write test',
        model: 'claude-sonnet-5-5',
        collapsed: true,
        children: [
          state('init-2', 'initial', 20, 60, { transitions: [to('red')] }),
          state('red', 'agent', 60, 50, { name: 'Red' }),
          state('end-2', 'final', 260, 50, { name: 'End' }),
        ],
      }),
    ]);
    const node = element(container, 'write-test');
    const name = node.querySelector('text.name')!;
    const sub = node.querySelector('text.sub')!;
    const badge = node.querySelector('text.badge')!;
    expect(sub.textContent).toBe('claude-sonnet-5-5');
    expect(badge.textContent).toBe('▣ 1 states');
    const line = (text: Element) => Number(text.getAttribute('y'));
    expect(line(sub) - line(name)).toBeGreaterThanOrEqual(11);
    expect(line(badge) - line(sub)).toBeGreaterThanOrEqual(11);
    expect(line(badge)).toBeLessThanOrEqual(NH - 4);
    expect(fitsInNode(sub)).toBe(true);
    expect(fitsInNode(badge)).toBe(true);
  });
});

describe('WorkflowGraph canvas', () => {
  it('sizes the canvas to hold every state, so that the graph area scrolls to the farthest ones', () => {
    const { container } = draw([
      state('init', 'initial', 40, 100, { transitions: [to('reviewer')] }),
      state('reviewer', 'agent', 100, 560, { name: 'Reviewer' }),
      state('end', 'final', 900, 100, { name: 'End' }),
    ]);
    const svg = container.querySelector('svg.workflow-graph')!;
    expect(Number(svg.getAttribute('width'))).toBeGreaterThanOrEqual(900 + NW);
    expect(Number(svg.getAttribute('height'))).toBeGreaterThanOrEqual(560 + NH);
  });

  it('sizes the canvas to hold the boxes with their content', () => {
    const { container } = draw(developerWorkflow());
    const svg = container.querySelector('svg.workflow-graph')!;
    expect(Number(svg.getAttribute('width'))).toBeGreaterThanOrEqual(1200 + NW);
    expect(Number(svg.getAttribute('height'))).toBeGreaterThanOrEqual(40 + 450 + NH + BOX_MARGIN);
  });
});

describe('WorkflowGraph boxes', () => {
  it('draws a state with children as a box that holds its child graph, at every depth (A1)', () => {
    const { container } = draw(developerWorkflow());
    const developer = element(container, 'developer');
    expect(developer).toHaveClass('box');
    expect(developer.getAttribute('transform')).toBe('translate(200,40)');
    for (const id of ['init-2', 'write-test', 'write-code', 'end-2', 'init-3', 'lint', 'end-3']) {
      expect(developer.querySelector(`[data-id="${id}"]`)).not.toBeNull();
    }
    const writeCode = element(container, 'write-code');
    expect(writeCode).toHaveClass('box');
    expect(writeCode.querySelector('[data-id="lint"]')).toHaveClass('node');
    expect(writeCode.querySelector('[data-id="lint"]')!.getAttribute('transform')).toBe('translate(80,50)');
    expect(element(container, 'end').parentElement!.closest('[data-id]')).toBeNull();
  });

  it('sizes a box to fit its children with a margin and draws it with the color of its kind', () => {
    const { container } = draw(developerWorkflow());
    const frame = element(container, 'write-code').querySelector(':scope > rect.frame')!;
    expect(Number(frame.getAttribute('width'))).toBe(300 + NW + BOX_MARGIN);
    expect(Number(frame.getAttribute('height'))).toBe(50 + NH + BOX_MARGIN);
    expect(frame.getAttribute('stroke')).toBe('#7aa2ff');
    const developerFrame = element(container, 'developer').querySelector(':scope > rect.frame')!;
    expect(Number(developerFrame.getAttribute('width'))).toBe(300 + 300 + NW + BOX_MARGIN + BOX_MARGIN);
    expect(Number(developerFrame.getAttribute('height'))).toBe(450 + NH + BOX_MARGIN);
  });

  it('draws the header of a box with the toggle ▾, the icon, the name and the model', () => {
    const { container } = draw(developerWorkflow());
    const header = element(container, 'developer').querySelector(':scope > .box-h')!;
    expect(within(header as HTMLElement).getByText('▾')).toHaveClass('toggle');
    expect(header.textContent).toContain('◆ Developer');
    expect(header.textContent).toContain('claude-opus-5-5');
  });
});

describe('WorkflowGraph collapse', () => {
  it('calls update_state with collapsed true on a click on ▾ and draws the box as a node with "▣ 2 states" (A1)', () => {
    const { container } = draw(developerWorkflow());
    const toggle = within(element(container, 'developer').querySelector(':scope > .box-h') as HTMLElement).getByText('▾');
    fireEvent.click(toggle);
    expect(callTool).toHaveBeenCalledWith('update_state', { workspace: 'dev', workflow: 'tdd', state: 'developer', collapsed: true });
    const developer = element(container, 'developer');
    expect(developer).toHaveClass('node');
    expect(developer.querySelector('text.badge')!.textContent).toBe('▣ 2 states');
    expect(container.querySelector('[data-id="write-test"]')).toBeNull();
  });

  it('draws a collapsed state as a normal node with the badge and ▸, and expands it on a click on ▸', () => {
    const { container } = draw(developerWorkflow(true));
    const developer = element(container, 'developer');
    expect(developer).toHaveClass('node');
    expect(developer).not.toHaveClass('box');
    expect(developer.querySelector('rect.body')!.getAttribute('width')).toBe(String(NW));
    expect(developer.querySelector('text.name')!.textContent).toBe('◆ Developer');
    expect(developer.querySelector('text.sub')!.textContent).toBe('claude-opus-5-5');
    expect(developer.querySelector('text.badge')!.textContent).toBe('▣ 2 states');
    expect(container.querySelector('[data-id="write-test"]')).toBeNull();
    fireEvent.click(within(developer as HTMLElement).getByText('▸'));
    expect(callTool).toHaveBeenCalledWith('update_state', { workspace: 'dev', workflow: 'tdd', state: 'developer', collapsed: false });
    expect(element(container, 'developer')).toHaveClass('box');
    expect(container.querySelector('[data-id="write-test"]')).not.toBeNull();
  });
});

describe('WorkflowGraph arrows', () => {
  const level = [
    state('init', 'initial', 20, 100, { transitions: [to('a')] }),
    state('a', 'agent', 100, 100, { transitions: [to('b', 'go')] }),
    state('b', 'box', 400, 100, { transitions: [to('a', 'back', 'exit_code != 0'), to('end', 'ok')] }),
    state('end', 'final', 400, 300, { name: 'End' }),
  ];

  function edge(container: HTMLElement, from: string, idx: number): Element {
    const found = container.querySelector(`.edge[data-from="${from}"][data-idx="${idx}"]`);
    if (!found) throw new Error(`no edge ${from}#${idx}`);
    return found;
  }

  /** The text of the label of an arrow, drawn in the layer of the labels of its level. */
  function label(container: Element, from: string, idx: number): string | null {
    return container.querySelector(`.edge-label[data-from="${from}"][data-idx="${idx}"] text`)?.textContent ?? null;
  }

  it('draws one arrow per transition, labeled with the event and the condition', () => {
    const { container } = draw(level);
    expect(container.querySelectorAll('.edge')).toHaveLength(4);
    expect(label(container, 'a', 0)).toBe('go');
    expect(label(container, 'b', 0)).toBe('back [exit_code != 0]');
    expect(label(container, 'b', 1)).toBe('ok');
    expect(edge(container, 'a', 0).querySelector('path.line')!.getAttribute('marker-end')).toBe('url(#arr)');
  });

  it('curves the two arrows of reverse transitions and keeps a lone arrow straight', () => {
    const { container } = draw(level);
    for (const [from, idx] of [['a', 0], ['b', 0]] as const) {
      const { control, middle } = curve(edge(container, from, idx).querySelector('path.line')!.getAttribute('d')!);
      expect(Math.hypot(control.x - middle.x, control.y - middle.y)).toBeGreaterThan(10);
    }
    const lone = curve(edge(container, 'b', 1).querySelector('path.line')!.getAttribute('d')!);
    expect(Math.hypot(lone.control.x - lone.middle.x, lone.control.y - lone.middle.y)).toBeLessThan(5);
  });

  it('draws the arrow from the Initial step with no label', () => {
    const { container } = draw(level);
    const initial = edge(container, 'init', 0);
    expect(initial.querySelector('path.line')).not.toBeNull();
    expect(initial.querySelector('text')).toBeNull();
    expect(container.querySelector('.edge-label[data-from="init"]')).toBeNull();
  });

  it('draws the arrows of the level inside a box, in the box', () => {
    const { container } = draw(developerWorkflow());
    const writeCode = element(container, 'write-code');
    expect(label(writeCode, 'lint', 0)).toBe('lint.ok');
    expect(writeCode.querySelector('.edge[data-from="init-3"]')).not.toBeNull();
    const developer = element(container, 'developer');
    expect(label(developer, 'write-test', 0)).toBe('test.written');
    expect(label(container, 'developer', 0)).toBe('done');
  });
});

// B48, the remark: Developer collapsed right of Planner, End and Reviewer under Planner, Developer ⇄ Reviewer.
function remarkLevel(): State[] {
  return [
    state('init', 'initial', 30, 57, { transitions: [to('planner')] }),
    state('planner', 'agent', 80, 40, { name: 'Planner', transitions: [to('developer', 'plan.ready')] }),
    state('developer', 'agent', 330, 40, {
      name: 'Developer',
      collapsed: true,
      transitions: [to('reviewer', 'code.done', 'tests pass')],
      children: [
        state('d-init', 'initial', 20, 61, { transitions: [to('write-test')] }),
        state('write-test', 'agent', 70, 44, { name: 'Write test' }),
        state('d-end', 'final', 320, 44, { name: 'End' }),
      ],
    }),
    state('end', 'final', 80, 154, { name: 'End' }),
    state('reviewer', 'human', 80, 268, { name: 'Reviewer', transitions: [to('end', 'approved'), to('developer', 'changes')] }),
  ];
}

describe('WorkflowGraph labels (B48)', () => {
  it('draws every label above the nodes, on a background, so that no node covers it', () => {
    const { container } = draw(remarkLevel());

    const labels = [...container.querySelectorAll('.edge-label')];
    expect(labels.map((label) => label.textContent).sort()).toEqual(
      ['approved', 'changes', 'code.done [tests pass]', 'plan.ready'].sort(),
    );
    for (const label of labels) {
      const background = label.querySelector('rect.bg')!;
      const text = label.querySelector('text')!;
      const [x, y] = ['x', 'y'].map((name) => Number(text.getAttribute(name)));
      const [left, top, width, height] = ['x', 'y', 'width', 'height'].map((name) => Number(background.getAttribute(name)));
      expect(x).toBeGreaterThan(left);
      expect(x).toBeLessThan(left + width);
      expect(y).toBeGreaterThan(top);
      expect(y).toBeLessThanOrEqual(top + height);
      for (const node of container.querySelectorAll('.node')) {
        expect(node.compareDocumentPosition(label) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
      }
    }
  });

  it('selects the transition of a clicked label', () => {
    const onSelect = vi.fn();
    const { container } = render(<WorkflowGraph workspace="dev" workflow={workflow(remarkLevel())} onSelect={onSelect} />);
    fireEvent.click(container.querySelector('.edge-label[data-from="reviewer"][data-idx="1"]')!);
    expect(onSelect).toHaveBeenCalledWith({ type: 'transition', from: 'reviewer', idx: 1 });
  });
});

describe('WorkflowGraph scrolling', () => {
  const scrollIntoView = vi.fn();
  const scrolled = () => scrollIntoView.mock.contexts as Element[];
  const level = [
    state('init', 'initial', 30, 57, { transitions: [to('a')] }),
    state('a', 'agent', 80, 40, { transitions: [to('end', 'done')] }),
    state('end', 'final', 1200, 700, { name: 'End' }),
  ];

  beforeEach(() => {
    scrollIntoView.mockClear();
    Element.prototype.scrollIntoView = scrollIntoView;
  });

  it('scrolls the graph to the selected state', () => {
    const shown = workflow(level);
    const { container, rerender } = render(<WorkflowGraph workspace="dev" workflow={shown} />);
    expect(scrollIntoView).not.toHaveBeenCalled();

    rerender(<WorkflowGraph workspace="dev" workflow={shown} selection={{ type: 'state', id: 'end' }} />);

    expect(scrolled()).toEqual([element(container, 'end')]);
    expect(scrollIntoView).toHaveBeenCalledWith({ block: 'nearest', inline: 'nearest' });
  });

  it('scrolls the graph to a state just added to the workflow, e.g. by the chat', () => {
    const { container, rerender } = render(<WorkflowGraph workspace="dev" workflow={workflow(level)} />);

    rerender(<WorkflowGraph workspace="dev" workflow={workflow([...level, state('added', 'agent', 900, 600)])} />);

    expect(scrolled()).toEqual([element(container, 'added')]);
  });

  it('does not scroll when the workflow is reloaded with the same states', () => {
    const { rerender } = render(<WorkflowGraph workspace="dev" workflow={workflow(level)} />);

    rerender(<WorkflowGraph workspace="dev" workflow={workflow(level)} />);

    expect(scrollIntoView).not.toHaveBeenCalled();
  });
});

describe('WorkflowGraph parallel "for each" states (B20)', () => {
  const tasks = (fields: Partial<State> = {}) =>
    state('tasks', 'subworkflow', 100, 100, {
      name: 'Tasks',
      subworkflow: { workspace: 'dev', workflow: 'dev-review-task' },
      foreach: 'tasks("ready")',
      ...fields,
    });

  it('A1: draws a sub-workflow state with a foreach as a stack of cards with its badge and its sub-workflow', () => {
    const { container } = draw([tasks()], (ref) => ref.workflow);
    const node = element(container, 'tasks');
    expect(node).toHaveClass('node', 'stacked');
    expect(node.querySelectorAll('rect.card')).toHaveLength(2);
    expect(node.querySelector('text.foreach')!.textContent).toBe('∥ for each tasks("ready")');
    expect(node.querySelector('text.sub')!.textContent).toBe('dev-review-task');
  });

  it('A1: shows worktree in the badge of a state with worktree true', () => {
    const { container } = draw([tasks({ worktree: true })]);
    const badge = element(container, 'tasks').querySelector('text.foreach')!;
    expect(badge.textContent).toContain('∥ for each tasks("ready")');
    expect(badge.textContent).toContain('worktree');
  });

  it('draws a box with a foreach as a stack of frames with the same badge', () => {
    const box = state('tasks_box', 'agent', 100, 100, {
      foreach: 'tasks("ready")',
      worktree: true,
      children: [
        state('in', 'initial', 20, 60, { transitions: [to('dev')] }),
        state('dev', 'agent', 80, 50),
      ],
    });
    const { container } = draw([box]);
    const drawn = element(container, 'tasks_box');
    expect(drawn).toHaveClass('box', 'stacked');
    expect(drawn.querySelectorAll(':scope > rect.frame-back')).toHaveLength(2);
    const badge = drawn.querySelector(':scope > text.foreach')!;
    expect(badge.textContent).toContain('∥ for each tasks("ready")');
    expect(badge.textContent).toContain('worktree');
  });

  /** The rectangle of the badge of the top-level state `id`, in the coordinates of the canvas. */
  function badgeBox(container: HTMLElement, id: string) {
    const drawn = element(container, id);
    const [tx, ty] = (drawn.getAttribute('transform')!.match(/-?[\d.]+/g) ?? []).map(Number);
    const badge = drawn.querySelector(':scope > text.foreach')!;
    const x = tx + Number(badge.getAttribute('x'));
    const baseline = ty + Number(badge.getAttribute('y'));
    return { x, y: baseline - 10, width: badge.textContent!.length * CHAR_WIDTH, height: 13 };
  }

  /** The points of the quadratic path `M x0,y0 Q cx,cy x2,y2`, its end included. */
  function pathPoints(d: string, steps = 100) {
    const [x0, y0, cx, cy, x2, y2] = (d.match(/-?[\d.]+/g) ?? []).map(Number);
    return Array.from({ length: steps }, (_, i) => {
      const t = (i + 1) / steps;
      const u = 1 - t;
      return { x: u * u * x0 + 2 * u * t * cx + t * t * x2, y: u * u * y0 + 2 * u * t * cy + t * t * y2 };
    });
  }

  const inBox = (p: { x: number; y: number }, r: { x: number; y: number; width: number; height: number }) =>
    p.x >= r.x && p.x <= r.x + r.width && p.y >= r.y && p.y <= r.y + r.height;

  /** Whether the arrow from `from`, its head included, stays off the badge of `id`. */
  function arrowClearOfBadge(container: HTMLElement, from: string, id: string): boolean {
    const d = container.querySelector(`.edge[data-from="${from}"] path.line`)!.getAttribute('d')!;
    const badge = badgeBox(container, id);
    return pathPoints(d).every((point) => !inBox(point, badge));
  }

  it('A1: draws the badge of a node where the incoming arrow and its head do not cross it', () => {
    // The remark: Planify above Tasks, the "planned" arrow drawn through the badge, its head hidden under it.
    const { container } = draw([
      state('plan', 'agent', 240, 160, { name: 'Planify', transitions: [to('tasks', 'planned')] }),
      tasks({ worktree: true, position: { x: 240, y: 300 } }),
    ]);
    expect(arrowClearOfBadge(container, 'plan', 'tasks')).toBe(true);
  });

  it('A1: draws the badge of a box where the incoming arrow and its head do not cross it', () => {
    const box = state('tasks_box', 'agent', 240, 300, {
      foreach: 'tasks("ready")',
      worktree: true,
      children: [state('in', 'initial', 20, 60, { transitions: [to('dev')] }), state('dev', 'agent', 80, 50)],
    });
    const { container } = draw([state('plan', 'agent', 240, 160, { transitions: [to('tasks_box', 'planned')] }), box]);
    expect(arrowClearOfBadge(container, 'plan', 'tasks_box')).toBe(true);
  });

  it('A1: makes the canvas wide enough for the badge of the rightmost state', () => {
    const { container } = draw([tasks({ worktree: true })]);
    const badge = badgeBox(container, 'tasks');
    expect(Number(container.querySelector('svg')!.getAttribute('width'))).toBeGreaterThanOrEqual(badge.x + badge.width);
  });

  it('A1: shows the whole id of the sub-workflow on the node, its full name in the tooltip', () => {
    // The remark: the node showed "Examples / Develop …" instead of dev-review-task.
    const { container } = draw([tasks()], () => 'Examples / Develop and review a task');
    const node = element(container, 'tasks');
    const sub = node.querySelector('text.sub')!;
    expect(sub.textContent).toBe('dev-review-task');
    expect(fitsInNode(sub)).toBe(true);
    expect(node.querySelector(':scope > title')!.textContent).toContain('Examples / Develop and review a task');
  });

  it('draws a sub-workflow state and a box with no foreach as today: no stack, no badge', () => {
    const box = state('plain_box', 'agent', 400, 100, {
      children: [state('in', 'initial', 20, 60, { transitions: [to('dev')] }), state('dev', 'agent', 80, 50)],
    });
    const { container } = draw([tasks({ foreach: null }), box]);
    for (const id of ['tasks', 'plain_box']) {
      const drawn = element(container, id);
      expect(drawn).not.toHaveClass('stacked');
      expect(drawn.querySelector('rect.card, rect.frame-back, text.foreach')).toBeNull();
    }
  });
});

describe('WorkflowGraph expand a collapsed box (B11, B12)', () => {
  function drawCollapsed() {
    const view = render(<WorkflowGraph workspace="dev" workflow={workflow(developerWorkflow(true))} />);
    const reload = (collapsed: boolean) =>
      view.rerender(<WorkflowGraph workspace="dev" workflow={workflow(developerWorkflow(collapsed))} />);
    return { ...view, reload };
  }

  const toggle = (container: HTMLElement) => within(element(container, 'developer') as HTMLElement).getByText('▸');

  /** A real click on `target`: mouse down, a small shake of the hand, mouse up, then click. */
  function realClick(target: Element, shake = 0) {
    fireEvent.mouseDown(target, { clientX: 300, clientY: 60, button: 0 });
    fireEvent.mouseMove(window, { clientX: 300 + shake, clientY: 60 + shake });
    fireEvent.mouseUp(window, { clientX: 300 + shake, clientY: 60 + shake });
    fireEvent.click(target, { clientX: 300 + shake, clientY: 60 + shake });
  }

  function expectExpanded(container: HTMLElement) {
    expect(element(container, 'developer')).toHaveClass('box');
    expect(container.querySelector('[data-id="write-test"]')).not.toBeNull();
  }

  const savedCollapsed = (collapsed: boolean) =>
    expect(callTool).toHaveBeenCalledWith('update_state', { workspace: 'dev', workflow: 'tdd', state: 'developer', collapsed });

  it('expands a collapsed box on a real click on ▸ and saves collapsed false', () => {
    const { container } = drawCollapsed();
    realClick(toggle(container));
    savedCollapsed(false);
    expectExpanded(container);
  });

  it('keeps the box expanded when the workflow is reloaded with collapsed false', () => {
    const { container, reload } = drawCollapsed();
    realClick(toggle(container));
    reload(false);
    expectExpanded(container);
  });

  it('keeps the box expanded when the workflow is reloaded before the save lands', () => {
    const { container, reload } = drawCollapsed();
    realClick(toggle(container));
    reload(true);
    expectExpanded(container);
    reload(false);
    expectExpanded(container);
  });

  it('follows a later collapse saved by another tool once the expand has landed', () => {
    const { container, reload } = drawCollapsed();
    realClick(toggle(container));
    reload(false);
    reload(true);
    expect(element(container, 'developer')).toHaveClass('node');
  });

  it('draws the box collapsed again when the save fails', async () => {
    vi.mocked(callTool).mockRejectedValue(new Error('refused'));
    const { container } = drawCollapsed();
    realClick(toggle(container));
    await vi.waitFor(() => expect(element(container, 'developer')).toHaveClass('node'));
  });

  it('does not start a drag from a mouse down on ▸, even when the hand shakes, and expands', () => {
    const { container } = drawCollapsed();
    const before = element(container, 'developer').getAttribute('transform');
    const target = toggle(container);
    fireEvent.mouseDown(target, { clientX: 300, clientY: 60, button: 0 });
    fireEvent.mouseMove(window, { clientX: 310, clientY: 70 });
    expect(element(container, 'developer').getAttribute('transform')).toBe(before);
    fireEvent.mouseUp(window, { clientX: 310, clientY: 70 });
    fireEvent.click(target);
    const tools = vi.mocked(callTool).mock.calls.map(([name, args]) => [name, Object.keys(args)]);
    expect(tools).toEqual([['update_state', ['workspace', 'workflow', 'state', 'collapsed']]]);
    expectExpanded(container);
  });

  it('expands a collapsed box on a double click on its node and saves collapsed false', () => {
    const { container, reload } = drawCollapsed();
    const node = element(container, 'developer').querySelector('rect.body')!;
    realClick(node);
    realClick(node);
    fireEvent.doubleClick(node);
    savedCollapsed(false);
    expectExpanded(container);
    reload(true);
    expectExpanded(container);
  });
});
