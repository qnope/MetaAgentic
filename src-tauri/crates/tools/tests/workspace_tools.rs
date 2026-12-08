use std::fs;
use std::path::Path;

use model::{Mode, StateKind, Store, Transition, Workflow};
use serde_json::{Value, json};
use tempfile::TempDir;
use tools::workflow_tools::{
    SettingsChanges, create_workflow, delete_workflow, get_workflow, rename_workflow,
    update_workflow_settings,
};
use tools::workspace_tools::{
    create_workspace, delete_workspace, list_workspaces, rename_workspace,
};

/// A store on an empty root folder, kept while the `TempDir` lives.
fn empty_store() -> (TempDir, Store) {
    let root = tempfile::tempdir().unwrap();
    let store = Store::open(root.path()).unwrap();
    (root, store)
}

fn read_json(path: &Path) -> Value {
    serde_json::from_str(&fs::read_to_string(path).unwrap()).unwrap()
}

fn id_of(value: &Value) -> String {
    value["id"].as_str().unwrap().to_string()
}

/// Creates the workspace `name` and returns its id.
fn workspace(store: &Store, name: &str) -> String {
    id_of(&create_workspace(store, name).unwrap())
}

/// Creates the workflow `name` in the workspace `workspace_id` and returns its id.
fn workflow(store: &Store, workspace_id: &str, name: &str) -> String {
    id_of(&create_workflow(store, workspace_id, name).unwrap())
}

#[test]
fn create_workspace_writes_its_file_and_list_workspaces_lists_it() {
    let (_root, store) = empty_store();

    let id = workspace(&store, "Development");

    let file = read_json(&store.workspace_file(&id));
    assert_eq!(file["name"], "Development");
    assert_eq!(file["id"], id.as_str());
    let listed = list_workspaces(&store).unwrap();
    let workspaces = listed.as_array().unwrap();
    assert_eq!(workspaces.len(), 1);
    assert_eq!(workspaces[0]["id"], id.as_str());
    assert_eq!(workspaces[0]["name"], "Development");
    assert_eq!(workspaces[0]["workflows"], json!([]));
}

#[test]
fn list_workspaces_lists_the_workflows_of_each_workspace() {
    let (_root, store) = empty_store();
    let development = workspace(&store, "Development");
    workflow(&store, &development, "TDD-development");
    workflow(&store, &development, "TDD-bugfix");

    let listed = list_workspaces(&store).unwrap();

    let mut names: Vec<&str> = listed[0]["workflows"]
        .as_array()
        .unwrap()
        .iter()
        .map(|wf| wf["name"].as_str().unwrap())
        .collect();
    names.sort();
    assert_eq!(names, ["TDD-bugfix", "TDD-development"]);
}

#[test]
fn create_workspace_with_an_empty_name_is_refused() {
    let (_root, store) = empty_store();

    assert_eq!(
        create_workspace(&store, ""),
        Err("The name is required.".to_string())
    );
    assert_eq!(
        create_workspace(&store, "   "),
        Err("The name is required.".to_string())
    );
    assert_eq!(list_workspaces(&store).unwrap(), json!([]));
}

