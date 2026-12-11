//! Inputs, outputs, max parallel and the Final result set with `update_state`, and the workflow outputs set with
//! `update_workflow`, from the JSON arguments that the assistant sends.

use model::{Store, Workflow};
use serde_json::{Value, json};
use tempfile::TempDir;
use tools::ToolResult;
use tools::registry::{call, definitions};

/// The workspace "Development" with the workflow "Plan" (Planify, an agent; Tasks, a sub-workflow state that runs
/// "Dev review"; End) and the workflow "Dev review" (Dev, an agent; End).
struct Fixture {
    _root: TempDir,
    store: Store,
    workspace: String,
    plan: String,
    dev_review: String,
}

fn id_of(result: &ToolResult) -> String {
    result.as_ref().unwrap()["id"].as_str().unwrap().to_string()
}

impl Fixture {
    fn new() -> Self {
        let root = tempfile::tempdir().unwrap();
        let store = Store::open(root.path()).unwrap();
        let workspace = id_of(&call(
            &store,
            "create_workspace",
            &json!({"name": "Development"}),
        ));
        let workflow = |name: &str| {
            id_of(&call(
                &store,
                "create_workflow",
                &json!({"workspace": workspace, "name": name}),
            ))
        };
        let plan = workflow("Plan");
        let dev_review = workflow("Dev review");
        let fixture = Self {
            _root: root,
            store,
            workspace,
            plan,
            dev_review,
        };
        fixture.add(&fixture.plan, "agent", "Planify");
        fixture.add(&fixture.plan, "subworkflow", "Tasks");
        fixture.add(&fixture.dev_review, "agent", "Dev");
        fixture
            .update_in(
                &fixture.plan,
                "tasks",
                json!({"subworkflow": {"workspace": fixture.workspace, "workflow": fixture.dev_review}}),
            )
            .unwrap();
        fixture
    }

    fn add(&self, workflow: &str, kind: &str, name: &str) -> String {
        id_of(&call(
            &self.store,
            "add_state",
            &json!({"workspace": self.workspace, "workflow": workflow, "kind": kind, "name": name}),
        ))
    }

    /// `update_state` through the registry on a state of `workflow`, with `changes` added to the ids.
    fn update_in(&self, workflow: &str, state: &str, changes: Value) -> ToolResult {
        let mut args = json!({"workspace": self.workspace, "workflow": workflow, "state": state});
        args.as_object_mut()
            .unwrap()
            .extend(changes.as_object().unwrap().clone());
        call(&self.store, "update_state", &args)
    }

    /// `update_state` on a state of the workflow "Plan".
    fn update(&self, state: &str, changes: Value) -> ToolResult {
        self.update_in(&self.plan, state, changes)
    }

    /// `update_workflow` through the registry, with `changes` added to the ids.
    fn update_workflow(&self, workflow: &str, changes: Value) -> ToolResult {
        let mut args = json!({"workspace": self.workspace, "workflow": workflow});
        args.as_object_mut()
            .unwrap()
            .extend(changes.as_object().unwrap().clone());
        call(&self.store, "update_workflow", &args)
    }

    fn file_text(&self, workflow: &str) -> String {
        std::fs::read_to_string(self.store.workflow_file(&self.workspace, workflow)).unwrap()
    }

    fn on_disk(&self, workflow: &str) -> Workflow {
        self.store.load_workflow(&self.workspace, workflow).unwrap()
    }

    /// The state `id` of the workflow "Plan" as written on disk, in JSON.
    fn state_on_disk(&self, id: &str) -> Value {
        let workflow = serde_json::to_value(self.on_disk(&self.plan)).unwrap();
        workflow["states"]
            .as_array()
            .unwrap()
            .iter()
            .find(|state| state["id"] == id)
            .unwrap()
            .clone()
    }

