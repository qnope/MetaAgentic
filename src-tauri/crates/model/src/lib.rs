//! Workflow data model of MetaAgentic and its JSON storage.

pub mod effort;
pub mod io;
pub mod script;
pub mod store;
pub mod workflow;

pub use effort::Effort;
pub use io::{Input, Output, OutputKind, StepResult, ValueType, WorkflowOutput};
pub use script::ScriptLanguage;
pub use store::{Loaded, LoadedWorkspace, Store, StoreError, root_folder};
pub use workflow::{
    Message, Mode, Position, Role, State, StateKind, Transition, Workflow, WorkflowRef,
    WorkflowSettings, Workspace,
};
