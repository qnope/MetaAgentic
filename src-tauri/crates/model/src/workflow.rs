//! The data of a workspace and of a workflow, as written in their JSON files.

use serde::ser::SerializeStruct;
use serde::{Deserialize, Serialize, Serializer};

use crate::effort::Effort;
use crate::io::{Input, Output, StepResult, WorkflowOutput};
use crate::script::ScriptLanguage;

/// A folder of workflows. Its id is the name of its folder; its name is free text.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Workspace {
    pub id: String,
    pub name: String,
}

/// The root node of a graph of states: its top level holds one Initial step and at least one Final step.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Workflow {
    /// Stable slug: the name of its file, kept on a rename.
    pub id: String,
    pub name: String,
    /// Time of the last change, in milliseconds since the Unix epoch.
    pub updated: u64,
    pub settings: WorkflowSettings,
    /// The states of the top level.
    pub states: Vec<State>,
    /// The chat with the assistant that edits this workflow.
    pub messages: Vec<Message>,
    /// The outputs exposed to the workflows that run this one as a sub-workflow. Absent in older files.
    #[serde(default)]
    pub outputs: Vec<WorkflowOutput>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct WorkflowSettings {
    /// The model given to each new agent state.
    pub default_model: String,
    pub max_iterations: u32,
    pub mode: Mode,
    /// The effort of each agent state that has none of its own; absent in older files.
    #[serde(default)]
    pub default_effort: Option<Effort>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Mode {
    Sequential,
    Parallel,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum StateKind {
    Initial,
    Agent,
    /// A plain box with no model, that holds a level; `tool` in older files.
    #[serde(alias = "tool")]
    Box,
    Human,
    Subworkflow,
    /// Runs a script; its exit code chooses the next transition.
    Script,
    Final,
}

/// A step of a level. A state with children is a box that holds a level of its own.
#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct State {
    /// Unique in the whole workflow, at every depth.
    pub id: String,
    pub name: String,
    pub kind: StateKind,
    /// Relative to the box of the parent state, or to the canvas for the top level.
    pub position: Position,
    pub model: Option<String>,
    /// The reasoning effort; none uses the default effort of the workflow. Absent in older files.
    #[serde(default)]
    pub effort: Option<Effort>,
    /// The tools the agent may use.
    pub tools: Vec<String>,
    pub max_turns: Option<u32>,
    /// The system prompt.
    pub prompt: String,
    /// The workflow that a sub-workflow state runs.
    pub subworkflow: Option<WorkflowRef>,
    /// The outgoing transitions, each to a sibling.
    pub transitions: Vec<Transition>,
    /// The level inside this state: its Initial step, its other states and its Final steps.
    pub children: Vec<State>,
    /// A collapsed box is drawn as a simple node.
    pub collapsed: bool,
    /// For an agent state: the tool call, such as `tdd_progress("ready")`, whose items each open
    /// a branch; for a sub-workflow state or a box: whose items each open a child run. Absent in older files.
    #[serde(default)]
    pub foreach: Option<String>,
    /// For a state with a `foreach`: each child run works in its own git worktree. Absent in older files.
    #[serde(default)]
    pub worktree: bool,
    /// The outputs of other states that this state consumes. Absent in older files.
    #[serde(default)]
    pub inputs: Vec<Input>,
    /// What this state produces. Absent in older files.
    #[serde(default)]
    pub outputs: Vec<Output>,
    /// For a state with a `foreach`: the most child runs open at once; none for no limit. Absent in older files.
    #[serde(default)]
    pub max_parallel: Option<u32>,
    /// For a Final step: how the run that reaches it ends; `done` in older files. Written for a Final step only.
    #[serde(default)]
    pub result: StepResult,
    /// For a script step: its language. Absent in older files.
    #[serde(default)]
    pub language: Option<ScriptLanguage>,
    /// For a script step: its script. Absent in older files.
    #[serde(default)]
    pub script: String,
}

/// The fields of a state in its file, in this order; `result` only for a Final step, so that saving a state that
/// is not Final writes it as it was; likewise `language` and `script` for a script step only.
impl Serialize for State {
    fn serialize<S: Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        let is_final = self.kind == StateKind::Final;
        let is_script = self.kind == StateKind::Script;
        let length = 18 + usize::from(is_final) + 2 * usize::from(is_script);
        let mut state = serializer.serialize_struct("State", length)?;
        state.serialize_field("id", &self.id)?;
        state.serialize_field("name", &self.name)?;
        state.serialize_field("kind", &self.kind)?;
        state.serialize_field("position", &self.position)?;
        state.serialize_field("model", &self.model)?;
        state.serialize_field("effort", &self.effort)?;
        state.serialize_field("tools", &self.tools)?;
        state.serialize_field("max_turns", &self.max_turns)?;
        state.serialize_field("prompt", &self.prompt)?;
        state.serialize_field("subworkflow", &self.subworkflow)?;
        state.serialize_field("transitions", &self.transitions)?;
        state.serialize_field("children", &self.children)?;
        state.serialize_field("collapsed", &self.collapsed)?;
        state.serialize_field("foreach", &self.foreach)?;
        state.serialize_field("worktree", &self.worktree)?;
        state.serialize_field("inputs", &self.inputs)?;
        state.serialize_field("outputs", &self.outputs)?;
        state.serialize_field("max_parallel", &self.max_parallel)?;
        if is_final {
            state.serialize_field("result", &self.result)?;
        } else {
            state.skip_field("result")?;
        }
        if is_script {
            state.serialize_field("language", &self.language)?;
            state.serialize_field("script", &self.script)?;
        } else {
            state.skip_field("language")?;
            state.skip_field("script")?;
        }
        state.end()
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct Position {
    pub x: f64,
    pub y: f64,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Transition {
    /// Empty for the transition of an Initial step.
    pub event: String,
    /// The id of a sibling of the source state.
    pub target: String,
    /// The guard condition, empty when there is none.
    pub cond: String,
}

/// A workflow of any workspace, by ids.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct WorkflowRef {
    pub workspace: String,
    pub workflow: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Message {
    pub role: Role,
    pub text: String,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Role {
    User,
    Assistant,
    /// The error of the assistant, kept in the chat.
    Error,
}
