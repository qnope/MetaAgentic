// The settings of the open workflow, shown when nothing is selected: name, default model, max iterations, mode,
// default effort.
import type { Mode, Workflow } from '../../types';
import { modelSuggestions } from '../../types';
import { EffortSelect } from '../EffortSelect';
import { Field, ModelInput, SavedInput } from '../ModelInput';
import type { PanelTools } from './SettingsTab';

interface WorkflowSettingsProps {
  workflow: Workflow;
  models: string[];
  tools: PanelTools;
}

const MODES: { value: Mode; label: string }[] = [
  { value: 'sequential', label: 'Sequential' },
  { value: 'parallel', label: 'Parallel' },
];

export function WorkflowSettings({ workflow, models, tools }: WorkflowSettingsProps) {
  const { settings } = workflow;
  const save = (field: string, value: unknown) => void tools.run(field, 'update_workflow_settings', { [field]: value });

  function rename(text: string) {
    const name = text.trim();
    if (name === '') tools.setError('name', 'The workflow name is required.');
    else void tools.run('name', 'rename_workflow', { name });
  }

  function saveMaxIterations(text: string) {
    const count = Number(text);
    if (text !== '' && Number.isInteger(count) && count >= 1) save('max_iterations', count);
  }

  return (
    <div className="grid">
      <label htmlFor="w-title">Workflow name</label>
      <Field error={tools.error('name')}>
        <SavedInput
          id="w-title"
          value={workflow.name}
          onSave={rename}
          invalid={tools.invalid('name')}
          onRestore={() => tools.clearError('name')}
        />
      </Field>

      <label htmlFor="w-model">Default model</label>
      <Field error={tools.error('default_model')}>
        <ModelInput
          id="w-model"
          value={settings.default_model}
          suggestions={modelSuggestions(models)}
          onSave={(model) => save('default_model', model)}
          invalid={tools.invalid('default_model')}
          onRestore={() => tools.clearError('default_model')}
        />
      </Field>

      <label htmlFor="w-iter">Max iterations</label>
      <Field error={tools.error('max_iterations')}>
        <SavedInput
          id="w-iter"
          type="number"
          min={1}
          value={String(settings.max_iterations)}
          onSave={saveMaxIterations}
          invalid={tools.invalid('max_iterations')}
          onRestore={() => tools.clearError('max_iterations')}
        />
      </Field>

      <label htmlFor="w-mode">Mode</label>
      <Field error={tools.error('mode')}>
        <select
          id="w-mode"
          className={tools.invalid('mode') ? 'bad' : undefined}
          value={settings.mode}
          onChange={(event) => save('mode', event.target.value)}
        >
          {MODES.map(({ value, label }) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </Field>

      <label htmlFor="w-effort">Default effort</label>
      <Field error={tools.error('default_effort')}>
        <EffortSelect
          id="w-effort"
          className={tools.invalid('default_effort') ? 'bad' : undefined}
          value={settings.default_effort}
          onChange={(effort) => save('default_effort', effort)}
        />
      </Field>
    </div>
  );
}
