export type ScriptLanguage = 'bash' | 'powershell' | 'python';

export interface LibraryCall {
  name: string;
  description: string;
  /** Arguments of the shell command (after the function name). */
  args: string;
  /** Python expression that calls the function. */
  python: string;
}

const P = 'create_or_get_project("<name>")';

/** The functions of AgenticProject that a script can call. */
export const LIBRARY_CALLS: LibraryCall[] = [
  {
    name: 'create_or_get_project',
    description: 'Creates the project, or finds it when it exists.',
    args: '<name>',
    python: P,
  },
  {
    name: 'specification',
    description: 'Reads the specification of the project.',
    args: '<project>',
    python: `${P}.specification`,
  },
  {
    name: 'create_specification',
    description: 'Creates the specification of the project.',
    args: '<project> <content>',
    python: `${P}.create_specification("<content>")`,
  },
  {
    name: 'approve_specification',
    description: 'Approves the specification of the project.',
    args: '<project>',
    python: `${P}.approve_specification()`,
  },
  {
    name: 'create_task',
    description: 'Creates a task, with the tasks it depends on.',
    args: '<project> <content> [--depends <N>]... [--name <name>]',
    python: `${P}.create_task("<content>", depends_on=[])`,
  },
  {
    name: 'tasks',
    description: 'Lists every task of the project.',
    args: '<project>',
    python: `${P}.tasks`,
  },
  {
    name: 'available_tasks',
    description: 'Lists the tasks that can start now.',
    args: '<project>',
    python: `${P}.available_tasks`,
  },
  {
    name: 'change_state',
    description: 'Changes the state of a task.',
    args: '<project> <N> <state>',
    python: `${P}.change_state(<N>, "<state>")`,
  },
  {
    name: 'mark_as_done',
    description: 'Marks a task as done.',
    args: '<project> <N>',
    python: `${P}.mark_as_done(<N>)`,
  },
];

/** The text to insert for a function, in the language of the script. */
export function snippet(name: string, language: ScriptLanguage): string {
  const call = LIBRARY_CALLS.find((c) => c.name === name);
  if (!call) throw new Error(`Unknown function: ${name}`);
  if (language === 'python') return call.python;
  const runner = language === 'bash' ? '"$METAAGENTIC_RUNNER"' : '$env:METAAGENTIC_RUNNER';
  return `python3 ${runner} project ${call.name} ${call.args}`;
}

/** Inserts a snippet at the cursor; returns the new text and the cursor after it. */
export function insertAt(
  text: string,
  cursor: number,
  insert: string,
): { text: string; cursor: number } {
  return {
    text: text.slice(0, cursor) + insert + text.slice(cursor),
    cursor: cursor + insert.length,
  };
}
