//! State ids that follow the names: a rename changes the id of the state and every reference to it, and a
//! workflow opened with stale ids is fixed and saved.

use model::{Input, State, StateKind, Store, Workflow, WorkflowOutput};
use tempfile::TempDir;
use tools::ToolResult;
use tools::state_tools::{NewState, StateChanges, add_state, update_state};
use tools::transition_tools::add_transition;
use tools::workflow_tools::{WorkflowChanges, create_workflow, get_workflow, update_workflow};
use tools::workspace_tools::create_workspace;

/// A new workflow "TDD" in the workspace "Development", on a root folder kept while the fixture lives.
struct Fixture {
    _root: TempDir,
    store: Store,
    workspace: String,
    workflow: String,
}

fn id_of(result: &ToolResult) -> String {
    result.as_ref().unwrap()["id"].as_str().unwrap().to_string()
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

    fn update(&self, state_id: &str, changes: StateChanges) {
        update_state(
            &self.store,
            &self.workspace,
            &self.workflow,
            state_id,
            &changes,
        )
        .unwrap();
    }

    fn rename(&self, state_id: &str, name: &str) {
        self.update(
            state_id,
            StateChanges {
                name: Some(name.to_string()),
                ..Default::default()
            },
        );
    }

    fn transition(&self, source: &str, event: &str, target: &str) {
        add_transition(
            &self.store,
            &self.workspace,
            &self.workflow,
            source,
            event,
            target,
            "",
        )
        .unwrap();
    }

    /// Gives `state` the output `plan`.
    fn with_plan_output(&self, state: &str) {
        let outputs = serde_json::from_value(
            serde_json::json!([{"name": "plan", "kind": "value", "type": "text"}]),
        )
        .unwrap();
        self.update(
            state,
            StateChanges {
                outputs: Some(outputs),
                ..Default::default()
            },
        );
    }

    fn on_disk(&self) -> Workflow {
        self.store
            .load_workflow(&self.workspace, &self.workflow)
            .unwrap()
    }

    fn file_text(&self) -> String {
        std::fs::read_to_string(self.store.workflow_file(&self.workspace, &self.workflow)).unwrap()
    }

    /// Writes `workflow` to its file as it is, with no tool.
    fn write(&self, workflow: &Workflow) {
        self.store.save_workflow(&self.workspace, workflow).unwrap();
    }
}

/// The state named `name`, at any depth.
fn named<'a>(states: &'a [State], name: &str) -> &'a State {
    fn search<'a>(states: &'a [State], name: &str) -> Option<&'a State> {
        states.iter().find_map(|state| {
            if state.name == name {
                Some(state)
            } else {
                search(&state.children, name)
            }
        })
    }
    search(states, name).unwrap_or_else(|| panic!("no state named {name}"))
}

fn ids(states: &[State]) -> Vec<String> {
    states
        .iter()
        .flat_map(|state| std::iter::once(state.id.clone()).chain(ids(&state.children)))
        .collect()
}

#[test]
fn renaming_new_agent_to_planner_gives_the_id_planner_and_the_transitions_follow() {
    let fixture = Fixture::new();
    let new_agent = fixture.added(StateKind::Agent, "New agent", None);
    let writer = fixture.added(StateKind::Agent, "Writer", None);
    fixture.transition(&writer, "plan.needed", &new_agent);

    fixture.rename(&new_agent, "Planner");

    let workflow = fixture.on_disk();
    assert_eq!(named(&workflow.states, "Planner").id, "planner");
    assert_eq!(
        named(&workflow.states, "Writer").transitions[0].target,
        "planner"
    );
    assert!(!ids(&workflow.states).contains(&"new-agent".to_string()));
}

#[test]
fn renaming_a_state_updates_the_inputs_of_other_states_and_the_workflow_outputs() {
    let fixture = Fixture::new();
    let new_agent = fixture.added(StateKind::Agent, "New agent", None);
    let writer = fixture.added(StateKind::Agent, "Writer", None);
    fixture.with_plan_output(&new_agent);
    fixture.update(
        &writer,
        StateChanges {
            inputs: Some(vec![Input {
                name: "plan".to_string(),
                from: "new-agent.plan".to_string(),
                cond: String::new(),
            }]),
            ..Default::default()
        },
    );
    let changes = WorkflowChanges {
        outputs: Some(vec![WorkflowOutput {
            name: "plan".to_string(),
            from: "new-agent.plan".to_string(),
        }]),
    };
    update_workflow(
        &fixture.store,
        &fixture.workspace,
        &fixture.workflow,
        &changes,
    )
    .unwrap();

    fixture.rename(&new_agent, "Planner");

    let workflow = fixture.on_disk();
    assert_eq!(
        named(&workflow.states, "Writer").inputs[0].from,
        "planner.plan"
    );
    assert_eq!(workflow.outputs[0].from, "planner.plan");
}

