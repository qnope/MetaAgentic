use std::fs;
use std::path::{Path, PathBuf};

use model::{
    LoadedWorkspace, Message, Mode, Position, Role, State, StateKind, StepResult, Store,
    Transition, Workflow, WorkflowRef, WorkflowSettings, Workspace, root_folder,
};
use serde_json::Value;

const HOME_VARIABLE: &str = "METAAGENTIC_HOME";

/// An environment where only `METAAGENTIC_HOME` is set, to `value`.
fn home_variable(value: String) -> impl Fn(&str) -> Option<String> {
    move |name| (name == HOME_VARIABLE).then(|| value.clone())
}

fn step(id: &str, name: &str, kind: StateKind, x: f64, y: f64) -> State {
    State {
        id: id.into(),
        name: name.into(),
        kind,
        position: Position { x, y },
        model: None,
        effort: None,
        tools: vec![],
        max_turns: None,
        prompt: String::new(),
        subworkflow: None,
        transitions: vec![],
        children: vec![],
        collapsed: false,
        foreach: None,
        worktree: false,
        inputs: vec![],
        outputs: vec![],
        max_parallel: None,
        result: StepResult::Done,
        language: None,
        script: String::new(),
    }
}

fn transition(event: &str, target: &str) -> Transition {
    Transition {
        event: event.into(),
        target: target.into(),
        cond: String::new(),
    }
}

fn agent(id: &str, name: &str, x: f64, y: f64) -> State {
    State {
        model: Some("claude-opus-5-5".into()),
        tools: vec!["Read".into(), "Write".into()],
        max_turns: Some(40),
        prompt: format!("You are {name}.\nWrite the test first."),
        ..step(id, name, StateKind::Agent, x, y)
    }
}

fn development() -> Workspace {
    Workspace {
        id: "development".into(),
        name: "Development".into(),
    }
}

/// A workflow nested on three levels: the top level, the box "Developer" and the box "Write test" inside it.
fn tdd_development() -> Workflow {
    let write_test = State {
        collapsed: true,
        transitions: vec![transition("test.written", "developer-end")],
        children: vec![
            State {
                transitions: vec![transition("", "draft")],
                ..step(
                    "write-test-initial",
                    "Initial",
                    StateKind::Initial,
                    10.0,
                    20.0,
                )
            },
            State {
                transitions: vec![transition("drafted", "write-test-end")],
                ..agent("draft", "Draft", 30.0, 40.0)
            },
            step("write-test-end", "End", StateKind::Final, 220.0, 40.0),
        ],
        ..agent("write-test", "Write test", 40.0, 60.0)
    };
    let developer = State {
        transitions: vec![transition("code.written", "reviewer")],
        children: vec![
            State {
                transitions: vec![transition("", "write-test")],
                ..step(
                    "developer-initial",
                    "Initial",
                    StateKind::Initial,
                    10.0,
                    30.0,
                )
            },
            write_test,
            step("developer-end", "End", StateKind::Final, 260.0, 60.0),
        ],
        ..agent("developer", "Developer", 150.0, 90.0)
    };
    Workflow {
        id: "tdd-development".into(),
        name: "TDD-development".into(),
        updated: 1_765_000_000_000,
        settings: WorkflowSettings {
            default_model: "claude-sonnet-5-5".into(),
            max_iterations: 30,
            mode: Mode::Parallel,
            default_effort: None,
        },
        states: vec![
            State {
                transitions: vec![transition("", "developer")],
                ..step("initial", "Initial", StateKind::Initial, 40.0, 120.0)
            },
            developer,
            State {
                model: Some("claude-haiku-5-5".into()),
                transitions: vec![
                    Transition {
                        cond: "exit_code == 0".into(),
                        ..transition("tests.ok", "validation")
                    },
                    transition("tests.failed", "bugfix"),
                ],
                ..step("reviewer", "Reviewer", StateKind::Box, 600.0, 90.0)
            },
            State {
                subworkflow: Some(WorkflowRef {
                    workspace: "development".into(),
                    workflow: "tdd-bugfix".into(),
                }),
                transitions: vec![transition("fixed", "reviewer")],
                ..step("bugfix", "Bugfix", StateKind::Subworkflow, 370.0, 260.0)
            },
            State {
                transitions: vec![transition("validated", "end")],
                ..step("validation", "Validation", StateKind::Human, 600.0, 260.0)
            },
            step("end", "End", StateKind::Final, 150.0, 260.0),
        ],
        messages: vec![
            Message {
                role: Role::User,
                text: "Add a developer that writes the test first.".into(),
            },
            Message {
                role: Role::Assistant,
                text: "I added {{developer}}.".into(),
            },
            Message {
                role: Role::Error,
                text: "network down".into(),
            },
        ],
        outputs: vec![],
    }
}

fn read_json(path: &Path) -> Value {
    serde_json::from_str(&fs::read_to_string(path).expect("the file exists"))
        .expect("the file holds JSON")
}

