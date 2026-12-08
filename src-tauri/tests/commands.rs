//! The Tauri commands on the mock runtime: `call_tool` and `model_suggestions` invoked through the IPC as the
//! frontend does, `send_message` run on a fake LLM, and the events `workflow-changed` they emit.

use std::sync::{Arc, Mutex};

use agent::genai::chat::{ChatRequest, MessageContent, ToolCall};
use agent::{Assistant, LlmClient, UserMessage};
use metaagentic_lib::{commands, with_commands};
use model::{Effort, Message, Role, Store};
use serde_json::{Value, json};
use tauri::test::{
    INVOKE_KEY, MockRuntime, get_ipc_response, mock_builder, mock_context, noop_assets,
};
use tauri::webview::InvokeRequest;
use tauri::{App, Listener, WebviewWindow, WebviewWindowBuilder};
use tempfile::TempDir;

/// The app on the mock runtime with its store in a temporary folder, and the payloads of the events
/// `workflow-changed` it emits.
struct MockApp {
    _root: TempDir,
    store: Store,
    app: App<MockRuntime>,
    window: WebviewWindow<MockRuntime>,
    events: Arc<Mutex<Vec<Value>>>,
}

impl MockApp {
    fn new() -> Self {
        let root = tempfile::tempdir().unwrap();
        let store = Store::open(root.path()).unwrap();
        let app = with_commands(mock_builder(), store.clone())
            .build(mock_context(noop_assets()))
            .unwrap();
        let window = WebviewWindowBuilder::new(&app, "main", Default::default())
            .build()
            .unwrap();
        let events: Arc<Mutex<Vec<Value>>> = Arc::default();
        let recorded = events.clone();
        app.listen_any("workflow-changed", move |event| {
            recorded
                .lock()
                .unwrap()
                .push(serde_json::from_str(event.payload()).unwrap());
        });
        Self {
            _root: root,
            store,
            app,
            window,
            events,
        }
    }

    /// The result of the command `command` invoked with `args`, as the frontend gets it.
    fn invoke(&self, command: &str, args: Value) -> Result<Value, Value> {
        let request = InvokeRequest {
            cmd: command.into(),
            callback: tauri::ipc::CallbackFn(0),
            error: tauri::ipc::CallbackFn(1),
            url: if cfg!(windows) {
                "http://tauri.localhost"
            } else {
                "tauri://localhost"
            }
            .parse()
            .unwrap(),
            body: tauri::ipc::InvokeBody::Json(args),
            headers: Default::default(),
            invoke_key: INVOKE_KEY.to_string(),
        };
        get_ipc_response(&self.window, request).map(|body| body.deserialize::<Value>().unwrap())
    }

    fn call_tool(&self, name: &str, args: Value) -> Result<Value, Value> {
        self.invoke("call_tool", json!({"name": name, "args": args}))
    }

    /// The events emitted since the last call.
    fn take_events(&self) -> Vec<Value> {
        std::mem::take(&mut *self.events.lock().unwrap())
    }

    /// The ids of a new workspace "Dev" and of its new workflow "TDD", with their events taken.
    fn workflow(&self) -> (String, String) {
        let id =
            |created: Result<Value, Value>| created.unwrap()["id"].as_str().unwrap().to_string();
        let workspace = id(self.call_tool("create_workspace", json!({"name": "Dev"})));
        let workflow = id(self.call_tool(
            "create_workflow",
            json!({"workspace": workspace, "name": "TDD"}),
        ));
        self.take_events();
        (workspace, workflow)
    }

    /// The new messages of `send_message` on `llm`, with the model "test-model".
    fn send_message(
        &self,
        llm: FakeLlm,
        workspace: &str,
        workflow: &str,
        text: &str,
    ) -> Vec<Message> {
        let assistant = Assistant::new(llm, |name| {
            (name == "METAAGENTIC_MODEL").then(|| "test-model".to_string())
        });
        let message = UserMessage {
            workspace: workspace.to_string(),
            workflow: workflow.to_string(),
            text: text.to_string(),
            selection: None,
        };
        tauri::async_runtime::block_on(commands::send_message(
            &self.store,
            self.app.handle(),
            &assistant,
            &message,
        ))
        .unwrap()
    }
}

/// An LLM that gives the answer of `answer` for the round number (from 0).
struct FakeLlm {
    answer: Box<dyn Fn(usize) -> MessageContent + Send + Sync>,
    rounds: Mutex<usize>,
}

impl FakeLlm {
    fn new(answer: impl Fn(usize) -> MessageContent + Send + Sync + 'static) -> Self {
        Self {
            answer: Box::new(answer),
            rounds: Mutex::new(0),
        }
    }
}

impl LlmClient for FakeLlm {
    async fn chat(
        &self,
        _model: &str,
        _request: ChatRequest,
        _effort: Option<Effort>,
    ) -> Result<MessageContent, String> {
        let mut rounds = self.rounds.lock().unwrap();
        *rounds += 1;
        Ok((self.answer)(*rounds - 1))
    }
}

fn message(role: Role, text: &str) -> Message {
    Message {
        role,
        text: text.to_string(),
    }
}

