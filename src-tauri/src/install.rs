//! The install of a workflow into a project folder, for Claude Code or Cursor: a skill that drives the
//! workflow through its MCP server, one agent file per agent state, a copy of the server and of the workflow in
//! `.metaagentic/<workflow id>/`, the server in the MCP file of the project and the guard hooks in the hooks file
//! of the client, the other content of these files kept.

use std::fmt::Write as _;
use std::fs;
use std::path::{Path, PathBuf};

use model::{State, StateKind, Store, Workflow};
use serde::Serialize;
use serde_json::{Map, Value, json};

use crate::agent_file::{Client, agent_file, subagent};

/// The tools of the client that a state may declare (`BUILT_IN_TOOLS` of the tool checklist of the panel).
const BUILT_IN_TOOLS: [&str; 6] = ["Read", "Write", "Edit", "Bash", "WebSearch", "Git"];

/// The tools of the workflow server that follow a run.
const PROGRESS_TOOLS: [&str; 6] = [
    "run_start",
    "run_event",
    "run_status",
    "run_next",
    "run_branch_done",
    "run_cancel",
];

/// The folder of the project that holds the copies of the installed workflows, one folder per workflow.
const COPY_FOLDER: &str = ".metaagentic";

/// The result of an install: the absolute paths of the written files, and the warnings about the settings that
/// the client does not apply.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct Installed {
    pub files: Vec<String>,
    pub warnings: Vec<String>,
}

/// The client that the workflow is installed for.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Target {
    Claude,
    Cursor,
}

impl Target {
    fn parse(name: &str) -> Result<Self, String> {
        match name {
            "claude" => Ok(Self::Claude),
            "cursor" => Ok(Self::Cursor),
            _ => Err(format!(
                "Unknown install target {name}: the targets are claude and cursor"
            )),
        }
    }

    fn client(self) -> Client {
        match self {
            Self::Claude => Client::Claude,
            Self::Cursor => Client::Cursor,
        }
    }

    /// The name of the client in the arguments of `guard.py`.
    fn guard_name(self) -> &'static str {
        match self {
            Self::Claude => "claude",
            Self::Cursor => "cursor",
        }
    }

    /// The folder of the client in the project: the parent of its `skills` and `agents` folders.
    fn client_folder(self, folder: &Path) -> PathBuf {
        match self {
            Self::Claude => folder.join(".claude"),
            Self::Cursor => folder.join(".cursor"),
        }
    }

    fn mcp_file(self, folder: &Path) -> PathBuf {
        match self {
            Self::Claude => folder.join(".mcp.json"),
            Self::Cursor => folder.join(".cursor").join("mcp.json"),
        }
    }

    /// The file of the client that holds its hooks.
    fn hooks_file(self, folder: &Path) -> PathBuf {
        match self {
            Self::Claude => folder.join(".claude").join("settings.json"),
            Self::Cursor => folder.join(".cursor").join("hooks.json"),
        }
    }
}

/// The copy of a workflow in a project: `<project>/.metaagentic/<workflow id>/`.
struct ProjectCopy {
    folder: PathBuf,
    workflow_file: PathBuf,
}

impl ProjectCopy {
    fn new(project: &Path, workflow_id: &str) -> Self {
        let folder = project.join(COPY_FOLDER).join(workflow_id);
        let workflow_file = folder.join(format!("{workflow_id}.json"));
        Self {
            folder,
            workflow_file,
        }
    }

    fn server(&self) -> PathBuf {
        self.folder.join("server.py")
    }

    fn guard(&self) -> PathBuf {
        self.folder.join("guard.py")
    }

    /// The command that runs the guard hook `hook` (`pre-agent` or `stop`) of `target` on this workflow.
    fn guard_command(&self, target: Target, hook: &str) -> String {
        format!(
            "python3 {} {} {hook} {}",
            shell_quote(&self.guard()),
            target.guard_name(),
            shell_quote(&self.workflow_file)
        )
    }

