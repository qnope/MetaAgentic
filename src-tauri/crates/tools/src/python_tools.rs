//! The tools on the Python tools file of a workflow, `<workspace folder>/<workflow id>.py`:
//! `read_python_tools`, `write_python_tools`, `list_python_tools`.

use std::fs;
use std::io::ErrorKind;
use std::path::PathBuf;

use model::Store;
use serde_json::{Value, json};

use crate::dependencies::{runners_of, workflow_ref};
use crate::workflow_tools::load_workflow;
use crate::workspace_tools::load_workspace;
use crate::{ToolResult, file_error};

/// The text of the tools file of the workflow, or an empty text when it does not exist.
pub fn read_python_tools(store: &Store, workspace_id: &str, workflow_id: &str) -> ToolResult {
    Ok(json!(read_text(store, workspace_id, workflow_id)?))
}

/// The tools file of the workflow written with `text`, as `{file}`.
pub fn write_python_tools(
    store: &Store,
    workspace_id: &str,
    workflow_id: &str,
    text: &str,
) -> ToolResult {
    let file = tools_file(store, workspace_id, workflow_id)?;
    fs::write(&file, text).map_err(|error| file_error(&file, error))?;
    Ok(json!({"file": file.display().to_string()}))
}

/// The names of the Python tools of the workflow: those of its tools file, then those of every workflow that
/// runs it as a sub-workflow, at any depth.
pub fn list_python_tools(store: &Store, workspace_id: &str, workflow_id: &str) -> ToolResult {
    let names = python_tool_names(store, workspace_id, workflow_id)?;
    Ok(Value::Array(names.into_iter().map(Value::String).collect()))
}

/// The names of the Python tools of the workflow: the public functions of its own tools file, in file order,
/// then those of the tools files of every workflow that runs it as a sub-workflow, nearest first, at any
/// depth; each name once.
pub fn python_tool_names(
    store: &Store,
    workspace_id: &str,
    workflow_id: &str,
) -> Result<Vec<String>, String> {
    let mut names = own_tool_names(store, workspace_id, workflow_id)?;
    for runner in runners_of(store, &workflow_ref(workspace_id, workflow_id)) {
        for name in own_tool_names(store, &runner.workspace, &runner.workflow)? {
            if !names.contains(&name) {
                names.push(name);
            }
        }
    }
    Ok(names)
}

/// The names of the public functions defined at the top level of the tools file of the workflow, in file
/// order; none when the file does not exist.
fn own_tool_names(
    store: &Store,
    workspace_id: &str,
    workflow_id: &str,
) -> Result<Vec<String>, String> {
    let text = read_text(store, workspace_id, workflow_id)?;
    Ok(text
        .lines()
        .filter_map(top_level_function)
        .filter(|name| !name.starts_with('_'))
        .map(str::to_string)
        .collect())
}

/// The path of the tools file of an existing workflow.
fn tools_file(store: &Store, workspace_id: &str, workflow_id: &str) -> Result<PathBuf, String> {
    load_workspace(store, workspace_id)?;
    load_workflow(store, workspace_id, workflow_id)?;
    Ok(store
        .workspace_folder(workspace_id)
        .join(format!("{workflow_id}.py")))
}

fn read_text(store: &Store, workspace_id: &str, workflow_id: &str) -> Result<String, String> {
    let file = tools_file(store, workspace_id, workflow_id)?;
    match fs::read_to_string(&file) {
        Ok(text) => Ok(text),
        Err(error) if error.kind() == ErrorKind::NotFound => Ok(String::new()),
        Err(error) => Err(file_error(&file, error)),
    }
}

/// The name of the function that `line` defines at the top level (`def name(` or `async def name(`), if any.
fn top_level_function(line: &str) -> Option<&str> {
    let definition = line
        .strip_prefix("async ")
        .map(str::trim_start)
        .unwrap_or(line)
        .strip_prefix("def ")?;
    let name = definition.trim_start().split('(').next()?.trim_end();
    let is_identifier = !name.is_empty()
        && name
            .chars()
            .all(|character| character == '_' || character.is_alphanumeric());
    is_identifier.then_some(name)
}