    /// Checks that `update_state` on a state of "Plan" is an error that contains each of `parts`, with the file
    /// unchanged.
    fn assert_refused(&self, state: &str, changes: Value, parts: &[&str]) {
        let before = self.file_text(&self.plan);
        let message = self
            .update(state, changes.clone())
            .expect_err(&format!("{changes} should be refused"));
        for part in parts {
            assert!(
                message.contains(part),
                "{message:?} should contain {part:?}"
            );
        }
        assert_eq!(self.file_text(&self.plan), before);
    }

    /// Planify with the value output `tasks` of type list and the value output `summary` of type text.
    fn planify_with_outputs(&self) {
        self.update(
            "planify",
            json!({"outputs": [
                {"name": "tasks", "kind": "value", "type": "list"},
                {"name": "summary", "kind": "value", "type": "text"},
            ]}),
        )
        .unwrap();
    }

    /// Tasks with the list input `tasks` and the text input `summary`, both from Planify.
    fn tasks_with_inputs(&self) {
        self.planify_with_outputs();
        self.update(
            "tasks",
            json!({"inputs": [
                {"name": "tasks", "from": "planify.tasks", "cond": "ready(item)"},
                {"name": "summary", "from": "planify.summary"},
            ]}),
        )
        .unwrap();
    }
}

const TWO_OUTPUTS: fn() -> Value = || {
    json!([
        {"name": "tasks", "kind": "value", "type": "list"},
        {"name": "spec", "kind": "file", "path": "~/work/{run}/spec.md"},
    ])
};

// B2: outputs.

#[test]
fn update_state_with_a_list_value_output_and_a_file_output_saves_both() {
    let fixture = Fixture::new();

    let updated = fixture
        .update("planify", json!({"outputs": TWO_OUTPUTS()}))
        .unwrap();

    assert_eq!(updated["outputs"], TWO_OUTPUTS());
    assert_eq!(fixture.state_on_disk("planify")["outputs"], TWO_OUTPUTS());
}

#[test]
fn update_state_with_two_outputs_of_the_same_name_is_refused() {
    let fixture = Fixture::new();

    fixture.assert_refused(
        "planify",
        json!({"outputs": [
            {"name": "tasks", "kind": "value", "type": "list"},
            {"name": "tasks", "kind": "file", "path": "tasks.md"},
        ]}),
        &["outputs", "\"tasks\""],
    );
}

#[test]
fn update_state_with_an_output_of_type_number_is_refused() {
    let fixture = Fixture::new();

    fixture.assert_refused(
        "planify",
        json!({"outputs": [{"name": "count", "kind": "value", "type": "number"}]}),
        &["type", "number"],
    );
}

#[test]
fn update_state_with_a_file_output_without_a_path_is_refused() {
    let fixture = Fixture::new();

    fixture.assert_refused(
        "planify",
        json!({"outputs": [{"name": "spec", "kind": "file"}]}),
        &["path", "\"spec\""],
    );
}

// B3: inputs.

#[test]
fn update_state_with_an_input_from_planify_tasks_under_ready_item_saves_it() {
    let fixture = Fixture::new();
    fixture.planify_with_outputs();
    let input = json!([{"name": "tasks", "from": "planify.tasks", "cond": "ready(item)"}]);

    let updated = fixture.update("tasks", json!({"inputs": input})).unwrap();

    assert_eq!(updated["inputs"], input);
    assert_eq!(fixture.state_on_disk("tasks")["inputs"], input);
}

#[test]
fn update_state_with_an_input_from_an_unknown_output_or_state_is_refused() {
    let fixture = Fixture::new();
    fixture.planify_with_outputs();

    for from in ["planify.missing", "nostate.tasks", "planify"] {
        fixture.assert_refused(
            "tasks",
            json!({"inputs": [{"name": "tasks", "from": from}]}),
            &["from", &format!("\"{from}\"")],
        );
    }
}

