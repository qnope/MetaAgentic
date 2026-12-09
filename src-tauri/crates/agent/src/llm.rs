//! The LLM behind a trait, so that the tests use a fake LLM: the app uses genai, which picks the provider from
//! the model name and reads its standard key (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, ...).

use std::future::Future;

use genai::Client;
use genai::chat::{ChatOptions, ChatRequest, MessageContent, ReasoningEffort};
use model::Effort;

/// A chat model that answers a request with text, tool calls or both.
pub trait LlmClient {
    /// The answer of `model` to `request`, reasoning with `effort` when it is given (the default of the model
    /// otherwise), or the error text (missing key, network...).
    fn chat(
        &self,
        model: &str,
        request: ChatRequest,
        effort: Option<Effort>,
    ) -> impl Future<Output = Result<MessageContent, String>> + Send;
}

/// The LLM of every provider, through genai.
#[derive(Debug, Clone)]
pub struct GenaiClient {
    client: Client,
}

impl GenaiClient {
    pub fn new() -> Result<Self, String> {
        Client::new()
            .map(|client| Self { client })
            .map_err(|error| error.to_string())
    }
}

impl LlmClient for GenaiClient {
    async fn chat(
        &self,
        model: &str,
        request: ChatRequest,
        effort: Option<Effort>,
    ) -> Result<MessageContent, String> {
        let options = effort
            .map(|effort| ChatOptions::default().with_reasoning_effort(reasoning_effort(effort)));
        self.client
            .exec_chat(model, request, options.as_ref())
            .await
            .map(|response| response.content)
            .map_err(|error| error.to_string())
    }
}

/// The reasoning effort of genai for `effort`: `max` is the highest one of genai.
fn reasoning_effort(effort: Effort) -> ReasoningEffort {
    match effort {
        Effort::Minimal => ReasoningEffort::Minimal,
        Effort::Low => ReasoningEffort::Low,
        Effort::Medium => ReasoningEffort::Medium,
        Effort::High => ReasoningEffort::High,
        Effort::Max => ReasoningEffort::Max,
    }
}
