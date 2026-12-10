//! The Python tools of a workflow: those of its own tools file plus those of every workflow that runs it as a
//! sub-workflow, at any depth.

use model::{StateKind, Store};
use serde_json::{Value, json};
use tempfile::TempDir;
use tools::ToolResult;
use tools::python_tools::{list_python_tools, write_python_tools};
use tools::registry::call;
use tools::state_tools::{NewState, add_state};
use tools::transition_tools::add_transition;
use tools::workflow_tools::create_workflow;
use tools::workspace_tools::create_workspace;

const PARENT_TOOLS: &str = "def tasks(command):\n    return []\n";
const READY: &str = r#"tasks("ready")"#;
const NOT_DONE: &str = r#"tasks("count --not-done") > 0"#;

/// The workflow `parent` (tools file with `tasks`) whose sub-workflow state runs `child`, whose sub-workflow
/// state runs `grandchild` of another workspace, and the workflow `alone` run by no one; only `parent` has a
/// tools file.
struct Fixture {
    _root: TempDir,
    store: Store,
    development: String,
    other: String,
    parent: String,
    child: String,
    grandchild: String,
    alone: String,
}

impl Fixture {
    fn new() -> Self {
        let root = tempfile::tempdir().unwrap();
        let store = Store::open(root.path()).unwrap();
        let development = id_of(create_workspace(&store, "Development"));
        let other = id_of(create_workspace(&store, "Other"));
        let parent = id_of(create_workflow(&store, &development, "Parent"));
        let child = id_of(create_workflow(&store, &development, "Child"));
        let grandchild = id_of(create_workflow(&store, &other, "Grandchild"));
        let alone = id_of(create_workflow(&store, &development, "Alone"));
        write_python_tools(&store, &development, &parent, PARENT_TOOLS).unwrap();
        let fixture = Self {
            _root: root,
            store,
            development,
            other,
            parent,
            child,
            grandchild,
            alone,
        };
        let development = fixture.development.clone();
        let other = fixture.other.clone();
        fixture.run_as_subworkflow(&development, &fixture.parent, &development, &fixture.child);
        fixture.run_as_subworkflow(&development, &fixture.child, &other, &fixture.grandchild);
        fixture
    }

    /// Adds to `workflow` a sub-workflow state that runs `target`.
    fn run_as_subworkflow(&self, workspace: &str, workflow: &str, target_ws: &str, target: &str) {
        let state = self.added(workspace, workflow, StateKind::Subworkflow, "Run");
        self.update(
            workspace,
            workflow,
            &state,
            json!({"subworkflow": {"workspace": target_ws, "workflow": target}}),
        )
        .unwrap();
    }

    fn added(&self, workspace: &str, workflow: &str, kind: StateKind, name: &str) -> String {
        let new_state = NewState {
            kind,
            name: name.to_string(),
            parent: None,
            position: None,
        };
        id_of(add_state(&self.store, workspace, workflow, &new_state))
    }

    fn update(&self, workspace: &str, workflow: &str, state: &str, changes: Value) -> ToolResult {
        let mut args = json!({"workspace": workspace, "workflow": workflow, "state": state});
        args.as_object_mut()
            .unwrap()
            .extend(changes.as_object().unwrap().clone());
        call(&self.store, "update_state", &args)
    }

    /// Checks that an agent state of `workflow` may declare `tasks`, call it in a "for each" and in a condition.
    fn assert_tasks_accepted(&self, workspace: &str, workflow: &str) {
        let dev = self.added(workspace, workflow, StateKind::Agent, "Dev");

        let declared = self
            .update(
                workspace,
                workflow,
                &dev,
                json!({"tools": ["tasks", "Read"]}),
            )
            .unwrap();
        let foreach = self
            .update(workspace, workflow, &dev, json!({"foreach": READY}))
            .unwrap();
        let condition = add_transition(
            &self.store,
            workspace,
            workflow,
            &dev,
            "done",
            "end",
            NOT_DONE,
        )
        .unwrap();

        assert_eq!(declared["tools"], json!(["tasks", "Read"]));
        assert_eq!(foreach["foreach"], READY);
        assert_eq!(condition["transitions"][0]["cond"], NOT_DONE);
        let saved = self.store.load_workflow(workspace, workflow).unwrap();
        let saved = saved.states.iter().find(|state| state.id == dev).unwrap();
        assert_eq!(saved.tools, ["tasks", "Read"]);
        assert_eq!(saved.foreach.as_deref(), Some(READY));
        assert_eq!(saved.transitions[0].cond, NOT_DONE);
    }

    fn file_text(&self, workspace: &str, workflow: &str) -> String {
        std::fs::read_to_string(self.store.workflow_file(workspace, workflow)).unwrap()
    }
}

fn id_of(result: ToolResult) -> String {
    result.unwrap()["id"].as_str().unwrap().to_string()
}

#[test]
fn a_child_run_by_a_parent_with_tasks_may_declare_and_call_tasks() {
    let fixture = Fixture::new();

    fixture.assert_tasks_accepted(&fixture.development, &fixture.child);
}

#[test]
fn a_grandchild_inherits_tasks_from_the_workflow_that_runs_its_parent() {
    let fixture = Fixture::new();

    fixture.assert_tasks_accepted(&fixture.other, &fixture.grandchild);
}

#[test]
fn list_python_tools_of_a_child_lists_the_tools_of_the_workflows_that_run_it() {
    let fixture = Fixture::new();

    let child = list_python_tools(&fixture.store, &fixture.development, &fixture.child).unwrap();
    let grandchild =
        list_python_tools(&fixture.store, &fixture.other, &fixture.grandchild).unwrap();

    assert_eq!(child, json!(["tasks"]));
    assert_eq!(grandchild, json!(["tasks"]));
}

#[test]
fn a_workflow_run_by_no_one_with_no_tools_file_cannot_declare_or_call_tasks() {
    let fixture = Fixture::new();
    let (workspace, workflow) = (&fixture.development, &fixture.alone);
    let dev = fixture.added(workspace, workflow, StateKind::Agent, "Dev");
    let before = fixture.file_text(workspace, workflow);

    let declared = fixture.update(workspace, workflow, &dev, json!({"tools": ["tasks"]}));
    let foreach = fixture.update(workspace, workflow, &dev, json!({"foreach": READY}));
    let condition = add_transition(
        &fixture.store,
        workspace,
        workflow,
        &dev,
        "done",
        "end",
        NOT_DONE,
    );

    let declared = declared.expect_err("an unknown tool should be refused");
    assert!(declared.contains("tasks"), "{declared}");
    assert!(foreach.is_err());
    assert!(condition.is_err());
    assert_eq!(fixture.file_text(workspace, workflow), before);
}

#[test]
fn the_parent_does_not_get_the_tools_of_the_workflows_it_runs() {
    let fixture = Fixture::new();
    write_python_tools(
        &fixture.store,
        &fixture.development,
        &fixture.child,
        "def review(task):\n    return True\n",
    )
    .unwrap();

    let parent = list_python_tools(&fixture.store, &fixture.development, &fixture.parent).unwrap();
    let grandchild =
        list_python_tools(&fixture.store, &fixture.other, &fixture.grandchild).unwrap();

    assert_eq!(parent, json!(["tasks"]));
    assert_eq!(grandchild, json!(["review", "tasks"]));
}
