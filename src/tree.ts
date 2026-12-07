// Helpers to walk the nested states of a workflow. `states` is always the top level.
import type { State } from './types';

/** The level that holds the state `id`, with the state that owns this level (null for the top level). */
function levelOf(states: State[], id: string, parent: State | null = null): { level: State[]; parent: State | null } | null {
  for (const state of states) {
    if (state.id === id) return { level: states, parent };
    const found = levelOf(state.children, id, state);
    if (found) return found;
  }
  return null;
}

/** The state `id` at any depth, or null. */
export function findState(states: State[], id: string): State | null {
  return levelOf(states, id)?.level.find((state) => state.id === id) ?? null;
}

/** The state whose children hold the state `id`, or null at the top level or for an unknown id. */
export function parentOf(states: State[], id: string): State | null {
  return levelOf(states, id)?.parent ?? null;
}

/** The level of the state `id` (itself included), or an empty list for an unknown id. */
export function siblingsOf(states: State[], id: string): State[] {
  return levelOf(states, id)?.level ?? [];
}

/** The Initial step of a level, or null. */
export function initialOf(level: State[]): State | null {
  return level.find((state) => state.kind === 'initial') ?? null;
}

/** The first step of a level: the target of the transition of its Initial step, or null. */
export function firstStep(level: State[]): State | null {
  const target = initialOf(level)?.transitions[0]?.target;
  return level.find((state) => state.id === target) ?? null;
}

/** The number of states at every depth, without the Initial and Final steps. */
export function countStates(states: State[]): number {
  return states.reduce(
    (count, state) =>
      count + (state.kind === 'initial' || state.kind === 'final' ? 0 : 1) + countStates(state.children),
    0,
  );
}
