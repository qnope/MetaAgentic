use model::{State, StateKind, Store, WorkflowRef};
use serde_json::{Value, json};
use tempfile::TempDir;
use tools::ToolResult;
use tools::dependencies::dependency_graph;
use tools::state_tools::{NewState, StateChanges, add_state, update_state};
use tools::workflow_tools::{create_workflow, delete_workflow, rename_workflow};
use tools::workspace_tools::{create_workspace, delete_workspace, rename_workspace};

const NO_WORKFLOW: &str = "This workflow does not exist.";

/// A store on a root folder kept while the fixture lives.
struct Fixture {
    _root: TempDir,
    store: Store,
}

/// A workflow by the ids of its workspace and its own.
#[derive(Debug, Clone)]
struct Flow {
    workspace: String,
    workflow: String,
}

impl Flow {
    fn reference(&self) -> WorkflowRef {
        WorkflowRef {
            workspace: self.workspace.clone(),
            workflow: self.workflow.clone(),
        }
    }
}

impl Fixture {
    fn new() -> Self {
        let root = tempfile::tempdir().unwrap();
        let store = Store::open(root.path()).unwrap();
        Self { _root: root, store }
    }

    fn workspace(&self, name: &str) -> String {
        id_of(&create_workspace(&self.store, name))
    }

    fn workflow(&self, workspace: &str, name: &str) -> Flow {
        Flow {
            workspace: workspace.to_string(),
            workflow: id_of(&create_workflow(&self.store, workspace, name)),
        }
    }

    /// Adds a state that must be accepted and returns its id.
    fn added(&self, flow: &Flow, kind: StateKind, name: &str, parent: Option<&str>) -> String {
        let new_state = NewState {
            kind,
            name: name.to_string(),
            parent: parent.map(str::to_string),
            position: None,
        };
        id_of(&add_state(
            &self.store,
            &flow.workspace,
            &flow.workflow,
            &new_state,
        ))
    }

    /// Adds a sub-workflow state "<name>" at the top level of `flow` and returns its id.
    fn subworkflow_state(&self, flow: &Flow, name: &str) -> String {
        self.added(flow, StateKind::Subworkflow, name, None)
    }

    fn refer(&self, flow: &Flow, state: &str, target: &WorkflowRef) -> ToolResult {
        let changes = StateChanges {
            subworkflow: Some(target.clone()),
            ..StateChanges::default()
        };
        update_state(
            &self.store,
            &flow.workspace,
            &flow.workflow,
            state,
            &changes,
        )
    }

    /// Makes a new sub-workflow state "<name>" of `from` reference `to`, which must be accepted.
    fn link(&self, from: &Flow, name: &str, to: &Flow) {
        let state = self.subworkflow_state(from, name);
        self.refer(from, &state, &to.reference()).unwrap();
    }

    fn file_text(&self, flow: &Flow) -> String {
        std::fs::read_to_string(self.store.workflow_file(&flow.workspace, &flow.workflow)).unwrap()
    }

    fn reference_on_disk(&self, flow: &Flow, state: &str) -> Option<WorkflowRef> {
        let workflow = self
            .store
            .load_workflow(&flow.workspace, &flow.workflow)
            .unwrap();
        find_state(&workflow.states, state)
            .unwrap()
            .subworkflow
            .clone()
    }

    fn graph(&self) -> Value {
        dependency_graph(&self.store).unwrap()
    }
}

/// The state `id`, at any depth.
fn find_state<'a>(states: &'a [State], id: &str) -> Option<&'a State> {
    states.iter().find_map(|state| {
        if state.id == id {
            Some(state)
        } else {
            find_state(&state.children, id)
        }
    })
}

fn id_of(result: &ToolResult) -> String {
    result.as_ref().unwrap()["id"].as_str().unwrap().to_string()
}

fn node<'a>(graph: &'a Value, flow: &Flow) -> &'a Value {
    graph["nodes"]
        .as_array()
        .unwrap()
        .iter()
        .find(|node| node["id"] == flow.workflow && node["workspace_id"] == flow.workspace)
        .unwrap()
}

fn edge(from: &Flow, to: &Flow, state: &str) -> Value {
    json!({
        "from": {"workspace": from.workspace, "workflow": from.workflow},
        "to": {"workspace": to.workspace, "workflow": to.workflow},
        "state": state,
    })
}

