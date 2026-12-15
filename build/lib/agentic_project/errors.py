class InvalidProjectError(Exception):
    """project.json does not match the schema or is inconsistent."""


class CyclicDependencyError(ValueError):
    """A task dependency would introduce a cycle (or is invalid)."""


class SpecAlreadyExistsError(Exception):
    """spec.md already exists."""


class TaskDoneError(Exception):
    """The task is Done, its state can no longer change."""
