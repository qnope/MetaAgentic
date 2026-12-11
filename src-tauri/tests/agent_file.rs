//! The agent file of an agent state for Claude Code and Cursor: its front matter with the model, effort,
//! max turns and allowed tools that the client can express, and the warnings for what it cannot.

use metaagentic_lib::agent_file::{AgentFile, Client, agent_file};
use metaagentic_lib::inherited_model::resolved_model;
use model::{Effort, State, Workflow};
use serde_json::{Value, json};

/// An agent state `develop` with the fields given in `fields`, the others empty.
fn state(fields: Value) -> State {
    let mut state = json!({
        "id": "develop",
        "name": "Develop",
        "kind": "agent",
        "position": {"x": 0.0, "y": 0.0},
        "model": null,
        "effort": null,
        "tools": [],
        "max_turns": null,
        "prompt": "Develop the task.",
        "subworkflow": null,
        "transitions": [],
        "children": [],
        "collapsed": false,
    });
    for (key, value) in fields.as_object().unwrap() {
        state[key] = value.clone();
    }
    serde_json::from_value(state).unwrap()
}

/// The workflow `tdd` with the default model and effort given, holding `state`.
fn workflow(default_model: &str, default_effort: Option<Effort>, state: &State) -> Workflow {
    serde_json::from_value(json!({
        "id": "tdd",
        "name": "TDD",
        "updated": 0,
        "settings": {
            "default_model": default_model,
            "max_iterations": 10,
            "mode": "parallel",
            "default_effort": default_effort,
        },
        "states": [state],
        "messages": [],
    }))
    .unwrap()
}

fn build(
    client: Client,
    default_model: &str,
    default_effort: Option<Effort>,
    state: State,
) -> AgentFile {
    agent_file(
        &workflow(default_model, default_effort, &state),
        &state,
        client,
    )
}

/// The lines of the front matter of an agent file.
fn front_matter(file: &AgentFile) -> Vec<String> {
    let rest = file.text.strip_prefix("---\n").expect("front matter start");
    let (header, _) = rest.split_once("\n---\n").expect("front matter end");
    header.lines().map(str::to_string).collect()
}

fn has_line_starting(file: &AgentFile, prefix: &str) -> bool {
    front_matter(file)
        .iter()
        .any(|line| line.starts_with(prefix))
}

fn line(text: &str) -> String {
    text.to_string()
}

#[test]
fn claude_writes_model_effort_max_turns_and_mapped_tools() {
    let file = build(
        Client::Claude,
        "",
        None,
        state(json!({
            "model": "claude-sonnet-5-5",
            "effort": "high",
            "max_turns": 12,
            "tools": ["Read", "Write", "Git", "tdd_progress", "run_next"],
        })),
    );

    let lines = front_matter(&file);
    assert!(
        lines.contains(&line("model: claude-sonnet-5-5")),
        "{lines:?}"
    );
    assert!(lines.contains(&line("effort: high")), "{lines:?}");
    assert!(lines.contains(&line("maxTurns: 12")), "{lines:?}");
    assert!(
        lines.contains(&line(
            "tools: Read, Write, Bash, mcp__tdd__tdd_progress, mcp__tdd__run_next"
        )),
        "{lines:?}"
    );
    assert!(file.warnings.is_empty(), "{:?}", file.warnings);
}

#[test]
fn claude_writes_bash_once_for_git_and_bash() {
    let file = build(
        Client::Claude,
        "",
        None,
        state(json!({"tools": ["Git", "Bash", "Read"]})),
    );

    assert!(
        front_matter(&file).contains(&line("tools: Bash, Read")),
        "{}",
        file.text
    );
}

#[test]
fn state_without_model_or_effort_takes_the_workflow_defaults() {
    for client in [Client::Claude, Client::Cursor] {
        let file = build(
            client,
            "claude-opus-5-5",
            Some(Effort::Medium),
            state(json!({})),
        );
        let lines = front_matter(&file);
        match client {
            Client::Claude => {
                assert!(lines.contains(&line("model: claude-opus-5-5")), "{lines:?}");
                assert!(lines.contains(&line("effort: medium")), "{lines:?}");
            }
            Client::Cursor => {
                assert!(
                    lines.contains(&line("model: claude-opus-5-5[effort=medium]")),
                    "{lines:?}"
                );
            }
        }
    }
}

