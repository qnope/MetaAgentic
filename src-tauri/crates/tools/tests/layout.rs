//! The layout of the graph after the changes of the real test: the dataset of the UI test built through the tools
//! registry, then the changes the real tester made in the UI.
mod common;

use model::{State, StateKind, Store, Workflow};
use serde_json::{Value, json};
use tempfile::TempDir;
use tools::registry::call;

/// The size of the graph view of the UI in the window of the real test.
const VIEW_WIDTH: f64 = 800.0;
const VIEW_HEIGHT: f64 = 408.0;

/// The workflow "TDD-development" of the real test: Planner → Developer → Reviewer at the top level, Developer
/// holding "Write test" (a box holding "Red") → "Write code with a very long name".
struct Dataset {
    _root: TempDir,
    store: Store,
}

impl Dataset {
    fn new() -> Self {
        let root = tempfile::tempdir().unwrap();
        let store = Store::open(root.path()).unwrap();
        let dataset = Self { _root: root, store };
        dataset.call("create_workspace", json!({"name": "Development"}));
        dataset.call(
            "create_workflow",
            json!({"workspace": "development", "name": "TDD-development"}),
        );
        dataset.add("agent", "Planner", None);
        dataset.add("agent", "Developer", None);
        dataset.add("human", "Reviewer", None);
        dataset.add("agent", "Write test", Some("developer"));
        dataset.add("box", "Write code with a very long name", Some("developer"));
        dataset.add("agent", "Red", Some("write-test"));
        dataset.call(
            "update_transition",
            json!({"state": "initial", "index": 0, "target": "planner"}),
        );
        dataset.transition("planner", "plan.ready", "developer", "");
        dataset.call(
            "write_python_tools",
            json!({"text": "def ok():\n    return 10\n"}),
        );
        dataset.transition("developer", "code.done", "reviewer", "ok() == 10");
        dataset.transition("reviewer", "changes", "developer", "");
        dataset.transition("reviewer", "approved", "end", "");
        dataset.transition(
            "write-test",
            "tests.ok",
            "write-code-with-a-very-long-name",
            "",
        );
        dataset
    }

    /// Calls the tool `name` on the workflow with `args`, which must be accepted.
    fn call(&self, name: &str, mut args: Value) -> Value {
        let object = args.as_object_mut().unwrap();
        object.entry("workspace").or_insert(json!("development"));
        if name != "create_workspace" && name != "create_workflow" {
            object.entry("workflow").or_insert(json!("tdd-development"));
        }
        call(&self.store, name, &args).unwrap_or_else(|error| panic!("{name} {args}: {error}"))
    }

    fn add(&self, kind: &str, name: &str, parent: Option<&str>) {
        self.call(
            "add_state",
            json!({"kind": kind, "name": name, "parent": parent}),
        );
    }

    fn transition(&self, state: &str, event: &str, target: &str, cond: &str) {
        self.call(
            "add_transition",
            json!({"state": state, "event": event, "target": target, "cond": cond}),
        );
    }

    fn on_disk(&self) -> Workflow {
        self.store
            .load_workflow("development", "tdd-development")
            .unwrap()
    }
}

fn find<'a>(states: &'a [State], id: &str) -> Option<&'a State> {
    states.iter().find_map(|state| {
        if state.id == id {
            Some(state)
        } else {
            find(&state.children, id)
        }
    })
}

/// The names of the states of `level` that do not lie wholly in the graph view, with their rectangles.
fn out_of_view(level: &[State]) -> Vec<String> {
    level
        .iter()
        .filter(|state| {
            let (x, y, width, height) = common::rect(state);
            x < 0.0 || y < 0.0 || x + width > VIEW_WIDTH || y + height > VIEW_HEIGHT
        })
        .map(|state| format!("{} at {:?}", state.name, common::rect(state)))
        .collect()
}

