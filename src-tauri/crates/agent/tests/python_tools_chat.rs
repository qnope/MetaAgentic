//! The assistant adds a Python tool to the tools file of the workflow, then checks it in a state.

use std::fs;
use std::sync::{Arc, Mutex};

use agent::genai::chat::{ChatRequest, MessageContent, ToolCall};
use agent::{Assistant, LlmClient, Reply, UserMessage};
use model::{Effort, Store};
use serde_json::{Value, json};
use tempfile::TempDir;
use tools::registry::call;

const GREET: &str =
    "def greet(name: str) -> str:\n    \"\"\"Says hello.\"\"\"\n    return f\"Hello {name}\"\n";

/// The requests sent to the fake LLM.
type Requests = Arc<Mutex<Vec<ChatRequest>>>;

/// An LLM that gives the answer of `answer` for the round number (from 0) and records every request.
struct FakeLlm {
    answer: Box<dyn Fn(usize) -> MessageContent + Send + Sync>,
    requests: Requests,
}

impl FakeLlm {
    fn new(answer: impl Fn(usize) -> MessageContent + Send + Sync + 'static) -> (Self, Requests) {
        let requests = Requests::default();
        (
            Self {
                answer: Box::new(answer),
                requests: requests.clone(),
            },
            requests,
        )
    }
}

impl LlmClient for FakeLlm {
    async fn chat(
        &self,
        _model: &str,
        request: ChatRequest,
        _effort: Option<Effort>,
    ) -> Result<MessageContent, String> {
        let mut requests = self.requests.lock().unwrap();
        requests.push(request);
        Ok((self.answer)(requests.len() - 1))
    }
}

fn tool_call(id: &str, name: &str, arguments: Value) -> MessageContent {
    MessageContent::from_tool_calls(vec![ToolCall {
        call_id: id.to_string(),
        fn_name: name.to_string(),
        fn_arguments: arguments,
        thought_signatures: None,
    }])
}

/// A store with the workspace "Development", its workflow "TDD" and the agent "Plan", kept while the `TempDir`
/// lives; returns the ids of the workspace and the workflow.
fn store_with_agent() -> (TempDir, Store, String, String) {
    let root = tempfile::tempdir().unwrap();
    let store = Store::open(root.path()).unwrap();
    let id = |value: Value| value["id"].as_str().unwrap().to_string();
    let workspace = id(call(&store, "create_workspace", &json!({"name": "Development"})).unwrap());
    let workflow = id(call(
        &store,
        "create_workflow",
        &json!({"workspace": workspace, "name": "TDD"}),
    )
    .unwrap());
    call(
        &store,
        "add_state",
        &json!({"workspace": workspace, "workflow": workflow, "kind": "agent", "name": "Plan"}),
    )
    .unwrap();
    (root, store, workspace, workflow)
}

async fn send(store: &Store, llm: FakeLlm, workspace: &str, workflow: &str, text: &str) -> Reply {
    let message = UserMessage {
        workspace: workspace.to_string(),
        workflow: workflow.to_string(),
        text: text.to_string(),
        selection: None,
    };
    Assistant::new(llm, |name: &str| {
        (name == "METAAGENTIC_MODEL").then(|| "test-model".to_string())
    })
    .send_message(store, &message)
    .await
    .unwrap()
}

#[tokio::test]
async fn the_assistant_writes_a_python_tool_then_checks_it_in_a_state() {
    let (_root, store, workspace, workflow) = store_with_agent();
    let flow = json!({"workspace": workspace, "workflow": workflow});
    let (write, update) = (
        json!({"workspace": workspace, "workflow": workflow, "text": GREET}),
        json!({"workspace": workspace, "workflow": workflow, "state": "plan", "tools": ["greet"]}),
    );
    let (llm, requests) = FakeLlm::new(move |round| match round {
        0 => tool_call("call-1", "write_python_tools", write.clone()),
        1 => tool_call("call-2", "update_state", update.clone()),
        _ => MessageContent::from_text("The tool greet is added and checked in {{plan}}."),
    });

    let reply = send(
        &store,
        llm,
        &workspace,
        &workflow,
        "Add a Python tool greet",
    )
    .await;

    assert!(reply.tools_changed_data);
    assert_eq!(requests.lock().unwrap().len(), 3);
    let tools_file = store
        .workspace_folder(&workspace)
        .join(format!("{workflow}.py"));
    assert_eq!(fs::read_to_string(tools_file).unwrap(), GREET);
    assert_eq!(
        call(&store, "list_python_tools", &flow),
        Ok(json!(["greet"]))
    );
    let saved = store.load_workflow(&workspace, &workflow).unwrap();
    let plan = saved
        .states
        .iter()
        .find(|state| state.id == "plan")
        .unwrap();
    assert_eq!(plan.tools, vec!["greet".to_string()]);
}

#[tokio::test]
async fn reading_or_listing_the_python_tools_changes_no_data() {
    let (_root, store, workspace, workflow) = store_with_agent();
    let flow = json!({"workspace": workspace, "workflow": workflow});
    let (llm, _) = FakeLlm::new(move |round| match round {
        0 => tool_call("call-1", "read_python_tools", flow.clone()),
        1 => tool_call("call-2", "list_python_tools", flow.clone()),
        _ => MessageContent::from_text("The workflow has no Python tool."),
    });

    let reply = send(&store, llm, &workspace, &workflow, "Which Python tools?").await;

    assert!(!reply.tools_changed_data);
}

#[tokio::test]
async fn the_system_prompt_says_where_the_python_tools_live_and_how_to_manage_them() {
    let (_root, store, workspace, workflow) = store_with_agent();
    let (llm, requests) = FakeLlm::new(|_| MessageContent::from_text("Done."));

    send(&store, llm, &workspace, &workflow, "Hello").await;

    let system = requests.lock().unwrap()[0].system.clone().unwrap();
    let tools_file = format!("{workflow}.py");
    for expected in [
        "Python tools",
        tools_file.as_str(),
        "read_python_tools",
        "write_python_tools",
        "list_python_tools",
    ] {
        assert!(system.contains(expected), "{expected} not in {system}");
    }
}
