//! The model of an agent at install: the model `inherit` takes the model of the nearest ancestor state with a
//! real model, else the default model of the workflow, else stays `inherit` (the model of the session).

use model::{State, Workflow};

/// The model that takes the model of the parent.
pub const INHERIT: &str = "inherit";

/// A model that names a model: not empty and not `inherit`.
fn real(model: Option<&str>) -> Option<&str> {
    model.filter(|model| !model.is_empty() && *model != INHERIT)
}

/// The states that hold the state `id` among `states`, from the top level down to its parent; `None` when no
/// state has this id.
fn ancestors<'a>(states: &'a [State], id: &str) -> Option<Vec<&'a State>> {
    states.iter().find_map(|state| {
        if state.id == id {
            Some(Vec::new())
        } else {
            ancestors(&state.children, id).map(|mut path| {
                path.insert(0, state);
                path
            })
        }
    })
}

/// The model of `state` in `workflow`: its own model, unless it is `inherit`; then the model of the nearest
/// ancestor with a real model, else the default model of the workflow, else `inherit`. A state with no model
/// takes the default model of the workflow; `None` when there is none.
pub fn resolved_model(workflow: &Workflow, state: &State) -> Option<String> {
    let default_model =
        Some(workflow.settings.default_model.as_str()).filter(|model| !model.is_empty());
    let own = state.model.as_deref().filter(|model| !model.is_empty());
    match own {
        Some(INHERIT) => {
            let ancestors = ancestors(&workflow.states, &state.id).unwrap_or_default();
            let inherited = ancestors
                .iter()
                .rev()
                .find_map(|ancestor| real(ancestor.model.as_deref()))
                .or(real(default_model))
                .unwrap_or(INHERIT);
            Some(inherited.to_string())
        }
        Some(model) => Some(model.to_string()),
        None => default_model.map(str::to_string),
    }
}
