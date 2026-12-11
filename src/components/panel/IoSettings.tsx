// The section "Inputs and outputs" of the settings of a state: its outputs (name, kind, type or path) and its inputs
// (name, `from` and condition), each editable and removable, and the rows that add one. Each change saves the whole
// list with `update_state`.
import { useId, useState } from 'react';
import type { Input, Output, OutputType, State, Workflow } from '../../types';
import { OUTPUT_TYPES } from '../../types';
import { ButtonError, SavedInput } from '../ModelInput';
import type { PanelTools } from './SettingsTab';

interface IoSettingsProps {
  workflow: Workflow;
  state: State;
  tools: PanelTools;
}

type OutputKind = Output['kind'];

/** The path of a new file output, `<name>.md`, or of a files output, `<name>_{N}.md`. */
const defaultPath = (name: string, kind: OutputKind) => (kind === 'files' ? `${name}_{N}.md` : `${name}.md`);

/** The output as `update_state` takes it: a type for a value output, a path for a file output. */
function outputOf(name: string, kind: OutputKind, type: OutputType | undefined, path: string | undefined): Output {
  return kind === 'value' ? { name, kind, type: type ?? 'text' } : { name, kind, path: path || defaultPath(name, kind) };
}

const clean = (output: Output) => outputOf(output.name, output.kind, output.type, output.path);

/** Every state of the workflow, at every depth. */
const allStates = (states: State[]): State[] => states.flatMap((state) => [state, ...allStates(state.children)]);

/** The outputs of the other states of the workflow, as `state.output`. */
function outputChoices(workflow: Workflow, state: State): string[] {
  return allStates(workflow.states)
    .filter((other) => other.id !== state.id)
    .flatMap((other) => (other.outputs ?? []).map((output) => `${other.id}.${output.name}`));
}

export function IoSettings({ workflow, state, tools }: IoSettingsProps) {
  const outputs = (state.outputs ?? []).map(clean);
  const inputs = state.inputs ?? [];
  const fromListId = useId();

  const saveOutputs = (next: Output[]) => tools.run('outputs', 'update_state', { state: state.id, outputs: next });
  const saveInputs = (next: Input[]) => tools.run('inputs', 'update_state', { state: state.id, inputs: next });
  const replace = <T,>(list: T[], index: number, item: T) => list.map((old, i) => (i === index ? item : old));
  const without = <T,>(list: T[], index: number) => list.filter((_, i) => i !== index);

  return (
    <section className="io" aria-label="Inputs and outputs">
      <div className="io-group">
        <span className="io-head">Outputs</span>
        {outputs.map((output, index) => (
          <OutputRow
            key={index}
            output={output}
            invalid={tools.invalid('outputs')}
            onChange={(next) => void saveOutputs(replace(outputs, index, next))}
            onRemove={() => void saveOutputs(without(outputs, index))}
          />
        ))}
        {outputs.length === 0 && <span className="muted">None</span>}
        <NewOutput onAdd={(output) => saveOutputs([...outputs, output])} />
        <ButtonError message={tools.error('outputs')} />
      </div>

      <div className="io-group">
        <span className="io-head">Inputs</span>
        {inputs.map((input, index) => (
          <InputRow
            key={index}
            input={input}
            fromListId={fromListId}
            onChange={(next) => void saveInputs(replace(inputs, index, next))}
            onRemove={() => void saveInputs(without(inputs, index))}
          />
        ))}
        {inputs.length === 0 && <span className="muted">None</span>}
        <NewInput fromListId={fromListId} onAdd={(input) => saveInputs([...inputs, input])} />
        <ButtonError message={tools.error('inputs')} />
      </div>

      <datalist id={fromListId}>
        {outputChoices(workflow, state).map((choice) => (
          <option key={choice} value={choice} />
        ))}
      </datalist>
    </section>
  );
}

function KindSelect({
  label,
  value,
  onChange,
}: {
  label: string;
  value: OutputKind;
  onChange: (kind: OutputKind) => void;
}) {
  return (
    <select aria-label={label} value={value} onChange={(event) => onChange(event.target.value as OutputKind)}>
      <option value="value">value</option>
      <option value="file">file</option>
      <option value="files">files</option>
    </select>
  );
}

function TypeSelect({
  label,
  value,
  onChange,
}: {
  label: string;
  value: OutputType;
  onChange: (type: OutputType) => void;
}) {
  return (
    <select aria-label={label} value={value} onChange={(event) => onChange(event.target.value as OutputType)}>
      {OUTPUT_TYPES.map((type) => (
        <option key={type} value={type}>
          {type}
        </option>
      ))}
    </select>
  );
}

function RemoveButton({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button className="x" aria-label={label} title="Remove" onClick={onClick}>
      ×
    </button>
  );
}