#[test]
fn b48_the_initial_step_of_developer_pointed_to_write_code_lies_on_no_arrow_nor_label() {
    let dataset = Dataset::new();
    let initial = find(&dataset.on_disk().states, "developer")
        .unwrap()
        .children[0]
        .id
        .clone();

    dataset.call(
        "update_transition",
        json!({"state": initial, "index": 0, "target": "write-code-with-a-very-long-name"}),
    );

    let workflow = dataset.on_disk();
    let developer = find(&workflow.states, "developer").unwrap();
    assert_eq!(
        common::initial_on_arrows(&developer.children),
        Vec::<String>::new()
    );
    assert_eq!(
        common::overlapping(&workflow.states),
        Vec::<(String, String)>::new()
    );
    assert!(common::inside_box(developer), "{:?}", developer.children);
}

#[test]
fn collapsing_developer_after_reviewer_moved_into_it_shows_every_top_level_state_with_end() {
    let dataset = Dataset::new();
    dataset.call(
        "move_state",
        json!({"state": "reviewer", "parent": "developer"}),
    );

    dataset.call(
        "update_state",
        json!({"state": "developer", "collapsed": true}),
    );

    let states = dataset.on_disk().states;
    assert!(states.iter().any(|state| state.kind == StateKind::Final));
    assert_eq!(out_of_view(&states), Vec::<String>::new());
    assert_eq!(common::overlapping(&states), Vec::<(String, String)>::new());
    assert_eq!(common::too_close(&states), Vec::<(String, String)>::new());
}

#[test]
fn collapsing_developer_pulls_back_the_states_its_box_pushed_aside_and_shows_them_all() {
    let dataset = Dataset::new();

    dataset.call(
        "update_state",
        json!({"state": "developer", "collapsed": true}),
    );

    let states = dataset.on_disk().states;
    assert_eq!(out_of_view(&states), Vec::<String>::new());
    assert_eq!(common::overlapping(&states), Vec::<(String, String)>::new());
    assert_eq!(common::too_close(&states), Vec::<(String, String)>::new());
}

#[test]
fn expanding_developer_again_pushes_aside_the_states_its_box_would_cover() {
    let dataset = Dataset::new();
    dataset.call(
        "update_state",
        json!({"state": "developer", "collapsed": true}),
    );

    dataset.call(
        "update_state",
        json!({"state": "developer", "collapsed": false}),
    );

    let states = dataset.on_disk().states;
    assert_eq!(common::overlapping(&states), Vec::<(String, String)>::new());
    assert_eq!(common::too_close(&states), Vec::<(String, String)>::new());
}

/// The workflow "Arrows" of the real test, at the positions that "Arrange" gave it: the Initial step pointed to
/// End above Plan → Dev → Review in a column, and the box Group, holding Inner, on their left.
struct Arrows {
    _root: TempDir,
    store: Store,
}

impl Arrows {
    fn arranged() -> Self {
        let root = tempfile::tempdir().unwrap();
        let store = Store::open(root.path()).unwrap();
        let arrows = Self { _root: root, store };
        arrows.call("create_workspace", json!({"name": "RT"}));
        arrows.call(
            "create_workflow",
            json!({"workspace": "rt", "name": "Arrows"}),
        );
        for name in ["Plan", "Dev", "Review"] {
            arrows.call("add_state", json!({"kind": "agent", "name": name}));
        }
        arrows.call("add_state", json!({"kind": "box", "name": "Group"}));
        arrows.call(
            "add_state",
            json!({"kind": "agent", "name": "Inner", "parent": "group"}),
        );
        arrows.call(
            "add_transition",
            json!({"state": "plan", "event": "planned", "target": "dev", "cond": ""}),
        );
        arrows.call(
            "add_transition",
            json!({"state": "dev", "event": "developed", "target": "review", "cond": ""}),
        );
        let inner_steps: Vec<(String, StateKind)> = find(&arrows.on_disk().states, "group")
            .unwrap()
            .children
            .iter()
            .map(|child| (child.id.clone(), child.kind))
            .collect();
        let mut positions = vec![
            json!({"state": "initial", "x": 201, "y": 20}),
            json!({"state": "end", "x": 357, "y": 634}),
            json!({"state": "plan", "x": 357, "y": 90}),
            json!({"state": "dev", "x": 357, "y": 252}),
            json!({"state": "review", "x": 357, "y": 530}),
            json!({"state": "group", "x": 94, "y": 194}),
        ];
        for (id, kind) in inner_steps {
            let (x, y) = match kind {
                StateKind::Initial => (92, 34),
                StateKind::Final => (49, 208),
                _ => (24, 104),
            };
            positions.push(json!({"state": id, "x": x, "y": y}));
        }
        arrows.call("set_positions", json!({"positions": positions}));
        arrows
    }

