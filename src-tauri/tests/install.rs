//! The install of a workflow into a project folder for Claude Code or Cursor: its skill, one agent file per
//! agent state and its MCP server; `install_workflow` on a given server path, and the Tauri command
//! `install_workflow` invoked through the IPC as the frontend does.

use std::fs;
use std::path::{Path, PathBuf};

use metaagentic_lib::{install, with_commands};
use model::{State, Store, Workflow};
use serde_json::{Value, json};
use tauri::WebviewWindowBuilder;
use tauri::test::{INVOKE_KEY, get_ipc_response, mock_builder, mock_context, noop_assets};
use tauri::webview::InvokeRequest;
use tempfile::TempDir;
use tools::{python_tools, workflow_tools, workspace_tools};

const NOT_DONE: &str = r#"tdd_progress("count --not-done")"#;
const READY: &str = r#"tdd_progress("ready")"#;

/// A state of `kind` with the fields given in `fields`, the others empty.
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

fn transition(event: &str, target: &str, cond: &str) -> Value {
    json!({"event": event, "target": target, "cond": cond})
}

/// The workflow "tdd": `plan` (agent with a model) then the box `phase` that holds `develop` (a "for each"
/// agent with conditions on its transitions), then `end`.
fn tdd_states(plan_tools: Value) -> Vec<State> {
    let states = json!([
        state(
            "initial",
            "initial",
            json!({"transitions": [transition("", "plan", "")]})
        ),
        state(
            "plan",
            "agent",
            json!({
                "model": "claude-opus",
                "prompt": "Plan the tasks of the feature.",
                "tools": plan_tools,
                "transitions": [transition("planned", "phase", "")],
            })
        ),
        state(
            "phase",
            "human",
            json!({
                "transitions": [transition("finished", "end", "")],
                "children": [
                    state("phase-initial", "initial", json!({"transitions": [transition("", "develop", "")]})),
                    state("develop", "agent", json!({
                        "prompt": "Develop the task, test first.",
                        "tools": ["Write", "Bash", "run_branch_done"],
                        "foreach": READY,
                        "transitions": [
                            transition("all-done", "phase-end", &format!("{NOT_DONE} == 0")),
                            transition("again", "develop", &format!("{NOT_DONE} > 0")),
                        ],
                    })),
                    state("phase-end", "final", json!({})),
                ],
            })
        ),
        state("end", "final", json!({})),
    ]);
    serde_json::from_value(states).unwrap()
}

/// A store in a temporary folder with the workspace "dev", its workflow "tdd" whose `plan` declares
/// `plan_tools`, and the tools file `tdd.py` with the public function `tdd_progress`.
fn store_with_tdd(plan_tools: Value) -> (TempDir, Store) {
    let root = tempfile::tempdir().unwrap();
    let store = Store::open(root.path()).unwrap();
    workspace_tools::create_workspace(&store, "Dev").unwrap();
    workflow_tools::create_workflow(&store, "dev", "TDD").unwrap();
    let workflow = Workflow {
        states: tdd_states(plan_tools),
        ..store.load_workflow("dev", "tdd").unwrap()
    };
    store.save_workflow("dev", &workflow).unwrap();
    python_tools::write_python_tools(
        &store,
        "dev",
        "tdd",
        "def tdd_progress(command):\n    return []\n\ndef _helper():\n    pass\n",
    )
    .unwrap();
    (root, store)
}

fn default_store() -> (TempDir, Store) {
    store_with_tdd(json!([
        "Read",
        "Edit",
        "WebSearch",
        "Git",
        "tdd_progress",
        "run_start",
        "run_status",
        "run_event",
        "run_next"
    ]))
}

fn server(root: &TempDir) -> PathBuf {
    let server = root.path().join("server.py");
    fs::write(&server, "").unwrap();
    server
}

fn install(
    store: &Store,
    root: &TempDir,
    target: &str,
    folder: &Path,
) -> Result<Vec<String>, String> {
    install::install_workflow(store, &server(root), "dev", "tdd", target, folder)
}

fn read(path: &Path) -> String {
    fs::read_to_string(path).unwrap_or_else(|error| panic!("{}: {error}", path.display()))
}

fn read_json(path: &Path) -> Value {
    serde_json::from_str(&read(path)).unwrap()
}

