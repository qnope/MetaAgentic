//! The install of a workflow into a project folder: a copy of the Python runner, of the modules it reuses from
//! the workflow server, of the workflow, its tools file and its sub-workflows in `.metaagentic/<workflow id>/`;
//! `install_workflow` and the Tauri command `install_workflow` invoked through the IPC as the frontend does.

use std::fs;
use std::path::{Path, PathBuf};

use metaagentic_lib::install;
use metaagentic_lib::with_commands;
use model::{State, Store, Workflow};
use serde_json::{Value, json};
use tauri::WebviewWindowBuilder;
use tauri::test::{INVOKE_KEY, get_ipc_response, mock_builder, mock_context, noop_assets};
use tauri::webview::InvokeRequest;
use tempfile::TempDir;
use tools::{python_tools, workflow_tools, workspace_tools};

const RUNNER_MODULES: [&str; 8] = [
    "execute_workflow.py",
    "driver.py",
    "script_step.py",
    "agent_step.py",
    "human_step.py",
    "clients.py",
    "project_functions.py",
    "requirements.txt",
];

const ENGINE_MODULES: [&str; 7] = [
    "runs.py",
    "conditions.py",
    "builtins.py",
    "outputs.py",
    "schedule.py",
    "pytools.py",
    "worktrees.py",
];

fn state(id: &str, kind: &str, fields: Value) -> Value {
    let mut state = json!({
        "id": id,
        "name": format!("Step {id}"),
        "kind": kind,
        "position": {"x": 0.0, "y": 0.0},
        "model": null,
        "temperature": null,
        "tools": [],
        "max_turns": null,
        "prompt": "",
        "subworkflow": null,
        "transitions": [],
        "children": [],
        "collapsed": false,
    });
    for (key, value) in fields.as_object().unwrap() {
        state[key] = value.clone();
    }
    state
}

fn transition(target: &str) -> Value {
    json!({"event": "", "target": target, "cond": ""})
}

fn states(value: Value) -> Vec<State> {
    serde_json::from_value(value).unwrap()
}

fn agent_states() -> Vec<State> {
    states(json!([
        state(
            "initial",
            "initial",
            json!({"transitions": [transition("plan")]})
        ),
        state(
            "plan",
            "agent",
            json!({"prompt": "Plan.", "transitions": [transition("end")]})
        ),
        state("end", "final", json!({})),
    ]))
}

fn calling_states(sub: &str) -> Vec<State> {
    states(json!([
        state(
            "initial",
            "initial",
            json!({"transitions": [transition("run-sub")]})
        ),
        state(
            "run-sub",
            "subworkflow",
            json!({
                "subworkflow": {"workspace": "dev", "workflow": sub},
                "transitions": [transition("end")],
            })
        ),
        state("end", "final", json!({})),
    ]))
}

/// A store with the workspace "dev", the workflow "tdd" (with the tools file `tdd.py`) that runs the
/// sub-workflow "review" (with no tools file) and the sub-workflow "lint" (with `lint.py`) through "review".
fn store() -> (TempDir, Store) {
    let root = tempfile::tempdir().unwrap();
    let store = Store::open(root.path()).unwrap();
    workspace_tools::create_workspace(&store, "Dev").unwrap();
    for (name, id, states) in [
        ("TDD", "tdd", calling_states("review")),
        ("Review", "review", calling_states("lint")),
        ("Lint", "lint", agent_states()),
    ] {
        workflow_tools::create_workflow(&store, "dev", name).unwrap();
        let workflow = Workflow {
            states,
            ..store.load_workflow("dev", id).unwrap()
        };
        store.save_workflow("dev", &workflow).unwrap();
    }
    python_tools::write_python_tools(
        &store,
        "dev",
        "tdd",
        "def tdd_progress(command):\n    return []\n",
    )
    .unwrap();
    python_tools::write_python_tools(&store, "dev", "lint", "def lint():\n    return 1\n").unwrap();
    (root, store)
}

fn read(path: &Path) -> String {
    fs::read_to_string(path).unwrap_or_else(|error| panic!("{}: {error}", path.display()))
}

fn repository(path: &str) -> String {
    read(&Path::new(env!("CARGO_MANIFEST_DIR")).join("..").join(path))
}

/// Every file under `folder`, relative to it, sorted.
fn tree(folder: &Path) -> Vec<String> {
    fn walk(folder: &Path, base: &Path, files: &mut Vec<String>) {
        for entry in fs::read_dir(folder).unwrap() {
            let path = entry.unwrap().path();
            if path.is_dir() {
                walk(&path, base, files);
            } else {
                files.push(path.strip_prefix(base).unwrap().display().to_string());
            }
        }
    }
    let mut files = Vec::new();
    walk(folder, folder, &mut files);
    files.sort();
    files
}

