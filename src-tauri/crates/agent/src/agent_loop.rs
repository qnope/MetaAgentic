//! The loop of the assistant: one user message sent to the LLM with the open workflow, the selected element,
//! the rules of levels and every tool; the tool calls run through the tools library until the LLM answers
//! with text alone; the user message and the answer saved in the chat messages of the workflow.

use genai::chat::{ChatMessage, ChatRequest, Tool, ToolCall, ToolResponse};
use model::{Effort, Message, Role, State, Store, Workflow};
use serde::Deserialize;
use tools::registry;

use crate::config::{assistant_effort, assistant_model};
use crate::llm::LlmClient;

/// The rounds of tool calls allowed in one answer.
const MAX_ROUNDS: usize = 25;

const TOO_MANY_TOOL_CALLS: &str = "Stopped: too many tool calls in one answer.";

/// The tools that only read: a call of any other tool that succeeds changes data.
const READ_ONLY_TOOLS: [&str; 5] = [
    "list_workspaces",
    "get_workflow",
    "dependency_graph",
    "read_python_tools",
    "list_python_tools",
];

/// The element selected in the UI, as it sends it: `{type: "state", id}` or `{type: "transition", from, idx}`.
#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
#[serde(tag = "type", rename_all = "lowercase")]
pub enum Selection {
    State {
        id: String,
    },
    /// The transition number `idx` (from 0) of the state `from`.
    Transition {
        from: String,
        idx: usize,
    },
}

/// A message of the user to the assistant about one workflow.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct UserMessage {
    pub workspace: String,
    pub workflow: String,
    pub text: String,
    /// None when the request targets the whole workflow.
    pub selection: Option<Selection>,
}

/// What a message to the assistant gives.
#[derive(Debug, Clone, PartialEq)]
pub struct Reply {
    /// The messages appended to the chat: the user message, then the answer or the error.
    pub messages: Vec<Message>,
    /// Whether a tool call changed a workspace or a workflow.
    pub tools_changed_data: bool,
}

/// The chat assistant: an LLM, and the model and the reasoning effort chosen in the environment.
pub struct Assistant<L> {
    llm: L,
    model: Result<String, String>,
    effort: Result<Option<Effort>, String>,
}

impl<L: LlmClient> Assistant<L> {
    /// The assistant on `llm` with the model of `METAAGENTIC_MODEL` and the effort of `METAAGENTIC_EFFORT`,
    /// read by `lookup` (as `|name| std::env::var(name).ok()` does).
    pub fn new(llm: L, lookup: impl Fn(&str) -> Option<String>) -> Self {
        Self {
            llm,
            model: assistant_model(&lookup),
            effort: assistant_effort(&lookup),
        }
    }

    /// Sends `message` to the LLM, runs its tool calls, and appends the user message and the answer, or the
    /// error, to the chat messages of the workflow. The error is that of a workflow that cannot be read or saved.
    pub async fn send_message(
        &self,
        store: &Store,
        message: &UserMessage,
    ) -> Result<Reply, String> {
        let workflow = store
            .load_workflow(&message.workspace, &message.workflow)
            .map_err(|error| error.to_string())?;
        let mut tools_changed_data = false;
        let answer = match (&self.model, &self.effort) {
            (Err(error), _) | (_, Err(error)) => chat_message(Role::Error, error),
            (Ok(model), Ok(effort)) => {
                let request = first_request(&workflow, message);
                match self
                    .answer(store, model, *effort, request, &mut tools_changed_data)
                    .await
                {
                    Ok(text) => chat_message(Role::Assistant, &text),
                    Err(error) => chat_message(Role::Error, &error),
                }
            }
        };
        let messages = vec![chat_message(Role::User, &message.text), answer];
        append_messages(store, message, &messages)?;
        Ok(Reply {
            messages,
            tools_changed_data,
        })
    }

    /// The text of the LLM once it calls no more tools, after running its tool calls for at most `MAX_ROUNDS`
    /// rounds, each with `effort`; the error of the LLM.
    async fn answer(
        &self,
        store: &Store,
        model: &str,
        effort: Option<Effort>,
        mut request: ChatRequest,
        tools_changed_data: &mut bool,
    ) -> Result<String, String> {
        for _ in 0..MAX_ROUNDS {
            let content = self.llm.chat(model, request.clone(), effort).await?;
            let calls: Vec<ToolCall> = content.tool_calls().into_iter().cloned().collect();
            if calls.is_empty() {
                return Ok(content.joined_texts().unwrap_or_default());
            }
            let responses: Vec<ToolResponse> = calls
                .iter()
                .map(|call| run_tool(store, call, tools_changed_data))
                .collect();
            request = request
                .append_message(ChatMessage::assistant(content))
                .append_message(responses);
        }
        Ok(TOO_MANY_TOOL_CALLS.to_string())
    }
}

