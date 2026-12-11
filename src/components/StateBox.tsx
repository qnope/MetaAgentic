// The SVG of one level of a workflow graph: its arrows, its nodes, and its boxes with their own level inside.
import type { MouseEvent } from 'react';
import {
  BOX_HEADER,
  INITIAL_SIZE,
  NH,
  NW,
  STACK_DEPTH,
  STACK_SHIFT,
  fitText,
  foreachBadge,
  innerCount,
  isBox,
  levelEdges,
  shortName,
  stateSize,
  type Badge,
  type Edge,
} from '../graphLayout';
import { KINDS } from '../kinds';
import type { Input, Output, Selection, State, WorkflowRef } from '../types';
import { ArrowHandle, ArrowHead } from './ArrowHandle';
import type { ArrowGrip } from './useArrowDrag';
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
  /** The id of the state under the mouse, if any. */
  hovered: string | null;
  /** Called with the state the mouse enters, the innermost one. */
  onHover: (id: string) => void;
  /** Called by a mouse down on the head of an arrow or on the handle of a state. */
  onGripStart: (grip: ArrowGrip, event: MouseEvent) => void;
  /** The head or the handle being dragged, if any. */
  grip: ArrowGrip | null;
}

const FINAL_BORDER = '#6cc28b';
const INITIAL_FILL = '#d7dbe4';

/** The text under the name: the model of an agent, the reference of a sub-workflow, else the kind label ("Box"...). */
function subtitle(state: State, context: GraphContext): string {
  const label = KINDS[state.kind].label;
  if (state.kind === 'agent') return state.model ?? label;
  if (state.kind === 'subworkflow') return state.subworkflow ? context.workflowLabel(state.subworkflow) : label;
  return label;
}

/**
 * The text under the name of a node: the id of the sub-workflow of a stack, short enough to be read whole, else its
 * subtitle.
 */
function nodeSubtitle(state: State, badge: Badge | null, context: GraphContext): string {
  return badge && state.subworkflow ? state.subworkflow.workflow : subtitle(state, context);
}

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

/** The space between the two lines of the badge of a stack. */
const BADGE_LINE = 13;

/**
 * The badge `∥ for each <call>` right of a stack, with `· worktree` when each child run has its own git worktree, and
 * `max <n>` on a second line under it when at most n child runs are open at the same time.
 */
function ForEachBadge({ badge, color, maxParallel }: { badge: Badge; color: string; maxParallel?: number | null }) {
  return (
    <text className="badge foreach" x={badge.x} y={badge.baseline} fill={color} fontSize={10}>
      ∥ for each {badge.call}
      {badge.worktree && <tspan className="worktree" fill="#9aa2b4"> · worktree</tspan>}
      {maxParallel != null && (
        <tspan className="max" x={badge.x} dy={BADGE_LINE}>
          max {maxParallel}
        </tspan>
      )}
    </text>
  );
}

/** The text of the badge of a stack in the tooltip of its node. */
function badgeTitle(badge: Badge, state: State): string {
  const max = state.max_parallel != null ? ` · max ${state.max_parallel}` : '';
  return `∥ for each ${badge.call}${max}`;
}

/** A chip of an input or of an output: its text, its classes and its tooltip. */
interface Chip {
  text: string;
  className: string;
  title: string;
}

function inputChip(input: Input): Chip {
  const from = `input ${input.name} from ${input.from}`;
  return input.cond
    ? { text: `${input.name}?`, className: 'chip input cond', title: `${from}\nwaits for ${input.cond}` }
    : { text: input.name, className: 'chip input', title: from };
}

function outputChip(output: Output): Chip {
  const what = output.kind === 'value' ? (output.type ?? 'value') : `${output.kind} ${output.path ?? ''}`;
  return { text: output.name, className: 'chip output', title: `output ${output.name}: ${what}` };
}

/** The chips of the inputs of a state, then of its outputs. */
function stateChips(state: State): Chip[] {
  return [...(state.inputs ?? []).map(inputChip), ...(state.outputs ?? []).map(outputChip)];
}

/** The height of a chip, the space between two chips, the padding around its text and a generous 9 px char width. */
const CHIP_HEIGHT = 12;
const CHIP_GAP = 4;
const CHIP_PADDING = 4;
const CHIP_CHAR_WIDTH = 5.4;

function chipWidth(text: string): number {
  return text.length * CHIP_CHAR_WIDTH + 2 * CHIP_PADDING;
}

/**
 * The chips that fit in `width` px, in order, then a chip `+<n>` whose tooltip lists the n chips left out, so that no
 * chip goes past the border of the state; none when not even this chip fits.
 */