/// The front matter lines and the body of a markdown file with YAML front matter.
fn front_matter(text: &str) -> (Vec<String>, String) {
    let rest = text.strip_prefix("---\n").expect("no front matter");
    let (header, body) = rest.split_once("\n---\n").expect("no end of front matter");
    (
        header.lines().map(str::to_string).collect(),
        body.trim().to_string(),
    )
}

fn sorted(mut paths: Vec<PathBuf>) -> Vec<PathBuf> {
    paths.sort();
    paths
}

fn expected_files(folder: &Path, client: &str, mcp_file: &str) -> Vec<PathBuf> {
    let base = folder.canonicalize().unwrap();
    sorted(vec![
        base.join(client)
            .join("skills")
            .join("tdd")
            .join("SKILL.md"),
        base.join(client).join("agents").join("tdd-plan.md"),
        base.join(client).join("agents").join("tdd-develop.md"),
        base.join(mcp_file),
    ])
}

fn as_paths(written: Vec<String>) -> Vec<PathBuf> {
    sorted(written.into_iter().map(PathBuf::from).collect())
}

#[test]
fn a_claude_install_writes_the_skill_the_agents_and_the_mcp_file() {
    let (root, store) = default_store();
    let folder = tempfile::tempdir().unwrap();

    let written = install(&store, &root, "claude", folder.path()).unwrap();

    let written = as_paths(written);
    assert!(
        written
            .iter()
            .all(|path| path.is_absolute() && path.is_file()),
        "{written:?}"
    );
    assert_eq!(
        written,
        expected_files(folder.path(), ".claude", ".mcp.json")
    );
}

#[test]
fn an_agent_file_has_its_name_description_model_and_prompt() {
    let (root, store) = default_store();
    let folder = tempfile::tempdir().unwrap();

    install(&store, &root, "claude", folder.path()).unwrap();

    let agents = folder.path().join(".claude").join("agents");
    let (header, body) = front_matter(&read(&agents.join("tdd-plan.md")));
    assert!(header.contains(&"name: tdd-plan".to_string()), "{header:?}");
    assert!(
        header.contains(&"model: claude-opus".to_string()),
        "{header:?}"
    );
    let description = header
        .iter()
        .find(|line| line.starts_with("description: "))
        .unwrap();
    assert!(description.len() > "description: ".len(), "{description}");
    assert_eq!(body, "Plan the tasks of the feature.");

    let (header, body) = front_matter(&read(&agents.join("tdd-develop.md")));
    assert!(
        header.contains(&"name: tdd-develop".to_string()),
        "{header:?}"
    );
    assert!(
        header.iter().any(|line| line.starts_with("description: ")),
        "{header:?}"
    );
    assert!(
        !header.iter().any(|line| line.starts_with("model:")),
        "{header:?}"
    );
    assert_eq!(body, "Develop the task, test first.");
}

#[test]
fn the_skill_has_the_name_and_a_description_of_the_workflow() {
    let (root, store) = default_store();
    let folder = tempfile::tempdir().unwrap();

    install(&store, &root, "claude", folder.path()).unwrap();

    let skill = folder
        .path()
        .join(".claude")
        .join("skills")
        .join("tdd")
        .join("SKILL.md");
    let (header, _) = front_matter(&read(&skill));
    assert!(header.contains(&"name: tdd".to_string()), "{header:?}");
    assert!(
        header
            .iter()
            .any(|line| line.starts_with("description: ") && line.len() > 20),
        "{header:?}"
    );
}

#[test]
fn the_mcp_entry_starts_the_server_on_the_workflow_file_with_absolute_paths() {
    let (root, store) = default_store();
    let folder = tempfile::tempdir().unwrap();

    install(&store, &root, "claude", folder.path()).unwrap();

    let entry = &read_json(&folder.path().join(".mcp.json"))["mcpServers"]["tdd"];
    assert_eq!(entry["command"], "python3");
    let args: Vec<PathBuf> = entry["args"]
        .as_array()
        .unwrap()
        .iter()
        .map(|arg| PathBuf::from(arg.as_str().unwrap()))
        .collect();
    assert_eq!(args.len(), 2);
    assert!(args.iter().all(|path| path.is_absolute()), "{args:?}");
    assert_eq!(args[0], server(&root).canonicalize().unwrap());
    assert_eq!(
        args[1],
        store.workflow_file("dev", "tdd").canonicalize().unwrap()
    );
}

