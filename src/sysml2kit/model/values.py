"""Attribute values with units and provenance.

Follows the ``Assumption`` pattern from spacedc-mdao: a number in a model
should say where it came from. Units are stored as text (what the textual
notation carries, e.g. ``"dBW"``); ``sysml2kit.units`` checks them against
pint during validation.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict


def _escape_string(text: str) -> str:
    """Escape a string literal for SysML v2 textual notation."""
    escaped = (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


class AttributeValue(BaseModel):
    """A literal value with optional unit text and provenance."""

    model_config = ConfigDict(frozen=True)

    value: bool | int | float | str | None = None
    unit: str | None = None
    source: str | None = None
    confidence: Literal["low", "medium", "high"] | None = None

    def render(self) -> str:
        """Render as textual-notation value text, e.g. ``52.0 [dBW]``."""
        if self.value is None:
            body = "null"
        elif isinstance(self.value, bool):
            body = "true" if self.value else "false"
        elif isinstance(self.value, str):
            body = _escape_string(self.value)
        else:
            body = str(self.value)
        if self.unit and self.value is not None:
            return f"{body} [{self.unit}]"
        return body
