"""API-first Python tooling for building, querying, validating, and automating SysML v2 models.

See https://github.com/jman4162/sysml2kit and SPEC.md for the element subset
(the "pragmatic profile") and the pinned spec release.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from sysml2kit.model import Model, builder

if TYPE_CHECKING:
    from sysml2kit.validation import ValidationIssue
    from sysml2kit.verify import EngineRegistry, VerificationRun
    from sysml2kit.verify.runner import Policy

try:
    __version__ = version("sysml2kit")
except PackageNotFoundError:  # running from a source tree without an install
    __version__ = "0.0.0.dev0"


def load(
    source: str | Path | Sequence[str | Path],
    *,
    backend: str = "sysmlpy",
) -> Model:
    """Load a ``.json`` interchange file or one or more ``.sysml`` files."""
    if isinstance(source, str | Path):
        path = Path(source)
        if path.suffix == ".json":
            from sysml2kit.interchange import model_from_json

            return model_from_json(path)
        if path.suffix == ".sysml":
            from sysml2kit.backends import get_backend

            return get_backend(backend).parse(path.read_text(encoding="utf-8"), filename=str(path))
        raise ValueError(f"unsupported file type: {path} (expected .json or .sysml)")

    paths = [Path(item) for item in source]
    if not paths:
        raise ValueError("at least one file path is required")
    if len(paths) == 1:
        return load(paths[0], backend=backend)
    if any(p.suffix != ".sysml" for p in paths):
        raise ValueError("multi-file load only supports .sysml files")
    from sysml2kit.backends import get_backend

    return get_backend(backend).parse_files(paths)


def save(
    model: Model,
    path: str | Path,
    *,
    fmt: Literal["auto", "json", "sysml"] = "auto",
    stable_ids: bool = False,
) -> Path:
    """Save a model as interchange JSON or SysML v2 textual notation."""
    out = Path(path)
    if stable_ids:
        model.assign_stable_ids()
    resolved = fmt
    if resolved == "auto":
        if out.suffix == ".json":
            resolved = "json"
        elif out.suffix == ".sysml":
            resolved = "sysml"
        else:
            raise ValueError(f"cannot infer format from {out} (pass fmt='json' or fmt='sysml')")
    out.parent.mkdir(parents=True, exist_ok=True)
    if resolved == "json":
        from sysml2kit.interchange import write_json

        write_json(model, out)
    else:
        from sysml2kit.text import write_file

        write_file(model, out)
    return out


def validate(
    model: Model,
    *,
    rules: Collection[str] | None = None,
    ignore: Collection[str] | None = None,
) -> list[ValidationIssue]:
    """Validate a model against the S2K rule set."""
    from sysml2kit.validation import validate as run_validate

    return run_validate(model, rules=rules, ignore=ignore)


def run_verification(
    model: Model,
    *,
    model_path: Path | None = None,
    registry: EngineRegistry | None = None,
    timestamp: str | None = None,
    analyses: Sequence[str] | None = None,
    policy: Policy = "all",
    budget_s: float | None = None,
    fidelities: Sequence[str] | None = None,
    timeout_s: float | None = None,
) -> VerificationRun:
    """Run bound verification analyses and check requirements."""
    from sysml2kit.verify import run_verification as _run_verification

    return _run_verification(
        model,
        model_path=model_path,
        registry=registry,
        timestamp=timestamp,
        analyses=analyses,
        policy=policy,
        budget_s=budget_s,
        fidelities=fidelities,
        timeout_s=timeout_s,
    )


__all__ = ["Model", "__version__", "builder", "load", "run_verification", "save", "validate"]
