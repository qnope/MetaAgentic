//! The LLM settings of the assistant, read from the environment: `METAAGENTIC_MODEL` names the model of the
//! assistant, `METAAGENTIC_MODELS` the model suggestions of the model fields. Each function takes `lookup`,
//! which reads a variable of the environment as `|name| std::env::var(name).ok()` does.

const MODEL_VARIABLE: &str = "METAAGENTIC_MODEL";
const MODELS_VARIABLE: &str = "METAAGENTIC_MODELS";

/// The error shown in the chat when no model is set.
pub const MISSING_MODEL: &str = "Set METAAGENTIC_MODEL to choose the model of the assistant.";

/// Common models of Anthropic, OpenAI, Gemini and Ollama, suggested when `METAAGENTIC_MODELS` is unset.
const DEFAULT_SUGGESTIONS: &[&str] = &[
    "claude-opus-5-5",
    "claude-sonnet-5-5",
    "claude-haiku-5-5",
    "gpt-6.1-sol",
    "gpt-6-luna",
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
    "gemma4:e2b",
    "qwen3:8b",
];

/// The model of the assistant, or the error to show in the chat when `METAAGENTIC_MODEL` is unset or empty.
pub fn assistant_model(lookup: impl Fn(&str) -> Option<String>) -> Result<String, String> {
    lookup(MODEL_VARIABLE)
        .map(|model| model.trim().to_string())
        .filter(|model| !model.is_empty())
        .ok_or_else(|| MISSING_MODEL.to_string())
}

/// The names of the comma-separated list `METAAGENTIC_MODELS`, trimmed, or the built-in list when it is unset.
pub fn model_suggestions(lookup: impl Fn(&str) -> Option<String>) -> Vec<String> {
    match lookup(MODELS_VARIABLE) {
        Some(list) => list
            .split(',')
            .map(str::trim)
            .filter(|model| !model.is_empty())
            .map(str::to_string)
            .collect(),
        None => DEFAULT_SUGGESTIONS
            .iter()
            .map(|model| model.to_string())
            .collect(),
    }
}
