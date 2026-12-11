// The settings of a selected state other than an Initial step: name, kind, parent, the model fields of
// agent and tool states (with their effort and allowed tools), the "For each" call of an agent state, a sub-workflow state
// or a box, with "One git worktree per run" for the last two, the workflow of a sub-workflow state, the outgoing
// transitions and "Delete state". Also its inputs and outputs, the "Max in parallel" of a "for each" and the "Result" of a
// Final step.
import { useState } from 'react';
import { KINDS } from '../../kinds';
import { parentOf, siblingsOf } from '../../tree';
import type { FinalResult, Selection, State, StateKind, Workflow } from '../../types';
import { EffortSelect } from '../EffortSelect';
import { ButtonError, Field, ModelInput, SavedInput } from '../ModelInput';
import { RichText } from '../RichText';
import { IoSettings } from './IoSettings';
import type { PanelTools, WorkspaceChoice } from './SettingsTab';
import { ToolChecklist } from './ToolChecklist';

interface StateSettingsProps {
  /** The id of the workspace of the open workflow. */
  workspace: string;
  workflow: Workflow;
  state: State;
  onSelect: (selection: Selection) => void;
  workspaces: WorkspaceChoice[];
  models: string[];
  tools: PanelTools;
}

/** The kinds a state can be given: a level has exactly one Initial step, so not `initial`. */
const KIND_CHOICES: StateKind[] = ['agent', 'tool', 'human', 'subworkflow', 'final'];

/** The results a Final step can give its run. */
const RESULTS: FinalResult[] = ['done', 'failed'];

/** The kinds of state that can contain states. */
const CONTAINER_KINDS: StateKind[] = ['agent', 'tool', 'human'];

const NEW_EVENT = 'new.event';

/** The states that can become the parent of `state`, with their depth: never itself nor a descendant. */
function parentChoices(states: State[], state: State, depth = 0): { state: State; depth: number }[] {
  return states.flatMap((candidate) =>
    candidate.id === state.id || !CONTAINER_KINDS.includes(candidate.kind)
      ? []
      : [{ state: candidate, depth }, ...parentChoices(candidate.children, state, depth + 1)],
  );
}

/** The first event "new.event", "new.event2", ... not used by the transitions of `state`. */
function freeEvent(state: State): string {
  const used = new Set(state.transitions.map((transition) => transition.event));
  let event = NEW_EVENT;
  for (let n = 2; used.has(event); n++) event = `${NEW_EVENT}${n}`;
  return event;
}

const refKey = (workspace: string, workflow: string) => `${workspace}/${workflow}`;