    /// The command of a hook runs the guard of this copy.
    fn is_guard_command(&self, command: &str) -> bool {
        command.contains(&shell_quote(&self.guard()))
    }

    /// Writes the server, the workflow file `workflow_file` and its tools file when there is one (else removes
    /// an older copy of it); returns the absolute paths of the written files.
    fn write(&self, workflow_file: &Path) -> Result<Vec<String>, String> {
        crate::server_bundle::write_server(&self.folder)?;
        let mut copied = vec![(workflow_file.to_path_buf(), self.workflow_file.clone())];
        let tools_file = workflow_file.with_extension("py");
        let tools_copy = self.workflow_file.with_extension("py");
        if tools_file.is_file() {
            copied.push((tools_file, tools_copy));
        } else if tools_copy.exists() {
            fs::remove_file(&tools_copy).map_err(|error| file_error(&tools_copy, error))?;
        }
        for (from, to) in &copied {
            fs::copy(from, to).map_err(|error| file_error(from, error))?;
        }
        let mut files = Vec::new();
        for entry in fs::read_dir(&self.folder).map_err(|error| file_error(&self.folder, error))? {
            let path = entry
                .map_err(|error| file_error(&self.folder, error))?
                .path();
            if path.is_file() {
                files.push(path.display().to_string());
            }
        }
        files.sort();
        Ok(files)
    }
}

/// Writes the workflow into `folder` for the client `target` (`claude` or `cursor`): its skill, its agent files,
/// a copy of the server and of the workflow, its MCP entry running this copy, and the guard hooks. Nothing is
/// written when the target is unknown, the workflow is missing, a state declares an unknown tool or a file to
/// update is not valid JSON.
pub fn install_workflow(
    store: &Store,
    workspace_id: &str,
    workflow_id: &str,
    target: &str,
    folder: &Path,
) -> Result<Installed, String> {
    let target = Target::parse(target)?;
    let workflow = store
        .load_workflow(workspace_id, workflow_id)
        .map_err(|error| error.to_string())?;
    let python_tools = python_tool_names(store, workspace_id, &workflow.id)?;
    check_tools(&workflow, &python_tools)?;

    fs::create_dir_all(folder).map_err(|error| file_error(folder, error))?;
    let folder = folder
        .canonicalize()
        .map_err(|error| file_error(folder, error))?;
    let copy = ProjectCopy::new(&folder, &workflow.id);
    let client = target.client_folder(&folder);
    let mut files = vec![(
        client.join("skills").join(&workflow.id).join("SKILL.md"),
        skill(&workflow, &python_tools),
    )];
    let mut warnings = Vec::new();
    for state in agent_states(&workflow.states) {
        let agent = agent_file(&workflow, state, target.client());
        warnings.extend(agent.warnings);
        files.push((
            client
                .join("agents")
                .join(format!("{}.md", subagent(&workflow, state))),
            agent.text,
        ));
    }
    let mcp_file = target.mcp_file(&folder);
    let mcp_entry = json!({
        "command": "python3",
        "args": [copy.server().display().to_string(), copy.workflow_file.display().to_string()],
    });
    files.push((
        mcp_file.clone(),
        with_server(&mcp_file, &workflow.id, mcp_entry)?,
    ));
    let hooks_file = target.hooks_file(&folder);
    files.push((
        hooks_file.clone(),
        with_guard_hooks(&hooks_file, target, &copy)?,
    ));

    let mut written = copy.write(&store.workflow_file(workspace_id, workflow_id))?;
    for (path, text) in files {
        written.push(write(&path, &text)?);
    }
    Ok(Installed {
        files: written,
        warnings,
    })
}

/// The public functions of the tools file of the workflow.
fn python_tool_names(
    store: &Store,
    workspace_id: &str,
    workflow_id: &str,
) -> Result<Vec<String>, String> {
    let python_tools = tools::python_tools::list_python_tools(store, workspace_id, workflow_id)?;
    Ok(python_tools
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .map(str::to_string)
        .collect())
}

