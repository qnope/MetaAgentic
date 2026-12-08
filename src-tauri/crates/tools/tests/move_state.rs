mod common;

use model::{Position, State, StateKind, Store, Transition, Workflow};
use tempfile::TempDir;
use tools::ToolResult;
use tools::levels::move_state;
use tools::state_tools::{NewState, add_state};
use tools::workflow_tools::create_workflow;
use tools::workspace_tools::create_workspace;

const FIRST_STEP: &str =
    "This is the first step of its level. Point the Initial step to another step first.";
const NEED_FINAL: &str = "A level needs at least one Final step.";
const INSIDE_ITSELF: &str = "A state cannot be moved inside itself.";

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

    fn move_to(&self, state_id: &str, parent: Option<&str>) -> ToolResult {
        move_state(
            &self.store,
            &self.workspace,
            &self.workflow,
            state_id,
            parent,
        )
    }

    /// Checks that moving `state_id` under `parent` gives `error` and leaves the file as it was.
    fn assert_refused(&self, state_id: &str, parent: Option<&str>, error: &str) {
        let before = self.file_text();
        assert_eq!(self.move_to(state_id, parent), Err(error.to_string()));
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

    /// Changes the file directly, for the data that no tool of this task writes.
    fn edit(&self, change: impl FnOnce(&mut Workflow)) {
        let mut workflow = self.on_disk();
        change(&mut workflow);
        self.store
            .save_workflow(&self.workspace, &workflow)
            .unwrap();
    }

    /// The state `id` of the file on disk, at any depth.
    fn state(&self, id: &str) -> State {
        find(&self.on_disk().states, id)
            .cloned()
            .unwrap_or_else(|| panic!("no state {id}"))
    }

    fn top_level_ids(&self) -> Vec<String> {
        self.on_disk()
            .states
            .iter()
            .map(|state| state.id.clone())
            .collect()
    }

    /// An agent "Developer" at the top level that holds the agent "Write test"; returns their ids.
    fn developer_box(&self) -> (String, String) {
        let developer = self.added(StateKind::Agent, "Developer", None);
        let write_test = self.added(StateKind::Agent, "Write test", Some(&developer));
        (developer, write_test)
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

fn transition(target: &str, event: &str) -> Transition {
    Transition {
        event: event.to_string(),
        target: target.to_string(),
        cond: String::new(),
    }
}

fn top_level_mut<'a>(workflow: &'a mut Workflow, id: &str) -> &'a mut State {
    workflow
        .states
        .iter_mut()
        .find(|state| state.id == id)
        .unwrap()
}

/// The ids of every state of the workflow, at any depth.
fn all_ids(states: &[State]) -> Vec<String> {
    states
        .iter()
        .flat_map(|state| std::iter::once(state.id.clone()).chain(all_ids(&state.children)))
        .collect()
}

fn targets(state: &State) -> Vec<&str> {
    state
        .transitions
        .iter()
        .map(|transition| transition.target.as_str())
        .collect()
}

