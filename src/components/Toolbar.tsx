import type { ReactNode } from 'react';
import { callTool } from '../api';
import type { State, StateKind } from '../types';
import { arrange } from '../useAutoLayout';

/** The kinds the toolbar adds, with the label of the button and the name of the new state. No Initial step: a level has exactly one. */
const ADDABLE: { kind: StateKind; label: string; name: string }[] = [
  { kind: 'agent', label: '+ Agent', name: 'New agent' },
  { kind: 'box', label: '+ Box', name: 'New box' },
  { kind: 'human', label: '+ Human', name: 'Validation' },
  { kind: 'script', label: '+ Script', name: 'New script' },
  { kind: 'subworkflow', label: '+ Sub-workflow', name: 'Sub-workflow' },
  { kind: 'final', label: '+ Final', name: 'End' },
];

/** Every state at every depth, with whether it is at the top level. */
function allStates(states: State[], topLevel = true): { state: State; topLevel: boolean }[] {
  return states.flatMap((state) => [{ state, topLevel }, ...allStates(state.children, false)]);
}

/**
 * The first name "<base>", "<base> 2", ... that no state of the workflow takes in any case, for a new state of
 * the top level; Final steps of different levels may share a name.
 */
export function freeName(states: State[], base: string, kind: StateKind): string {
  const taken = new Set(
    allStates(states)
      .filter(({ state, topLevel }) => !(kind === 'final' && state.kind === 'final' && !topLevel))
      .map(({ state }) => state.name.toLowerCase()),
  );
  let name = base;
  for (let n = 2; taken.has(name.toLowerCase()); n++) name = `${base} ${n}`;
  return name;
}

interface ToolbarProps {
  workspace: string;
  workflow: string;
  /** The states of the workflow (its top level, holding the others), whose names the new states must not take. */
  states: State[];
  /** Called with the id of the new state, to select it and focus its name field. */
  onAdded: (id: string) => void;
  /** Called with the message of a failed `add_state` or `set_positions`. */
  onError?: (message: string) => void;
  /** Shown at the right end of the toolbar, e.g. the status bar. */
  children?: ReactNode;
}

/**
 * The toolbar of the graph column: one button per kind of state, each adds a state at the top level, on a free
 * spot, and "Arrange", which lays out the whole workflow again.
 */
export default function Toolbar({ workspace, workflow, states, onAdded, onError, children }: ToolbarProps) {
  async function reportingErrors(action: () => Promise<void>) {
    try {
      await action();
    } catch (error) {
      onError?.(error instanceof Error ? error.message : String(error));
    }
  }

  const add = (kind: StateKind, name: string) =>
    reportingErrors(async () => {
      const state = await callTool<State>('add_state', { workspace, workflow, kind, name: freeName(states, name, kind) });
      onAdded(state.id);
    });

  return (
    <div className="toolbar">
      {ADDABLE.map(({ kind, label, name }) => (
        <button key={kind} className="btn" data-add={kind} onClick={() => add(kind, name)}>
          {label}
        </button>
      ))}
      <button className="btn" onClick={() => reportingErrors(() => arrange({ workspace, workflow }, states))}>
        Arrange
      </button>
      {children}
    </div>
  );
}
