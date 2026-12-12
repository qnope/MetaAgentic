//! The workflow server `mcp-servers/workflow/` and the runner `runner/` embedded in the binary, written into a
//! folder on demand, so that the app needs no file of its build folder.

use std::path::{Path, PathBuf};

/// A script of `mcp-servers/workflow/`: its file name and its text.
macro_rules! script {
    ($name:literal) => {
        (
            $name,
            include_str!(concat!("../../mcp-servers/workflow/", $name)),
        )
    };
}

/// The scripts of the server.
const SCRIPTS: [(&str, &str); 10] = [
    script!("server.py"),
    script!("runs.py"),
    script!("conditions.py"),
    script!("builtins.py"),
    script!("outputs.py"),
    script!("schedule.py"),
    script!("pytools.py"),
    script!("guard.py"),
    script!("worktrees.py"),
    script!("file_series.py"),
];

/// Writes the scripts of the server into `folder`, created when it does not exist, over the files already
/// there; returns the path of `server.py`.
pub fn write_server(folder: &Path) -> Result<PathBuf, String> {
    std::fs::create_dir_all(folder).map_err(|error| format!("{}: {error}", folder.display()))?;
    for (name, text) in SCRIPTS {
        let path = folder.join(name);
        std::fs::write(&path, text).map_err(|error| format!("{}: {error}", path.display()))?;
    }
    Ok(folder.join("server.py"))
}

/// A file of `runner/`: its file name and its text.
macro_rules! runner_file {
    ($name:literal) => {
        ($name, include_str!(concat!("../../runner/", $name)))
    };
}

/// The files of the runner.
const RUNNER_FILES: [(&str, &str); 8] = [
    runner_file!("execute_workflow.py"),
    runner_file!("driver.py"),
    runner_file!("script_step.py"),
    runner_file!("agent_step.py"),
    runner_file!("human_step.py"),
    runner_file!("clients.py"),
    runner_file!("project_functions.py"),
    runner_file!("requirements.txt"),
];

/// The modules of the server that the runner imports by plain name.
const RUNNER_ENGINE: [&str; 8] = [
    "runs.py",
    "conditions.py",
    "builtins.py",
    "outputs.py",
    "schedule.py",
    "pytools.py",
    "worktrees.py",
    "file_series.py",
];

/// Writes the files of the runner and the modules of the server that it reuses, all flat, into `folder`
/// (created when it does not exist), over the files already there; returns the paths written.
pub fn write_runner(folder: &Path) -> Result<Vec<PathBuf>, String> {
    std::fs::create_dir_all(folder).map_err(|error| format!("{}: {error}", folder.display()))?;
    let engine = SCRIPTS
        .iter()
        .filter(|(name, _)| RUNNER_ENGINE.contains(name));
    let mut written = Vec::new();
    for (name, text) in RUNNER_FILES.iter().chain(engine) {
        let path = folder.join(name);
        std::fs::write(&path, text).map_err(|error| format!("{}: {error}", path.display()))?;
        written.push(path);
    }
    Ok(written)
}
