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

describe('DependencyGraph routes (B54)', () => {
  // The remark: TDD-bugfix of Development is referenced by Triage (state "Fix") and by New workflow of Support
  // (state "Sub-workflow"), whose box comes after Ticketing; TDD-bugfix, Triage and New workflow are first in
  // their boxes, so that the three of them lie on one line.
  const shared: DependencyGraphResult = {
    nodes: [
      graph.nodes[1],
      graph.nodes[0],
      graph.nodes[2],
      { id: 'new-workflow', name: 'New workflow', workspace_id: 'support', workspace_name: 'Support' },
    ],
    edges: [
      graph.edges[0],
      {
        from: { workspace: 'support', workflow: 'new-workflow' },
        to: { workspace: 'development', workflow: 'tdd-bugfix' },
        state: 'Sub-workflow',
      },
    ],
  };

  type Rect = { name: string; x: number; y: number; width: number; height: number };

  function rectsOf(container: HTMLElement): Rect[] {
    return Array.from(container.querySelectorAll('.node')).map((node) => {
      const [, x, y] = /translate\(([-\d.]+),\s*([-\d.]+)\)/.exec(node.getAttribute('transform') ?? '') ?? [];
      const body = node.querySelector('rect.body')!;
      return {
        name: node.querySelector('text.name')!.textContent ?? '',
        x: Number(x),
        y: Number(y),
        width: Number(body.getAttribute('width')),
        height: Number(body.getAttribute('height')),
      };
    });
  }

  /** Points along an SVG path of absolute M, L, Q and C commands. */
  function pointsOf(d: string): { x: number; y: number }[] {
    const points: { x: number; y: number }[] = [];
    let current = { x: 0, y: 0 };
    for (const [, command, args] of d.matchAll(/([MLQC])([^MLQC]*)/g)) {
      const n = (args.match(/-?\d+(\.\d+)?/g) ?? []).map(Number);
      const controls = [current];
      for (let i = 0; i < n.length; i += 2) controls.push({ x: n[i], y: n[i + 1] });
      if (command === 'M') {
        current = controls[controls.length - 1];
        continue;
      }
      for (let step = 1; step <= 40; step++) {
        // De Casteljau on the control points of the segment.
        let level = controls;
        const t = step / 40;
        while (level.length > 1) level = level.slice(1).map((p, i) => ({ x: level[i].x + (p.x - level[i].x) * t, y: level[i].y + (p.y - level[i].y) * t }));
        points.push(level[0]);
      }
      current = controls[controls.length - 1];
    }
    return points;
  }

  const strictlyInside = (p: { x: number; y: number }, r: Rect) =>
    p.x > r.x + 1 && p.x < r.x + r.width - 1 && p.y > r.y + 1 && p.y < r.y + r.height - 1;

  it('draws each reference as an arrow that runs through no node other than its two ends', () => {
    const { container } = render(<DependencyGraph graph={shared} open={null} onOpen={() => {}} />);
    const rects = rectsOf(container);
    const edges = Array.from(container.querySelectorAll('.edge'));
    expect(edges.map((edge) => edge.querySelector('text')!.textContent)).toEqual(['Fix', 'Sub-workflow']);
    const ends = [
      ['Triage', 'TDD-bugfix'],
      ['New workflow', 'TDD-bugfix'],
    ];
    edges.forEach((edge, i) => {
      const crossed = rects.filter(
        (rect) =>
          !ends[i].includes(rect.name) &&
          pointsOf(edge.querySelector('path.line')!.getAttribute('d')!).some((p) => strictlyInside(p, rect)),
      );
      expect(crossed.map((rect) => rect.name)).toEqual([]);
    });
  });

  it('prints each label away from the text of every node', () => {
    const { container } = render(<DependencyGraph graph={shared} open={null} onOpen={() => {}} />);
    const rects = rectsOf(container);
    for (const label of Array.from(container.querySelectorAll('.edge text'))) {
      const x = Number(label.getAttribute('x'));
      const y = Number(label.getAttribute('y'));
      // A generous box around the 11 px text, centered on x, on the baseline y.
      const half = ((label.textContent ?? '').length * 6.5) / 2;
      const box = { left: x - half, right: x + half, top: y - 11, bottom: y + 3 };
      const covered = rects.filter((r) => box.left < r.x + r.width && r.x < box.right && box.top < r.y + r.height && r.y < box.bottom);
      expect(covered.map((r) => r.name)).toEqual([]);
    }
  });
});

describe('DependencyGraph labels (B54)', () => {
  it('draws each state name on a label background, over its arrow, styled as the labels of the workflow graph', () => {
    const { container } = render(<DependencyGraph graph={graph} open={null} onOpen={() => {}} />);

    const labels = Array.from(container.querySelectorAll('.edge-label'));
    expect(labels.map((label) => label.textContent)).toEqual(['Fix']);
    const label = labels[0];
    const background = label.querySelector('rect.bg')!;
    const text = label.querySelector('text')!;
    const [x, y] = ['x', 'y'].map((name) => Number(text.getAttribute(name)));
    const [left, top, width, height] = ['x', 'y', 'width', 'height'].map((name) => Number(background.getAttribute(name)));
    // The background holds the whole text, a generous 6.2 px per character of the 11 px font.
    expect(left).toBeLessThanOrEqual(x - (text.textContent!.length * 6.2) / 2);
    expect(left + width).toBeGreaterThanOrEqual(x + (text.textContent!.length * 6.2) / 2);
    expect(y).toBeGreaterThan(top);
    expect(y).toBeLessThanOrEqual(top + height);
    // Drawn after the line of its arrow, so that the line does not run through the text.
    const line = container.querySelector('.edge path.line')!;
    expect(line.compareDocumentPosition(label) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });
});
