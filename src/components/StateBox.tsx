// The SVG of one level of a workflow graph: its arrows, its nodes, and its boxes with their own level inside.
import type { MouseEvent } from 'react';
import { BOX_HEADER, INITIAL_SIZE, NH, NW, fitText, innerCount, isBox, levelEdges, shortName, stateSize, type Edge } from '../graphLayout';
import { KINDS } from '../kinds';
import type { Selection, State, WorkflowRef } from '../types';
import type { DragOffset } from './useGraphDrag';

/** What every level of the graph needs, passed down to the boxes at every depth. */
export interface GraphContext {
  /** The "Workspace / Workflow" text of the reference of a sub-workflow state. */
  workflowLabel: (ref: WorkflowRef) => string;
  /** Called by the ▾ and ▸ toggles of a state with children. */
  onToggle: (state: State, collapsed: boolean) => void;
  /** The selected state or transition, drawn highlighted. */
  selection: Selection;
  /** Called by a click on a node, a box header or an arrow. */
  onSelect: (selection: Selection) => void;
  /** Called by a double click on a sub-workflow node, with its reference. */
  onOpen: (ref: WorkflowRef) => void;
  /** Called by a mouse down on a node or a box header. */
  onDragStart: (state: State, event: MouseEvent) => void;
  /** The live move of the dragged state, if any. */
  offset: DragOffset | null;
}

const FINAL_BORDER = '#6cc28b';
const INITIAL_FILL = '#d7dbe4';

/** The text under the name: the model of an agent or tool, the reference of a sub-workflow, else the kind label. */
function subtitle(state: State, context: GraphContext): string {
  const label = KINDS[state.kind].label;
  if (state.kind === 'agent' || state.kind === 'tool') return state.model ?? label;
  if (state.kind === 'subworkflow') return state.subworkflow ? context.workflowLabel(state.subworkflow) : label;
  return label;
}

/**
 * The "for each" call of a sub-workflow state or of a state with children, whose items each open a child run at the
 * same time; null for any other state, drawn as a single node or box.
 */
function parallelCall(state: State): string | null {
  const runsChildren = state.kind === 'subworkflow' || state.children.length > 0;
  return runsChildren && state.foreach ? state.foreach : null;
}

/** How far each card or frame of a stack is shifted from the one in front of it, and the cards behind the front one. */
const STACK_SHIFT = 5;
const STACK_DEPTH = [2, 1];

/** The y of the baseline of the badge of a stack, over its top border. */
const STACK_BADGE_Y = -7;

/** The cards (of a node) or frames (of a box) drawn behind the front one of a stack, each shifted down and right. */
function StackBehind(props: { className: string; width: number; height: number; rx: number; stroke?: string }) {
  return (
    <>
      {STACK_DEPTH.map((depth) => (
        <rect key={depth} x={depth * STACK_SHIFT} y={depth * STACK_SHIFT} {...props} />
      ))}
    </>
  );
}

/** The badge `∥ for each <call>` over a stack, with `· worktree` when each child run has its own git worktree. */
function ForEachBadge({ state, call, color }: { state: State; call: string; color: string }) {
  return (
    <text className="badge foreach" x={0} y={STACK_BADGE_Y} fill={color} fontSize={10}>
      ∥ for each {call}
      {state.worktree && <tspan className="worktree" fill="#9aa2b4"> · worktree</tspan>}
    </text>
  );
}

function translate(state: State): string {
  return `translate(${state.position.x},${state.position.y})`;
}

/** Whether the state is the selected one. */
function isSelected(state: State, { selection }: GraphContext): boolean {
  return selection?.type === 'state' && selection.id === state.id;
}

/** The class of the element of a state, with `sel` when it is selected. */
function stateClass(base: string, state: State, context: GraphContext): string {
  return isSelected(state, context) ? `${base} sel` : base;
}

/** The mouse handlers that select and drag a state. */
function stateHandlers(state: State, context: GraphContext) {
  return {
    onClick: (event: MouseEvent) => {
      event.stopPropagation();
      context.onSelect({ type: 'state', id: state.id });
    },
    onMouseDown: (event: MouseEvent) => context.onDragStart(state, event),
  };
}

