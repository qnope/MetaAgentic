// The "Info" tab of the panel: the info of the workflow, of the selected state or of the selected transition.
import type { ReactNode } from 'react';
import { KINDS } from '../../kinds';
import { findState, firstStep, initialOf, parentOf, siblingsOf } from '../../tree';
import type { Selection, State, StateKind, Transition, Workflow, WorkflowRef } from '../../types';
import type { DependencyGraphResult } from '../DependencyGraph';
import { RichText } from '../RichText';

interface InfoTabProps {
  /** The id of the workspace of the open workflow. */
  workspace: string;
  workflow: Workflow;
  selection: Selection;
  onSelect: (selection: Selection) => void;
  /** The references between workflows, for "Uses" and "Used by". */
  graph: DependencyGraphResult;
  onOpen: (workspace: string, workflow: string) => void;
}

export function InfoTab({ workspace, workflow, selection, onSelect, graph, onOpen }: InfoTabProps) {
  const links: Links = { states: workflow.states, selection, onSelect };
  if (selection?.type === 'state') {
    const state = findState(workflow.states, selection.id);
    if (state) return <StateInfo state={state} links={links} />;
  }
  if (selection?.type === 'transition') {
    const transition = findState(workflow.states, selection.from)?.transitions[selection.idx];
    if (transition) {
      return <TransitionInfo from={selection.from} transition={transition} links={links} />;
    }
  }
  return <WorkflowInfo workspace={workspace} workflow={workflow} graph={graph} onOpen={onOpen} links={links} />;
}

/** What the state chips and the transition links need. */
interface Links {
  states: State[];
  selection: Selection;
  onSelect: (selection: Selection) => void;
}

function StateLink({ id, links }: { id: string; links: Links }) {
  return <RichText text={`{{${id}}}`} {...links} />;
}

function TransitionLink({ from, idx, event, links }: { from: string; idx: number; event: string; links: Links }) {
  return (
    <span className="chip" data-tsel={`${from}:${idx}`} onClick={() => links.onSelect({ type: 'transition', from, idx })}>
      ↳ {event || 'start'}
    </span>
  );
}

/** The chips of `states`, or `empty` when there is none. */
function StateLinks({ states, links, empty = 'none' }: { states: State[]; links: Links; empty?: string }) {
  if (states.length === 0) return <None text={empty} />;
  return (
    <>
      {states.map((state) => (
        <StateLink key={state.id} id={state.id} links={links} />
      ))}
    </>
  );
}

function None({ text = 'none' }: { text?: string }) {
  return <span className="muted">{text}</span>;
}

function KeyValues({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="kv">
      {rows.map(([label, value]) => [<dt key={`${label}-dt`}>{label}</dt>, <dd key={`${label}-dd`}>{value}</dd>])}
    </dl>
  );
}

function finalsOf(level: State[]): State[] {
  return level.filter((state) => state.kind === 'final');
}

/** Every state at every depth, in document order. */
function allStates(states: State[]): State[] {
  return states.flatMap((state) => [state, ...allStates(state.children)]);
}

/** The states of each level, at every depth, that no path of transitions from the Initial step of their level reaches. */
function unreachableStates(level: State[]): State[] {
  const reached = new Set<string>();
  const initial = initialOf(level);
  const toVisit = initial ? [initial] : [];
  while (toVisit.length > 0) {
    const state = toVisit.pop() as State;
    if (reached.has(state.id)) continue;
    reached.add(state.id);
    for (const { target } of state.transitions) {
      const next = level.find((sibling) => sibling.id === target);
      if (next) toVisit.push(next);
    }
  }
  return level.flatMap((state) => [
    ...(reached.has(state.id) ? [] : [state]),
    ...unreachableStates(state.children),
  ]);
}

interface WorkflowInfoProps {
  workspace: string;
  workflow: Workflow;
  graph: DependencyGraphResult;
  onOpen: (workspace: string, workflow: string) => void;
  links: Links;
}

function WorkflowInfo({ workspace, workflow, graph, onOpen, links }: WorkflowInfoProps) {
  const states = allStates(workflow.states);
  const byKind = (Object.keys(KINDS) as StateKind[])
    .map((kind) => `${states.filter((state) => state.kind === kind).length} ${KINDS[kind].label.toLowerCase()}`)
    .join(', ');
  const transitions = states.reduce((count, state) => count + state.transitions.length, 0);
  const first = firstStep(workflow.states);
  const open: WorkflowRef = { workspace, workflow: workflow.id };
  const uses = graph.edges.filter((edge) => sameWorkflow(edge.from, open)).map((edge) => edge.to);
  const usedBy = graph.edges.filter((edge) => sameWorkflow(edge.to, open)).map((edge) => edge.from);
  return (
    <>
      <h4>Workflow “{workflow.name}”</h4>
      <KeyValues
        rows={[
          ['States', `${states.length} (${byKind})`],
          ['Transitions', transitions],
          ['First step', first ? <StateLink id={first.id} links={links} /> : <span className="err">none</span>],
          ['Final steps', <StateLinks states={finalsOf(workflow.states)} links={links} />],
          ['Unreachable states', <StateLinks states={unreachableStates(workflow.states)} links={links} />],
          ['Uses', <WorkflowLinks refs={uses} graph={graph} onOpen={onOpen} />],
          ['Used by', <WorkflowLinks refs={usedBy} graph={graph} onOpen={onOpen} />],
        ]}
      />
    </>
  );
}

