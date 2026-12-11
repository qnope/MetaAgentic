//! The checks of the inputs, outputs, max parallel and Final result of a state, and of the outputs of a workflow.

use std::collections::HashSet;

use model::{
    Input, Output, OutputKind, State, StateKind, Store, ValueType, Workflow, WorkflowOutput,
};
use serde::Deserialize;

use crate::levels;
use crate::workflow_tools::load_workflow;

/// An output as the assistant sends it: its type is checked here, so that the error names it.
#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct NewOutput {
    pub name: String,
    pub kind: OutputKind,
    #[serde(rename = "type", default)]
    pub value_type: Option<String>,
    #[serde(default)]
    pub path: Option<String>,
}

const MAX_PARALLEL_ZERO: &str = "max_parallel must be at least 1, or null for no limit.";
const MAX_PARALLEL_WITHOUT_FOREACH: &str = "max_parallel is only for a state with a foreach.";
const RESULT_NOT_FINAL: &str = "result is only for a Final step.";

/// The outputs, trimmed, with a type (text by default) for a value and a path for a file; an error for a
/// duplicate name, an unknown type or a file with no path.
pub(crate) fn checked_outputs(outputs: &[NewOutput]) -> Result<Vec<Output>, String> {
    let mut names = Names::new("outputs");
    outputs
        .iter()
        .map(|output| {
            let name = names.add(&output.name)?;
            let (value_type, path) = match output.kind {
                OutputKind::Value => (Some(value_type(&name, output.value_type.as_deref())?), None),
                OutputKind::File => (None, Some(file_path(&name, output.path.as_deref())?)),
                OutputKind::Files => (None, Some(series_path(&name, output.path.as_deref())?)),
            };
            Ok(Output {
                name,
                kind: output.kind,
                value_type,
                path,
            })
        })
        .collect()
}

fn value_type(output: &str, name: Option<&str>) -> Result<ValueType, String> {
    let Some(name) = name.map(str::trim) else {
        return Ok(ValueType::Text);
    };
    ValueType::from_name(name).ok_or_else(|| {
        format!(
            r#"outputs: the type "{name}" of the output "{output}" is not one of {}."#,
            ValueType::NAMES.join(", ")
        )
    })
}

fn file_path(output: &str, path: Option<&str>) -> Result<String, String> {
    match path.map(str::trim) {
        Some(path) if !path.is_empty() => Ok(path.to_string()),
        _ => Err(format!(
            r#"outputs: the file output "{output}" needs a path."#
        )),
    }
}

fn series_path(output: &str, path: Option<&str>) -> Result<String, String> {
    match path.map(str::trim) {
        Some(path) if path.contains("{N}") => Ok(path.to_string()),
        _ => Err(format!(
            r#"outputs: the path of the files output "{output}" must contain {{N}}, the number of the file."#
        )),
    }
}

/// The inputs, trimmed, when their names are unique and each comes from an output that `state_id` may read.
pub(crate) fn checked_inputs(
    store: &Store,
    workflow: &Workflow,
    state_id: &str,
    inputs: &[Input],
) -> Result<Vec<Input>, String> {
    let mut names = Names::new("inputs");
    inputs
        .iter()
        .map(|input| {
            let name = names.add(&input.name)?;
            let from = input.from.trim().to_string();
            if source_output(store, workflow, state_id, &from).is_none() {
                return Err(format!(
                    r#"inputs: the from "{from}" of the input "{name}" names no output of another state of the workflow, nor of the sub-workflow of this state."#
                ));
            }
            Ok(Input {
                name,
                from,
                cond: input.cond.trim().to_string(),
            })
        })
        .collect()
}

/// The workflow outputs, trimmed, when their names are unique and each comes from an output of a state.
pub(crate) fn checked_workflow_outputs(
    store: &Store,
    workflow: &Workflow,
    outputs: &[WorkflowOutput],
) -> Result<Vec<WorkflowOutput>, String> {
    let mut names = Names::new("outputs");
    outputs
        .iter()
        .map(|output| {
            let name = names.add(&output.name)?;
            let from = output.from.trim().to_string();
            if source_output(store, workflow, "", &from).is_none() {
                return Err(format!(
                    r#"outputs: the from "{from}" of the output "{name}" names no output of a state of the workflow."#
                ));
            }
            Ok(WorkflowOutput { name, from })
        })
        .collect()
}