#[test]
fn no_effort_anywhere_writes_no_effort() {
    let claude = build(Client::Claude, "claude-opus-5-5", None, state(json!({})));
    assert!(!has_line_starting(&claude, "effort:"), "{}", claude.text);
    assert!(front_matter(&claude).contains(&line("model: claude-opus-5-5")));

    let cursor = build(Client::Cursor, "claude-opus-5-5", None, state(json!({})));
    assert!(
        front_matter(&cursor).contains(&line("model: claude-opus-5-5")),
        "{}",
        cursor.text
    );
    assert!(!cursor.text.contains('['), "{}", cursor.text);
}

#[test]
fn no_model_anywhere_writes_no_model_for_claude() {
    let file = build(Client::Claude, "", None, state(json!({})));

    assert!(!has_line_starting(&file, "model:"), "{}", file.text);
    assert!(file.warnings.is_empty());
}

#[test]
fn minimal_effort_is_written_low() {
    let minimal = json!({"model": "claude-sonnet-5-5", "effort": "minimal"});
    let claude = build(Client::Claude, "", None, state(minimal.clone()));
    assert!(
        front_matter(&claude).contains(&line("effort: low")),
        "{}",
        claude.text
    );

    let cursor = build(Client::Cursor, "", None, state(minimal));
    assert!(
        front_matter(&cursor).contains(&line("model: claude-sonnet-5-5[effort=low]")),
        "{}",
        cursor.text
    );
}

#[test]
fn other_efforts_are_written_as_they_are() {
    for word in ["low", "medium", "high", "max"] {
        let fields = json!({"model": "claude-sonnet-5-5", "effort": word});
        let claude = build(Client::Claude, "", None, state(fields.clone()));
        assert!(
            front_matter(&claude).contains(&format!("effort: {word}")),
            "{}",
            claude.text
        );

        let cursor = build(Client::Cursor, "", None, state(fields));
        assert!(
            front_matter(&cursor).contains(&format!("model: claude-sonnet-5-5[effort={word}]")),
            "{}",
            cursor.text
        );
    }
}

#[test]
fn no_declared_tool_writes_no_tools_and_no_readonly() {
    let claude = build(Client::Claude, "m", None, state(json!({})));
    assert!(!has_line_starting(&claude, "tools:"), "{}", claude.text);

    let cursor = build(Client::Cursor, "m", None, state(json!({})));
    assert!(!has_line_starting(&cursor, "readonly:"), "{}", cursor.text);
}

#[test]
fn cursor_carries_the_effort_in_brackets_after_the_model() {
    let file = build(
        Client::Cursor,
        "",
        None,
        state(json!({"model": "claude-sonnet-5-5", "effort": "high"})),
    );

    let lines = front_matter(&file);
    assert!(
        lines.contains(&line("model: claude-sonnet-5-5[effort=high]")),
        "{lines:?}"
    );
    assert!(!has_line_starting(&file, "effort:"), "{lines:?}");
    assert!(file.warnings.is_empty(), "{:?}", file.warnings);
}

#[test]
fn cursor_with_effort_and_no_model_writes_no_model_and_warns() {
    let file = build(Client::Cursor, "", None, state(json!({"effort": "high"})));

    assert!(!has_line_starting(&file, "model:"), "{}", file.text);
    assert_eq!(file.warnings.len(), 1, "{:?}", file.warnings);
    assert!(file.warnings[0].contains("develop"), "{:?}", file.warnings);
}

#[test]
fn cursor_without_a_writing_tool_is_readonly() {
    let file = build(
        Client::Cursor,
        "m",
        None,
        state(json!({"tools": ["Read", "tdd_progress"]})),
    );

    assert!(
        front_matter(&file).contains(&line("readonly: true")),
        "{}",
        file.text
    );
}

#[test]
fn cursor_with_a_writing_tool_is_not_readonly() {
    for tool in ["Write", "Edit", "Bash", "Git"] {
        let file = build(
            Client::Cursor,
            "m",
            None,
            state(json!({"tools": ["Read", tool]})),
        );

        assert!(
            !has_line_starting(&file, "readonly:"),
            "{tool}: {}",
            file.text
        );
    }
}

