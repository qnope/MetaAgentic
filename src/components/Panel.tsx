// The panel under the graph: the tabs, the "Element" select and the body of the open tab.
import { KINDS } from '../kinds';
import { findState } from '../tree';
import type { Selection, State, Workflow } from '../types';
import type { DependencyGraphResult } from './DependencyGraph';
import { InfoTab } from './panel/InfoTab';
import { McpTab } from './panel/McpTab';
import { PromptTab } from './panel/PromptTab';
import { ScxmlTab } from './panel/ScxmlTab';
import { SettingsTab, type WorkspaceChoice } from './panel/SettingsTab';

export type PanelTab = 'settings' | 'info' | 'prompt' | 'scxml' | 'mcp';

const TABS: { tab: PanelTab; label: string }[] = [
  { tab: 'settings', label: 'Settings' },
  { tab: 'info', label: 'Info' },
  { tab: 'prompt', label: 'System prompt' },
  { tab: 'scxml', label: 'SCXML' },
  { tab: 'mcp', label: 'MCP' },
];

/** The value of the option of the selected transition, that selects nothing. */
const TRANSITION_OPTION = '__t';

export interface PanelProps {
  /** The id of the workspace of the open workflow. */
  workspace: string;
  workflow: Workflow;
  selection: Selection;
  onSelect: (selection: Selection) => void;
  tab: PanelTab;
  onTab: (tab: PanelTab) => void;
  /** Every workspace with its workflows. */
  workspaces: WorkspaceChoice[];
  /** The model suggestions of the model inputs. */
  models: string[];
  /** The references between workflows. */
  graph: DependencyGraphResult;
  onOpen: (workspace: string, workflow: string) => void;
}

/** Every state at every depth, Initial and Final steps included, in the order of the tree. */
function flatten(states: State[], depth = 0): { state: State; depth: number }[] {
  return states.flatMap((state) => [{ state, depth }, ...flatten(state.children, depth + 1)]);
}

export function Panel(props: PanelProps) {
  const { workflow, selection, onSelect, tab, onTab } = props;
  const transition =
    selection?.type === 'transition' ? findState(workflow.states, selection.from)?.transitions[selection.idx] : undefined;
  const picked = selection?.type === 'state' ? selection.id : transition ? TRANSITION_OPTION : '';

  return (
    <div className="panel">
      <div className="panel-h" role="tablist">
        {TABS.map(({ tab: id, label }) => (
          <div
            key={id}
            role="tab"
            aria-selected={id === tab}
            className={id === tab ? 'tab on' : 'tab'}
            onClick={() => onTab(id)}
          >
            {label}
          </div>
        ))}
        <div className="pick">
          Element
          <select
            aria-label="Element"
            value={picked}
            onChange={(event) => {
              const id = event.target.value;
              if (id !== TRANSITION_OPTION) onSelect(id ? { type: 'state', id } : null);
            }}
          >
            <option value="">— Workflow —</option>
            {flatten(workflow.states).map(({ state, depth }) => (
              <option key={state.id} value={state.id}>
                {'  '.repeat(depth)}
                {KINDS[state.kind].icon} {state.name}
              </option>
            ))}
            {transition && <option value={TRANSITION_OPTION}>↳ transition {transition.event}</option>}
          </select>
        </div>
      </div>
      <div className="panel-b">
        <PanelBody {...props} />
      </div>
    </div>
  );
}

function PanelBody({ workspace, workflow, selection, onSelect, tab, workspaces, models, graph, onOpen }: PanelProps) {
  switch (tab) {
    case 'settings':
      return (
        <SettingsTab
          workspace={workspace}
          workflow={workflow}
          selection={selection}
          onSelect={onSelect}
          workspaces={workspaces}
          models={models}
        />
      );
    case 'info':
      return (
        <InfoTab
          workspace={workspace}
          workflow={workflow}
          selection={selection}
          onSelect={onSelect}
          graph={graph}
          onOpen={onOpen}
        />
      );
    case 'prompt':
      return <PromptTab workspace={workspace} workflow={workflow} selection={selection} />;
    case 'scxml':
      return <ScxmlTab workflow={workflow} selection={selection} onSelect={onSelect} />;
    case 'mcp':
      return <McpTab workspace={workspace} workflow={workflow.id} />;
  }
}
