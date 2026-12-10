use model::State;
use serde_json::json;

/// An agent state as written in a workflow file before the `foreach` field existed.
fn agent_state_json() -> serde_json::Value {
    json!({
        "id": "developer", "name": "Developer", "kind": "agent",
        "position": { "x": 0.0, "y": 100.0 },
        "model": null, "temperature": null, "tools": [], "max_turns": null,
        "prompt": "Develop the task.", "subworkflow": null,
        "transitions": [], "children": [], "collapsed": false
    })
}

#[test]
fn a_state_without_foreach_loads_with_no_foreach() {
    let state: State = serde_json::from_value(agent_state_json()).unwrap();

    assert_eq!(state.foreach, None);
}

#[test]
fn a_state_saved_with_foreach_is_read_back_with_the_same_call() {
    let mut state: State = serde_json::from_value(agent_state_json()).unwrap();
    state.foreach = Some("tdd_progress(\"ready\")".into());

    let text = serde_json::to_string(&state).unwrap();
    let read_back: State = serde_json::from_str(&text).unwrap();

    assert_eq!(read_back.foreach.as_deref(), Some("tdd_progress(\"ready\")"));
}

#[test]
fn a_state_written_before_the_worktree_flag_loads_with_worktree_false() {
    let state: State = serde_json::from_value(agent_state_json()).unwrap();

    assert!(!state.worktree);
}

#[test]
fn a_state_saved_with_worktree_writes_the_flag_and_reads_it_back() {
    let mut state: State = serde_json::from_value(agent_state_json()).unwrap();
    state.foreach = Some("tasks(\"ready\")".into());
    state.worktree = true;

    let written = serde_json::to_value(&state).unwrap();
    let read_back: State = serde_json::from_value(written.clone()).unwrap();

    assert_eq!(written["worktree"], json!(true));
    assert!(read_back.worktree);
}
