use std::sync::{Arc, Mutex};

use agent::genai::adapter::AdapterKind;
use agent::genai::chat::{ChatRequest, ChatRole, MessageContent, ToolCall};
use agent::{
    Assistant, LlmClient, Reply, Selection, UserMessage, assistant_effort, assistant_model,
    model_suggestions,
};
use model::{Effort, Message, Role, Store, Workflow};
use serde_json::{Value, json};
use tempfile::TempDir;
use tools::registry::{call, definitions};

const MISSING_MODEL: &str = "Set METAAGENTIC_MODEL to choose the model of the assistant.";
const TOO_MANY_TOOL_CALLS: &str = "Stopped: too many tool calls in one answer.";

/// An environment that holds only `variables`.
fn env(variables: &[(&str, &str)]) -> impl Fn(&str) -> Option<String> + use<> {
    let variables: Vec<(String, String)> = variables
        .iter()
        .map(|(name, value)| (name.to_string(), value.to_string()))
        .collect();
    move |name| {
        variables
            .iter()
            .find(|(variable, _)| variable == name)
            .map(|(_, value)| value.clone())
    }
}

fn with_model() -> impl Fn(&str) -> Option<String> {
    env(&[("METAAGENTIC_MODEL", "test-model")])
}

/// The model, the request and the reasoning effort of each call to the fake LLM.
type Calls = Arc<Mutex<Vec<(String, ChatRequest, Option<Effort>)>>>;

/// An LLM that gives the answer of `answer` for the round number (from 0) and records every request.
struct FakeLlm {
    answer: Box<dyn Fn(usize) -> Result<MessageContent, String> + Send + Sync>,
    calls: Calls,
}

impl FakeLlm {
    fn new(
        answer: impl Fn(usize) -> Result<MessageContent, String> + Send + Sync + 'static,
    ) -> (Self, Calls) {
        let calls = Calls::default();
        (
            Self {
                answer: Box::new(answer),
                calls: calls.clone(),
            },
            calls,
        )
    }

    fn text(text: &'static str) -> (Self, Calls) {
        Self::new(move |_| Ok(MessageContent::from_text(text)))
    }
}

impl LlmClient for FakeLlm {
    async fn chat(
        &self,
        model: &str,
        request: ChatRequest,
        effort: Option<Effort>,
    ) -> Result<MessageContent, String> {
        let mut calls = self.calls.lock().unwrap();
        calls.push((model.to_string(), request, effort));
        (self.answer)(calls.len() - 1)
    }
}

fn tool_call(id: &str, name: &str, arguments: Value) -> ToolCall {
    ToolCall {
        call_id: id.to_string(),
        fn_name: name.to_string(),
        fn_arguments: arguments,
        thought_signatures: None,
    }
}

fn tool_calls(calls: Vec<ToolCall>) -> Result<MessageContent, String> {
    Ok(MessageContent::from_tool_calls(calls))
}

/// A store with the workspace "Development" and its workflow "TDD", kept while the `TempDir` lives.
fn store_with_workflow() -> (TempDir, Store, String, String) {
    let root = tempfile::tempdir().unwrap();
    let store = Store::open(root.path()).unwrap();
    let workspace =
        call(&store, "create_workspace", &json!({"name": "Development"})).unwrap()["id"]
            .as_str()
            .unwrap()
            .to_string();
    let workflow = call(
        &store,
        "create_workflow",
        &json!({"workspace": workspace, "name": "TDD"}),
    )
    .unwrap()["id"]
        .as_str()
        .unwrap()
        .to_string();
    (root, store, workspace, workflow)
}

fn message(workspace: &str, workflow: &str, text: &str, selection: Value) -> UserMessage {
    UserMessage {
        workspace: workspace.to_string(),
        workflow: workflow.to_string(),
        text: text.to_string(),
        selection: serde_json::from_value::<Option<Selection>>(selection).unwrap(),
    }
}

/// The reply of the assistant on `llm`, with a model, to `text` with no selection.
async fn send(store: &Store, llm: FakeLlm, workspace: &str, workflow: &str, text: &str) -> Reply {
    Assistant::new(llm, with_model())
        .send_message(store, &message(workspace, workflow, text, Value::Null))
        .await
        .unwrap()
}

