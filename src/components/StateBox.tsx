// The SVG of one level of a workflow graph: its arrows, its nodes, and its boxes with their own level inside.
import { BOX_HEADER, INITIAL_SIZE, NH, NW, innerCount, isBox, levelEdges, shortName, stateSize, type Edge } from '../graphLayout';
import { KINDS } from '../kinds';
import type { State, WorkflowRef } from '../types';

/** What every level of the graph needs, passed down to the boxes at every depth. */
export interface GraphContext {
  /** The "Workspace / Workflow" text of the reference of a sub-workflow state. */
  workflowLabel: (ref: WorkflowRef) => string;
  /** Called by the ▾ and ▸ toggles of a state with children. */
  onToggle: (state: State, collapsed: boolean) => void;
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

function translate(state: State): string {
  return `translate(${state.position.x},${state.position.y})`;
}

function Arrow({ edge }: { edge: Edge }) {
  return (
    <g className="edge" data-from={edge.from} data-idx={edge.idx}>
      <path
        className="line"
        d={edge.d}
        markerEnd={edge.initial ? 'url(#arrI)' : 'url(#arr)'}
        style={edge.initial ? { stroke: INITIAL_FILL } : undefined}
      />
      <path className="hit" d={edge.d} />
      {!edge.initial && (
        <text x={edge.lx} y={edge.ly + 4} textAnchor="middle">
          {edge.label}
        </text>
      )}
    </g>
  );
}

function InitialStep({ state }: { state: State }) {
  const radius = INITIAL_SIZE / 2;
  return (
    <g className="node initial" data-id={state.id} transform={translate(state)}>
      <circle cx={radius} cy={radius} r={radius} fill={INITIAL_FILL} />
    </g>
  );
}

/** A 150×54 node; a collapsed state with children also shows the badge of its inner states and the ▸ toggle. */
function Node({ state, context }: { state: State; context: GraphContext }) {
  const kind = KINDS[state.kind];
  const collapsed = state.children.length > 0;
  return (
    <g className="node" data-id={state.id} transform={translate(state)}>
      <rect className="body" width={NW} height={NH} rx={10} />
      {state.kind === 'final' && (
        <rect x={4} y={4} width={NW - 8} height={NH - 8} rx={7} fill="none" stroke={FINAL_BORDER} strokeWidth={1.2} />
      )}
      <rect x={0} y={10} width={3} height={NH - 20} rx={1.5} fill={kind.color} />
      <text className="name" x={14} y={23}>
        <tspan fill={kind.color}>{kind.icon}</tspan> {shortName(state.name)}
      </text>
      <text className="sub" x={14} y={41}>
        {subtitle(state, context)}
      </text>
      {collapsed && (
        <>
          <text className="badge" x={NW - 10} y={41} textAnchor="end" fill={kind.color} fontSize={11}>
            ▣ {innerCount(state)} states
          </text>
          <text className="toggle" x={NW - 18} y={21} fill="#9aa2b4" cursor="pointer" onClick={() => context.onToggle(state, false)}>
            ▸
          </text>
        </>
      )}
    </g>
  );
}

/** A state with children, expanded: a frame of the color of its kind, a header, and its child level inside. */
function Box({ state, context }: { state: State; context: GraphContext }) {
  const kind = KINDS[state.kind];
  const { width, height } = stateSize(state);
  return (
    <g className="box" data-id={state.id} transform={translate(state)}>
      <rect className="frame" width={width} height={height} rx={12} fill={`${kind.color}0f`} stroke={kind.color} strokeWidth={1.5} />
      <g className="box-h">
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
      <Level states={state.children} context={context} />
    </g>
  );
}

/** One state of a level, drawn as its kind and its children ask. */
export function StateBox({ state, context }: { state: State; context: GraphContext }) {
  if (state.kind === 'initial') return <InitialStep state={state} />;
  if (isBox(state)) return <Box state={state} context={context} />;
  return <Node state={state} context={context} />;
}

/** A level: the arrows of its transitions under its states. */
export function Level({ states, context }: { states: State[]; context: GraphContext }) {
  return (
    <>
      {levelEdges(states).map((edge) => (
        <Arrow key={`${edge.from}#${edge.idx}`} edge={edge} />
      ))}
      {states.map((state) => (
        <StateBox key={state.id} state={state} context={context} />
      ))}
    </>
  );
}
