// The SVG graph of a workflow: the top level, and the boxes of the states with children at every depth.
import { useState } from 'react';
import { callTool } from '../api';
import type { State, Workflow, WorkflowRef } from '../types';
import { Level, type GraphContext } from './StateBox';

export interface WorkflowGraphProps {
  /** The id of the workspace of the workflow. */
  workspace: string;
  workflow: Workflow;
  /** The "Workspace / Workflow" text of a reference; the ids by default. */
  workflowLabel?: (ref: WorkflowRef) => string;
}

/** The collapsed flags toggled in the graph, kept until the workflow is reloaded. */
interface Toggled {
  workflow: Workflow;
  collapsed: Record<string, boolean>;
}

const idsLabel = (ref: WorkflowRef) => `${ref.workspace} / ${ref.workflow}`;

/** The states with the toggled collapsed flags applied, at every depth. */
function withToggled(states: State[], collapsed: Record<string, boolean>): State[] {
  return states.map((state) => ({
    ...state,
    collapsed: collapsed[state.id] ?? state.collapsed,
    children: withToggled(state.children, collapsed),
  }));
}

const MARKERS: [id: string, color: string][] = [
  ['arr', '#4a5266'],
  ['arrS', '#5b7cfa'],
  ['arrI', '#d7dbe4'],
];

export function WorkflowGraph({ workspace, workflow, workflowLabel = idsLabel }: WorkflowGraphProps) {
  const [toggled, setToggled] = useState<Toggled>({ workflow, collapsed: {} });
  const collapsed = toggled.workflow === workflow ? toggled.collapsed : {};

  const setCollapsed = (id: string, value: boolean | undefined) =>
    setToggled((current) => {
      const flags = { ...(current.workflow === workflow ? current.collapsed : {}) };
      if (value === undefined) delete flags[id];
      else flags[id] = value;
      return { workflow, collapsed: flags };
    });

  const context: GraphContext = {
    workflowLabel,
    onToggle: (state, value) => {
      setCollapsed(state.id, value);
      callTool('update_state', { workspace, workflow: workflow.id, state: state.id, collapsed: value }).catch(() =>
        setCollapsed(state.id, undefined),
      );
    },
  };

  return (
    <svg className="workflow-graph">
      <defs>
        {MARKERS.map(([id, color]) => (
          <marker key={id} id={id} viewBox="0 0 10 10" refX={9} refY={5} markerWidth={7} markerHeight={7} orient="auto">
            <path d="M0,0L10,5L0,10z" fill={color} />
          </marker>
        ))}
      </defs>
      <Level states={withToggled(workflow.states, collapsed)} context={context} />
    </svg>
  );
}