fn user(text: &str) -> Message {
    Message {
        role: Role::User,
        text: text.to_string(),
    }
}

fn assistant(text: &str) -> Message {
    Message {
        role: Role::Assistant,
        text: text.to_string(),
    }
}

fn ids_of_states(workflow: &Workflow) -> Vec<String> {
    let mut ids = Vec::new();
    let mut levels = vec![&workflow.states];
    while let Some(states) = levels.pop() {
        for state in states {
            ids.push(state.id.clone());
            levels.push(&state.children);
        }
    }
    ids
}

// Settings

#[test]
fn the_model_is_an_error_when_metaagentic_model_is_unset() {
    assert_eq!(assistant_model(env(&[])), Err(MISSING_MODEL.to_string()));
}

#[test]
fn the_model_is_the_value_of_metaagentic_model() {
    assert_eq!(
        assistant_model(env(&[("METAAGENTIC_MODEL", "claude-sonnet-5-5")])),
        Ok("claude-sonnet-5-5".to_string())
    );
}

#[test]
fn the_suggestions_are_the_trimmed_names_of_metaagentic_models() {
    assert_eq!(
        model_suggestions(env(&[("METAAGENTIC_MODELS", "a, b ,c")])),
        vec!["a", "b", "c"]
    );
}

#[test]
fn the_suggestions_without_metaagentic_models_hold_models_of_anthropic_openai_gemini_and_ollama() {
    let suggestions = model_suggestions(env(&[]));
    let kinds: Vec<AdapterKind> = suggestions
        .iter()
        .map(|model| AdapterKind::from_model(model).unwrap())
        .collect();
    assert!(
        suggestions.iter().any(|model| model == "claude-sonnet-5-5"),
        "{suggestions:?}"
    );
    assert!(kinds.contains(&AdapterKind::Anthropic), "{suggestions:?}");
    assert!(
        kinds
            .iter()
            .any(|kind| matches!(kind, AdapterKind::OpenAI | AdapterKind::OpenAIResp)),
        "{suggestions:?}"
    );
    assert!(
        kinds
            .iter()
            .any(|kind| matches!(kind, AdapterKind::Gemini | AdapterKind::GeminiIx)),
        "{suggestions:?}"
    );
    assert!(kinds.contains(&AdapterKind::Ollama), "{suggestions:?}");
}

#[test]
fn the_effort_is_the_value_of_metaagentic_effort() {
    assert_eq!(
        assistant_effort(env(&[("METAAGENTIC_EFFORT", "high")])),
        Ok(Some(Effort::High))
    );
}

#[test]
fn the_effort_is_none_when_metaagentic_effort_is_unset_or_blank() {
    assert_eq!(assistant_effort(env(&[])), Ok(None));
    assert_eq!(
        assistant_effort(env(&[("METAAGENTIC_EFFORT", "  ")])),
        Ok(None)
    );
}

#[test]
fn an_effort_outside_the_allowed_list_is_an_error_that_lists_the_allowed_values() {
    let error = assistant_effort(env(&[("METAAGENTIC_EFFORT", "huge")])).unwrap_err();
    for allowed in ["minimal", "low", "medium", "high", "max"] {
        assert!(error.contains(allowed), "{error}");
    }
    assert!(error.contains("METAAGENTIC_EFFORT"), "{error}");
}

// The request

/// The workflow "TDD" with the agent "Writer" holding the agent "Reviewer", and the transition "done" of
/// "Writer" to "End"; returns the store and the ids.
fn nested_workflow() -> (TempDir, Store, String, String) {
    let (root, store, workspace, workflow) = store_with_workflow();
    let at = |more: Value| {
        let mut args = json!({"workspace": workspace, "workflow": workflow});
        args.as_object_mut()
            .unwrap()
            .extend(more.as_object().unwrap().clone());
        args
    };
    call(
        &store,
        "add_state",
        &at(json!({"kind": "agent", "name": "Writer"})),
    )
    .unwrap();
    call(
        &store,
        "add_state",
        &at(json!({"kind": "agent", "name": "Reviewer", "parent": "writer"})),
    )
    .unwrap();
    call(
        &store,
        "add_transition",
        &at(json!({"state": "writer", "event": "done", "target": "end"})),
    )
    .unwrap();
    (root, store, workspace, workflow)
}

