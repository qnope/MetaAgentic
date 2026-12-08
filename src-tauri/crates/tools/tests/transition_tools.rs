mod common;

use model::{State, StateKind, Store, Transition, Workflow};
use tempfile::TempDir;
use tools::ToolResult;
use tools::levels::move_state;
use tools::state_tools::{NewState, StateChanges, add_state, delete_state, update_state};
use tools::transition_tools::{
    TransitionChanges, add_transition, delete_transition, update_transition,
};
use tools::workflow_tools::create_workflow;
use tools::workspace_tools::create_workspace;

const INITIAL_FIXED: &str = "The Initial step cannot be changed.";
const ONE_TRANSITION: &str = "The Initial step has exactly one transition.";
const NOT_A_TARGET: &str = "The Initial step cannot be a target.";
const FINAL_NO_OUTGOING: &str = "A final state has no outgoing transition.";
const EVENT_REQUIRED: &str = "The event is required.";
const SAME_PARENT: &str = "A transition links two states of the same parent.";
const NO_TRANSITION: &str = "This transition does not exist.";
const FIRST_STEP: &str =
    "This is the first step of its level. Point the Initial step to another step first.";

/// A new workflow "TDD" in the workspace "Development", on a root folder kept while the fixture lives.
/// Its top level is the Initial step "initial" → the Final step "end".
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
        let workspace = id_of(&create_workspace(&store, "Development"));
        let workflow = id_of(&create_workflow(&store, &workspace, "TDD"));
        Self {
            _root: root,
            store,
            workspace,
            workflow,
        }
    }

    /// Adds a state that must be accepted and returns its id.
    fn added(&self, kind: StateKind, name: &str, parent: Option<&str>) -> String {
        let new_state = NewState {
            kind,
            name: name.to_string(),
            parent: parent.map(str::to_string),
            position: None,
        };
        id_of(&add_state(
            &self.store,
            &self.workspace,
            &self.workflow,
            &new_state,
        ))
    }

    /// The workflow "TDD" with the agents Planner and Developer at the top level; returns their ids.
    fn planner_and_developer() -> (Self, String, String) {
        let fixture = Self::new();
        let planner = fixture.added(StateKind::Agent, "Planner", None);
        let developer = fixture.added(StateKind::Agent, "Developer", None);
        (fixture, planner, developer)
    }

    fn add(&self, state_id: &str, event: &str, target: &str, cond: &str) -> ToolResult {
        add_transition(
            &self.store,
            &self.workspace,
            &self.workflow,
            state_id,
            event,
            target,
            cond,
        )
    }

    fn update(&self, state_id: &str, index: usize, changes: TransitionChanges) -> ToolResult {
        update_transition(
            &self.store,
            &self.workspace,
            &self.workflow,
            state_id,
            index,
            &changes,
        )
    }

    fn delete(&self, state_id: &str, index: usize) -> ToolResult {
        delete_transition(
            &self.store,
            &self.workspace,
            &self.workflow,
            state_id,
            index,
        )
    }

    /// Checks that `call` gives `error` and leaves the file as it was.
    fn assert_refused(&self, call: impl FnOnce() -> ToolResult, error: &str) {
        let before = self.file_text();
        assert_eq!(call(), Err(error.to_string()));
        assert_eq!(self.file_text(), before);
    }

    /// The workflow as written on disk.
    fn on_disk(&self) -> Workflow {
        self.store
            .load_workflow(&self.workspace, &self.workflow)
            .unwrap()
    }

    fn file_text(&self) -> String {
        std::fs::read_to_string(self.store.workflow_file(&self.workspace, &self.workflow)).unwrap()
    }

    /// The transitions of the state `id` in the file on disk, at any depth.
    fn transitions(&self, id: &str) -> Vec<Transition> {
        find(&self.on_disk().states, id)
            .unwrap_or_else(|| panic!("no state {id}"))
            .transitions
            .clone()
    }
}

