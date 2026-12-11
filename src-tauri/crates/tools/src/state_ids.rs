//! The ids of the states follow their names: the id of a state is the kebab-case of its name, with the first free
//! suffix `-2`, `-3`, ... when another state has it. A state whose id differs gets a new one, and every reference
//! to its old id follows: the targets of the transitions, the `from` of the inputs and of the workflow outputs,
//! and the mentions `{{id}}` in the prompts.

use std::collections::{HashMap, HashSet};

use model::{State, Workflow};

use crate::{slug, unique_slug};

/// The id of a state whose name gives no word.
const FALLBACK_ID: &str = "state";

/// Gives each state of `workflow` whose id does not follow its name a new id, and updates every reference to the
/// old ones; returns whether an id changed.
pub(crate) fn follow_names(workflow: &mut Workflow) -> bool {
    let mut states = Vec::new();
    collect(&workflow.states, &mut states);
    let mut taken: HashSet<String> = states
        .iter()
        .filter(|state| follows_name(state))
        .map(|state| state.id.clone())
        .collect();
    let mut new_ids = HashMap::new();
    for state in states.iter().filter(|state| !follows_name(state)) {
        let id = unique_slug(&state.name, FALLBACK_ID, |candidate| {
            taken.contains(candidate)
        });
        taken.insert(id.clone());
        new_ids.insert(state.id.clone(), id);
    }
    if new_ids.is_empty() {
        return false;
    }
    rename_in_level(&mut workflow.states, &new_ids);
    for output in &mut workflow.outputs {
        output.from = renamed_from(&output.from, &new_ids);
    }
    true
}

/// Whether the id of the state is the kebab-case of its name, or that with a suffix `-<number>` from 2 on.
fn follows_name(state: &State) -> bool {
    let base = slug(&state.name, FALLBACK_ID);
    match state.id.strip_prefix(&base) {
        Some("") => true,
        Some(rest) => rest
            .strip_prefix('-')
            .filter(|number| !number.starts_with('0'))
            .and_then(|number| number.parse::<u32>().ok())
            .is_some_and(|number| number >= 2),
        None => false,
    }
}

fn collect<'a>(states: &'a [State], into: &mut Vec<&'a State>) {
    for state in states {
        into.push(state);
        collect(&state.children, into);
    }
}

fn rename_in_level(states: &mut [State], new_ids: &HashMap<String, String>) {
    for state in states {
        if let Some(id) = new_ids.get(&state.id) {
            state.id = id.clone();
        }
        for transition in &mut state.transitions {
            if let Some(target) = new_ids.get(&transition.target) {
                transition.target = target.clone();
            }
        }
        for input in &mut state.inputs {
            input.from = renamed_from(&input.from, new_ids);
        }
        state.prompt = renamed_mentions(&state.prompt, new_ids);
        rename_in_level(&mut state.children, new_ids);
    }
}

/// `<state id>.<output>` with the new id of the state.
fn renamed_from(from: &str, new_ids: &HashMap<String, String>) -> String {
    match from.split_once('.') {
        Some((state, output)) => match new_ids.get(state) {
            Some(id) => format!("{id}.{output}"),
            None => from.to_string(),
        },
        None => from.to_string(),
    }
}

/// The text with each mention `{{old id}}` replaced by `{{new id}}`, in one pass so that swapped ids stay right.
fn renamed_mentions(text: &str, new_ids: &HashMap<String, String>) -> String {
    let mut result = String::with_capacity(text.len());
    let mut rest = text;
    while let Some(start) = rest.find("{{") {
        result.push_str(&rest[..start]);
        let after = &rest[start + 2..];
        match after.find("}}") {
            Some(end) => {
                let mention = &after[..end];
                let id = new_ids.get(mention).map_or(mention, String::as_str);
                result.push_str("{{");
                result.push_str(id);
                result.push_str("}}");
                rest = &after[end + 2..];
            }
            None => {
                result.push_str(&rest[start..]);
                rest = "";
            }
        }
    }
    result.push_str(rest);
    result
}
