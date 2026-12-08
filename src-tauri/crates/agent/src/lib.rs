//! Chat assistant of MetaAgentic: the LLM loop that edits a workflow through the tools library, with its LLM
//! settings read from environment variables.

pub mod agent_loop;
pub mod config;
pub mod llm;

pub use genai;

pub use agent_loop::{Assistant, Reply, Selection, UserMessage};
pub use config::{MISSING_MODEL, assistant_effort, assistant_model, model_suggestions};
pub use llm::{GenaiClient, LlmClient};
