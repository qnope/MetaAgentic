//! The install of a workflow into a project folder, for Claude Code or Cursor: a skill that drives the
//! workflow through its MCP server, one agent file per agent state, and the server in the MCP file of the
//! project, the other servers of this file kept.

use std::fmt::Write as _;
use std::fs;
use std::path::{Path, PathBuf};

use model::{State, StateKind, Store, Workflow};
use serde_json::{Map, Value, json};

/// The tools of the client that a state may declare (`BUILT_IN_TOOLS` of the tool checklist of the panel).
const BUILT_IN_TOOLS: [&str; 6] = ["Read", "Write", "Edit", "Bash", "WebSearch", "Git"];

/// The tools of the workflow server that follow a run.
const PROGRESS_TOOLS: [&str; 5] = [
    "run_start",
    "run_event",
    "run_status",
    "run_next",
    "run_branch_done",
];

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
}

/// Writes the workflow into `folder` for the client `target` (`claude` or `cursor`), its MCP entry running
/// `server` on the workflow file; returns the absolute paths of the written files. Nothing is written when
/// the target is unknown, the workflow is missing or a state declares an unknown tool.
pub fn install_workflow(
    store: &Store,
    server: &Path,
    workspace_id: &str,
    workflow_id: &str,
    target: &str,
    folder: &Path,
) -> Result<Vec<String>, String> {
    let target = Target::parse(target)?;
    let mcp_entry =
        crate::mcp_config::mcp_config(store, server, workspace_id, workflow_id)?["mcpServers"]
            [workflow_id]
            .take();
    let workflow = store
        .load_workflow(workspace_id, workflow_id)
        .map_err(|error| error.to_string())?;
    check_tools(store, workspace_id, &workflow)?;

    let folder = std::path::absolute(folder).map_err(|error| file_error(folder, error))?;
    let client = target.client_folder(&folder);
    let mcp_file = target.mcp_file(&folder);
    let mut files = vec![(
        client.join("skills").join(&workflow.id).join("SKILL.md"),
        skill(&workflow),
    )];
    for state in agent_states(&workflow.states) {
        files.push((
            client
                .join("agents")
                .join(format!("{}.md", subagent(&workflow, state))),
            agent_file(&workflow, state),
        ));
    }
    files.push((
        mcp_file.clone(),
        with_server(&mcp_file, workflow_id, mcp_entry)?,
    ));

    files
        .into_iter()
        .map(|(path, text)| write(&path, &text))
        .collect()
}

/// An error that names each declared tool that is neither built in, a progress tool, nor a public function of
/// the tools file, with its state.
fn check_tools(store: &Store, workspace_id: &str, workflow: &Workflow) -> Result<(), String> {
    let python_tools = tools::python_tools::list_python_tools(store, workspace_id, &workflow.id)?;
    let python_tools: Vec<&str> = python_tools
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .collect();
    let known = |tool: &str| {
        BUILT_IN_TOOLS.contains(&tool)
            || PROGRESS_TOOLS.contains(&tool)
            || python_tools.contains(&tool)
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

/// The name of the subagent of an agent state.
fn subagent(workflow: &Workflow, state: &State) -> String {
    format!("{}-{}", workflow.id, state.id)
}

/// The agent file of an agent state: its front matter, then its prompt.
fn agent_file(workflow: &Workflow, state: &State) -> String {
    let mut header = format!(
        "name: {}\ndescription: {}\n",
        subagent(workflow, state),
        one_line(&format!(
            "Runs the step {} of the workflow {}.",
            state.name, workflow.name
        ))
    );
    if let Some(model) = state.model.as_deref().filter(|model| !model.is_empty()) {
        let _ = writeln!(header, "model: {model}");
    }
    format!("---\n{header}---\n\n{}\n", state.prompt.trim())
}

/// The skill that drives the workflow: its graph and the rules to follow a run with the MCP server.
fn skill(workflow: &Workflow) -> String {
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
6. The run ends when it reaches a Final step of the top level.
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

/// `text` on one line, for a front matter value.
fn one_line(text: &str) -> String {
    text.split_whitespace().collect::<Vec<_>>().join(" ")
}

/// The text of the MCP file `path` with `entry` under `mcpServers.<name>`, its other content kept.
fn with_server(path: &Path, name: &str, entry: Value) -> Result<String, String> {
    let mut config = match fs::read_to_string(path) {
        Ok(text) if !text.trim().is_empty() => serde_json::from_str::<Value>(&text)
            .map_err(|error| format!("{} is not valid JSON: {error}", path.display()))?,
        Ok(_) => json!({}),
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => json!({}),
        Err(error) => return Err(file_error(path, error)),
    };
    let config_object = config
        .as_object_mut()
        .ok_or_else(|| format!("{} is not a JSON object", path.display()))?;
    let servers = config_object
        .entry("mcpServers")
        .or_insert_with(|| Value::Object(Map::new()))
        .as_object_mut()
        .ok_or_else(|| format!("mcpServers of {} is not a JSON object", path.display()))?;
    servers.insert(name.to_string(), entry);
    serde_json::to_string_pretty(&config)
        .map(|text| text + "\n")
        .map_err(|error| error.to_string())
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
