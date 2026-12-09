import { describe, expect, it } from 'vitest';
import { countStates, findState, firstStep, initialOf, parentOf, siblingsOf } from './tree';
import type { State, StateKind, Transition } from './types';

function state(id: string, kind: StateKind, transitions: Transition[] = [], children: State[] = []): State {
  return {
    id,
    name: id,
    kind,
    position: { x: 0, y: 0 },
    model: null,
    temperature: null,
    tools: [],
    max_turns: null,
    effort: null,
    prompt: '',
    subworkflow: null,
    transitions,
    children,
    collapsed: false,
  };
}

const to = (target: string, event = ''): Transition => ({ event, target, cond: '' });

// Top level: init -> developer -> end; developer holds init-2 -> write -> end-2;
// write holds init-3 -> lint -> test -> end-3.
const level3 = [
  state('init-3', 'initial', [to('lint')]),
  state('lint', 'tool', [to('test', 'lint.ok')]),
  state('test', 'tool', [to('end-3', 'tests.ok')]),
  state('end-3', 'final'),
];
const write = state('write', 'agent', [to('end-2', 'done')], level3);
const level2 = [state('init-2', 'initial', [to('write')]), write, state('end-2', 'final')];
const developer = state('developer', 'agent', [to('end', 'done')], level2);
const top = [
  state('init', 'initial', [to('developer')]),
  developer,
  state('review', 'human', [to('end', 'ok')]),
  state('end', 'final'),
];

describe('tree helpers on a workflow nested on three levels', () => {
  it('findState finds a state at depth 3, and null for an unknown id', () => {
    expect(findState(top, 'test')).toBe(level3[2]);
    expect(findState(top, 'developer')).toBe(developer);
    expect(findState(top, 'nope')).toBeNull();
  });

  it('parentOf gives the parent of a nested state, and null at the top level', () => {
    expect(parentOf(top, 'test')).toBe(write);
    expect(parentOf(top, 'write')).toBe(developer);
    expect(parentOf(top, 'review')).toBeNull();
  });

  it('siblingsOf gives the level of a state', () => {
    expect(siblingsOf(top, 'test')).toBe(level3);
    expect(siblingsOf(top, 'review')).toBe(top);
    expect(siblingsOf(top, 'nope')).toEqual([]);
  });

  it('initialOf and firstStep give the Initial step of a level and its target', () => {
    expect(initialOf(level3)).toBe(level3[0]);
    expect(firstStep(level3)).toBe(level3[1]);
    expect(firstStep(top)).toBe(developer);
    expect(firstStep([state('end', 'final')])).toBeNull();
  });

  it('countStates counts the states at every depth without Initial and Final steps', () => {
    // developer, review, write, lint, test
    expect(countStates(top)).toBe(5);
    expect(countStates(level3)).toBe(2);
  });
});
