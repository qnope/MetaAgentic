//! The install of a workflow into a project folder for Claude Code or Cursor: its skill, one agent file per
//! agent state and its MCP server; `install_workflow` on a given server path, and the Tauri command
//! `install_workflow` invoked through the IPC as the frontend does.

use std::fs;
use std::path::{Path, PathBuf};

use metaagentic_lib::agent_file::{self, Client};
use metaagentic_lib::install::{self, Installed};
use metaagentic_lib::with_commands;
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

fn install(store: &Store, target: &str, folder: &Path) -> Result<Installed, String> {
    install::install_workflow(store, "dev", "tdd", target, folder)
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

/// The files of an install of "tdd" for `client` with its MCP file and its hooks file, `copy` the files of
/// `.metaagentic/tdd/`.
fn expected_files(
    folder: &Path,
    client: &str,
    mcp_file: &str,
    hooks_file: &str,
    copy: &[&str],
) -> Vec<PathBuf> {
    let base = folder.canonicalize().unwrap();
    let mut files = vec![
        base.join(client)
            .join("skills")
            .join("tdd")
            .join("SKILL.md"),
        base.join(client).join("agents").join("tdd-plan.md"),
        base.join(client).join("agents").join("tdd-develop.md"),
        base.join(mcp_file),
        base.join(hooks_file),
    ];
    files.extend(
        copy.iter()
            .map(|name| base.join(".metaagentic").join("tdd").join(name)),
    );
    sorted(files)
}

/// The number of scripts of the server, first in `COPY`.
const SERVER_SCRIPTS: usize = 10;

const COPY: [&str; 12] = [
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
    "tdd.json",
    "tdd.py",
];

fn claude_files(folder: &Path) -> Vec<PathBuf> {
    expected_files(
        folder,
        ".claude",
        ".mcp.json",
        ".claude/settings.json",
        &COPY,
    )
}

fn cursor_files(folder: &Path) -> Vec<PathBuf> {
    expected_files(
        folder,
        ".cursor",
        ".cursor/mcp.json",
        ".cursor/hooks.json",
        &COPY,
    )
}

fn as_paths(written: Vec<String>) -> Vec<PathBuf> {
    sorted(written.into_iter().map(PathBuf::from).collect())
}

#[test]
fn a_claude_install_writes_the_skill_the_agents_the_mcp_file_the_hooks_and_the_server_copy() {
    let (_root, store) = default_store();
    let folder = tempfile::tempdir().unwrap();

    let installed = install(&store, "claude", folder.path()).unwrap();

    let written = as_paths(installed.files);
    assert!(
        written
            .iter()
            .all(|path| path.is_absolute() && path.is_file()),
        "{written:?}"
    );
    assert_eq!(written, claude_files(folder.path()));
}

#[test]
fn an_agent_file_has_its_name_description_model_and_prompt() {
    let (_root, store) = default_store();
    let folder = tempfile::tempdir().unwrap();

    install(&store, "claude", folder.path()).unwrap();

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
    let default_model = store
        .load_workflow("dev", "tdd")
        .unwrap()
        .settings
        .default_model;
    assert!(
        header.contains(&format!("model: {default_model}")),
        "{header:?}"
    );
    assert_eq!(body, "Develop the task, test first.");
}

#[test]
fn the_skill_has_the_name_and_a_description_of_the_workflow() {
    let (_root, store) = default_store();
    let folder = tempfile::tempdir().unwrap();

    install(&store, "claude", folder.path()).unwrap();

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
fn the_mcp_entry_starts_the_server_copy_on_the_workflow_copy_with_absolute_paths() {
    let (_root, store) = default_store();
    let folder = tempfile::tempdir().unwrap();

    install(&store, "claude", folder.path()).unwrap();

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
    let copy = folder
        .path()
        .canonicalize()
        .unwrap()
        .join(".metaagentic")
        .join("tdd");
    assert_eq!(args[0], copy.join("server.py"));
    assert_eq!(args[1], copy.join("tdd.json"));
    assert_eq!(
        read(&args[0]),
        read(&Path::new(env!("CARGO_MANIFEST_DIR")).join("../mcp-servers/workflow/server.py"))
    );
    assert_eq!(read(&args[1]), read(&store.workflow_file("dev", "tdd")));
    assert_eq!(
        read(&copy.join("tdd.py")),
        read(&store.workflow_file("dev", "tdd").with_extension("py"))
    );
}

#[test]
fn a_cursor_install_writes_the_same_files_under_cursor() {
    let (_root, store) = default_store();
    let folder = tempfile::tempdir().unwrap();

    let installed = install(&store, "cursor", folder.path()).unwrap();

    assert_eq!(as_paths(installed.files), cursor_files(folder.path()));
    assert_eq!(
        read_json(&folder.path().join(".cursor").join("mcp.json"))["mcpServers"]["tdd"]["command"],
        "python3"
    );
    assert!(!folder.path().join(".claude").exists());
    assert!(!folder.path().join(".mcp.json").exists());
}

#[test]
fn the_other_servers_of_the_mcp_file_are_kept_and_a_second_install_leaves_one_entry() {
    let (_root, store) = default_store();
    let folder = tempfile::tempdir().unwrap();
    let mcp_file = folder.path().join(".cursor").join("mcp.json");
    fs::create_dir_all(mcp_file.parent().unwrap()).unwrap();
    let other = json!({"command": "node", "args": ["other.js"]});
    fs::write(
        &mcp_file,
        json!({"mcpServers": {"other": other}}).to_string(),
    )
    .unwrap();

    install(&store, "cursor", folder.path()).unwrap();
    let agent = folder
        .path()
        .join(".cursor")
        .join("agents")
        .join("tdd-plan.md");
    fs::write(&agent, "changed by hand").unwrap();
    let installed = install(&store, "cursor", folder.path()).unwrap();

    let servers = read_json(&mcp_file)["mcpServers"]
        .as_object()
        .unwrap()
        .clone();
    let mut names: Vec<_> = servers.keys().cloned().collect();
    names.sort();
    assert_eq!(names, vec!["other", "tdd"]);
    assert_eq!(servers["other"], other);
    assert_eq!(as_paths(installed.files), cursor_files(folder.path()));
    assert!(read(&agent).contains("Plan the tasks of the feature."));
}

/// The text of the skill written by a Claude install of the workflow "tdd".
fn skill_text() -> String {
    let (_root, store) = default_store();
    let folder = tempfile::tempdir().unwrap();
    install(&store, "claude", folder.path()).unwrap();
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
    let (_root, store) = store_with_tdd(json!(["Read", "tdd-progress", "Browse"]));
    let folder = tempfile::tempdir().unwrap();

    let error = install(&store, "claude", folder.path()).unwrap_err();

    assert!(error.contains("tdd-progress"), "{error}");
    assert!(error.contains("Browse"), "{error}");
    assert!(error.contains("plan"), "{error}");
    assert!(!error.contains("Read"), "{error}");
    assert_eq!(fs::read_dir(folder.path()).unwrap().count(), 0);
}

#[test]
fn a_private_function_of_the_tools_file_is_not_an_accepted_tool() {
    let (_root, store) = store_with_tdd(json!(["_helper"]));
    let folder = tempfile::tempdir().unwrap();

    let error = install(&store, "cursor", folder.path()).unwrap_err();

    assert!(error.contains("_helper"), "{error}");
    assert_eq!(fs::read_dir(folder.path()).unwrap().count(), 0);
}

#[test]
fn an_unknown_target_is_an_error_that_lists_claude_and_cursor() {
    let (_root, store) = default_store();
    let folder = tempfile::tempdir().unwrap();

    let error = install(&store, "vscode", folder.path()).unwrap_err();

    assert!(error.contains("vscode"), "{error}");
    assert!(error.contains("claude"), "{error}");
    assert!(error.contains("cursor"), "{error}");
    assert_eq!(fs::read_dir(folder.path()).unwrap().count(), 0);
}

#[test]
fn an_unknown_workflow_is_an_error_that_names_it() {
    let (_root, store) = default_store();
    let folder = tempfile::tempdir().unwrap();

    let error =
        install::install_workflow(&store, "dev", "missing", "claude", folder.path()).unwrap_err();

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
fn the_command_install_workflow_returns_the_files_and_the_warnings_with_the_server_copied_into_the_project()
 {
    let (_root, store) = default_store();
    let folder = tempfile::tempdir().unwrap();

    let written = invoke_install(
        store,
        json!({"workspace": "dev", "workflow": "tdd", "target": "claude", "folder": folder.path()}),
    )
    .unwrap();

    let files: Vec<String> = serde_json::from_value(written["files"].clone()).unwrap();
    assert_eq!(as_paths(files), claude_files(folder.path()));
    assert_eq!(written["warnings"], json!([]));
    let args = &read_json(&folder.path().join(".mcp.json"))["mcpServers"]["tdd"]["args"];
    let server = PathBuf::from(args[0].as_str().unwrap());
    assert_eq!(
        server,
        folder
            .path()
            .canonicalize()
            .unwrap()
            .join(".metaagentic")
            .join("tdd")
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

/// A new project folder whose path holds a space, in a temporary folder.
fn project_with_space() -> (TempDir, PathBuf) {
    let root = tempfile::tempdir().unwrap();
    let folder = root.path().join("my project");
    fs::create_dir_all(&folder).unwrap();
    (root, folder)
}

/// The output of the hook `command` run by the shell in `folder` on the hook input `input`, with no run started.
fn run_hook(command: &str, folder: &Path, input: Value) -> String {
    use std::io::Write as _;
    use std::process::{Command, Stdio};
    let home = tempfile::tempdir().unwrap();
    let mut child = Command::new("sh")
        .arg("-c")
        .arg(command)
        .current_dir(folder)
        .env("METAAGENTIC_HOME", home.path())
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    child
        .stdin
        .take()
        .unwrap()
        .write_all(input.to_string().as_bytes())
        .unwrap();
    let output = child.wait_with_output().unwrap();
    assert!(
        output.status.success(),
        "{command}: {}",
        String::from_utf8_lossy(&output.stderr)
    );
    String::from_utf8(output.stdout).unwrap()
}

/// The commands of the hooks of `event` in the Claude Code settings `settings`, any matcher.
fn claude_commands(settings: &Value, event: &str) -> Vec<String> {
    settings["hooks"][event]
        .as_array()
        .unwrap()
        .iter()
        .flat_map(|group| group["hooks"].as_array().unwrap().iter())
        .map(|hook| hook["command"].as_str().unwrap().to_string())
        .collect()
}

fn guard_commands(commands: Vec<String>) -> Vec<String> {
    commands
        .into_iter()
        .filter(|command| command.contains("guard.py"))
        .collect()
}

#[test]
fn a_claude_install_adds_a_pre_tool_use_hook_on_the_agent_tool_and_a_stop_hook_running_the_copied_guard()
 {
    let (_store_root, store) = default_store();
    let (_root, folder) = project_with_space();
    let settings_file = folder.join(".claude").join("settings.json");
    fs::create_dir_all(settings_file.parent().unwrap()).unwrap();
    let other_hook =
        json!({"matcher": "Bash", "hooks": [{"type": "command", "command": "echo bash"}]});
    fs::write(
        &settings_file,
        json!({"permissions": {"allow": ["Read"]}, "hooks": {"PreToolUse": [other_hook]}})
            .to_string(),
    )
    .unwrap();

    install(&store, "claude", &folder).unwrap();

    let settings = read_json(&settings_file);
    assert_eq!(settings["permissions"], json!({"allow": ["Read"]}));
    let groups = settings["hooks"]["PreToolUse"].as_array().unwrap();
    assert!(groups.contains(&other_hook), "{settings}");
    let guard_group = groups
        .iter()
        .find(|group| {
            group["hooks"][0]["command"]
                .as_str()
                .unwrap()
                .contains("guard.py")
        })
        .unwrap();
    let matcher = guard_group["matcher"].as_str().unwrap();
    assert!(matcher.split('|').any(|tool| tool == "Agent"), "{matcher}");
    assert!(matcher.split('|').any(|tool| tool == "Task"), "{matcher}");
    assert_eq!(guard_group["hooks"][0]["type"], "command");

    let pre_agent = guard_commands(claude_commands(&settings, "PreToolUse"));
    let stop = guard_commands(claude_commands(&settings, "Stop"));
    assert_eq!((pre_agent.len(), stop.len()), (1, 1), "{settings}");
    let guard = folder
        .canonicalize()
        .unwrap()
        .join(".metaagentic")
        .join("tdd")
        .join("guard.py");
    assert!(guard.is_file());
    for command in pre_agent.iter().chain(&stop) {
        assert!(command.contains(&guard.display().to_string()), "{command}");
    }
    let denied = run_hook(
        &pre_agent[0],
        &folder,
        json!({"tool_name": "Agent", "tool_input": {"subagent_type": "tdd-plan"}, "cwd": folder}),
    );
    let denied: Value = serde_json::from_str(&denied).unwrap();
    assert_eq!(denied["hookSpecificOutput"]["permissionDecision"], "deny");
    assert!(
        denied["hookSpecificOutput"]["permissionDecisionReason"]
            .as_str()
            .unwrap()
            .contains("no run"),
        "{denied}"
    );
    assert_eq!(run_hook(&stop[0], &folder, json!({"cwd": folder})), "");
}

#[test]
fn a_cursor_install_adds_subagent_start_and_stop_hooks_running_the_copied_guard_and_keeps_another_hook()
 {
    let (_store_root, store) = default_store();
    let (_root, folder) = project_with_space();
    let hooks_file = folder.join(".cursor").join("hooks.json");
    fs::create_dir_all(hooks_file.parent().unwrap()).unwrap();
    let other_hook = json!({"command": "./format.sh"});
    fs::write(
        &hooks_file,
        json!({"version": 1, "hooks": {"afterFileEdit": [other_hook], "stop": [{"command": "./notify.sh"}]}})
            .to_string(),
    )
    .unwrap();

    install(&store, "cursor", &folder).unwrap();

    let hooks = read_json(&hooks_file);
    assert_eq!(hooks["version"], 1);
    assert_eq!(hooks["hooks"]["afterFileEdit"], json!([other_hook]));
    let commands = |event: &str| -> Vec<String> {
        hooks["hooks"][event]
            .as_array()
            .unwrap()
            .iter()
            .map(|hook| hook["command"].as_str().unwrap().to_string())
            .collect()
    };
    assert!(commands("stop").contains(&"./notify.sh".to_string()));
    let subagent_start = guard_commands(commands("subagentStart"));
    let stop = guard_commands(commands("stop"));
    assert_eq!((subagent_start.len(), stop.len()), (1, 1), "{hooks}");

    let denied = run_hook(
        &subagent_start[0],
        &folder,
        json!({"subagent_type": "tdd-develop", "cwd": folder}),
    );
    let denied: Value = serde_json::from_str(&denied).unwrap();
    assert_eq!(denied["permission"], "deny");
    let allowed = run_hook(&stop[0], &folder, json!({"cwd": folder}));
    assert_eq!(serde_json::from_str::<Value>(&allowed).unwrap(), json!({}));
}

#[test]
fn a_cursor_install_into_a_folder_with_no_hooks_file_writes_version_1() {
    let (_store_root, store) = default_store();
    let folder = tempfile::tempdir().unwrap();

    install(&store, "cursor", folder.path()).unwrap();

    let hooks = read_json(&folder.path().join(".cursor").join("hooks.json"));
    assert_eq!(hooks["version"], 1);
    for event in ["subagentStart", "stop"] {
        let command = hooks["hooks"][event][0]["command"].as_str().unwrap();
        assert!(command.contains("guard.py"), "{event}: {command}");
    }
}

#[test]
fn two_installs_leave_one_mcp_entry_and_one_guard_hook_of_each_event() {
    let (_store_root, store) = default_store();
    let folder = tempfile::tempdir().unwrap();

    for target in ["claude", "claude", "cursor", "cursor"] {
        install(&store, target, folder.path()).unwrap();
    }

    let settings = read_json(&folder.path().join(".claude").join("settings.json"));
    assert_eq!(settings["hooks"]["PreToolUse"].as_array().unwrap().len(), 1);
    assert_eq!(settings["hooks"]["Stop"].as_array().unwrap().len(), 1);
    assert_eq!(
        guard_commands(claude_commands(&settings, "PreToolUse")).len(),
        1
    );
    assert_eq!(guard_commands(claude_commands(&settings, "Stop")).len(), 1);
    let hooks = read_json(&folder.path().join(".cursor").join("hooks.json"));
    assert_eq!(hooks["hooks"]["subagentStart"].as_array().unwrap().len(), 1);
    assert_eq!(hooks["hooks"]["stop"].as_array().unwrap().len(), 1);
    for mcp_file in [".mcp.json", ".cursor/mcp.json"] {
        let servers = read_json(&folder.path().join(mcp_file))["mcpServers"].clone();
        assert_eq!(servers.as_object().unwrap().len(), 1, "{servers}");
    }
}

/// The store of `default_store` with an effort and max turns on `plan`, and a default effort on the workflow.
fn store_with_settings() -> (TempDir, Store, Workflow) {
    let (root, store) = default_store();
    let mut workflow = store.load_workflow("dev", "tdd").unwrap();
    workflow.settings.default_effort = Some(model::Effort::Medium);
    workflow.states[1].effort = Some(model::Effort::High);
    workflow.states[1].max_turns = Some(12);
    store.save_workflow("dev", &workflow).unwrap();
    (root, store, workflow)
}

/// The agent states of the workflow "tdd": `plan`, and `develop` in the box `phase`.
fn tdd_agent_states(workflow: &Workflow) -> [&State; 2] {
    [&workflow.states[1], &workflow.states[2].children[1]]
}

#[test]
fn the_agent_files_are_those_of_agent_file_and_a_claude_install_of_a_workflow_with_models_has_no_warning()
 {
    let (_store_root, store, workflow) = store_with_settings();
    let folder = tempfile::tempdir().unwrap();

    let installed = install(&store, "claude", folder.path()).unwrap();

    let agents = folder.path().join(".claude").join("agents");
    for state in tdd_agent_states(&workflow) {
        let expected = agent_file::agent_file(&workflow, state, Client::Claude);
        let name = format!("{}.md", agent_file::subagent(&workflow, state));
        assert_eq!(read(&agents.join(name)), expected.text);
    }
    let (header, _) = front_matter(&read(&agents.join("tdd-plan.md")));
    assert!(header.contains(&"effort: high".to_string()), "{header:?}");
    assert!(header.contains(&"maxTurns: 12".to_string()), "{header:?}");
    assert!(
        header.iter().any(|line| line.starts_with("tools: ")),
        "{header:?}"
    );
    assert!(installed.warnings.is_empty(), "{:?}", installed.warnings);
}

#[test]
fn a_cursor_install_writes_the_cursor_agent_files_and_returns_their_warnings() {
    let (_store_root, store, workflow) = store_with_settings();
    let folder = tempfile::tempdir().unwrap();

    let installed = install(&store, "cursor", folder.path()).unwrap();

    let agents = folder.path().join(".cursor").join("agents");
    let mut warnings = Vec::new();
    for state in tdd_agent_states(&workflow) {
        let expected = agent_file::agent_file(&workflow, state, Client::Cursor);
        let name = format!("{}.md", agent_file::subagent(&workflow, state));
        assert_eq!(read(&agents.join(name)), expected.text);
        warnings.extend(expected.warnings);
    }
    assert!(!warnings.is_empty());
    assert_eq!(installed.warnings, warnings);
}

#[test]
fn a_workflow_with_no_tools_file_has_no_tools_copy() {
    let (_store_root, store) = store_with_tdd(json!(["Read"]));
    fs::remove_file(store.workflow_file("dev", "tdd").with_extension("py")).unwrap();
    let folder = tempfile::tempdir().unwrap();

    let installed = install(&store, "claude", folder.path()).unwrap();

    assert!(
        !folder
            .path()
            .join(".metaagentic")
            .join("tdd")
            .join("tdd.py")
            .exists()
    );
    assert_eq!(
        as_paths(installed.files),
        expected_files(
            folder.path(),
            ".claude",
            ".mcp.json",
            ".claude/settings.json",
            &COPY[..=SERVER_SCRIPTS]
        )
    );
}

#[test]
fn the_skill_tells_to_pass_run_to_the_python_tools_that_the_hooks_refuse_another_subagent_and_run_cancel()
 {
    let skill = skill_text();
    let lower = skill.to_lowercase();

    assert!(skill.contains("run_cancel(run)"), "{skill}");
    assert!(lower.contains("hook"), "{skill}");
    assert!(lower.contains("not the current state"), "{skill}");
    let python_rule = skill
        .lines()
        .find(|line| line.contains("Python tool"))
        .expect("a rule about the Python tools");
    assert!(python_rule.contains("`run`"), "{python_rule}");
    assert!(python_rule.contains("tdd_progress"), "{python_rule}");
}

const TASKS_READY: &str = r#"tasks("ready")"#;

/// The states of the sub-workflow "dev-review-task": `dev` (agent with `tasks`) then `review` (agent with
/// `tasks` and `note`, the function of its own tools file), then `done`.
fn dev_review_states() -> Vec<State> {
    serde_json::from_value(json!([
        state("initial", "initial", json!({"transitions": [transition("", "dev", "")]})),
        state("dev", "agent", json!({
            "prompt": "Develop the task in its worktree.",
            "tools": ["Bash", "tasks"],
            "transitions": [transition("developed", "review", "")],
        })),
        state("review", "agent", json!({
            "prompt": "Review the task.",
            "tools": ["Read", "tasks", "note"],
            "transitions": [transition("approved", "done", ""), transition("rejected", "dev", "")],
        })),
        state("done", "final", json!({})),
    ]))
    .unwrap()
}

/// The states of "plan-dev-review": `planify` (agent with `tasks`), then `work`, then `end`.
fn plan_dev_review_states(work: Value) -> Vec<State> {
    serde_json::from_value(json!([
        state(
            "initial",
            "initial",
            json!({"transitions": [transition("", "planify", "")]})
        ),
        state(
            "planify",
            "agent",
            json!({
                "prompt": "Plan the tasks.",
                "tools": ["tasks"],
                "transitions": [transition("planned", "work", "")],
            })
        ),
        work,
        state("end", "final", json!({})),
    ]))
    .unwrap()
}

/// The sub-workflow state `work` that runs "dev-review-task", with the extra fields `fields`.
fn work_state(fields: Value) -> Value {
    let mut work = state(
        "work",
        "subworkflow",
        json!({
            "subworkflow": {"workspace": "dev", "workflow": "dev-review-task"},
            "transitions": [transition("finished", "end", "")],
        }),
    );
    for (key, value) in fields.as_object().unwrap() {
        work[key] = value.clone();
    }
    work
}

/// A store with the workspace "dev", the workflow "plan-dev-review" (tools file with `tasks`) whose states are
/// `plan_dev_review_states(work)`, and its sub-workflow "dev-review-task" (tools file with `note`).
fn store_with_plan_dev_review(work: Value) -> (TempDir, Store) {
    let root = tempfile::tempdir().unwrap();
    let store = Store::open(root.path()).unwrap();
    workspace_tools::create_workspace(&store, "Dev").unwrap();
    for (name, id, states, tools) in [
        (
            "Dev review task",
            "dev-review-task",
            dev_review_states(),
            "def note(text):\n    return text\n",
        ),
        (
            "Plan dev review",
            "plan-dev-review",
            plan_dev_review_states(work.clone()),
            "def tasks(command, run=None):\n    return []\n",
        ),
    ] {
        workflow_tools::create_workflow(&store, "dev", name).unwrap();
        let workflow = Workflow {
            states,
            ..store.load_workflow("dev", id).unwrap()
        };
        store.save_workflow("dev", &workflow).unwrap();
        python_tools::write_python_tools(&store, "dev", id, tools).unwrap();
    }
    (root, store)
}

fn parallel_store(worktree: bool) -> (TempDir, Store) {
    store_with_plan_dev_review(work_state(
        json!({"foreach": TASKS_READY, "worktree": worktree}),
    ))
}

fn install_plan_dev_review(store: &Store, target: &str, folder: &Path) -> Installed {
    install::install_workflow(store, "dev", "plan-dev-review", target, folder).unwrap()
}

fn plan_dev_review_skill(store: &Store, folder: &Path) -> String {
    install_plan_dev_review(store, "claude", folder);
    read(
        &folder
            .join(".claude")
            .join("skills")
            .join("plan-dev-review")
            .join("SKILL.md"),
    )
}

/// The files of an install of "plan-dev-review" for `client`; `copy` and `agents` the extra file names of the
/// copy and of the agents folder.
fn plan_dev_review_files(
    folder: &Path,
    client: &str,
    mcp_file: &str,
    hooks_file: &str,
    copy: &[&str],
    agents: &[&str],
) -> Vec<PathBuf> {
    let base = folder.canonicalize().unwrap();
    let mut files = vec![
        base.join(client)
            .join("skills")
            .join("plan-dev-review")
            .join("SKILL.md"),
        base.join(mcp_file),
        base.join(hooks_file),
    ];
    files.extend(
        agents
            .iter()
            .map(|name| base.join(client).join("agents").join(name)),
    );
    files.extend(
        COPY[..SERVER_SCRIPTS]
            .iter()
            .chain(copy)
            .map(|name| base.join(".metaagentic").join("plan-dev-review").join(name)),
    );
    sorted(files)
}

const PARALLEL_COPY: [&str; 4] = [
    "plan-dev-review.json",
    "plan-dev-review.py",
    "dev-review-task.json",
    "dev-review-task.py",
];

const PARALLEL_AGENTS: [&str; 3] = [
    "plan-dev-review-planify.md",
    "dev-review-task-dev.md",
    "dev-review-task-review.md",
];

#[test]
fn a_claude_install_copies_the_for_each_sub_workflow_and_its_tools_file_next_to_the_workflow_copy()
{
    let (_root, store) = parallel_store(true);
    let folder = tempfile::tempdir().unwrap();

    let installed = install_plan_dev_review(&store, "claude", folder.path());

    assert_eq!(
        as_paths(installed.files),
        plan_dev_review_files(
            folder.path(),
            ".claude",
            ".mcp.json",
            ".claude/settings.json",
            &PARALLEL_COPY,
            &PARALLEL_AGENTS
        )
    );
    let copy = folder.path().join(".metaagentic").join("plan-dev-review");
    for name in ["dev-review-task.json", "dev-review-task.py"] {
        let source = store.workspace_folder("dev").join(name);
        assert_eq!(read(&copy.join(name)), read(&source), "{name}");
    }
}

#[test]
fn a_cursor_install_writes_the_same_sub_workflow_files_under_cursor() {
    let (_root, store) = parallel_store(false);
    let folder = tempfile::tempdir().unwrap();

    let installed = install_plan_dev_review(&store, "cursor", folder.path());

    assert_eq!(
        as_paths(installed.files),
        plan_dev_review_files(
            folder.path(),
            ".cursor",
            ".cursor/mcp.json",
            ".cursor/hooks.json",
            &PARALLEL_COPY,
            &PARALLEL_AGENTS
        )
    );
}

#[test]
fn a_sub_workflow_with_no_tools_file_is_copied_without_one() {
    let (_root, store) = parallel_store(false);
    fs::remove_file(store.workspace_folder("dev").join("dev-review-task.py")).unwrap();
    let mut sub = store.load_workflow("dev", "dev-review-task").unwrap();
    sub.states[2].tools = vec!["Read".to_string(), "tasks".to_string()];
    store.save_workflow("dev", &sub).unwrap();
    let folder = tempfile::tempdir().unwrap();

    let installed = install_plan_dev_review(&store, "claude", folder.path());

    assert_eq!(
        as_paths(installed.files),
        plan_dev_review_files(
            folder.path(),
            ".claude",
            ".mcp.json",
            ".claude/settings.json",
            &PARALLEL_COPY[..3],
            &PARALLEL_AGENTS
        )
    );
}

#[test]
fn the_agent_files_of_the_sub_workflow_are_named_after_it_and_call_the_tools_of_the_parent_server()
{
    let (_root, store) = parallel_store(true);
    let folder = tempfile::tempdir().unwrap();

    install_plan_dev_review(&store, "claude", folder.path());

    let agents = folder.path().join(".claude").join("agents");
    let (header, body) = front_matter(&read(&agents.join("dev-review-task-dev.md")));
    assert!(
        header.contains(&"name: dev-review-task-dev".to_string()),
        "{header:?}"
    );
    assert!(
        header.contains(&"tools: Bash, mcp__plan-dev-review__tasks".to_string()),
        "{header:?}"
    );
    assert_eq!(body, "Develop the task in its worktree.");
    let (header, _) = front_matter(&read(&agents.join("dev-review-task-review.md")));
    assert!(
        header.contains(
            &"tools: Read, mcp__plan-dev-review__tasks, mcp__plan-dev-review__note".to_string()
        ),
        "{header:?}"
    );
}

#[test]
fn an_unknown_tool_of_a_sub_workflow_state_is_an_error_and_writes_nothing() {
    let (_root, store) = parallel_store(false);
    let mut sub = store.load_workflow("dev", "dev-review-task").unwrap();
    sub.states[1].tools.push("deploy".to_string());
    store.save_workflow("dev", &sub).unwrap();
    let folder = tempfile::tempdir().unwrap();

    let error =
        install::install_workflow(&store, "dev", "plan-dev-review", "claude", folder.path())
            .unwrap_err();

    assert!(error.contains("deploy"), "{error}");
    assert!(error.contains("dev"), "{error}");
    assert_eq!(fs::read_dir(folder.path()).unwrap().count(), 0);
}

/// Checks that `block` (lowercase) tells that N runs run at the same time, one per item, all their subagents in
/// one single message, each with its run name `<run>/<item>`, ending by itself at its Final step.
fn assert_parallel_text(block: &str) {
    for words in [
        "at the same time",
        "one per item",
        "one single message",
        "`<run>/<item>`",
        "final step",
    ] {
        assert!(block.contains(words), "{words}: {block}");
    }
    assert!(block.contains(&TASKS_READY.to_lowercase()), "{block}");
}

#[test]
fn the_skill_tells_that_a_for_each_sub_workflow_state_runs_its_runs_at_the_same_time() {
    let (_root, store) = parallel_store(false);
    let folder = tempfile::tempdir().unwrap();

    let skill = plan_dev_review_skill(&store, folder.path());

    let work = block_of(&skill, "`work` (").join("\n").to_lowercase();
    assert_parallel_text(&work);
    assert!(work.contains("`dev-review-task`"), "{work}");
    assert!(!work.contains("worktree"), "{work}");
}

#[test]
fn the_skill_of_a_for_each_sub_workflow_state_with_a_worktree_names_the_folder_of_run_status() {
    let (_root, store) = parallel_store(true);
    let folder = tempfile::tempdir().unwrap();

    let skill = plan_dev_review_skill(&store, folder.path());

    let work = block_of(&skill, "`work` (").join("\n").to_lowercase();
    assert_parallel_text(&work);
    assert!(work.contains("worktree"), "{work}");
    assert!(work.contains("folder"), "{work}");
    assert!(work.contains("run_status"), "{work}");
}

#[test]
fn the_skill_tells_that_a_for_each_box_runs_its_runs_at_the_same_time() {
    let (_root, store) = store_with_plan_dev_review(state(
        "work",
        "human",
        json!({
            "foreach": TASKS_READY,
            "transitions": [transition("finished", "end", "")],
            "children": [
                state("work-initial", "initial", json!({"transitions": [transition("", "build", "")]})),
                state("build", "agent", json!({
                    "prompt": "Build the task.",
                    "tools": ["tasks"],
                    "transitions": [transition("built", "work-end", "")],
                })),
                state("work-end", "final", json!({})),
            ],
        }),
    ));
    let folder = tempfile::tempdir().unwrap();

    let skill = plan_dev_review_skill(&store, folder.path());

    let work = block_of(&skill, "`work` (").join("\n").to_lowercase();
    assert_parallel_text(&work);
    assert!(
        skill.contains("plan-dev-review-build"),
        "the states of the box are listed: {skill}"
    );
    assert!(!skill.contains("dev-review-task"), "{skill}");
}

#[test]
fn the_skill_has_a_section_per_sub_workflow_listing_its_states() {
    let (_root, store) = parallel_store(false);
    let folder = tempfile::tempdir().unwrap();

    let skill = plan_dev_review_skill(&store, folder.path());

    let section = skill
        .split("\n## ")
        .find(|section| section.starts_with("Sub-workflow") && section.contains("dev-review-task"))
        .unwrap_or_else(|| panic!("no section of the sub-workflow: {skill}"));
    let dev = block_of(section, "`dev` (").join("\n");
    assert!(dev.contains("`dev-review-task-dev`"), "{dev}");
    assert!(dev.contains("developed"), "{dev}");
    let review = block_of(section, "`review` (").join("\n");
    assert!(review.contains("`dev-review-task-review`"), "{review}");
    assert!(review.contains("rejected"), "{review}");
    assert!(section.contains("`done` ("), "{section}");
}

#[test]
fn a_sub_workflow_state_with_no_for_each_is_installed_as_before() {
    let (_root, store) = store_with_plan_dev_review(work_state(json!({})));
    let folder = tempfile::tempdir().unwrap();

    let installed = install_plan_dev_review(&store, "claude", folder.path());

    assert_eq!(
        as_paths(installed.files),
        plan_dev_review_files(
            folder.path(),
            ".claude",
            ".mcp.json",
            ".claude/settings.json",
            &PARALLEL_COPY[..2],
            &PARALLEL_AGENTS[..1]
        )
    );
    let skill = read(
        &folder
            .path()
            .join(".claude")
            .join("skills")
            .join("plan-dev-review")
            .join("SKILL.md"),
    );
    assert!(skill.contains("run that workflow"), "{skill}");
    let lower = skill.to_lowercase();
    assert!(!lower.contains("at the same time"), "{skill}");
    assert!(!lower.contains("<run>/<item>"), "{skill}");
    assert!(!skill.contains("dev-review-task"), "{skill}");
}

#[test]
fn a_box_gets_no_agent_file_and_holds_its_agent_in_the_skill_and_the_workflow_copy() {
    let (_root, store) = store_with_plan_dev_review(state(
        "work",
        "box",
        json!({
            "foreach": TASKS_READY,
            "max_parallel": 2,
            "transitions": [transition("finished", "end", "")],
            "children": [
                state("work-initial", "initial", json!({"transitions": [transition("", "build", "")]})),
                state("build", "agent", json!({
                    "prompt": "Build the task.",
                    "tools": ["tasks"],
                    "transitions": [transition("built", "work-end", "")],
                })),
                state("work-end", "final", json!({})),
            ],
        }),
    ));
    let folder = tempfile::tempdir().unwrap();

    let installed = install_plan_dev_review(&store, "claude", folder.path());

    let agents = folder
        .path()
        .canonicalize()
        .unwrap()
        .join(".claude")
        .join("agents");
    let files = as_paths(installed.files);
    assert!(
        files.contains(&agents.join("plan-dev-review-build.md")),
        "{files:?}"
    );
    assert!(
        !files.contains(&agents.join("plan-dev-review-work.md")),
        "{files:?}"
    );
    assert!(!agents.join("plan-dev-review-work.md").exists());
    let skill = read(
        &folder
            .path()
            .join(".claude")
            .join("skills")
            .join("plan-dev-review")
            .join("SKILL.md"),
    );
    let work_line = skill
        .lines()
        .find(|line| line.contains("`work` ("))
        .unwrap_or_else(|| panic!("{skill}"));
    assert!(work_line.ends_with(": box"), "{work_line}");
    let build_line = skill
        .lines()
        .find(|line| line.contains("`build` ("))
        .unwrap_or_else(|| panic!("{skill}"));
    let indent = |line: &str| line.len() - line.trim_start().len();
    assert!(indent(build_line) > indent(work_line), "{skill}");
    assert!(!skill.contains("tool state"), "{skill}");
    assert!(
        skill.contains("For a box, run the states it holds, from its Initial step to its Final step"),
        "{skill}"
    );
    let copy = read_json(
        &folder
            .path()
            .join(".metaagentic")
            .join("plan-dev-review")
            .join("plan-dev-review.json"),
    );
    let work = copy["states"]
        .as_array()
        .unwrap()
        .iter()
        .find(|state| state["id"] == "work")
        .unwrap();
    assert_eq!(work["kind"], "box");
    assert!(
        work["children"]
            .as_array()
            .unwrap()
            .iter()
            .any(|child| child["id"] == "build" && child["kind"] == "agent"),
        "{work}"
    );
}
