"""Plugin discovery.

A plugin is a Python module that registers step kinds (`register_step`) and/or Clients
(`register_client`) when it is imported. It is found either:

- as an installed package declaring an entry point in the `metaagentic.plugins` group, e.g. in
  its pyproject.toml: `[project.entry-points."metaagentic.plugins"] name = "my_module"`;
- or by module name in the `METAAGENTIC_PLUGINS` environment variable (comma separated), for a
  module that is importable but not installed as a package.

If the loaded object is callable (an entry point naming a function), it is called once.
Plugins are loaded lazily, the first time the registries are asked for the list of step kinds or
clients, or for a kind/client they do not know, so the designer and the executor see the same
set. A plugin that fails to load is reported with a warning and skipped.
"""
from __future__ import annotations

import importlib
import os
import warnings
from importlib.metadata import entry_points

GROUP = "metaagentic.plugins"
ENV = "METAAGENTIC_PLUGINS"

_loaded: dict[str, object] = {}
_done = False


def load_plugins(force: bool = False) -> dict[str, object]:
    """Imports every plugin once (again for new ones with `force`); returns them by name."""
    global _done
    if _done and not force:
        return dict(_loaded)
    _done = True
    import metaagentic.clients  # noqa: F401  (built-ins first: plugins import them)
    import metaagentic.steps  # noqa: F401
    candidates: list[tuple[str, object]] = [
        (ep.name, ep.load) for ep in entry_points(group=GROUP)]
    for name in os.environ.get(ENV, "").split(","):
        if name.strip():
            candidates.append((name.strip(), lambda n=name.strip(): importlib.import_module(n)))
    for name, load in candidates:
        if name in _loaded:
            continue
        try:
            plugin = load()
            if callable(plugin):
                plugin()
        except Exception as e:  # a broken plugin must not break the others
            warnings.warn(f"MetaAgentic plugin {name!r} failed to load: {e}", stacklevel=2)
            continue
        _loaded[name] = plugin
    return dict(_loaded)