interface OutputRowProps {
  output: Output;
  invalid: boolean;
  onChange: (output: Output) => void;
  onRemove: () => void;
}

/** An output of the state: each committed change saves it. */
function OutputRow({ output, invalid, onChange, onRemove }: OutputRowProps) {
  const of = `of the output ${output.name}`;
  /** Changes with each kind change, so that the path field drops a refused draft and shows the saved path. */
  const [kindChanges, setKindChanges] = useState(0);
  return (
    <div className="tr io-row">
      <SavedInput aria-label={`Name ${of}`} value={output.name} onSave={(name) => onChange({ ...output, name })} />
      <KindSelect
        label={`Kind ${of}`}
        value={output.kind}
        onChange={(kind) => {
          setKindChanges((count) => count + 1);
          onChange(outputOf(output.name, kind, undefined, undefined));
        }}
      />
      {output.kind === 'value' ? (
        <TypeSelect
          label={`Type ${of}`}
          value={output.type ?? 'text'}
          onChange={(type) => onChange({ ...output, type })}
        />
      ) : (
        <SavedInput
          key={kindChanges}
          aria-label={`Path ${of}`}
          value={output.path ?? ''}
          invalid={invalid}
          onSave={(path) => onChange({ ...output, path })}
        />
      )}
      <RemoveButton label={`Remove the output ${output.name}`} onClick={onRemove} />
    </div>
  );
}

/** The row that adds an output; it is emptied once the output is saved. */
function NewOutput({ onAdd }: { onAdd: (output: Output) => Promise<boolean> }) {
  const [name, setName] = useState('');
  const [kind, setKind] = useState<OutputKind>('value');
  const [type, setType] = useState<OutputType>('text');
  const [path, setPath] = useState<string | null>(null);

  async function add() {
    if (await onAdd(outputOf(name.trim(), kind, type, path?.trim()))) {
      setName('');
      setPath(null);
    }
  }

  return (
    <div className="tr io-row">
      <input
        type="text"
        aria-label="Name of the new output"
        placeholder="name"
        value={name}
        onChange={(event) => setName(event.target.value)}
      />
      <KindSelect label="Kind of the new output" value={kind} onChange={setKind} />
      {kind === 'value' ? (
        <TypeSelect label="Type of the new output" value={type} onChange={setType} />
      ) : (
        <input
          type="text"
          aria-label="Path of the new output"
          placeholder="~/work/{run}/name.md"
          value={path ?? (kind === 'files' ? defaultPath(name.trim(), kind) : '')}
          onChange={(event) => setPath(event.target.value)}
        />
      )}
      <button className="btn" disabled={name.trim() === ''} onClick={() => void add()}>
        Add an output
      </button>
    </div>
  );
}

interface InputRowProps {
  input: Input;
  fromListId: string;
  onChange: (input: Input) => void;
  onRemove: () => void;
}

/** An input of the state: each committed change saves it. */
function InputRow({ input, fromListId, onChange, onRemove }: InputRowProps) {
  const of = `of the input ${input.name}`;
  return (
    <div className="tr io-row">
      <SavedInput aria-label={`Name ${of}`} value={input.name} onSave={(name) => onChange({ ...input, name })} />
      <SavedInput
        aria-label={`From ${of}`}
        list={fromListId}
        value={input.from}
        onSave={(from) => onChange({ ...input, from: from.trim() })}
      />
      <SavedInput
        aria-label={`Condition ${of}`}
        placeholder="no condition"
        value={input.cond}
        onSave={(cond) => onChange({ ...input, cond: cond.trim() })}
      />
      <RemoveButton label={`Remove the input ${input.name}`} onClick={onRemove} />
    </div>
  );
}

/** The row that adds an input; it is emptied once the input is saved. */
function NewInput({ fromListId, onAdd }: { fromListId: string; onAdd: (input: Input) => Promise<boolean> }) {
  const [name, setName] = useState('');
  const [from, setFrom] = useState('');
  const [cond, setCond] = useState('');

  async function add() {
    if (await onAdd({ name: name.trim(), from: from.trim(), cond: cond.trim() })) {
      setName('');
      setFrom('');
      setCond('');
    }
  }

  return (
    <div className="tr io-row">
      <input
        type="text"
        aria-label="Name of the new input"
        placeholder="name"
        value={name}
        onChange={(event) => setName(event.target.value)}
      />
      <input
        type="text"
        aria-label="From of the new input"
        placeholder="state.output"
        list={fromListId}
        value={from}
        onChange={(event) => setFrom(event.target.value)}
      />
      <input
        type="text"
        aria-label="Condition of the new input"
        placeholder="condition, e.g. ready(item)"
        value={cond}
        onChange={(event) => setCond(event.target.value)}
      />
      <button className="btn" disabled={name.trim() === '' || from.trim() === ''} onClick={() => void add()}>
        Add an input
      </button>
    </div>
  );
}