#[test]
fn the_install_writes_the_runner_the_reused_modules_the_workflow_the_tools_the_sub_workflows_and_the_requirements()
 {
    let (_root, store) = store();
    let folder = tempfile::tempdir().unwrap();

    let installed = install::install_workflow(&store, "dev", "tdd", folder.path()).unwrap();

    let copy = folder.path().join(".metaagentic").join("tdd");
    for name in RUNNER_MODULES {
        assert_eq!(
            read(&copy.join(name)),
            repository(&format!("runner/{name}")),
            "{name}"
        );
    }
    for name in ENGINE_MODULES {
        assert_eq!(
            read(&copy.join(name)),
            repository(&format!("mcp-servers/workflow/{name}")),
            "{name}"
        );
    }
    assert!(read(&copy.join("requirements.txt")).contains("agentic-project"));
    assert_eq!(
        read(&copy.join("tdd.json")),
        read(&store.workflow_file("dev", "tdd"))
    );
    assert_eq!(
        read(&copy.join("tdd.py")),
        "def tdd_progress(command):\n    return []\n"
    );
    assert_eq!(
        read(&copy.join("review.json")),
        read(&store.workflow_file("dev", "review"))
    );
    assert!(!copy.join("review.py").exists());
    assert_eq!(
        read(&copy.join("lint.json")),
        read(&store.workflow_file("dev", "lint"))
    );
    assert_eq!(read(&copy.join("lint.py")), "def lint():\n    return 1\n");
    let mut written = tree(&copy);
    let mut listed: Vec<String> = installed
        .files
        .iter()
        .map(|file| {
            Path::new(file)
                .strip_prefix(fs::canonicalize(&copy).unwrap())
                .unwrap()
                .display()
                .to_string()
        })
        .collect();
    written.sort();
    listed.sort();
    assert_eq!(listed, written);
    assert!(installed.warnings.is_empty());
}

#[test]
fn the_install_writes_no_skill_no_agent_file_no_mcp_entry_no_hook_and_keeps_the_other_files() {
    let (_root, store) = store();
    let folder = tempfile::tempdir().unwrap();
    fs::write(folder.path().join(".mcp.json"), "{\"mcpServers\": {}}").unwrap();
    fs::create_dir_all(folder.path().join(".claude")).unwrap();
    fs::write(
        folder.path().join(".claude").join("settings.json"),
        "{\"hooks\": {}}",
    )
    .unwrap();
    fs::write(folder.path().join("README.md"), "hello").unwrap();

    install::install_workflow(&store, "dev", "tdd", folder.path()).unwrap();

    assert_eq!(
        read(&folder.path().join(".mcp.json")),
        "{\"mcpServers\": {}}"
    );
    assert_eq!(
        read(&folder.path().join(".claude").join("settings.json")),
        "{\"hooks\": {}}"
    );
    assert_eq!(read(&folder.path().join("README.md")), "hello");
    let outside: Vec<String> = tree(folder.path())
        .into_iter()
        .filter(|file| !file.starts_with(".metaagentic/tdd/"))
        .collect();
    assert_eq!(outside, [".claude/settings.json", ".mcp.json", "README.md"]);
    assert!(!folder.path().join(".cursor").exists());
    assert!(
        !folder
            .path()
            .join(".metaagentic")
            .join("tdd")
            .join("server.py")
            .exists()
    );
    assert!(
        !folder
            .path()
            .join(".metaagentic")
            .join("tdd")
            .join("guard.py")
            .exists()
    );
}

#[test]
fn an_unknown_workflow_is_an_error_that_names_it_and_writes_nothing() {
    let (_root, store) = store();
    let folder = tempfile::tempdir().unwrap();

    let error = install::install_workflow(&store, "dev", "missing", folder.path()).unwrap_err();

    assert!(error.contains("missing"), "{error}");
    assert!(tree(folder.path()).is_empty());
}

/// The result of the Tauri command `install_workflow` invoked with `args` on `store`.
fn invoke_install(store: Store, args: Value) -> Result<Value, Value> {
    let app = with_commands(mock_builder(), store)
        .build(mock_context(noop_assets()))
        .unwrap();
    let window = WebviewWindowBuilder::new(&app, "main", Default::default())
        .build()
        .unwrap();
    let request = InvokeRequest {
        cmd: "install_workflow".into(),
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
fn the_command_install_workflow_takes_no_target_and_returns_the_written_files() {
    let (_root, store) = store();
    let folder = tempfile::tempdir().unwrap();

    let written = invoke_install(
        store,
        json!({"workspace": "dev", "workflow": "tdd", "folder": folder.path()}),
    )
    .unwrap();

    let files: Vec<PathBuf> = serde_json::from_value(written["files"].clone()).unwrap();
    let execute = fs::canonicalize(folder.path())
        .unwrap()
        .join(".metaagentic/tdd/execute_workflow.py");
    assert!(files.contains(&execute), "{files:?}");
    assert!(execute.is_file());
    assert_eq!(written["warnings"], json!([]));
}
