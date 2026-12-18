"""Resource models for the Systems Modeling API."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _unwrap_id_ref(value: object) -> object:
    if isinstance(value, dict):
        return value.get("@id")
    return value


class Project(BaseModel):
    """A model repository project."""

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(alias="@id")
    name: str | None = None
    description: str | None = None
    default_branch: str | None = Field(default=None, alias="defaultBranch")

    @field_validator("default_branch", mode="before")
    @classmethod
    def _default_branch_to_id(cls, value: object) -> object:
        return _unwrap_id_ref(value)


class Branch(BaseModel):
    """A branch within a project."""

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(alias="@id")
    name: str | None = None
    head: str | None = None

    @field_validator("head", mode="before")
    @classmethod
    def _head_ref_to_id(cls, value: object) -> object:
        # The pilot sends head as an identified ref: {"@id": "..."}.
        return _unwrap_id_ref(value)


class Commit(BaseModel):
    """A commit within a project."""

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(alias="@id")
    description: str | None = None
    created: str | None = None
    owning_project: str | None = Field(default=None, alias="owningProject")

    @field_validator("owning_project", mode="before")
    @classmethod
    def _owning_project_to_id(cls, value: object) -> object:
        return _unwrap_id_ref(value)
