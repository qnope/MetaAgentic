//! The references between workflows: a sub-workflow state references a workflow of any workspace by ids, so
//! renames keep them. The `dependency_graph` tool, the cycle check of a new reference and the `Used by` guards
//! of the delete tools.

use std::collections::VecDeque;

use model::{Loaded, State, StateKind, Store, Workflow, WorkflowRef};
use serde::Serialize;
use serde_json::json;

use crate::levels::all_states;
use crate::{ToolResult, to_json};

/// A sub-workflow state of the workflow `from` that runs the workflow `to`.
#[derive(Debug, Clone, PartialEq, Serialize)]
struct Edge {
    from: WorkflowRef,
    to: WorkflowRef,
    /// The name of the sub-workflow state.
    state: String,
}

/// Every workflow as a node `{id, name, workspace_id, workspace_name}` and one edge `{from, to, state}` per
/// sub-workflow state at any depth.
pub fn dependency_graph(store: &Store) -> ToolResult {
    let loaded = store.load();
    let nodes: Vec<_> = loaded
        .workspaces
        .iter()
        .flat_map(|loaded| {
            loaded.workflows.iter().map(|workflow| {
                json!({
                    "id": workflow.id,
                    "name": workflow.name,
                    "workspace_id": loaded.workspace.id,
                    "workspace_name": loaded.workspace.name,
                })
            })
        })
        .collect();
    Ok(json!({"nodes": nodes, "edges": to_json(&all_edges(&loaded))?}))
}

/// The error of a reference of the sub-workflow state `state` of `workflow`, about to be saved in
/// `workspace_id`, that would close a cycle of references.
pub(crate) fn check_cycle(
    store: &Store,
    workspace_id: &str,
    workflow: &Workflow,
    state: &State,
) -> Result<(), String> {
    let Some(target) = reference_of(state) else {
        return Ok(());
    };
    let source = workflow_ref(workspace_id, &workflow.id);
    let loaded = store.load();
    let mut edges: Vec<Edge> = all_edges(&loaded)
        .into_iter()
        .filter(|edge| edge.from != source)
        .collect();
    edges.extend(edges_of(&source, workflow));
    match path(&edges, target, &source) {
        Some(mut cycle) => {
            cycle.push(target.clone());
            let names: Vec<String> = cycle.iter().map(|flow| full_name(&loaded, flow)).collect();
            Err(format!(
                "This reference creates a cycle: {}.",
                names.join(" → ")
            ))
        }
        None => Ok(()),
    }
}

/// The error `Used by: ...` when a workflow that `used` accepts is referenced from a workflow that `user`
/// accepts.
pub(crate) fn check_unused(
    store: &Store,
    used: impl Fn(&WorkflowRef) -> bool,
    user: impl Fn(&WorkflowRef) -> bool,
) -> Result<(), String> {
    let loaded = store.load();
    let mut users: Vec<String> = Vec::new();
    for edge in all_edges(&loaded) {
        let name = full_name(&loaded, &edge.from);
        if used(&edge.to) && user(&edge.from) && !users.contains(&name) {
            users.push(name);
        }
    }
    if users.is_empty() {
        return Ok(());
    }
    Err(format!("Used by: {}", users.join(", ")))
}

/// Every workflow that runs `workflow` as a sub-workflow, at any depth: the nearest ones first.
pub(crate) fn runners_of(store: &Store, workflow: &WorkflowRef) -> Vec<WorkflowRef> {
    let edges = all_edges(&store.load());
    let mut runners: Vec<WorkflowRef> = Vec::new();
    let mut queue = VecDeque::from([workflow.clone()]);
    while let Some(run) = queue.pop_front() {
        for edge in edges.iter().filter(|edge| edge.to == run) {
            if &edge.from != workflow && !runners.contains(&edge.from) {
                runners.push(edge.from.clone());
                queue.push_back(edge.from.clone());
            }
        }
    }
    runners
}

pub(crate) fn workflow_ref(workspace_id: &str, workflow_id: &str) -> WorkflowRef {
    WorkflowRef {
        workspace: workspace_id.to_string(),
        workflow: workflow_id.to_string(),
    }
}

/// The workflow that a sub-workflow state runs; other kinds of states reference nothing.
fn reference_of(state: &State) -> Option<&WorkflowRef> {
    state
        .subworkflow
        .as_ref()
        .filter(|_| state.kind == StateKind::Subworkflow)
}

fn edges_of(source: &WorkflowRef, workflow: &Workflow) -> Vec<Edge> {
    all_states(&workflow.states)
        .into_iter()
        .filter_map(|(state, _)| {
            reference_of(state).map(|target| Edge {
                from: source.clone(),
                to: target.clone(),
                state: state.name.clone(),
            })
        })
        .collect()
}

fn all_edges(loaded: &Loaded) -> Vec<Edge> {
    loaded
        .workspaces
        .iter()
        .flat_map(|loaded| {
            loaded.workflows.iter().flat_map(|workflow| {
                edges_of(&workflow_ref(&loaded.workspace.id, &workflow.id), workflow)
            })
        })
        .collect()
}

/// The shortest chain of workflows from `start` to `end` along the edges, both included.
fn path(edges: &[Edge], start: &WorkflowRef, end: &WorkflowRef) -> Option<Vec<WorkflowRef>> {
    // Each workflow reached, with the workflow it was reached from.
    let mut previous: Vec<(&WorkflowRef, &WorkflowRef)> = Vec::new();
    let mut queue = VecDeque::from([start]);
    while let Some(current) = queue.pop_front() {
        if current == end {
            let mut chain = vec![current.clone()];
            let mut step = current;
            while let Some(&(_, before)) = previous.iter().find(|(reached, _)| *reached == step) {
                chain.push(before.clone());
                step = before;
            }
            chain.reverse();
            return Some(chain);
        }
        for edge in edges.iter().filter(|edge| &edge.from == current) {
            let reached = previous.iter().any(|(flow, _)| *flow == &edge.to);
            if &edge.to != start && !reached {
                previous.push((&edge.to, current));
                queue.push_back(&edge.to);
            }
        }
    }
    None
}

/// `<Workspace name> / <Workflow name>`, or the ids when a name cannot be found.
fn full_name(loaded: &Loaded, flow: &WorkflowRef) -> String {
    let workspace = loaded
        .workspaces
        .iter()
        .find(|loaded| loaded.workspace.id == flow.workspace);
    let workspace_name = workspace.map_or(flow.workspace.as_str(), |loaded| &loaded.workspace.name);
    let workflow_name = workspace
        .and_then(|loaded| {
            loaded
                .workflows
                .iter()
                .find(|workflow| workflow.id == flow.workflow)
        })
        .map_or(flow.workflow.as_str(), |workflow| &workflow.name);
    format!("{workspace_name} / {workflow_name}")
}