#[test]
fn a_cursor_install_writes_the_same_files_under_cursor() {
    let (root, store) = default_store();
    let folder = tempfile::tempdir().unwrap();

    let written = install(&store, &root, "cursor", folder.path()).unwrap();

    assert_eq!(
        as_paths(written),
        expected_files(folder.path(), ".cursor", ".cursor/mcp.json")
    );
    assert_eq!(
        read_json(&folder.path().join(".cursor").join("mcp.json"))["mcpServers"]["tdd"]["command"],
        "python3"
    );
    assert!(!folder.path().join(".claude").exists());
    assert!(!folder.path().join(".mcp.json").exists());
}

#[test]
fn the_other_servers_of_the_mcp_file_are_kept_and_a_second_install_leaves_one_entry() {
    let (root, store) = default_store();
    let folder = tempfile::tempdir().unwrap();
    let mcp_file = folder.path().join(".cursor").join("mcp.json");
    fs::create_dir_all(mcp_file.parent().unwrap()).unwrap();
    let other = json!({"command": "node", "args": ["other.js"]});
    fs::write(
        &mcp_file,
        json!({"mcpServers": {"other": other}}).to_string(),
    )
    .unwrap();

    install(&store, &root, "cursor", folder.path()).unwrap();
    let agent = folder
        .path()
        .join(".cursor")
        .join("agents")
        .join("tdd-plan.md");
    fs::write(&agent, "changed by hand").unwrap();
    let written = install(&store, &root, "cursor", folder.path()).unwrap();

    let servers = read_json(&mcp_file)["mcpServers"]
        .as_object()
        .unwrap()
        .clone();
    let mut names: Vec<_> = servers.keys().cloned().collect();
    names.sort();
    assert_eq!(names, vec!["other", "tdd"]);
    assert_eq!(servers["other"], other);
    assert_eq!(
        as_paths(written),
        expected_files(folder.path(), ".cursor", ".cursor/mcp.json")
    );
    assert!(read(&agent).contains("Plan the tasks of the feature."));
}

/// The text of the skill written by a Claude install of the workflow "tdd".
fn skill_text() -> String {
    let (root, store) = default_store();
    let folder = tempfile::tempdir().unwrap();
    install(&store, &root, "claude", folder.path()).unwrap();
    read(
        &folder
            .path()
            .join(".claude")
            .join("skills")
            .join("tdd")
            .join("SKILL.md"),
    )
}

/// The lines of `text` from the first one that holds `start` up to the next blank line.
fn block_of<'a>(text: &'a str, start: &str) -> Vec<&'a str> {
    text.lines()
        .skip_while(|line| !line.contains(start))
        .take_while(|line| !line.trim().is_empty())
        .collect()
}

#[test]
fn the_skill_starts_a_run_and_names_the_subagent_of_each_agent_state() {
    let skill = skill_text();

    assert!(skill.contains("run_start"), "{skill}");
    assert!(skill.contains("tdd-plan"), "{skill}");
    assert!(skill.contains("tdd-develop"), "{skill}");
    assert!(skill.contains(READY), "{skill}");
}

#[test]
fn the_skill_tells_to_choose_a_run_name_pass_it_to_run_start_and_to_every_later_run_call() {
    let skill = skill_text();

    let first_step = skill
        .lines()
        .find(|line| line.starts_with("1. "))
        .expect("the skill has a step 1");
    let lower = first_step.to_lowercase();
    assert!(lower.contains("choose a run name"), "{first_step}");
    assert!(first_step.contains("run_start(run)"), "{first_step}");
    assert!(lower.contains("same run name"), "{first_step}");
    for call in ["run_event", "run_next", "run_status", "run_branch_done"] {
        assert!(first_step.contains(call), "{call}: {first_step}");
    }
    assert!(!lower.contains("run id"), "{first_step}");
}

#[test]
fn the_skill_starts_one_subagent_per_open_branch_in_one_message_then_calls_run_branch_done() {
    let skill = skill_text().to_lowercase();

    assert!(skill.contains("one subagent per open branch"), "{skill}");
    assert!(skill.contains("in one single message"), "{skill}");
    assert!(skill.contains("run_branch_done(run, branch)"), "{skill}");
    assert!(skill.contains("newly opened branches"), "{skill}");
}

