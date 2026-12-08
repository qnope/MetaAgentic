use std::collections::BTreeMap;
use std::fs;

use model::Store;
use serde_json::{Value, json};
use tempfile::TempDir;
use tools::registry::{call, definitions};

/// A store on an empty root folder, kept while the `TempDir` lives.
fn empty_store() -> (TempDir, Store) {
    let root = tempfile::tempdir().unwrap();
    let store = Store::open(root.path()).unwrap();
    (root, store)
}

fn id_of(value: &Value) -> String {
    value["id"].as_str().unwrap().to_string()
}

/// The workspace "Development" and its workflow "TDD", created through the registry; returns their ids.
fn workflow(store: &Store) -> (String, String) {
    let workspace =
        id_of(&call(store, "create_workspace", &json!({"name": "Development"})).unwrap());
    let workflow = id_of(
        &call(
            store,
            "create_workflow",
            &json!({"workspace": workspace, "name": "TDD"}),
        )
        .unwrap(),
    );
    (workspace, workflow)
}

#[test]
fn definitions_give_each_tool_a_description_and_an_object_schema_with_its_required_arguments() {
    let expected: BTreeMap<&str, Vec<&str>> = BTreeMap::from([
        ("list_workspaces", vec![]),
        ("get_workflow", vec!["workspace", "workflow"]),
        ("create_workspace", vec!["name"]),
        ("rename_workspace", vec!["workspace", "name"]),
        ("delete_workspace", vec!["workspace"]),
        ("create_workflow", vec!["workspace", "name"]),
        ("rename_workflow", vec!["workspace", "workflow", "name"]),
        ("delete_workflow", vec!["workspace", "workflow"]),
        ("update_workflow_settings", vec!["workspace", "workflow"]),
        ("add_state", vec!["workspace", "workflow", "kind", "name"]),
        ("update_state", vec!["workspace", "workflow", "state"]),
        (
            "move_state",
            vec!["workspace", "workflow", "state", "parent"],
        ),
        ("delete_state", vec!["workspace", "workflow", "state"]),
        (
            "add_transition",
            vec!["workspace", "workflow", "state", "event", "target"],
        ),
        (
            "update_transition",
            vec!["workspace", "workflow", "state", "index"],
        ),
        (
            "delete_transition",
            vec!["workspace", "workflow", "state", "index"],
        ),
        ("dependency_graph", vec![]),
    ]);

    let definitions = definitions();

    let names: Vec<&str> = definitions
        .iter()
        .map(|definition| definition.name)
        .collect();
    assert_eq!(names.len(), 17);
    let mut sorted = names.clone();
    sorted.sort();
    assert_eq!(sorted, expected.keys().copied().collect::<Vec<_>>());
    for definition in &definitions {
        assert!(
            !definition.description.trim().is_empty(),
            "{}",
            definition.name
        );
        let schema = &definition.schema;
        assert_eq!(schema["type"], "object", "{}", definition.name);
        let properties = schema["properties"].as_object().unwrap();
        for property in properties.values() {
            assert!(
                !property["description"].as_str().unwrap_or("").is_empty(),
                "{}: {property}",
                definition.name
            );
        }
        let mut required: Vec<&str> = schema["required"]
            .as_array()
            .unwrap()
            .iter()
            .map(|name| name.as_str().unwrap())
            .collect();
        required.sort();
        let mut wanted = expected[definition.name].clone();
        wanted.sort();
        assert_eq!(required, wanted, "{}", definition.name);
        for name in required {
            assert!(properties.contains_key(name), "{}: {name}", definition.name);
        }
    }
}

#[test]
fn create_workspace_by_name_writes_the_workspace_and_returns_its_json() {
    let (root, store) = empty_store();

    let created = call(&store, "create_workspace", &json!({"name": "Ticketing"})).unwrap();

    assert_eq!(created["name"], "Ticketing");
    let file = root.path().join(id_of(&created)).join("workspace.json");
    let saved: Value = serde_json::from_str(&fs::read_to_string(file).unwrap()).unwrap();
    assert_eq!(saved["name"], "Ticketing");
}

#[test]
fn an_unknown_tool_is_an_error_that_names_it() {
    let (_root, store) = empty_store();

    assert_eq!(
        call(&store, "explode", &json!({})),
        Err("Unknown tool \"explode\".".to_string())
    );
}

#[test]
fn a_missing_argument_is_an_error_that_names_it() {
    let (_root, store) = empty_store();
    let (workspace, workflow) = workflow(&store);

    let error = call(
        &store,
        "add_state",
        &json!({"workspace": workspace, "workflow": workflow, "name": "X"}),
    )
    .unwrap_err();

    assert!(error.contains("add_state"), "{error}");
    assert!(error.contains("kind"), "{error}");
}

