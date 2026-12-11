//! The install of a workflow whose states declare inputs and outputs: the skill names them per state, the
//! waiting steps and the scheduling of the items of a "for each" over an input; the agent files name the inputs
//! to read and the outputs to write. A workflow with none installs as before.

use std::fs;
use std::path::Path;

use metaagentic_lib::agent_file::{Client, agent_file};
use metaagentic_lib::install;
use model::{Mode, State, Store, Workflow, WorkflowOutput};
use serde_json::{Value, json};
use tempfile::TempDir;
use tools::{workflow_tools, workspace_tools};

/// A state of `kind` with the fields given in `fields`, the others empty.
fn state(id: &str, kind: &str, fields: Value) -> Value {
    let mut state = json!({
        "id": id,
        "name": format!("Step {id}"),
        "kind": kind,
        "position": {"x": 0.0, "y": 0.0},
        "model": null,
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

fn transition(event: &str, target: &str) -> Value {
    json!({"event": event, "target": target, "cond": ""})
}

fn states(value: Value) -> Vec<State> {
    serde_json::from_value(value).unwrap()
}

/// "plan-dev-review": `planify` outputs the list `tasks` and the file `spec`, then `tasks` runs
/// "dev-review-task" for each ready item of its input `tasks`, at most `max_parallel` at a time.
fn plan_dev_review(max_parallel: Value) -> Vec<State> {
    states(json!([
        state(
            "initial",
            "initial",
            json!({"transitions": [transition("", "planify")]})
        ),
        state(
            "planify",
            "agent",
            json!({
                "prompt": "Plan the tasks.",
                "tools": ["Read"],
                "outputs": [
                    {"name": "tasks", "kind": "value", "type": "list"},
                    {"name": "spec", "kind": "file", "path": "~/work/{run}/spec.md"},
                ],
                "transitions": [transition("planned", "tasks")],
            })
        ),
        state(
            "tasks",
            "subworkflow",
            json!({
                "subworkflow": {"workspace": "dev", "workflow": "dev-review-task"},
                "inputs": [{"name": "tasks", "from": "planify.tasks", "cond": "ready(item)"}],
                "foreach": "input(\"tasks\")",
                "max_parallel": max_parallel,
                "worktree": true,
                "transitions": [transition("finished", "end")],
            })
        ),
        state("end", "final", json!({})),
    ]))
}

/// "dev-review-task": `dev` reads the remarks of `review` and writes `report`; `review` writes `verdict`.
fn dev_review_task() -> Vec<State> {
    states(json!([
        state(
            "initial",
            "initial",
            json!({"transitions": [transition("", "dev")]})
        ),
        state(
            "dev",
            "agent",
            json!({
                "prompt": "Develop the task.",
                "tools": ["Bash"],
                "inputs": [{"name": "remarks", "from": "review.verdict", "cond": ""}],
                "outputs": [{"name": "report", "kind": "value", "type": "text"}],
                "transitions": [transition("developed", "review")],
            })
        ),
        state(
            "review",
            "agent",
            json!({
                "prompt": "Review the task.",
                "outputs": [{"name": "verdict", "kind": "value", "type": "json"}],
                "transitions": [transition("approved", "done"), transition("rejected", "dev")],
            })
        ),
        state("done", "final", json!({})),
    ]))
}

/// A store with the workspace "dev" and the workflows `(name, id, states, outputs)`, in the mode parallel.
fn store_with(workflows: Vec<(&str, &str, Vec<State>, Vec<WorkflowOutput>)>) -> (TempDir, Store) {
    let root = tempfile::tempdir().unwrap();
    let store = Store::open(root.path()).unwrap();
    workspace_tools::create_workspace(&store, "Dev").unwrap();
    for (name, id, states, outputs) in workflows {
        workflow_tools::create_workflow(&store, "dev", name).unwrap();
        let mut workflow = Workflow {
            states,
            outputs,
            ..store.load_workflow("dev", id).unwrap()
        };
        workflow.settings.mode = Mode::Parallel;
        store.save_workflow("dev", &workflow).unwrap();
    }
    (root, store)
}

fn io_store(max_parallel: Value) -> (TempDir, Store) {
    store_with(vec![
        (
            "Dev review task",
            "dev-review-task",
            dev_review_task(),
            vec![WorkflowOutput {
                name: "report".to_string(),
                from: "dev.report".to_string(),
            }],
        ),
        (
            "Plan dev review",
            "plan-dev-review",
            plan_dev_review(max_parallel),
            vec![],
        ),
    ])
}

fn read(path: &Path) -> String {
    fs::read_to_string(path).unwrap_or_else(|error| panic!("{}: {error}", path.display()))
}

/// The SKILL.md and the agents folder of a Claude install of `workflow`.
fn install_claude(store: &Store, workflow: &str) -> (TempDir, String) {
    let folder = tempfile::tempdir().unwrap();
    install::install_workflow(store, "dev", workflow, "claude", folder.path()).unwrap();
    let skill = read(
        &folder
            .path()
            .join(".claude")
            .join("skills")
            .join(workflow)
            .join("SKILL.md"),
    );
    (folder, skill)
}

fn agent_text(folder: &TempDir, name: &str) -> String {
    read(
        &folder
            .path()
            .join(".claude")
            .join("agents")
            .join(format!("{name}.md")),
    )
}

/// The lines of the block of the state `id` in `skill`: from its line up to the next blank line.
fn state_block(skill: &str, id: &str) -> String {
    let start = format!("- `{id}` (");
    skill
        .lines()
        .skip_while(|line| !line.trim_start().starts_with(&start))
        .take_while(|line| !line.trim().is_empty())
        .collect::<Vec<_>>()
        .join("\n")
}

#[test]
fn the_skill_names_a_value_output_with_run_output_and_a_file_output_with_its_path() {
    let (_root, store) = io_store(json!(4));
    let (_folder, skill) = install_claude(&store, "plan-dev-review");

    let planify = state_block(&skill, "planify");
    let value_line = planify
        .lines()
        .find(|line| line.contains("`tasks`"))
        .unwrap_or_else(|| panic!("{planify}"));
    assert!(
        value_line.contains("run_output(run, \"tasks\""),
        "{planify}"
    );
    assert!(value_line.contains("list"), "{planify}");
    let file_line = planify
        .lines()
        .find(|line| line.contains("`spec`"))
        .unwrap_or_else(|| panic!("{planify}"));
    assert!(file_line.contains("`~/work/{run}/spec.md`"), "{planify}");
}

#[test]
fn the_skill_names_an_input_its_source_its_condition_and_run_input() {
    let (_root, store) = io_store(json!(4));
    let (_folder, skill) = install_claude(&store, "plan-dev-review");

    let tasks = state_block(&skill, "tasks");
    let input_line = tasks
        .lines()
        .find(|line| line.contains("Input `tasks`"))
        .unwrap_or_else(|| panic!("{tasks}"));
    assert!(input_line.contains("`planify.tasks`"), "{tasks}");
    assert!(input_line.contains("`ready(item)`"), "{tasks}");
    assert!(input_line.contains("run_input(run, \"tasks\")"), "{tasks}");
    let remarks = state_block(&skill, "dev");
    assert!(remarks.contains("`review.verdict`"), "{remarks}");
}

#[test]
fn the_skill_says_not_to_start_a_step_whose_status_is_waiting() {
    let (_root, store) = io_store(json!(4));
    let (_folder, skill) = install_claude(&store, "plan-dev-review");

    let rule = skill
        .lines()
        .find(|line| line.contains("`waiting: true`"))
        .unwrap_or_else(|| panic!("{skill}"));
    assert!(rule.contains("do not start"), "{rule}");
    assert!(rule.contains("`waiting_for`"), "{rule}");
}

#[test]
fn the_skill_says_the_server_opens_the_ready_items_at_most_max_parallel_at_a_time() {
    let (_root, store) = io_store(json!(4));
    let (_folder, skill) = install_claude(&store, "plan-dev-review");

    let tasks = state_block(&skill, "tasks");
    let line = tasks
        .lines()
        .find(|line| line.contains("ready items"))
        .unwrap_or_else(|| panic!("{tasks}"));
    assert!(line.contains("the server opens"), "{line}");
    assert!(line.contains("at most 4 at a time"), "{line}");
    assert!(line.contains("input `tasks`"), "{line}");
}

#[test]
fn a_for_each_over_an_input_with_no_max_parallel_has_no_limit() {
    let (_root, store) = io_store(Value::Null);
    let (_folder, skill) = install_claude(&store, "plan-dev-review");

    let tasks = state_block(&skill, "tasks");
    assert!(!tasks.contains("at most"), "{tasks}");
    assert!(tasks.contains("ready items"), "{tasks}");
}

#[test]
fn the_agent_file_of_a_state_names_its_outputs_to_write_and_its_inputs_to_read() {
    let (_root, store) = io_store(json!(4));
    let (folder, _skill) = install_claude(&store, "plan-dev-review");

    let planify = agent_text(&folder, "plan-dev-review-planify");
    assert!(planify.contains("run_output(run, \"tasks\""), "{planify}");
    assert!(planify.contains("`~/work/{run}/spec.md`"), "{planify}");
    let tools_line = planify
        .lines()
        .find(|line| line.starts_with("tools: "))
        .unwrap();
    assert!(
        tools_line.contains("mcp__plan-dev-review__run_output"),
        "{tools_line}"
    );

    let dev = agent_text(&folder, "dev-review-task-dev");
    assert!(dev.contains("run_input(run, \"remarks\")"), "{dev}");
    assert!(dev.contains("run_output(run, \"report\""), "{dev}");
    assert!(dev.contains("run_input(run, \"item\")"), "{dev}");
    let tools_line = dev
        .lines()
        .find(|line| line.starts_with("tools: "))
        .unwrap();
    assert!(
        tools_line.contains("mcp__plan-dev-review__run_input"),
        "{tools_line}"
    );
}

/// "plain": `plan` (agent with tools) then `end`, with no inputs and no outputs.
fn plain_states() -> Vec<State> {
    states(json!([
        state(
            "initial",
            "initial",
            json!({"transitions": [transition("", "plan")]})
        ),
        state(
            "plan",
            "agent",
            json!({
                "prompt": "Plan it.",
                "tools": ["Read", "Bash"],
                "transitions": [transition("planned", "end")],
            })
        ),
        state("end", "final", json!({})),
    ]))
}

/// The skill of "plain" as installed before this feature.
const PLAIN_SKILL: &str = "---\nname: plain\ndescription: Runs the workflow Plain step by step with its MCP server plain, one subagent per agent step.\n---\n\n# Workflow Plain\n\nRun this workflow with the tools of the MCP server `plain`. The server only keeps the run: you do the work of each state, with its subagent for an agent state.\n\n## How to run it\n\n1. Choose a run name, for example the name of the feature or of the task, and start the run with `run_start(run)`. Pass the same run name as `run` to every later call: `run_event`, `run_next`, `run_status` and `run_branch_done`. Call `run_status(run)` whenever you need the current state.\n2. For an agent state, start its subagent (named below) with the input that the state needs, and wait for its result.\n3. For a \"for each\" agent state, the server opens one branch per item of its call. Run real parallelism: start one subagent per open branch, all in one single message, each given its branch item. When each subagent ends, call `run_branch_done(run, branch)` with its branch; this can open new branches. Then start the subagents of the newly opened branches, again all in one single message. Leave the state only when no branch is open.\n4. For a box, run the states it holds, from its Initial step to its Final step; for a human state, ask the user and wait for the answer; for a sub-workflow state, run that workflow.\n5. To leave a state whose transitions, or those of a box that holds it, have conditions, call `run_next(run)`: the server checks the conditions and moves the run. Otherwise call `run_event(run, event)` with the event of the transition to follow. When a call is an error, read it, do the missing work and try again.\n6. The run ends when it reaches a Final step of the top level. To abandon a run, call `run_cancel(run)`.\n7. The hooks of the client guard the run: they refuse to start a subagent of this workflow that is not the current state of an unfinished run, and they refuse to stop while a run is unfinished. When a hook refuses, read its reason and do the call it names.\n\n## States\n\nEach state with its kind, how to run it and how to leave it. A box holds a level of its own: its Initial step leads to its first state, and its Final steps end the box.\n\n- `initial` (Step initial): initial step\n  - Starts at:\n    - to `plan`\n\n- `plan` (Step plan): agent\n  - Run: the subagent `plain-plan`.\n  - Leave with `run_event(run, event)`:\n    - event `planned` to `end`\n\n- `end` (Step end): final step\n\n";

#[test]
fn a_workflow_with_no_inputs_and_no_outputs_installs_the_same_text_as_before() {
    let (_root, store) = store_with(vec![("Plain", "plain", plain_states(), vec![])]);
    let (folder, skill) = install_claude(&store, "plain");

    assert_eq!(skill, PLAIN_SKILL);
    let workflow = store.load_workflow("dev", "plain").unwrap();
    let plan = &workflow.states[1];
    assert_eq!(
        agent_text(&folder, "plain-plan"),
        agent_file(&workflow, plan, Client::Claude).text
    );
}

/// "series": `planifier` reads the list `ideas` of `prep` and writes the series of files `tasks`.
fn series_store() -> (TempDir, Store) {
    let workflow = states(json!([
        state(
            "initial",
            "initial",
            json!({"transitions": [transition("", "prep")]})
        ),
        state(
            "prep",
            "agent",
            json!({
                "prompt": "Collect ideas.",
                "outputs": [{"name": "ideas", "kind": "value", "type": "list"}],
                "transitions": [transition("done", "planifier")],
            })
        ),
        state(
            "planifier",
            "agent",
            json!({
                "prompt": "Plan the tasks.",
                "tools": ["Read"],
                "inputs": [{"name": "ideas", "from": "prep.ideas", "cond": ""}],
                "outputs": [{"name": "tasks", "kind": "files", "path": "~/work/{run}/tasks_{N}.md"}],
                "transitions": [transition("planned", "end")],
            })
        ),
        state("end", "final", json!({})),
    ]));
    store_with(vec![("Series", "series", workflow, vec![])])
}

#[test]
fn the_agent_file_of_a_state_with_a_files_output_says_to_write_one_file_per_item() {
    let (_root, store) = series_store();
    let (folder, _skill) = install_claude(&store, "series");

    let planifier = agent_text(&folder, "series-planifier");
    let line = planifier
        .lines()
        .find(|line| line.contains("Output `tasks` (a series of files)"))
        .unwrap_or_else(|| panic!("{planifier}"));
    assert!(line.contains("one file per item"), "{line}");
    assert!(line.contains("`~/work/{run}/tasks_{N}.md`"), "{line}");
    assert!(line.contains("0, 1, 2"), "{line}");
}

#[test]
fn a_files_output_with_a_list_input_still_allows_the_run_tools_it_needs() {
    let (_root, store) = series_store();
    let (folder, _skill) = install_claude(&store, "series");

    let planifier = agent_text(&folder, "series-planifier");
    let tools_line = planifier
        .lines()
        .find(|line| line.starts_with("tools: "))
        .unwrap();
    assert!(
        tools_line.contains("mcp__series__run_input"),
        "{tools_line}"
    );
}

#[test]
fn a_file_output_and_a_value_output_keep_their_lines() {
    let (_root, store) = io_store(json!(4));
    let (_folder, skill) = install_claude(&store, "plan-dev-review");

    let planify = state_block(&skill, "planify");
    assert!(
        planify.contains(
            "Output `spec` (a file): write the file `~/work/{run}/spec.md`."
        ),
        "{planify}"
    );
    assert!(
        planify.contains(
            "Output `tasks` (a list value, each item with a unique `id` and maybe `depends`, the ids of the items it depends on): write it with `run_output(run, \"tasks\", value)`."
        ),
        "{planify}"
    );
}
