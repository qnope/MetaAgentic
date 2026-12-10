//! The work of the Tauri commands, apart from the window so that the tests run it: each command runs the tools
//! library or the assistant, and tells the UI what changed. No business logic lives here.

use std::path::Path;

use agent::{Assistant, LlmClient, UserMessage};
use model::{Message, Store};
use serde::Serialize;
use serde_json::Value;
use tauri::{AppHandle, Runtime};

/// The event that tells the UI to reload the workspaces and the open workflow.
pub const WORKFLOW_CHANGED: &str = "workflow-changed";

/// The tools that only read: a call of any other tool that succeeds changes data.
const READ_ONLY_TOOLS: [&str; 5] = [
    "list_workspaces",
    "get_workflow",
    "dependency_graph",
    "read_python_tools",
    "list_python_tools",
];

/// The payload of the event `workflow-changed`: the ids of the changed workspace and workflow, the workflow
/// empty when the change is that of a workspace.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct WorkflowChanged {
    pub workspace: String,
    pub workflow: String,
}

/// Where the event `workflow-changed` goes: the windows of the app.
pub trait ChangeEmitter {
    fn workflow_changed(&self, changed: WorkflowChanged);
}

impl<R: Runtime> ChangeEmitter for AppHandle<R> {
    fn workflow_changed(&self, changed: WorkflowChanged) {
        // The change is saved even when no window gets the event: the next reload of the UI shows it.
        let _ = tauri::Emitter::emit(self, WORKFLOW_CHANGED, changed);
    }
}

/// The result of the tool `name` run with `args`, or its error message; a change emits `workflow-changed`.
pub fn call_tool(
    store: &Store,
    emitter: &impl ChangeEmitter,
    name: &str,
    args: &Value,
) -> Result<Value, String> {
    let result = tools::registry::call(store, name, args)?;
    if !READ_ONLY_TOOLS.contains(&name) {
        emitter.workflow_changed(changed_by_tool(name, args, &result));
    }
    Ok(result)
}

/// The ids of what the tool `name` changed: those of its arguments, or the id of what it created.
fn changed_by_tool(name: &str, args: &Value, result: &Value) -> WorkflowChanged {
    let id = |value: &Value| value.as_str().unwrap_or_default().to_string();
    match name {
        "create_workspace" => WorkflowChanged {
            workspace: id(&result["id"]),
            workflow: String::new(),
        },
        "create_workflow" => WorkflowChanged {
            workspace: id(&args["workspace"]),
            workflow: id(&result["id"]),
        },
        _ => WorkflowChanged {
            workspace: id(&args["workspace"]),
            workflow: id(&args["workflow"]),
        },
    }
}

/// The messages that `assistant` appends to the chat of the workflow for `message`; `workflow-changed` is
/// emitted when its tools changed data.
pub async fn send_message<L: LlmClient>(
    store: &Store,
    emitter: &impl ChangeEmitter,
    assistant: &Assistant<L>,
    message: &UserMessage,
) -> Result<Vec<Message>, String> {
    let reply = assistant.send_message(store, message).await?;
    if reply.tools_changed_data {
        emitter.workflow_changed(WorkflowChanged {
            workspace: message.workspace.clone(),
            workflow: message.workflow.clone(),
        });
    }
    Ok(reply.messages)
}

/// The models suggested in the model fields, read from the environment by `lookup`.
pub fn model_suggestions(lookup: impl Fn(&str) -> Option<String>) -> Vec<String> {
    agent::model_suggestions(lookup)
}

/// The `mcpServers` JSON that starts the workflow server `server` for the workflow.
pub fn mcp_config(
    store: &Store,
    server: &Path,
    workspace: &str,
    workflow: &str,
) -> Result<Value, String> {
    crate::mcp_config::mcp_config(store, server, workspace, workflow)
}

/// The workflow installed into `folder` for the client `target`, with a copy of its server in the project; the
/// absolute paths of the written files and the warnings about the settings that the client does not apply.
pub fn install_workflow(
    store: &Store,
    workspace: &str,
    workflow: &str,
    target: &str,
    folder: &Path,
) -> Result<crate::install::Installed, String> {
    crate::install::install_workflow(store, workspace, workflow, target, folder)
}
