// The "Allowed tools" checkboxes of a state: the built-in tools, the progress tools of the workflow server,
// the Python tools of the workflow, then the tools of the state that are in none of these lists any more.
import { useEffect, useState } from 'react';
import { callTool } from '../../api';

const BUILT_IN_TOOLS = ['Read', 'Write', 'Edit', 'Bash', 'WebSearch', 'Git'];

const PROGRESS_TOOLS = ['run_start', 'run_event', 'run_status', 'run_next', 'run_branch_done', 'run_cancel', 'run_input', 'run_output'];

interface ToolChecklistProps {
  workspace: string;
  workflow: string;
  /** The tools of the state. */
  tools: string[];
  /** Called with the new tools of the state when a box is checked or unchecked. */
  onChange: (tools: string[]) => void;
}

export function ToolChecklist({ workspace, workflow, tools, onChange }: ToolChecklistProps) {
  const [pythonTools, setPythonTools] = useState<string[]>([]);

  useEffect(() => {
    let current = true;
    setPythonTools([]);
    callTool<string[]>('list_python_tools', { workspace, workflow }).then(
      (names) => current && setPythonTools(names),
      () => {},
    );
    return () => {
      current = false;
    };
  }, [workspace, workflow]);

  const listed = [...BUILT_IN_TOOLS, ...PROGRESS_TOOLS, ...pythonTools];
  const shown = [...listed, ...tools.filter((tool) => !listed.includes(tool))];

  function toggle(tool: string, checked: boolean) {
    onChange(checked ? [...tools, tool] : tools.filter((name) => name !== tool));
  }

  return (
    <div className="tools">
      {shown.map((tool) => (
        <label key={tool}>
          <input
            type="checkbox"
            checked={tools.includes(tool)}
            onChange={(event) => toggle(tool, event.target.checked)}
          />
          {tool}
        </label>
      ))}
    </div>
  );
}
