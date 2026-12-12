// The TypeScript mirror of the JSON model of `src-tauri/crates/model/src/workflow.rs`.
// Optional fields are null when absent.

export interface Workspace {
  id: string;
  name: string;
}

export type Mode = 'sequential' | 'parallel';

/** The reasoning efforts an agent state, or the workflow, can be given. */
export const EFFORTS = ['minimal', 'low', 'medium', 'high', 'max'] as const;

export type Effort = (typeof EFFORTS)[number];

export interface WorkflowSettings {
  /** The model given to each new agent state; `inherit` for the model of the session that runs it. */
  default_model: string;
  max_iterations: number;
  mode: Mode;
  /** The effort of the agent states that have none of their own; null for the effort of the LLM. */
  default_effort: Effort | null;
}

/** The model that takes the model of the nearest ancestor state with another model, else the default model. */
export const INHERIT = 'inherit';

/** The model suggestions of a model field: `inherit` first, then the other models. */
export const modelSuggestions = (models: string[]): string[] => [INHERIT, ...models.filter((model) => model !== INHERIT)];

export type ScriptLanguage = 'bash' | 'powershell' | 'python';

export type StateKind = 'initial' | 'agent' | 'box' | 'human' | 'subworkflow' | 'script' | 'final';

export interface Position {
  x: number;
  y: number;
}

export interface Transition {
  /** Empty for the transition of an Initial step. */
  event: string;
  /** The id of a sibling of the source state. */
  target: string;
  /** The guard condition, empty when there is none. */
  cond: string;
}

/** A workflow of any workspace, by ids. */
export interface WorkflowRef {
  workspace: string;
  workflow: string;
}

/** The types of a value output. */
export const OUTPUT_TYPES = ['text', 'json', 'list'] as const;

export type OutputType = (typeof OUTPUT_TYPES)[number];

/** An output a state produces: a value written with `run_output`, or a file at a path. */
export interface Output {
  /** Unique among the outputs of its state. */
  name: string;
  kind: 'value' | 'file' | 'files';
  /** The type of a value output. */
  type?: OutputType;
  /** The path of a file output, or of a files output (which must contain `{N}`): `~`, `{run}` and `{item}` are replaced; relative to the working folder of the run. */
  path?: string;
}

/** An input a state consumes: an output of another state, as `state.output`, maybe under a condition. */
export interface Input {
  name: string;
  from: string;
  /** The condition the state waits for, empty when there is none. */
  cond: string;
}

/** The result a run gets when it reaches a Final step. */
export type FinalResult = 'done' | 'failed';

/** An output of a workflow, exposed to the parent of a sub-workflow: an output of one of its states. */
export interface WorkflowOutput {
  name: string;
  from: string;
}

/** A step of a level. A state with children is a box that holds a level of its own. */
export interface State {
  /** Unique in the whole workflow, at every depth. */
  id: string;
  name: string;
  kind: StateKind;
  /** Relative to the box of the parent state, or to the canvas for the top level. */
  position: Position;
  model: string | null;
  tools: string[];
  max_turns: number | null;
  /** The reasoning effort of an agent state; null for the default effort of the workflow. */
  effort: Effort | null;
  /** The system prompt. */
  prompt: string;
  subworkflow: WorkflowRef | null;
  /**
   * The call `function(arguments)` whose items each run a branch of an agent state, or a child run of a sub-workflow
   * state or of a box; absent or null for none.
   */
  foreach?: string | null;
  /** True when each child run of the "for each" call works in its own git worktree; absent means false. */
  worktree?: boolean;
  /** The language of a script step; absent for the other kinds and in older files. */
  language?: ScriptLanguage;
  /** The code of a script step; absent in older files. */
  script?: string;
  /** The inputs the state consumes; absent in older files. */
  inputs?: Input[];
  /** The outputs the state produces; absent in older files. */
  outputs?: Output[];
  /** The most child runs of the "for each" open at the same time; absent or null for no limit. */
  max_parallel?: number | null;
  /** The result of a Final step; absent means `done`. */
  result?: FinalResult;
  /** The outgoing transitions, each to a sibling. */
  transitions: Transition[];
  /** The level inside this state: its Initial step, its other states and its Final steps. */
  children: State[];
  collapsed: boolean;
}

export type Role = 'user' | 'assistant' | 'error';

export interface Message {
  role: Role;
  text: string;
}

/** The root node of a graph of states. */
export interface Workflow {
  /** Stable slug: the name of its file, kept on a rename. */
  id: string;
  name: string;
  /** Time of the last change, in milliseconds since the Unix epoch. */
  updated: number;
  settings: WorkflowSettings;
  /** The states of the top level. */
  states: State[];
  /** The outputs exposed to a parent workflow; absent in older files. */
  outputs?: WorkflowOutput[];
  messages: Message[];
}

/** The selected element: a state at any depth, a transition (its source state and index), or nothing. */
export type Selection =
  | { type: 'state'; id: string }
  | { type: 'transition'; from: string; idx: number }
  | null;

/** The payload of the event `workflow-changed`. */
export interface WorkflowChanged {
  workspace: string;
  workflow: string;
}
