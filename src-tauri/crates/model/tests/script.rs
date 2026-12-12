//! The script step in the workflow files: its language and its script.

use model::{ScriptLanguage, StateKind, Workflow};
use serde_json::{Value, json};

fn state(id: &str, kind: &str, extra: Value) -> Value {
    let mut state = json!({
        "id": id, "name": id, "kind": kind,
        "position": {"x": 0.0, "y": 0.0},
        "model": null, "tools": [], "max_turns": null, "prompt": "",
        "subworkflow": null, "transitions": [], "children": [], "collapsed": false
    });
    state
        .as_object_mut()
        .unwrap()
        .extend(extra.as_object().unwrap().clone());
    state
}

fn workflow_json(states: Vec<Value>) -> Value {
    json!({
        "id": "wf", "name": "Wf", "updated": 0,
        "settings": {"default_model": "claude-sonnet-5-5", "max_iterations": 30, "mode": "sequential"},
        "states": states,
        "messages": []
    })
}

#[test]
fn a_script_state_loads_and_saves_back_with_its_kind_language_and_script() {
    let file = workflow_json(vec![state(
        "run",
        "script",
        json!({"language": "python", "script": "print('hi')\nexit(1)"}),
    )]);

    let workflow: Workflow = serde_json::from_value(file).unwrap();
    let written = serde_json::to_value(&workflow).unwrap();

    let loaded = &workflow.states[0];
    assert_eq!(loaded.kind, StateKind::Script);
    assert_eq!(loaded.language, Some(ScriptLanguage::Python));
    assert_eq!(loaded.script, "print('hi')\nexit(1)");
    assert_eq!(written["states"][0]["kind"], json!("script"));
    assert_eq!(written["states"][0]["language"], json!("python"));
    assert_eq!(
        written["states"][0]["script"],
        json!("print('hi')\nexit(1)")
    );
    let read_back: Workflow = serde_json::from_value(written).unwrap();
    assert_eq!(read_back, workflow);
}

#[test]
fn the_three_languages_are_written_in_lowercase() {
    for (language, text) in [
        (ScriptLanguage::Bash, "bash"),
        (ScriptLanguage::Powershell, "powershell"),
        (ScriptLanguage::Python, "python"),
    ] {
        assert_eq!(serde_json::to_value(language).unwrap(), json!(text));
    }
}

#[test]
fn an_old_workflow_loads_with_no_language_and_an_empty_script() {
    let file = workflow_json(vec![state("dev", "agent", json!({}))]);

    let workflow: Workflow = serde_json::from_value(file).unwrap();

    assert_eq!(workflow.states[0].language, None);
    assert_eq!(workflow.states[0].script, "");
}

#[test]
fn saving_a_state_that_is_not_a_script_writes_no_language_and_no_script() {
    let file = workflow_json(vec![
        state("initial", "initial", json!({})),
        state("dev", "agent", json!({})),
    ]);
    let workflow: Workflow = serde_json::from_value(file).unwrap();

    let written = serde_json::to_value(&workflow).unwrap();

    for index in 0..2 {
        let fields = written["states"][index].as_object().unwrap();
        assert!(!fields.contains_key("language"), "{fields:?}");
        assert!(!fields.contains_key("script"), "{fields:?}");
    }
}
