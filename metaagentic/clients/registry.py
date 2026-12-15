"""Extension point: plugins register new Clients here by name."""
from __future__ import annotations

from .base import Client

_REGISTRY: dict[str, type[Client]] = {}


def register_client(cls: type[Client]) -> type[Client]:
    if not cls.name:
        raise ValueError(f"{cls.__name__} must define a non-empty `name`")
    if cls.name in _REGISTRY and _REGISTRY[cls.name] is not cls:
        raise ValueError(f"client {cls.name!r} already registered")
    _REGISTRY[cls.name] = cls
    return cls


def client_class(name: str) -> type[Client]:
    if name not in _REGISTRY:
        _load_plugins()
    try:
        return _REGISTRY[name]
    except KeyError:
        raise ValueError(
            f"unknown client {name!r} (known: {', '.join(sorted(_REGISTRY))})") from None


def create_client(name: str, **options) -> Client:
    return client_class(name)(**options)


def available_clients() -> list[str]:
    _load_plugins()
    return sorted(_REGISTRY)


def _load_plugins() -> None:
    from ..plugins import load_plugins
    load_plugins()
