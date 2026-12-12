//! The install of a workflow into a project folder: a copy of the Python runner (`runner/`), of the modules of the
//! workflow server that it reuses, of the workflow, of its Python tools file and of its sub-workflows in
//! `.metaagentic/<workflow id>/`, with a `requirements.txt` that names the library AgenticProject. Nothing
//! outside that folder is written.

use std::fs;
use std::path::{Path, PathBuf};

use model::{State, Store};
use serde::Serialize;

/// The folder of the project that holds the copies of the installed workflows, one folder per workflow.
const COPY_FOLDER: &str = ".metaagentic";

/// The result of an install: the absolute paths of the written files.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct Installed {
    pub files: Vec<String>,
    pub warnings: Vec<String>,
}

/// Copies the runner and the workflow `workflow_id` of the workspace `workspace_id`, with its tools file and its
/// sub-workflows at any depth, into `<folder>/.metaagentic/<workflow id>/`. Nothing is written when a workflow
/// is missing.
pub fn install_workflow(
    store: &Store,
    workspace_id: &str,
    workflow_id: &str,
    folder: &Path,
) -> Result<Installed, String> {
    let workflow = store
        .load_workflow(workspace_id, workflow_id)
        .map_err(|error| error.to_string())?;
    let mut workflows = vec![(
        workflow.id.clone(),
        store.workflow_file(workspace_id, &workflow.id),
    )];
    add_subworkflows(store, &workflow.states, &mut workflows)?;

    fs::create_dir_all(folder).map_err(|error| file_error(folder, error))?;
    let folder = folder
        .canonicalize()
        .map_err(|error| file_error(folder, error))?;
    let copy = folder.join(COPY_FOLDER).join(&workflow.id);
    let mut written = crate::server_bundle::write_runner(&copy)?;
    for (id, file) in &workflows {
        let workflow_copy = copy.join(format!("{id}.json"));
        copy_file(file, &workflow_copy)?;
        written.push(workflow_copy);
        let tools = file.with_extension("py");
        let tools_copy = copy.join(format!("{id}.py"));
        if tools.is_file() {
            copy_file(&tools, &tools_copy)?;
            written.push(tools_copy);
        } else if tools_copy.exists() {
            fs::remove_file(&tools_copy).map_err(|error| file_error(&tools_copy, error))?;
        }
    }
    let mut files: Vec<String> = written
        .iter()
        .map(|path| path.display().to_string())
        .collect();
    files.sort();
    Ok(Installed {
        files,
        warnings: Vec::new(),
    })
}

/// Adds to `workflows` (id and file) the sub-workflows run by `states` and by their own states, each once.
fn add_subworkflows(
    store: &Store,
    states: &[State],
    workflows: &mut Vec<(String, PathBuf)>,
) -> Result<(), String> {
    for state in states {
        add_subworkflows(store, &state.children, workflows)?;
        let Some(reference) = &state.subworkflow else {
            continue;
        };
        if workflows.iter().any(|(id, _)| *id == reference.workflow) {
            continue;
        }
        let loaded = store
            .load_workflow(&reference.workspace, &reference.workflow)
            .map_err(|error| {
                format!(
                    "The sub-workflow {}/{} of the state {}: {error}",
                    reference.workspace, reference.workflow, state.id
                )
            })?;
        workflows.push((
            loaded.id.clone(),
            store.workflow_file(&reference.workspace, &loaded.id),
        ));
        add_subworkflows(store, &loaded.states, workflows)?;
    }
    Ok(())
}

fn copy_file(from: &Path, to: &Path) -> Result<(), String> {
    fs::copy(from, to)
        .map(|_| ())
        .map_err(|error| file_error(from, error))
}

fn file_error(path: &Path, error: std::io::Error) -> String {
    format!("{}: {error}", path.display())
}
