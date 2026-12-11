//! The workflow server `mcp-servers/workflow/` embedded in the binary, written into a folder on demand, so that
//! the app needs no file of its build folder.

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