async fn system_prompt_for(selection: Value) -> String {
    let (_root, store, workspace, workflow) = nested_workflow();
    let (llm, calls) = FakeLlm::text("Done.");
    Assistant::new(llm, with_model())
        .send_message(&store, &message(&workspace, &workflow, "Hello", selection))
        .await
        .unwrap();
    let calls = calls.lock().unwrap();
    calls[0].1.system.clone().unwrap()
}

#[tokio::test]
async fn the_request_goes_to_the_model_with_the_workflow_json_the_rules_and_the_user_message() {
    let (_root, store, workspace, workflow) = nested_workflow();
    let before = store.load_workflow(&workspace, &workflow).unwrap();
    let (llm, calls) = FakeLlm::text("Done.");

    send(&store, llm, &workspace, &workflow, "Add a planner").await;

    let calls = calls.lock().unwrap();
    assert_eq!(calls.len(), 1);
    let (model, request, _) = &calls[0];
    assert_eq!(model, "test-model");
    let system = request.system.clone().unwrap();
    assert!(
        system.contains(&serde_json::to_string_pretty(&before).unwrap()),
        "{system}"
    );
    assert!(
        system.contains(&workspace) && system.contains(&workflow),
        "{system}"
    );
    assert!(system.contains("exactly one Initial step"), "{system}");
    assert!(system.contains("at least one Final step"), "{system}");
    assert!(system.contains("siblings"), "{system}");
    assert!(system.contains("{{state-id}}"), "{system}");
    assert!(system.contains("whole workflow"), "{system}");
    let last = request.messages.last().unwrap();
    assert_eq!(last.role, ChatRole::User);
    assert_eq!(last.content.first_text(), Some("Add a planner"));
}

#[tokio::test]
async fn the_request_holds_every_tool_definition() {
    let (_root, store, workspace, workflow) = store_with_workflow();
    let (llm, calls) = FakeLlm::text("Done.");

    send(&store, llm, &workspace, &workflow, "Hello").await;

    let calls = calls.lock().unwrap();
    let tools = calls[0].1.tools.clone().unwrap();
    let sent: Vec<(String, Option<String>, Option<Value>)> = tools
        .into_iter()
        .map(|tool| (String::from(tool.name), tool.description, tool.schema))
        .collect();
    let expected: Vec<(String, Option<String>, Option<Value>)> = definitions()
        .into_iter()
        .map(|tool| {
            (
                tool.name.to_string(),
                Some(tool.description.to_string()),
                Some(tool.schema),
            )
        })
        .collect();
    assert_eq!(sent.len(), 17);
    assert_eq!(sent, expected);
}

#[tokio::test]
async fn the_system_prompt_names_the_selected_state_at_any_depth() {
    let system = system_prompt_for(json!({"type": "state", "id": "reviewer"})).await;
    assert!(system.contains("{{reviewer}}"), "{system}");
    assert!(!system.contains("whole workflow"), "{system}");
}

#[tokio::test]
async fn the_system_prompt_names_the_selected_transition() {
    let system = system_prompt_for(json!({"type": "transition", "from": "writer", "idx": 0})).await;
    assert!(system.contains("{{writer}}"), "{system}");
    assert!(system.contains("{{end}}"), "{system}");
    assert!(system.contains("\"done\""), "{system}");
}

#[tokio::test]
async fn the_request_holds_the_former_messages_of_the_chat() {
    let (_root, store, workspace, workflow) = store_with_workflow();
    let (first, _) = FakeLlm::text("Hi.");
    send(&store, first, &workspace, &workflow, "Hello").await;
    let (second, calls) = FakeLlm::text("Done.");

    send(&store, second, &workspace, &workflow, "Add a planner").await;

    let calls = calls.lock().unwrap();
    let messages: Vec<(ChatRole, Option<&str>)> = calls[0]
        .1
        .messages
        .iter()
        .map(|message| (message.role.clone(), message.content.first_text()))
        .collect();
    assert_eq!(
        messages,
        vec![
            (ChatRole::User, Some("Hello")),
            (ChatRole::Assistant, Some("Hi.")),
            (ChatRole::User, Some("Add a planner")),
        ]
    );
}

