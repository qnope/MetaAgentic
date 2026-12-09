//! The `mcpServers` JSON that starts the workflow server `mcp-servers/workflow/server.py` for one workflow, to
//! paste in the MCP settings of Claude Code or Cursor.

use std::path::{Path, PathBuf};

use model::Store;
use serde_json::{Value, json};

/// The server script `mcp-servers/workflow/server.py` of the repository.
pub fn server_path() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("..")
        .join("mcp-servers")
        .join("workflow")
        .join("server.py")
}

/// `{"mcpServers": {<workflow id>: {"command": "python3", "args": [<server>, <workflow file>]}}}`, both paths
/// absolute; an error that names the workflow when its file does not exist.
pub fn mcp_config(
    store: &Store,
    server: &Path,
    workspace_id: &str,
    workflow_id: &str,
) -> Result<Value, String> {
    let workflow_file = store.workflow_file(workspace_id, workflow_id);
    if !workflow_file.is_file() {
        return Err(format!(
            "The workflow {workflow_id} does not exist in the workspace {workspace_id}"
        ));
    }
    Ok(json!({
        "mcpServers": {
            workflow_id: {
                "command": "python3",
                "args": [absolute(server)?, absolute(&workflow_file)?],
            }
        }
    }))
}

/// `path` canonicalized when it exists, else made absolute from the current folder.
fn absolute(path: &Path) -> Result<String, String> {
    let absolute = match path.canonicalize() {
        Ok(canonical) => canonical,
        Err(_) => {
            std::path::absolute(path).map_err(|error| format!("{}: {error}", path.display()))?
        }
    };
    Ok(absolute.display().to_string())
}