function fitChips(chips: Chip[], width: number): Chip[] {
  const total = chips.reduce((sum, chip) => sum + chipWidth(chip.text) + CHIP_GAP, 0);
  if (total - CHIP_GAP <= width) return chips;
  const shown: Chip[] = [];
  let used = 0;
  for (const [index, chip] of chips.entries()) {
    const more = `+${chips.length - index - 1}`;
    if (used + chipWidth(chip.text) + CHIP_GAP + chipWidth(more) > width) break;
    shown.push(chip);
    used += chipWidth(chip.text) + CHIP_GAP;
  }
  const rest = chips.slice(shown.length);
  if (shown.length === 0 && chipWidth(`+${rest.length}`) > width) return [];
  return [...shown, { text: `+${rest.length}`, className: 'chip more', title: rest.map((chip) => chip.title).join('\n') }];
}

/** A row of chips from (x, y), at most `width` px wide, each with its tooltip. */
function Chips({ chips, x, y, width }: { chips: Chip[]; x: number; y: number; width: number }) {
  let left = x;
  return (
    <>
      {fitChips(chips, width).map((chip, index) => {
        const chipX = left;
        left += chipWidth(chip.text) + CHIP_GAP;
        return (
          <g key={index} className={chip.className} transform={`translate(${chipX},${y})`}>
            <title>{chip.title}</title>
            <rect width={chipWidth(chip.text)} height={CHIP_HEIGHT} rx={3} />
            <text x={CHIP_PADDING} y={CHIP_HEIGHT - 3}>
              {chip.text}
            </text>
          </g>
        );
      })}
    </>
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

/** Whether the state shows the handle that draws a new transition: hovered or selected, not an Initial nor a Final step. */
function hasHandle(state: State, context: GraphContext): boolean {
  if (state.kind === 'initial' || state.kind === 'final') return false;
  return context.hovered === state.id || isSelected(state, context);
}

function Handle({ state, context }: { state: State; context: GraphContext }) {
  return hasHandle(state, context) ? <ArrowHandle state={state} onStart={context.onGripStart} /> : null;
}

/** The handler that makes the state the hovered one: the innermost state under the mouse. */
function hoverHandler(state: State, context: GraphContext) {
  return (event: MouseEvent) => {
    event.stopPropagation();
    context.onHover(state.id);
  };
}

/**
 * The toggle of a state with children: ▾ on a box collapses it (`collapses`), ▸ on a collapsed node expands it. A mouse
 * down on it starts no drag, so that a click on it always toggles.
 */
function Toggle({ state, collapses, x, context }: { state: State; collapses: boolean; x: number; context: GraphContext }) {
  return (
    <text
      className="toggle"
      x={x}
      y={collapses ? 22 : 21}
      fill="#9aa2b4"
      cursor="pointer"
      onMouseDown={(event) => event.stopPropagation()}
      onClick={() => context.onToggle(state, collapses)}
    >
      {collapses ? '▾' : '▸'}
    </text>
  );
}

/** A double click on a node: expands a collapsed state with children, else opens the workflow of a sub-workflow. */
function openNode(state: State, context: GraphContext) {
  if (state.children.length > 0) context.onToggle(state, false);
  else if (state.subworkflow) context.onOpen(state.subworkflow);
}

/** The mouse handlers that hover, select and drag a state. */
function stateHandlers(state: State, context: GraphContext) {
  return {
    onMouseOver: hoverHandler(state, context),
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

/** Whether the head of the arrow is being dragged: the arrow is drawn by the live arrow instead. */
function isDraggedEdge(edge: Edge, { grip }: GraphContext): boolean {
  return grip?.from === edge.from && grip.idx === edge.idx;
}

/** "1 state" or "<n> states": the inner states of a collapsed box. */
function innerLabel(state: State): string {
  const count = innerCount(state);
  return `${count} ${count === 1 ? 'state' : 'states'}`;
}

/** The line of an arrow, drawn under the states of its level. */
function Arrow({ edge, context }: { edge: Edge; context: GraphContext }) {
  if (isDraggedEdge(edge, context)) return null;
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

/**
 * The baselines of the name, the subtitle and the badge: a collapsed state needs a third line for its badge, and a state
 * with inputs or outputs for its chips.
 */
const NODE_LINES = { name: 23, sub: 41 };
const CHIP_LINES = { name: 18, sub: 32 };
const COLLAPSED_LINES = { name: 20, sub: 35, badge: 48 };
/** The top of the row of chips, and the x where it starts right of the badge of a collapsed state. */
const CHIP_TOP = 37;
const COLLAPSED_CHIP_LEFT = 84;

/**
 * A 150×54 node: the name, then the subtitle cut to fit, with both whole in its tooltip. A collapsed state with
 * children also shows the badge of its inner states on a third line and the ▸ toggle. The chips of its inputs and
 * outputs go on the last line, right of this badge if any.
 */
function Node({ state, context }: { state: State; context: GraphContext }) {
  const kind = KINDS[state.kind];
  const collapsed = state.children.length > 0;
  const chips = stateChips(state);
  const chipLeft = collapsed ? COLLAPSED_CHIP_LEFT : TEXT_LEFT;
  const lines = collapsed ? COLLAPSED_LINES : chips.length > 0 ? CHIP_LINES : NODE_LINES;
  const badge = foreachBadge(state);
  const full = subtitle(state, context);
  const sub = nodeSubtitle(state, badge, context);
  return (
    <g
      className={stateClass(badge ? 'node stacked' : 'node', state, context)}
      data-id={state.id}
      transform={translate(state)}
      {...stateHandlers(state, context)}
      onDoubleClick={() => openNode(state, context)}
    >
      <title>{badge ? `${state.name}\n${full}\n${badgeTitle(badge, state)}` : `${state.name}\n${full}`}</title>
      {badge && <StackBehind className="card" width={NW} height={NH} rx={10} />}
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
            ▣ {innerLabel(state)}
          </text>
          <Toggle state={state} collapses={false} x={NW - 18} context={context} />
        </>
      )}
      {chips.length > 0 && <Chips chips={chips} x={chipLeft} y={CHIP_TOP} width={NW - chipLeft - TEXT_RIGHT} />}
      {badge && <ForEachBadge badge={badge} color={kind.color} maxParallel={state.max_parallel} />}
      <Handle state={state} context={context} />
    </g>
  );
}

/** Generous widths of a character of the 13 px name and of the 11 px subtitle of a box header, and where they start. */
const HEADER_CHAR_WIDTH = 8.2;
const HEADER_SUB_CHAR_WIDTH = 6.4;
const HEADER_TEXT_LEFT = 26;
const HEADER_SUB_GAP = 8;

/** The x where the chips of a box header start: after its icon, its name and its subtitle. */
function headerChipLeft(name: string, sub: string): number {
  const text = (name.length + 2) * HEADER_CHAR_WIDTH + HEADER_SUB_GAP + sub.length * HEADER_SUB_CHAR_WIDTH;
  return HEADER_TEXT_LEFT + text + 2 * CHIP_GAP;
}

/**
 * A state with children, expanded: a frame of the color of its kind, a header with the chips of its inputs and outputs
 * after its name, and its child level inside.
 */
function Box({ state, context }: { state: State; context: GraphContext }) {
  const kind = KINDS[state.kind];
  const { width, height } = stateSize(state);
  const badge = foreachBadge(state);
  const chips = stateChips(state);
  const sub = subtitle(state, context);
  const chipLeft = headerChipLeft(shortName(state.name), sub);
  return (
    <g
      className={stateClass(badge ? 'box stacked' : 'box', state, context)}
      data-id={state.id}
      transform={translate(state)}
      onMouseOver={hoverHandler(state, context)}
    >
      {badge && (
        <>
          <StackBehind className="frame-back" width={width} height={height} rx={12} stroke={kind.color} />
          <rect className="frame-under" width={width} height={height} rx={12} />
        </>
      )}
      <rect className="frame" width={width} height={height} rx={12} fill={`${kind.color}0f`} stroke={kind.color} strokeWidth={1.5} />
      <g className="box-h" {...stateHandlers(state, context)}>
        <rect className="head" width={width} height={BOX_HEADER} rx={12} fill={`${kind.color}22`} />
        <Toggle state={state} collapses x={10} context={context} />
        <text className="name" x={HEADER_TEXT_LEFT} y={22} fill="#eef1f7" fontSize={13} fontWeight={600}>
          <tspan fill={kind.color}>{kind.icon}</tspan> {shortName(state.name)}
          <tspan className="sub" dx={HEADER_SUB_GAP} fill="#7d8597" fontSize={11} fontWeight={400}>
            {sub}
          </tspan>
        </text>
        {chips.length > 0 && (
          <Chips chips={chips} x={chipLeft} y={(BOX_HEADER - CHIP_HEIGHT) / 2} width={width - chipLeft - 10} />
        )}
      </g>
      {badge && <ForEachBadge badge={badge} color={kind.color} maxParallel={state.max_parallel} />}
      <Level states={state.children} context={context} />
      <Handle state={state} context={context} />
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
      {edges.map((edge) => (
        <ArrowHead key={`${edge.from}#${edge.idx}`} edge={edge} onStart={context.onGripStart} />
      ))}
    </>
  );
}