#[test]
fn update_state_with_an_input_from_its_own_output_is_refused() {
    let fixture = Fixture::new();
    fixture.planify_with_outputs();

    fixture.assert_refused(
        "planify",
        json!({"inputs": [{"name": "tasks", "from": "planify.tasks"}]}),
        &["from", "\"planify.tasks\""],
    );
}

#[test]
fn update_state_on_a_subworkflow_state_with_an_input_from_an_output_of_its_subworkflow_saves_it() {
    let fixture = Fixture::new();
    fixture
        .update_in(
            &fixture.dev_review,
            "dev",
            json!({"outputs": [{"name": "report", "kind": "value", "type": "text"}]}),
        )
        .unwrap();
    fixture
        .update_workflow(
            &fixture.dev_review,
            json!({"outputs": [{"name": "report", "from": "dev.report"}]}),
        )
        .unwrap();
    let input = json!([{"name": "report", "from": "tasks.report", "cond": ""}]);

    let updated = fixture.update("tasks", json!({"inputs": input})).unwrap();

    assert_eq!(updated["inputs"], input);
    assert_eq!(fixture.state_on_disk("tasks")["inputs"], input);
}

#[test]
fn update_state_on_a_subworkflow_state_with_an_input_its_subworkflow_does_not_output_is_refused() {
    let fixture = Fixture::new();

    fixture.assert_refused(
        "tasks",
        json!({"inputs": [{"name": "report", "from": "tasks.report"}]}),
        &["from", "\"tasks.report\""],
    );
}

// B4: foreach over an input.

#[test]
fn update_state_with_foreach_over_a_declared_list_input_saves_it() {
    let fixture = Fixture::new();
    fixture.tasks_with_inputs();

    let updated = fixture
        .update("tasks", json!({"foreach": "input(\"tasks\")"}))
        .unwrap();

    assert_eq!(updated["foreach"], "input(\"tasks\")");
    assert_eq!(
        fixture.state_on_disk("tasks")["foreach"],
        "input(\"tasks\")"
    );
}

#[test]
fn update_state_with_inputs_and_foreach_in_one_call_saves_them() {
    let fixture = Fixture::new();
    fixture.planify_with_outputs();

    fixture
        .update(
            "tasks",
            json!({
                "inputs": [{"name": "tasks", "from": "planify.tasks", "cond": "ready(item)"}],
                "foreach": "input(\"tasks\")",
                "max_parallel": 4,
            }),
        )
        .unwrap();

    let saved = fixture.state_on_disk("tasks");
    assert_eq!(saved["foreach"], "input(\"tasks\")");
    assert_eq!(saved["max_parallel"], 4);
    assert_eq!(saved["inputs"][0]["from"], "planify.tasks");
}

#[test]
fn update_state_with_foreach_over_an_undeclared_input_is_refused() {
    let fixture = Fixture::new();
    fixture.tasks_with_inputs();

    fixture.assert_refused(
        "tasks",
        json!({"foreach": "input(\"missing\")"}),
        &["foreach", "\"missing\""],
    );
}

#[test]
fn update_state_with_foreach_over_a_text_input_is_refused() {
    let fixture = Fixture::new();
    fixture.tasks_with_inputs();

    fixture.assert_refused(
        "tasks",
        json!({"foreach": "input(\"summary\")"}),
        &["foreach", "\"summary\"", "list"],
    );
}

#[test]
fn update_state_removing_the_input_of_its_foreach_is_refused() {
    let fixture = Fixture::new();
    fixture.tasks_with_inputs();
    fixture
        .update("tasks", json!({"foreach": "input(\"tasks\")"}))
        .unwrap();

    fixture.assert_refused(
        "tasks",
        json!({"inputs": [{"name": "summary", "from": "planify.summary"}]}),
        &["foreach", "\"tasks\""],
    );
}

// B5: max parallel.

