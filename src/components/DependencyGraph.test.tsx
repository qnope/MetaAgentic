import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import DependencyGraph, { type DependencyGraphResult } from './DependencyGraph';

// Development (TDD-development, TDD-bugfix) and Ticketing (Triage, whose state "Fix" references TDD-bugfix).
const graph: DependencyGraphResult = {
  nodes: [
    { id: 'tdd-development', name: 'TDD-development', workspace_id: 'development', workspace_name: 'Development' },
    { id: 'tdd-bugfix', name: 'TDD-bugfix', workspace_id: 'development', workspace_name: 'Development' },
    { id: 'triage', name: 'Triage', workspace_id: 'ticketing', workspace_name: 'Ticketing' },
  ],
  edges: [
    {
      from: { workspace: 'ticketing', workflow: 'triage' },
      to: { workspace: 'development', workflow: 'tdd-bugfix' },
      state: 'Fix',
    },
  ],
};

function nodeOf(container: HTMLElement, name: string): Element {
  const node = Array.from(container.querySelectorAll('.node')).find(
    (n) => n.querySelector('text.name')?.textContent === name,
  );
  if (!node) throw new Error(`no node ${name}`);
  return node;
}

/** The center of the rect of a node, in the coordinates of the canvas. */
function centerOf(node: Element): { x: number; y: number } {
  const [, x, y] = /translate\(([-\d.]+),\s*([-\d.]+)\)/.exec(node.getAttribute('transform') ?? '') ?? [];
  const rect = node.querySelector('rect.body')!;
  return {
    x: Number(x) + Number(rect.getAttribute('width')) / 2,
    y: Number(y) + Number(rect.getAttribute('height')) / 2,
  };
}

/** The first and last points of the path of an edge. */
function endsOf(edge: Element): { x: number; y: number }[] {
  const numbers = (edge.querySelector('path.line')!.getAttribute('d') ?? '').match(/-?\d+(\.\d+)?/g)!.map(Number);
  return [
    { x: numbers[0], y: numbers[1] },
    { x: numbers[numbers.length - 2], y: numbers[numbers.length - 1] },
  ];
}

function distance(a: { x: number; y: number }, b: { x: number; y: number }): number {
  return Math.hypot(a.x - b.x, a.y - b.y);
}

describe('DependencyGraph', () => {
  it('draws one box per workspace holding the nodes of its workflows', () => {
    const { container } = render(<DependencyGraph graph={graph} open={null} onOpen={() => {}} />);

    const boxes = Array.from(container.querySelectorAll('.ws-box'));
    expect(boxes).toHaveLength(2);
    const names = (box: Element) => Array.from(box.querySelectorAll('.node text.name')).map((t) => t.textContent);
    const development = boxes.find((b) => b.querySelector('.ws-title')?.textContent === 'Development')!;
    const ticketing = boxes.find((b) => b.querySelector('.ws-title')?.textContent === 'Ticketing')!;
    expect(names(development)).toEqual(['TDD-development', 'TDD-bugfix']);
    expect(names(ticketing)).toEqual(['Triage']);
  });

  it('draws one arrow from Triage to TDD-bugfix labeled with the state name "Fix"', () => {
    const { container } = render(<DependencyGraph graph={graph} open={null} onOpen={() => {}} />);

    const edges = container.querySelectorAll('.edge');
    expect(edges).toHaveLength(1);
    const edge = edges[0];
    expect(edge.querySelector('text')).toHaveTextContent('Fix');
    expect(edge.querySelector('path.line')).toHaveAttribute('marker-end');

    const triage = centerOf(nodeOf(container, 'Triage'));
    const bugfix = centerOf(nodeOf(container, 'TDD-bugfix'));
    const development = centerOf(nodeOf(container, 'TDD-development'));
    const [start, end] = endsOf(edge);
    // The arrow starts at Triage and ends at TDD-bugfix, not at the other node.
    expect(distance(start, triage)).toBeLessThan(distance(start, bugfix));
    expect(distance(end, bugfix)).toBeLessThan(distance(end, triage));
    expect(distance(end, bugfix)).toBeLessThan(distance(end, development));
  });

  it('highlights the node of the open workflow only', () => {
    const { container } = render(
      <DependencyGraph graph={graph} open={{ workspace: 'development', workflow: 'tdd-bugfix' }} onOpen={() => {}} />,
    );

    expect(nodeOf(container, 'TDD-bugfix')).toHaveClass('sel');
    expect(nodeOf(container, 'TDD-development')).not.toHaveClass('sel');
    expect(nodeOf(container, 'Triage')).not.toHaveClass('sel');
  });

  it('calls onOpen with the workspace id and workflow id of a clicked node', async () => {
    const onOpen = vi.fn();
    render(<DependencyGraph graph={graph} open={null} onOpen={onOpen} />);

    await userEvent.click(screen.getByText('TDD-bugfix'));

    expect(onOpen).toHaveBeenCalledWith('development', 'tdd-bugfix');
  });
});
