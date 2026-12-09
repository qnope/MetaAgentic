use std::fs;

use model::{Store, Workspace};
use serde_json::json;

/// A workflow file written before the temperature was removed, with a temperature on each state.
fn workflow_with_temperature() -> serde_json::Value {
    json!({
        "id": "review",
        "name": "Review",
        "updated": 1_765_000_000_000u64,
        "settings": { "default_model": "claude-sonnet-5-5", "max_iterations": 30, "mode": "sequential" },
        "states": [
            {
                "id": "initial", "name": "Initial", "kind": "initial",
                "position": { "x": 0.0, "y": 0.0 },
                "model": null, "temperature": null, "tools": [], "max_turns": null,
                "prompt": "", "subworkflow": null,
                "transitions": [{ "event": "", "target": "reviewer", "cond": "" }],
                "children": [], "collapsed": false
            },
            {
                "id": "reviewer", "name": "Reviewer", "kind": "agent",
                "position": { "x": 0.0, "y": 100.0 },
                "model": "claude-opus-5-5", "temperature": 0.3, "tools": ["Read"], "max_turns": 10,
                "prompt": "Review.", "subworkflow": null,
                "transitions": [{ "event": "done", "target": "end", "cond": "" }],
                "children": [], "collapsed": false
            },
            {
                "id": "end", "name": "End", "kind": "final",
                "position": { "x": 0.0, "y": 200.0 },
                "model": null, "temperature": 0.3, "tools": [], "max_turns": null,
                "prompt": "", "subworkflow": null,
                "transitions": [], "children": [], "collapsed": false
            }
        ],
        "messages": []
    })
}

#[test]
fn a_workflow_file_with_a_temperature_loads_and_is_saved_with_no_temperature() {
    let temp = tempfile::tempdir().unwrap();
    let store = Store::open(temp.path()).unwrap();
    store
        .save_workspace(&Workspace {
            id: "development".into(),
            name: "Development".into(),
        })
        .unwrap();
    let file = store.workflow_file("development", "review");
    fs::write(&file, workflow_with_temperature().to_string()).unwrap();

    let workflow = store.load_workflow("development", "review").unwrap();
    assert_eq!(workflow.states[1].model.as_deref(), Some("claude-opus-5-5"));
    store.save_workflow("development", &workflow).unwrap();

    assert!(!fs::read_to_string(&file).unwrap().contains("temperature"));
    assert!(!serde_json::to_string(&workflow).unwrap().contains("temperature"));
}