#[test]
fn move_state_into_a_simple_agent_moves_the_subtree_and_drops_the_sibling_transitions() {
    let fixture = Fixture::new();
    let developer = fixture.added(StateKind::Agent, "Developer", None);
    let write_test = fixture.added(StateKind::Agent, "Write test", None);
    let red = fixture.added(StateKind::Agent, "Red", Some(&write_test));
    let reviewer = fixture.added(StateKind::Agent, "Reviewer", None);
    fixture.edit(|workflow| {
        top_level_mut(workflow, &write_test).transitions =
            vec![transition(&reviewer, "done"), transition("end", "skip")];
        top_level_mut(workflow, &reviewer).transitions = vec![
            transition(&write_test, "rejected"),
            transition("end", "approved"),
        ];
        top_level_mut(workflow, &developer).transitions = vec![transition(&write_test, "")];
    });
    let subtree = fixture.state(&write_test).children;

    let moved = fixture.move_to(&write_test, Some(&developer)).unwrap();

    assert_eq!(moved["id"], write_test.as_str());
    assert!(!fixture.top_level_ids().contains(&write_test));
    let developer = fixture.state(&developer);
    assert_eq!(developer.transitions, vec![]);
    let children = &developer.children;
    assert_eq!(children.len(), 3);
    let (initial, moved, end) = (&children[0], &children[1], &children[2]);
    assert_eq!(initial.kind, StateKind::Initial);
    assert_eq!(initial.transitions, vec![transition(&write_test, "")]);
    assert_eq!(moved.id, write_test);
    assert_eq!(moved.transitions, vec![]);
    assert_eq!(moved.children, subtree);
    assert_eq!(
        moved.children[0].transitions,
        vec![transition(&red, "")],
        "the transitions inside the subtree are kept"
    );
    assert_eq!(end.kind, StateKind::Final);
    assert_eq!(end.name, "End");
    assert_eq!(
        fixture.state(&reviewer).transitions,
        vec![transition("end", "approved")]
    );
    let mut ids = all_ids(&fixture.on_disk().states);
    let count = ids.len();
    ids.sort();
    ids.dedup();
    assert_eq!(ids.len(), count, "every id stays unique: {ids:?}");
}

#[test]
fn move_state_of_the_last_child_to_the_top_level_makes_its_former_parent_a_simple_state_again() {
    let fixture = Fixture::new();
    let (developer, write_test) = fixture.developer_box();
    let inner_steps: Vec<String> = fixture
        .state(&developer)
        .children
        .iter()
        .filter(|state| state.id != write_test)
        .map(|state| state.id.clone())
        .collect();
    fixture.edit(|workflow| {
        let developer = top_level_mut(workflow, &developer);
        developer.collapsed = true;
        let end = developer.children[2].id.clone();
        developer.children[0].transitions = vec![transition(&end, "")];
    });

    fixture.move_to(&write_test, None).unwrap();

    let former_parent = fixture.state(&developer);
    assert_eq!(former_parent.children, vec![]);
    assert!(!former_parent.collapsed);
    assert!(fixture.top_level_ids().contains(&write_test));
    let workflow = fixture.on_disk();
    assert!(
        inner_steps
            .iter()
            .all(|id| find(&workflow.states, id).is_none())
    );
}

#[test]
fn move_state_into_a_final_subworkflow_or_initial_step_is_refused_and_nothing_saved() {
    let fixture = Fixture::new();
    let planner = fixture.added(StateKind::Agent, "Planner", None);
    let library = fixture.added(StateKind::Subworkflow, "Library", None);

    fixture.assert_refused(
        &planner,
        Some("end"),
        "A Final state cannot contain states.",
    );
    fixture.assert_refused(
        &planner,
        Some(&library),
        "A Sub-workflow state cannot contain states.",
    );
    fixture.assert_refused(
        &planner,
        Some("initial"),
        "A Initial state cannot contain states.",
    );
}

#[test]
fn move_state_into_itself_or_one_of_its_descendants_is_refused_and_nothing_saved() {
    let fixture = Fixture::new();
    let (developer, write_test) = fixture.developer_box();
    let red = fixture.added(StateKind::Agent, "Red", Some(&write_test));

    fixture.assert_refused(&developer, Some(&developer), INSIDE_ITSELF);
    fixture.assert_refused(&developer, Some(&write_test), INSIDE_ITSELF);
    fixture.assert_refused(&developer, Some(&red), INSIDE_ITSELF);
}

#[test]
fn move_state_of_the_last_final_step_of_a_level_is_refused_and_nothing_saved() {
    let fixture = Fixture::new();
    let planner = fixture.added(StateKind::Agent, "Planner", None);
    fixture.edit(|workflow| {
        top_level_mut(workflow, "initial").transitions = vec![transition(&planner, "")];
    });

    fixture.assert_refused("end", Some(&planner), NEED_FINAL);
}