function sameWorkflow(a: WorkflowRef, b: WorkflowRef): boolean {
  return a.workspace === b.workspace && a.workflow === b.workflow;
}

interface WorkflowLinksProps {
  refs: WorkflowRef[];
  graph: DependencyGraphResult;
  onOpen: (workspace: string, workflow: string) => void;
}

/** One link per distinct workflow, named "Workspace / Workflow", that opens it. */
function WorkflowLinks({ refs, graph, onOpen }: WorkflowLinksProps) {
  const distinct = refs.filter((ref, i) => refs.findIndex((other) => sameWorkflow(other, ref)) === i);
  if (distinct.length === 0) return <None />;
  return (
    <>
      {distinct.map((ref) => {
        const node = graph.nodes.find((n) => n.workspace_id === ref.workspace && n.id === ref.workflow);
        const name = node ? `${node.workspace_name} / ${node.name}` : `${ref.workspace} / ${ref.workflow}`;
        return (
          <span
            key={`${ref.workspace}/${ref.workflow}`}
            className="chip"
            role="link"
            onClick={() => onOpen(ref.workspace, ref.workflow)}
          >
            {name}
          </span>
        );
      })}
    </>
  );
}

function TransitionList({ rows }: { rows: ReactNode[] }) {
  return <dd className="trs">{rows.length === 0 ? <None /> : rows}</dd>;
}

function StateInfo({ state, links }: { state: State; links: Links }) {
  const { icon, label } = KINDS[state.kind];
  const parent = parentOf(links.states, state.id);
  const childFirst = firstStep(state.children);
  const incoming = siblingsOf(links.states, state.id).flatMap((source) =>
    source.transitions.flatMap((transition, idx) => (transition.target === state.id ? [{ source, transition, idx }] : [])),
  );
  const children: [string, ReactNode][] =
    state.children.length === 0
      ? [['Children', <None />]]
      : [
          ['Children', <StateLinks states={state.children} links={links} />],
          ['First step', childFirst ? <StateLink id={childFirst.id} links={links} /> : <None />],
          ['Final steps', <StateLinks states={finalsOf(state.children)} links={links} />],
        ];
  return (
    <div className="two">
      <div>
        <h4>
          {icon} {state.name}
        </h4>
        <KeyValues
          rows={[
            ['SCXML id', <code>{state.id}</code>],
            ['Kind', label],
            ['Parent', parent ? <StateLink id={parent.id} links={links} /> : <None text="Top level" />],
            ...children,
            ['Model', state.model ?? <None />],
            ['Tools', state.tools.join(', ') || <None />],
            ['System prompt', state.prompt ? `${state.prompt.split('\n').length} lines` : <None text="empty" />],
          ]}
        />
      </div>
      <div>
        <h4>Transitions</h4>
        <dl className="kv">
          <dt>Incoming</dt>
          <TransitionList
            rows={incoming.map(({ source, transition, idx }) => (
              <div className="tr" key={`${source.id}:${idx}`}>
                <StateLink id={source.id} links={links} />{' '}
                <TransitionLink from={source.id} idx={idx} event={transition.event} links={links} />
              </div>
            ))}
          />
          <dt>Outgoing</dt>
          <TransitionList
            rows={state.transitions.map((transition, idx) => (
              <div className="tr" key={idx}>
                <TransitionLink from={state.id} idx={idx} event={transition.event} links={links} /> →{' '}
                <StateLink id={transition.target} links={links} />
              </div>
            ))}
          />
        </dl>
      </div>
    </div>
  );
}

interface TransitionInfoProps {
  from: string;
  transition: Transition;
  links: Links;
}

function TransitionInfo({ from, transition: { event, target, cond }, links }: TransitionInfoProps) {
  return (
    <>
      <h4>Transition</h4>
      <KeyValues
        rows={[
          ['Source', <StateLink id={from} links={links} />],
          ['Target', <StateLink id={target} links={links} />],
          ['Event', event ? <code>{event}</code> : <None />],
          ['Condition', cond ? <code>{cond}</code> : <None />],
        ]}
      />
    </>
  );
}
