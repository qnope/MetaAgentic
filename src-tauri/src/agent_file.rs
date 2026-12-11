//! The agent file of an agent state for Claude Code or Cursor: a front matter with the model, effort, max turns
//! and allowed tools that the client can express, then the prompt; and a warning for each setting it cannot.

use std::fmt::Write as _;

use model::{Effort, State, Workflow};

use crate::inherited_model::{INHERIT, resolved_model};

/// The client that reads the agent file.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Client {
    Claude,
    Cursor,
}

/// The text of an agent file and the warnings about the settings of its state that the client does not apply.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct AgentFile {
    pub text: String,
    pub warnings: Vec<String>,
}

/// The built-in tools that a state may declare, with their Claude Code name.
const BUILT_IN_TOOLS: [(&str, &str); 6] = [
    ("Read", "Read"),
    ("Write", "Write"),
    ("Edit", "Edit"),
    ("Bash", "Bash"),
    ("WebSearch", "WebSearch"),
    ("Git", "Bash"),
];

/// The declared tools that let a Cursor agent change files.
const WRITING_TOOLS: [&str; 4] = ["Write", "Edit", "Bash", "Git"];

/// The name of the subagent of an agent state.
pub fn subagent(workflow: &Workflow, state: &State) -> String {
    format!("{}-{}", workflow.id, state.id)
}

/// The agent file of the agent `state` of `workflow` for `client`; its effort defaults to that of the workflow
/// settings, and its model is resolved by `resolved_model`.
pub fn agent_file(workflow: &Workflow, state: &State, client: Client) -> AgentFile {
    agent_file_on_server(workflow, state, client, &workflow.id)
}

/// The agent file of `agent_file`, whose declared tools that are not built in are tools of the MCP server
/// named `server`: the server of the workflow that runs `workflow` as a sub-workflow.
pub fn agent_file_on_server(
    workflow: &Workflow,
    state: &State,
    client: Client,
    server: &str,
) -> AgentFile {
    let mut header = format!(
        "name: {}\ndescription: {}\n",
        subagent(workflow, state),
        one_line(&format!(
            "Runs the step {} of the workflow {}.",
            state.name, workflow.name
        ))
    );
    let model = resolved_model(workflow, state);
    let model = model.as_deref();
    let effort = state
        .effort
        .or(workflow.settings.default_effort)
        .map(effort_word);
    let mut warnings = Vec::new();
    match client {
        Client::Claude => {
            if let Some(model) = model {
                let _ = writeln!(header, "model: {model}");
            }
            if let Some(effort) = effort {
                let _ = writeln!(header, "effort: {effort}");
            }
            if let Some(max_turns) = state.max_turns {
                let _ = writeln!(header, "maxTurns: {max_turns}");
            }
            if !state.tools.is_empty() {
                let _ = writeln!(header, "tools: {}", claude_tools(state, server).join(", "));
            }
        }
        Client::Cursor => {
            match (model, effort) {
                (Some(INHERIT), Some(effort)) => {
                    let _ = writeln!(header, "model: {INHERIT}");
                    warnings.push(format!(
                        "State {}: Cursor does not apply the effort {effort} to the inherited model of the \
                         session; set a model on the state, an ancestor or the workflow.",
                        state.id
                    ));
                }
                (Some(model), Some(effort)) => {
                    let _ = writeln!(header, "model: {model}[effort={effort}]");
                }
                (Some(model), None) => {
                    let _ = writeln!(header, "model: {model}");
                }
                (None, Some(effort)) => warnings.push(format!(
                    "State {}: Cursor does not apply the effort {effort} without a model; set a model on \
                     the state or a default model on the workflow.",
                    state.id
                )),
                (None, None) => {}
            }
            let read_only = !state.tools.is_empty()
                && !state
                    .tools
                    .iter()
                    .any(|tool| WRITING_TOOLS.contains(&tool.as_str()));
            if read_only {
                header.push_str("readonly: true\n");
            }
            warnings.extend(cursor_dropped_settings(state));
        }
    }
    AgentFile {
        text: format!("---\n{header}---\n\n{}\n", state.prompt.trim()),
        warnings,
    }
}

/// The warning that names the settings of `state` that Cursor does not apply, if any.
fn cursor_dropped_settings(state: &State) -> Option<String> {
    let mut dropped = Vec::new();
    if let Some(max_turns) = state.max_turns {
        dropped.push(format!("max_turns {max_turns}"));
    }
    if !state.tools.is_empty() {
        dropped.push(format!("the allowed tools {}", state.tools.join(", ")));
    }
    (!dropped.is_empty()).then(|| {
        format!(
            "State {}: Cursor does not apply {}.",
            state.id,
            dropped.join(" and ")
        )
    })
}

/// The Claude Code names of the declared tools of `state`, each once: a built-in tool by its client name, any
/// other tool as a tool of the MCP server `server`.
fn claude_tools(state: &State, server: &str) -> Vec<String> {
    let mut names: Vec<String> = Vec::new();
    for tool in &state.tools {
        let name = BUILT_IN_TOOLS
            .iter()
            .find(|(declared, _)| declared == tool)
            .map(|(_, client_name)| client_name.to_string())
            .unwrap_or_else(|| format!("mcp__{server}__{tool}"));
        if !names.contains(&name) {
            names.push(name);
        }
    }
    names
}

/// The effort as the clients write it: `minimal` is written `low`.
fn effort_word(effort: Effort) -> &'static str {
    match effort {
        Effort::Minimal | Effort::Low => "low",
        Effort::Medium => "medium",
        Effort::High => "high",
        Effort::Max => "max",
    }
}

/// `text` on one line, for a front matter value.
fn one_line(text: &str) -> String {
    text.split_whitespace().collect::<Vec<_>>().join(" ")
}