#[test]
fn update_state_with_max_parallel_on_a_foreach_state_saves_it_and_null_clears_it() {
    let fixture = Fixture::new();
    fixture.tasks_with_inputs();
    fixture
        .update("tasks", json!({"foreach": "input(\"tasks\")"}))
        .unwrap();

    let updated = fixture.update("tasks", json!({"max_parallel": 4})).unwrap();
    assert_eq!(updated["max_parallel"], 4);
    assert_eq!(fixture.state_on_disk("tasks")["max_parallel"], 4);

    fixture
        .update("tasks", json!({"max_parallel": null}))
        .unwrap();
    assert_eq!(fixture.state_on_disk("tasks")["max_parallel"], Value::Null);
}

#[test]
fn update_state_with_max_parallel_0_is_refused() {
    let fixture = Fixture::new();
    fixture.tasks_with_inputs();
    fixture
        .update("tasks", json!({"foreach": "input(\"tasks\")"}))
        .unwrap();

    fixture.assert_refused("tasks", json!({"max_parallel": 0}), &["max_parallel"]);
}

#[test]
fn update_state_with_max_parallel_on_a_state_without_foreach_is_refused() {
    let fixture = Fixture::new();

    fixture.assert_refused("planify", json!({"max_parallel": 4}), &["max_parallel"]);
}

#[test]
fn update_state_removing_the_foreach_clears_max_parallel() {
    let fixture = Fixture::new();
    fixture.tasks_with_inputs();
    fixture
        .update(
            "tasks",
            json!({"foreach": "input(\"tasks\")", "max_parallel": 2}),
        )
        .unwrap();

    fixture.update("tasks", json!({"foreach": null})).unwrap();

    assert_eq!(fixture.state_on_disk("tasks")["max_parallel"], Value::Null);
}

// B6: result of a Final step.

#[test]
fn update_state_with_result_failed_on_a_final_step_saves_it() {
    let fixture = Fixture::new();

    let updated = fixture.update("end", json!({"result": "failed"})).unwrap();

    assert_eq!(updated["result"], "failed");
    assert_eq!(fixture.state_on_disk("end")["result"], "failed");
}

#[test]
fn update_state_with_result_on_an_agent_state_is_refused() {
    let fixture = Fixture::new();

    fixture.assert_refused("planify", json!({"result": "failed"}), &["result"]);
}

// B7: workflow outputs.

#[test]
fn update_workflow_with_an_output_from_a_state_output_saves_it() {
    let fixture = Fixture::new();
    fixture
        .update_in(
            &fixture.dev_review,
            "dev",
            json!({"outputs": [{"name": "report", "kind": "value", "type": "text"}]}),
        )
        .unwrap();
    let outputs = json!([{"name": "report", "from": "dev.report"}]);

    let updated = fixture
        .update_workflow(&fixture.dev_review, json!({"outputs": outputs}))
        .unwrap();

    assert_eq!(updated["outputs"], outputs);
    let saved = serde_json::to_value(fixture.on_disk(&fixture.dev_review)).unwrap();
    assert_eq!(saved["outputs"], outputs);
}

#[test]
fn update_workflow_with_an_output_from_an_unknown_output_is_refused() {
    let fixture = Fixture::new();
    let before = fixture.file_text(&fixture.dev_review);

    let message = fixture
        .update_workflow(
            &fixture.dev_review,
            json!({"outputs": [{"name": "report", "from": "dev.report"}]}),
        )
        .unwrap_err();

    assert!(message.contains("\"dev.report\""), "{message}");
    assert_eq!(fixture.file_text(&fixture.dev_review), before);
}

// Series of files.

const SERIES: fn() -> Value =
    || json!([{"name": "tasks", "kind": "files", "path": "~/work/{run}/tasks_{N}.md"}]);

#[test]
fn update_state_with_a_files_output_saves_its_kind_and_path_and_no_type() {
    let fixture = Fixture::new();

    let updated = fixture
        .update("planify", json!({"outputs": SERIES()}))
        .unwrap();

    assert_eq!(updated["outputs"], SERIES());
    assert_eq!(fixture.state_on_disk("planify")["outputs"], SERIES());
    assert!(fixture.state_on_disk("planify")["outputs"][0]["type"].is_null());
}