/// The output named by `from` (`<state id>.<output name>`) that `reader` may read: a declared output of another
/// state, or an output of the sub-workflow of any sub-workflow state, `reader` included.
fn source_output(store: &Store, workflow: &Workflow, reader: &str, from: &str) -> Option<Output> {
    let (state_id, output_name) = from.split_once('.')?;
    let state = levels::find(&workflow.states, state_id)?;
    let declared = state
        .outputs
        .iter()
        .filter(|_| state.id != reader)
        .find(|output| output.name == output_name)
        .cloned();
    declared.or_else(|| subworkflow_output(store, state, output_name))
}

/// The output `name` of the sub-workflow of a sub-workflow state, with the type of the state output it comes from.
fn subworkflow_output(store: &Store, state: &State, name: &str) -> Option<Output> {
    let target = state.subworkflow.as_ref()?;
    let subworkflow = load_workflow(store, &target.workspace, &target.workflow).ok()?;
    let exposed = subworkflow
        .outputs
        .iter()
        .find(|output| output.name == name)?;
    let (state_id, output_name) = exposed.from.split_once('.')?;
    let source = levels::find(&subworkflow.states, state_id)?;
    let output = source
        .outputs
        .iter()
        .find(|output| output.name == output_name)?;
    Some(Output {
        name: name.to_string(),
        ..output.clone()
    })
}

/// The name of the input of a foreach of the form `input("name")`, or none for a call of a Python tool.
pub(crate) fn foreach_input(foreach: &str) -> Option<&str> {
    let argument = foreach
        .trim()
        .strip_prefix("input(")?
        .strip_suffix(')')?
        .trim();
    ['"', '\'']
        .iter()
        .find_map(|quote| argument.strip_prefix(*quote)?.strip_suffix(*quote))
}

/// An error unless `input_name` is an input of the state whose output is a list or a series of files.
pub(crate) fn check_foreach_input(
    store: &Store,
    workflow: &Workflow,
    state_id: &str,
    inputs: &[Input],
    input_name: &str,
) -> Result<(), String> {
    let input = inputs
        .iter()
        .find(|input| input.name == input_name)
        .ok_or_else(|| format!(r#"foreach: the state declares no input "{input_name}"."#))?;
    let output = source_output(store, workflow, state_id, &input.from);
    let iterable = output.is_some_and(|output| {
        output.value_type == Some(ValueType::List) || output.kind == OutputKind::Files
    });
    if !iterable {
        return Err(format!(
            r#"foreach: the input "{input_name}" does not come from a list or a series of files."#
        ));
    }
    Ok(())
}

/// An error for a max parallel of 0, or for one on a state with no foreach.
pub(crate) fn check_max_parallel(
    max_parallel: Option<u32>,
    has_foreach: bool,
) -> Result<(), String> {
    match max_parallel {
        Some(0) => Err(MAX_PARALLEL_ZERO.to_string()),
        Some(_) if !has_foreach => Err(MAX_PARALLEL_WITHOUT_FOREACH.to_string()),
        _ => Ok(()),
    }
}

/// An error for a result given to a state that is not a Final step.
pub(crate) fn check_result(kind: StateKind) -> Result<(), String> {
    if kind == StateKind::Final {
        Ok(())
    } else {
        Err(RESULT_NOT_FINAL.to_string())
    }
}

/// The names of a list of inputs or outputs (`field`), each required and unique.
struct Names {
    field: &'static str,
    seen: HashSet<String>,
}

impl Names {
    fn new(field: &'static str) -> Self {
        Self {
            field,
            seen: HashSet::new(),
        }
    }

    /// The name, trimmed, or an error when it is empty or already in the list.
    fn add(&mut self, name: &str) -> Result<String, String> {
        let field = self.field;
        let name = name.trim();
        if name.is_empty() {
            return Err(format!("{field}: each one needs a name."));
        }
        if !self.seen.insert(name.to_string()) {
            return Err(format!(r#"{field}: the name "{name}" is used twice."#));
        }
        Ok(name.to_string())
    }
}