#[test]
fn root_folder_is_metaagentic_workflows_in_the_home_folder_when_the_variable_is_unset() {
    let home = std::env::home_dir().expect("a home folder");

    assert_eq!(root_folder(|_| None), home.join("MetaAgenticWorkflows"));
    assert_eq!(
        root_folder(home_variable(String::new())),
        home.join("MetaAgenticWorkflows")
    );
}

#[test]
fn root_folder_is_the_folder_named_by_the_variable() {
    assert_eq!(
        root_folder(home_variable("/tmp/x".into())),
        PathBuf::from("/tmp/x")
    );
}

#[test]
fn opening_the_store_on_a_missing_folder_creates_it_with_no_workspace() {
    let temp = tempfile::tempdir().unwrap();
    let root = temp.path().join("missing").join("root");

    let store = Store::open(&root).unwrap();

    assert!(root.is_dir());
    let loaded = store.load();
    assert!(loaded.workspaces.is_empty());
    assert!(loaded.errors.is_empty());
}

#[test]
fn a_saved_workspace_and_nested_workflow_load_unchanged() {
    let temp = tempfile::tempdir().unwrap();
    let root = root_folder(home_variable(temp.path().display().to_string()));
    let store = Store::open(&root).unwrap();
    assert!(store.load().workspaces.is_empty());

    store.save_workspace(&development()).unwrap();
    store
        .save_workflow("development", &tdd_development())
        .unwrap();

    let reopened = Store::open(&root).unwrap();
    let loaded = reopened.load();
    assert!(loaded.errors.is_empty(), "{:?}", loaded.errors);
    assert_eq!(
        loaded.workspaces,
        vec![LoadedWorkspace {
            workspace: development(),
            workflows: vec![tdd_development()]
        }]
    );
    assert_eq!(
        reopened
            .load_workflow("development", "tdd-development")
            .unwrap(),
        tdd_development()
    );
}

#[test]
fn a_save_writes_the_workspace_and_the_workflow_in_the_workspace_folder() {
    let temp = tempfile::tempdir().unwrap();
    let store = Store::open(temp.path()).unwrap();

    store.save_workspace(&development()).unwrap();
    store
        .save_workflow("development", &tdd_development())
        .unwrap();

    let workspace_file = temp.path().join("development").join("workspace.json");
    let workflow_file = temp.path().join("development").join("tdd-development.json");
    assert_eq!(store.workspace_file("development"), workspace_file);
    assert_eq!(
        store.workflow_file("development", "tdd-development"),
        workflow_file
    );
    assert_eq!(read_json(&workspace_file)["name"], "Development");
    let workflow: Workflow = serde_json::from_value(read_json(&workflow_file)).unwrap();
    assert_eq!(workflow, tdd_development());
}

#[test]
fn a_malformed_workflow_file_is_reported_and_the_other_workflows_load() {
    let temp = tempfile::tempdir().unwrap();
    let store = Store::open(temp.path()).unwrap();
    store.save_workspace(&development()).unwrap();
    store
        .save_workflow("development", &tdd_development())
        .unwrap();
    let broken = temp.path().join("development").join("broken.json");
    fs::write(&broken, "{not json").unwrap();

    let loaded = store.load();

    assert_eq!(
        loaded.workspaces,
        vec![LoadedWorkspace {
            workspace: development(),
            workflows: vec![tdd_development()]
        }]
    );
    assert_eq!(loaded.errors.len(), 1);
    assert_eq!(loaded.errors[0].path, broken);
    assert!(
        loaded.errors[0]
            .to_string()
            .contains(&broken.display().to_string()),
        "{}",
        loaded.errors[0]
    );
}

/// The index of the top-level state `id` in the JSON of a workflow file.
fn index_of(workflow: &Value, id: &str) -> usize {
    workflow["states"]
        .as_array()
        .unwrap()
        .iter()
        .position(|state| state["id"] == id)
        .unwrap()
}

#[test]
fn a_workflow_file_with_a_state_of_kind_tool_loads_it_as_a_box_and_saves_it_as_box() {
    let temp = tempfile::tempdir().unwrap();
    let store = Store::open(temp.path()).unwrap();
    store.save_workspace(&development()).unwrap();
    store
        .save_workflow("development", &tdd_development())
        .unwrap();
    let file = store.workflow_file("development", "tdd-development");
    let mut old_file = read_json(&file);
    let reviewer = index_of(&old_file, "reviewer");
    old_file["states"][reviewer]["kind"] = "tool".into();
    fs::write(&file, old_file.to_string()).unwrap();

    let workflow = store
        .load_workflow("development", "tdd-development")
        .unwrap();
    store.save_workflow("development", &workflow).unwrap();

    assert_eq!(workflow.states[reviewer].kind, StateKind::Box);
    assert_eq!(read_json(&file)["states"][reviewer]["kind"], "box");
}