#[test]
fn call_tool_create_workspace_returns_the_workspace_and_emits_its_id() {
    let app = MockApp::new();

    let result = app.call_tool("create_workspace", json!({"name": "Dev"}));

    assert_eq!(result, Ok(json!({"id": "dev", "name": "Dev"})));
    assert_eq!(
        app.take_events(),
        vec![json!({"workspace": "dev", "workflow": ""})]
    );
}

#[test]
fn call_tool_create_workflow_returns_the_workflow_and_emits_its_ids() {
    let app = MockApp::new();
    app.call_tool("create_workspace", json!({"name": "Dev"}))
        .unwrap();
    app.take_events();

    let workflow = app
        .call_tool(
            "create_workflow",
            json!({"workspace": "dev", "name": "TDD"}),
        )
        .unwrap();

    assert_eq!(workflow["id"], "tdd");
    assert_eq!(workflow["name"], "TDD");
    assert_eq!(
        app.take_events(),
        vec![json!({"workspace": "dev", "workflow": "tdd"})]
    );
}

#[test]
fn call_tool_add_state_emits_the_ids_of_its_arguments() {
    let app = MockApp::new();
    let (workspace, workflow) = app.workflow();

    let state = app
        .call_tool(
            "add_state",
            json!({"workspace": workspace, "workflow": workflow, "kind": "agent", "name": "Writer"}),
        )
        .unwrap();

    assert_eq!(state["name"], "Writer");
    assert_eq!(
        app.take_events(),
        vec![json!({"workspace": workspace, "workflow": workflow})]
    );
}

#[test]
fn call_tool_with_an_empty_name_fails_with_the_tool_error_and_emits_nothing() {
    let app = MockApp::new();

    let result = app.call_tool("create_workspace", json!({"name": ""}));

    assert_eq!(result, Err(json!("The name is required.")));
    assert_eq!(app.take_events(), Vec::<Value>::new());
}

#[test]
fn call_tool_of_a_tool_that_only_reads_emits_nothing() {
    let app = MockApp::new();
    let (workspace, workflow) = app.workflow();

    let workspaces = app.call_tool("list_workspaces", json!({})).unwrap();
    app.call_tool(
        "get_workflow",
        json!({"workspace": workspace, "workflow": workflow}),
    )
    .unwrap();
    app.call_tool("dependency_graph", json!({})).unwrap();

    assert_eq!(workspaces[0]["id"], "dev");
    assert_eq!(app.take_events(), Vec::<Value>::new());
}

#[test]
fn call_tool_write_python_tools_emits_the_workflow_and_reading_them_emits_nothing() {
    let app = MockApp::new();
    let (workspace, workflow) = app.workflow();
    let flow = json!({"workspace": workspace, "workflow": workflow});

    app.call_tool("read_python_tools", flow.clone()).unwrap();
    app.call_tool("list_python_tools", flow.clone()).unwrap();
    assert_eq!(app.take_events(), Vec::<Value>::new());

    app.call_tool(
        "write_python_tools",
        json!({"workspace": workspace, "workflow": workflow, "text": "def a():\n    pass\n"}),
    )
    .unwrap();
    assert_eq!(
        app.take_events(),
        vec![json!({"workspace": workspace, "workflow": workflow})]
    );
}

#[test]
fn send_message_with_a_tool_that_adds_a_state_returns_the_new_messages_and_emits_one_event() {
    let app = MockApp::new();
    let (workspace, workflow) = app.workflow();
    let arguments =
        json!({"workspace": workspace, "workflow": workflow, "kind": "agent", "name": "Writer"});
    let llm = FakeLlm::new(move |round| match round {
        0 => MessageContent::from_tool_calls(vec![ToolCall {
            call_id: "call-1".to_string(),
            fn_name: "add_state".to_string(),
            fn_arguments: arguments.clone(),
            thought_signatures: None,
        }]),
        _ => MessageContent::from_text("I added the agent Writer."),
    });

    let messages = app.send_message(llm, &workspace, &workflow, "Add a writer");

    assert_eq!(
        messages,
        vec![
            message(Role::User, "Add a writer"),
            message(Role::Assistant, "I added the agent Writer."),
        ]
    );
    assert_eq!(
        app.take_events(),
        vec![json!({"workspace": workspace, "workflow": workflow})]
    );
}

#[test]
fn send_message_with_a_text_answer_returns_the_new_messages_and_emits_nothing() {
    let app = MockApp::new();
    let (workspace, workflow) = app.workflow();
    let llm = FakeLlm::new(|_| MessageContent::from_text("Hello."));

    let messages = app.send_message(llm, &workspace, &workflow, "Hi");

    assert_eq!(
        messages,
        vec![
            message(Role::User, "Hi"),
            message(Role::Assistant, "Hello.")
        ]
    );
    assert_eq!(app.take_events(), Vec::<Value>::new());
}

#[test]
fn model_suggestions_are_the_list_of_the_agent_settings() {
    let suggestions = commands::model_suggestions(|name| {
        (name == "METAAGENTIC_MODELS").then(|| "claude-opus-5-5, qwen3:8b".to_string())
    });

    assert_eq!(suggestions, vec!["claude-opus-5-5", "qwen3:8b"]);
}
