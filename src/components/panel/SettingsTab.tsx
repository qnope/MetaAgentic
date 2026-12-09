// The "Settings" tab of the panel: the settings of the workflow, or of the selected element.
// Every change goes through a tool; a tool error is shown under its field, or next to its button, until a change
// succeeds.
import { useRef, useState } from 'react';
import { callTool } from '../../api';
import { findState } from '../../tree';
import type { Selection, Workflow } from '../../types';
import { InitialSettings } from './InitialSettings';
import { StateSettings } from './StateSettings';
import { TransitionSettings } from './TransitionSettings';
import { WorkflowSettings } from './WorkflowSettings';

/** A workflow a sub-workflow state can reference, listed by workspace. */
export interface WorkspaceChoice {
  id: string;
  name: string;
  workflows: { id: string; name: string }[];
}

export interface SettingsTabProps {
  /** The id of the workspace of the open workflow. */
  workspace: string;
  workflow: Workflow;
  selection: Selection;
  onSelect: (selection: Selection) => void;
  /** Every workspace with its workflows, for the select of a sub-workflow state. */
  workspaces: WorkspaceChoice[];
  /** The model suggestions of the model inputs. */
  models: string[];
}

/** The tool calls of the settings forms and their errors, by field. */
export interface PanelTools {
  /**
   * Calls `tool` on the open workflow with `args`; resolves with true on success. An error is shown under
   * `field` (a field, or a button) until a call succeeds; only the latest call of a field sets its error.
   */
  run: (field: string, tool: string, args: Record<string, unknown>) => Promise<boolean>;
  /** The error of a field, or ''. */
  error: (field: string) => string;
  /** True when the field has an error. */
  invalid: (field: string) => boolean;
  /** Shows an error found before any call, such as a required field left empty. */
  setError: (field: string, message: string) => void;
  /** Clears the error of a field that holds its saved value again. */
  clearError: (field: string) => void;
}

const selectionKey = (selection: Selection) =>
  selection === null ? '' : selection.type === 'state' ? selection.id : `${selection.from}#${selection.idx}`;

export function SettingsTab(props: SettingsTabProps) {
  // A new element starts with no error.
  return <SettingsForm key={`${props.workflow.id}/${selectionKey(props.selection)}`} {...props} />;
}

function SettingsForm({ workspace, workflow, selection, onSelect, workspaces, models }: SettingsTabProps) {
  const tools = usePanelTools(workspace, workflow.id);

  return <div className="settings">{settingsOf()}</div>;

  function settingsOf() {
    if (selection === null) {
      return <WorkflowSettings workflow={workflow} models={models} tools={tools} />;
    }
    if (selection.type === 'transition') {
      const source = findState(workflow.states, selection.from);
      if (source?.transitions[selection.idx] === undefined) return null;
      return (
        <TransitionSettings
          workflow={workflow}
          source={source}
          index={selection.idx}
          onSelect={onSelect}
          tools={tools}
        />
      );
    }
    const state = findState(workflow.states, selection.id);
    if (state === null) return null;
    if (state.kind === 'initial') {
      return <InitialSettings workflow={workflow} state={state} tools={tools} />;
    }
    return (
      <StateSettings
        workspace={workspace}
        workflow={workflow}
        state={state}
        onSelect={onSelect}
        workspaces={workspaces}
        models={models}
        tools={tools}
      />
    );
  }
}

function usePanelTools(workspace: string, workflow: string): PanelTools {
  const [errors, setErrors] = useState<Record<string, string>>({});
  const lastCall = useRef(new Map<string, number>());

  const showError = (field: string, message: string) => setErrors((all) => ({ ...all, [field]: message }));

  /** A new call of `field`: the results of its former calls no longer count. */
  function nextCall(field: string) {
    const call = (lastCall.current.get(field) ?? 0) + 1;
    lastCall.current.set(field, call);
    return call;
  }

  function setError(field: string, message: string) {
    nextCall(field);
    showError(field, message);
  }

  async function run(field: string, tool: string, args: Record<string, unknown>) {
    const call = nextCall(field);
    try {
      await callTool(tool, { workspace, workflow, ...args });
    } catch (error) {
      if (lastCall.current.get(field) === call) {
        showError(field, error instanceof Error ? error.message : String(error));
      }
      return false;
    }
    // The change went through: the errors of the former changes are gone.
    setErrors({});
    return true;
  }

  const error = (field: string) => errors[field] ?? '';
  return { run, setError, clearError: (field) => setError(field, ''), error, invalid: (field) => error(field) !== '' };
}