// The loop

#[tokio::test]
async fn tool_calls_run_through_the_tools_and_their_results_go_back_until_the_text_answer() {
    let (_root, store, workspace, workflow) = store_with_workflow();
    let (ws, wf) = (workspace.clone(), workflow.clone());
    let (llm, calls) = FakeLlm::new(move |round| match round {
        0 => tool_calls(vec![
            tool_call(
                "call-1",
                "add_state",
                json!({"workspace": ws, "workflow": wf, "kind": "agent", "name": "Planner"}),
            ),
            tool_call(
                "call-2",
                "add_state",
                json!({"workspace": ws, "workflow": wf, "kind": "agent", "name": ""}),
            ),
        ]),
        _ => Ok(MessageContent::from_text("I added {{planner}}.")),
    });

    let reply = send(&store, llm, &workspace, &workflow, "Add a planner").await;

    assert_eq!(
        reply.messages,
        vec![user("Add a planner"), assistant("I added {{planner}}.")]
    );
    assert!(reply.tools_changed_data);
    let saved = store.load_workflow(&workspace, &workflow).unwrap();
    assert!(ids_of_states(&saved).contains(&"planner".to_string()));
    let calls = calls.lock().unwrap();
    assert_eq!(calls.len(), 2);
    let second = &calls[1].1;
    let asked: Vec<String> = second
        .messages
        .iter()
        .filter(|message| message.role == ChatRole::Assistant)
        .flat_map(|message| message.content.tool_calls())
        .map(|call| call.call_id.clone())
        .collect();
    assert_eq!(asked, vec!["call-1", "call-2"]);
    let responses: Vec<(String, String)> = second
        .messages
        .iter()
        .flat_map(|message| message.content.tool_responses())
        .map(|response| (response.call_id.clone(), response.content.clone()))
        .collect();
    assert_eq!(responses.len(), 2);
    assert_eq!(responses[0].0, "call-1");
    let added: Value = serde_json::from_str(&responses[0].1).unwrap();
    assert_eq!(added["id"], "planner");
    assert_eq!(responses[1].0, "call-2");
    assert!(
        responses[1].1.contains("The name is required."),
        "{}",
        responses[1].1
    );
}

#[tokio::test]
async fn tools_that_only_read_change_no_data() {
    let (_root, store, workspace, workflow) = store_with_workflow();
    let (llm, _) = FakeLlm::new(|round| match round {
        0 => tool_calls(vec![tool_call("call-1", "list_workspaces", json!({}))]),
        _ => Ok(MessageContent::from_text("You have one workspace.")),
    });

    let reply = send(&store, llm, &workspace, &workflow, "List").await;

    assert!(!reply.tools_changed_data);
}

#[tokio::test]
async fn an_llm_that_still_calls_tools_after_25_rounds_is_stopped() {
    let (_root, store, workspace, workflow) = store_with_workflow();
    let (llm, calls) = FakeLlm::new(|round| {
        tool_calls(vec![tool_call(
            &format!("call-{round}"),
            "list_workspaces",
            json!({}),
        )])
    });

    let reply = send(&store, llm, &workspace, &workflow, "Loop").await;

    assert_eq!(calls.lock().unwrap().len(), 25);
    assert_eq!(
        reply.messages,
        vec![user("Loop"), assistant(TOO_MANY_TOOL_CALLS)]
    );
    let saved = store.load_workflow(&workspace, &workflow).unwrap();
    assert_eq!(saved.messages, reply.messages);
}

// The messages

#[tokio::test]
async fn the_user_message_and_the_answer_are_appended_to_the_workflow_file() {
    let (_root, store, workspace, workflow) = store_with_workflow();
    let (first, _) = FakeLlm::text("Hi.");
    send(&store, first, &workspace, &workflow, "Hello").await;
    let (second, _) = FakeLlm::text("Done.");

    let reply = send(&store, second, &workspace, &workflow, "Add a planner").await;

    assert_eq!(
        reply.messages,
        vec![user("Add a planner"), assistant("Done.")]
    );
    let saved = store.load_workflow(&workspace, &workflow).unwrap();
    assert_eq!(
        saved.messages,
        vec![
            user("Hello"),
            assistant("Hi."),
            user("Add a planner"),
            assistant("Done.")
        ]
    );
}

