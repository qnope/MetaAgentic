//! Editing tools of MetaAgentic: the only code that changes the workspace and workflow files.
//! Each tool is a function over the store that writes every change to disk and returns JSON,
//! or the error message shown to the user.

pub mod dependencies;
pub mod io_tools;
mod layout;
pub mod levels;
pub mod position_tools;
pub mod python_tools;
pub mod registry;
pub mod state_ids;
pub mod state_tools;
pub mod transition_tools;
pub mod workflow_tools;
pub mod workspace_tools;

use std::fmt::Display;
use std::path::Path;
use std::time::{SystemTime, UNIX_EPOCH};

use serde::Serialize;
use serde_json::Value;

/// The JSON result of a tool, or its error message.
pub type ToolResult = Result<Value, String>;

/// The name, trimmed, or the error of an empty name.
pub(crate) fn required_name(name: &str) -> Result<&str, String> {
    match name.trim() {
        "" => Err("The name is required.".to_string()),
        trimmed => Ok(trimmed),
    }
}

pub(crate) fn same_name(first: &str, second: &str) -> bool {
    first.to_lowercase() == second.to_lowercase()
}

/// The kebab-case of `name`: its words in lower case joined by `-`, or `fallback` when it has no word.
pub(crate) fn slug(name: &str, fallback: &str) -> String {
    let words: Vec<String> = name
        .to_lowercase()
        .split(|character: char| !character.is_alphanumeric())
        .filter(|word| !word.is_empty())
        .map(str::to_string)
        .collect();
    if words.is_empty() {
        fallback.to_string()
    } else {
        words.join("-")
    }
}

/// A slug built from `name` (`fallback` when nothing is left of it), with a number added until `taken` refuses it.
pub(crate) fn unique_slug(name: &str, fallback: &str, taken: impl Fn(&str) -> bool) -> String {
    let base = slug(name, fallback);
    (1..)
        .map(|number| {
            if number == 1 {
                base.clone()
            } else {
                format!("{base}-{number}")
            }
        })
        .find(|candidate| !taken(candidate))
        .expect("an endless list of candidates has a free one")
}

/// Milliseconds since the Unix epoch.
pub(crate) fn now() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|elapsed| elapsed.as_millis() as u64)
        .unwrap_or_default()
}

pub(crate) fn to_json(value: &impl Serialize) -> ToolResult {
    serde_json::to_value(value).map_err(|error| error.to_string())
}

/// The message of a file or folder that cannot be read or removed.
pub(crate) fn file_error(path: &Path, cause: impl Display) -> String {
    format!("{}: {cause}", path.display())
}