#[test]
fn the_skill_leaves_a_state_with_conditions_by_run_next_and_another_by_run_event() {
    let skill = skill_text();

    let develop = block_of(&skill, "`develop` (").join("\n");
    assert!(develop.contains("run_next"), "{develop}");
    assert!(!develop.contains("run_event"), "{develop}");
    assert!(develop.contains(&format!("{NOT_DONE} == 0")), "{develop}");
    assert!(develop.contains("all-done"), "{develop}");

    let plan = block_of(&skill, "`plan` (").join("\n");
    assert!(plan.contains("run_event"), "{plan}");
    assert!(!plan.contains("run_next"), "{plan}");
    assert!(plan.contains("planned"), "{plan}");
    assert!(plan.contains("`phase`"), "{plan}");
}

#[test]
fn a_declared_tool_that_is_unknown_is_an_error_that_names_it_and_its_state_and_writes_nothing() {
    let (root, store) = store_with_tdd(json!(["Read", "tdd-progress", "Browse"]));
    let folder = tempfile::tempdir().unwrap();

    let error = install(&store, &root, "claude", folder.path()).unwrap_err();

    assert!(error.contains("tdd-progress"), "{error}");
    assert!(error.contains("Browse"), "{error}");
    assert!(error.contains("plan"), "{error}");
    assert!(!error.contains("Read"), "{error}");
    assert_eq!(fs::read_dir(folder.path()).unwrap().count(), 0);
}

#[test]
fn a_private_function_of_the_tools_file_is_not_an_accepted_tool() {
    let (root, store) = store_with_tdd(json!(["_helper"]));
    let folder = tempfile::tempdir().unwrap();

    let error = install(&store, &root, "cursor", folder.path()).unwrap_err();

    assert!(error.contains("_helper"), "{error}");
    assert_eq!(fs::read_dir(folder.path()).unwrap().count(), 0);
}

#[test]
fn an_unknown_target_is_an_error_that_lists_claude_and_cursor() {
    let (root, store) = default_store();
    let folder = tempfile::tempdir().unwrap();

    let error = install(&store, &root, "vscode", folder.path()).unwrap_err();

    assert!(error.contains("vscode"), "{error}");
    assert!(error.contains("claude"), "{error}");
    assert!(error.contains("cursor"), "{error}");
    assert_eq!(fs::read_dir(folder.path()).unwrap().count(), 0);
}

#[test]
fn an_unknown_workflow_is_an_error_that_names_it() {
    let (root, store) = default_store();
    let folder = tempfile::tempdir().unwrap();

    let error = install::install_workflow(
        &store,
        &server(&root),
        "dev",
        "missing",
        "claude",
        folder.path(),
    )
    .unwrap_err();

    assert!(error.contains("missing"), "{error}");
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
fn the_command_install_workflow_writes_the_files_with_the_server_written_in_the_store_folder() {
    let (root, store) = default_store();
    let folder = tempfile::tempdir().unwrap();

    let written = invoke_install(
        store,
        json!({"workspace": "dev", "workflow": "tdd", "target": "claude", "folder": folder.path()}),
    )
    .unwrap();

    let written: Vec<String> = serde_json::from_value(written).unwrap();
    assert_eq!(
        as_paths(written),
        expected_files(folder.path(), ".claude", ".mcp.json")
    );
    let args = &read_json(&folder.path().join(".mcp.json"))["mcpServers"]["tdd"]["args"];
    let server = PathBuf::from(args[0].as_str().unwrap());
    assert_eq!(
        server,
        root.path()
            .canonicalize()
            .unwrap()
            .join(".workflow-server")
            .join("server.py")
    );
    assert!(server.is_file());
}

#[test]
fn the_command_install_workflow_with_an_unknown_target_is_an_error() {
    let (_root, store) = default_store();
    let folder = tempfile::tempdir().unwrap();

    let error = invoke_install(
        store,
        json!({"workspace": "dev", "workflow": "tdd", "target": "vscode", "folder": folder.path()}),
    )
    .unwrap_err();

    assert!(error.as_str().unwrap().contains("cursor"), "{error}");
}