#[test]
fn move_state_of_the_first_step_of_a_level_is_refused_and_nothing_saved() {
    let fixture = Fixture::new();
    let (developer, write_test) = fixture.developer_box();
    fixture.added(StateKind::Agent, "Write code", Some(&developer));
    fixture.added(StateKind::Final, "Failed", None);

    fixture.assert_refused(&write_test, None, FIRST_STEP);
    fixture.assert_refused("end", Some(&developer), FIRST_STEP);
}

#[test]
fn write_test_moved_into_developer_then_back_to_the_top_level() {
    let fixture = Fixture::new();
    let developer = fixture.added(StateKind::Agent, "Developer", None);
    let write_test = fixture.added(StateKind::Agent, "Write test", None);
    fixture.edit(|workflow| {
        top_level_mut(workflow, &developer).transitions = vec![transition(&write_test, "")];
        top_level_mut(workflow, &write_test).transitions = vec![transition("end", "")];
    });

    fixture.move_to(&write_test, Some(&developer)).unwrap();

    let developer_state = fixture.state(&developer);
    let names: Vec<&str> = developer_state
        .children
        .iter()
        .map(|state| state.name.as_str())
        .collect();
    assert_eq!(names, ["Initial", "Write test", "End"]);
    assert_eq!(targets(&developer_state.children[0]), [write_test.as_str()]);
    assert_eq!(developer_state.transitions, vec![]);
    assert_eq!(fixture.state(&write_test).transitions, vec![]);
    fixture.assert_refused(&developer, Some(&write_test), INSIDE_ITSELF);
    fixture.edit(|workflow| {
        let children = &mut top_level_mut(workflow, &developer).children;
        let end = children[2].id.clone();
        children[0].transitions = vec![transition(&end, "")];
    });

    fixture.move_to(&write_test, None).unwrap();

    assert_eq!(fixture.state(&developer).children, vec![]);
    assert!(fixture.top_level_ids().contains(&write_test));
}

#[test]
fn move_state_of_the_only_child_of_a_box_back_to_the_top_level_makes_its_parent_simple_again() {
    let fixture = Fixture::new();
    let (developer, write_test) = fixture.developer_box();

    fixture.move_to(&write_test, None).unwrap();

    let developer = fixture.state(&developer);
    assert_eq!(developer.children, vec![]);
    assert!(!developer.collapsed);
    assert!(fixture.top_level_ids().contains(&write_test));
}

#[test]
fn move_state_into_a_simple_agent_places_it_and_the_new_steps_inside_the_box_apart() {
    let fixture = Fixture::new();
    let developer = fixture.added(StateKind::Agent, "Developer", None);
    let write_test = fixture.added(StateKind::Agent, "Write test", None);
    fixture.edit(|workflow| {
        top_level_mut(workflow, &developer).position = Position { x: 300.0, y: 180.0 };
        top_level_mut(workflow, &write_test).position = Position { x: 700.0, y: 500.0 };
    });

    fixture.move_to(&write_test, Some(&developer)).unwrap();

    let developer_state = fixture.state(&developer);
    assert!(
        common::inside_box(&developer_state),
        "{:?}",
        developer_state.children
    );
    let moved = fixture.state(&write_test);
    assert!(
        moved.position.x < 300.0 && moved.position.y < 200.0,
        "the moved state is placed near the top-left corner of the box, not at its old place: {:?}",
        moved.position
    );
    assert_eq!(
        common::overlapping(&fixture.on_disk().states),
        Vec::<(String, String)>::new()
    );
}

