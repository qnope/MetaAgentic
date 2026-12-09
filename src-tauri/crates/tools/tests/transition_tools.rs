mod common;

use model::{State, StateKind, Store, Transition, Workflow};
use tempfile::TempDir;
use tools::ToolResult;
use tools::levels::move_state;
use tools::python_tools::write_python_tools;
use tools::state_tools::{NewState, StateChanges, add_state, delete_state, update_state};
use tools::transition_tools::{
    TransitionChanges, add_transition, delete_transition, update_transition,
};
use tools::workflow_tools::create_workflow;
use tools::workspace_tools::create_workspace;

const INITIAL_FIXED: &str = "The Initial step cannot be changed.";
const ONE_TRANSITION: &str = "The Initial step has exactly one transition.";
const NOT_A_TARGET: &str = "The Initial step cannot be a target.";
const FINAL_NO_OUTGOING: &str = "A final state has no outgoing transition.";
const EVENT_REQUIRED: &str = "The event is required.";
const SAME_PARENT: &str = "A transition links two states of the same parent.";
const NO_TRANSITION: &str = "This transition does not exist.";
const TESTS_LISTED: &str = r#"count_tests("planned") > 0"#;
const ALL_PLANNED: &str = r#"tdd_progress("count --not-done") == 0"#;
const FIRST_STEP: &str =
    "This is the first step of its level. Point the Initial step to another step first.";

/// The tools file of the workflow: the functions of the conditions of the tests.
const TOOLS_FILE: &str = "\
def tdd_progress(command):\n    return 0\n
def count_tests(status):\n    return 0\n
def count(*args):\n    return 0\n
def ratio(*args):\n    return 0\n
def status(task):\n    return ''\n
def done():\n    return False\n
def find():\n    return None\n
def tool_2():\n    return 0\n
def f(*args):\n    return 0\n";

/// A new workflow "TDD" in the workspace "Development", on a root folder kept while the fixture lives, with the
/// tools file `TOOLS_FILE`. Its top level is the Initial step "initial" → the Final step "end".
struct Fixture {
    _root: TempDir,
    store: Store,
    workspace: String,
    workflow: String,
}

impl Fixture {
    fn new() -> Self {
        let root = tempfile::tempdir().unwrap();
        let store = Store::open(root.path()).unwrap();
        let workspace = id_of(&create_workspace(&store, "Development"));
        let workflow = id_of(&create_workflow(&store, &workspace, "TDD"));
        write_python_tools(&store, &workspace, &workflow, TOOLS_FILE).unwrap();
        Self {
            _root: root,
            store,
            workspace,
            workflow,
        }
    }

    /// Adds a state that must be accepted and returns its id.
    fn added(&self, kind: StateKind, name: &str, parent: Option<&str>) -> String {
        let new_state = NewState {
            kind,
            name: name.to_string(),
            parent: parent.map(str::to_string),
            position: None,
        };
        id_of(&add_state(
            &self.store,
            &self.workspace,
            &self.workflow,
            &new_state,
        ))
    }

    /// The workflow "TDD" with the agents Planner and Developer at the top level; returns their ids.
    fn planner_and_developer() -> (Self, String, String) {
        let fixture = Self::new();
        let planner = fixture.added(StateKind::Agent, "Planner", None);
        let developer = fixture.added(StateKind::Agent, "Developer", None);
        (fixture, planner, developer)
    }

    fn add(&self, state_id: &str, event: &str, target: &str, cond: &str) -> ToolResult {
        add_transition(
            &self.store,
            &self.workspace,
            &self.workflow,
            state_id,
            event,
            target,
            cond,
        )
    }

    fn update(&self, state_id: &str, index: usize, changes: TransitionChanges) -> ToolResult {
        update_transition(
            &self.store,
            &self.workspace,
            &self.workflow,
            state_id,
            index,
            &changes,
        )
    }

