//! The workflow server embedded in the binary, written into a folder on demand.

use std::path::{Path, PathBuf};

use metaagentic_lib::server_bundle;
use model::Store;
use tools::workspace_tools;

const SCRIPTS: [&str; 10] = [
    "server.py",
    "runs.py",
    "conditions.py",
    "builtins.py",
    "outputs.py",
    "schedule.py",
    "pytools.py",
    "guard.py",
    "worktrees.py",
    "file_series.py",
];

/// The text of a script of `mcp-servers/workflow/` in the repository, read at test time.
fn repository_script(name: &str) -> String {
    let path = Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("..")
        .join("mcp-servers")
        .join("workflow")
        .join(name);
    std::fs::read_to_string(path).unwrap()
}

fn assert_scripts_written(folder: &Path, server: &Path) {
    assert_eq!(server, folder.join("server.py"));
    for name in SCRIPTS {
        let written = std::fs::read_to_string(folder.join(name)).unwrap();
        assert_eq!(written, repository_script(name), "{name}");
    }
}

#[test]
fn writing_the_server_into_a_new_folder_writes_every_script() {
    let root = tempfile::tempdir().unwrap();
    let folder: PathBuf = root.path().join("a").join("server");

    let server = server_bundle::write_server(&folder).unwrap();

    assert_scripts_written(&folder, &server);
}

#[test]
fn writing_the_server_twice_overwrites_the_scripts() {
    let root = tempfile::tempdir().unwrap();
    let folder = root.path().to_path_buf();
    server_bundle::write_server(&folder).unwrap();
    std::fs::write(folder.join("runs.py"), "changed").unwrap();

    let server = server_bundle::write_server(&folder).unwrap();

    assert_scripts_written(&folder, &server);
}

#[test]
fn writing_the_server_into_the_store_leaves_the_store_loading_cleanly() {
    let root = tempfile::tempdir().unwrap();
    let store = Store::open(root.path()).unwrap();
    workspace_tools::create_workspace(&store, "Dev").unwrap();

    server_bundle::write_server(&store.workspace_folder(".workflow-server")).unwrap();
    let loaded = store.load();

    assert!(loaded.errors.is_empty(), "{:?}", loaded.errors);
    let ids: Vec<&str> = loaded
        .workspaces
        .iter()
        .map(|loaded| loaded.workspace.id.as_str())
        .collect();
    assert_eq!(ids, ["dev"]);
}

#[test]
fn the_written_server_imports_every_module_it_needs_from_its_own_folder() {
    let root = tempfile::tempdir().unwrap();
    let folder = root.path().join("server");
    server_bundle::write_server(&folder).unwrap();

    // `-I` keeps the repository and the current folder out of the module path: only the written folder is there.
    let output = std::process::Command::new("python3")
        .arg("-I")
        .arg("-c")
        .arg("import sys; sys.dont_write_bytecode = True; sys.path.insert(0, sys.argv[1]); import server")
        .arg(&folder)
        .current_dir(root.path())
        .output()
        .unwrap();

    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
}

#[test]
fn writing_the_runner_writes_the_runner_modules_and_the_reused_engine_modules_flat() {
    let root = tempfile::tempdir().unwrap();
    let folder = root.path().join("copy");
    let runner = Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("..")
        .join("runner");

    server_bundle::write_runner(&folder).unwrap();

    for name in [
        "execute_workflow.py",
        "driver.py",
        "script_step.py",
        "agent_step.py",
        "human_step.py",
        "clients.py",
        "project_functions.py",
        "requirements.txt",
    ] {
        assert_eq!(
            std::fs::read_to_string(folder.join(name)).unwrap(),
            std::fs::read_to_string(runner.join(name)).unwrap()
        );
    }
    for name in [
        "runs.py",
        "conditions.py",
        "builtins.py",
        "outputs.py",
        "schedule.py",
        "pytools.py",
        "worktrees.py",
        "file_series.py",
    ] {
        assert_eq!(
            std::fs::read_to_string(folder.join(name)).unwrap(),
            repository_script(name),
            "{name}"
        );
    }
}
