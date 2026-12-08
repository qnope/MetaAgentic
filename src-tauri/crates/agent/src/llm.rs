//! The LLM behind a trait, so that the tests use a fake LLM: the app uses genai, which picks the provider from
//! the model name and reads its standard key (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, ...).

use std::future::Future;

use genai::Client;
use genai::chat::{ChatRequest, MessageContent};

/// A chat model that answers a request with text, tool calls or both.
pub trait LlmClient {
    /// The answer of `model` to `request`, or the error text (missing key, network...).
    fn chat(
        &self,
        model: &str,
        request: ChatRequest,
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
    async fn chat(&self, model: &str, request: ChatRequest) -> Result<MessageContent, String> {
        self.client
            .exec_chat(model, request, None)
            .await
            .map(|response| response.content)
            .map_err(|error| error.to_string())
    }
}