/// The tool of `call` run through the tools library: its JSON result, or its error, for the LLM.
fn run_tool(store: &Store, call: &ToolCall, tools_changed_data: &mut bool) -> ToolResponse {
    let content = match registry::call(store, &call.fn_name, &call.fn_arguments) {
        Ok(result) => {
            if !READ_ONLY_TOOLS.contains(&call.fn_name.as_str()) {
                *tools_changed_data = true;
            }
            result.to_string()
        }
        Err(error) => format!("Error: {error}"),
    };
    ToolResponse::new(call.call_id.clone(), content)
}

/// The first request of a user message: the system prompt, every tool, the former chat and the message.
fn first_request(workflow: &Workflow, message: &UserMessage) -> ChatRequest {
    let history = workflow
        .messages
        .iter()
        .filter_map(|former| match former.role {
            Role::User => Some(ChatMessage::user(former.text.as_str())),
            Role::Assistant => Some(ChatMessage::assistant(former.text.as_str())),
            Role::Error => None,
        });
    let tools = registry::definitions().into_iter().map(|definition| {
        Tool::new(definition.name)
            .with_description(definition.description)
            .with_schema(definition.schema)
    });
    ChatRequest::new(history.collect())
        .append_message(ChatMessage::user(message.text.as_str()))
        .with_system(system_prompt(workflow, message))
        .with_tools(tools)
}

fn system_prompt(workflow: &Workflow, message: &UserMessage) -> String {
    let without_chat = Workflow {
        messages: Vec::new(),
        ..workflow.clone()
    };
    let json = serde_json::to_string_pretty(&without_chat).unwrap_or_default();
    format!(
        "You are the assistant of MetaAgentic. You build and change the workflow below for the user. You never \
edit a file: every change goes through a call of a tool.

The open workflow is \"{name}\": workspace id \"{workspace}\", workflow id \"{workflow_id}\". Its JSON, without \
its chat:
{json}

Rules of levels:
- The top level of the workflow, and the inside of every state that has children, is a level.
- A level has exactly one Initial step; its only transition targets the first step of the level.
- A level has at least one Final step.
- A transition links two siblings only: two states of the same level.
- A state id is unique in the workflow, at all depths.

Python tools: the Python tools of the workflow live in its tools file \"{workflow_id}.py\", next to its JSON file \
in the folder of the workspace. Each public top-level function, with a docstring and typed parameters, is a \
tool. Manage them with read_python_tools, write_python_tools (it writes the whole text: read it first to keep \
the other functions) and list_python_tools; then give a tool to an agent or tool state by adding its name to the \
tools of the state with update_state.

Selection: {selection}

When you name a state in your answers, write its id as {{{{state-id}}}}, for example {{{{planner}}}}: the chat \
shows it as the name of the state. Answer in a few sentences once the work is done.",
        name = workflow.name,
        workspace = message.workspace,
        workflow_id = workflow.id,
        selection = describe_selection(workflow, message.selection.as_ref()),
    )
}

fn describe_selection(workflow: &Workflow, selection: Option<&Selection>) -> String {
    const WHOLE_WORKFLOW: &str =
        "nothing is selected; the requests of the user target the whole workflow.";
    match selection {
        None => WHOLE_WORKFLOW.to_string(),
        Some(Selection::State { id }) => match find_state(&workflow.states, id) {
            Some(state) => format!(
                "the state {{{{{id}}}}} (\"{}\", kind {:?}); the requests of the user target this state.",
                state.name, state.kind
            ),
            None => WHOLE_WORKFLOW.to_string(),
        },
        Some(Selection::Transition { from, idx }) => {
            match find_state(&workflow.states, from).and_then(|state| state.transitions.get(*idx)) {
                Some(transition) => {
                    let condition = match transition.cond.as_str() {
                        "" => String::new(),
                        cond => format!(" when \"{cond}\""),
                    };
                    format!(
                        "the transition number {idx} of {{{{{from}}}}}, event \"{}\", from {{{{{from}}}}} to \
{{{{{}}}}}{condition}; the requests of the user target this transition.",
                        transition.event, transition.target
                    )
                }
                None => WHOLE_WORKFLOW.to_string(),
            }
        }
    }
}

/// The state `id` among `states` and their descendants.
fn find_state<'a>(states: &'a [State], id: &str) -> Option<&'a State> {
    states.iter().find_map(|state| {
        if state.id == id {
            Some(state)
        } else {
            find_state(&state.children, id)
        }
    })
}

fn chat_message(role: Role, text: &str) -> Message {
    Message {
        role,
        text: text.to_string(),
    }
}

/// `messages` appended to the chat of the workflow of `message`, read again since the tools may have changed
/// it; nothing is saved when a tool deleted the workflow.
fn append_messages(
    store: &Store,
    message: &UserMessage,
    messages: &[Message],
) -> Result<(), String> {
    if !store
        .workflow_file(&message.workspace, &message.workflow)
        .exists()
    {
        return Ok(());
    }
    let mut workflow = store
        .load_workflow(&message.workspace, &message.workflow)
        .map_err(|error| error.to_string())?;
    workflow.messages.extend_from_slice(messages);
    store
        .save_workflow(&message.workspace, &workflow)
        .map_err(|error| error.to_string())
}
