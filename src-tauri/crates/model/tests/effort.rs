use std::fs;

use model::{Effort, State, Store, Workflow, Workspace};
use serde_json::json;

/// A store in a temporary folder, with the workspace "development".
fn development_store() -> (tempfile::TempDir, Store) {
    let temp = tempfile::tempdir().unwrap();
    let store = Store::open(temp.path()).unwrap();
    let workspace = Workspace {
        id: "development".into(),
        name: "Development".into(),
    };
    store.save_workspace(&workspace).unwrap();
    (temp, store)
}

/// A workflow file as written before the effort fields existed.
fn workflow_without_effort() -> serde_json::Value {
    json!({
        "id": "review",
        "name": "Review",
        "updated": 1_765_000_000_000u64,
        "settings": {
            "default_model": "claude-sonnet-5-5",
            "max_iterations": 30,
            "mode": "sequential"
        },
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
                "model": "claude-opus-5-5", "temperature": 0.2, "tools": ["Read"], "max_turns": 10,
                "prompt": "Review.", "subworkflow": null,
                "transitions": [{ "event": "done", "target": "end", "cond": "" }],
                "children": [
                    {
                        "id": "inner-initial", "name": "Initial", "kind": "initial",
                        "position": { "x": 0.0, "y": 0.0 },
                        "model": null, "temperature": null, "tools": [], "max_turns": null,
                        "prompt": "", "subworkflow": null,
                        "transitions": [], "children": [], "collapsed": false
                    }
                ],
                "collapsed": false
            },
            {
                "id": "end", "name": "End", "kind": "final",
                "position": { "x": 0.0, "y": 200.0 },
                "model": null, "temperature": null, "tools": [], "max_turns": null,
                "prompt": "", "subworkflow": null,
                "transitions": [], "children": [], "collapsed": false
            }
        ],
        "messages": []
    })
}

fn every_state(states: &[State]) -> Vec<&State> {
    states
        .iter()
        .flat_map(|state| std::iter::once(state).chain(every_state(&state.children)))
        .collect()
}

#[test]
fn a_workflow_file_without_effort_loads_with_no_effort() {
    let (_temp, store) = development_store();
    let file = store.workflow_file("development", "review");
    fs::write(&file, workflow_without_effort().to_string()).unwrap();

    let workflow = store.load_workflow("development", "review").unwrap();

    assert_eq!(workflow.settings.default_effort, None);
    let states = every_state(&workflow.states);
    assert_eq!(states.len(), 4);
    assert!(states.iter().all(|state| state.effort.is_none()));
}

#[test]
fn a_state_effort_and_a_default_effort_are_saved_and_loaded_back() {
    let (_temp, store) = development_store();
    let mut workflow: Workflow = serde_json::from_value(workflow_without_effort()).unwrap();
    workflow.states[1].effort = Some(Effort::High);
    workflow.settings.default_effort = Some(Effort::Low);

    store.save_workflow("development", &workflow).unwrap();
    let loaded = store.load_workflow("development", "review").unwrap();

    assert_eq!(loaded.states[1].effort, Some(Effort::High));
    assert_eq!(loaded.settings.default_effort, Some(Effort::Low));
    assert_eq!(loaded, workflow);
}

#[test]
fn each_effort_is_written_as_its_lowercase_word_and_read_back() {
    let efforts = [
        (Effort::Minimal, "minimal"),
        (Effort::Low, "low"),
        (Effort::Medium, "medium"),
        (Effort::High, "high"),
        (Effort::Max, "max"),
    ];
    for (effort, word) in efforts {
        let text = serde_json::to_string(&effort).unwrap();
        assert_eq!(text, format!("\"{word}\""));
        assert_eq!(serde_json::from_str::<Effort>(&text).unwrap(), effort);
    }
}

#[test]
fn an_unknown_effort_is_a_deserialization_error() {
    assert!(serde_json::from_str::<Effort>("\"huge\"").is_err());
}