/// An error that names each declared tool that is neither built in, a progress tool, nor a public function of
/// the tools file, with its state.
fn check_tools(workflow: &Workflow, python_tools: &[String]) -> Result<(), String> {
    let known = |tool: &String| {
        BUILT_IN_TOOLS.contains(&tool.as_str())
            || PROGRESS_TOOLS.contains(&tool.as_str())
            || python_tools.contains(tool)
    };
    let unknown: Vec<String> = all_states(&workflow.states)
        .into_iter()
        .flat_map(|state| {
            state
                .tools
                .iter()
                .filter(|tool| !known(tool))
                .map(move |tool| format!("{tool} (state {})", state.id))
        })
        .collect();
    if unknown.is_empty() {
        Ok(())
    } else {
        Err(format!(
            "Unknown tools: {}. A declared tool is a built-in tool, a progress tool of the workflow \
             server or a public function of {}.py.",
            unknown.join(", "),
            workflow.id
        ))
    }
}

/// Every state of `states`, at any depth, each before its children.
fn all_states(states: &[State]) -> Vec<&State> {
    states
        .iter()
        .flat_map(|state| std::iter::once(state).chain(all_states(&state.children)))
        .collect()
}

fn agent_states(states: &[State]) -> Vec<&State> {
    all_states(states)
        .into_iter()
        .filter(|state| state.kind == StateKind::Agent)
        .collect()
}

/// The skill that drives the workflow: its graph and the rules to follow a run with the MCP server.
fn skill(workflow: &Workflow, python_tools: &[String]) -> String {
    let id = &workflow.id;
    let description = one_line(&format!(
        "Runs the workflow {} step by step with its MCP server {id}, one subagent per agent step.",
        workflow.name
    ));
    let mut text = format!("---\nname: {id}\ndescription: {description}\n---\n\n");
    let _ = writeln!(text, "# Workflow {}\n", workflow.name);
    let _ = writeln!(
        text,
        "Run this workflow with the tools of the MCP server `{id}`. The server only keeps the run: you do \
         the work of each state, with its subagent for an agent state.\n"
    );
    text.push_str(RULES);
    if !python_tools.is_empty() {
        let names: Vec<String> = python_tools
            .iter()
            .map(|tool| format!("`{tool}`"))
            .collect();
        let _ = writeln!(
            text,
            "\nEach Python tool of the workflow ({}) that has a `run` argument keeps one state per run: pass it \
             the run name as `run`, the same as to the run calls.",
            names.join(", ")
        );
    }
    text.push_str("\n## States\n\n");
    text.push_str(
        "Each state with its kind, how to run it and how to leave it. A box holds a level of its own: \
         its Initial step leads to its first state, and its Final steps end the box.\n\n",
    );
    write_level(&mut text, workflow, &workflow.states, 0);
    text
}

/// The rules of a run, the same for every workflow.
const RULES: &str = "## How to run it

1. Choose a run name, for example the name of the feature or of the task, and start the run with \
`run_start(run)`. Pass the same run name as `run` to every later call: `run_event`, `run_next`, `run_status` and \
`run_branch_done`. Call `run_status(run)` whenever you need the current state.
2. For an agent state, start its subagent (named below) with the input that the state needs, and wait for \
its result.
3. For a \"for each\" agent state, the server opens one branch per item of its call. Run real parallelism: \
start one subagent per open branch, all in one single message, each given its branch item. When each \
subagent ends, call `run_branch_done(run, branch)` with its branch; this can open new branches. Then start \
the subagents of the newly opened branches, again all in one single message. Leave the state only when no \
branch is open.
4. For a tool state, call its tools; for a human state, ask the user and wait for the answer; for a \
sub-workflow state, run that workflow.
5. To leave a state whose transitions, or those of a box that holds it, have conditions, call \
`run_next(run)`: the server checks the conditions and moves the run. Otherwise call `run_event(run, event)` \
with the event of the transition to follow. When a call is an error, read it, do the missing work and try \
again.
6. The run ends when it reaches a Final step of the top level. To abandon a run, call `run_cancel(run)`.
7. The hooks of the client guard the run: they refuse to start a subagent of this workflow that is not the \
current state of an unfinished run, and they refuse to stop while a run is unfinished. When a hook refuses, \
read its reason and do the call it names.
";

