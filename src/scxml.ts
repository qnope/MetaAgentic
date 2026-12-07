// The read-only SCXML of a workflow, line by line, each line with the state it belongs to.
import { firstStep } from './tree';
import type { State, Transition, Workflow } from './types';

export interface ScxmlLine {
  /** The text of the line, indented by two spaces per depth. */
  text: string;
  /** The id of the state the line belongs to, or null for the lines of the root. */
  state: string | null;
}

const INDENT = '  ';

/** The value of an XML attribute, escaped. */
function escapeXml(value: string): string {
  return value.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c] ?? c);
}

/** The attributes `name="value"` of the non-empty values, in order. */
function attributes(pairs: [string, string][]): string {
  return pairs
    .filter(([, value]) => value !== '')
    .map(([name, value]) => ` ${name}="${escapeXml(value)}"`)
    .join('');
}

function transitionTag(transition: Transition): string {
  const attrs = attributes([['event', transition.event], ['cond', transition.cond], ['target', transition.target]]);
  return `<transition${attrs}/>`;
}

/** The lines of the states of a level, at the given depth. The Initial step of the level gets no line. */
function levelLines(level: State[], depth: number): ScxmlLine[] {
  return level.flatMap((state) => stateLines(state, depth));
}

function stateLines(state: State, depth: number): ScxmlLine[] {
  const line = (d: number, text: string): ScxmlLine => ({ text: INDENT.repeat(d) + text, state: state.id });
  if (state.kind === 'initial') return [];
  if (state.kind === 'final') return [line(depth, `<final${attributes([['id', state.id]])}/>`)];

  const lines = [line(depth, `<state${attributes([['id', state.id]])}>`)];
  if (state.kind === 'subworkflow' && state.subworkflow) {
    const src = `${state.subworkflow.workspace}/${state.subworkflow.workflow}`;
    lines.push(line(depth + 1, `<invoke type="metaagentic-workflow"${attributes([['src', src]])}/>`));
  }
  lines.push(...state.transitions.map((transition) => line(depth + 1, transitionTag(transition))));
  const initial = state.children.find((child) => child.kind === 'initial');
  if (initial) {
    const target = firstStep(state.children)?.id ?? '';
    lines.push({
      text: `${INDENT.repeat(depth + 1)}<initial><transition target="${escapeXml(target)}"/></initial>`,
      state: initial.id,
    });
  }
  lines.push(...levelLines(state.children, depth + 1));
  lines.push(line(depth, '</state>'));
  return lines;
}

/** The SCXML of the workflow: the root with its first step, then the states nested by depth. */
export function scxmlLines(workflow: Workflow): ScxmlLine[] {
  const root = attributes([
    ['xmlns', 'http://www.w3.org/2005/07/scxml'],
    ['version', '1.0'],
    ['name', workflow.name],
  ]);
  const initial = escapeXml(firstStep(workflow.states)?.id ?? '');
  return [
    { text: `<scxml${root} initial="${initial}">`, state: null },
    ...levelLines(workflow.states, 1),
    { text: '</scxml>', state: null },
  ];
}