function arrowMarker(edge: Edge, selected: boolean): string {
  if (edge.initial) return 'url(#arrI)';
  return selected ? 'url(#arrS)' : 'url(#arr)';
}

/** Whether the arrow is the one of the selected transition. */
function isSelectedEdge(edge: Edge, { selection }: GraphContext): boolean {
  return selection?.type === 'transition' && selection.from === edge.from && selection.idx === edge.idx;
}

/** The attributes of the line and of the label of an arrow: they select its transition. */
function edgeProps(base: string, edge: Edge, context: GraphContext) {
  return {
    className: isSelectedEdge(edge, context) ? `${base} sel` : base,
    'data-from': edge.from,
    'data-idx': edge.idx,
    onClick: (event: MouseEvent) => {
      event.stopPropagation();
      context.onSelect({ type: 'transition', from: edge.from, idx: edge.idx });
    },
  };
}

/** The line of an arrow, drawn under the states of its level. */
function Arrow({ edge, context }: { edge: Edge; context: GraphContext }) {
  return (
    <g {...edgeProps('edge', edge, context)}>
      <path
        className="line"
        d={edge.d}
        markerEnd={arrowMarker(edge, isSelectedEdge(edge, context))}
        style={edge.initial ? { stroke: INITIAL_FILL } : undefined}
      />
      <path className="hit" d={edge.d} />
    </g>
  );
}

/** The label of an arrow on its background, drawn over the states of its level so that none covers it. */
function Label({ edge, context }: { edge: Edge; context: GraphContext }) {
  return (
    <g {...edgeProps('edge-label', edge, context)}>
      <rect className="bg" x={edge.lx - edge.lw / 2} y={edge.ly - edge.lh / 2} width={edge.lw} height={edge.lh} rx={4} />
      <text x={edge.lx} y={edge.ly + 4} textAnchor="middle">
        {edge.label}
      </text>
    </g>
  );
}

/** The stroke of the circle of a selected Initial step: the one of the other selected nodes. */
const SELECTED_STROKE = { stroke: '#5b7cfa', strokeWidth: 2.5 };

function InitialStep({ state, context }: { state: State; context: GraphContext }) {
  const radius = INITIAL_SIZE / 2;
  return (
    <g
      className={stateClass('node initial', state, context)}
      data-id={state.id}
      transform={translate(state)}
      {...stateHandlers(state, context)}
    >
      <circle cx={radius} cy={radius} r={radius} fill={INITIAL_FILL} {...(isSelected(state, context) ? SELECTED_STROKE : {})} />
    </g>
  );
}

/** The x where the texts of a node start, and the space they keep from its right border. */
const TEXT_LEFT = 14;
const TEXT_RIGHT = 8;

/** The baselines of the name, the subtitle and the badge: a collapsed state needs a third line for its badge. */
const NODE_LINES = { name: 23, sub: 41 };
const COLLAPSED_LINES = { name: 20, sub: 35, badge: 48 };

/**
 * A 150×54 node: the name, then the subtitle cut to fit, with both whole in its tooltip. A collapsed state with
 * children also shows the badge of its inner states on a third line and the ▸ toggle.
 */
