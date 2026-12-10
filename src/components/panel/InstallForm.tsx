// The "Install" form of the MCP tab: writes the open workflow into a project folder as a Claude Code or Cursor
// skill, its agents and its MCP server, with the command `install_workflow`, then lists the written files and
// the warnings of the settings that the client cannot apply.
import { useState } from 'react';
import { installWorkflow, type InstallResult } from '../../api';

interface InstallFormProps {
  /** The id of the workspace of the workflow. */
  workspace: string;
  /** The id of the workflow. */
  workflow: string;
}

type Target = 'claude' | 'cursor';

const TARGETS: { value: Target; label: string }[] = [
  { value: 'claude', label: 'Claude Code' },
  { value: 'cursor', label: 'Cursor' },
];

/** The files and warnings of the last install, or its error. */
type Outcome = InstallResult | { error: string } | null;

export function InstallForm({ workspace, workflow }: InstallFormProps) {
  const [target, setTarget] = useState<Target>('claude');
  const [folder, setFolder] = useState('');
  const [outcome, setOutcome] = useState<Outcome>(null);
  const [installing, setInstalling] = useState(false);

  function install() {
    setInstalling(true);
    installWorkflow(workspace, workflow, target, folder.trim())
      .then(setOutcome, (error: Error) => setOutcome({ error: error.message }))
      .finally(() => setInstalling(false));
  }

  return (
    <div className="install">
      <div className="grid">
        <label htmlFor="install-target">Client</label>
        <select id="install-target" value={target} onChange={(event) => setTarget(event.target.value as Target)}>
          {TARGETS.map(({ value, label }) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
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
      {outcome && 'warnings' in outcome && outcome.warnings.length > 0 && (
        <ul className="install-warnings">
          {outcome.warnings.map((warning) => (
            <li key={warning}>{warning}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
