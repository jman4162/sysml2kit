"""Parser backends.

Built-in backends (``sysmlpy``) are joined by external backends discovered
through the ``sysml2kit.backends`` entry-point group or registered via
:func:`register_backend`.
"""

from __future__ import annotations

from collections.abc import Callable
from importlib import metadata
from typing import cast

from sysml2kit.backends.protocol import ParseError, ParserBackend

BACKEND_ENTRY_POINT_GROUP = "sysml2kit.backends"


def _make_sysmlpy() -> ParserBackend:
    from sysml2kit.backends.sysmlpy import SysmlpyBackend

    return SysmlpyBackend()


_FACTORIES: dict[str, Callable[[], ParserBackend]] = {
    "sysmlpy": _make_sysmlpy,
}


def register_backend(name: str, factory: Callable[[], ParserBackend]) -> None:
    """Register a parser backend factory under ``name``."""
    _FACTORIES[name] = factory


def _discovered_entry_points() -> dict[str, metadata.EntryPoint]:
    return {ep.name: ep for ep in metadata.entry_points(group=BACKEND_ENTRY_POINT_GROUP)}


def available_backends() -> list[str]:
    """Return sorted names of built-in, registered, and entry-point backends."""
    return sorted(set(_FACTORIES) | set(_discovered_entry_points()))


def get_backend(name: str = "sysmlpy") -> ParserBackend:
    """Return a parser backend by name; raises KeyError for unknown names."""
    if name in _FACTORIES:
        return _FACTORIES[name]()
    eps = _discovered_entry_points()
    if name in eps:
        loaded = eps[name].load()
        return cast(ParserBackend, loaded() if callable(loaded) else loaded)
    raise KeyError(f"unknown backend {name!r}; available: {available_backends()}")


__all__ = [
    "BACKEND_ENTRY_POINT_GROUP",
    "ParseError",
    "ParserBackend",
    "available_backends",
    "get_backend",
    "register_backend",
]
