// The MCP tab: the `mcpServers` JSON that starts the workflow server for the open workflow, with a "Copy" button,
// and the "Install" form that writes the workflow into a project.
import { invoke } from '@tauri-apps/api/core';
import { useEffect, useState } from 'react';
import { InstallForm } from './InstallForm';

interface McpTabProps {
  /** The id of the workspace of the workflow. */
  workspace: string;
  /** The id of the workflow. */
  workflow: string;
}

/** The config shown in the tab, or the error of the command `mcp_config`. */
type Loaded = { json: string } | { error: string } | null;

export function McpTab({ workspace, workflow }: McpTabProps) {
  const [loaded, setLoaded] = useState<Loaded>(null);

  useEffect(() => {
    let current = true;
    setLoaded(null);
    invoke<unknown>('mcp_config', { workspace, workflow }).then(
      (config) => current && setLoaded({ json: JSON.stringify(config, null, 2) }),
      (error) => current && setLoaded({ error: error instanceof Error ? error.message : String(error) }),
    );
    return () => {
      current = false;
    };
  }, [workspace, workflow]);

  const install = <InstallForm workspace={workspace} workflow={workflow} />;
  if (loaded && 'error' in loaded)
    return (
      <div className="mcp">
        <div className="err">{loaded.error}</div>
        {install}
      </div>
    );
  const json = loaded?.json ?? '';
  return (
    <div className="mcp">
      <button type="button" className="btn" disabled={!json} onClick={() => void navigator.clipboard.writeText(json)}>
        Copy
      </button>
      <pre className="scxml">{json}</pre>
      {install}
    </div>
  );
}
