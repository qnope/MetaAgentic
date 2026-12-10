//! The JSON files of the workspaces and workflows: `<root>/<workspace-id>/workspace.json` holds a workspace,
//! `<root>/<workspace-id>/<workflow-id>.json` holds one of its workflows.

use std::fmt;
use std::fs;
use std::path::{Path, PathBuf};

use serde::Serialize;
use serde::de::DeserializeOwned;

use crate::workflow::{Workflow, Workspace};

const HOME_VARIABLE: &str = "METAAGENTIC_HOME";
const DEFAULT_ROOT: &str = "MetaAgenticWorkflows";
const WORKSPACE_FILE: &str = "workspace.json";

/// The root folder of the store: the folder named by `METAAGENTIC_HOME`, else `~/MetaAgenticWorkflows`.
/// `lookup` reads a variable of the environment, as `|name| std::env::var(name).ok()` does.
pub fn root_folder(lookup: impl Fn(&str) -> Option<String>) -> PathBuf {
    match lookup(HOME_VARIABLE).filter(|folder| !folder.is_empty()) {
        Some(folder) => PathBuf::from(folder),
        None => std::env::home_dir().unwrap_or_default().join(DEFAULT_ROOT),
    }
}

/// A file or folder of the store that cannot be read or written.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct StoreError {
    pub path: PathBuf,
    pub message: String,
}

impl StoreError {
    fn new(path: &Path, cause: impl fmt::Display) -> Self {
        Self {
            path: path.to_path_buf(),
            message: cause.to_string(),
        }
    }
}

impl fmt::Display for StoreError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(formatter, "{}: {}", self.path.display(), self.message)
    }
}

impl std::error::Error for StoreError {}

#[derive(Debug, Clone, PartialEq)]
pub struct LoadedWorkspace {
    pub workspace: Workspace,
    pub workflows: Vec<Workflow>,
}

/// Everything the store holds, and the files it could not read.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct Loaded {
    pub workspaces: Vec<LoadedWorkspace>,
    pub errors: Vec<StoreError>,
}

#[derive(Debug, Clone)]
pub struct Store {
    root: PathBuf,
}

impl Store {
    /// Opens the store on `root`, created when it does not exist.
    pub fn open(root: impl Into<PathBuf>) -> Result<Self, StoreError> {
        let root = root.into();
        fs::create_dir_all(&root).map_err(|cause| StoreError::new(&root, cause))?;
        Ok(Self { root })
    }

    pub fn workspace_folder(&self, workspace_id: &str) -> PathBuf {
        self.root.join(workspace_id)
    }

    pub fn workspace_file(&self, workspace_id: &str) -> PathBuf {
        self.workspace_folder(workspace_id).join(WORKSPACE_FILE)
    }

    pub fn workflow_file(&self, workspace_id: &str, workflow_id: &str) -> PathBuf {
        self.workspace_folder(workspace_id)
            .join(format!("{workflow_id}.json"))
    }

    /// Writes `workspace.json`, and creates the folder of the workspace when it does not exist.
    pub fn save_workspace(&self, workspace: &Workspace) -> Result<(), StoreError> {
        let folder = self.workspace_folder(&workspace.id);
        fs::create_dir_all(&folder).map_err(|cause| StoreError::new(&folder, cause))?;
        write_json(&self.workspace_file(&workspace.id), workspace)
    }

    /// Writes the file of the workflow in the folder of its workspace.
    pub fn save_workflow(&self, workspace_id: &str, workflow: &Workflow) -> Result<(), StoreError> {
        write_json(&self.workflow_file(workspace_id, &workflow.id), workflow)
    }

    pub fn load_workflow(
        &self,
        workspace_id: &str,
        workflow_id: &str,
    ) -> Result<Workflow, StoreError> {
        read_json(&self.workflow_file(workspace_id, workflow_id))
    }

    /// Every workspace with its workflows, sorted by id. A file that cannot be read is left out and reported.
    /// A hidden folder (name starting with ".", such as `.workflow-server`) is not a workspace.
    pub fn load(&self) -> Loaded {
        let mut errors = Vec::new();
        let mut workspaces = Vec::new();
        for folder in sorted_entries(&self.root, &mut errors)
            .into_iter()
            .filter(|path| path.is_dir() && !is_hidden(path))
        {
            match read_json(&folder.join(WORKSPACE_FILE)) {
                Ok(workspace) => {
                    let workflows = load_workflows(&folder, &mut errors);
                    workspaces.push(LoadedWorkspace {
                        workspace,
                        workflows,
                    });
                }
                Err(error) => errors.push(error),
            }
        }
        Loaded { workspaces, errors }
    }
}

/// The workflows of a workspace folder: every JSON file but `workspace.json`.
fn load_workflows(folder: &Path, errors: &mut Vec<StoreError>) -> Vec<Workflow> {
    sorted_entries(folder, errors)
        .into_iter()
        .filter(|path| {
            path.extension()
                .is_some_and(|extension| extension == "json")
        })
        .filter(|path| path.file_name().is_some_and(|name| name != WORKSPACE_FILE))
        .filter_map(|path| read_json(&path).map_err(|error| errors.push(error)).ok())
        .collect()
}

fn is_hidden(path: &Path) -> bool {
    path.file_name()
        .is_some_and(|name| name.to_string_lossy().starts_with('.'))
}

fn sorted_entries(folder: &Path, errors: &mut Vec<StoreError>) -> Vec<PathBuf> {
    let entries = match fs::read_dir(folder) {
        Ok(entries) => entries,
        Err(cause) => {
            errors.push(StoreError::new(folder, cause));
            return Vec::new();
        }
    };
    let mut paths: Vec<PathBuf> = entries
        .filter_map(|entry| entry.ok())
        .map(|entry| entry.path())
        .collect();
    paths.sort();
    paths
}

fn read_json<T: DeserializeOwned>(path: &Path) -> Result<T, StoreError> {
    let text = fs::read_to_string(path).map_err(|cause| StoreError::new(path, cause))?;
    serde_json::from_str(&text).map_err(|cause| StoreError::new(path, cause))
}

fn write_json(path: &Path, value: &impl Serialize) -> Result<(), StoreError> {
    let mut text =
        serde_json::to_string_pretty(value).map_err(|cause| StoreError::new(path, cause))?;
    text.push('\n');
    fs::write(path, text).map_err(|cause| StoreError::new(path, cause))
}