#[test]
fn a_box_that_grows_over_its_siblings_pushes_them_aside() {
    let fixture = Fixture::new();
    let developer = fixture.added(StateKind::Agent, "Developer", None);
    let write_test = fixture.added(StateKind::Agent, "Write test", None);
    let reviewer = fixture.added(StateKind::Agent, "Reviewer", None);
    fixture.edit(|workflow| {
        top_level_mut(workflow, &developer).position = Position { x: 300.0, y: 150.0 };
        top_level_mut(workflow, "end").position = Position { x: 520.0, y: 180.0 };
        top_level_mut(workflow, &reviewer).position = Position { x: 320.0, y: 240.0 };
    });

    fixture.move_to(&write_test, Some(&developer)).unwrap();
    fixture.added(StateKind::Tool, "Run tests", Some(&developer));

    assert_eq!(
        fixture.state(&developer).position,
        Position { x: 300.0, y: 150.0 }
    );
    assert_eq!(
        common::overlapping(&fixture.on_disk().states),
        Vec::<(String, String)>::new()
    );
}

#[test]
fn a_state_moved_out_of_a_box_is_placed_apart_from_the_states_of_its_new_level() {
    let fixture = Fixture::new();
    let (developer, write_test) = fixture.developer_box();
    fixture.added(StateKind::Agent, "Write code", Some(&developer));
    fixture.edit(|workflow| {
        let children = &mut top_level_mut(workflow, &developer).children;
        let write_code = children[3].id.clone();
        children[0].transitions = vec![transition(&write_code, "")];
    });

    fixture.move_to(&write_test, None).unwrap();

    assert_eq!(
        common::overlapping(&fixture.on_disk().states),
        Vec::<(String, String)>::new()
    );
}

/// Developer (80,40), Validation (330,40) and End (580,40) side by side at the top level, "Write test" under
/// them; returns the ids of Developer, Validation and Write test.
fn row_of_three(fixture: &Fixture) -> (String, String, String) {
    let developer = fixture.added(StateKind::Agent, "Developer", None);
    let validation = fixture.added(StateKind::Human, "Validation", None);
    let write_test = fixture.added(StateKind::Agent, "Write test", None);
    fixture.edit(|workflow| {
        top_level_mut(workflow, &developer).position = Position { x: 80.0, y: 40.0 };
        top_level_mut(workflow, &validation).position = Position { x: 330.0, y: 40.0 };
        top_level_mut(workflow, "end").position = Position { x: 580.0, y: 40.0 };
        top_level_mut(workflow, &write_test).position = Position { x: 80.0, y: 300.0 };
    });
    (developer, validation, write_test)
}

#[test]
fn a_box_that_grows_pushes_its_siblings_only_next_to_it() {
    let fixture = Fixture::new();
    let (developer, validation, write_test) = row_of_three(&fixture);

    fixture.move_to(&write_test, Some(&developer)).unwrap();

    let developer = fixture.state(&developer);
    for pushed in [fixture.state(&validation), fixture.state("end")] {
        let (gap_x, gap_y) = common::gaps(&developer, &pushed);
        assert!(
            gap_x == 100.0 || gap_y == 60.0,
            "{} at {:?} is pushed farther than next to the box: gaps {gap_x} and {gap_y}",
            pushed.name,
            pushed.position
        );
    }
    assert_eq!(
        common::too_close(&fixture.on_disk().states),
        Vec::<(String, String)>::new()
    );
}

#[test]
fn a_box_that_shrinks_again_pulls_back_the_states_it_pushed_aside() {
    let fixture = Fixture::new();
    let (developer, validation, write_test) = row_of_three(&fixture);
    fixture.move_to(&write_test, Some(&developer)).unwrap();
    assert_ne!(
        fixture.state("end").position,
        Position { x: 580.0, y: 40.0 }
    );

    fixture.move_to(&write_test, None).unwrap();

    assert_eq!(fixture.state(&developer).children, vec![]);
    assert_eq!(
        fixture.state(&validation).position,
        Position { x: 330.0, y: 40.0 }
    );
    assert_eq!(
        fixture.state("end").position,
        Position { x: 580.0, y: 40.0 }
    );
    assert_eq!(
        common::overlapping(&fixture.on_disk().states),
        Vec::<(String, String)>::new()
    );
}
