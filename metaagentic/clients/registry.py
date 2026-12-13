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


def create_client(name: str, **options) -> Client:
    try:
        cls = _REGISTRY[name]
    except KeyError:
        raise ValueError(
            f"unknown client {name!r} (known: {', '.join(sorted(_REGISTRY))})") from None
    return cls(**options)


def available_clients() -> list[str]:
    return sorted(_REGISTRY)