#[test]
fn cursor_warns_once_for_max_turns_and_allowed_tools() {
    let fields = json!({"model": "m", "max_turns": 5, "tools": ["Read"]});
    let cursor = build(Client::Cursor, "", None, state(fields.clone()));

    assert_eq!(cursor.warnings.len(), 1, "{:?}", cursor.warnings);
    let warning = &cursor.warnings[0];
    assert!(warning.contains("develop"), "{warning}");
    assert!(warning.contains("max_turns"), "{warning}");
    assert!(warning.contains("Read"), "{warning}");
    assert!(!has_line_starting(&cursor, "tools:"), "{}", cursor.text);
    assert!(!has_line_starting(&cursor, "maxTurns:"), "{}", cursor.text);

    let claude = build(Client::Claude, "", None, state(fields));
    assert!(claude.warnings.is_empty(), "{:?}", claude.warnings);
}

#[test]
fn cursor_warning_names_only_the_settings_it_drops() {
    let turns = build(Client::Cursor, "m", None, state(json!({"max_turns": 5})));
    assert_eq!(turns.warnings.len(), 1, "{:?}", turns.warnings);
    assert!(turns.warnings[0].contains("max_turns"));
    assert!(
        !turns.warnings[0].contains("tools"),
        "{}",
        turns.warnings[0]
    );

    let tools = build(Client::Cursor, "m", None, state(json!({"tools": ["Read"]})));
    assert_eq!(tools.warnings.len(), 1, "{:?}", tools.warnings);
    assert!(
        !tools.warnings[0].contains("max_turns"),
        "{}",
        tools.warnings[0]
    );
}

/// The `develop` state of the example workflow `tdd-loop.json`.
fn example_develop() -> (Workflow, State) {
    let path = concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/../workflows/examples/tdd-loop.json"
    );
    let workflow: Workflow = serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap();
    let develop = find(&workflow.states, "develop").unwrap().clone();
    (workflow, develop)
}

fn find<'a>(states: &'a [State], id: &str) -> Option<&'a State> {
    states.iter().find_map(|state| {
        if state.id == id {
            Some(state)
        } else {
            find(&state.children, id)
        }
    })
}

#[test]
fn example_develop_for_claude_code() {
    let (workflow, develop) = example_develop();
    let file = agent_file(&workflow, &develop, Client::Claude);

    let lines = front_matter(&file);
    assert_eq!(lines[0], "name: tdd-loop-develop");
    assert!(lines[1].starts_with("description: "), "{lines:?}");
    assert!(
        lines.contains(&line("model: claude-sonnet-5-5")),
        "{lines:?}"
    );
    assert!(
        lines.contains(&line(
            "tools: Read, Write, Edit, Bash, mcp__tdd-loop__tdd_progress"
        )),
        "{lines:?}"
    );
    assert!(
        file.text
            .ends_with(&format!("---\n\n{}\n", develop.prompt.trim()))
    );
}

#[test]
fn example_develop_for_cursor() {
    let (workflow, develop) = example_develop();
    let file = agent_file(&workflow, &develop, Client::Cursor);

    assert!(!has_line_starting(&file, "tools:"), "{}", file.text);
    assert_eq!(file.warnings.len(), 1, "{:?}", file.warnings);
    assert!(file.warnings[0].contains("develop"));
    assert!(
        file.warnings[0].contains("tdd_progress"),
        "{}",
        file.warnings[0]
    );
}

/// The state `id` of kind `kind` with the model `model` (none when `None`), holding `children`.
fn nested(id: &str, kind: &str, model: Option<&str>, children: Vec<State>) -> State {
    let mut nested = state(json!({"id": id, "name": id, "kind": kind, "model": model}));
    nested.children = children;
    nested
}

/// The workflow `tdd` with the default model and effort given, holding the top-level `states`.
fn workflow_of(
    default_model: &str,
    default_effort: Option<Effort>,
    states: Vec<State>,
) -> Workflow {
    let mut workflow = workflow(default_model, default_effort, &states[0]);
    workflow.states = states;
    workflow
}

