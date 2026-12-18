from pathlib import Path

import pytest

from sysml2kit.workspace import (
    configure_workspace,
    reject_path_traversal,
    resolve_workspace_path,
    validate_path_within,
)


def test_plain_paths_pass():
    assert reject_path_traversal("models/a.json") == Path("models/a.json")
    assert reject_path_traversal("/abs/path.sysml") == Path("/abs/path.sysml")


def test_traversal_and_nul_rejected():
    with pytest.raises(ValueError, match="traversal"):
        reject_path_traversal("../../etc/passwd")
    with pytest.raises(ValueError, match="traversal"):
        reject_path_traversal("a/../b.json")
    with pytest.raises(ValueError, match="NUL"):
        reject_path_traversal("a\x00b.json")


def test_containment_relative_and_symlink(tmp_path):
    inside = tmp_path / "sub" / "f.json"
    assert validate_path_within(inside, tmp_path) == inside.resolve()
    assert validate_path_within("sub/f.json", tmp_path) == inside.resolve()
    with pytest.raises(ValueError, match="escapes"):
        validate_path_within(tmp_path.parent / "other.json", tmp_path)

    outside = tmp_path.parent / "ws_outside_target.txt"
    outside.write_text("secret", encoding="utf-8")
    link = tmp_path / "sneaky.txt"
    link.symlink_to(outside)
    try:
        with pytest.raises(ValueError, match="escapes"):
            validate_path_within(link, tmp_path)
    finally:
        outside.unlink(missing_ok=True)


def test_configure_workspace_enforces_root(tmp_path):
    configure_workspace(tmp_path)
    try:
        assert resolve_workspace_path("m.json") == (tmp_path / "m.json").resolve()
        with pytest.raises(ValueError, match="escapes"):
            resolve_workspace_path(tmp_path.parent / "outside.json")
    finally:
        configure_workspace(None)
