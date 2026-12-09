import { describe, expect, it } from 'vitest';
import { scxmlLines } from './scxml';
import type { State, StateKind, Transition, Workflow } from './types';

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

const to = (target: string, event = '', cond = ''): Transition => ({ event, target, cond });

function workflow(states: State[]): Workflow {
  return {
    id: 'tdd-loop',
    name: 'TDD loop',
    updated: 0,
    settings: { default_model: 'claude-sonnet-4-5', max_iterations: 10, mode: 'sequential', default_effort: null },
    states,
    messages: [],
  };
}

const texts = (wf: Workflow) => scxmlLines(wf).map((line) => line.text);

describe('scxmlLines', () => {
  it('writes a flat workflow: the scxml root with its first step, one state per state with its transitions, a final per Final step, no line for the top-level Initial step', () => {
    const wf = workflow([
      state('init', 'initial', [to('plan')]),
      state('plan', 'agent', [to('review', 'plan.done')]),
      state('review', 'human', [to('plan', 'rejected', 'attempts < 3'), to('end', 'approved')]),
      state('end', 'final'),
    ]);

    const lines = scxmlLines(wf);

    expect(lines[0].text).toMatch(/^<scxml .*initial="plan">$/);
    expect(lines.slice(1).map((line) => line.text)).toEqual([
      '  <state id="plan">',
      '    <transition event="plan.done" target="review"/>',
      '  </state>',
      '  <state id="review">',
      '    <transition event="rejected" cond="attempts &lt; 3" target="plan"/>',
      '    <transition event="approved" target="end"/>',
      '  </state>',
      '  <final id="end"/>',
      '</scxml>',
    ]);
    expect(lines.map((line) => line.state)).toEqual([
      null, 'plan', 'plan', 'plan', 'review', 'review', 'review', 'review', 'end', null,
    ]);
  });

  it('nests the child states of a state one level deeper, after its initial transition to the first step', () => {
    const wf = workflow([
      state('init', 'initial', [to('developer')]),
      state('developer', 'agent', [to('end', 'done')], [
        state('dev-init', 'initial', [to('write')]),
        state('write', 'agent', [to('dev-end', 'written')]),
        state('dev-end', 'final'),
      ]),
      state('end', 'final'),
    ]);

    expect(texts(wf).slice(1)).toEqual([
      '  <state id="developer">',
      '    <transition event="done" target="end"/>',
      '    <initial><transition target="write"/></initial>',
      '    <state id="write">',
      '      <transition event="written" target="dev-end"/>',
      '    </state>',
      '    <final id="dev-end"/>',
      '  </state>',
      '  <final id="end"/>',
      '</scxml>',
    ]);
    const owners = scxmlLines(wf).map((line) => line.state);
    expect(owners.slice(1, 4)).toEqual(['developer', 'developer', 'dev-init']);
    expect(owners.slice(4, 8)).toEqual(['write', 'write', 'write', 'dev-end']);
    expect(owners[8]).toBe('developer');
  });

  it('invokes the workflow of a sub-workflow state by its workspace and workflow ids', () => {
    const fix: State = {
      ...state('fix', 'subworkflow', [to('end', 'fixed')]),
      subworkflow: { workspace: 'development', workflow: 'tdd-bugfix' },
    };
    const wf = workflow([state('init', 'initial', [to('fix')]), fix, state('end', 'final')]);

    expect(texts(wf).slice(1, 5)).toEqual([
      '  <state id="fix">',
      '    <invoke type="metaagentic-workflow" src="development/tdd-bugfix"/>',
      '    <transition event="fixed" target="end"/>',
      '  </state>',
    ]);
  });

  it('writes no invoke for a state that is not a sub-workflow state, even with a sub-workflow reference', () => {
    const review: State = {
      ...state('review', 'agent', [to('end', 'done')]),
      subworkflow: { workspace: 'development', workflow: 'tdd-bugfix' },
    };
    const wf = workflow([state('init', 'initial', [to('review')]), review, state('end', 'final')]);

    expect(texts(wf).slice(1, 4)).toEqual([
      '  <state id="review">',
      '    <transition event="done" target="end"/>',
      '  </state>',
    ]);
  });
});
