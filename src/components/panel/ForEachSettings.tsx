// The "For each" of an agent, a sub-workflow state or a box with children: a checkbox, the select of the sources
// of the items (the list inputs of the state and the Python tools of the workflow), the arguments of a Python tool,
// "One git worktree per run" for a sub-workflow state or a box, and "Max in parallel".
import { useEffect, useState } from 'react';
import { callTool } from '../../api';
import { findState } from '../../tree';
import type { Output, State, Workflow } from '../../types';
import { Field, SavedInput } from '../ModelInput';
import type { PanelTools } from './SettingsTab';

interface ForEachSettingsProps {
  /** The id of the workspace of the open workflow. */
  workspace: string;
  workflow: Workflow;
  state: State;
  tools: PanelTools;
}

/** The source of the items of a list input. */
const inputSource = (name: string) => `input("${name}")`;

const isInputSource = (source: string) => /^input\(".*"\)$/.test(source);

/** The source and the arguments of a "for each" call: `input("<name>")` has no arguments, `<tool>(<arguments>)` has. */
function parseCall(call: string): { source: string; args: string } {
  if (isInputSource(call)) return { source: call, args: '' };
  const match = /^([^(]+)\((.*)\)$/s.exec(call);
  return match ? { source: match[1], args: match[2] } : { source: call, args: '' };
}

/** True for an output that can be iterated: a list, or a series of files. */
const isIterable = (output: Output | undefined) =>
  output?.kind === 'files' || (output?.kind === 'value' && output.type === 'list');

/** The inputs of `state` whose `from` is an iterable output of another state, as `input("<name>")`. */
function listInputSources(workflow: Workflow, state: State): string[] {
  return (state.inputs ?? [])
    .filter((input) => {
      const dot = input.from.lastIndexOf('.');
      return isIterable(
        findState(workflow.states, input.from.slice(0, dot))?.outputs?.find(({ name }) => name === input.from.slice(dot + 1)),
      );
    })
    .map((input) => inputSource(input.name));
}

/** The states of `states` and of their children, in order. */
const flatten = (states: State[]): State[] => states.flatMap((state) => [state, ...flatten(state.children)]);

/** `<state id>.<output name>` of the iterable outputs of the other states that `state` has no input from yet. */
function outputSources(workflow: Workflow, state: State): string[] {
  const excluded = new Set(flatten([state]).map(({ id }) => id));
  const taken = new Set((state.inputs ?? []).map(({ from }) => from));
  return flatten(workflow.states)
    .filter(({ id }) => !excluded.has(id))
    .flatMap((other) =>
      (other.outputs ?? []).filter(isIterable).map(({ name }) => `${other.id}.${name}`),
    )
    .filter((from) => !taken.has(from));
}

/** The name of a new input for the output `from`: the output name, then with a suffix 2, 3, ... when taken. */
function newInputName(state: State, from: string): string {
  const base = from.slice(from.lastIndexOf('.') + 1);
  const names = new Set((state.inputs ?? []).map(({ name }) => name));
  let name = base;
  for (let n = 2; names.has(name); n++) name = `${base}${n}`;
  return name;
}

/** The names of the Python tools of the workflow; none while they load, or when they cannot be listed. */
function usePythonTools(workspace: string, workflow: string): string[] {
  const [names, setNames] = useState<string[]>([]);
  useEffect(() => {
    let current = true;
    setNames([]);
    callTool<string[]>('list_python_tools', { workspace, workflow }).then(
      (listed) => current && setNames(listed),
      () => {},
    );
    return () => {
      current = false;
    };
  }, [workspace, workflow]);
  return names;
}

export function ForEachSettings({ workspace, workflow, state, tools }: ForEachSettingsProps) {
  // A sub-workflow state or a box opens one child run per item, each maybe in a worktree.
  const runsChildren = state.kind === 'subworkflow' || state.children.length > 0;
  if (state.kind !== 'agent' && !runsChildren) return null;
  return <ForEachFields workspace={workspace} workflow={workflow} state={state} tools={tools} runsChildren={runsChildren} />;
}

function ForEachFields({ workspace, workflow, state, tools, runsChildren }: ForEachSettingsProps & { runsChildren: boolean }) {
  const update = (field: string, value: unknown) =>
    void tools.run(field, 'update_state', { state: state.id, [field]: value });
  const { invalid } = tools;
  const pythonTools = usePythonTools(workspace, workflow.id);
  const saved = parseCall(state.foreach ?? '');
  // The checkbox and the source picked here, until the saved "for each" changes.
  const [checkedHere, setCheckedHere] = useState<boolean | null>(null);
  const [pickedSource, setPickedSource] = useState<string | null>(null);
  useEffect(() => {
    setCheckedHere(null);
    setPickedSource(null);
  }, [state.foreach]);

  const checked = checkedHere ?? Boolean(state.foreach);
  const source = pickedSource ?? saved.source;
  const newSources = outputSources(workflow, state);
  const sources = [...listInputSources(workflow, state), ...newSources, ...pythonTools];
  if (source !== '' && !sources.includes(source)) sources.push(source);

  function check(on: boolean) {
    setCheckedHere(on);
    if (!on) {
      setPickedSource(null);
      if (state.foreach) update('foreach', null);
    }
  }

  function pick(picked: string) {
    setPickedSource(picked);
    if (newSources.includes(picked)) {
      const name = newInputName(state, picked);
      void tools.run('foreach', 'update_state', {
        state: state.id,
        inputs: [...(state.inputs ?? []), { name, from: picked, cond: '' }],
        foreach: inputSource(name),
      });
    } else if (picked !== '') update('foreach', isInputSource(picked) ? picked : `${picked}(${saved.args})`);
  }

  return (
    <>
      <label htmlFor="f-foreach">For each</label>
      <Field error={checked ? '' : tools.error('foreach')}>
        <input id="f-foreach" type="checkbox" checked={checked} onChange={(event) => check(event.target.checked)} />
      </Field>

      {checked && (
        <>
          <label htmlFor="f-foreach-source">Source</label>
          <Field error={tools.error('foreach')}>
            <select
              id="f-foreach-source"
              className={invalid('foreach') ? 'bad' : undefined}
              value={source}
              onChange={(event) => pick(event.target.value)}
            >
              <option value="">— Choose a source —</option>
              {sources.map((choice) => (
                <option key={choice} value={choice}>
                  {choice}
                </option>
              ))}
            </select>
          </Field>

          {source !== '' && !isInputSource(source) && !newSources.includes(source) && (
            <>
              <label htmlFor="f-foreach-args">Arguments</label>
              <Field error="">
                <SavedInput
                  id="f-foreach-args"
                  value={saved.args}
                  placeholder='e.g. "ready"'
                  onSave={(args) => update('foreach', `${source}(${args})`)}
                  invalid={invalid('foreach')}
                  onRestore={() => tools.clearError('foreach')}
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
                  className={invalid('worktree') ? 'bad' : undefined}
                  checked={state.worktree ?? false}
                  onChange={(event) => update('worktree', event.target.checked)}
                />
              </Field>
            </>
          )}

          <label htmlFor="f-max-parallel">Max in parallel</label>
          <Field error={tools.error('max_parallel')}>
            <SavedInput
              id="f-max-parallel"
              type="number"
              min={1}
              placeholder="no limit"
              value={state.max_parallel == null ? '' : String(state.max_parallel)}
              onSave={(text) => {
                // update_state checks the limit: a limit under 1 gets its error on the field.
                const limit = Number(text);
                if (text === '') update('max_parallel', null);
                else if (Number.isInteger(limit)) update('max_parallel', limit);
              }}
              invalid={invalid('max_parallel')}
              onRestore={() => tools.clearError('max_parallel')}
            />
          </Field>
        </>
      )}
    </>
  );
}
