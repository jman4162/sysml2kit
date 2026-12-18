"""Fluent authoring helpers: the API humans and agents actually type.

Each helper constructs an element, registers it in the model under the given
owner, and returns it. The raw element classes stay the interchange-faithful
layer; nothing here adds state the classes lack.
"""

from __future__ import annotations

from typing import Literal

from sysml2kit.model.analysis import (
    AnalysisCaseDefinition,
    AnalysisCaseUsage,
    VerificationCaseDefinition,
    VerificationCaseUsage,
)
from sysml2kit.model.base import Element, Ref
from sysml2kit.model.container import Model
from sysml2kit.model.metadata import MetadataDefinition, MetadataUsage
from sysml2kit.model.relations import (
    AllocateRelationship,
    DeriveRelationship,
    SatisfyRelationship,
    VerifyRelationship,
)
from sysml2kit.model.requirements import (
    ConstraintUsage,
    RequirementDefinition,
    RequirementUsage,
)
from sysml2kit.model.structure import (
    AttributeDefinition,
    AttributeUsage,
    ConnectionUsage,
    InterfaceDefinition,
    Package,
    PartDefinition,
    PartUsage,
    PortDefinition,
    PortUsage,
)
from sysml2kit.model.values import AttributeValue


def pkg(
    model: Model,
    name: str,
    *,
    owner: Element | None = None,
    doc: str | None = None,
    imports: list[str] | None = None,
) -> Package:
    """Create a package."""
    return model.add(Package(declared_name=name, doc=doc, imports=list(imports or [])), owner=owner)


def part_def(
    model: Model, name: str, *, owner: Element | None = None, doc: str | None = None
) -> PartDefinition:
    """Create a part definition."""
    return model.add(PartDefinition(declared_name=name, doc=doc), owner=owner)


def part(
    model: Model,
    name: str,
    *,
    owner: Element | None = None,
    definition: Element | None = None,
    multiplicity: str | None = None,
    doc: str | None = None,
) -> PartUsage:
    """Create a part usage, optionally typed by a part definition."""
    usage = PartUsage(
        declared_name=name,
        definition=Ref.to(definition) if definition else None,
        multiplicity=multiplicity,
        doc=doc,
    )
    return model.add(usage, owner=owner)


def port_def(
    model: Model, name: str, *, owner: Element | None = None, doc: str | None = None
) -> PortDefinition:
    """Create a port definition."""
    return model.add(PortDefinition(declared_name=name, doc=doc), owner=owner)


def port(
    model: Model,
    name: str,
    *,
    owner: Element | None = None,
    definition: Element | None = None,
    doc: str | None = None,
) -> PortUsage:
    """Create a port usage on a part."""
    usage = PortUsage(
        declared_name=name,
        definition=Ref.to(definition) if definition else None,
        doc=doc,
    )
    return model.add(usage, owner=owner)


def interface_def(
    model: Model, name: str, *, owner: Element | None = None, doc: str | None = None
) -> InterfaceDefinition:
    """Create an interface definition."""
    return model.add(InterfaceDefinition(declared_name=name, doc=doc), owner=owner)


def connect(
    model: Model,
    source: Element,
    target: Element,
    *,
    owner: Element | None = None,
    name: str | None = None,
    definition: Element | None = None,
    doc: str | None = None,
) -> ConnectionUsage:
    """Create a connection between two ports (or parts)."""
    usage = ConnectionUsage(
        declared_name=name,
        definition=Ref.to(definition) if definition else None,
        source=Ref.to(source),
        target=Ref.to(target),
        doc=doc,
    )
    return model.add(usage, owner=owner)


def attr_def(
    model: Model,
    name: str,
    *,
    owner: Element | None = None,
    unit: str | None = None,
    doc: str | None = None,
) -> AttributeDefinition:
    """Create an attribute definition, optionally with a default unit."""
    return model.add(AttributeDefinition(declared_name=name, unit=unit, doc=doc), owner=owner)


def attr(
    model: Model,
    name: str,
    value: bool | float | str | None = None,
    *,
    owner: Element | None = None,
    unit: str | None = None,
    definition: Element | None = None,
    source: str | None = None,
    confidence: Literal["low", "medium", "high"] | None = None,
    doc: str | None = None,
) -> AttributeUsage:
    """Create an attribute usage holding a value with optional unit and provenance."""
    attr_val = (
        AttributeValue(value=value, unit=unit, source=source, confidence=confidence)
        if value is not None
        else None
    )
    usage = AttributeUsage(
        declared_name=name,
        definition=Ref.to(definition) if definition else None,
        value=attr_val,
        doc=doc,
    )
    return model.add(usage, owner=owner)


def req_def(
    model: Model, name: str, *, owner: Element | None = None, doc: str | None = None
) -> RequirementDefinition:
    """Create a requirement definition."""
    return model.add(RequirementDefinition(declared_name=name, doc=doc), owner=owner)


