// The triggers of the automatic layout: the whole workflow is laid out again and saved after each add or delete
// of a state or a transition, from the editor or from the assistant, and on a click on "Arrange". A move by hand
// changes no structure, so the position dropped is kept.
import { useEffect, useRef } from 'react';
import { callTool } from './api';
import { autoLayout, statePositions } from './autoLayout';
import type { State, Workflow, WorkflowRef } from './types';

/** Lays out the whole workflow again and saves every position with `set_positions`. */
export async function arrange(ref: WorkflowRef, states: State[]): Promise<void> {
  const positions = statePositions(await autoLayout(states));
  await callTool('set_positions', { ...ref, positions });
}

/** The structure of a level and of every level it holds: the state ids and the transitions, sorted; no position. */
function structure(states: State[]): string {
  const all = (level: State[]): State[] => level.flatMap((state) => [state, ...all(state.children)]);
  const flat = all(states);
  const ids = flat.map((state) => state.id).sort();
  const transitions = flat
    .flatMap((state) => state.transitions.map((t) => JSON.stringify([state.id, t.event, t.target])))
    .sort();
  return JSON.stringify([ids, transitions]);
}

const keyOf = (ref: WorkflowRef) => JSON.stringify([ref.workspace, ref.workflow]);

/**
 * Lays out and saves the open workflow each time the set of its states or of its transitions differs from the
 * last one seen for this workflow. Opening a workflow is not a change.
 */
export function useAutoLayout(ref: WorkflowRef | null, workflow: Workflow | null): void {
  const seen = useRef(new Map<string, string>());

  useEffect(() => {
    if (!ref || !workflow || workflow.id !== ref.workflow) return;
    const key = keyOf(ref);
    const current = structure(workflow.states);
    const last = seen.current.get(key);
    seen.current.set(key, current);
    if (last === undefined || last === current) return;
    arrange(ref, workflow.states).catch(() => {});
  }, [ref, workflow]);
}
