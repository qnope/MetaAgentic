import { countStates } from '../tree';
import type { State, Workflow } from '../types';

/** The number of transitions at every depth, those of the Initial steps included. */
function countTransitions(states: State[]): number {
  return states.reduce((count, state) => count + state.transitions.length + countTransitions(state.children), 0);
}

/** The status of the open workflow, at the right end of the toolbar: its counts of states and transitions. */
export default function StatusBar({ workflow }: { workflow: Workflow }) {
  return (
    <span className="status">
      {countStates(workflow.states)} states · {countTransitions(workflow.states)} transitions
    </span>
  );
}
