// The automatic layout of a workflow with elkjs: each level layered from top to bottom, the Initial step on the
// first layer and the Final steps on the last one, the children of each box laid out first so that the box
// knows its size. Positions are relative to the box of the parent, as in the model.
import ELK, { type ElkExtendedEdge, type ElkNode } from 'elkjs/lib/elk.bundled.js';
import { BOX_HEADER, BOX_MARGIN, levelEdges, stateSize } from './graphLayout';
import type { State } from './types';

const elk = new ELK();

/** The space around the states of the top level. */
const CANVAS_MARGIN = 20;

const LEVEL_OPTIONS = {
  'elk.algorithm': 'layered',
  'elk.direction': 'DOWN',
  'elk.spacing.nodeNode': '40',
  'elk.layered.spacing.nodeNodeBetweenLayers': '50',
  // One graph for the whole level, so that the layer constraints of the Initial and Final steps reach the states
  // that no transition links to the others.
  'elk.separateConnectedComponents': 'false',
  // The two alignments of the nodes balanced, so that a transition that spans several layers, such as Initial →
  // End over states that no transition links, keeps a straight lane of its own beside them.
  'elk.layered.nodePlacement.bk.fixedAlignment': 'BALANCED',
};

/**
 * The options of the edge of a transition: kept straight before the layout-only edges, so that its arrow, drawn
 * from state to state, does not cross the states of the layers between.
 */
const TRANSITION_OPTIONS = { 'elk.layered.priority.straightness': '20' };

/** The layer constraint of a state: the Initial step first, the Final steps last. */
function layerConstraint(state: State): string {
  if (state.kind === 'initial') return 'FIRST';
  if (state.kind === 'final') return 'LAST';
  return 'NONE';
}

/**
 * One edge per transition between two states of the level, directed along the forward transitions: a depth-first
 * walk from the Initial step (then from the states it does not reach) reverses each transition back to a state
 * on the current path, so that a state lies below the states that lead to it.
 */
function forwardEdges(level: State[]): ElkExtendedEdge[] {
  const byId = new Map(level.map((state) => [state.id, state]));
  const done = new Set<string>();
  const onPath = new Set<string>();
  const edges: ElkExtendedEdge[] = [];

  function walk(state: State) {
    onPath.add(state.id);
    state.transitions.forEach((transition, idx) => {
      const target = byId.get(transition.target);
      if (!target) return;
      const back = onPath.has(target.id);
      edges.push({
        id: `${state.id}#${idx}`,
        sources: [back ? target.id : state.id],
        targets: [back ? state.id : target.id],
        layoutOptions: TRANSITION_OPTIONS,
      });
      if (!back && !done.has(target.id)) walk(target);
    });
    onPath.delete(state.id);
    done.add(state.id);
  }

  const initialFirst = [...level].sort((a, b) => Number(b.kind === 'initial') - Number(a.kind === 'initial'));
  for (const state of initialFirst) if (!done.has(state.id)) walk(state);
  return edges;
}

/**
 * Layout-only edges that keep the Initial step on the top row and the Final steps on the bottom row, whatever the
 * transitions: one from the Initial step to each other state that no edge reaches (such as a new Final step), and
 * one from each other state that no edge leaves to each Final step.
 */
function anchorEdges(level: State[], edges: ElkExtendedEdge[]): ElkExtendedEdge[] {
  const initial = level.find((state) => state.kind === 'initial');
  const finals = level.filter((state) => state.kind === 'final');
  const reached = new Set(edges.flatMap((edge) => edge.targets));
  const left = new Set(edges.flatMap((edge) => edge.sources));
  const anchor = (source: State, target: State): ElkExtendedEdge => ({
    id: `anchor#${source.id}#${target.id}`,
    sources: [source.id],
    targets: [target.id],
  });
  const fromInitial = initial
    ? level.filter((state) => state !== initial && !reached.has(state.id)).map((state) => anchor(initial, state))
    : [];
  const toFinals = level
    .filter((state) => state.kind !== 'final' && !left.has(state.id))
    .flatMap((state) => finals.map((final) => anchor(state, final)));
  return [...new Map([...fromInitial, ...toFinals].map((edge) => [edge.id, edge])).values()];
}

/** The states of a level at the positions of their layout, each with its children laid out inside, first. */
async function layoutLevel(level: State[], padding: { top: number; left: number }): Promise<State[]> {
  const states = await Promise.all(
    level.map(async (state) =>
      state.children.length > 0
        ? { ...state, children: await layoutLevel(state.children, { top: BOX_HEADER, left: BOX_MARGIN }) }
        : state,
    ),
  );
  const edges = forwardEdges(states);
  const graph: ElkNode = {
    id: 'level',
    layoutOptions: {
      ...LEVEL_OPTIONS,
      'elk.padding': `[top=${padding.top},left=${padding.left},bottom=0,right=0]`,
    },
    children: states.map((state) => ({
      id: state.id,
      ...stateSize(state),
      layoutOptions: { 'elk.layered.layering.layerConstraint': layerConstraint(state) },
    })),
    edges: [...edges, ...anchorEdges(states, edges)],
  };
  const laidOut = await elk.layout(graph);
  const nodes = new Map((laidOut.children ?? []).map((node) => [node.id, node]));
  const placed = states.map((state) => {
    const node = nodes.get(state.id)!;
    return { ...state, position: { x: Math.round(node.x ?? 0), y: Math.round(node.y ?? 0) } };
  });
  return clearArrows(placed, padding);
}

/**
 * The states of a level moved right and down so that the arrows and labels between them, which may bend past the
 * states, stay inside the padding: inside the frame of their box, under its header.
 */
function clearArrows(level: State[], padding: { top: number; left: number }): State[] {
  const arrows = levelEdges(level).map((edge) => edge.bounds);
  const dx = Math.ceil(Math.max(0, padding.left - Math.min(...arrows.map((r) => r.x))));
  const dy = Math.ceil(Math.max(0, padding.top - Math.min(...arrows.map((r) => r.y))));
  if (!dx && !dy) return level;
  return level.map((state) => ({ ...state, position: { x: state.position.x + dx, y: state.position.y + dy } }));
}

/** The states of the top level, and every state they hold, at the positions of a new layout. */
export function autoLayout(states: State[]): Promise<State[]> {
  return layoutLevel(states, { top: CANVAS_MARGIN, left: CANVAS_MARGIN });
}

/** The position of every state at every depth, as `set_positions` takes them. */
export function statePositions(states: State[]): { state: string; x: number; y: number }[] {
  return states.flatMap((state) => [
    { state: state.id, x: state.position.x, y: state.position.y },
    ...statePositions(state.children),
  ]);
}
