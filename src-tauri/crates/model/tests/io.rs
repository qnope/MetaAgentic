//! Inputs, outputs, max parallel and the result of a Final step, in the workflow files.

use model::{
    Input, Output, OutputKind, StateKind, StepResult, ValueType, Workflow, WorkflowOutput,
};
use serde_json::json;

/// A workflow file written before inputs and outputs existed: an Initial step, an agent, two Final steps.
fn old_workflow_json() -> serde_json::Value {
    let state = |id: &str, kind: &str| {
        json!({
            "id": id, "name": id, "kind": kind,
            "position": {"x": 0.0, "y": 0.0},
            "model": null, "tools": [], "max_turns": null, "prompt": "",
            "subworkflow": null, "transitions": [], "children": [], "collapsed": false
        })
    };
    json!({
        "id": "tdd", "name": "TDD", "updated": 0,
        "settings": {"default_model": "claude-sonnet-5-5", "max_iterations": 30, "mode": "sequential"},
        "states": [
            state("initial", "initial"),
            state("dev", "agent"),
            state("end", "final"),
            state("abort", "final"),
        ],
        "messages": []
    })
}

#[test]
fn an_old_workflow_loads_with_no_inputs_outputs_max_parallel_nor_workflow_outputs_and_finals_done()
{
    let workflow: Workflow = serde_json::from_value(old_workflow_json()).unwrap();

    assert!(workflow.outputs.is_empty());
    for state in &workflow.states {
        assert!(state.inputs.is_empty(), "{}", state.id);
        assert!(state.outputs.is_empty(), "{}", state.id);
        assert_eq!(state.max_parallel, None, "{}", state.id);
    }
    let finals: Vec<StepResult> = workflow
        .states
        .iter()
        .filter(|state| state.kind == StateKind::Final)
        .map(|state| state.result)
        .collect();
    assert_eq!(finals, vec![StepResult::Done, StepResult::Done]);
}

#[test]
fn saving_an_old_workflow_writes_no_result_for_the_states_that_are_not_final() {
    let workflow: Workflow = serde_json::from_value(old_workflow_json()).unwrap();

    let written = serde_json::to_value(&workflow).unwrap();

    for (index, id) in [(0, "initial"), (1, "dev")] {
        let state = written["states"][index].as_object().unwrap();
        assert!(!state.contains_key("result"), "{id}: {state:?}");
    }
    assert_eq!(written["states"][3]["result"], json!("done"));
}

#[test]
fn an_old_workflow_saved_and_read_back_keeps_its_states_with_finals_done() {
    let workflow: Workflow = serde_json::from_value(old_workflow_json()).unwrap();

    let written = serde_json::to_value(&workflow).unwrap();
    let read_back: Workflow = serde_json::from_value(written.clone()).unwrap();

    assert_eq!(read_back, workflow);
    assert_eq!(written["states"][2]["result"], json!("done"));
}

#[test]
fn inputs_outputs_max_parallel_result_and_workflow_outputs_are_written_and_read_back() {
    let mut workflow: Workflow = serde_json::from_value(old_workflow_json()).unwrap();
    workflow.states[1].outputs = vec![
        Output {
            name: "tasks".into(),
            kind: OutputKind::Value,
            value_type: Some(ValueType::List),
            path: None,
        },
        Output {
            name: "spec".into(),
            kind: OutputKind::File,
            value_type: None,
            path: Some("~/work/{run}/spec.md".into()),
        },
    ];
    workflow.states[1].inputs = vec![Input {
        name: "tasks".into(),
        from: "planify.tasks".into(),
        cond: "ready(item)".into(),
    }];
    workflow.states[1].max_parallel = Some(4);
    workflow.states[3].result = StepResult::Failed;
    workflow.outputs = vec![WorkflowOutput {
        name: "report".into(),
        from: "dev.report".into(),
    }];

    let written = serde_json::to_value(&workflow).unwrap();
    let read_back: Workflow = serde_json::from_value(written.clone()).unwrap();

    assert_eq!(read_back, workflow);
    assert_eq!(
        written["states"][1]["outputs"],
        json!([
            {"name": "tasks", "kind": "value", "type": "list"},
            {"name": "spec", "kind": "file", "path": "~/work/{run}/spec.md"},
        ])
    );
    assert_eq!(
        written["states"][1]["inputs"],
        json!([{"name": "tasks", "from": "planify.tasks", "cond": "ready(item)"}])
    );
    assert_eq!(written["states"][1]["max_parallel"], json!(4));
    assert_eq!(written["states"][3]["result"], json!("failed"));
    assert_eq!(
        written["outputs"],
        json!([{"name": "report", "from": "dev.report"}])
    );
}

#[test]
fn an_output_of_kind_files_loads_and_serializes_back_to_the_same_json_without_a_type() {
    let value = json!({"name": "tasks", "kind": "files", "path": "tasks_{N}.md"});

    let output: Output = serde_json::from_value(value.clone()).unwrap();

    assert_eq!(output.kind, OutputKind::Files);
    assert_eq!(output.path.as_deref(), Some("tasks_{N}.md"));
    assert_eq!(output.value_type, None);
    assert_eq!(serde_json::to_value(&output).unwrap(), value);
}