#[test]
fn update_state_with_a_files_output_whose_path_has_no_n_is_refused() {
    let fixture = Fixture::new();

    fixture.assert_refused(
        "planify",
        json!({"outputs": [{"name": "tasks", "kind": "files", "path": "~/work/tasks.md"}]}),
        &["{N}"],
    );
}

#[test]
fn update_state_with_a_files_output_with_an_empty_path_is_refused() {
    let fixture = Fixture::new();

    fixture.assert_refused(
        "planify",
        json!({"outputs": [{"name": "tasks", "kind": "files", "path": ""}]}),
        &["{N}"],
    );
    fixture.assert_refused(
        "planify",
        json!({"outputs": [{"name": "tasks", "kind": "files"}]}),
        &["{N}"],
    );
}

#[test]
fn update_state_with_foreach_over_an_input_from_a_files_output_saves_it() {
    let fixture = Fixture::new();
    fixture
        .update("planify", json!({"outputs": SERIES()}))
        .unwrap();

    let updated = fixture
        .update(
            "tasks",
            json!({
                "inputs": [{"name": "tasks", "from": "planify.tasks"}],
                "foreach": "input(\"tasks\")",
            }),
        )
        .unwrap();

    assert_eq!(updated["foreach"], "input(\"tasks\")");
    assert_eq!(
        fixture.state_on_disk("tasks")["foreach"],
        "input(\"tasks\")"
    );
}

#[test]
fn update_state_with_foreach_over_an_input_from_a_file_text_or_json_output_is_refused() {
    let outputs = [
        json!({"name": "tasks", "kind": "file", "path": "tasks.md"}),
        json!({"name": "tasks", "kind": "value", "type": "text"}),
        json!({"name": "tasks", "kind": "value", "type": "json"}),
    ];
    for output in outputs {
        let fixture = Fixture::new();
        fixture
            .update("planify", json!({"outputs": [output]}))
            .unwrap();
        fixture
            .update(
                "tasks",
                json!({"inputs": [{"name": "tasks", "from": "planify.tasks"}]}),
            )
            .unwrap();

        fixture.assert_refused(
            "tasks",
            json!({"foreach": "input(\"tasks\")"}),
            &["foreach", "\"tasks\"", "list or a series of files"],
        );
    }
}

// The schemas of the registry.

fn schema_of(name: &str) -> Value {
    definitions()
        .into_iter()
        .find(|definition| definition.name == name)
        .unwrap_or_else(|| panic!("no tool {name}"))
        .schema
}

#[test]
fn the_registry_describes_the_new_fields_of_update_state_and_update_workflow() {
    let update_state = schema_of("update_state");
    for field in ["inputs", "outputs", "max_parallel", "result"] {
        let description = update_state["properties"][field]["description"]
            .as_str()
            .unwrap_or_else(|| panic!("update_state has no description of {field}"));
        assert!(!description.is_empty(), "{field}");
    }
    assert_eq!(
        update_state["properties"]["outputs"]["items"]["properties"]["type"]["enum"],
        json!(["text", "json", "list"])
    );
    let kinds = &update_state["properties"]["outputs"]["items"]["properties"]["kind"]["enum"];
    assert!(
        kinds.as_array().unwrap().contains(&json!("files")),
        "{kinds}"
    );
    assert_eq!(
        update_state["properties"]["result"]["enum"],
        json!(["done", "failed"])
    );
    let foreach = update_state["properties"]["foreach"]["description"]
        .as_str()
        .unwrap();
    assert!(foreach.contains("input(\"name\")"), "{foreach}");

    let update_workflow = schema_of("update_workflow");
    assert_eq!(
        update_workflow["required"],
        json!(["workspace", "workflow"])
    );
    assert!(
        update_workflow["properties"]["outputs"]["description"]
            .as_str()
            .is_some()
    );
}
