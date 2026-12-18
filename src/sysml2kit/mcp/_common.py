"""Shared helpers for the MCP tool modules."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from sysml2kit.model.container import Model
from sysml2kit.workspace import resolve_workspace_path


def resolve_path(path_text: str) -> Path:
    """Validate and resolve ``path_text`` inside the active MCP workspace."""
    return resolve_workspace_path(path_text)


def load_model_file(path_text: str) -> Model:
    """Load a workspace-confined ``.json`` or ``.sysml`` model file."""
    path = resolve_path(path_text)
    if path.suffix == ".json":
        from sysml2kit.interchange import model_from_json

        return model_from_json(path)
    if path.suffix == ".sysml":
        from sysml2kit.backends import get_backend

        return get_backend("sysmlpy").parse(path.read_text(encoding="utf-8"), filename=str(path))
    raise ValueError(f"unsupported file type: {path} (expected .json or .sysml)")


def load_model_files(path_texts: Sequence[str]) -> tuple[Model, Path]:
    """Load one model file or several ``.sysml`` files into a single Model."""
    if not path_texts:
        raise ValueError("at least one model path is required")
    resolved = [resolve_path(p) for p in path_texts]
    if len(resolved) == 1:
        return load_model_file(str(resolved[0])), resolved[0]
    if any(p.suffix != ".sysml" for p in resolved):
        raise ValueError("multi-file verification only supports .sysml files")
    from sysml2kit.backends import get_backend

    return get_backend("sysmlpy").parse_files(resolved), resolved[0]


def save_model_file(
    model: Model,
    out_text: str,
    *,
    fmt: Literal["auto", "json", "sysml"] = "auto",
    stable_ids: bool = False,
) -> Path:
    """Save a model inside the active workspace (UTF-8)."""
    out_path = resolve_path(out_text)
    if stable_ids:
        model.assign_stable_ids()
    resolved_fmt = fmt
    if resolved_fmt == "auto":
        if out_path.suffix == ".json":
            resolved_fmt = "json"
        elif out_path.suffix == ".sysml":
            resolved_fmt = "sysml"
        else:
            raise ValueError(f"cannot infer format from {out_path} (expected .json or .sysml)")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if resolved_fmt == "json":
        from sysml2kit.interchange import write_json

        write_json(model, out_path)
    elif resolved_fmt == "sysml":
        from sysml2kit.text import write_file

        write_file(model, out_path)
    else:
        raise ValueError("format must be 'json', 'sysml', or 'auto'")
    return out_path