#[test]
fn create_workspace_with_a_name_already_used_in_another_case_is_refused() {
    let (_root, store) = empty_store();
    workspace(&store, "Development");

    let result = create_workspace(&store, "development");

    assert_eq!(
        result,
        Err(r#"A workspace named "development" already exists."#.to_string())
    );
    assert_eq!(
        list_workspaces(&store).unwrap().as_array().unwrap().len(),
        1
    );
}

#[test]
fn create_workflow_writes_an_initial_step_linked_to_a_final_step_end() {
    let (_root, store) = empty_store();
    let development = workspace(&store, "Development");

    let id = workflow(&store, &development, "TDD-bugfix");

    let on_disk: Workflow =
        serde_json::from_value(read_json(&store.workflow_file(&development, &id))).unwrap();
    assert_eq!(on_disk.name, "TDD-bugfix");
    assert_eq!(on_disk.states.len(), 2);
    let initial = on_disk
        .states
        .iter()
        .find(|state| state.kind == StateKind::Initial)
        .unwrap();
    let end = on_disk
        .states
        .iter()
        .find(|state| state.kind == StateKind::Final)
        .unwrap();
    assert_eq!(end.name, "End");
    assert_eq!(
        initial.transitions,
        [Transition {
            event: String::new(),
            target: end.id.clone(),
            cond: String::new()
        }]
    );
    assert!(end.transitions.is_empty());
    assert_ne!(initial.id, end.id);
}

#[test]
fn create_workflow_with_an_empty_name_is_refused() {
    let (_root, store) = empty_store();
    let development = workspace(&store, "Development");

    assert_eq!(
        create_workflow(&store, &development, ""),
        Err("The name is required.".to_string())
    );
}

#[test]
fn create_workflow_with_a_name_already_used_in_the_workspace_is_refused() {
    let (_root, store) = empty_store();
    let development = workspace(&store, "Development");
    workflow(&store, &development, "TDD-bugfix");

    let result = create_workflow(&store, &development, "tdd-bugfix");

    assert_eq!(
        result,
        Err(r#"A workflow named "tdd-bugfix" already exists in this workspace."#.to_string())
    );
    assert_eq!(
        list_workspaces(&store).unwrap()[0]["workflows"]
            .as_array()
            .unwrap()
            .len(),
        1
    );
}

#[test]
fn create_workflow_accepts_a_name_used_in_another_workspace() {
    let (_root, store) = empty_store();
    let development = workspace(&store, "Development");
    let ticketing = workspace(&store, "Ticketing");
    workflow(&store, &development, "TDD-bugfix");

    let id = workflow(&store, &ticketing, "TDD-bugfix");

    assert_eq!(
        read_json(&store.workflow_file(&ticketing, &id))["name"],
        "TDD-bugfix"
    );
}

#[test]
fn create_workflow_named_workspace_keeps_the_file_of_the_workspace() {
    let (_root, store) = empty_store();
    let development = workspace(&store, "Development");

    let id = workflow(&store, &development, "Workspace");

    assert_eq!(
        read_json(&store.workspace_file(&development))["name"],
        "Development"
    );
    assert_eq!(
        read_json(&store.workflow_file(&development, &id))["name"],
        "Workspace"
    );
}

#[test]
fn create_workflow_in_a_missing_workspace_is_refused() {
    let (_root, store) = empty_store();

    assert_eq!(
        create_workflow(&store, "nowhere", "TDD"),
        Err("This workspace does not exist.".to_string())
    );
}

#[test]
fn rename_workflow_rewrites_its_name_and_keeps_its_file() {
    let (_root, store) = empty_store();
    let development = workspace(&store, "Development");
    let id = workflow(&store, &development, "TDD-bugfix");

    let renamed = rename_workflow(&store, &development, &id, "Bugfix").unwrap();

    assert_eq!(renamed["name"], "Bugfix");
    assert_eq!(renamed["id"], id.as_str());
    let file = store.workflow_file(&development, &id);
    assert_eq!(read_json(&file)["name"], "Bugfix");
    assert_eq!(
        fs::read_dir(store.workspace_folder(&development))
            .unwrap()
            .count(),
        2
    );
}

#[test]
fn rename_workflow_to_an_empty_or_used_name_is_refused() {
    let (_root, store) = empty_store();
    let development = workspace(&store, "Development");
    workflow(&store, &development, "TDD-development");
    let id = workflow(&store, &development, "TDD-bugfix");

    assert_eq!(
        rename_workflow(&store, &development, &id, ""),
        Err("The name is required.".to_string())
    );
    assert_eq!(
        rename_workflow(&store, &development, &id, "tdd-DEVELOPMENT"),
        Err(r#"A workflow named "tdd-DEVELOPMENT" already exists in this workspace."#.to_string())
    );
    assert_eq!(
        read_json(&store.workflow_file(&development, &id))["name"],
        "TDD-bugfix"
    );
    assert_eq!(
        rename_workflow(&store, &development, &id, "tdd-BUGFIX").unwrap()["name"],
        "tdd-BUGFIX"
    );
}

#[test]
fn rename_workspace_rewrites_its_name_and_keeps_its_folder() {
    let (_root, store) = empty_store();
    let id = workspace(&store, "Development");
    let tdd = workflow(&store, &id, "TDD");

    let renamed = rename_workspace(&store, &id, "Engineering").unwrap();

    assert_eq!(renamed["name"], "Engineering");
    assert_eq!(read_json(&store.workspace_file(&id))["name"], "Engineering");
    assert!(store.workflow_file(&id, &tdd).is_file());
    assert_eq!(list_workspaces(&store).unwrap()[0]["name"], "Engineering");
}

#[test]
fn rename_workspace_to_an_empty_or_used_name_is_refused() {
    let (_root, store) = empty_store();
    workspace(&store, "Ticketing");
    let id = workspace(&store, "Development");

    assert_eq!(
        rename_workspace(&store, &id, " "),
        Err("The name is required.".to_string())
    );
    assert_eq!(
        rename_workspace(&store, &id, "TICKETING"),
        Err(r#"A workspace named "TICKETING" already exists."#.to_string())
    );
    assert_eq!(read_json(&store.workspace_file(&id))["name"], "Development");
}

#[test]
fn update_workflow_settings_saves_the_new_values() {
    let (_root, store) = empty_store();
    let development = workspace(&store, "Development");
    let id = workflow(&store, &development, "Bugfix");
    let changes = SettingsChanges {
        default_model: Some("gpt-5".into()),
        max_iterations: Some(12),
        mode: Some(Mode::Parallel),
        default_effort: None,
    };

    update_workflow_settings(&store, &development, &id, &changes).unwrap();

    let expected = json!({"default_model": "gpt-5", "max_iterations": 12, "mode": "parallel", "default_effort": null});
    assert_eq!(
        get_workflow(&store, &development, &id).unwrap()["settings"],
        expected
    );
    assert_eq!(
        read_json(&store.workflow_file(&development, &id))["settings"],
        expected
    );
}

#[test]
fn update_workflow_settings_keeps_the_values_not_given() {
    let (_root, store) = empty_store();
    let development = workspace(&store, "Development");
    let id = workflow(&store, &development, "Bugfix");
    let before = get_workflow(&store, &development, &id).unwrap()["settings"].clone();
    let changes = SettingsChanges {
        default_model: Some("gpt-5".into()),
        max_iterations: None,
        mode: None,
        default_effort: None,
    };

    update_workflow_settings(&store, &development, &id, &changes).unwrap();

    let after = read_json(&store.workflow_file(&development, &id))["settings"].clone();
    assert_eq!(after["default_model"], "gpt-5");
    assert_eq!(after["max_iterations"], before["max_iterations"]);
    assert_eq!(after["mode"], before["mode"]);
}

#[test]
fn get_workflow_of_a_missing_workflow_is_an_error() {
    let (_root, store) = empty_store();
    let development = workspace(&store, "Development");

    assert_eq!(
        get_workflow(&store, &development, "missing"),
        Err("This workflow does not exist.".to_string())
    );
}

#[test]
fn delete_workflow_removes_its_file() {
    let (_root, store) = empty_store();
    let development = workspace(&store, "Development");
    let id = workflow(&store, &development, "Bugfix");
    let kept = workflow(&store, &development, "TDD");

    delete_workflow(&store, &development, &id).unwrap();

    assert!(!store.workflow_file(&development, &id).exists());
    assert!(store.workflow_file(&development, &kept).is_file());
    assert_eq!(
        delete_workflow(&store, &development, &id),
        Err("This workflow does not exist.".to_string())
    );
}

#[test]
fn delete_workspace_removes_its_folder() {
    let (_root, store) = empty_store();
    let development = workspace(&store, "Development");
    workflow(&store, &development, "Bugfix");
    let ticketing = workspace(&store, "Ticketing");

    delete_workspace(&store, &development).unwrap();

    assert!(!store.workspace_folder(&development).exists());
    assert!(store.workspace_folder(&ticketing).is_dir());
    assert_eq!(
        delete_workspace(&store, &development),
        Err("This workspace does not exist.".to_string())
    );
}

/// A1 of the task, from an empty root to the renamed workflow with its settings.
#[test]
fn development_workspace_with_two_workflows_renamed_and_set() {
    let (_root, store) = empty_store();
    let development = workspace(&store, "Development");
    let tdd = workflow(&store, &development, "TDD-development");
    let bugfix = workflow(&store, &development, "TDD-bugfix");

    rename_workflow(&store, &development, &bugfix, "Bugfix").unwrap();
    let changes = SettingsChanges {
        default_model: Some("gpt-5".into()),
        max_iterations: None,
        mode: None,
        default_effort: None,
    };
    update_workflow_settings(&store, &development, &bugfix, &changes).unwrap();

    assert_eq!(
        read_json(&store.workspace_file(&development))["name"],
        "Development"
    );
    assert_eq!(
        read_json(&store.workflow_file(&development, &tdd))["name"],
        "TDD-development"
    );
    let bugfix_file = read_json(&store.workflow_file(&development, &bugfix));
    assert_eq!(bugfix_file["name"], "Bugfix");
    assert_eq!(bugfix_file["settings"]["default_model"], "gpt-5");
    for id in [&tdd, &bugfix] {
        let states = read_json(&store.workflow_file(&development, id))["states"].clone();
        let end = states
            .as_array()
            .unwrap()
            .iter()
            .find(|state| state["kind"] == "final")
            .unwrap();
        let initial = states
            .as_array()
            .unwrap()
            .iter()
            .find(|state| state["kind"] == "initial")
            .unwrap();
        assert_eq!(end["name"], "End");
        assert_eq!(initial["transitions"][0]["target"], end["id"]);
    }
    assert_eq!(
        create_workspace(&store, "development"),
        Err(r#"A workspace named "development" already exists."#.to_string())
    );
}
