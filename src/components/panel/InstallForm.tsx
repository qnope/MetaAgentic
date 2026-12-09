// The "Install" form of the MCP tab: writes the open workflow into a project folder as a Claude Code or Cursor
// skill, its agents and its MCP server, with the command `install_workflow`, then lists the written files.
import { invoke } from '@tauri-apps/api/core';
import { useState } from 'react';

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

/** The files written by the last install, or its error. */
type Outcome = { files: string[] } | { error: string } | null;

export function InstallForm({ workspace, workflow }: InstallFormProps) {
  const [target, setTarget] = useState<Target>('claude');
  const [folder, setFolder] = useState('');
  const [outcome, setOutcome] = useState<Outcome>(null);
  const [installing, setInstalling] = useState(false);

  function install() {
    setInstalling(true);
    invoke<string[]>('install_workflow', { workspace, workflow, target, folder: folder.trim() })
      .then(
        (files) => setOutcome({ files }),
        (error) => setOutcome({ error: error instanceof Error ? error.message : String(error) }),
      )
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
    </div>
  );
}
