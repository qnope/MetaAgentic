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
        ("update_workflow", vec!["workspace", "workflow"]),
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
        ("set_positions", vec!["workspace", "workflow", "positions"]),
        ("read_python_tools", vec!["workspace", "workflow"]),
        ("write_python_tools", vec!["workspace", "workflow", "text"]),
        ("list_python_tools", vec!["workspace", "workflow"]),
    ]);

    let definitions = definitions();

    let names: Vec<&str> = definitions
        .iter()
        .map(|definition| definition.name)
        .collect();
    assert_eq!(names.len(), 22);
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
            &with(json!({"kind": "box", "name": "Code"})),
        )
        .unwrap(),
    );
    let updated = call(
        &store,
        "update_state",
        &with(json!({"state": plan, "prompt": "Plan it.", "max_turns": 3, "tools": ["Read"]})),
    )
    .unwrap();
    assert_eq!(updated["prompt"], "Plan it.");
    assert_eq!(updated["model"], "gpt-5");

    call(
        &store,
        "write_python_tools",
        &with(json!({"text": "def ok():\n    return True\n"})),
    )
    .unwrap();
    let source = call(
        &store,
        "add_transition",
        &with(json!({"state": plan, "event": "done", "target": code, "cond": "ok() == True"})),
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

fn schema_of(name: &str) -> Value {
    definitions()
        .into_iter()
        .find(|definition| definition.name == name)
        .unwrap()
        .schema
}

#[test]
fn update_state_and_update_workflow_settings_take_an_effort_among_the_5_values_or_null() {
    let allowed = json!(["minimal", "low", "medium", "high", "max", null]);
    for (tool, property) in [
        ("update_state", "effort"),
        ("update_workflow_settings", "default_effort"),
    ] {
        let effort = &schema_of(tool)["properties"][property];
        assert_eq!(effort["type"], json!(["string", "null"]), "{tool}");
        assert_eq!(effort["enum"], allowed, "{tool}");
    }
}

#[test]
fn update_state_and_update_workflow_settings_save_the_effort_through_the_registry() {
    let (_root, store) = empty_store();
    let (workspace, workflow) = workflow(&store);
    let flow = json!({"workspace": workspace, "workflow": workflow});
    let plan = id_of(
        &call(
            &store,
            "add_state",
            &json!({"workspace": workspace, "workflow": workflow, "kind": "agent", "name": "Plan"}),
        )
        .unwrap(),
    );

    let state = call(
        &store,
        "update_state",
        &json!({"workspace": workspace, "workflow": workflow, "state": plan, "effort": "high"}),
    )
    .unwrap();
    let settings = call(
        &store,
        "update_workflow_settings",
        &json!({"workspace": workspace, "workflow": workflow, "default_effort": "low"}),
    )
    .unwrap();

    assert_eq!(state["effort"], "high");
    assert_eq!(settings["settings"]["default_effort"], "low");
    let saved = call(&store, "get_workflow", &flow).unwrap();
    assert_eq!(saved["settings"]["default_effort"], "low");
}

/// The workflow of `workflow(store)` with the agent "Outer", "Inner" in it and "Deep" in "Inner".
fn nested(store: &Store) -> (String, String) {
    let (workspace, workflow) = workflow(store);
    for (name, parent) in [
        ("Outer", Value::Null),
        ("Inner", json!("outer")),
        ("Deep", json!("inner")),
    ] {
        call(
            store,
            "add_state",
            &json!({"workspace": workspace, "workflow": workflow, "kind": "agent", "name": name, "parent": parent}),
        )
        .unwrap();
    }
    (workspace, workflow)
}

fn position_in(states: &Value, id: &str) -> Option<Value> {
    states.as_array()?.iter().find_map(|state| {
        if state["id"] == id {
            Some(state["position"].clone())
        } else {
            position_in(&state["children"], id)
        }
    })
}

#[test]
fn set_positions_saves_the_positions_of_3_states_at_different_depths() {
    let (root, store) = empty_store();
    let (workspace, workflow) = nested(&store);

    call(
        &store,
        "set_positions",
        &json!({"workspace": workspace, "workflow": workflow, "positions": [
            {"state": "outer", "x": 11.0, "y": 12.0},
            {"state": "inner", "x": 21.0, "y": 52.0},
            {"state": "deep", "x": 31.0, "y": 62.0},
        ]}),
    )
    .unwrap();

    let file = root
        .path()
        .join(&workspace)
        .join(format!("{workflow}.json"));
    let saved: Value = serde_json::from_str(&fs::read_to_string(file).unwrap()).unwrap();
    let states = &saved["states"];
    assert_eq!(
        position_in(states, "outer"),
        Some(json!({"x": 11.0, "y": 12.0}))
    );
    assert_eq!(
        position_in(states, "inner"),
        Some(json!({"x": 21.0, "y": 52.0}))
    );
    assert_eq!(
        position_in(states, "deep"),
        Some(json!({"x": 31.0, "y": 62.0}))
    );
}

#[test]
fn the_python_tools_file_tools_run_through_the_registry() {
    let (root, store) = empty_store();
    let (workspace, workflow) = workflow(&store);
    let flow = json!({"workspace": workspace, "workflow": workflow});
    let text = "def greet(name: str) -> str:\n    \"\"\"Says hello.\"\"\"\n    return name\n";

    assert_eq!(call(&store, "read_python_tools", &flow), Ok(json!("")));
    call(
        &store,
        "write_python_tools",
        &json!({"workspace": workspace, "workflow": workflow, "text": text}),
    )
    .unwrap();

    let file = root.path().join(&workspace).join(format!("{workflow}.py"));
    assert_eq!(fs::read_to_string(file).unwrap(), text);
    assert_eq!(call(&store, "read_python_tools", &flow), Ok(json!(text)));
    assert_eq!(
        call(&store, "list_python_tools", &flow),
        Ok(json!(["greet"]))
    );
}

#[test]
fn each_new_tool_with_a_missing_argument_is_an_error_that_names_the_tool_and_the_argument() {
    let (_root, store) = empty_store();
    let (workspace, workflow) = workflow(&store);
    let cases = [
        (
            "set_positions",
            json!({"workspace": workspace, "workflow": workflow}),
            "positions",
        ),
        (
            "read_python_tools",
            json!({"workspace": workspace}),
            "workflow",
        ),
        (
            "write_python_tools",
            json!({"workspace": workspace, "workflow": workflow}),
            "text",
        ),
        (
            "list_python_tools",
            json!({"workflow": workflow}),
            "workspace",
        ),
    ];

    for (tool, args, missing) in cases {
        let error = call(&store, tool, &args).unwrap_err();
        assert!(error.contains(tool), "{error}");
        assert!(error.contains(missing), "{error}");
    }
}

/// The workflow of `workflow(store)` with the agent "Plan", whose file has `"temperature": 0.3` on every state
/// as written before the temperature was removed; returns the ids of the workspace, the workflow and "Plan".
fn workflow_file_with_temperature(store: &Store) -> (String, String, String) {
    let (workspace, workflow) = workflow(store);
    let plan = id_of(
        &call(
            store,
            "add_state",
            &json!({"workspace": workspace, "workflow": workflow, "kind": "agent", "name": "Plan"}),
        )
        .unwrap(),
    );
    let file = store.workflow_file(&workspace, &workflow);
    let mut saved: Value = serde_json::from_str(&fs::read_to_string(&file).unwrap()).unwrap();
    for state in saved["states"].as_array_mut().unwrap() {
        state["temperature"] = json!(0.3);
    }
    fs::write(&file, saved.to_string()).unwrap();
    (workspace, workflow, plan)
}

#[test]
fn update_state_on_a_file_with_a_temperature_saves_it_with_no_temperature() {
    let (_root, store) = empty_store();
    let (workspace, workflow, plan) = workflow_file_with_temperature(&store);

    call(
        &store,
        "update_state",
        &json!({"workspace": workspace, "workflow": workflow, "state": plan, "prompt": "Plan it."}),
    )
    .unwrap();

    let text = fs::read_to_string(store.workflow_file(&workspace, &workflow)).unwrap();
    assert!(text.contains("Plan it."));
    assert!(!text.contains("temperature"));
}

#[test]
fn update_state_with_a_temperature_is_an_error_naming_the_field_and_saves_nothing() {
    let (_root, store) = empty_store();
    let (workspace, workflow, plan) = workflow_file_with_temperature(&store);
    let file = store.workflow_file(&workspace, &workflow);
    let before = fs::read_to_string(&file).unwrap();

    let error = call(
        &store,
        "update_state",
        &json!({"workspace": workspace, "workflow": workflow, "state": plan, "prompt": "Plan it.", "temperature": 0.5}),
    )
    .unwrap_err();

    assert!(error.contains("unknown field"), "{error}");
    assert!(error.contains("temperature"), "{error}");
    assert_eq!(fs::read_to_string(&file).unwrap(), before);
}

#[test]
fn the_schema_of_update_state_has_no_temperature() {
    let schema = schema_of("update_state");
    assert!(schema["properties"].get("temperature").is_none());
    assert!(!schema.to_string().contains("temperature"));
}

#[test]
fn the_model_and_effort_settings_of_a_workflow_are_described_for_agent_states_only() {
    let properties = &schema_of("update_workflow_settings")["properties"];
    for property in ["default_model", "default_effort"] {
        let description = properties[property]["description"].as_str().unwrap();
        assert!(description.contains("agent state"), "{description}");
        assert!(!description.contains("tool"), "{description}");
    }
}

#[test]
fn the_schemas_of_add_state_and_update_state_offer_the_script_step() {
    let add = schema_of("add_state");
    assert!(add["properties"]["kind"]["enum"].as_array().unwrap().contains(&json!("script")));
    let update = schema_of("update_state");
    assert!(update["properties"]["kind"]["enum"].as_array().unwrap().contains(&json!("script")));
    assert_eq!(
        update["properties"]["language"]["enum"],
        json!(["bash", "powershell", "python"])
    );
    assert_eq!(update["properties"]["script"]["type"], "string");
}
