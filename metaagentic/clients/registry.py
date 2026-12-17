"""Extension point: plugins register new Clients here, by name."""
from __future__ import annotations

from .base import Client

_client_classes_by_name: dict[str, type[Client]] = {}


def register_client(client_class_to_add: type[Client]) -> type[Client]:
    """Makes a client class known under its `name`."""
    name = client_class_to_add.name
    if not name:
        raise ValueError(f"{client_class_to_add.__name__} must define a non-empty `name`")
    already_registered_class = _client_classes_by_name.get(name)
    if (already_registered_class is not None
            and already_registered_class is not client_class_to_add):
        raise ValueError(f"client {name!r} already registered")
    _client_classes_by_name[name] = client_class_to_add
    return client_class_to_add


def client_class(name: str) -> type[Client]:
    """The client class registered under `name`."""
    if name not in _client_classes_by_name:
        known_names = ", ".join(sorted(_client_classes_by_name))
        raise ValueError(f"unknown client {name!r} (known: {known_names})")
    return _client_classes_by_name[name]


def create_client(name: str, **options) -> Client:
    """A new client of the class registered under `name`, built with `options`."""
    return client_class(name)(**options)


def available_clients() -> list[str]:
    """The names of the registered clients, sorted."""
    return sorted(_client_classes_by_name)
