"""Read Systems Modeling API JSON records into a Model.

Unknown ``@type`` records become :class:`OpaqueElement` with the raw record
preserved verbatim (and ownership links kept), so re-export reproduces them
unchanged.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any
from uuid import UUID

from pydantic import ValidationError

from sysml2kit.model.base import Element, OpaqueElement, Ref
from sysml2kit.model.container import Model
from sysml2kit.model.values import AttributeValue

from .typemap import OWNING_MEMBERSHIP_TYPE, TYPE_TO_CLASS

logger = logging.getLogger(__name__)


class InterchangeError(ValueError):
    """A record could not be turned into an element."""


def _parse_uuid(value: Any, *, context: str) -> UUID:
    if not isinstance(value, str):
        raise InterchangeError(f"{context}: expected UUID string, got {type(value).__name__}")
    try:
        return UUID(value)
    except ValueError as exc:
        raise InterchangeError(f"{context}: invalid UUID {value!r}") from exc


def _snake(name: str) -> str:
    out = []
    for ch in name:
        if ch.isupper():
            out.append("_")
            out.append(ch.lower())
        else:
            out.append(ch)
    return "".join(out)


def _decode(field_type: Any, value: Any) -> Any:
    if isinstance(value, dict) and set(value) == {"@id"}:
        return Ref(target=_parse_uuid(value["@id"], context="reference"))
    if isinstance(value, dict) and field_type is AttributeValue:
        return AttributeValue(**value)
    if (
        isinstance(value, list)
        and len(value) == 1
        and isinstance(value[0], dict)
        and set(value[0]) == {"@id"}
    ):
        # Servers speaking the full abstract syntax send relationship
        # endpoints as single-element lists; the profile keeps a single Ref.
        return Ref(target=_parse_uuid(value[0]["@id"], context="reference"))
    if isinstance(value, list):
        return [_decode(None, item) for item in value]
    return value


def record_to_element(record: dict[str, Any]) -> Element:
    """Deserialize one interchange record to an element."""
    if not isinstance(record, dict):
        raise InterchangeError(f"interchange record must be a mapping, got {type(record).__name__}")
    type_name = record.get("@type")
    if not isinstance(type_name, str):
        raise InterchangeError(f"record without a string @type: {record.get('@id', '?')}")
    eid = record.get("@id")
    if not isinstance(eid, str):
        raise InterchangeError(f"record without a string @id (type {type_name})")
    parsed_id = _parse_uuid(eid, context=f"{type_name} @id")
    cls = TYPE_TO_CLASS.get(type_name)
    if cls is None:
        raw_name = record.get("declaredName")
        raw_short = record.get("declaredShortName")
        return OpaqueElement(
            element_id=parsed_id,
            declared_name=raw_name if isinstance(raw_name, str) else None,
            declared_short_name=raw_short if isinstance(raw_short, str) else None,
            type_name=type_name,
            raw=dict(record),
        )
    kwargs: dict[str, Any] = {"element_id": parsed_id}
    fields = cls.model_fields
    for key, value in record.items():
        if key in {"@id", "@type", "owningRelatedElement"}:
            continue
        field = _snake(key)
        if field not in fields:
            continue
        if value is None or value == []:
            # Servers echo empty lists / nulls for absent references.
            continue
        annotation = fields[field].annotation
        if (
            annotation in (str, str | None)
            and isinstance(value, list)
            and len(value) == 1
            and isinstance(value[0], str)
        ):
            # Full-abstract-syntax servers send e.g. requirement text as
            # List<String>; the profile keeps a single string.
            value = value[0]
        target_type = (
            AttributeValue if annotation in (AttributeValue, AttributeValue | None) else None
        )
        kwargs[field] = _decode(target_type, value)
    try:
        return cls(**kwargs)
    except ValidationError:
        # A known @type whose record doesn't fit the profile shape (e.g. a
        # server strips relationship endpoints): keep it opaquely rather than
        # fail the whole read, matching the passthrough guarantee.
        logger.warning("%s record %s does not fit the profile shape; kept opaque", type_name, eid)
        return OpaqueElement(element_id=parsed_id, type_name=type_name, raw=dict(record))


def _membership_ref(record: dict[str, Any], *keys: str) -> UUID | None:
    """First resolvable ``{"@id"}`` (scalar or single-element list) among keys."""
    for key in keys:
        value = record.get(key)
        if isinstance(value, list) and len(value) == 1:
            value = value[0]
        if isinstance(value, dict) and isinstance(value.get("@id"), str):
            return _parse_uuid(value["@id"], context=f"{OWNING_MEMBERSHIP_TYPE}.{key}")
    return None


def _check_ownership_cycles(owners: dict[UUID, UUID]) -> None:
    visited: set[UUID] = set()
    for start in owners:
        if start in visited:
            continue
        path: set[UUID] = set()
        current: UUID | None = start
        while current is not None and current in owners:
            if current in path:
                raise InterchangeError(f"ownership cycle detected involving element {current}")
            if current in visited:
                break
            path.add(current)
            visited.add(current)
            current = owners[current]


def model_from_json(data: list[dict[str, Any]] | str | Path) -> Model:
    """Build a Model from a record list, a JSON string, or a file path."""
    if isinstance(data, Path):
        try:
            records = json.loads(data.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise InterchangeError(f"invalid JSON in {data}: {exc}") from exc
    elif isinstance(data, str):
        stripped = data.lstrip()
        text = data if stripped.startswith(("[", "{")) else Path(data).read_text(encoding="utf-8")
        try:
            records = json.loads(text)
        except json.JSONDecodeError as exc:
            raise InterchangeError(f"invalid interchange JSON: {exc}") from exc
    else:
        records = data
    if not isinstance(records, list):
        raise InterchangeError("interchange JSON must be a list of records")

    model = Model()
    owners: dict[UUID, UUID] = {}
    for record in records:
        if not isinstance(record, dict):
            raise InterchangeError(
                f"interchange record must be a JSON object, got {type(record).__name__}"
            )
        if record.get("@type") == OWNING_MEMBERSHIP_TYPE:
            # Servers speaking the full abstract syntax carry ownership as
            # OwningMembership records; fold them into the owner map instead
            # of keeping them as elements.
            member = _membership_ref(record, "memberElement", "ownedMemberElement")
            owner = _membership_ref(record, "membershipOwningNamespace", "owningRelatedElement")
            if member is not None and owner is not None:
                owners[member] = owner
            else:
                logger.warning(
                    "%s %s without resolvable ends; dropped",
                    OWNING_MEMBERSHIP_TYPE,
                    record.get("@id"),
                )
            continue
        element = record_to_element(record)
        if element.element_id in model.elements:
            raise InterchangeError(f"duplicate element @id {element.element_id}")
        model.elements[element.element_id] = element
        owning = record.get("owningRelatedElement")
        if isinstance(owning, dict) and "@id" in owning:
            owners[element.element_id] = _parse_uuid(
                owning["@id"], context=f"{element.element_id}.owningRelatedElement"
            )

    active_owners = {
        eid: oid for eid, oid in owners.items() if eid in model.elements and oid in model.elements
    }
    _check_ownership_cycles(active_owners)
    for eid, oid in active_owners.items():
        model.owner[eid] = oid
        model.owned.setdefault(oid, []).append(eid)
    model.roots = [eid for eid in model.elements if eid not in model.owner]
    return model
