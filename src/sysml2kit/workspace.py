"""Path-safety and workspace-confinement helpers for MCP tools and configs."""

from __future__ import annotations

import os
from pathlib import Path

WORKSPACE_ENV_VAR = "SYSML2KIT_WORKSPACE"

_configured_root: Path | None = None
_allow_outside: bool = False


def _reject_nul(path: str | Path) -> None:
    if "\x00" in str(path):
        raise ValueError(f"path traversal rejected (NUL byte): {path!r}")


def reject_path_traversal(path: str | Path) -> Path:
    """Return the path, refusing NUL bytes or any ``..`` segment."""
    _reject_nul(path)
    candidate = Path(path)
    if ".." in candidate.parts:
        raise ValueError(f"path traversal rejected: {path}")
    return candidate


def validate_path_within(path: str | Path, root: str | Path) -> Path:
    """Resolve ``path`` against ``root`` and require containment inside ``root``.

    Relative paths are resolved relative to ``root`` (not the process cwd).
    Symlinks are resolved before checking containment so symlinks pointing
    outside ``root`` are rejected.
    """
    _reject_nul(path)
    resolved_root = Path(root).resolve()
    candidate = Path(path)
    joined = candidate if candidate.is_absolute() else (resolved_root / candidate)
    resolved = joined.resolve()
    if not resolved.is_relative_to(resolved_root):
        raise ValueError(f"path traversal rejected: {path} escapes {resolved_root}")
    return resolved


def configure_workspace(root: str | Path | None = None, *, allow_outside: bool = False) -> Path:
    """Set the workspace root used by MCP tools for path containment."""
    global _configured_root, _allow_outside
    _allow_outside = allow_outside
    _configured_root = Path(root).resolve() if root is not None else None
    return get_workspace_root()


def get_workspace_root() -> Path:
    """Return the active workspace root (explicit config, env var, or cwd)."""
    if _configured_root is not None:
        return _configured_root
    env_root = os.environ.get(WORKSPACE_ENV_VAR)
    if env_root:
        return Path(env_root).resolve()
    return Path.cwd().resolve()


def resolve_workspace_path(path: str | Path) -> Path:
    """Validate and resolve a user/agent path under the active workspace root."""
    candidate = reject_path_traversal(path)
    if _allow_outside:
        return candidate.resolve()
    return validate_path_within(candidate, get_workspace_root())
