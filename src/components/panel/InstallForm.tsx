// The "Install" form of the MCP tab: copies the Python runner and the open workflow into a project folder with
// the command `install_workflow`, then lists the written files and the command that runs the workflow.
import { useState } from 'react';
import { installWorkflow, type InstallResult } from '../../api';

interface InstallFormProps {
  /** The id of the workspace of the workflow. */
  workspace: string;
  /** The id of the workflow. */
  workflow: string;
}

/** The files and warnings of the last install, or its error. */
type Outcome = InstallResult | { error: string } | null;

/** The command that runs the installed workflow, from the project folder. */
function runCommand(workflow: string): string {
  const copy = `.metaagentic/${workflow}`;
  return `python3 ${copy}/execute_workflow.py ${copy}/${workflow}.json --client claude`;
}

export function InstallForm({ workspace, workflow }: InstallFormProps) {
  const [folder, setFolder] = useState('');
  const [outcome, setOutcome] = useState<Outcome>(null);
  const [installing, setInstalling] = useState(false);

  function install() {
    setInstalling(true);
    installWorkflow(workspace, workflow, folder.trim())
      .then(setOutcome, (error: Error) => setOutcome({ error: error.message }))
      .finally(() => setInstalling(false));
  }

  return (
    <div className="install">
      <div className="grid">
        <label htmlFor="install-folder">Project folder</label>
        <input id="install-folder" type="text" value={folder} onChange={(event) => setFolder(event.target.value)} />
      </div>
      <div className="actions">
        <button type="button" className="btn primary" disabled={folder.trim() === '' || installing} onClick={install}>
          Install
        </button>
      </div>
      {outcome && 'error' in outcome && <div className="err">{outcome.error}</div>}
      {outcome && 'files' in outcome && (
        <ul className="installed">
          {outcome.files.map((file) => (
            <li key={file}>{file}</li>
          ))}
        </ul>
      )}
      {outcome && 'files' in outcome && <pre className="install-command">{runCommand(workflow)}</pre>}
    </div>
  );
}