    fn delete(&self, state_id: &str, index: usize) -> ToolResult {
        delete_transition(
            &self.store,
            &self.workspace,
            &self.workflow,
            state_id,
            index,
        )
    }

    /// Checks that `call` gives `error` and leaves the file as it was.
    fn assert_refused(&self, call: impl FnOnce() -> ToolResult, error: &str) {
        let before = self.file_text();
        assert_eq!(call(), Err(error.to_string()));
        assert_eq!(self.file_text(), before);
    }

    /// The workflow as written on disk.
    fn on_disk(&self) -> Workflow {
        self.store
            .load_workflow(&self.workspace, &self.workflow)
            .unwrap()
    }

    fn file_text(&self) -> String {
        std::fs::read_to_string(self.store.workflow_file(&self.workspace, &self.workflow)).unwrap()
    }

    /// The transitions of the state `id` in the file on disk, at any depth.
    fn transitions(&self, id: &str) -> Vec<Transition> {
        find(&self.on_disk().states, id)
            .unwrap_or_else(|| panic!("no state {id}"))
            .transitions
            .clone()
    }
}

fn id_of(result: &ToolResult) -> String {
    result.as_ref().unwrap()["id"].as_str().unwrap().to_string()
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

fn transition(target: &str, event: &str, cond: &str) -> Transition {
    Transition {
        event: event.to_string(),
        target: target.to_string(),
        cond: cond.to_string(),
    }
}

fn new_target(target: &str) -> TransitionChanges {
    TransitionChanges {
        target: Some(target.to_string()),
        ..TransitionChanges::default()
    }
}

#[test]
fn add_transition_from_planner_to_developer_with_a_condition_is_saved() {
    let (fixture, planner, developer) = Fixture::planner_and_developer();

    let source = fixture
        .add(&planner, "plan.ready", &developer, TESTS_LISTED)
        .unwrap();

    let expected = vec![transition(&developer, "plan.ready", TESTS_LISTED)];
    assert_eq!(fixture.transitions(&planner), expected);
    assert_eq!(source["id"], planner.as_str());
    assert_eq!(source["transitions"][0]["target"], developer.as_str());
}

#[test]
fn add_transition_from_a_final_step_is_refused_and_nothing_saved() {
    let (fixture, planner, _) = Fixture::planner_and_developer();

    fixture.assert_refused(
        || fixture.add("end", "restart", &planner, ""),
        FINAL_NO_OUTGOING,
    );
}

#[test]
fn add_transition_with_an_empty_event_is_refused_and_nothing_saved() {
    let (fixture, planner, developer) = Fixture::planner_and_developer();

    fixture.assert_refused(|| fixture.add(&planner, "", &developer, ""), EVENT_REQUIRED);
    fixture.assert_refused(
        || fixture.add(&planner, "   ", &developer, ""),
        EVENT_REQUIRED,
    );
}

#[test]
fn add_transition_with_an_event_already_used_by_the_state_is_refused_and_nothing_saved() {
    let (fixture, planner, developer) = Fixture::planner_and_developer();
    fixture.add(&planner, "plan.ready", &developer, "").unwrap();

    fixture.assert_refused(
        || fixture.add(&planner, "plan.ready", "end", ""),
        r#"The state "Planner" already has a transition "plan.ready"."#,
    );
}

#[test]
fn add_transition_to_a_state_of_another_level_is_refused_and_nothing_saved() {
    let (fixture, planner, developer) = Fixture::planner_and_developer();
    let write_test = fixture.added(StateKind::Agent, "Write test", Some(&developer));

    fixture.assert_refused(
        || fixture.add(&planner, "plan.ready", &write_test, ""),
        SAME_PARENT,
    );
    fixture.assert_refused(
        || fixture.add(&write_test, "written", &planner, ""),
        SAME_PARENT,
    );
}

#[test]
fn update_transition_of_a_normal_transition_saves_its_event_target_and_condition() {
    let (fixture, planner, developer) = Fixture::planner_and_developer();
    fixture.add(&planner, "plan.ready", &developer, "").unwrap();
    fixture.add(&planner, "plan.failed", "end", "").unwrap();

    let source = fixture
        .update(
            &planner,
            0,
            TransitionChanges {
                event: Some("plan.done".to_string()),
                target: Some("end".to_string()),
                cond: Some(ALL_PLANNED.to_string()),
            },
        )
        .unwrap();

    let expected = vec![
        transition("end", "plan.done", ALL_PLANNED),
        transition("end", "plan.failed", ""),
    ];
    assert_eq!(fixture.transitions(&planner), expected);
    assert_eq!(source["id"], planner.as_str());
}

#[test]
fn update_transition_with_a_wrong_event_target_or_index_is_refused_and_nothing_saved() {
    let (fixture, planner, developer) = Fixture::planner_and_developer();
    let write_test = fixture.added(StateKind::Agent, "Write test", Some(&developer));
    fixture.add(&planner, "plan.ready", &developer, "").unwrap();
    fixture.add(&planner, "plan.failed", "end", "").unwrap();
    let event = |event: &str| TransitionChanges {
        event: Some(event.to_string()),
        ..TransitionChanges::default()
    };

    fixture.assert_refused(|| fixture.update(&planner, 0, event(" ")), EVENT_REQUIRED);
    fixture.assert_refused(
        || fixture.update(&planner, 0, event("plan.failed")),
        r#"The state "Planner" already has a transition "plan.failed"."#,
    );
    fixture.assert_refused(
        || fixture.update(&planner, 0, new_target(&write_test)),
        SAME_PARENT,
    );
    fixture.assert_refused(
        || fixture.update(&planner, 2, new_target("end")),
        NO_TRANSITION,
    );
    assert!(fixture.update(&planner, 0, event("plan.ready")).is_ok());
}

#[test]
fn delete_transition_of_a_normal_transition_removes_it_from_the_file() {
    let (fixture, planner, developer) = Fixture::planner_and_developer();
    fixture.add(&planner, "plan.ready", &developer, "").unwrap();
    fixture.add(&planner, "plan.failed", "end", "").unwrap();

    let source = fixture.delete(&planner, 0).unwrap();

    assert_eq!(
        fixture.transitions(&planner),
        vec![transition("end", "plan.failed", "")]
    );
    assert_eq!(source["id"], planner.as_str());
    fixture.assert_refused(|| fixture.delete(&planner, 1), NO_TRANSITION);
}

#[test]
fn update_move_and_delete_of_the_initial_step_are_refused_and_nothing_saved() {
    let (fixture, _, developer) = Fixture::planner_and_developer();
    let (store, workspace, workflow) = (&fixture.store, &fixture.workspace, &fixture.workflow);
    let rename = StateChanges {
        name: Some("Start".to_string()),
        ..StateChanges::default()
    };

    fixture.assert_refused(
        || update_state(store, workspace, workflow, "initial", &rename),
        INITIAL_FIXED,
    );
    fixture.assert_refused(
        || move_state(store, workspace, workflow, "initial", Some(&developer)),
        INITIAL_FIXED,
    );
    fixture.assert_refused(
        || delete_state(store, workspace, workflow, "initial"),
        INITIAL_FIXED,
    );
}

#[test]
fn add_transition_from_the_initial_step_or_delete_of_its_transition_is_refused() {
    let (fixture, planner, _) = Fixture::planner_and_developer();

    fixture.assert_refused(
        || fixture.add("initial", "start", &planner, ""),
        ONE_TRANSITION,
    );
    fixture.assert_refused(|| fixture.delete("initial", 0), ONE_TRANSITION);
}

#[test]
fn a_transition_that_targets_the_initial_step_is_refused_and_nothing_saved() {
    let (fixture, planner, developer) = Fixture::planner_and_developer();
    fixture.add(&planner, "plan.ready", &developer, "").unwrap();

    fixture.assert_refused(
        || fixture.add(&planner, "restart", "initial", ""),
        NOT_A_TARGET,
    );
    fixture.assert_refused(
        || fixture.update(&planner, 0, new_target("initial")),
        NOT_A_TARGET,
    );
    fixture.assert_refused(
        || fixture.update("initial", 0, new_target("initial")),
        NOT_A_TARGET,
    );
}

#[test]
fn update_transition_of_the_initial_step_to_another_sibling_saves_the_new_first_step() {
    let (fixture, _, developer) = Fixture::planner_and_developer();

    fixture
        .update("initial", 0, new_target(&developer))
        .unwrap();

    assert_eq!(
        fixture.transitions("initial"),
        vec![transition(&developer, "", "")]
    );
    fixture.assert_refused(
        || {
            delete_state(
                &fixture.store,
                &fixture.workspace,
                &fixture.workflow,
                &developer,
            )
        },
        FIRST_STEP,
    );
    delete_state(&fixture.store, &fixture.workspace, &fixture.workflow, "end")
        .expect_err("End is the last Final step");
}

#[test]
fn update_transition_of_the_initial_step_inside_a_box_saves_the_new_first_step() {
    let (fixture, _, developer) = Fixture::planner_and_developer();
    let write_test = fixture.added(StateKind::Agent, "Write test", Some(&developer));
    let write_code = fixture.added(StateKind::Agent, "Write code", Some(&developer));
    let inner_initial = find(&fixture.on_disk().states, &developer)
        .unwrap()
        .children[0]
        .id
        .clone();
    assert_eq!(
        fixture.transitions(&inner_initial),
        vec![transition(&write_test, "", "")]
    );

    fixture
        .update(&inner_initial, 0, new_target(&write_code))
        .unwrap();

    assert_eq!(
        fixture.transitions(&inner_initial),
        vec![transition(&write_code, "", "")]
    );
}

#[test]
fn update_transition_of_the_initial_step_keeps_its_event_and_condition_empty() {
    let (fixture, planner, developer) = Fixture::planner_and_developer();
    let write_test = fixture.added(StateKind::Agent, "Write test", Some(&developer));

    fixture.assert_refused(
        || {
            fixture.update(
                "initial",
                0,
                TransitionChanges {
                    event: Some("start".to_string()),
                    ..new_target(&planner)
                },
            )
        },
        INITIAL_FIXED,
    );
    fixture.assert_refused(
        || {
            fixture.update(
                "initial",
                0,
                TransitionChanges {
                    cond: Some("ready".to_string()),
                    ..TransitionChanges::default()
                },
            )
        },
        INITIAL_FIXED,
    );
    fixture.assert_refused(
        || fixture.update("initial", 0, new_target(&write_test)),
        SAME_PARENT,
    );
}

#[test]
fn update_transition_of_the_initial_step_places_it_left_of_its_new_first_step_clear_of_other_states()
 {
    let (fixture, planner, _) = Fixture::planner_and_developer();
    fixture.added(StateKind::Agent, "Reviewer", None);
    fixture.added(StateKind::Human, "Validation", None);

    let initial = fixture.update("initial", 0, new_target(&planner)).unwrap();

    let states = fixture.on_disk().states;
    assert_eq!(common::misplaced_initial(&states), None);
    assert_eq!(common::overlapping(&states), Vec::<(String, String)>::new());
    let saved = find(&states, "initial").unwrap();
    assert_eq!(initial, serde_json::to_value(saved).unwrap());
}

#[test]
fn update_transition_of_the_initial_step_of_a_box_places_it_left_of_its_new_first_step() {
    let fixture = Fixture::new();
    let developer = fixture.added(StateKind::Agent, "Developer", None);
    let write_test = fixture.added(StateKind::Agent, "Write test", Some(&developer));
    fixture.added(StateKind::Agent, "Red", Some(&write_test));
    let write_code = fixture.added(StateKind::Agent, "Write code", Some(&developer));
    fixture.added(StateKind::Tool, "Run tests", Some(&developer));
    let box_initial = find(&fixture.on_disk().states, &developer)
        .unwrap()
        .children[0]
        .id
        .clone();

    fixture
        .update(&box_initial, 0, new_target(&write_code))
        .unwrap();

    let states = fixture.on_disk().states;
    let developer = find(&states, &developer).unwrap();
    assert_eq!(common::misplaced_initial(&developer.children), None);
    assert!(common::inside_box(developer), "{:?}", developer.children);
    assert_eq!(common::overlapping(&states), Vec::<(String, String)>::new());
}

// Conditions: `function(arguments) op value`, with Python literals as arguments and value.

const CONDITION_FORM: &str = "function(arguments) op value";

impl Fixture {
    /// Checks that adding and updating a transition with `cond` are both refused with the form, nothing saved.
    fn assert_condition_refused(&self, source: &str, target: &str, cond: &str) {
        let before = self.file_text();
        let added = self.add(source, "checked", target, cond);
        let updated = self.update(
            source,
            0,
            TransitionChanges {
                cond: Some(cond.to_string()),
                ..TransitionChanges::default()
            },
        );
        for result in [added, updated] {
            let message = result.expect_err(cond);
            assert!(
                message.contains(CONDITION_FORM),
                "{message:?} should show the form"
            );
        }
        assert_eq!(self.file_text(), before);
    }
}

const VALID_CONDITIONS: [&str; 47] = [
    r#"tdd_progress("count --not-done") == 0"#,
    r#"tdd_progress('real-test') != True"#,
    "count() < 3",
    "count(1, 2.5) <= -1",
    "ratio(1e3, .5) > 0.75",
    "count( 'a' , ) >= +2",
    r#"status("T1") == "done""#,
    r#"status('it\'s') == 'it\'s'"#,
    "done() == False",
    "find() == None",
    "f(True, False, None) == 1",
    "  f()==1  ",
    r#"f("a, b) == 1") == 'x'"#,
    "tool_2() >= 1_000",
    "f(-2) == -3.5e-2",
    "f() == ''",
    // Python literals and layouts that `conditions.py` reads too.
    "f() == 0x10",
    "f() == 0o7",
    "f() == 0b1_0",
    "f() == 0X_1f",
    "f() == 99999999999999999999",
    "f(-99999999999999999999999, +0x1F, -0b1) == 0",
    "f() == r\"a\\d\"",
    "f() == u\"a\"",
    "f() == R'a' U'b'",
    "f() == r'\\''",
    "f() == '''it's\nmultiline'''",
    "f() == \"\"\"a\"\"\"",
    "f() == \"a\" \"b\"",
    "f() == ('a'\n 'b')",
    "(f()) == 0",
    "f() == (0)",
    "(f() == 0)",
    "((f))(1) == -(1)",
    "f(\n1,\n) == 0",
    "f() == 0  # a comment",
    "f( # c\n1) == 0",
    "f() == \\\n0",
    "f() == \"\\ud800\"",
    "f() == '\\x41\\u00e9\\U0001F600\\0\\101\\377'",
    "f() == 'a\\\nb'",
    "f() == 07.5",
    "f() == 1_0.0_1e-1_0",
    "f() == 1e999",
    "f() == 00",
    "f() == .5",
    "f() == 5.",
];

#[test]
fn add_transition_with_a_condition_of_the_allowed_form_is_saved() {
    let (fixture, planner, developer) = Fixture::planner_and_developer();

    for (index, cond) in VALID_CONDITIONS.into_iter().enumerate() {
        fixture
            .add(&planner, &format!("event{index}"), &developer, cond)
            .unwrap_or_else(|error| panic!("{cond}: {error}"));
    }

    let saved: Vec<String> = fixture
        .transitions(&planner)
        .into_iter()
        .map(|transition| transition.cond)
        .collect();
    let expected: Vec<String> = VALID_CONDITIONS
        .iter()
        .map(|cond| cond.trim().to_string())
        .collect();
    assert_eq!(saved, expected);
}

#[test]
fn update_transition_with_a_condition_of_the_allowed_form_is_saved() {
    let (fixture, planner, developer) = Fixture::planner_and_developer();
    fixture.add(&planner, "plan.ready", &developer, "").unwrap();

    for cond in VALID_CONDITIONS {
        fixture
            .update(
                &planner,
                0,
                TransitionChanges {
                    cond: Some(cond.to_string()),
                    ..TransitionChanges::default()
                },
            )
            .unwrap_or_else(|error| panic!("{cond}: {error}"));
        assert_eq!(fixture.transitions(&planner)[0].cond, cond.trim());
    }
}

#[test]
fn add_and_update_transition_with_a_condition_of_another_form_are_refused_with_the_form() {
    let (fixture, planner, developer) = Fixture::planner_and_developer();
    fixture.add(&planner, "plan.ready", &developer, "").unwrap();

    for cond in [
        "all tasks are done",
        "f(x) == 0",
        "f() == g()",
        "f() == 0 == 0",
        "f()",
        "f() = 0",
        "f() == ",
        "== 0",
        "f(1 + 1) == 2",
        "f() == [1]",
        "f() == 'open",
        "f(,) == 0",
        "f(a=1) == 0",
        "os.system('ls') == 0",
        "f() == true",
        "f() == 1 2",
        "f() <> 0",
        "f() == 1__0",
        // Forms that `conditions.py` refuses.
        "f() == 'a\nb'",
        "f() == '\\N{nope}'",
        "f() == 'a\rb'",
        "f() == '\\x4G'",
        "f() == '\\U00110000'",
        "f() == 07",
        "f() == 0x",
        "f() == 0o8",
        "f() == 1_.5",
        "f() == 1j",
        "f() == r'a\\'",
        "f() == b'a'",
        "f() == f'a'",
        "f() == 'a' b'b'",
        "f() == ur'a'",
        "f() ==\n0",
        "f()\n== 0",
        "f() == 0 \\",
        "f() == -(-1)",
        "f() == --1",
        "f() == -True",
        "f((1,)) == 0",
        "f(()) == 0",
        "f()() == 0",
        "(f() == 0) == 1",
        "f() == 0\0",
        "f() == '''a''''",
        "f() == 0;",
    ] {
        fixture.assert_condition_refused(&planner, &developer, cond);
    }
}

impl Fixture {
    /// Writes the tools file of the workflow with `text`.
    fn write_tools(&self, text: &str) {
        write_python_tools(&self.store, &self.workspace, &self.workflow, text).unwrap();
    }
}

#[test]
fn add_and_update_transition_with_a_function_absent_from_the_tools_file_are_refused_naming_it() {
    let (fixture, planner, developer) = Fixture::planner_and_developer();
    fixture.add(&planner, "plan.ready", &developer, "").unwrap();
    fixture.write_tools(
        "def count():\n    return 0\n\ndef ready():\n    return True\n\ndef _private():\n    return 0\n",
    );

    for (cond, function) in [
        ("nosuchtool() == 0", "nosuchtool"),
        ("_private() == 0", "_private"),
    ] {
        fixture.assert_condition_refused(&planner, &developer, cond);
        let message = fixture
            .add(&planner, "checked", &developer, cond)
            .unwrap_err();
        assert!(
            message.contains(&format!("\"{function}\"")),
            "{message:?} should name {function}"
        );
    }
    fixture
        .add(&planner, "counted", &developer, "count() == 0")
        .unwrap();
    assert_eq!(fixture.transitions(&planner)[1].cond, "count() == 0");
}

#[test]
fn add_transition_with_a_condition_on_a_workflow_with_no_tools_file_is_refused() {
    let (fixture, planner, developer) = Fixture::planner_and_developer();
    std::fs::remove_file(
        fixture
            .store
            .workspace_folder(&fixture.workspace)
            .join(format!("{}.py", fixture.workflow)),
    )
    .ok();
    fixture.add(&planner, "plan.ready", &developer, "").unwrap();

    fixture.assert_condition_refused(&planner, &developer, "count() == 0");
}

/// Python refuses a decimal integer literal of more than 4300 digits, `_` not counted.
const PYTHON_MAX_INT_DIGITS: usize = 4300;

#[test]
fn add_and_update_transition_with_a_decimal_integer_over_python_digit_limit_are_refused() {
    let (fixture, planner, developer) = Fixture::planner_and_developer();
    fixture.add(&planner, "plan.ready", &developer, "").unwrap();
    let nines = |count: usize| "9".repeat(count);

    for cond in [
        format!("f() == {}", nines(PYTHON_MAX_INT_DIGITS + 1)),
        format!("f() == {}_9", nines(PYTHON_MAX_INT_DIGITS)),
        format!("f() == -{}", nines(5000)),
        format!("f({}) == 0", "1".repeat(PYTHON_MAX_INT_DIGITS + 1)),
    ] {
        fixture.assert_condition_refused(&planner, &developer, &cond);
    }
}

#[test]
fn add_transition_with_numbers_at_python_digit_limit_is_saved() {
    let (fixture, planner, developer) = Fixture::planner_and_developer();
    let nines = |count: usize| "9".repeat(count);

    for (index, cond) in [
        format!("f() == {}", nines(PYTHON_MAX_INT_DIGITS)),
        format!("f() == {}_9", nines(PYTHON_MAX_INT_DIGITS - 1)),
        format!("f() == {}.0", nines(5000)),
        format!("f() == {}e1", nines(5000)),
        format!("f() == 0x{}", "f".repeat(5000)),
    ]
    .iter()
    .enumerate()
    {
        fixture
            .add(&planner, &format!("event{index}"), &developer, cond)
            .unwrap_or_else(|error| panic!("{}: {error}", &cond[..20]));
    }
}

#[test]
fn add_and_update_transition_with_an_empty_condition_are_saved() {
    let (fixture, planner, developer) = Fixture::planner_and_developer();
    fixture
        .add(&planner, "plan.ready", &developer, ALL_PLANNED)
        .unwrap();

    fixture
        .update(
            &planner,
            0,
            TransitionChanges {
                cond: Some(String::new()),
                ..TransitionChanges::default()
            },
        )
        .unwrap();
    fixture.add(&planner, "plan.failed", "end", "  ").unwrap();

    assert_eq!(
        fixture.transitions(&planner),
        vec![
            transition(&developer, "plan.ready", ""),
            transition("end", "plan.failed", ""),
        ]
    );
}

#[test]
fn add_transition_through_the_registry_saves_a_condition_and_refuses_a_sentence() {
    let (fixture, planner, developer) = Fixture::planner_and_developer();
    let args = |event: &str, cond: &str| {
        serde_json::json!({
            "workspace": fixture.workspace,
            "workflow": fixture.workflow,
            "state": planner,
            "event": event,
            "target": developer,
            "cond": cond,
        })
    };

    tools::registry::call(&fixture.store, "add_transition", &args("done", ALL_PLANNED)).unwrap();
    let before = fixture.file_text();
    let refused = tools::registry::call(
        &fixture.store,
        "add_transition",
        &args("finished", "all tasks are done"),
    );

    assert!(refused.unwrap_err().contains(CONDITION_FORM));
    assert_eq!(fixture.file_text(), before);
    assert_eq!(
        fixture.transitions(&planner),
        vec![transition(&developer, "done", ALL_PLANNED)]
    );
}
