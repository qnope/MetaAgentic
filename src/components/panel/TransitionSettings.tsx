// The settings of a selected transition: event, condition, source, target and "Delete transition";
// only the target for the transition of an Initial step.
import { siblingsOf } from '../../tree';
import type { Selection, State, Workflow } from '../../types';
import { ButtonError, Field, SavedInput } from '../ModelInput';
import { RichText } from '../RichText';
import type { PanelTools } from './SettingsTab';

interface TransitionSettingsProps {
  workflow: Workflow;
  /** The source state of the transition. */
  source: State;
  index: number;
  onSelect: (selection: Selection) => void;
  tools: PanelTools;
}

export function TransitionSettings({ workflow, source, index, onSelect, tools }: TransitionSettingsProps) {
  const transition = source.transitions[index];
  const update = (field: string, value: string) =>
    void tools.run(field, 'update_transition', { state: source.id, index, [field]: value });
  const target = (
    <TargetSelect id="t-target" label="Target" workflow={workflow} source={source} index={index} tools={tools} />
  );

  if (source.kind === 'initial') return <div className="grid">{target}</div>;

  async function deleteTransition() {
    if (await tools.run('delete', 'delete_transition', { state: source.id, index })) {
      onSelect({ type: 'state', id: source.id });
    }
  }

  return (
    <div className="grid">
      <label htmlFor="t-event">Event</label>
      <Field error={tools.error('event')}>
        <SavedInput
          id="t-event"
          value={transition.event}
          onSave={(event) => update('event', event.trim())}
          invalid={tools.invalid('event')}
          onRestore={() => tools.clearError('event')}
        />
      </Field>

      <label htmlFor="t-cond">Condition</label>
      <Field error={tools.error('cond')}>
        <SavedInput
          id="t-cond"
          value={transition.cond}
          placeholder="e.g. exit_code == 0"
          onSave={(cond) => update('cond', cond.trim())}
          invalid={tools.invalid('cond')}
          onRestore={() => tools.clearError('cond')}
        />
      </Field>

      <label>Source</label>
      <div style={{ paddingTop: 5 }}>
        <RichText text={`{{${source.id}}}`} states={workflow.states} selection={null} onSelect={onSelect} />
      </div>

      {target}

      <label></label>
      <div className="actions">
        <button className="btn danger" onClick={() => void deleteTransition()}>
          Delete transition
        </button>
        <ButtonError message={tools.error('delete')} />
      </div>
    </div>
  );
}

interface TargetSelectProps {
  id: string;
  label: string;
  workflow: Workflow;
  /** The source state of the transition. */
  source: State;
  index: number;
  tools: PanelTools;
}

/** The label and select of the target of a transition: a sibling of its source, never the Initial step. */
export function TargetSelect({ id, label, workflow, source, index, tools }: TargetSelectProps) {
  const targets = siblingsOf(workflow.states, source.id).filter((sibling) => sibling.kind !== 'initial');
  return (
    <>
      <label htmlFor={id}>{label}</label>
      <Field error={tools.error('target')}>
        <select
          id={id}
          className={tools.invalid('target') ? 'bad' : undefined}
          value={source.transitions[index]?.target ?? ''}
          onChange={(event) =>
            void tools.run('target', 'update_transition', { state: source.id, index, target: event.target.value })
          }
        >
          {targets.map((sibling) => (
            <option key={sibling.id} value={sibling.id}>
              {sibling.name}
            </option>
          ))}
        </select>
      </Field>
    </>
  );
}