def req(
    model: Model,
    short_name: str | None,
    name: str,
    *,
    owner: Element | None = None,
    text: str | None = None,
    subject: Element | None = None,
    definition: Element | None = None,
    doc: str | None = None,
) -> RequirementUsage:
    """Create a requirement usage; ``short_name`` is the requirement id (e.g. REQ-001)."""
    usage = RequirementUsage(
        declared_short_name=short_name,
        declared_name=name,
        text=text,
        subject=Ref.to(subject) if subject else None,
        definition=Ref.to(definition) if definition else None,
        doc=doc,
    )
    return model.add(usage, owner=owner)


def constraint(
    model: Model,
    name: str | None = None,
    expression: str | None = None,
    *,
    owner: Element | None = None,
    doc: str | None = None,
) -> ConstraintUsage:
    """Create a constraint usage with an optional expression."""
    return model.add(
        ConstraintUsage(declared_name=name, expression=expression, doc=doc), owner=owner
    )


def analysis_def(
    model: Model, name: str, *, owner: Element | None = None, doc: str | None = None
) -> AnalysisCaseDefinition:
    """Create an analysis case definition."""
    return model.add(AnalysisCaseDefinition(declared_name=name, doc=doc), owner=owner)


def analysis(
    model: Model,
    name: str,
    *,
    owner: Element | None = None,
    subject: Element | None = None,
    objective: str | None = None,
    definition: Element | None = None,
    doc: str | None = None,
) -> AnalysisCaseUsage:
    """Create an analysis case usage."""
    usage = AnalysisCaseUsage(
        declared_name=name,
        subject=Ref.to(subject) if subject else None,
        objective=objective,
        definition=Ref.to(definition) if definition else None,
        doc=doc,
    )
    return model.add(usage, owner=owner)


def verification_def(
    model: Model, name: str, *, owner: Element | None = None, doc: str | None = None
) -> VerificationCaseDefinition:
    """Create a verification case definition."""
    return model.add(VerificationCaseDefinition(declared_name=name, doc=doc), owner=owner)


def verification(
    model: Model,
    name: str,
    *,
    owner: Element | None = None,
    subject: Element | None = None,
    objective: str | None = None,
    definition: Element | None = None,
    doc: str | None = None,
) -> VerificationCaseUsage:
    """Create a verification case usage."""
    usage = VerificationCaseUsage(
        declared_name=name,
        subject=Ref.to(subject) if subject else None,
        objective=objective,
        definition=Ref.to(definition) if definition else None,
        doc=doc,
    )
    return model.add(usage, owner=owner)


def metadata(
    model: Model,
    annotated: Element,
    values: dict[str, str | float | int | bool],
    *,
    owner: Element | None = None,
    name: str | None = None,
    definition: Element | None = None,
    doc: str | None = None,
) -> MetadataUsage:
    """Attach a key-value metadata annotation to an element.

    Default ownership is the annotated element's owner (package level): the
    ``about`` reference carries the attachment, and package-level placement
    is what survives the textual notation (metadata inside definition bodies
    is dropped by the parser). Passing ``definition`` types the usage by a
    ``metadata def``, which lets sibling annotations carry distinct names
    (a fidelity ladder) while sharing one annotation kind.
    """
    usage = MetadataUsage(
        declared_name=name,
        annotated=Ref.to(annotated),
        values=dict(values),
        definition=Ref.to(definition) if definition is not None else None,
        doc=doc,
    )
    default_owner = model.owner_of(annotated) or annotated
    return model.add(usage, owner=owner if owner is not None else default_owner)


def metadata_def(
    model: Model,
    name: str,
    *,
    owner: Element | None = None,
    doc: str | None = None,
) -> MetadataDefinition:
    """Add a reusable metadata annotation kind (``metadata def``)."""
    return model.add(MetadataDefinition(declared_name=name, doc=doc), owner=owner)


def satisfy(
    model: Model, *, source: Element, target: Element, owner: Element | None = None
) -> SatisfyRelationship:
    """Record that ``source`` (a design element) satisfies ``target`` (a requirement)."""
    rel = SatisfyRelationship(source=Ref.to(source), target=Ref.to(target))
    return model.add(rel, owner=owner if owner is not None else model.owner_of(source))


def verify(
    model: Model, *, source: Element, target: Element, owner: Element | None = None
) -> VerifyRelationship:
    """Record that ``source`` (an analysis/test) verifies ``target`` (a requirement)."""
    rel = VerifyRelationship(source=Ref.to(source), target=Ref.to(target))
    return model.add(rel, owner=owner if owner is not None else model.owner_of(source))


def derive(
    model: Model, *, source: Element, target: Element, owner: Element | None = None
) -> DeriveRelationship:
    """Record that requirement ``source`` derives from requirement ``target``."""
    rel = DeriveRelationship(source=Ref.to(source), target=Ref.to(target))
    return model.add(rel, owner=owner if owner is not None else model.owner_of(source))


def allocate(
    model: Model, *, source: Element, target: Element, owner: Element | None = None
) -> AllocateRelationship:
    """Record that ``source`` is allocated to ``target`` (a part)."""
    rel = AllocateRelationship(source=Ref.to(source), target=Ref.to(target))
    return model.add(rel, owner=owner if owner is not None else model.owner_of(source))
