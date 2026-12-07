import type { ReactNode } from 'react';
import { callTool } from '../api';
import type { State, StateKind } from '../types';

/** The kinds the toolbar adds, with the label of the button and the name of the new state. No Initial step: a level has exactly one. */
const ADDABLE: { kind: StateKind; label: string; name: string }[] = [
  { kind: 'agent', label: '+ Agent', name: 'New agent' },
  { kind: 'tool', label: '+ Tool', name: 'New tool' },
  { kind: 'human', label: '+ Human', name: 'Validation' },
  { kind: 'subworkflow', label: '+ Sub-workflow', name: 'Sub-workflow' },
  { kind: 'final', label: '+ Final', name: 'End' },
];

interface ToolbarProps {
  workspace: string;
  workflow: string;
  /** Called with the id of the new state, to select it and focus its name field. */
  onAdded: (id: string) => void;
  /** Called with the message of a failed `add_state`. */
  onError?: (message: string) => void;
  /** Shown at the right end of the toolbar, e.g. the status bar. */
  children?: ReactNode;
}

/** The toolbar of the graph column: one button per kind of state, each adds a state at the top level. */
export default function Toolbar({ workspace, workflow, onAdded, onError, children }: ToolbarProps) {
  async function add(kind: StateKind, name: string) {
    try {
      const state = await callTool<State>('add_state', { workspace, workflow, kind, name });
      onAdded(state.id);
    } catch (error) {
      onError?.(error instanceof Error ? error.message : String(error));
    }
  }

  return (
    <div className="toolbar">
      {ADDABLE.map(({ kind, label, name }) => (
        <button key={kind} className="btn" data-add={kind} onClick={() => add(kind, name)}>
          {label}
        </button>
      ))}
      {children}
    </div>
  );
}