/// The model resolved for the state `id` of `workflow`.
fn resolved(workflow: &Workflow, id: &str) -> Option<String> {
    resolved_model(workflow, find(&workflow.states, id).unwrap())
}

#[test]
fn inherit_takes_the_model_of_its_parent() {
    let helper = nested("helper", "agent", Some("inherit"), vec![]);
    let workflow = workflow_of(
        "default-model",
        None,
        vec![nested("lead", "agent", Some("parent-model"), vec![helper])],
    );

    assert_eq!(
        resolved(&workflow, "helper").as_deref(),
        Some("parent-model")
    );
}

#[test]
fn inherit_takes_the_nearest_real_model_among_its_ancestors() {
    let helper = nested("helper", "agent", Some("inherit"), vec![]);
    let parent = nested("parent", "agent", Some("inherit"), vec![helper]);
    let workflow = workflow_of(
        "default-model",
        None,
        vec![nested(
            "grandparent",
            "agent",
            Some("grand-model"),
            vec![parent],
        )],
    );

    assert_eq!(
        resolved(&workflow, "helper").as_deref(),
        Some("grand-model")
    );
}

#[test]
fn inherit_without_an_ancestor_model_takes_the_default_model() {
    let solo = nested("solo", "agent", Some("inherit"), vec![]);
    let parent = nested("parent", "agent", None, vec![solo]);
    let workflow = workflow_of(
        "default-model",
        None,
        vec![parent, nested("top", "agent", Some("inherit"), vec![])],
    );

    assert_eq!(
        resolved(&workflow, "solo").as_deref(),
        Some("default-model")
    );
    assert_eq!(resolved(&workflow, "top").as_deref(), Some("default-model"));
}

#[test]
fn inherit_everywhere_stays_inherit() {
    let solo = nested("solo", "agent", Some("inherit"), vec![]);
    let parent = nested("parent", "agent", Some("inherit"), vec![solo]);
    let workflow = workflow_of("inherit", None, vec![parent]);

    assert_eq!(resolved(&workflow, "solo").as_deref(), Some("inherit"));
}

#[test]
fn a_real_model_is_kept_whatever_its_ancestors() {
    let own = nested("own", "agent", Some("own-model"), vec![]);
    let parent = nested("parent", "agent", Some("parent-model"), vec![own]);
    let workflow = workflow_of("default-model", None, vec![parent]);

    assert_eq!(resolved(&workflow, "own").as_deref(), Some("own-model"));
}

#[test]
fn claude_agent_file_of_an_inherit_agent_has_the_model_of_its_parent() {
    let helper = nested("helper", "agent", Some("inherit"), vec![]);
    let workflow = workflow_of(
        "default-model",
        None,
        vec![nested("lead", "agent", Some("parent-model"), vec![helper])],
    );
    let file = agent_file(
        &workflow,
        find(&workflow.states, "helper").unwrap(),
        Client::Claude,
    );

    let lines = front_matter(&file);
    assert!(lines.contains(&line("model: parent-model")), "{lines:?}");
    assert!(!lines.contains(&line("model: inherit")), "{lines:?}");
}

#[test]
fn inherit_everywhere_writes_model_inherit_for_both_clients() {
    let workflow = workflow_of(
        "inherit",
        None,
        vec![nested("solo", "agent", Some("inherit"), vec![])],
    );
    let solo = find(&workflow.states, "solo").unwrap();
    for client in [Client::Claude, Client::Cursor] {
        let file = agent_file(&workflow, solo, client);
        assert!(
            front_matter(&file).contains(&line("model: inherit")),
            "{client:?}: {}",
            file.text
        );
    }
}

#[test]
fn cursor_inherit_everywhere_with_an_effort_does_not_warn_of_a_missing_model() {
    let workflow = workflow_of(
        "inherit",
        Some(Effort::High),
        vec![nested("solo", "agent", Some("inherit"), vec![])],
    );
    let file = agent_file(
        &workflow,
        find(&workflow.states, "solo").unwrap(),
        Client::Cursor,
    );

    assert!(front_matter(&file).contains(&line("model: inherit")), "{}", file.text);
    assert!(
        file.warnings
            .iter()
            .all(|warning| !warning.contains("without a model")),
        "{:?}",
        file.warnings
    );
}
