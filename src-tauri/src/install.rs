//! The install of a workflow into a project folder, for Claude Code or Cursor: a skill that drives the
//! workflow through its MCP server, one agent file per agent state, a copy of the server and of the workflow in
//! `.metaagentic/<workflow id>/`, the server in the MCP file of the project and the guard hooks in the hooks file
//! of the client, the other content of these files kept. The sub-workflows that a "for each" state runs in
//! parallel are copied next to the workflow, with one agent file per agent state and a section of the skill each.

use std::fmt::Write as _;
use std::fs;
use std::path::{Path, PathBuf};

use model::{Mode, OutputKind, State, StateKind, Store, ValueType, Workflow};
use serde::Serialize;
use serde_json::{Map, Value, json};

use crate::agent_file::{Client, agent_file_on_server, subagent};

/// The tools of the client that a state may declare (`BUILT_IN_TOOLS` of the tool checklist of the panel).
const BUILT_IN_TOOLS: [&str; 6] = ["Read", "Write", "Edit", "Bash", "WebSearch", "Git"];

/// The tools of the workflow server that follow a run.
const PROGRESS_TOOLS: [&str; 8] = [
    "run_start",
    "run_event",
    "run_status",
    "run_next",
    "run_branch_done",
    "run_cancel",
    "run_input",
    "run_output",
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

    /// Writes the server and each workflow file of `workflows` (its file and its id) as `<id>.json`, with its
    /// tools file `<id>.py` when there is one (else removes an older copy of it); returns the absolute paths of
    /// the files of the copy.
    fn write(&self, workflows: &[(PathBuf, &str)]) -> Result<Vec<String>, String> {
        crate::server_bundle::write_server(&self.folder)?;
        let mut copied = Vec::new();
        for (workflow_file, id) in workflows {
            let workflow_copy = self.folder.join(format!("{id}.json"));
            let tools_file = workflow_file.with_extension("py");
            let tools_copy = workflow_copy.with_extension("py");
            copied.push((workflow_file.clone(), workflow_copy));
            if tools_file.is_file() {
                copied.push((tools_file, tools_copy));
            } else if tools_copy.exists() {
                fs::remove_file(&tools_copy).map_err(|error| file_error(&tools_copy, error))?;
            }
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
    let subworkflows = parallel_subworkflows(store, &workflow)?;
    for subworkflow in &subworkflows {
        check_tools(&subworkflow.workflow, &subworkflow.python_tools)?;
    }

    fs::create_dir_all(folder).map_err(|error| file_error(folder, error))?;
    let folder = folder
        .canonicalize()
        .map_err(|error| file_error(folder, error))?;
    let copy = ProjectCopy::new(&folder, &workflow.id);
    let client = target.client_folder(&folder);
    let mut files = vec![(
        client.join("skills").join(&workflow.id).join("SKILL.md"),
        skill(&workflow, &python_tools, &subworkflows),
    )];
    let mut warnings = Vec::new();
    let installed = std::iter::once(&workflow).chain(subworkflows.iter().map(|sub| &sub.workflow));
    for level in installed {
        for state in agent_states(&level.states) {
            let agent = agent_file_on_server(level, state, target.client(), &workflow.id);
            warnings.extend(agent.warnings);
            let reads_item = subworkflows
                .iter()
                .any(|sub| sub.reads_item && sub.workflow.id == level.id);
            files.push((
                client
                    .join("agents")
                    .join(format!("{}.md", subagent(level, state))),
                with_inputs_and_outputs(agent.text, state, &workflow.id, reads_item),
            ));
        }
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

    let mut copied = vec![(
        store.workflow_file(workspace_id, &workflow.id),
        workflow.id.as_str(),
    )];
    copied.extend(
        subworkflows
            .iter()
            .map(|sub| (sub.file.clone(), sub.workflow.id.as_str())),
    );
    let mut written = copy.write(&copied)?;
    for (path, text) in files {
        written.push(write(&path, &text)?);
    }
    Ok(Installed {
        files: written,
        warnings,
    })
}

/// A sub-workflow that a "for each" state runs in parallel: the workflow, its file in the store and its Python
/// tools, those of the workflows that run it included.
struct Subworkflow {
    workflow: Workflow,
    file: PathBuf,
    python_tools: Vec<String>,
    /// A "for each" over an input runs it: each child run has the input `item`.
    reads_item: bool,
}

/// Whether entering `state` opens one child run per item of its `foreach`: a "for each" sub-workflow state or
/// box. A "for each" agent state opens branches instead.
fn opens_child_runs(state: &State) -> bool {
    state.foreach.is_some()
        && (!state.children.is_empty()
            || (state.kind == StateKind::Subworkflow && state.subworkflow.is_some()))
}

/// The sub-workflows run by the "for each" sub-workflow states of `workflow`, at any depth, each once.
fn parallel_subworkflows(store: &Store, workflow: &Workflow) -> Result<Vec<Subworkflow>, String> {
    let mut subworkflows: Vec<Subworkflow> = Vec::new();
    for state in all_states(&workflow.states) {
        let Some(reference) = state
            .subworkflow
            .as_ref()
            .filter(|_| opens_child_runs(state))
        else {
            continue;
        };
        let reads_item = foreach_input(state).is_some();
        if let Some(known) = subworkflows
            .iter_mut()
            .find(|sub| sub.workflow.id == reference.workflow)
        {
            known.reads_item |= reads_item;
            continue;
        }
        let loaded = store
            .load_workflow(&reference.workspace, &reference.workflow)
            .map_err(|error| {
                format!(
                    "The sub-workflow {}/{} of the state {}: {error}",
                    reference.workspace, reference.workflow, state.id
                )
            })?;
        subworkflows.push(Subworkflow {
            python_tools: python_tool_names(store, &reference.workspace, &loaded.id)?,
            file: store.workflow_file(&reference.workspace, &loaded.id),
            workflow: loaded,
            reads_item,
        });
    }
    Ok(subworkflows)
}

/// The public functions of the tools file of the workflow, those of the workflows that run it included.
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

/// The skill that drives the workflow: its graph and the rules to follow a run with the MCP server, then one
/// section per sub-workflow run in parallel.
fn skill(workflow: &Workflow, python_tools: &[String], subworkflows: &[Subworkflow]) -> String {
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
    if all_states(&workflow.states)
        .into_iter()
        .any(opens_child_runs)
    {
        text.push_str(CHILD_RUN_RULE);
    }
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
    let installed = std::iter::once(workflow).chain(subworkflows.iter().map(|sub| &sub.workflow));
    if installed.into_iter().any(has_inputs_or_outputs) {
        text.push_str(INPUT_OUTPUT_RULES);
    }
    text.push_str("\n## States\n\n");
    text.push_str(
        "Each state with its kind, how to run it and how to leave it. A box holds a level of its own: \
         its Initial step leads to its first state, and its Final steps end the box.\n\n",
    );
    write_level(&mut text, workflow, &workflow.states, 0);
    for subworkflow in subworkflows {
        let sub = &subworkflow.workflow;
        let _ = writeln!(text, "## Sub-workflow `{}` ({})\n", sub.id, sub.name);
        let _ = writeln!(
            text,
            "Each child run of a \"for each\" state on `{}` walks these states, from its Initial step to a \
             Final step, where it ends by itself. Here `run` is the run name of the child run, `<run>/<item>`.\n",
            sub.id
        );
        if subworkflow.reads_item {
            let _ = writeln!(
                text,
                "Each child run has the input `item`, its item of the list: its subagents read it with \
                 `run_input(run, \"item\")`.\n"
            );
        }
        write_level(&mut text, sub, &sub.states, 0);
    }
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
4. For a box, run the states it holds, from its Initial step to its Final step; for a human state, ask the \
user and wait for the answer; for a sub-workflow state, run that workflow.
5. To leave a state whose transitions, or those of a box that holds it, have conditions, call \
`run_next(run)`: the server checks the conditions and moves the run. Otherwise call `run_event(run, event)` \
with the event of the transition to follow. When a call is an error, read it, do the missing work and try \
again.
6. The run ends when it reaches a Final step of the top level. To abandon a run, call `run_cancel(run)`.
7. The hooks of the client guard the run: they refuse to start a subagent of this workflow that is not the \
current state of an unfinished run, and they refuse to stop while a run is unfinished. When a hook refuses, \
read its reason and do the call it names.
";

/// The rule of the "for each" sub-workflow states and boxes, for the workflows that have one.
const CHILD_RUN_RULE: &str = "8. A \"for each\" sub-workflow state or box runs N runs of its sub-workflow, or of \
the level inside the box, at the same time: the server opens one child run per item of its call, named \
`<run>/<item>`. Start the subagents of every open child run in one single message, drive each child run with \
its own run name in `run_event`, `run_next` and `run_status`, and leave the state once every child run has \
reached its Final step.
";

/// The rules of the inputs and outputs, for the workflows whose states declare some.
const INPUT_OUTPUT_RULES: &str = "
## Inputs and outputs

Some states declare inputs and outputs, listed under their state below. Give each subagent the run name as `run`: \
it reads its inputs with `run_input(run, name)` and writes its value outputs with `run_output(run, name, value)`; \
a file output is a file to write at its path. The server refuses to leave a state while one of its outputs is \
missing.

When `run_status(run)` shows `waiting: true`, do not start the current step (no subagent, no call): it waits for \
the inputs named in `waiting_for`, whose conditions are not true yet. Call `run_status(run)` again after other runs \
have moved: the step starts once `waiting` is false.
";

/// Whether a state of `workflow` declares inputs or outputs, or the workflow declares outputs.
fn has_inputs_or_outputs(workflow: &Workflow) -> bool {
    !workflow.outputs.is_empty()
        || all_states(&workflow.states)
            .into_iter()
            .any(|state| !state.inputs.is_empty() || !state.outputs.is_empty())
}

/// The name of the input that the "for each" of `state` loops on, `input("name")`, or none.
fn foreach_input(state: &State) -> Option<&str> {
    let argument = state
        .foreach
        .as_deref()?
        .trim()
        .strip_prefix("input(")?
        .strip_suffix(')')?
        .trim();
    ['"', '\'']
        .into_iter()
        .find_map(|quote| argument.strip_prefix(quote)?.strip_suffix(quote))
}

fn type_name(value_type: Option<ValueType>) -> &'static str {
    match value_type {
        Some(ValueType::Text) | None => "text",
        Some(ValueType::Json) => "json",
        Some(ValueType::List) => "list",
    }
}

/// One line per input and output of `state`: where an input comes from, under which condition, and how to read
/// it; how to write a value output; the path of a file output.
fn input_output_lines(state: &State) -> Vec<String> {
    let inputs = state.inputs.iter().map(|input| {
        let when = if input.cond.is_empty() {
            String::new()
        } else {
            format!(", when `{}` (the step waits until it holds)", input.cond)
        };
        format!(
            "Input `{}` from `{}`{when}: read it with `run_input(run, \"{}\")`.",
            input.name, input.from, input.name
        )
    });
    let outputs = state.outputs.iter().map(|output| match output.kind {
        OutputKind::Value => {
            let items = if output.value_type == Some(ValueType::List) {
                ", each item with a unique `id` and maybe `depends`, the ids of the items it depends on"
            } else {
                ""
            };
            format!(
                "Output `{}` (a {} value{items}): write it with `run_output(run, \"{}\", value)`.",
                output.name,
                type_name(output.value_type),
                output.name
            )
        }
        OutputKind::File => format!(
            "Output `{}` (a file): write the file `{}`.",
            output.name,
            output.path.as_deref().unwrap_or_default()
        ),
        OutputKind::Files => format!(
            "Output `{}` (a series of files): write one file per item at `{}`, with `{{N}}` replaced by 0, 1, 2, ... \
             (`{{N}}` is the number of the item, from 0, with no padding).",
            output.name,
            output.path.as_deref().unwrap_or_default()
        ),
    });
    inputs.chain(outputs).collect()
}

/// The agent file `text` of `state` with a section on its inputs and outputs, the tools of the server `server`
/// that it needs added to its allowed tools; `text` itself for a state with none.
fn with_inputs_and_outputs(text: String, state: &State, server: &str, reads_item: bool) -> String {
    let mut lines = input_output_lines(state);
    if reads_item {
        lines.insert(
            0,
            "Input `item`, your item of the list: read it with `run_input(run, \"item\")`."
                .to_string(),
        );
    }
    if lines.is_empty() {
        return text;
    }
    let mut needed = Vec::new();
    if reads_item || !state.inputs.is_empty() {
        needed.push(format!("mcp__{server}__run_input"));
    }
    if state
        .outputs
        .iter()
        .any(|output| output.kind == OutputKind::Value)
    {
        needed.push(format!("mcp__{server}__run_output"));
    }
    let mut in_header = false;
    let mut result = String::new();
    for (index, line) in text.lines().enumerate() {
        if line == "---" {
            in_header = index == 0;
        }
        match line.strip_prefix("tools: ") {
            Some(tools) if in_header => {
                let mut names: Vec<&str> = tools.split(", ").collect();
                for name in &needed {
                    if !names.contains(&name.as_str()) {
                        names.push(name);
                    }
                }
                let _ = writeln!(result, "tools: {}", names.join(", "));
            }
            _ => {
                result.push_str(line);
                result.push('\n');
            }
        }
    }
    let _ = writeln!(
        result,
        "\n## Inputs and outputs\n\nYou are given the run name `run`. Use it with the tools `run_input` and \
         `run_output` of the MCP server `{server}`.\n"
    );
    for line in lines {
        let _ = writeln!(result, "- {line}");
    }
    result
}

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
        for line in input_output_lines(state) {
            let _ = writeln!(text, "{indent}  - {line}");
        }
        if opens_child_runs(state) {
            write_child_runs(text, workflow, state, &indent);
        } else if let Some(call) = &state.foreach {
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

/// How to run the "for each" sub-workflow state or box `state` of `workflow`: N child runs at the same time.
fn write_child_runs(text: &mut String, workflow: &Workflow, state: &State, indent: &str) {
    let call = state.foreach.as_deref().unwrap_or_default();
    let (runs, of) = match &state.subworkflow {
        Some(reference) if state.children.is_empty() => (
            format!("N runs of the sub-workflow `{}`", reference.workflow),
            format!(
                "of the sub-workflow `{}` (its section below)",
                reference.workflow
            ),
        ),
        _ => (
            "N runs of the level inside this box".to_string(),
            "of the level inside this box (its states below)".to_string(),
        ),
    };
    let mut lines = vec![
        format!(
            "In parallel: {runs} run at the same time, one per item of `{call}`: the server opens one child \
             run {of} per item."
        ),
        "Start the subagents of every open child run (the `children` of `run_status(run)`) all in one \
         single message."
            .to_string(),
        "Drive each child run with its own run name `<run>/<item>` (its `run` in `children`) in \
         `run_event`, `run_next` and `run_status`."
            .to_string(),
    ];
    match foreach_input(state) {
        Some(input) => {
            let limit = match (workflow.settings.mode, state.max_parallel) {
                (Mode::Sequential, _) => " at most 1 at a time,".to_string(),
                (_, Some(max)) => format!(" at most {max} at a time,"),
                (_, None) => String::new(),
            };
            lines.push(format!(
                "Nothing to call to open them: the server opens the child runs of the ready items of the input `{input}` in list \
                 order,{limit} one per item whose input conditions hold; the `items` of `run_status(run)` \
                 give the status of each item."
            ));
            lines.push(
                "A child run ends by itself at its Final step: its item is then done, or failed when the Final \
                 step has the result failed, and the server opens the items that became ready: start their \
                 subagents too, all in one single message. Leave this state only when no child run is open \
                 and no item can open."
                    .to_string(),
            );
        }
        None => lines.push(format!(
            "A child run ends by itself at its Final step; the server then calls `{call}` again and may open \
             new child runs: start their subagents too, all in one single message. Leave this state only \
             when every child run is finished."
        )),
    }
    if workflow.settings.mode == Mode::Sequential {
        lines.push(
            "The workflow is in the mode sequential: the server opens these child runs one at a time, the \
             next one when the open one ends."
                .to_string(),
        );
    }
    if state.worktree {
        lines.push(
            "Each child run works in its own git worktree: give its subagents the folder `worktree` of its \
             entry in `run_status(run)`, and tell them to work only in that folder."
                .to_string(),
        );
    }
    for line in lines {
        let _ = writeln!(text, "{indent}  - {line}");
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
        StateKind::Box => "box",
        StateKind::Human => "human",
        StateKind::Subworkflow => "sub-workflow",
        StateKind::Script => "script",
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