/// The states of a level as markdown blocks, one per state, separated by blank lines.
fn write_level(text: &mut String, workflow: &Workflow, states: &[State], depth: usize) {
    let indent = "  ".repeat(depth);
    for state in states {
        let _ = writeln!(
            text,
            "{indent}- `{}` ({}): {}",
            state.id,
            state.name,
            kind_label(state.kind)
        );
        if state.kind == StateKind::Agent {
            let _ = writeln!(
                text,
                "{indent}  - Run: the subagent `{}`.",
                subagent(workflow, state)
            );
        }
        if let Some(call) = &state.foreach {
            let _ = writeln!(
                text,
                "{indent}  - For each item of `{call}`: one subagent per open branch, all in one single \
                 message, then `run_branch_done(run, branch)` when each ends."
            );
        }
        write_transitions(text, state, &indent);
        text.push('\n');
        if !state.children.is_empty() {
            write_level(text, workflow, &state.children, depth + 1);
        }
    }
}

fn write_transitions(text: &mut String, state: &State, indent: &str) {
    if state.transitions.is_empty() {
        return;
    }
    let has_conditions = state
        .transitions
        .iter()
        .any(|transition| !transition.cond.is_empty());
    let leave = match state.kind {
        StateKind::Initial => "Starts at",
        _ if has_conditions => "Leave with `run_next(run)`, which follows the first true condition",
        _ => "Leave with `run_event(run, event)`",
    };
    let _ = writeln!(text, "{indent}  - {leave}:");
    for transition in &state.transitions {
        let mut line = format!("{indent}    - ");
        if !transition.event.is_empty() {
            let _ = write!(line, "event `{}` ", transition.event);
        }
        let _ = write!(line, "to `{}`", transition.target);
        if !transition.cond.is_empty() {
            let _ = write!(line, " when `{}`", transition.cond);
        }
        let _ = writeln!(text, "{line}");
    }
}

fn kind_label(kind: StateKind) -> &'static str {
    match kind {
        StateKind::Initial => "initial step",
        StateKind::Agent => "agent",
        StateKind::Tool => "tool",
        StateKind::Human => "human",
        StateKind::Subworkflow => "sub-workflow",
        StateKind::Final => "final step",
    }
}

/// The text of the MCP file `path` with `entry` under `mcpServers.<name>`, its other content kept.
fn with_server(path: &Path, name: &str, entry: Value) -> Result<String, String> {
    let mut config = read_json_object(path)?;
    object_entry(&mut config, "mcpServers", path)?.insert(name.to_string(), entry);
    to_text(&config)
}

/// The text of the hooks file `path` of `target` with the two guard hooks of `copy`, its other hooks kept and
/// the older guard hooks of `copy` replaced.
fn with_guard_hooks(path: &Path, target: Target, copy: &ProjectCopy) -> Result<String, String> {
    let mut config = read_json_object(path)?;
    if target == Target::Cursor {
        config.insert("version".to_string(), json!(1));
    }
    let hooks = object_entry(&mut config, "hooks", path)?;
    let events = match target {
        Target::Claude => [("PreToolUse", "pre-agent"), ("Stop", "stop")],
        Target::Cursor => [("subagentStart", "pre-agent"), ("stop", "stop")],
    };
    for (event, hook) in events {
        let entries = array_entry(hooks, event, path)?;
        let command = copy.guard_command(target, hook);
        match target {
            Target::Claude => {
                entries.retain_mut(|group| !remove_guard_hooks(group, copy));
                let mut group = json!({"hooks": [{"type": "command", "command": command}]});
                if event == "PreToolUse" {
                    group["matcher"] = json!("Agent|Task");
                }
                entries.push(group);
            }
            Target::Cursor => {
                entries.retain(|entry| !is_guard_hook(entry, copy));
                entries.push(json!({"command": command}));
            }
        }
    }
    to_text(&config)
}