    fn call(&self, name: &str, mut args: Value) -> Value {
        let object = args.as_object_mut().unwrap();
        object.entry("workspace").or_insert(json!("rt"));
        if name != "create_workspace" && name != "create_workflow" {
            object.entry("workflow").or_insert(json!("arrows"));
        }
        call(&self.store, name, &args).unwrap_or_else(|error| panic!("{name} {args}: {error}"))
    }

    fn on_disk(&self) -> Workflow {
        self.store.load_workflow("rt", "arrows").unwrap()
    }

    /// The position of each top-level state but Group, by id.
    fn siblings_of_group(&self) -> Vec<(String, f64, f64)> {
        self.on_disk()
            .states
            .iter()
            .filter(|state| state.id != "group")
            .map(|state| (state.id.clone(), state.position.x, state.position.y))
            .collect()
    }

    fn collapse_then_expand_group(&self) {
        self.call("update_state", json!({"state": "group", "collapsed": true}));
        self.call(
            "update_state",
            json!({"state": "group", "collapsed": false}),
        );
    }
}

#[test]
fn expanding_group_of_arrows_after_arrange_opens_it_in_place_and_moves_no_state_out_of_its_way() {
    let arrows = Arrows::arranged();
    let before = arrows.siblings_of_group();

    arrows.collapse_then_expand_group();

    assert_eq!(arrows.siblings_of_group(), before);
    let group = find(&arrows.on_disk().states, "group").cloned().unwrap();
    assert!(!group.collapsed);
    assert_eq!((group.position.x, group.position.y), (94.0, 194.0));
}

#[test]
fn expanding_a_box_that_covers_a_state_keeps_the_initial_step_whose_first_step_stays_put() {
    let arrows = Arrows::arranged();
    arrows.call("update_state", json!({"state": "group", "collapsed": true}));
    // Dev moved by hand onto the place of the box once open.
    arrows.call(
        "set_positions",
        json!({"positions": [{"state": "dev", "x": 150, "y": 300}]}),
    );

    arrows.call(
        "update_state",
        json!({"state": "group", "collapsed": false}),
    );

    let states = arrows.on_disk().states;
    let initial = find(&states, "initial").unwrap();
    assert_eq!((initial.position.x, initial.position.y), (201.0, 20.0));
    assert_eq!(common::overlapping(&states), Vec::<(String, String)>::new());
}

/// The workflow "Layout" of the real test, at the positions that "Arrange" gave it: Initial → Plan → Group (a box
/// holding Inner → Inner two) → Review → End, with Review → Plan; Plan 50 px above Group.
struct Layout {
    _root: TempDir,
    store: Store,
}

