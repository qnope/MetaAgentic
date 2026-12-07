// The SVG graph of a workflow: the top level, and the boxes of the states with children at every depth.
import { useRef, useState } from 'react';
import { BOX_HEADER, stateRect, type Size } from '../graphLayout';
import { parentOf } from '../tree';
import { callTool } from '../api';
import type { Selection, State, Workflow, WorkflowRef } from '../types';
import { Level, type GraphContext } from './StateBox';
import { useGraphDrag, type DragOffset, type Drop } from './useGraphDrag';
import { useWorkflowError } from './useWorkflowError';

export interface WorkflowGraphProps {
  /** The id of the workspace of the workflow. */
  workspace: string;
  workflow: Workflow;
  /** The "Workspace / Workflow" text of a reference; the ids by default. */
  workflowLabel?: (ref: WorkflowRef) => string;
  /** The selected state or transition, drawn highlighted. */
  selection?: Selection;
  /** Called with the clicked state or transition, or null for a click on the empty canvas. */
  onSelect?: (selection: Selection) => void;
  /** Called with the reference of a double-clicked sub-workflow node. */
  onOpen?: (ref: WorkflowRef) => void;
  /** The ids of the collapsed states drawn expanded, unless toggled in the graph: e.g. the boxes that hold the selection. */
  expanded?: string[];
}

/** The collapsed flags toggled in the graph, kept until the workflow is reloaded. */
interface Toggled {
  workflow: Workflow;
  collapsed: Record<string, boolean>;
}

const idsLabel = (ref: WorkflowRef) => `${ref.workspace} / ${ref.workflow}`;

/** The offset of a dropped state, kept until the workflow is reloaded or the tool fails. */
interface Placed {
  workflow: Workflow;
  offset: DragOffset;
}

const errorText = (error: unknown) => (error instanceof Error ? error.message : String(error));

const ignore = () => {};

/** The states with the toggled collapsed flags, then the expanded ids, applied at every depth. */
function withToggled(states: State[], collapsed: Record<string, boolean>, expanded: Set<string>): State[] {
  return states.map((state) => ({
    ...state,
    collapsed: collapsed[state.id] ?? (expanded.has(state.id) ? false : state.collapsed),
    children: withToggled(state.children, collapsed, expanded),
  }));
}

/** The space left right of and under the farthest states, in px. */
const CANVAS_MARGIN = 40;

/** The size of the canvas that holds every state of the top level, with their boxes. */
function canvasSize(states: State[]): Size {
  const rects = states.map(stateRect);
  return {
    width: Math.max(0, ...rects.map((rect) => rect.x + rect.width)) + CANVAS_MARGIN,
    height: Math.max(0, ...rects.map((rect) => rect.y + rect.height)) + CANVAS_MARGIN,
  };
}

const MARKERS: [id: string, color: string][] = [
  ['arr', '#4a5266'],
  ['arrS', '#5b7cfa'],
  ['arrI', '#d7dbe4'],
];

export function WorkflowGraph({
  workspace,
  workflow,
  workflowLabel = idsLabel,
  selection = null,
  onSelect = ignore,
  onOpen = ignore,
  expanded = [],
}: WorkflowGraphProps) {
  const [toggled, setToggled] = useState<Toggled>({ workflow, collapsed: {} });
  const collapsed = toggled.workflow === workflow ? toggled.collapsed : {};
  const states = withToggled(workflow.states, collapsed, new Set(expanded));
  const [placed, setPlaced] = useState<Placed | null>(null);
  const [banner, setBanner] = useWorkflowError(workflow);
  const svgRef = useRef<SVGSVGElement>(null);

  /** Saves a released drag: a new position in the level, or a new parent; puts the state back on a tool error. */
  const onDrop = ({ state, dx, dy, parent }: Drop) => {
    // The highest place in its level: under the header of the box that holds it, or the top of the canvas.
    const top = parentOf(workflow.states, state.id) ? BOX_HEADER : 0;
    const position = { x: Math.max(0, state.position.x + dx), y: Math.max(top, state.position.y + dy) };
    const offset = { id: state.id, dx: position.x - state.position.x, dy: position.y - state.position.y };
    setBanner('');
    setPlaced({ workflow, offset });
    const target = { workspace, workflow: workflow.id, state: state.id };
    const saved =
      parent === undefined
        ? callTool('update_state', { ...target, position })
        : callTool('move_state', { ...target, parent });
    saved.catch((error: unknown) => {
      setPlaced((current) => (current?.offset === offset ? null : current));
      setBanner(errorText(error));
    });
  };

  const drag = useGraphDrag(states, svgRef, onDrop);
  const select = (selected: Selection) => {
    if (!drag.wasDragged()) onSelect(selected);
  };

  const setCollapsed = (id: string, value: boolean | undefined) =>
    setToggled((current) => {
      const flags = { ...(current.workflow === workflow ? current.collapsed : {}) };
      if (value === undefined) delete flags[id];
      else flags[id] = value;
      return { workflow, collapsed: flags };
    });

  const canvas = canvasSize(states);
  const context: GraphContext = {
    workflowLabel,
    onToggle: (state, value) => {
      setCollapsed(state.id, value);
      callTool('update_state', { workspace, workflow: workflow.id, state: state.id, collapsed: value }).catch(() =>
        setCollapsed(state.id, undefined),
      );
    },
    selection,
    onSelect: select,
    onOpen,
    onDragStart: drag.start,
    offset: drag.offset ?? (placed?.workflow === workflow ? placed.offset : null),
  };

  return (
    <>
      {banner && (
        <div className="banner" role="alert">
          {banner}
        </div>
      )}
      <svg
        className="workflow-graph"
        ref={svgRef}
        width={canvas.width}
        height={canvas.height}
        onMouseDown={drag.press}
        onClick={() => select(null)}
      >
      <defs>
        {MARKERS.map(([id, color]) => (
          <marker key={id} id={id} viewBox="0 0 10 10" refX={9} refY={5} markerWidth={7} markerHeight={7} orient="auto">
            <path d="M0,0L10,5L0,10z" fill={color} />
          </marker>
        ))}
      </defs>
      <Level states={states} context={context} />
      </svg>
    </>
  );
}
