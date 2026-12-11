//! The inputs and outputs of a step, the result of a Final step and the outputs of a whole workflow.

use serde::{Deserialize, Serialize};

/// What a step produces: a value written with `run_output`, or a file or a series of files at a path chosen by the user.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Output {
    /// Unique among the outputs of its state.
    pub name: String,
    pub kind: OutputKind,
    /// The type of a value output; none for a file output.
    #[serde(rename = "type", default, skip_serializing_if = "Option::is_none")]
    pub value_type: Option<ValueType>,
    /// The path of a file output, with `~`, `{run}` and `{item}`; none for a value output.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub path: Option<String>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum OutputKind {
    Value,
    File,
    /// A series of numbered files: the path contains `{N}`.
    Files,
}

/// The type of a value output.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum ValueType {
    Text,
    Json,
    List,
}

impl ValueType {
    pub const NAMES: [&'static str; 3] = ["text", "json", "list"];

    /// The type of the name `text`, `json` or `list`.
    pub fn from_name(name: &str) -> Option<Self> {
        match name {
            "text" => Some(Self::Text),
            "json" => Some(Self::Json),
            "list" => Some(Self::List),
            _ => None,
        }
    }
}

/// What a step consumes: an output of an earlier step, maybe under a condition.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Input {
    /// Unique among the inputs of its state.
    pub name: String,
    /// `<state id>.<output name>`: an output of another state, or of the sub-workflow of a sub-workflow state.
    pub from: String,
    /// The condition under which the step may start, such as `ready(item)`; empty for none.
    #[serde(default)]
    pub cond: String,
}

/// How a run that reaches a Final step ends.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum StepResult {
    #[default]
    Done,
    Failed,
}

/// An output that a workflow exposes to the workflows that run it as a sub-workflow.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct WorkflowOutput {
    pub name: String,
    /// `<state id>.<output name>`: an output of a state of the workflow.
    pub from: String,
}