fn id_of(result: &ToolResult) -> String {
    result.as_ref().unwrap()["id"].as_str().unwrap().to_string()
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

fn transition(target: &str, event: &str, cond: &str) -> Transition {
    Transition {
        event: event.to_string(),
        target: target.to_string(),
        cond: cond.to_string(),
    }
}

fn new_target(target: &str) -> TransitionChanges {
    TransitionChanges {
        target: Some(target.to_string()),
        ..TransitionChanges::default()
    }
}

#[test]
fn add_transition_from_planner_to_developer_with_a_condition_is_saved() {
    let (fixture, planner, developer) = Fixture::planner_and_developer();

    let source = fixture
        .add(&planner, "plan.ready", &developer, "tests listed")
        .unwrap();

    let expected = vec![transition(&developer, "plan.ready", "tests listed")];
    assert_eq!(fixture.transitions(&planner), expected);
    assert_eq!(source["id"], planner.as_str());
    assert_eq!(source["transitions"][0]["target"], developer.as_str());
}

#[test]
fn add_transition_from_a_final_step_is_refused_and_nothing_saved() {
    let (fixture, planner, _) = Fixture::planner_and_developer();

    fixture.assert_refused(
        || fixture.add("end", "restart", &planner, ""),
        FINAL_NO_OUTGOING,
    );
}

#[test]
fn add_transition_with_an_empty_event_is_refused_and_nothing_saved() {
    let (fixture, planner, developer) = Fixture::planner_and_developer();

    fixture.assert_refused(|| fixture.add(&planner, "", &developer, ""), EVENT_REQUIRED);
    fixture.assert_refused(
        || fixture.add(&planner, "   ", &developer, ""),
        EVENT_REQUIRED,
    );
}

#[test]
fn add_transition_with_an_event_already_used_by_the_state_is_refused_and_nothing_saved() {
    let (fixture, planner, developer) = Fixture::planner_and_developer();
    fixture.add(&planner, "plan.ready", &developer, "").unwrap();

    fixture.assert_refused(
        || fixture.add(&planner, "plan.ready", "end", ""),
        r#"The state "Planner" already has a transition "plan.ready"."#,
    );
}

#[test]
fn add_transition_to_a_state_of_another_level_is_refused_and_nothing_saved() {
    let (fixture, planner, developer) = Fixture::planner_and_developer();
    let write_test = fixture.added(StateKind::Agent, "Write test", Some(&developer));

    fixture.assert_refused(
        || fixture.add(&planner, "plan.ready", &write_test, ""),
        SAME_PARENT,
    );
    fixture.assert_refused(
        || fixture.add(&write_test, "written", &planner, ""),
        SAME_PARENT,
    );
}

#[test]
fn update_transition_of_a_normal_transition_saves_its_event_target_and_condition() {
    let (fixture, planner, developer) = Fixture::planner_and_developer();
    fixture.add(&planner, "plan.ready", &developer, "").unwrap();
    fixture.add(&planner, "plan.failed", "end", "").unwrap();

    let source = fixture
        .update(
            &planner,
            0,
            TransitionChanges {
                event: Some("plan.done".to_string()),
                target: Some("end".to_string()),
                cond: Some("all tasks planned".to_string()),
            },
        )
        .unwrap();

    let expected = vec![
        transition("end", "plan.done", "all tasks planned"),
        transition("end", "plan.failed", ""),
    ];
    assert_eq!(fixture.transitions(&planner), expected);
    assert_eq!(source["id"], planner.as_str());
}

#[test]
fn update_transition_with_a_wrong_event_target_or_index_is_refused_and_nothing_saved() {
    let (fixture, planner, developer) = Fixture::planner_and_developer();
    let write_test = fixture.added(StateKind::Agent, "Write test", Some(&developer));
    fixture.add(&planner, "plan.ready", &developer, "").unwrap();
    fixture.add(&planner, "plan.failed", "end", "").unwrap();
    let event = |event: &str| TransitionChanges {
        event: Some(event.to_string()),
        ..TransitionChanges::default()
    };

    fixture.assert_refused(|| fixture.update(&planner, 0, event(" ")), EVENT_REQUIRED);
    fixture.assert_refused(
        || fixture.update(&planner, 0, event("plan.failed")),
        r#"The state "Planner" already has a transition "plan.failed"."#,
    );
    fixture.assert_refused(
        || fixture.update(&planner, 0, new_target(&write_test)),
        SAME_PARENT,
    );
    fixture.assert_refused(
        || fixture.update(&planner, 2, new_target("end")),
        NO_TRANSITION,
    );
    assert!(fixture.update(&planner, 0, event("plan.ready")).is_ok());
}

#[test]
fn delete_transition_of_a_normal_transition_removes_it_from_the_file() {
    let (fixture, planner, developer) = Fixture::planner_and_developer();
    fixture.add(&planner, "plan.ready", &developer, "").unwrap();
    fixture.add(&planner, "plan.failed", "end", "").unwrap();

    let source = fixture.delete(&planner, 0).unwrap();

    assert_eq!(
        fixture.transitions(&planner),
        vec![transition("end", "plan.failed", "")]
    );
    assert_eq!(source["id"], planner.as_str());
    fixture.assert_refused(|| fixture.delete(&planner, 1), NO_TRANSITION);
}

#[test]
fn update_move_and_delete_of_the_initial_step_are_refused_and_nothing_saved() {
    let (fixture, _, developer) = Fixture::planner_and_developer();
    let (store, workspace, workflow) = (&fixture.store, &fixture.workspace, &fixture.workflow);
    let rename = StateChanges {
        name: Some("Start".to_string()),
        ..StateChanges::default()
    };

    fixture.assert_refused(
        || update_state(store, workspace, workflow, "initial", &rename),
        INITIAL_FIXED,
    );
    fixture.assert_refused(
        || move_state(store, workspace, workflow, "initial", Some(&developer)),
        INITIAL_FIXED,
    );
    fixture.assert_refused(
        || delete_state(store, workspace, workflow, "initial"),
        INITIAL_FIXED,
    );
}

#[test]
fn add_transition_from_the_initial_step_or_delete_of_its_transition_is_refused() {
    let (fixture, planner, _) = Fixture::planner_and_developer();

    fixture.assert_refused(
        || fixture.add("initial", "start", &planner, ""),
        ONE_TRANSITION,
    );
    fixture.assert_refused(|| fixture.delete("initial", 0), ONE_TRANSITION);
}

#[test]
fn a_transition_that_targets_the_initial_step_is_refused_and_nothing_saved() {
    let (fixture, planner, developer) = Fixture::planner_and_developer();
    fixture.add(&planner, "plan.ready", &developer, "").unwrap();

    fixture.assert_refused(
        || fixture.add(&planner, "restart", "initial", ""),
        NOT_A_TARGET,
    );
    fixture.assert_refused(
        || fixture.update(&planner, 0, new_target("initial")),
        NOT_A_TARGET,
    );
    fixture.assert_refused(
        || fixture.update("initial", 0, new_target("initial")),
        NOT_A_TARGET,
    );
}

#[test]
fn update_transition_of_the_initial_step_to_another_sibling_saves_the_new_first_step() {
    let (fixture, _, developer) = Fixture::planner_and_developer();

    fixture
        .update("initial", 0, new_target(&developer))
        .unwrap();

    assert_eq!(
        fixture.transitions("initial"),
        vec![transition(&developer, "", "")]
    );
    fixture.assert_refused(
        || {
            delete_state(
                &fixture.store,
                &fixture.workspace,
                &fixture.workflow,
                &developer,
            )
        },
        FIRST_STEP,
    );
    delete_state(&fixture.store, &fixture.workspace, &fixture.workflow, "end")
        .expect_err("End is the last Final step");
}

#[test]
fn update_transition_of_the_initial_step_inside_a_box_saves_the_new_first_step() {
    let (fixture, _, developer) = Fixture::planner_and_developer();
    let write_test = fixture.added(StateKind::Agent, "Write test", Some(&developer));
    let write_code = fixture.added(StateKind::Agent, "Write code", Some(&developer));
    let inner_initial = find(&fixture.on_disk().states, &developer)
        .unwrap()
        .children[0]
        .id
        .clone();
    assert_eq!(
        fixture.transitions(&inner_initial),
        vec![transition(&write_test, "", "")]
    );

    fixture
        .update(&inner_initial, 0, new_target(&write_code))
        .unwrap();

    assert_eq!(
        fixture.transitions(&inner_initial),
        vec![transition(&write_code, "", "")]
    );
}

#[test]
fn update_transition_of_the_initial_step_keeps_its_event_and_condition_empty() {
    let (fixture, planner, developer) = Fixture::planner_and_developer();
    let write_test = fixture.added(StateKind::Agent, "Write test", Some(&developer));

    fixture.assert_refused(
        || {
            fixture.update(
                "initial",
                0,
                TransitionChanges {
                    event: Some("start".to_string()),
                    ..new_target(&planner)
                },
            )
        },
        INITIAL_FIXED,
    );
    fixture.assert_refused(
        || {
            fixture.update(
                "initial",
                0,
                TransitionChanges {
                    cond: Some("ready".to_string()),
                    ..TransitionChanges::default()
                },
            )
        },
        INITIAL_FIXED,
    );
    fixture.assert_refused(
        || fixture.update("initial", 0, new_target(&write_test)),
        SAME_PARENT,
    );
}

#[test]
fn update_transition_of_the_initial_step_places_it_left_of_its_new_first_step_clear_of_other_states()
 {
    let (fixture, planner, _) = Fixture::planner_and_developer();
    fixture.added(StateKind::Agent, "Reviewer", None);
    fixture.added(StateKind::Human, "Validation", None);

    let initial = fixture.update("initial", 0, new_target(&planner)).unwrap();

    let states = fixture.on_disk().states;
    assert_eq!(common::misplaced_initial(&states), None);
    assert_eq!(common::overlapping(&states), Vec::<(String, String)>::new());
    let saved = find(&states, "initial").unwrap();
    assert_eq!(initial, serde_json::to_value(saved).unwrap());
}

#[test]
fn update_transition_of_the_initial_step_of_a_box_places_it_left_of_its_new_first_step() {
    let fixture = Fixture::new();
    let developer = fixture.added(StateKind::Agent, "Developer", None);
    let write_test = fixture.added(StateKind::Agent, "Write test", Some(&developer));
    fixture.added(StateKind::Agent, "Red", Some(&write_test));
    let write_code = fixture.added(StateKind::Agent, "Write code", Some(&developer));
    fixture.added(StateKind::Tool, "Run tests", Some(&developer));
    let box_initial = find(&fixture.on_disk().states, &developer)
        .unwrap()
        .children[0]
        .id
        .clone();

    fixture
        .update(&box_initial, 0, new_target(&write_code))
        .unwrap();

    let states = fixture.on_disk().states;
    let developer = find(&states, &developer).unwrap();
    assert_eq!(common::misplaced_initial(&developer.children), None);
    assert!(common::inside_box(developer), "{:?}", developer.children);
    assert_eq!(common::overlapping(&states), Vec::<(String, String)>::new());
}
