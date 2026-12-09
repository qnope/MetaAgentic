//! The Tauri app of MetaAgentic: the commands that the UI invokes (`src/api.ts`), over the store opened at
//! startup in the root folder of the workflows.

pub mod agent_file;
pub mod commands;
pub mod install;
pub mod mcp_config;
pub mod server_bundle;

use agent::{Assistant, GenaiClient, Selection, UserMessage};
use model::{Message, Store};
use serde_json::Value;
use tauri::{AppHandle, Builder, Runtime, State};

/// A variable of the environment of the app.
fn environment(name: &str) -> Option<String> {
    std::env::var(name).ok()
}

#[tauri::command]
fn call_tool<R: Runtime>(
    app: AppHandle<R>,
    store: State<'_, Store>,
    name: String,
    args: Value,
) -> Result<Value, String> {
    commands::call_tool(&store, &app, &name, &args)
}

#[tauri::command]
async fn send_message<R: Runtime>(
    app: AppHandle<R>,
    store: State<'_, Store>,
    workspace: String,
    workflow: String,
    message: String,
    selection: Option<Selection>,
) -> Result<Vec<Message>, String> {
    let assistant = Assistant::new(GenaiClient::new()?, environment);
    let message = UserMessage {
        workspace,
        workflow,
        text: message,
        selection,
    };
    commands::send_message(&store, &app, &assistant, &message).await
}

/// The folder of the store where the embedded workflow server is written.
const SERVER_FOLDER: &str = ".workflow-server";

/// The embedded workflow server written into the store folder; the path of its `server.py`.
fn written_server(store: &Store) -> Result<std::path::PathBuf, String> {
    server_bundle::write_server(&store.workspace_folder(SERVER_FOLDER))
}

#[tauri::command]
fn mcp_config(
    store: State<'_, Store>,
    workspace: String,
    workflow: String,
) -> Result<Value, String> {
    let server = written_server(&store)?;
    commands::mcp_config(&store, &server, &workspace, &workflow)
}

#[tauri::command]
fn install_workflow(
    store: State<'_, Store>,
    workspace: String,
    workflow: String,
    target: String,
    folder: String,
) -> Result<Vec<String>, String> {
    let server = written_server(&store)?;
    commands::install_workflow(
        &store,
        &server,
        &workspace,
        &workflow,
        &target,
        std::path::Path::new(&folder),
    )
}

#[tauri::command]
fn model_suggestions() -> Vec<String> {
    commands::model_suggestions(environment)
}

/// `builder` with the store as managed state and the commands of the UI.
pub fn with_commands<R: Runtime>(builder: Builder<R>, store: Store) -> Builder<R> {
    builder
        .manage(store)
        .invoke_handler(tauri::generate_handler![
            call_tool,
            send_message,
            mcp_config,
            install_workflow,
            model_suggestions
        ])
}

/// Opens the store and runs the app until its window closes.
pub fn run() {
    let root = model::root_folder(environment);
    let store = Store::open(&root)
        .unwrap_or_else(|error| panic!("Cannot open the workflows folder {error}"));
    with_commands(Builder::default(), store)
        .run(tauri::generate_context!())
        .expect("The MetaAgentic window cannot run");
}
