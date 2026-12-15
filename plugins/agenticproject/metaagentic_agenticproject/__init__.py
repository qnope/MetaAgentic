"""MetaAgentic plugin for AgenticProject (https://github.com/qnope/AgenticProject).

Importing it registers the `project` step kind. Installed as a package, MetaAgentic finds it
through its `metaagentic.plugins` entry point."""
from .step import ACTIONS, ProjectStep

__all__ = ["ACTIONS", "ProjectStep"]
