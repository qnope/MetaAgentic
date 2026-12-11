//! The effort of the states and the default effort of a workflow, set with `update_state` and
//! `update_workflow_settings` from the JSON arguments that the assistant sends.

use model::{Effort, StateKind, Store, Workflow};
use serde_json::{Value, json};
use tempfile::TempDir;
use tools::ToolResult;
use tools::state_tools::{NewState, StateChanges, add_state, update_state};
use tools::workflow_tools::{SettingsChanges, create_workflow, update_workflow_settings};
use tools::workspace_tools::create_workspace;

const ALLOWED: [&str; 5] = ["minimal", "low", "medium", "high", "max"];

/// A workflow "TDD" that holds an agent state "Developer", on a root folder kept while the fixture lives.
struct Fixture {
    _root: TempDir,
    store: Store,
    workspace: String,
    workflow: String,
    agent: String,
}

impl Fixture {
    fn new() -> Self {
        let root = tempfile::tempdir().unwrap();
        let store = Store::open(root.path()).unwrap();
        let workspace = id_of(create_workspace(&store, "Development"));
        let workflow = id_of(create_workflow(&store, &workspace, "TDD"));
        let new_state = NewState {
            kind: StateKind::Agent,
            name: "Developer".to_string(),
            parent: None,
            position: None,
        };
        let agent = id_of(add_state(&store, &workspace, &workflow, &new_state));
        Self {
            _root: root,
            store,
            workspace,
            workflow,
            agent,
        }
    }

    /// `update_state` on the agent with the changes read from JSON, as the tool registry reads them.
    fn update_agent(&self, changes: Value) -> ToolResult {
        let changes: StateChanges =
            serde_json::from_value(changes).map_err(|error| error.to_string())?;
        update_state(
            &self.store,
            &self.workspace,
            &self.workflow,
            &self.agent,
            &changes,
        )
    }

    /// `update_workflow_settings` with the changes read from JSON, as the tool registry reads them.
    fn update_settings(&self, changes: Value) -> ToolResult {
        let changes: SettingsChanges =
            serde_json::from_value(changes).map_err(|error| error.to_string())?;
        update_workflow_settings(&self.store, &self.workspace, &self.workflow, &changes)
    }

    fn on_disk(&self) -> Workflow {
        self.store
            .load_workflow(&self.workspace, &self.workflow)
            .unwrap()
    }

    fn file_text(&self) -> String {
        std::fs::read_to_string(self.store.workflow_file(&self.workspace, &self.workflow)).unwrap()
    }

    fn agent_effort(&self) -> Option<Effort> {
        self.on_disk()
            .states
            .into_iter()
            .find(|state| state.id == self.agent)
            .unwrap()
            .effort
    }
}

fn id_of(result: ToolResult) -> String {
    result.unwrap()["id"].as_str().unwrap().to_string()
}

#[test]
fn update_state_saves_the_effort_given() {
    let fixture = Fixture::new();

    let updated = fixture.update_agent(json!({"effort": "medium"})).unwrap();

    assert_eq!(updated["effort"], "medium");
    assert_eq!(fixture.agent_effort(), Some(Effort::Medium));
}

#[test]
fn update_state_saves_each_allowed_effort() {
    let fixture = Fixture::new();
    let efforts = [
        Effort::Minimal,
        Effort::Low,
        Effort::Medium,
        Effort::High,
        Effort::Max,
    ];

    for (name, effort) in ALLOWED.iter().zip(efforts) {
        fixture.update_agent(json!({"effort": name})).unwrap();
        assert_eq!(fixture.agent_effort(), Some(effort));
    }
}

#[test]
fn update_state_refuses_an_effort_outside_the_list_and_saves_nothing() {
    let fixture = Fixture::new();
    fixture.update_agent(json!({"effort": "low"})).unwrap();
    let before = fixture.file_text();

    let error = fixture
        .update_agent(json!({"effort": "huge", "name": "Renamed"}))
        .unwrap_err();

    for allowed in ALLOWED {
        assert!(error.contains(allowed), "{allowed} missing in: {error}");
    }
    assert_eq!(fixture.file_text(), before);
}

#[test]
fn update_state_with_a_null_effort_clears_it() {
    let fixture = Fixture::new();
    fixture.update_agent(json!({"effort": "high"})).unwrap();
    assert_eq!(fixture.agent_effort(), Some(Effort::High));

    let updated = fixture.update_agent(json!({"effort": null})).unwrap();

    assert_eq!(updated["effort"], Value::Null);
    assert_eq!(fixture.agent_effort(), None);
}

#[test]
fn update_state_with_no_effort_keeps_it() {
    let fixture = Fixture::new();
    fixture.update_agent(json!({"effort": "high"})).unwrap();

    fixture.update_agent(json!({"name": "Coder"})).unwrap();

    let coder = fixture
        .on_disk()
        .states
        .into_iter()
        .find(|state| state.id == "coder")
        .unwrap();
    assert_eq!(coder.effort, Some(Effort::High));
}

#[test]
fn update_workflow_settings_sets_then_clears_the_default_effort() {
    let fixture = Fixture::new();

    fixture
        .update_settings(json!({"default_effort": "max"}))
        .unwrap();
    assert_eq!(fixture.on_disk().settings.default_effort, Some(Effort::Max));

    fixture
        .update_settings(json!({"default_effort": null}))
        .unwrap();
    assert_eq!(fixture.on_disk().settings.default_effort, None);
}

#[test]
fn update_workflow_settings_with_no_default_effort_keeps_it() {
    let fixture = Fixture::new();
    fixture
        .update_settings(json!({"default_effort": "low"}))
        .unwrap();

    fixture
        .update_settings(json!({"default_model": "gpt-5"}))
        .unwrap();

    assert_eq!(fixture.on_disk().settings.default_effort, Some(Effort::Low));
}

#[test]
fn update_workflow_settings_refuses_a_default_effort_outside_the_list() {
    let fixture = Fixture::new();
    let before = fixture.file_text();

    let error = fixture
        .update_settings(json!({"default_effort": "huge"}))
        .unwrap_err();

    for allowed in ALLOWED {
        assert!(error.contains(allowed), "{allowed} missing in: {error}");
    }
    assert_eq!(fixture.file_text(), before);
}

#[test]
fn a_cleared_state_effort_leaves_the_default_effort_of_the_workflow() {
    let fixture = Fixture::new();
    fixture.update_agent(json!({"effort": "high"})).unwrap();
    fixture
        .update_settings(json!({"default_effort": "low"}))
        .unwrap();

    fixture.update_agent(json!({"effort": null})).unwrap();

    let workflow = fixture.on_disk();
    assert_eq!(fixture.agent_effort(), None);
    assert_eq!(workflow.settings.default_effort, Some(Effort::Low));
    let text = fixture.file_text();
    let file: Value = serde_json::from_str(&text).unwrap();
    let agent = file["states"]
        .as_array()
        .unwrap()
        .iter()
        .find(|state| state["id"] == fixture.agent.as_str())
        .unwrap();
    assert!(agent["effort"].is_null());
    assert_eq!(file["settings"]["default_effort"], "low");
}
