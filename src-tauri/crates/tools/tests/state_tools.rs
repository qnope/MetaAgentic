mod common;

use model::{Position, ScriptLanguage, State, StateKind, Store, Transition, Workflow};
use tempfile::TempDir;
use tools::ToolResult;
use tools::state_tools::{NewState, StateChanges, add_state, delete_state, update_state};
use tools::workflow_tools::create_workflow;
use tools::workspace_tools::create_workspace;

const FIRST_STEP: &str =
    "This is the first step of its level. Point the Initial step to another step first.";
const NEED_FINAL: &str = "A level needs at least one Final step.";
const ONE_INITIAL: &str = "A level has exactly one Initial step.";

/// The tools file of the workflow: the functions of the "for each" calls of the tests.
const TOOLS_FILE: &str = "def tdd_progress(command):\n    return []\n";

/// A new workflow "TDD" in the workspace "Development", on a root folder kept while the fixture lives, with the
/// tools file `TOOLS_FILE`.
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
        tools::python_tools::write_python_tools(&store, &workspace, &workflow, TOOLS_FILE).unwrap();
        Self {
            _root: root,
            store,
            workspace,
            workflow,
        }
    }

    fn add(&self, kind: StateKind, name: &str, parent: Option<&str>) -> ToolResult {
        let new_state = NewState {
            kind,
            name: name.to_string(),
            parent: parent.map(str::to_string),
            position: None,
        };
        add_state(&self.store, &self.workspace, &self.workflow, &new_state)
    }

    /// Adds a state that must be accepted and returns its id.
    fn added(&self, kind: StateKind, name: &str, parent: Option<&str>) -> String {
        id_of(&self.add(kind, name, parent))
    }

    fn update(&self, state_id: &str, changes: StateChanges) -> ToolResult {
        update_state(
            &self.store,
            &self.workspace,
            &self.workflow,
            state_id,
            &changes,
        )
    }

    fn delete(&self, state_id: &str) -> ToolResult {
        delete_state(&self.store, &self.workspace, &self.workflow, state_id)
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

fn ids(states: &[State]) -> Vec<&str> {
    states.iter().map(|state| state.id.as_str()).collect()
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

fn kind_change(kind: StateKind) -> StateChanges {
    StateChanges {
        kind: Some(kind),
        ..StateChanges::default()
    }
}

fn collapse(collapsed: bool) -> StateChanges {
    StateChanges {
        collapsed: Some(collapsed),
        ..StateChanges::default()
    }
}

fn rename(name: &str) -> StateChanges {
    StateChanges {
        name: Some(name.to_string()),
        ..StateChanges::default()
    }
}

#[test]
fn add_state_agent_at_the_top_level_gets_a_slug_id_and_the_default_model_saved_on_disk() {
    let fixture = Fixture::new();
    let default_model = fixture.on_disk().settings.default_model;

    let added = fixture.add(StateKind::Agent, "Planner", None).unwrap();

    assert_eq!(added["id"], "planner");
    assert_eq!(added["model"], default_model.as_str());
    let planner = fixture
        .on_disk()
        .states
        .into_iter()
        .find(|state| state.id == "planner")
        .unwrap();
    assert_eq!(planner.name, "Planner");
    assert_eq!(planner.kind, StateKind::Agent);
    assert_eq!(planner.model, Some(default_model));
}

#[test]
fn add_state_of_kind_box_gives_a_box_with_no_model() {
    let fixture = Fixture::new();

    let added = fixture.add(StateKind::Box, "Tasks", None).unwrap();

    assert_eq!(added["kind"], "box");
    assert_eq!(added["model"], serde_json::Value::Null);
    let tasks = fixture.state(&id_of(&Ok(added)));
    assert_eq!((tasks.kind, tasks.model), (StateKind::Box, None));
}

#[test]
fn add_state_gives_no_model_to_a_human_step() {
    let fixture = Fixture::new();

    let human = fixture.added(StateKind::Human, "Validation", None);

    assert_eq!(fixture.state(&human).model, None);
}

#[test]
fn move_state_of_an_agent_into_a_box_makes_it_a_child_of_the_box() {
    let fixture = Fixture::new();
    let tasks = fixture.added(StateKind::Box, "Tasks", None);
    let developer = fixture.added(StateKind::Agent, "Developer", None);

    tools::levels::move_state(
        &fixture.store,
        &fixture.workspace,
        &fixture.workflow,
        &developer,
        Some(&tasks),
    )
    .unwrap();

    let children = fixture.state(&tasks).children;
    assert!(ids(&children).contains(&developer.as_str()), "{children:?}");
}

#[test]
fn add_state_of_kind_tool_is_refused_with_the_list_of_kinds_and_nothing_saved() {
    let fixture = Fixture::new();
    let before = fixture.file_text();

    let args = serde_json::json!({
        "workspace": fixture.workspace,
        "workflow": fixture.workflow,
        "kind": "tool",
        "name": "Run tests",
    });
    let message = tools::registry::call(&fixture.store, "add_state", &args).unwrap_err();

    for kind in ["agent", "box", "human", "subworkflow", "final"] {
        assert!(message.contains(kind), "{message:?} should list {kind}");
    }
    assert_eq!(fixture.file_text(), before);
}

#[test]
fn update_state_to_the_kind_tool_is_refused_and_nothing_saved() {
    let fixture = Fixture::new();
    let developer = fixture.added(StateKind::Agent, "Developer", None);
    let before = fixture.file_text();

    let message = fixture
        .update_through_registry(&developer, serde_json::json!({"kind": "tool"}))
        .unwrap_err();

    assert!(message.contains("box"), "{message:?} should list box");
    assert_eq!(fixture.file_text(), before);
}

#[test]
fn update_state_of_an_agent_with_a_model_to_a_box_removes_the_model() {
    let fixture = Fixture::new();
    let developer = fixture.added(StateKind::Agent, "Developer", None);
    assert!(fixture.state(&developer).model.is_some());

    let updated = fixture
        .update(&developer, kind_change(StateKind::Box))
        .unwrap();

    assert_eq!(updated["model"], serde_json::Value::Null);
    let developer = fixture.state(&developer);
    assert_eq!((developer.kind, developer.model), (StateKind::Box, None));
}

#[test]
fn add_state_builds_a_unique_id_at_any_depth() {
    let fixture = Fixture::new();
    let (_, write_test) = fixture.developer_box();

    let other = fixture.added(StateKind::Agent, "Write-test", None);

    assert_eq!(write_test, "write-test");
    assert_eq!(other, "write-test-2");
}

#[test]
fn add_state_of_kind_initial_is_refused() {
    let fixture = Fixture::new();
    let before = fixture.file_text();

    assert_eq!(
        fixture.add(StateKind::Initial, "Start", None),
        Err(ONE_INITIAL.to_string())
    );
    assert_eq!(fixture.file_text(), before);
}

#[test]
fn add_state_or_update_state_with_an_empty_name_is_refused() {
    let fixture = Fixture::new();
    let planner = fixture.added(StateKind::Agent, "Planner", None);

    assert_eq!(
        fixture.add(StateKind::Agent, "", None),
        Err("The name is required.".to_string())
    );
    assert_eq!(
        fixture.update(&planner, rename("  ")),
        Err("The name is required.".to_string())
    );
    assert_eq!(fixture.state(&planner).name, "Planner");
}

#[test]
fn a_name_used_at_another_depth_in_another_case_is_refused() {
    let fixture = Fixture::new();
    let (developer, _) = fixture.developer_box();
    fixture.added(StateKind::Agent, "Planner", Some(&developer));
    let reviewer = fixture.added(StateKind::Agent, "Reviewer", None);

    assert_eq!(
        fixture.add(StateKind::Agent, "planner", None),
        Err(r#"A state named "planner" already exists."#.to_string())
    );
    assert_eq!(
        fixture.update(&reviewer, rename("PLANNER")),
        Err(r#"A state named "PLANNER" already exists."#.to_string())
    );
}

#[test]
fn update_state_may_keep_the_name_of_the_state_in_another_case() {
    let fixture = Fixture::new();
    let planner = fixture.added(StateKind::Agent, "Planner", None);

    fixture.update(&planner, rename("planner")).unwrap();

    assert_eq!(fixture.state(&planner).name, "planner");
}

#[test]
fn final_steps_of_different_levels_may_share_a_name_but_not_in_the_same_level() {
    let fixture = Fixture::new();
    let (developer, _) = fixture.developer_box();
    let inner_end = fixture.state(&developer).children[2].id.clone();
    fixture.update(&inner_end, rename("Done")).unwrap();

    let end = fixture.add(StateKind::Final, "End", Some(&developer));

    assert!(end.is_ok(), "{end:?}");
    assert_eq!(
        fixture.add(StateKind::Final, "end", None),
        Err(r#"A state named "end" already exists."#.to_string())
    );
    assert_eq!(
        fixture.add(StateKind::Agent, "End", Some(&developer)),
        Err(r#"A state named "End" already exists."#.to_string())
    );
}

#[test]
fn add_state_in_a_simple_agent_creates_its_initial_and_final_steps() {
    let fixture = Fixture::new();

    let (developer, write_test) = fixture.developer_box();

    let children = fixture.state(&developer).children;
    assert_eq!(children.len(), 3);
    let (initial, child, end) = (&children[0], &children[1], &children[2]);
    assert_eq!(initial.kind, StateKind::Initial);
    assert_eq!(initial.transitions, vec![transition(&write_test, "")]);
    assert_eq!(child.id, write_test);
    assert_eq!(end.kind, StateKind::Final);
    assert_eq!(end.name, "End");
    let top_level = fixture.on_disk().states;
    let top_ids = ids(&top_level);
    assert!(
        !top_ids.contains(&initial.id.as_str()) && !top_ids.contains(&end.id.as_str()),
        "{top_ids:?}"
    );
}

#[test]
fn add_state_in_a_box_keeps_its_initial_and_final_steps() {
    let fixture = Fixture::new();
    let (developer, write_test) = fixture.developer_box();

    let write_code = fixture.added(StateKind::Box, "Write code", Some(&developer));

    let children = fixture.state(&developer).children;
    assert_eq!(children.len(), 4);
    assert_eq!(
        children
            .iter()
            .filter(|state| state.kind == StateKind::Initial)
            .count(),
        1
    );
    assert_eq!(children[0].transitions, vec![transition(&write_test, "")]);
    assert!(ids(&children).contains(&write_code.as_str()));
}

#[test]
fn add_state_in_a_final_step_or_a_missing_parent_is_refused() {
    let fixture = Fixture::new();

    assert_eq!(
        fixture.add(StateKind::Agent, "Planner", Some("end")),
        Err("A Final state cannot contain states.".to_string())
    );
    assert_eq!(
        fixture.add(StateKind::Agent, "Planner", Some("nowhere")),
        Err("This state does not exist.".to_string())
    );
}

#[test]
fn delete_state_of_the_last_child_of_a_box_makes_it_a_simple_state_again() {
    let fixture = Fixture::new();
    let (developer, write_test) = fixture.developer_box();
    fixture.update(&developer, collapse(true)).unwrap();
    fixture.edit(|workflow| {
        let children = &mut top_level_mut(workflow, &developer).children;
        let end = children[2].id.clone();
        children[0].transitions = vec![transition(&end, "")];
    });

    fixture.delete(&write_test).unwrap();

    let developer = fixture.state(&developer);
    assert_eq!(developer.children, vec![]);
    assert!(!developer.collapsed);
}

#[test]
fn update_state_to_final_removes_its_transitions() {
    let fixture = Fixture::new();
    let planner = fixture.added(StateKind::Agent, "Planner", None);
    fixture.edit(|workflow| {
        top_level_mut(workflow, &planner).transitions = vec![transition("end", "done")];
    });

    fixture
        .update(&planner, kind_change(StateKind::Final))
        .unwrap();

    let planner = fixture.state(&planner);
    assert_eq!(planner.kind, StateKind::Final);
    assert_eq!(planner.transitions, vec![]);
}

#[test]
fn update_state_of_a_box_to_final_or_subworkflow_is_refused_and_nothing_saved() {
    let fixture = Fixture::new();
    let (developer, _) = fixture.developer_box();
    let before = fixture.file_text();

    assert_eq!(
        fixture.update(&developer, kind_change(StateKind::Final)),
        Err("A Final state cannot contain states.".to_string())
    );
    assert_eq!(
        fixture.update(&developer, kind_change(StateKind::Subworkflow)),
        Err("A Sub-workflow state cannot contain states.".to_string())
    );
    assert_eq!(fixture.file_text(), before);
}

#[test]
fn update_state_to_initial_is_refused() {
    let fixture = Fixture::new();
    let planner = fixture.added(StateKind::Agent, "Planner", None);
    let before = fixture.file_text();

    assert_eq!(
        fixture.update(&planner, kind_change(StateKind::Initial)),
        Err(ONE_INITIAL.to_string())
    );
    assert_eq!(fixture.file_text(), before);
}

#[test]
fn update_state_of_the_last_final_step_to_another_kind_is_refused() {
    let fixture = Fixture::new();
    let before = fixture.file_text();

    assert_eq!(
        fixture.update("end", kind_change(StateKind::Agent)),
        Err(NEED_FINAL.to_string())
    );
    assert_eq!(fixture.file_text(), before);
}

#[test]
fn update_state_of_a_final_step_that_is_not_the_last_one_changes_its_kind() {
    let fixture = Fixture::new();
    fixture.added(StateKind::Final, "Failed", None);

    fixture
        .update("end", kind_change(StateKind::Agent))
        .unwrap();

    assert_eq!(fixture.state("end").kind, StateKind::Agent);
}

#[test]
fn update_state_saves_the_fields_given_and_keeps_the_others() {
    let fixture = Fixture::new();
    let planner = fixture.added(StateKind::Agent, "Planner", None);

    let changes = StateChanges {
        prompt: Some("Plan the work.".to_string()),
        position: Some(Position { x: 12.0, y: 34.0 }),
        tools: Some(vec!["Read".to_string()]),
        max_turns: Some(8),
        model: Some("gpt-5".to_string()),
        ..StateChanges::default()
    };
    fixture.update(&planner, changes).unwrap();

    let planner = fixture.state(&planner);
    assert_eq!(planner.name, "Planner");
    assert_eq!(planner.kind, StateKind::Agent);
    assert_eq!(planner.prompt, "Plan the work.");
    assert_eq!(planner.position, Position { x: 12.0, y: 34.0 });
    assert_eq!(planner.tools, vec!["Read".to_string()]);
    assert_eq!(planner.max_turns, Some(8));
    assert_eq!(planner.model, Some("gpt-5".to_string()));
}

#[test]
fn delete_state_of_the_last_final_step_is_refused() {
    let fixture = Fixture::new();
    let before = fixture.file_text();

    assert_eq!(fixture.delete("end"), Err(NEED_FINAL.to_string()));
    assert_eq!(fixture.file_text(), before);
}

#[test]
fn delete_state_of_the_first_step_of_a_level_is_refused() {
    let fixture = Fixture::new();
    let (developer, write_test) = fixture.developer_box();
    fixture.added(StateKind::Agent, "Write code", Some(&developer));
    fixture.added(StateKind::Final, "Failed", None);
    let before = fixture.file_text();

    assert_eq!(fixture.delete(&write_test), Err(FIRST_STEP.to_string()));
    assert_eq!(fixture.delete("end"), Err(FIRST_STEP.to_string()));
    assert_eq!(fixture.file_text(), before);
}

#[test]
fn delete_state_removes_its_subtree_and_the_transitions_that_target_it() {
    let fixture = Fixture::new();
    let (developer, write_test) = fixture.developer_box();
    let reviewer = fixture.added(StateKind::Agent, "Reviewer", None);
    fixture.edit(|workflow| {
        top_level_mut(workflow, &reviewer).transitions = vec![
            transition(&developer, "rejected"),
            transition("end", "approved"),
        ];
    });
    let inner_ids: Vec<String> = fixture
        .state(&developer)
        .children
        .iter()
        .map(|state| state.id.clone())
        .collect();

    fixture.delete(&developer).unwrap();

    let workflow = fixture.on_disk();
    assert!(find(&workflow.states, &developer).is_none());
    assert!(find(&workflow.states, &write_test).is_none());
    assert!(
        inner_ids
            .iter()
            .all(|id| find(&workflow.states, id).is_none())
    );
    assert_eq!(
        fixture.state(&reviewer).transitions,
        vec![transition("end", "approved")]
    );
}

#[test]
fn update_state_collapsed_on_a_box_is_saved_on_disk() {
    let fixture = Fixture::new();
    let (developer, _) = fixture.developer_box();

    fixture.update(&developer, collapse(true)).unwrap();
    assert!(fixture.state(&developer).collapsed);

    fixture.update(&developer, collapse(false)).unwrap();
    assert!(!fixture.state(&developer).collapsed);
}

#[test]
fn developer_box_built_then_deleted_with_its_subtree() {
    let fixture = Fixture::new();
    let developer = fixture.added(StateKind::Agent, "Developer", None);
    let write_test = fixture.added(StateKind::Agent, "Write test", Some(&developer));

    let children = fixture.state(&developer).children;
    assert_eq!(
        children
            .iter()
            .map(|state| state.name.as_str())
            .collect::<Vec<_>>(),
        ["Initial", "Write test", "End"]
    );
    assert_eq!(children[0].transitions, vec![transition(&write_test, "")]);
    let write_code = fixture.added(StateKind::Agent, "Write code", Some(&developer));
    assert_eq!(fixture.delete(&write_test), Err(FIRST_STEP.to_string()));

    let reviewer = fixture.added(StateKind::Agent, "Reviewer", None);
    fixture.edit(|workflow| {
        top_level_mut(workflow, &reviewer).transitions = vec![transition(&developer, "rejected")];
    });

    fixture.delete(&developer).unwrap();

    let workflow = fixture.on_disk();
    assert_eq!(ids(&workflow.states), ["initial", "end", reviewer.as_str()]);
    assert!(find(&workflow.states, &write_test).is_none());
    assert!(find(&workflow.states, &write_code).is_none());
    assert_eq!(fixture.state(&reviewer).transitions, vec![]);
    assert_eq!(workflow.states[0].transitions, vec![transition("end", "")]);
}

#[test]
fn delete_state_of_the_only_child_of_a_box_makes_it_simple_even_when_it_is_the_first_step() {
    let fixture = Fixture::new();
    let (developer, write_test) = fixture.developer_box();
    fixture.update(&developer, collapse(true)).unwrap();

    fixture.delete(&write_test).unwrap();

    let developer = fixture.state(&developer);
    assert_eq!(developer.children, vec![]);
    assert!(!developer.collapsed);
}

#[test]
fn update_state_of_the_last_final_step_named_like_a_final_of_another_level_gives_the_final_error() {
    let fixture = Fixture::new();
    let (developer, _) = fixture.developer_box();
    let inner_end = fixture.state(&developer).children[2].clone();
    assert_eq!(inner_end.name, "End");
    let before = fixture.file_text();

    assert_eq!(
        fixture.update("end", kind_change(StateKind::Agent)),
        Err(NEED_FINAL.to_string())
    );
    assert_eq!(
        fixture.update(&inner_end.id, kind_change(StateKind::Agent)),
        Err(NEED_FINAL.to_string())
    );
    assert_eq!(fixture.file_text(), before);
}

#[test]
fn add_state_without_a_position_places_each_new_state_on_a_free_spot() {
    let fixture = Fixture::new();

    fixture.added(StateKind::Agent, "New agent", None);
    fixture.added(StateKind::Box, "New box", None);
    fixture.added(StateKind::Human, "Validation", None);
    fixture.added(StateKind::Subworkflow, "Sub-workflow", None);
    fixture.added(StateKind::Final, "End 2", None);

    assert_eq!(
        common::overlapping(&fixture.on_disk().states),
        Vec::<(String, String)>::new()
    );
}

#[test]
fn add_state_without_a_position_in_a_box_places_its_children_apart_under_the_header() {
    let fixture = Fixture::new();
    let (developer, _) = fixture.developer_box();

    fixture.added(StateKind::Agent, "Write code", Some(&developer));
    fixture.added(StateKind::Box, "Run tests", Some(&developer));

    let developer = fixture.state(&developer);
    assert!(common::inside_box(&developer), "{:?}", developer.children);
    assert_eq!(
        common::overlapping(&fixture.on_disk().states),
        Vec::<(String, String)>::new()
    );
}

#[test]
fn add_state_with_a_position_keeps_it() {
    let fixture = Fixture::new();
    let new_state = NewState {
        kind: StateKind::Agent,
        name: "Planner".to_string(),
        parent: None,
        position: Some(Position { x: 12.0, y: 34.0 }),
    };

    let added = add_state(
        &fixture.store,
        &fixture.workspace,
        &fixture.workflow,
        &new_state,
    )
    .unwrap();

    assert_eq!(
        fixture.state(added["id"].as_str().unwrap()).position,
        Position { x: 12.0, y: 34.0 }
    );
}

#[test]
fn update_state_of_a_position_that_grows_a_box_pushes_aside_the_states_it_would_cover() {
    let fixture = Fixture::new();
    let (developer, write_test) = fixture.developer_box();
    fixture.edit(|workflow| {
        top_level_mut(workflow, &developer).position = Position { x: 100.0, y: 100.0 };
        top_level_mut(workflow, "end").position = Position { x: 700.0, y: 120.0 };
    });

    let changes = StateChanges {
        position: Some(Position { x: 600.0, y: 60.0 }),
        ..StateChanges::default()
    };
    fixture.update(&write_test, changes).unwrap();

    assert_eq!(
        fixture.state(&write_test).position,
        Position { x: 600.0, y: 60.0 }
    );
    assert_eq!(
        common::overlapping(&fixture.on_disk().states),
        Vec::<(String, String)>::new()
    );
}

#[test]
fn add_state_without_a_position_returns_the_state_at_the_free_spot_where_it_was_saved() {
    let fixture = Fixture::new();
    fixture.added(StateKind::Agent, "Planner", None);

    let reviewer = fixture.add(StateKind::Agent, "Reviewer", None).unwrap();
    let developer = fixture.added(StateKind::Agent, "Developer", None);
    let write_test = fixture
        .add(StateKind::Agent, "Write test", Some(&developer))
        .unwrap();
    let write_code = fixture
        .add(StateKind::Agent, "Write code", Some(&developer))
        .unwrap();

    for added in [reviewer, write_test, write_code] {
        let saved = fixture.state(added["id"].as_str().unwrap());
        assert_eq!(added, serde_json::to_value(&saved).unwrap());
    }
}

#[test]
fn add_state_without_a_position_leaves_room_for_a_readable_arrow_and_label_between_states() {
    let fixture = Fixture::new();
    fixture.added(StateKind::Agent, "Planner", None);
    let developer = fixture.added(StateKind::Agent, "Developer", None);
    fixture.added(StateKind::Agent, "Reviewer", None);
    fixture.added(StateKind::Human, "Validation", None);
    fixture.added(StateKind::Agent, "Write test", Some(&developer));
    fixture.added(StateKind::Agent, "Write code", Some(&developer));

    assert_eq!(
        common::too_close(&fixture.on_disk().states),
        Vec::<(String, String)>::new()
    );
}

#[test]
fn add_state_of_the_first_child_of_a_box_at_a_position_places_its_initial_step_left_of_it() {
    let fixture = Fixture::new();
    let developer = fixture.added(StateKind::Agent, "Developer", None);
    let new_state = NewState {
        kind: StateKind::Agent,
        name: "Write test".to_string(),
        parent: Some(developer.clone()),
        position: Some(Position { x: 300.0, y: 150.0 }),
    };

    add_state(
        &fixture.store,
        &fixture.workspace,
        &fixture.workflow,
        &new_state,
    )
    .unwrap();

    let developer = fixture.state(&developer);
    assert_eq!(common::misplaced_initial(&developer.children), None);
    assert!(common::inside_box(&developer), "{:?}", developer.children);
    assert_eq!(
        common::overlapping(&fixture.on_disk().states),
        Vec::<(String, String)>::new()
    );
}

#[test]
fn deleting_the_child_that_grew_a_box_pulls_back_the_states_it_pushed_aside() {
    let fixture = Fixture::new();
    let developer = fixture.added(StateKind::Agent, "Developer", None);
    let validation = fixture.added(StateKind::Human, "Validation", None);
    fixture.edit(|workflow| {
        top_level_mut(workflow, &developer).position = Position { x: 80.0, y: 40.0 };
        top_level_mut(workflow, &validation).position = Position { x: 330.0, y: 40.0 };
        top_level_mut(workflow, "end").position = Position { x: 580.0, y: 40.0 };
    });
    let write_test = fixture.added(StateKind::Agent, "Write test", Some(&developer));
    assert_ne!(
        fixture.state("end").position,
        Position { x: 580.0, y: 40.0 }
    );

    fixture.delete(&write_test).unwrap();

    assert_eq!(
        fixture.state(&validation).position,
        Position { x: 330.0, y: 40.0 }
    );
    assert_eq!(
        fixture.state("end").position,
        Position { x: 580.0, y: 40.0 }
    );
}

/// The width of the graph view of the UI in a small window: the new states must show there without scrolling.
const VISIBLE_WIDTH: f64 = 800.0;

#[test]
fn add_state_without_a_position_keeps_the_new_states_within_the_visible_width_of_the_graph() {
    let fixture = Fixture::new();

    let added: Vec<String> = ["Planner", "Developer", "Reviewer", "Writer", "Tester"]
        .into_iter()
        .map(|name| fixture.added(StateKind::Agent, name, None))
        .collect();

    for id in added {
        let state = fixture.state(&id);
        assert!(
            state.position.x + 150.0 <= VISIBLE_WIDTH,
            "{} at {:?} is placed out of the visible width",
            state.name,
            state.position
        );
    }
    assert_eq!(
        common::too_close(&fixture.on_disk().states),
        Vec::<(String, String)>::new()
    );
}

// For each: the call whose items each open a branch of an agent state.

const READY_TASKS: &str = r#"tdd_progress("ready")"#;

impl Fixture {
    /// `update_state` through the tool registry, with `changes` added to the ids of the workflow and the state.
    fn update_through_registry(&self, state_id: &str, changes: serde_json::Value) -> ToolResult {
        let mut args = serde_json::json!({
            "workspace": self.workspace,
            "workflow": self.workflow,
            "state": state_id,
        });
        args.as_object_mut()
            .unwrap()
            .extend(changes.as_object().unwrap().clone());
        tools::registry::call(&self.store, "update_state", &args)
    }

    /// Checks that `update_state` with `changes` is an error that contains `error`, and that the file is unchanged.
    fn assert_foreach_refused(&self, state_id: &str, changes: serde_json::Value, error: &str) {
        let before = self.file_text();
        let result = self.update_through_registry(state_id, changes);
        let message = result.expect_err("the for each call should be refused");
        assert!(
            message.contains(error),
            "{message:?} should contain {error:?}"
        );
        assert_eq!(self.file_text(), before);
    }
}

#[test]
fn update_state_with_foreach_on_an_agent_state_keeps_the_call_in_the_workflow_file() {
    let fixture = Fixture::new();
    let developer = fixture.added(StateKind::Agent, "Developer", None);

    let updated = fixture
        .update_through_registry(&developer, serde_json::json!({"foreach": READY_TASKS}))
        .unwrap();

    assert_eq!(updated["foreach"], READY_TASKS);
    assert_eq!(
        fixture.state(&developer).foreach.as_deref(),
        Some(READY_TASKS)
    );
}

#[test]
fn update_state_with_foreach_null_removes_the_call() {
    let fixture = Fixture::new();
    let developer = fixture.added(StateKind::Agent, "Developer", None);
    fixture
        .update_through_registry(&developer, serde_json::json!({"foreach": READY_TASKS}))
        .unwrap();
    assert_eq!(
        fixture.state(&developer).foreach.as_deref(),
        Some(READY_TASKS)
    );

    fixture
        .update_through_registry(&developer, serde_json::json!({"foreach": null}))
        .unwrap();

    assert_eq!(fixture.state(&developer).foreach, None);
}

#[test]
fn update_state_without_foreach_keeps_the_call() {
    let fixture = Fixture::new();
    let developer = fixture.added(StateKind::Agent, "Developer", None);
    fixture
        .update_through_registry(&developer, serde_json::json!({"foreach": READY_TASKS}))
        .unwrap();

    fixture
        .update_through_registry(
            &developer,
            serde_json::json!({"prompt": "Develop the task."}),
        )
        .unwrap();

    assert_eq!(
        fixture.state(&developer).foreach.as_deref(),
        Some(READY_TASKS)
    );
}

#[test]
fn update_state_with_foreach_on_an_empty_box_a_human_or_final_state_is_refused_and_nothing_saved() {
    let fixture = Fixture::new();
    let tool = fixture.added(StateKind::Box, "Run tests", None);
    let human = fixture.added(StateKind::Human, "Validation", None);

    for state_id in [tool.as_str(), human.as_str(), "end"] {
        fixture.assert_foreach_refused(
            state_id,
            serde_json::json!({"foreach": READY_TASKS}),
            "agent state",
        );
    }
}

#[test]
fn update_state_of_an_agent_to_an_empty_box_with_its_foreach_kept_is_refused_and_nothing_saved() {
    let fixture = Fixture::new();
    let developer = fixture.added(StateKind::Agent, "Developer", None);
    fixture
        .update_through_registry(&developer, serde_json::json!({"foreach": READY_TASKS}))
        .unwrap();

    fixture.assert_foreach_refused(
        &developer,
        serde_json::json!({"kind": "box"}),
        "agent state",
    );

    fixture
        .update_through_registry(
            &developer,
            serde_json::json!({"kind": "box", "foreach": null}),
        )
        .unwrap();
    let developer = fixture.state(&developer);
    assert_eq!((developer.kind, developer.foreach), (StateKind::Box, None));
}

#[test]
fn update_state_with_a_foreach_that_is_not_a_call_is_refused_with_the_form_and_nothing_saved() {
    let fixture = Fixture::new();
    let developer = fixture.added(StateKind::Agent, "Developer", None);

    for foreach in [
        "ready tasks",
        "",
        "tdd_progress",
        "tdd_progress(ready)",
        r#"tdd_progress("ready") == 0"#,
        r#"tdd_progress("ready"))"#,
        r#"tdd_progress("ready""#,
        "f(g())",
    ] {
        fixture.assert_foreach_refused(
            &developer,
            serde_json::json!({"foreach": foreach}),
            "function(arguments)",
        );
    }
}

#[test]
fn update_state_with_a_foreach_on_a_function_absent_from_the_tools_file_is_refused_naming_it() {
    let fixture = Fixture::new();
    let developer = fixture.added(StateKind::Agent, "Developer", None);

    fixture.assert_foreach_refused(
        &developer,
        serde_json::json!({"foreach": "nosuch()"}),
        "function(arguments)",
    );
    fixture.assert_foreach_refused(
        &developer,
        serde_json::json!({"foreach": "nosuch()"}),
        "\"nosuch\"",
    );
}

#[test]
fn update_state_schema_of_the_registry_describes_foreach_and_lists_the_run_tools() {
    let definitions = tools::registry::definitions();
    let update_state = definitions
        .iter()
        .find(|definition| definition.name == "update_state")
        .unwrap();
    let properties = &update_state.schema["properties"];

    let foreach = properties["foreach"]["description"].as_str().unwrap();
    assert!(foreach.contains("function(arguments)"), "{foreach}");
    assert!(foreach.contains("null"), "{foreach}");
    let tools = properties["tools"]["description"].as_str().unwrap();
    assert!(tools.contains("run_next"), "{tools}");
    assert!(tools.contains("run_branch_done"), "{tools}");
    assert!(tools.contains("run_cancel"), "{tools}");
}

#[test]
fn update_state_through_the_registry_accepts_the_tools_run_input_and_run_output() {
    let fixture = Fixture::new();
    let developer = fixture.added(StateKind::Agent, "Developer", None);
    let tools = serde_json::json!(["Read", "Bash", "run_input", "run_output"]);

    let updated = fixture
        .update_through_registry(&developer, serde_json::json!({"tools": tools}))
        .unwrap();

    assert_eq!(updated["tools"], tools);
}

// For each on a sub-workflow state or a box, and a git worktree per child run.

#[test]
fn update_state_with_foreach_on_a_subworkflow_state_keeps_the_call_in_the_workflow_file() {
    let fixture = Fixture::new();
    let tasks = fixture.added(StateKind::Subworkflow, "Tasks", None);

    let updated = fixture
        .update_through_registry(&tasks, serde_json::json!({"foreach": READY_TASKS}))
        .unwrap();

    assert_eq!(updated["foreach"], READY_TASKS);
    assert_eq!(fixture.state(&tasks).foreach.as_deref(), Some(READY_TASKS));
}

#[test]
fn update_state_with_foreach_on_a_box_of_any_kind_keeps_the_call_in_the_workflow_file() {
    let fixture = Fixture::new();
    for kind in [StateKind::Human, StateKind::Box] {
        let name = format!("Box {kind:?}");
        let tasks_box = fixture.added(kind, &name, None);
        fixture.added(StateKind::Agent, &format!("Dev {kind:?}"), Some(&tasks_box));

        let updated = fixture
            .update_through_registry(&tasks_box, serde_json::json!({"foreach": READY_TASKS}))
            .unwrap();

        assert_eq!(updated["foreach"], READY_TASKS);
        assert_eq!(
            fixture.state(&tasks_box).foreach.as_deref(),
            Some(READY_TASKS)
        );
    }
}

#[test]
fn update_state_with_worktree_on_a_state_with_foreach_saves_the_flag() {
    let fixture = Fixture::new();
    let tasks = fixture.added(StateKind::Subworkflow, "Tasks", None);

    let updated = fixture
        .update_through_registry(
            &tasks,
            serde_json::json!({"foreach": READY_TASKS, "worktree": true}),
        )
        .unwrap();

    assert_eq!(updated["worktree"], true);
    assert!(fixture.state(&tasks).worktree);
    fixture
        .update_through_registry(&tasks, serde_json::json!({"worktree": false}))
        .unwrap();
    assert!(!fixture.state(&tasks).worktree);
}

#[test]
fn update_state_with_worktree_on_a_state_without_foreach_is_refused_and_nothing_saved() {
    let fixture = Fixture::new();
    let tasks = fixture.added(StateKind::Subworkflow, "Tasks", None);

    fixture.assert_foreach_refused(&tasks, serde_json::json!({"worktree": true}), "for each");
    fixture
        .update_through_registry(
            &tasks,
            serde_json::json!({"foreach": READY_TASKS, "worktree": true}),
        )
        .unwrap();
    fixture.assert_foreach_refused(
        &tasks,
        serde_json::json!({"foreach": null, "worktree": true}),
        "for each",
    );
}

#[test]
fn update_state_removing_the_foreach_also_removes_the_worktree_flag() {
    let fixture = Fixture::new();
    let tasks = fixture.added(StateKind::Subworkflow, "Tasks", None);
    fixture
        .update_through_registry(
            &tasks,
            serde_json::json!({"foreach": READY_TASKS, "worktree": true}),
        )
        .unwrap();

    fixture
        .update_through_registry(&tasks, serde_json::json!({"foreach": null}))
        .unwrap();

    let tasks = fixture.state(&tasks);
    assert_eq!((tasks.foreach, tasks.worktree), (None, false));
}

#[test]
fn update_state_schema_of_the_registry_has_a_boolean_worktree() {
    let definitions = tools::registry::definitions();
    let update_state = definitions
        .iter()
        .find(|definition| definition.name == "update_state")
        .unwrap();

    let worktree = &update_state.schema["properties"]["worktree"];
    assert_eq!(worktree["type"], "boolean");
}

#[test]
fn update_state_on_a_box_with_children_saves_its_foreach_worktree_and_max_parallel() {
    let fixture = Fixture::new();
    let tasks = fixture.added(StateKind::Box, "Tasks", None);
    fixture.added(StateKind::Agent, "Developer", Some(&tasks));

    let updated = fixture
        .update_through_registry(
            &tasks,
            serde_json::json!({"foreach": READY_TASKS, "worktree": true, "max_parallel": 2}),
        )
        .unwrap();

    assert_eq!(
        (
            &updated["foreach"],
            &updated["worktree"],
            &updated["max_parallel"]
        ),
        (
            &serde_json::json!(READY_TASKS),
            &serde_json::json!(true),
            &serde_json::json!(2)
        )
    );
    let tasks = fixture.state(&tasks);
    assert_eq!(
        (tasks.foreach.as_deref(), tasks.worktree, tasks.max_parallel),
        (Some(READY_TASKS), true, Some(2))
    );
}

#[test]
fn add_state_with_the_kind_script_saves_a_bash_step_with_an_empty_script() {
    let fixture = Fixture::new();
    let id = fixture.added(StateKind::Script, "Build", None);
    let state = fixture.state(&id);
    assert_eq!(state.kind, StateKind::Script);
    assert_eq!(state.language, Some(ScriptLanguage::Bash));
    assert_eq!(state.script, "");
}

#[test]
fn update_state_saves_the_language_and_the_script_of_a_script_step() {
    let fixture = Fixture::new();
    let id = fixture.added(StateKind::Script, "Build", None);
    let changes = StateChanges {
        language: Some("python".to_string()),
        script: Some("print(1)".to_string()),
        ..StateChanges::default()
    };
    fixture.update(&id, changes).unwrap();
    let state = fixture.state(&id);
    assert_eq!(state.language, Some(ScriptLanguage::Python));
    assert_eq!(state.script, "print(1)");
}

#[test]
fn update_state_refuses_a_language_that_is_not_bash_powershell_or_python() {
    let fixture = Fixture::new();
    let id = fixture.added(StateKind::Script, "Build", None);
    let before = fixture.file_text();
    let changes = StateChanges {
        language: Some("ruby".to_string()),
        script: Some("puts 1".to_string()),
        ..StateChanges::default()
    };
    let error = fixture.update(&id, changes).unwrap_err();
    for language in ["bash", "powershell", "python"] {
        assert!(error.contains(language), "{error}");
    }
    assert_eq!(fixture.file_text(), before);
}

#[test]
fn update_state_refuses_a_script_on_a_state_that_is_not_a_script_step() {
    let fixture = Fixture::new();
    let id = fixture.added(StateKind::Agent, "Developer", None);
    let before = fixture.file_text();
    for changes in [
        StateChanges {
            script: Some("echo".to_string()),
            ..StateChanges::default()
        },
        StateChanges {
            language: Some("bash".to_string()),
            ..StateChanges::default()
        },
    ] {
        let error = fixture.update(&id, changes).unwrap_err();
        assert!(error.contains("Only a script step has a script"), "{error}");
        assert_eq!(fixture.file_text(), before);
    }
}