export function StateSettings({ workspace, workflow, state, onSelect, workspaces, models, tools }: StateSettingsProps) {
  const update = (field: string, value: unknown) =>
    void tools.run(field, 'update_state', { state: state.id, [field]: value });
  const { invalid } = tools;
  const badClass = (field: string) => (invalid(field) ? 'bad' : undefined);
  const hasModel = state.kind === 'agent' || state.kind === 'tool';
  // A sub-workflow state or a box opens one child run per item of its "for each" call, each maybe in a worktree.
  const runsChildren = state.kind === 'subworkflow' || state.children.length > 0;

  function saveNumber(field: string, text: string, isValid: (value: number) => boolean) {
    const value = Number(text);
    if (text !== '' && isValid(value)) update(field, value);
  }

  async function deleteState() {
    if (await tools.run('delete', 'delete_state', { state: state.id })) onSelect(null);
  }

  return (
    <div className="grid">
      <label htmlFor="f-name">Name</label>
      <Field error={tools.error('name')}>
        <SavedInput
          id="f-name"
          value={state.name}
          onSave={(name) => update('name', name)}
          invalid={invalid('name')}
          onRestore={() => tools.clearError('name')}
        />
      </Field>

      <label htmlFor="f-kind">Kind</label>
      <Field error={tools.error('kind')}>
        <select
          id="f-kind"
          className={badClass('kind')}
          value={state.kind}
          onChange={(event) => update('kind', event.target.value)}
        >
          {KIND_CHOICES.map((kind) => (
            <option key={kind} value={kind}>
              {KINDS[kind].icon} {KINDS[kind].label}
            </option>
          ))}
        </select>
      </Field>

      <label htmlFor="f-parent">Parent</label>
      <Field error={tools.error('parent')}>
        <select
          id="f-parent"
          className={badClass('parent')}
          value={parentOf(workflow.states, state.id)?.id ?? ''}
          onChange={(event) =>
            void tools.run('parent', 'move_state', { state: state.id, parent: event.target.value || null })
          }
        >
          <option value="">Top level</option>
          {parentChoices(workflow.states, state).map(({ state: parent, depth }) => (
            <option key={parent.id} value={parent.id}>
              {'  '.repeat(depth)}
              {KINDS[parent.kind].icon} {parent.name}
            </option>
          ))}
        </select>
      </Field>

      {hasModel && (
        <>
          <label htmlFor="f-model">Model</label>
          <Field error={tools.error('model')}>
            <ModelInput
              id="f-model"
              value={state.model ?? ''}
              suggestions={models}
              onSave={(model) => update('model', model)}
              invalid={invalid('model')}
              onRestore={() => tools.clearError('model')}
            />
          </Field>

          <label htmlFor="f-effort">Effort</label>
          <Field error={tools.error('effort')}>
            <EffortSelect
              id="f-effort"
              className={badClass('effort')}
              value={state.effort}
              onChange={(effort) => update('effort', effort)}
            />
          </Field>

          <label>Allowed tools</label>
          <Field error={tools.error('tools')}>
            <ToolChecklist
              workspace={workspace}
              workflow={workflow.id}
              tools={state.tools}
              onChange={(checked) => update('tools', checked)}
            />
          </Field>

          <label htmlFor="f-turns">Max turns</label>
          <Field error={tools.error('max_turns')}>
            <SavedInput
              id="f-turns"
              type="number"
              min={1}
              value={state.max_turns === null ? '' : String(state.max_turns)}
              onSave={(text) => saveNumber('max_turns', text, (turns) => Number.isInteger(turns) && turns >= 1)}
              invalid={invalid('max_turns')}
              onRestore={() => tools.clearError('max_turns')}
            />
          </Field>
        </>
      )}

      {(state.kind === 'agent' || runsChildren) && (
        <>
          <label htmlFor="f-foreach">For each</label>
          <Field error={tools.error('foreach')}>
            <SavedInput
              id="f-foreach"
              value={state.foreach ?? ''}
              placeholder='e.g. tdd_progress("ready")'
              onSave={(call) => update('foreach', call.trim() || null)}
              invalid={invalid('foreach')}
              onRestore={() => tools.clearError('foreach')}
            />
          </Field>
        </>
      )}

      {(state.kind === 'agent' || runsChildren) && (
        <>
          <label htmlFor="f-max-parallel">Max in parallel</label>
          <Field error={tools.error('max_parallel')}>
            <SavedInput
              id="f-max-parallel"
              type="number"
              min={1}
              placeholder="no limit"
              value={state.max_parallel == null ? '' : String(state.max_parallel)}
              disabled={!state.foreach}
              onSave={(text) =>
                // update_state checks the limit: a limit under 1 gets its error on the field.
                text === ''
                  ? update('max_parallel', null)
                  : saveNumber('max_parallel', text, Number.isInteger)
              }
              invalid={invalid('max_parallel')}
              onRestore={() => tools.clearError('max_parallel')}
            />
          </Field>
        </>
      )}

      {runsChildren && (
        <>
          <label htmlFor="f-worktree">One git worktree per run</label>
          <Field error={tools.error('worktree')}>
            <input
              id="f-worktree"
              type="checkbox"
              className={badClass('worktree')}
              checked={state.worktree ?? false}
              disabled={!state.foreach}
              onChange={(event) => update('worktree', event.target.checked)}
            />
          </Field>
        </>
      )}

      {state.kind === 'subworkflow' && (
        <>
          <label htmlFor="f-subworkflow">Workflow</label>
          <Field error={tools.error('subworkflow')}>
            <SubworkflowSelect
              state={state}
              workspaces={workspaces}
              className={badClass('subworkflow')}
              onChange={(ref) => update('subworkflow', ref)}
            />
          </Field>
        </>
      )}

      {state.kind === 'final' && (
        <>
          <label htmlFor="f-result">Result</label>
          <Field error={tools.error('result')}>
            <select
              id="f-result"
              className={badClass('result')}
              value={state.result ?? 'done'}
              onChange={(event) => update('result', event.target.value)}
            >
              {RESULTS.map((result) => (
                <option key={result} value={result}>
                  {result}
                </option>
              ))}
            </select>
          </Field>
        </>
      )}

      <label>Inputs and outputs</label>
      <IoSettings workflow={workflow} state={state} tools={tools} />

      {state.kind !== 'final' && (
        <>
          <label>Outgoing transitions</label>
          <Transitions workflow={workflow} state={state} onSelect={onSelect} tools={tools} />
        </>
      )}

      <label></label>
      <div className="actions">
        <button className="btn danger" onClick={() => void deleteState()}>
          Delete state
        </button>
        <ButtonError message={tools.error('delete')} />
      </div>
    </div>
  );
}

