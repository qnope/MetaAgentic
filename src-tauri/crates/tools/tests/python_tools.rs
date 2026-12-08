use model::Store;
use serde_json::{Value, json};
use tempfile::TempDir;
use tools::python_tools::{list_python_tools, read_python_tools, write_python_tools};
use tools::workflow_tools::create_workflow;
use tools::workspace_tools::create_workspace;

const NO_WORKSPACE: &str = "This workspace does not exist.";
const NO_WORKFLOW: &str = "This workflow does not exist.";

const TOOLS_FILE: &str = r#"import json


def b(text: str) -> str:
    """Says b."""
    def inner():
        return 1
    return text


def a(count: int) -> int:
    return count


def _c():
    pass


async def d(flag: bool) -> bool:
    return flag
"#;

/// The workflow "TDD" in the workspace "Development", on a root folder kept while the fixture lives.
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
        let workspace = id_of(create_workspace(&store, "Development").unwrap());
        let workflow = id_of(create_workflow(&store, &workspace, "TDD").unwrap());
        Self {
            _root: root,
            store,
            workspace,
            workflow,
        }
    }

    fn tools_file(&self) -> std::path::PathBuf {
        self.store
            .workspace_folder(&self.workspace)
            .join(format!("{}.py", self.workflow))
    }

    fn write(&self, text: &str) {
        write_python_tools(&self.store, &self.workspace, &self.workflow, text).unwrap();
    }
}

fn id_of(value: Value) -> String {
    value["id"].as_str().unwrap().to_string()
}

#[test]
fn read_python_tools_of_a_workflow_with_no_tools_file_is_an_empty_text() {
    let fixture = Fixture::new();

    assert_eq!(
        read_python_tools(&fixture.store, &fixture.workspace, &fixture.workflow),
        Ok(json!(""))
    );
}

#[test]
fn write_python_tools_writes_exactly_the_text_next_to_the_workflow_file() {
    let fixture = Fixture::new();

    fixture.write(TOOLS_FILE);

    assert_eq!(
        std::fs::read_to_string(fixture.tools_file()).unwrap(),
        TOOLS_FILE
    );
}

#[test]
fn read_python_tools_returns_the_written_text() {
    let fixture = Fixture::new();
    fixture.write(TOOLS_FILE);

    assert_eq!(
        read_python_tools(&fixture.store, &fixture.workspace, &fixture.workflow),
        Ok(json!(TOOLS_FILE))
    );
}

#[test]
fn write_python_tools_replaces_the_previous_text() {
    let fixture = Fixture::new();
    fixture.write(TOOLS_FILE);

    fixture.write("def only():\n    pass\n");

    assert_eq!(
        std::fs::read_to_string(fixture.tools_file()).unwrap(),
        "def only():\n    pass\n"
    );
}

#[test]
fn list_python_tools_names_the_public_top_level_functions_in_file_order() {
    let fixture = Fixture::new();
    fixture.write(TOOLS_FILE);

    assert_eq!(
        list_python_tools(&fixture.store, &fixture.workspace, &fixture.workflow),
        Ok(json!(["b", "a", "d"]))
    );
}

#[test]
fn list_python_tools_of_a_workflow_with_no_tools_file_is_an_empty_list() {
    let fixture = Fixture::new();

    assert_eq!(
        list_python_tools(&fixture.store, &fixture.workspace, &fixture.workflow),
        Ok(json!([]))
    );
}

#[test]
fn every_tool_on_an_unknown_workspace_is_an_error_that_names_it() {
    let fixture = Fixture::new();
    let (store, workflow) = (&fixture.store, &fixture.workflow);

    assert_eq!(
        read_python_tools(store, "missing", workflow),
        Err(NO_WORKSPACE.to_string())
    );
    assert_eq!(
        write_python_tools(store, "missing", workflow, TOOLS_FILE),
        Err(NO_WORKSPACE.to_string())
    );
    assert_eq!(
        list_python_tools(store, "missing", workflow),
        Err(NO_WORKSPACE.to_string())
    );
    assert!(!store.workspace_folder("missing").exists());
}

#[test]
fn every_tool_on_an_unknown_workflow_is_an_error_that_names_it() {
    let fixture = Fixture::new();
    let (store, workspace) = (&fixture.store, &fixture.workspace);

    assert_eq!(
        read_python_tools(store, workspace, "missing"),
        Err(NO_WORKFLOW.to_string())
    );
    assert_eq!(
        write_python_tools(store, workspace, "missing", TOOLS_FILE),
        Err(NO_WORKFLOW.to_string())
    );
    assert_eq!(
        list_python_tools(store, workspace, "missing"),
        Err(NO_WORKFLOW.to_string())
    );
    assert!(
        !store
            .workspace_folder(workspace)
            .join("missing.py")
            .exists()
    );
}