impl Layout {
    fn arranged() -> Self {
        let root = tempfile::tempdir().unwrap();
        let store = Store::open(root.path()).unwrap();
        let layout = Self { _root: root, store };
        layout.call("create_workspace", json!({"name": "RT"}));
        layout.call(
            "create_workflow",
            json!({"workspace": "rt", "name": "Layout"}),
        );
        layout.call("add_state", json!({"kind": "agent", "name": "Plan"}));
        layout.call("add_state", json!({"kind": "box", "name": "Group"}));
        layout.call("add_state", json!({"kind": "agent", "name": "Review"}));
        for name in ["Inner", "Inner two"] {
            layout.call(
                "add_state",
                json!({"kind": "agent", "name": name, "parent": "group"}),
            );
        }
        layout.call(
            "update_transition",
            json!({"state": "initial", "index": 0, "target": "plan"}),
        );
        for (state, event, target) in [
            ("plan", "planned", "group"),
            ("group", "done", "review"),
            ("review", "ok", "end"),
            ("review", "redo", "plan"),
            ("inner", "next", "inner-two"),
        ] {
            layout.call(
                "add_transition",
                json!({"state": state, "event": event, "target": target, "cond": ""}),
            );
        }
        let mut positions = vec![
            json!({"state": "initial", "x": 173, "y": 20}),
            json!({"state": "end", "x": 108, "y": 738}),
            json!({"state": "plan", "x": 108, "y": 90}),
            json!({"state": "group", "x": 128, "y": 194}),
            json!({"state": "review", "x": 108, "y": 634}),
            json!({"state": "inner", "x": 24, "y": 104}),
            json!({"state": "inner-two", "x": 24, "y": 208}),
        ];
        for child in &find(&layout.on_disk().states, "group").unwrap().children {
            let (x, y) = match child.kind {
                StateKind::Initial => (110, 34),
                StateKind::Final => (67, 312),
                _ => continue,
            };
            positions.push(json!({"state": child.id, "x": x, "y": y}));
        }
        layout.call("set_positions", json!({"positions": positions}));
        layout
    }

    fn call(&self, name: &str, mut args: Value) -> Value {
        let object = args.as_object_mut().unwrap();
        object.entry("workspace").or_insert(json!("rt"));
        if name != "create_workspace" && name != "create_workflow" {
            object.entry("workflow").or_insert(json!("layout"));
        }
        call(&self.store, name, &args).unwrap_or_else(|error| panic!("{name} {args}: {error}"))
    }

    fn on_disk(&self) -> Workflow {
        self.store.load_workflow("rt", "layout").unwrap()
    }
}

/// The position of every state at every depth, by id.
fn positions(states: &[State]) -> Vec<(String, f64, f64)> {
    states
        .iter()
        .flat_map(|state| {
            std::iter::once((state.id.clone(), state.position.x, state.position.y))
                .chain(positions(&state.children))
        })
        .collect()
}

#[test]
fn collapsing_group_of_layout_after_arrange_moves_no_state() {
    let layout = Layout::arranged();
    let before = positions(&layout.on_disk().states);

    layout.call("update_state", json!({"state": "group", "collapsed": true}));

    assert_eq!(positions(&layout.on_disk().states), before);
}

#[test]
fn collapsing_then_expanding_group_of_layout_after_arrange_moves_no_state() {
    let layout = Layout::arranged();
    let before = positions(&layout.on_disk().states);

    layout.call("update_state", json!({"state": "group", "collapsed": true}));
    layout.call(
        "update_state",
        json!({"state": "group", "collapsed": false}),
    );

    assert_eq!(positions(&layout.on_disk().states), before);
    assert!(!find(&layout.on_disk().states, "group").unwrap().collapsed);
}

#[test]
fn collapsing_group_of_arrows_arranged_with_plan_above_it_moves_no_state() {
    let arrows = Arrows::arranged();
    arrows.call(
        "set_positions",
        json!({"positions": [
            {"state": "initial", "x": 432, "y": 20},
            {"state": "end", "x": 333, "y": 634},
            {"state": "plan", "x": 109, "y": 194},
            {"state": "dev", "x": 119, "y": 90},
            {"state": "review", "x": 301, "y": 414},
            {"state": "group", "x": 20, "y": 298},
        ]}),
    );
    let before = positions(&arrows.on_disk().states);

    arrows.call("update_state", json!({"state": "group", "collapsed": true}));

    assert_eq!(positions(&arrows.on_disk().states), before);
}
