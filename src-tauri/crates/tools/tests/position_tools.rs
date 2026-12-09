use std::fs;

use model::{Position, StateKind, Store, Workflow};
use serde_json::Value;
use tempfile::TempDir;
use tools::position_tools::{StatePosition, set_positions};
use tools::state_tools::{NewState, add_state};
use tools::workflow_tools::create_workflow;
use tools::workspace_tools::create_workspace;

/// The workflow "TDD" in the workspace "Development" with the agent "Outer" at the top level, "Inner" in it and
/// "Deep" in "Inner", on a root folder kept while the fixture lives.
struct Fixture {
    _root: TempDir,
    store: Store,
    workspace: String,
    workflow: String,
}

impl Fixture {
    fn new() -> Self {
        let root = tempfile::tempdir().unwrap();
        let store = Store::open(root.path()).unwrap();
        let workspace = id_of(&create_workspace(&store, "Development").unwrap());
        let workflow = id_of(&create_workflow(&store, &workspace, "TDD").unwrap());
        let fixture = Self {
            _root: root,
            store,
            workspace,
            workflow,
        };
        fixture.add("Outer", None);
        fixture.add("Inner", Some("outer"));
        fixture.add("Deep", Some("inner"));
        fixture
    }

    fn add(&self, name: &str, parent: Option<&str>) {
        let new_state = NewState {
            kind: StateKind::Agent,
            name: name.to_string(),
            parent: parent.map(str::to_string),
            position: None,
        };
        add_state(&self.store, &self.workspace, &self.workflow, &new_state).unwrap();
    }

    fn file_text(&self) -> String {
        fs::read_to_string(self.store.workflow_file(&self.workspace, &self.workflow)).unwrap()
    }

    fn saved(&self) -> Workflow {
        serde_json::from_str(&self.file_text()).unwrap()
    }

    fn position_of(&self, id: &str) -> Position {
        fn find(states: &[model::State], id: &str) -> Option<Position> {
            states.iter().find_map(|state| {
                if state.id == id {
                    Some(state.position)
                } else {
                    find(&state.children, id)
                }
            })
        }
        find(&self.saved().states, id).unwrap()
    }
}

fn id_of(value: &Value) -> String {
    value["id"].as_str().unwrap().to_string()
}

fn at(state: &str, x: f64, y: f64) -> StatePosition {
    StatePosition {
        state: state.to_string(),
        x,
        y,
    }
}

#[test]
fn set_positions_of_states_at_different_depths_saves_every_position_in_one_write() {
    let fixture = Fixture::new();

    let result = set_positions(
        &fixture.store,
        &fixture.workspace,
        &fixture.workflow,
        &[
            at("outer", 11.0, 12.0),
            at("inner", 21.0, 52.0),
            at("deep", 31.0, 62.0),
        ],
    )
    .unwrap();

    assert_eq!(fixture.position_of("outer"), Position { x: 11.0, y: 12.0 });
    assert_eq!(fixture.position_of("inner"), Position { x: 21.0, y: 52.0 });
    assert_eq!(fixture.position_of("deep"), Position { x: 31.0, y: 62.0 });
    // The result is the workflow of the single write, with every position.
    let returned: Workflow = serde_json::from_value(result).unwrap();
    assert_eq!(returned, fixture.saved());
}

#[test]
fn set_positions_with_an_unknown_state_is_an_error_that_names_it_and_saves_nothing() {
    let fixture = Fixture::new();
    let before = fixture.file_text();

    let error = set_positions(
        &fixture.store,
        &fixture.workspace,
        &fixture.workflow,
        &[at("outer", 11.0, 12.0), at("ghost", 1.0, 2.0)],
    )
    .unwrap_err();

    assert!(error.contains("ghost"), "{error}");
    assert_eq!(fixture.file_text(), before);
}

#[test]
fn set_positions_of_an_unknown_workflow_is_an_error() {
    let fixture = Fixture::new();

    assert_eq!(
        set_positions(
            &fixture.store,
            &fixture.workspace,
            "nothing",
            &[at("outer", 1.0, 2.0)]
        ),
        Err("This workflow does not exist.".to_string())
    );
}