function Node({ state, context }: { state: State; context: GraphContext }) {
  const kind = KINDS[state.kind];
  const collapsed = state.children.length > 0;
  const lines = collapsed ? COLLAPSED_LINES : NODE_LINES;
  const sub = subtitle(state, context);
  const call = parallelCall(state);
  return (
    <g
      className={stateClass(call ? 'node stacked' : 'node', state, context)}
      data-id={state.id}
      transform={translate(state)}
      {...stateHandlers(state, context)}
      onDoubleClick={() => state.subworkflow && context.onOpen(state.subworkflow)}
    >
      <title>{call ? `${state.name}\n${sub}\n∥ for each ${call}` : `${state.name}\n${sub}`}</title>
      {call && <StackBehind className="card" width={NW} height={NH} rx={10} />}
      <rect className="body" width={NW} height={NH} rx={10} />
      {state.kind === 'final' && (
        <rect x={4} y={4} width={NW - 8} height={NH - 8} rx={7} fill="none" stroke={FINAL_BORDER} strokeWidth={1.2} />
      )}
      <rect x={0} y={10} width={3} height={NH - 20} rx={1.5} fill={kind.color} />
      <text className="name" x={TEXT_LEFT} y={lines.name}>
        <tspan fill={kind.color}>{kind.icon}</tspan> {shortName(state.name)}
      </text>
      <text className="sub" x={TEXT_LEFT} y={lines.sub}>
        {fitText(sub, NW - TEXT_LEFT - TEXT_RIGHT)}
      </text>
      {collapsed && (
        <>
          <text className="badge" x={TEXT_LEFT} y={COLLAPSED_LINES.badge} fill={kind.color} fontSize={10}>
            ▣ {innerCount(state)} states
          </text>
          <text className="toggle" x={NW - 18} y={21} fill="#9aa2b4" cursor="pointer" onClick={() => context.onToggle(state, false)}>
            ▸
          </text>
        </>
      )}
      {call && <ForEachBadge state={state} call={call} color={kind.color} />}
    </g>
  );
}

/** A state with children, expanded: a frame of the color of its kind, a header, and its child level inside. */
function Box({ state, context }: { state: State; context: GraphContext }) {
  const kind = KINDS[state.kind];
  const { width, height } = stateSize(state);
  const call = parallelCall(state);
  return (
    <g className={stateClass(call ? 'box stacked' : 'box', state, context)} data-id={state.id} transform={translate(state)}>
      {call && (
        <>
          <StackBehind className="frame-back" width={width} height={height} rx={12} stroke={kind.color} />
          <rect className="frame-under" width={width} height={height} rx={12} />
        </>
      )}
      <rect className="frame" width={width} height={height} rx={12} fill={`${kind.color}0f`} stroke={kind.color} strokeWidth={1.5} />
      <g className="box-h" {...stateHandlers(state, context)}>
        <rect className="head" width={width} height={BOX_HEADER} rx={12} fill={`${kind.color}22`} />
        <text className="toggle" x={10} y={22} fill="#9aa2b4" cursor="pointer" onClick={() => context.onToggle(state, true)}>
          ▾
        </text>
        <text className="name" x={26} y={22} fill="#eef1f7" fontSize={13} fontWeight={600}>
          <tspan fill={kind.color}>{kind.icon}</tspan> {shortName(state.name)}
          <tspan className="sub" dx={8} fill="#7d8597" fontSize={11} fontWeight={400}>
            {subtitle(state, context)}
          </tspan>
        </text>
      </g>
      {call && <ForEachBadge state={state} call={call} color={kind.color} />}
      <Level states={state.children} context={context} />
    </g>
  );
}

/** One state of a level, drawn as its kind and its children ask. */
export function StateBox({ state, context }: { state: State; context: GraphContext }) {
  if (state.kind === 'initial') return <InitialStep state={state} context={context} />;
  if (isBox(state)) return <Box state={state} context={context} />;
  return <Node state={state} context={context} />;
}

/** The states of a level, with the dragged one drawn at its live place. */
function withOffset(states: State[], offset: DragOffset | null): State[] {
  if (!offset) return states;
  return states.map((state) =>
    state.id === offset.id
      ? { ...state, position: { x: state.position.x + offset.dx, y: state.position.y + offset.dy } }
      : state,
  );
}

/** A level: the lines of its arrows under its states, and their labels over them. */
export function Level({ states, context }: { states: State[]; context: GraphContext }) {
  const shown = withOffset(states, context.offset);
  const edges = levelEdges(shown);
  return (
    <>
      {edges.map((edge) => (
        <Arrow key={`${edge.from}#${edge.idx}`} edge={edge} context={context} />
      ))}
      {shown.map((state) => (
        <StateBox key={state.id} state={state} context={context} />
      ))}
      {edges
        .filter((edge) => !edge.initial)
        .map((edge) => (
          <Label key={`${edge.from}#${edge.idx}`} edge={edge} context={context} />
        ))}
    </>
  );
}
