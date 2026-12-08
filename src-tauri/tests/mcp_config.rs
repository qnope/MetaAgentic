//! The `mcpServers` JSON that starts the workflow server for a workflow: `mcp_config` on a given server path,
//! and the Tauri command `mcp_config` invoked through the IPC as the frontend does.

use std::path::{Path, PathBuf};

use metaagentic_lib::{mcp_config, with_commands};
use model::Store;
use serde_json::{Value, json};
use tauri::WebviewWindowBuilder;
use tauri::test::{INVOKE_KEY, get_ipc_response, mock_builder, mock_context, noop_assets};
use tauri::webview::InvokeRequest;
use tempfile::TempDir;
use tools::{workflow_tools, workspace_tools};

/// A store in a temporary folder with the workspace "dev" and its workflow "tdd".
fn store_with_workflow() -> (TempDir, Store) {
    let root = tempfile::tempdir().unwrap();
    let store = Store::open(root.path()).unwrap();
    workspace_tools::create_workspace(&store, "Dev").unwrap();
    workflow_tools::create_workflow(&store, "dev", "TDD").unwrap();
    (root, store)
}

fn absolute(text: &Value) -> PathBuf {
    let path = PathBuf::from(text.as_str().unwrap());
    assert!(path.is_absolute(), "{} is not absolute", path.display());
    path
}

#[test]
fn mcp_config_of_a_workflow_starts_the_server_on_its_file() {
    let (root, store) = store_with_workflow();
    let server = root.path().join("server.py");
    std::fs::write(&server, "").unwrap();

    let config = mcp_config::mcp_config(&store, &server, "dev", "tdd").unwrap();

    let servers = config["mcpServers"].as_object().unwrap();
    assert_eq!(servers.keys().collect::<Vec<_>>(), vec!["tdd"]);
    assert_eq!(servers["tdd"]["command"], "python3");
    let args = servers["tdd"]["args"].as_array().unwrap();
    assert_eq!(args.len(), 2);
    assert_eq!(absolute(&args[0]), server.canonicalize().unwrap());
    let workflow_file = absolute(&args[1]);
    assert!(workflow_file.ends_with(Path::new("dev").join("tdd.json")));
    assert!(workflow_file.is_file());
}

#[test]
fn mcp_config_of_an_unknown_workflow_is_an_error_that_names_it() {
    let (root, store) = store_with_workflow();

    let error = mcp_config::mcp_config(&store, &root.path().join("server.py"), "dev", "missing")
        .unwrap_err();

    assert!(error.contains("missing"), "{error}");
}

/// The result of the Tauri command `mcp_config` invoked with `args`, on a store with the workflow "tdd".
fn invoke_mcp_config(args: Value) -> Result<Value, Value> {
    let (_root, store) = store_with_workflow();
    let app = with_commands(mock_builder(), store)
        .build(mock_context(noop_assets()))
        .unwrap();
    let window = WebviewWindowBuilder::new(&app, "main", Default::default())
        .build()
        .unwrap();
    let request = InvokeRequest {
        cmd: "mcp_config".into(),
        callback: tauri::ipc::CallbackFn(0),
        error: tauri::ipc::CallbackFn(1),
        url: if cfg!(windows) {
            "http://tauri.localhost"
        } else {
            "tauri://localhost"
        }
        .parse()
        .unwrap(),
        body: tauri::ipc::InvokeBody::Json(args),
        headers: Default::default(),
        invoke_key: INVOKE_KEY.to_string(),
    };
    get_ipc_response(&window, request).map(|body| body.deserialize::<Value>().unwrap())
}

#[test]
fn the_command_mcp_config_gives_the_server_of_the_repository() {
    let config = invoke_mcp_config(json!({"workspace": "dev", "workflow": "tdd"})).unwrap();

    let args = config["mcpServers"]["tdd"]["args"].as_array().unwrap();
    assert!(
        absolute(&args[0]).ends_with(Path::new("mcp-servers").join("workflow").join("server.py"))
    );
    assert!(absolute(&args[1]).ends_with(Path::new("dev").join("tdd.json")));
}

#[test]
fn the_command_mcp_config_of_an_unknown_workflow_is_an_error_that_names_it() {
    let error = invoke_mcp_config(json!({"workspace": "dev", "workflow": "missing"})).unwrap_err();

    assert!(error.as_str().unwrap().contains("missing"), "{error}");
}