#[test]
fn a_nested_subworkflow_state_references_a_workflow_of_another_workspace() {
    let fixture = Fixture::new();
    let ticketing = fixture.workspace("Ticketing");
    let development = fixture.workspace("Development");
    let triage = fixture.workflow(&ticketing, "Triage");
    let bugfix = fixture.workflow(&development, "TDD-bugfix");
    let outer = fixture.added(&triage, StateKind::Agent, "Outer", None);
    let inner = fixture.added(&triage, StateKind::Agent, "Inner", Some(&outer));
    let fix = fixture.added(&triage, StateKind::Subworkflow, "Fix", Some(&inner));

    let updated = fixture.refer(&triage, &fix, &bugfix.reference()).unwrap();

    assert_eq!(
        updated["subworkflow"],
        json!({"workspace": development, "workflow": bugfix.workflow})
    );
    assert_eq!(
        fixture.reference_on_disk(&triage, &fix),
        Some(bugfix.reference())
    );
}

#[test]
fn a_reference_to_a_missing_workflow_is_refused() {
    let fixture = Fixture::new();
    let ticketing = fixture.workspace("Ticketing");
    let triage = fixture.workflow(&ticketing, "Triage");
    let fix = fixture.subworkflow_state(&triage, "Fix");
    let before = fixture.file_text(&triage);

    let missing = WorkflowRef {
        workspace: ticketing.clone(),
        workflow: "missing".to_string(),
    };
    assert_eq!(
        fixture.refer(&triage, &fix, &missing),
        Err(NO_WORKFLOW.to_string())
    );
    let missing_workspace = WorkflowRef {
        workspace: "nowhere".to_string(),
        workflow: triage.workflow.clone(),
    };
    assert_eq!(
        fixture.refer(&triage, &fix, &missing_workspace),
        Err(NO_WORKFLOW.to_string())
    );
    assert_eq!(fixture.file_text(&triage), before);
}

#[test]
fn a_workflow_that_references_itself_is_a_cycle() {
    let fixture = Fixture::new();
    let development = fixture.workspace("Development");
    let a = fixture.workflow(&development, "A");
    let call = fixture.subworkflow_state(&a, "Call");
    let before = fixture.file_text(&a);

    assert_eq!(
        fixture.refer(&a, &call, &a.reference()),
        Err("This reference creates a cycle: Development / A → Development / A.".to_string())
    );
    assert_eq!(fixture.file_text(&a), before);
}

#[test]
fn a_reference_that_closes_a_chain_of_workflows_is_a_cycle() {
    let fixture = Fixture::new();
    let development = fixture.workspace("Development");
    let ticketing = fixture.workspace("Ticketing");
    let a = fixture.workflow(&development, "A");
    let b = fixture.workflow(&ticketing, "B");
    let c = fixture.workflow(&development, "C");
    fixture.link(&a, "To B", &b);
    let outer = fixture.added(&b, StateKind::Agent, "Outer", None);
    let to_c = fixture.added(&b, StateKind::Subworkflow, "To C", Some(&outer));
    fixture.refer(&b, &to_c, &c.reference()).unwrap();
    let to_a = fixture.subworkflow_state(&c, "To A");
    let before = fixture.file_text(&c);

    assert_eq!(
        fixture.refer(&c, &to_a, &a.reference()),
        Err(
            "This reference creates a cycle: Development / A → Ticketing / B → Development / C → Development / A."
                .to_string()
        )
    );
    assert_eq!(fixture.file_text(&c), before);
}

#[test]
fn a_referenced_workflow_is_not_deleted() {
    let fixture = Fixture::new();
    let ticketing = fixture.workspace("Ticketing");
    let development = fixture.workspace("Development");
    let triage = fixture.workflow(&ticketing, "Triage");
    let bugfix = fixture.workflow(&development, "TDD-bugfix");
    fixture.link(&triage, "Fix", &bugfix);

    assert_eq!(
        delete_workflow(&fixture.store, &development, &bugfix.workflow),
        Err("Used by: Ticketing / Triage".to_string())
    );
    assert!(
        fixture
            .store
            .workflow_file(&development, &bugfix.workflow)
            .exists()
    );
}

#[test]
fn a_workflow_that_nothing_references_is_deleted() {
    let fixture = Fixture::new();
    let ticketing = fixture.workspace("Ticketing");
    let development = fixture.workspace("Development");
    let triage = fixture.workflow(&ticketing, "Triage");
    let bugfix = fixture.workflow(&development, "TDD-bugfix");
    fixture.link(&triage, "Fix", &bugfix);

    delete_workflow(&fixture.store, &ticketing, &triage.workflow).unwrap();

    assert!(
        !fixture
            .store
            .workflow_file(&ticketing, &triage.workflow)
            .exists()
    );
}