#[tokio::test]
async fn an_llm_error_keeps_the_user_message_and_appends_the_error() {
    let (_root, store, workspace, workflow) = store_with_workflow();
    let (llm, _) = FakeLlm::new(|_| Err("network down".to_string()));

    let reply = send(&store, llm, &workspace, &workflow, "Add a planner").await;

    assert_eq!(reply.messages.len(), 2);
    assert_eq!(reply.messages[0], user("Add a planner"));
    assert_eq!(reply.messages[1].role, Role::Error);
    assert!(
        reply.messages[1].text.contains("network down"),
        "{}",
        reply.messages[1].text
    );
    let saved = store.load_workflow(&workspace, &workflow).unwrap();
    assert_eq!(saved.messages, reply.messages);
}

#[tokio::test]
async fn without_metaagentic_model_the_answer_is_the_error_and_no_llm_is_called() {
    let (_root, store, workspace, workflow) = store_with_workflow();
    let (llm, calls) = FakeLlm::text("Done.");

    let reply = Assistant::new(llm, env(&[]))
        .send_message(
            &store,
            &message(&workspace, &workflow, "Add a planner", Value::Null),
        )
        .await
        .unwrap();

    assert!(calls.lock().unwrap().is_empty());
    let error = Message {
        role: Role::Error,
        text: MISSING_MODEL.to_string(),
    };
    assert_eq!(reply.messages, vec![user("Add a planner"), error]);
    let saved = store.load_workflow(&workspace, &workflow).unwrap();
    assert_eq!(saved.messages, reply.messages);
}

// The effort

fn with_model_and_effort(effort: &str) -> impl Fn(&str) -> Option<String> + use<> {
    env(&[
        ("METAAGENTIC_MODEL", "test-model"),
        ("METAAGENTIC_EFFORT", effort),
    ])
}

#[tokio::test]
async fn every_round_of_tool_calls_carries_the_effort_of_metaagentic_effort() {
    let (_root, store, workspace, workflow) = store_with_workflow();
    let (llm, calls) = FakeLlm::new(|round| match round {
        0 => tool_calls(vec![tool_call("call-1", "list_workspaces", json!({}))]),
        _ => Ok(MessageContent::from_text("Done.")),
    });

    Assistant::new(llm, with_model_and_effort("low"))
        .send_message(&store, &message(&workspace, &workflow, "List", Value::Null))
        .await
        .unwrap();

    let efforts: Vec<Option<Effort>> = calls
        .lock()
        .unwrap()
        .iter()
        .map(|(_, _, effort)| *effort)
        .collect();
    assert_eq!(efforts, vec![Some(Effort::Low), Some(Effort::Low)]);
}

#[tokio::test]
async fn without_metaagentic_effort_the_request_carries_no_effort() {
    let (_root, store, workspace, workflow) = store_with_workflow();
    let (llm, calls) = FakeLlm::text("Done.");

    send(&store, llm, &workspace, &workflow, "Hello").await;

    let calls = calls.lock().unwrap();
    assert_eq!(calls.len(), 1);
    assert_eq!(calls[0].2, None);
}

#[tokio::test]
async fn an_invalid_effort_is_an_error_in_the_chat_and_no_llm_is_called() {
    let (_root, store, workspace, workflow) = store_with_workflow();
    let (llm, calls) = FakeLlm::text("Done.");

    let reply = Assistant::new(llm, with_model_and_effort("huge"))
        .send_message(
            &store,
            &message(&workspace, &workflow, "Hello", Value::Null),
        )
        .await
        .unwrap();

    assert!(calls.lock().unwrap().is_empty());
    assert_eq!(reply.messages.len(), 2);
    assert_eq!(reply.messages[0], user("Hello"));
    assert_eq!(reply.messages[1].role, Role::Error);
    assert_eq!(
        Err(reply.messages[1].text.clone()),
        assistant_effort(env(&[("METAAGENTIC_EFFORT", "huge")]))
    );
    let saved = store.load_workflow(&workspace, &workflow).unwrap();
    assert_eq!(saved.messages, reply.messages);
}