#[test]
fn an_argument_of_the_wrong_type_is_an_error() {
    let (_root, store) = empty_store();
    let (workspace, workflow) = workflow(&store);

    let error = call(
        &store,
        "add_state",
        &json!({"workspace": workspace, "workflow": workflow, "kind": "robot", "name": "X"}),
    )
    .unwrap_err();

    assert!(error.contains("robot"), "{error}");
}

#[test]
fn a_tool_error_comes_back_as_its_message() {
    let (_root, store) = empty_store();
    let (workspace, workflow) = workflow(&store);

    let result = call(
        &store,
        "add_state",
        &json!({"workspace": workspace, "workflow": workflow, "kind": "agent", "name": " "}),
    );

    assert_eq!(result, Err("The name is required.".to_string()));
}

#[test]
fn each_tool_runs_with_the_arguments_named_as_the_ui_sends_them() {
    let (_root, store) = empty_store();
    let (workspace, workflow) = workflow(&store);
    let flow = json!({"workspace": workspace, "workflow": workflow});
    let with = |extra: Value| {
        let mut args = flow.clone();
        args.as_object_mut()
            .unwrap()
            .extend(extra.as_object().unwrap().clone());
        args
    };

    let settings = call(
        &store,
        "update_workflow_settings",
        &with(json!({"default_model": "gpt-5", "max_iterations": 7, "mode": "parallel"})),
    )
    .unwrap();
    assert_eq!(settings["settings"]["max_iterations"], 7);
    assert_eq!(settings["settings"]["mode"], "parallel");

    let plan = id_of(
        &call(
            &store,
            "add_state",
            &with(json!({"kind": "agent", "name": "Plan", "position": {"x": 10.0, "y": 20.0}})),
        )
        .unwrap(),
    );
    let code = id_of(
        &call(
            &store,
            "add_state",
            &with(json!({"kind": "tool", "name": "Code"})),
        )
        .unwrap(),
    );
    let updated = call(
        &store,
        "update_state",
        &with(json!({"state": plan, "prompt": "Plan it.", "temperature": 0.5, "max_turns": 3, "tools": ["read"]})),
    )
    .unwrap();
    assert_eq!(updated["prompt"], "Plan it.");
    assert_eq!(updated["model"], "gpt-5");

    let source = call(
        &store,
        "add_transition",
        &with(json!({"state": plan, "event": "done", "target": code, "cond": "ok"})),
    )
    .unwrap();
    assert_eq!(source["transitions"][0]["target"], code.as_str());
    let source = call(
        &store,
        "update_transition",
        &with(json!({"state": plan, "index": 0, "event": "finished"})),
    )
    .unwrap();
    assert_eq!(source["transitions"][0]["event"], "finished");
    call(
        &store,
        "delete_transition",
        &with(json!({"state": plan, "index": 0})),
    )
    .unwrap();

    let top = call(
        &store,
        "move_state",
        &with(json!({"state": plan, "parent": null})),
    )
    .unwrap();
    assert_eq!(top["id"], plan.as_str());
    call(
        &store,
        "move_state",
        &with(json!({"state": code, "parent": plan})),
    )
    .unwrap();
    let boxed = call(
        &store,
        "update_state",
        &with(json!({"state": plan, "collapsed": true})),
    )
    .unwrap();
    assert_eq!(boxed["collapsed"], true);
    call(&store, "delete_state", &with(json!({"state": plan}))).unwrap();

    let other = id_of(
        &call(
            &store,
            "create_workflow",
            &json!({"workspace": workspace, "name": "Review"}),
        )
        .unwrap(),
    );
    let sub = id_of(
        &call(
            &store,
            "add_state",
            &with(json!({"kind": "subworkflow", "name": "Sub"})),
        )
        .unwrap(),
    );
    let referenced = call(
        &store,
        "update_state",
        &with(json!({"state": sub, "subworkflow": {"workspace": workspace, "workflow": other}})),
    )
    .unwrap();
    assert_eq!(referenced["subworkflow"]["workflow"], other.as_str());
    let graph = call(&store, "dependency_graph", &json!({})).unwrap();
    assert_eq!(graph["edges"].as_array().unwrap().len(), 1);

    let loaded = call(&store, "get_workflow", &flow).unwrap();
    assert_eq!(loaded["id"], workflow.as_str());
    call(
        &store,
        "rename_workflow",
        &json!({"workspace": workspace, "workflow": other, "name": "Checks"}),
    )
    .unwrap();
    call(
        &store,
        "rename_workspace",
        &json!({"workspace": workspace, "name": "Dev"}),
    )
    .unwrap();
    let workspaces = call(&store, "list_workspaces", &json!({})).unwrap();
    assert_eq!(workspaces[0]["name"], "Dev");

    call(&store, "delete_state", &with(json!({"state": sub}))).unwrap();
    call(
        &store,
        "delete_workflow",
        &json!({"workspace": workspace, "workflow": other}),
    )
    .unwrap();
    call(&store, "delete_workspace", &json!({"workspace": workspace})).unwrap();
    assert_eq!(
        call(&store, "list_workspaces", &json!({})).unwrap(),
        json!([])
    );
}