#[test]
fn a_workspace_used_by_another_workspace_is_not_deleted() {
    let fixture = Fixture::new();
    let ticketing = fixture.workspace("Ticketing");
    let development = fixture.workspace("Development");
    let triage = fixture.workflow(&ticketing, "Triage");
    let bugfix = fixture.workflow(&development, "TDD-bugfix");
    fixture.link(&triage, "Fix", &bugfix);

    assert_eq!(
        delete_workspace(&fixture.store, &development),
        Err("Used by: Ticketing / Triage".to_string())
    );
    assert!(
        fixture
            .store
            .workflow_file(&development, &bugfix.workflow)
            .exists()
    );
}

#[test]
fn a_workspace_used_only_by_itself_is_deleted() {
    let fixture = Fixture::new();
    let development = fixture.workspace("Development");
    let tdd = fixture.workflow(&development, "TDD");
    let bugfix = fixture.workflow(&development, "TDD-bugfix");
    fixture.link(&bugfix, "Develop", &tdd);

    delete_workspace(&fixture.store, &development).unwrap();

    assert!(!fixture.store.workspace_folder(&development).exists());
}

#[test]
fn a_renamed_target_keeps_its_references_and_shows_its_new_names() {
    let fixture = Fixture::new();
    let ticketing = fixture.workspace("Ticketing");
    let development = fixture.workspace("Development");
    let triage = fixture.workflow(&ticketing, "Triage");
    let bugfix = fixture.workflow(&development, "TDD-bugfix");
    let fix = fixture.subworkflow_state(&triage, "Fix");
    fixture.refer(&triage, &fix, &bugfix.reference()).unwrap();

    rename_workflow(&fixture.store, &development, &bugfix.workflow, "Bugfix").unwrap();
    rename_workspace(&fixture.store, &development, "Engineering").unwrap();

    let graph = fixture.graph();
    assert_eq!(graph["edges"], json!([edge(&triage, &bugfix, "Fix")]));
    assert_eq!(
        fixture.reference_on_disk(&triage, &fix),
        Some(bugfix.reference())
    );
    let shown = node(&graph, &bugfix);
    assert_eq!(shown["name"], "Bugfix");
    assert_eq!(shown["workspace_name"], "Engineering");
    assert_eq!(
        delete_workflow(&fixture.store, &development, &bugfix.workflow),
        Err("Used by: Ticketing / Triage".to_string())
    );
}

#[test]
fn the_dependency_graph_has_every_workflow_and_every_reference_at_any_depth() {
    let fixture = Fixture::new();
    let ticketing = fixture.workspace("Ticketing");
    let development = fixture.workspace("Development");
    let triage = fixture.workflow(&ticketing, "Triage");
    let bugfix = fixture.workflow(&development, "TDD-bugfix");
    let tdd = fixture.workflow(&development, "TDD");
    fixture.link(&triage, "Fix", &bugfix);
    let outer = fixture.added(&bugfix, StateKind::Agent, "Outer", None);
    let middle = fixture.added(&bugfix, StateKind::Agent, "Middle", Some(&outer));
    let inner = fixture.added(&bugfix, StateKind::Human, "Inner", Some(&middle));
    let develop = fixture.added(&bugfix, StateKind::Subworkflow, "Develop", Some(&inner));
    fixture.refer(&bugfix, &develop, &tdd.reference()).unwrap();

    let graph = fixture.graph();

    let mut nodes = graph["nodes"].as_array().unwrap().clone();
    nodes.sort_by_key(|node| node["name"].as_str().unwrap().to_string());
    assert_eq!(
        nodes,
        vec![
            json!({"id": tdd.workflow, "name": "TDD", "workspace_id": development, "workspace_name": "Development"}),
            json!({"id": bugfix.workflow, "name": "TDD-bugfix", "workspace_id": development, "workspace_name": "Development"}),
            json!({"id": triage.workflow, "name": "Triage", "workspace_id": ticketing, "workspace_name": "Ticketing"}),
        ]
    );
    let edges = graph["edges"].as_array().unwrap();
    assert_eq!(edges.len(), 2);
    assert!(edges.contains(&edge(&triage, &bugfix, "Fix")));
    assert!(edges.contains(&edge(&bugfix, &tdd, "Develop")));
}
