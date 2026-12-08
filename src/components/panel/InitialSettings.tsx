// The settings of a selected Initial step: only the "First step", the target of its one transition.
import type { State, Workflow } from '../../types';
import type { PanelTools } from './SettingsTab';
import { TargetSelect } from './TransitionSettings';

interface InitialSettingsProps {
  workflow: Workflow;
  /** The Initial step. */
  state: State;
  tools: PanelTools;
}

export function InitialSettings({ workflow, state, tools }: InitialSettingsProps) {
  return (
    <div className="grid">
      <TargetSelect id="f-first" label="First step" workflow={workflow} source={state} index={0} tools={tools} />
    </div>
  );
}