interface SubworkflowSelectProps {
  state: State;
  workspaces: WorkspaceChoice[];
  className?: string;
  onChange: (ref: { workspace: string; workflow: string }) => void;
}

/** The select of every workflow of every workspace, as "Workspace / Workflow". */
function SubworkflowSelect({ state, workspaces, className, onChange }: SubworkflowSelectProps) {
  const choices = workspaces.flatMap((workspace) =>
    workspace.workflows.map((workflow) => ({
      key: refKey(workspace.id, workflow.id),
      label: `${workspace.name} / ${workflow.name}`,
      ref: { workspace: workspace.id, workflow: workflow.id },
    })),
  );
  const current = state.subworkflow === null ? '' : refKey(state.subworkflow.workspace, state.subworkflow.workflow);

  return (
    <select
      id="f-subworkflow"
      className={className}
      value={current}
      onChange={(event) => {
        const choice = choices.find(({ key }) => key === event.target.value);
        if (choice) onChange(choice.ref);
      }}
    >
      {current === '' && <option value="">— Choose a workflow —</option>}
      {choices.map(({ key, label }) => (
        <option key={key} value={key}>
          {label}
        </option>
      ))}
    </select>
  );
}

interface TransitionsProps {
  workflow: Workflow;
  state: State;
  onSelect: (selection: Selection) => void;
  tools: PanelTools;
}

/** The outgoing transitions of a state, each with a "×" that deletes it, and the row that adds one. */
function Transitions({ workflow, state, onSelect, tools }: TransitionsProps) {
  const targets = siblingsOf(workflow.states, state.id).filter(
    (sibling) => sibling.id !== state.id && sibling.kind !== 'initial',
  );
  const [picked, setPicked] = useState('');
  // The picked target, or the first one while none is picked or the picked one left the level.
  const target = targets.some((sibling) => sibling.id === picked) ? picked : (targets[0]?.id ?? '');

  async function addTransition() {
    const index = state.transitions.length;
    if (await tools.run('transitions', 'add_transition', { state: state.id, event: freeEvent(state), target })) {
      onSelect({ type: 'transition', from: state.id, idx: index });
    }
  }

  return (
    <div className="trs">
      {state.transitions.map((transition, index) => (
        <div className="tr" key={index}>
          <span className="chip" onClick={() => onSelect({ type: 'transition', from: state.id, idx: index })}>
            ↳ {transition.event}
          </span>
          →
          <RichText
            text={`{{${transition.target}}}`}
            states={workflow.states}
            selection={null}
            onSelect={onSelect}
          />
          <span
            className="x"
            title="Delete"
            onClick={() => void tools.run('transitions', 'delete_transition', { state: state.id, index })}
          >
            ×
          </span>
        </div>
      ))}
      {state.transitions.length === 0 && <span className="muted">None</span>}
      <div className="tr" style={{ marginTop: 4 }}>
        <select
          aria-label="Target of the new transition"
          style={{ width: 170 }}
          value={target}
          onChange={(event) => setPicked(event.target.value)}
        >
          {targets.map((sibling) => (
            <option key={sibling.id} value={sibling.id}>
              {sibling.name}
            </option>
          ))}
        </select>
        <button className="btn" disabled={target === ''} onClick={() => void addTransition()}>
          Add a transition
        </button>
      </div>
      <ButtonError message={tools.error('transitions')} />
    </div>
  );
}
