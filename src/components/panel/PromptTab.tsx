// The "System prompt" tab of the panel: the prompt of the selected agent, tool or human state.
import { useEffect, useState } from 'react';
import { callTool } from '../../api';
import { findState } from '../../tree';
import type { Selection, State, StateKind, Workflow } from '../../types';

interface PromptTabProps {
  /** The id of the workspace of the open workflow. */
  workspace: string;
  workflow: Workflow;
  selection: Selection;
}

/** The message shown when no state is selected. */
const SELECT_A_STATE = 'Select an agent in the graph or in “Element” to write its system prompt.';

/** The message shown instead of the prompt for the kinds of state that have none. */
const NO_PROMPT: Partial<Record<StateKind, string>> = {
  initial: 'An initial state has no system prompt.',
  final: 'A final state has no system prompt.',
  subworkflow: 'A sub-workflow state has no system prompt.',
};

export function PromptTab({ workspace, workflow, selection }: PromptTabProps) {
  if (selection === null) {
    return <Muted text={SELECT_A_STATE} />;
  }
  if (selection.type === 'transition') {
    return <Muted text="A transition has no system prompt." />;
  }
  const state = findState(workflow.states, selection.id);
  if (state === null) {
    return <Muted text={SELECT_A_STATE} />;
  }
  const noPrompt = NO_PROMPT[state.kind];
  if (noPrompt !== undefined) {
    return <Muted text={noPrompt} />;
  }
  return <PromptEditor key={state.id} workspace={workspace} workflow={workflow.id} state={state} />;
}

function Muted({ text }: { text: string }) {
  return <div className="muted">{text}</div>;
}

interface PromptEditorProps {
  workspace: string;
  workflow: string;
  state: State;
}

/** The textarea of the prompt: each change is saved with `update_state`. */
function PromptEditor({ workspace, workflow, state }: PromptEditorProps) {
  const [prompt, setPrompt] = useState(state.prompt);

  useEffect(() => setPrompt(state.prompt), [state.prompt]);

  function change(text: string) {
    setPrompt(text);
    void callTool('update_state', { workspace, workflow, state: state.id, prompt: text });
  }

  return (
    <div className="prompt-wrap">
      <div className="meta">
        <span>
          System prompt of <b style={{ color: '#fff' }}>{state.name}</b>
          {state.model !== null && ` (${state.model})`}
        </span>
        <span>{prompt.length} characters</span>
      </div>
      <textarea
        className="prompt"
        placeholder={state.kind === 'human' ? 'Message shown to the person who validates…' : 'You are…'}
        value={prompt}
        onChange={(event) => change(event.target.value)}
      />
    </div>
  );
}