/// Removes the guard hooks of `copy` from the Claude Code matcher group `group`; true when it held only those.
fn remove_guard_hooks(group: &mut Value, copy: &ProjectCopy) -> bool {
    let Some(hooks) = group.get_mut("hooks").and_then(Value::as_array_mut) else {
        return false;
    };
    let count = hooks.len();
    hooks.retain(|hook| !is_guard_hook(hook, copy));
    hooks.len() < count && hooks.is_empty()
}

fn is_guard_hook(hook: &Value, copy: &ProjectCopy) -> bool {
    hook.get("command")
        .and_then(Value::as_str)
        .is_some_and(|command| copy.is_guard_command(command))
}

/// The JSON object of the file `path`; empty when the file is missing or blank.
fn read_json_object(path: &Path) -> Result<Map<String, Value>, String> {
    let config = match fs::read_to_string(path) {
        Ok(text) if !text.trim().is_empty() => serde_json::from_str::<Value>(&text)
            .map_err(|error| format!("{} is not valid JSON: {error}", path.display()))?,
        Ok(_) => json!({}),
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => json!({}),
        Err(error) => return Err(file_error(path, error)),
    };
    match config {
        Value::Object(object) => Ok(object),
        _ => Err(format!("{} is not a JSON object", path.display())),
    }
}

/// The object under `key` in `object`, created when absent; an error when it is not an object.
fn object_entry<'a>(
    object: &'a mut Map<String, Value>,
    key: &str,
    path: &Path,
) -> Result<&'a mut Map<String, Value>, String> {
    object
        .entry(key)
        .or_insert_with(|| Value::Object(Map::new()))
        .as_object_mut()
        .ok_or_else(|| format!("{key} of {} is not a JSON object", path.display()))
}

/// The array under `key` in `object`, created when absent; an error when it is not an array.
fn array_entry<'a>(
    object: &'a mut Map<String, Value>,
    key: &str,
    path: &Path,
) -> Result<&'a mut Vec<Value>, String> {
    object
        .entry(key)
        .or_insert_with(|| Value::Array(Vec::new()))
        .as_array_mut()
        .ok_or_else(|| format!("{key} of {} is not a JSON array", path.display()))
}

fn to_text(config: &Map<String, Value>) -> Result<String, String> {
    serde_json::to_string_pretty(config)
        .map(|text| text + "\n")
        .map_err(|error| error.to_string())
}

/// `text` on one line, for a front matter value.
fn one_line(text: &str) -> String {
    text.split_whitespace().collect::<Vec<_>>().join(" ")
}

/// `path` as one word of a POSIX shell command: as it is when it holds only safe characters, else single-quoted.
fn shell_quote(path: &Path) -> String {
    let text = path.display().to_string();
    let safe = !text.is_empty()
        && text
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || "/._-+:@,=".contains(c));
    if safe {
        text
    } else {
        format!("'{}'", text.replace('\'', r"'\''"))
    }
}

/// Writes `text` to `path`, its folders created; returns its absolute path.
fn write(path: &Path, text: &str) -> Result<String, String> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|error| file_error(parent, error))?;
    }
    fs::write(path, text).map_err(|error| file_error(path, error))?;
    let path = path
        .canonicalize()
        .map_err(|error| file_error(path, error))?;
    Ok(path.display().to_string())
}

fn file_error(path: &Path, error: std::io::Error) -> String {
    format!("{}: {error}", path.display())
}
