//! The reasoning effort asked of the LLM.

use serde::{Deserialize, Serialize};

/// How much the LLM reasons before it answers, written as a lowercase word.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Effort {
    Minimal,
    Low,
    Medium,
    High,
    Max,
}