#[test]
fn renaming_a_state_updates_its_mentions_in_the_prompts_but_not_the_mentions_of_other_ids() {
    let fixture = Fixture::new();
    let new_agent = fixture.added(StateKind::Agent, "New agent", None);
    let other = fixture.added(StateKind::Agent, "New agent 2", None);
    let writer = fixture.added(StateKind::Agent, "Writer", None);
    assert_eq!(other, "new-agent-2");
    fixture.update(
        &writer,
        StateChanges {
            prompt: Some("see {{new-agent}} then {{new-agent-2}}".to_string()),
            ..Default::default()
        },
    );

    fixture.rename(&new_agent, "Planner");

    let workflow = fixture.on_disk();
    assert_eq!(
        named(&workflow.states, "Writer").prompt,
        "see {{planner}} then {{new-agent-2}}"
    );
    assert_eq!(named(&workflow.states, "New agent 2").id, "new-agent-2");
}

#[test]
fn renaming_to_a_name_whose_id_is_taken_gives_the_first_free_suffix() {
    let fixture = Fixture::new();
    fixture.added(StateKind::Agent, "Planner", None);
    let new_agent = fixture.added(StateKind::Agent, "New agent", None);
    let writer = fixture.added(StateKind::Agent, "Writer", None);

    fixture.rename(&new_agent, "Planner!");
    fixture.rename(&writer, "Planner?");

    let workflow = fixture.on_disk();
    assert_eq!(named(&workflow.states, "Planner").id, "planner");
    assert_eq!(named(&workflow.states, "Planner!").id, "planner-2");
    assert_eq!(named(&workflow.states, "Planner?").id, "planner-3");
}

#[test]
fn renaming_a_state_inside_a_box_changes_its_id_and_the_transitions_of_its_level() {
    let fixture = Fixture::new();
    let outer = fixture.added(StateKind::Agent, "Outer", None);
    let new_agent = fixture.added(StateKind::Agent, "New agent", Some(&outer));
    let reviewer = fixture.added(StateKind::Agent, "Reviewer", Some(&outer));
    fixture.transition(&reviewer, "plan.needed", &new_agent);
    let initial_target_before = named(&fixture.on_disk().states, "Outer").children[0].transitions
        [0]
    .target
    .clone();
    assert_eq!(initial_target_before, "new-agent");

    fixture.rename(&new_agent, "Planner");

    let workflow = fixture.on_disk();
    let outer = named(&workflow.states, "Outer");
    assert_eq!(named(&outer.children, "Planner").id, "planner");
    assert_eq!(
        named(&outer.children, "Reviewer").transitions[0].target,
        "planner"
    );
    let initial = outer
        .children
        .iter()
        .find(|state| state.kind == StateKind::Initial)
        .unwrap();
    assert_eq!(initial.transitions[0].target, "planner");
}

#[test]
fn get_workflow_on_a_file_with_stale_ids_fixes_the_ids_and_references_and_saves_the_file() {
    let fixture = Fixture::new();
    let new_agent = fixture.added(StateKind::Agent, "New agent", None);
    let writer = fixture.added(StateKind::Agent, "Writer", None);
    fixture.with_plan_output(&new_agent);
    fixture.transition(&writer, "review", &new_agent);
    fixture.update(
        &writer,
        StateChanges {
            prompt: Some("ask {{new-agent}}".to_string()),
            inputs: Some(vec![Input {
                name: "plan".to_string(),
                from: "new-agent.plan".to_string(),
                cond: String::new(),
            }]),
            ..Default::default()
        },
    );
    // The state is named "Reviewer" while its id stays `new-agent`, as an older version saved it.
    let mut workflow = fixture.on_disk();
    workflow
        .states
        .iter_mut()
        .find(|state| state.id == new_agent)
        .unwrap()
        .name = "Reviewer".to_string();
    fixture.write(&workflow);

    let result = get_workflow(&fixture.store, &fixture.workspace, &fixture.workflow).unwrap();
    let opened: Workflow = serde_json::from_value(result).unwrap();

    for workflow in [opened, fixture.on_disk()] {
        assert_eq!(named(&workflow.states, "Reviewer").id, "reviewer");
        let writer = named(&workflow.states, "Writer");
        assert_eq!(writer.transitions[0].target, "reviewer");
        assert_eq!(writer.inputs[0].from, "reviewer.plan");
        assert_eq!(writer.prompt, "ask {{reviewer}}");
    }
}

#[test]
fn get_workflow_on_a_file_already_right_does_not_change_it() {
    let fixture = Fixture::new();
    let outer = fixture.added(StateKind::Agent, "Outer", None);
    fixture.added(StateKind::Agent, "Planner", Some(&outer));
    let before = fixture.file_text();

    get_workflow(&fixture.store, &fixture.workspace, &fixture.workflow).unwrap();

    assert_eq!(fixture.file_text(), before);
}

#[test]
fn a_state_whose_name_already_gives_its_suffixed_id_keeps_it_on_a_save() {
    let fixture = Fixture::new();
    let outer = fixture.added(StateKind::Agent, "Outer", None);
    fixture.added(StateKind::Agent, "Planner", Some(&outer));
    let before = ids(&fixture.on_disk().states);
    // The Initial step and the Final step "End" of the box have the ids `initial-2` and `end-2`.
    assert!(before.contains(&"end-2".to_string()));

    fixture.rename(&outer, "Outer box");

    let after = ids(&fixture.on_disk().states);
    let expected: Vec<String> = before
        .iter()
        .map(|id| {
            if id == "outer" {
                "outer-box".to_string()
            } else {
                id.clone()
            }
        })
        .collect();
    assert_eq!(after, expected);
}
