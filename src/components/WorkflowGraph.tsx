// The SVG graph of a workflow: the top level, and the boxes of the states with children at every depth.
import { useEffect, useRef, useState, type RefObject } from 'react';
import { BOX_HEADER, rightOf, stateRect, type Size } from '../graphLayout';
import { findState, parentOf } from '../tree';
import { callTool } from '../api';
import type { Selection, State, Workflow, WorkflowRef } from '../types';
import { Level, type GraphContext } from './StateBox';
import { LiveArrowLine } from './ArrowHandle';
import { freeEvent, useArrowDrag, type ArrowDrop } from './useArrowDrag';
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

/**
 * The collapsed flags toggled in the graph, by state id, for the workflow `workflow` (an id). A flag is kept across
 * the reloads until a reload shows it saved, so that a reload that comes before the save lands does not undo it.
 */
interface Toggled {
  workflow: string;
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

/** The flags of `toggled` that `states` do not show yet: the ones whose save has not landed. */
function pendingFlags(toggled: Record<string, boolean>, states: State[]): Record<string, boolean> {
  const pending = Object.entries(toggled).filter(([id, collapsed]) => {
    const state = findState(states, id);
    return state !== null && state.collapsed !== collapsed;
  });
  return Object.fromEntries(pending);
}

/** The space left right of and under the farthest states, in px. */
const CANVAS_MARGIN = 40;

/** The size of the canvas that holds every state of the top level, with their boxes and the badges of their stacks. */
function canvasSize(states: State[]): Size {
  const rects = states.map(stateRect);
  return {
    width: Math.max(0, ...states.map(rightOf)) + CANVAS_MARGIN,
    height: Math.max(0, ...rects.map((rect) => rect.y + rect.height)) + CANVAS_MARGIN,
  };
}

/** The ids of the states at every depth. */
function allIds(states: State[]): string[] {
  return states.flatMap((state) => [state.id, ...allIds(state.children)]);
}

/** Scrolls the graph, as little as needed, to show the drawn element of the state `id`; false when it is not drawn. */
function scrollTo(svgRef: RefObject<SVGSVGElement | null>, id: string): boolean {
  const element = [...(svgRef.current?.querySelectorAll('[data-id]') ?? [])].find(
    (candidate) => candidate.getAttribute('data-id') === id,
  );
  element?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  return element !== undefined;
}

/**
 * Keeps in view the selected state, once per selection, and the last state added to the workflow (e.g. by the
 * chat), so that a state placed out of the visible part of the graph is not missed.
 */
function useScrollToStates(svgRef: RefObject<SVGSVGElement | null>, workflow: Workflow, selection: Selection) {
  const selectedId = selection?.type === 'state' ? selection.id : null;
  const shownSelection = useRef<string | null>(null);
  const known = useRef<{ workflow: string; ids: Set<string> } | null>(null);

  useEffect(() => {
    const ids = allIds(workflow.states);
    const before = known.current;
    known.current = { workflow: workflow.id, ids: new Set(ids) };
    if (before?.workflow !== workflow.id) return;
    const added = ids.filter((id) => !before.ids.has(id));
    added.reverse().some((id) => scrollTo(svgRef, id));
  }, [svgRef, workflow]);

  useEffect(() => {
    if (selectedId === shownSelection.current) return;
    if (!selectedId) shownSelection.current = null;
    // A state just added is drawn once the workflow is reloaded: it is shown then.
    else if (scrollTo(svgRef, selectedId)) shownSelection.current = selectedId;
  }, [svgRef, workflow, selectedId]);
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
  const [toggled, setToggled] = useState<Toggled>({ workflow: workflow.id, collapsed: {} });
  const collapsed = toggled.workflow === workflow.id ? toggled.collapsed : {};
  const states = withToggled(workflow.states, collapsed, new Set(expanded));
  const [placed, setPlaced] = useState<Placed | null>(null);
  const [banner, setBanner] = useWorkflowError(workflow);
  const svgRef = useRef<SVGSVGElement>(null);
  useScrollToStates(svgRef, workflow, selection);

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

  /** Saves a released head (a new target) or handle (a new transition), then selects the transition. */
  const onArrowDrop = ({ grip, target }: ArrowDrop) => {
    const source = findState(states, grip.from);
    if (!source) return;
    if (grip.idx !== undefined && source.transitions[grip.idx]?.target === target.id) return;
    const where = { workspace, workflow: workflow.id, state: source.id };
    const idx = grip.idx ?? source.transitions.length;
    const saved =
      grip.idx === undefined
        ? callTool('add_transition', { ...where, event: freeEvent(source), target: target.id })
        : callTool('update_transition', { ...where, index: grip.idx, target: target.id });
    setBanner('');
    saved.then(
      () => onSelect({ type: 'transition', from: source.id, idx }),
      (error: unknown) => setBanner(errorText(error)),
    );
  };

  const drag = useGraphDrag(states, svgRef, onDrop);
  const arrow = useArrowDrag(states, svgRef, onArrowDrop);
  const [hovered, setHovered] = useState<string | null>(null);
  const select = (selected: Selection) => {
    // Both are read, so that each forgets its drag.
    const dragged = [drag.wasDragged(), arrow.wasDragged()];
    if (!dragged.includes(true)) onSelect(selected);
  };
  const press = () => {
    drag.press();
    arrow.press();
  };

  // A reload that shows a toggled flag saved drops it: a later change of the file (e.g. by the chat) is then drawn.
  useEffect(() => {
    setToggled((current) => {
      if (current.workflow !== workflow.id) return { workflow: workflow.id, collapsed: {} };
      const pending = pendingFlags(current.collapsed, workflow.states);
      const unchanged = Object.keys(pending).length === Object.keys(current.collapsed).length;
      return unchanged ? current : { workflow: workflow.id, collapsed: pending };
    });
  }, [workflow]);

  const setCollapsed = (id: string, value: boolean | undefined) =>
    setToggled((current) => {
      const flags = { ...(current.workflow === workflow.id ? current.collapsed : {}) };
      if (value === undefined) delete flags[id];
      else flags[id] = value;
      return { workflow: workflow.id, collapsed: flags };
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
    onDragStart: (state, event) => {
      arrow.press();
      drag.start(state, event);
    },
    offset: drag.offset ?? (placed?.workflow === workflow ? placed.offset : null),
    hovered,
    onHover: setHovered,
    onGripStart: (grip, event) => {
      drag.press();
      arrow.start(grip, event);
    },
    grip: arrow.live?.grip ?? null,
  };

  return (
    <>
      {banner && (
        <div className="banner" role="alert">
          {banner}
        </div>
      )}
      <div className="graph">
        <svg
          className="workflow-graph"
          ref={svgRef}
          width={canvas.width}
          height={canvas.height}
          onMouseDown={press}
          onClick={() => select(null)}
          onMouseOver={() => setHovered(null)}
          onMouseLeave={() => setHovered(null)}
        >
          <defs>
            {MARKERS.map(([id, color]) => (
              <marker key={id} id={id} viewBox="0 0 10 10" refX={9} refY={5} markerWidth={7} markerHeight={7} orient="auto">
                <path d="M0,0L10,5L0,10z" fill={color} />
              </marker>
            ))}
          </defs>
          <Level states={states} context={context} />
          {arrow.live && <LiveArrowLine arrow={arrow.live} />}
        </svg>
      </div>
    </>
  );
}
