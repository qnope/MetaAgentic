//! Workflow data model of MetaAgentic and its JSON storage.

pub mod store;
pub mod workflow;

pub use store::{Loaded, LoadedWorkspace, Store, StoreError, root_folder};
pub use workflow::{
    Message, Mode, Position, Role, State, StateKind, Transition, Workflow, WorkflowRef,
    WorkflowSettings, Workspace,
};
