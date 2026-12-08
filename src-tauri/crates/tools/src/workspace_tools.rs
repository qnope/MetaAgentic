//! The tools on workspaces: `list_workspaces`, `create_workspace`, `rename_workspace`, `delete_workspace`.

use std::fs;

use model::{Store, Workspace};
use serde_json::json;

use crate::dependencies::check_unused;
use crate::{ToolResult, file_error, required_name, same_name, to_json, unique_slug};

/// Every workspace as `{id, name, workflows}`, each workflow with all its fields.
pub fn list_workspaces(store: &Store) -> ToolResult {
    let workspaces = store
        .load()
        .workspaces
        .into_iter()
        .map(|loaded| json!({"id": loaded.workspace.id, "name": loaded.workspace.name, "workflows": loaded.workflows}))
        .collect();
    Ok(serde_json::Value::Array(workspaces))
}

/// A new empty workspace named `name`, in a folder named after it.
pub fn create_workspace(store: &Store, name: &str) -> ToolResult {
    let name = free_name(store, name, None)?;
    let id = unique_slug(name, "workspace", |candidate| {
        store.workspace_folder(candidate).exists()
    });
    let workspace = Workspace {
        id,
        name: name.to_string(),
    };
    store
        .save_workspace(&workspace)
        .map_err(|error| error.to_string())?;
    to_json(&workspace)
}

/// The workspace renamed; its id and folder do not change.
pub fn rename_workspace(store: &Store, workspace_id: &str, name: &str) -> ToolResult {
    let mut workspace = load_workspace(store, workspace_id)?;
    workspace.name = free_name(store, name, Some(workspace_id))?.to_string();
    store
        .save_workspace(&workspace)
        .map_err(|error| error.to_string())?;
    to_json(&workspace)
}

/// The folder of the workspace removed with all its workflows, unless a workflow of another workspace
/// references one of them.
pub fn delete_workspace(store: &Store, workspace_id: &str) -> ToolResult {
    load_workspace(store, workspace_id)?;
    check_unused(
        store,
        |used| used.workspace == workspace_id,
        |user| user.workspace != workspace_id,
    )?;
    let folder = store.workspace_folder(workspace_id);
    fs::remove_dir_all(&folder).map_err(|error| file_error(&folder, error))?;
    Ok(json!({"deleted": workspace_id}))
}

pub(crate) fn load_workspace(store: &Store, workspace_id: &str) -> Result<Workspace, String> {
    let file = store.workspace_file(workspace_id);
    let text =
        fs::read_to_string(&file).map_err(|_| "This workspace does not exist.".to_string())?;
    serde_json::from_str(&text).map_err(|error| file_error(&file, error))
}

/// The name, trimmed, when no workspace but `renamed` has it already, in any case.
fn free_name<'name>(
    store: &Store,
    name: &'name str,
    renamed: Option<&str>,
) -> Result<&'name str, String> {
    let name = required_name(name)?;
    let used = store.load().workspaces.iter().any(|loaded| {
        Some(loaded.workspace.id.as_str()) != renamed && same_name(&loaded.workspace.name, name)
    });
    if used {
        return Err(format!(r#"A workspace named "{name}" already exists."#));
    }
    Ok(name)
}
