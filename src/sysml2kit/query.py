"""Traceability and impact queries over a Model.

These answer the questions a requirements-driven workflow actually asks:
which requirements are unsatisfied or unverified, what is allocated where,
how requirements trace to parts, and what is impacted when an element changes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sysml2kit.model.base import Element
from sysml2kit.model.container import Model
from sysml2kit.model.relations import (
    AllocateRelationship,
    DeriveRelationship,
    SatisfyRelationship,
    VerifyRelationship,
)
from sysml2kit.model.requirements import RequirementUsage
from sysml2kit.model.structure import PartUsage


def _safe_resolve(model: Model, target: UUID) -> Element | None:
    return model.elements.get(target)


def requirements_in(model: Model, scope: Element | None = None) -> list[RequirementUsage]:
    """Return requirement usages in ownership DFS order, optionally under ``scope``."""
    if scope is None:
        return [
            el
            for el in model.iter_elements(kind=RequirementUsage)
            if isinstance(el, RequirementUsage)
        ]
    out: list[RequirementUsage] = []
    stack = list(reversed(model.owned_by(scope)))
    while stack:
        el = stack.pop()
        if isinstance(el, RequirementUsage):
            out.append(el)
        stack.extend(reversed(model.owned_by(el)))
    return out


def parts_of(model: Model, scope: Element | None = None) -> list[PartUsage]:
    """Return part usages in ownership DFS order, optionally under ``scope``."""
    if scope is None:
        return [el for el in model.iter_elements(kind=PartUsage) if isinstance(el, PartUsage)]
    out: list[PartUsage] = []
    stack = list(reversed(model.owned_by(scope)))
    while stack:
        el = stack.pop()
        if isinstance(el, PartUsage):
            out.append(el)
        stack.extend(reversed(model.owned_by(el)))
    return out


def satisfied_by(model: Model, requirement: RequirementUsage) -> list[Element]:
    """Return the elements recorded as satisfying this requirement."""
    rels = model.relationships(kind=SatisfyRelationship, target=requirement)
    return [el for rel in rels if (el := _safe_resolve(model, rel.source.target)) is not None]


def verified_by(model: Model, requirement: RequirementUsage) -> list[Element]:
    """Return the analyses/tests recorded as verifying this requirement."""
    rels = model.relationships(kind=VerifyRelationship, target=requirement)
    return [el for rel in rels if (el := _safe_resolve(model, rel.source.target)) is not None]


def derived_from(model: Model, requirement: RequirementUsage) -> list[RequirementUsage]:
    """Return the requirements this one derives from."""
    rels = model.relationships(kind=DeriveRelationship, source=requirement)
    return [
        el
        for rel in rels
        if isinstance(el := _safe_resolve(model, rel.target.target), RequirementUsage)
    ]


def unsatisfied_requirements(model: Model) -> list[RequirementUsage]:
    """Return requirements with no incoming satisfy relationship."""
    return [r for r in requirements_in(model) if not satisfied_by(model, r)]


def unverified_requirements(model: Model) -> list[RequirementUsage]:
    """Return requirements with no incoming verify relationship."""
    return [r for r in requirements_in(model) if not verified_by(model, r)]


def allocation_table(model: Model) -> list[tuple[Element, Element]]:
    """Return (allocated element, part) pairs for every allocate relationship."""
    out: list[tuple[Element, Element]] = []
    for rel in model.relationships(kind=AllocateRelationship):
        src = _safe_resolve(model, rel.source.target)
        tgt = _safe_resolve(model, rel.target.target)
        if src is not None and tgt is not None:
            out.append((src, tgt))
    return out


def impact_analysis(model: Model, element: Element | UUID) -> dict[str, list[str]]:
    """Trace upstream and downstream neighbors affected by changing ``element``.

    Follows satisfy, verify, derive, allocate, typing, subject, and metadata
    annotation edges transitively from ``element`` and returns qualified names
    grouped by relationship role.
    """
    eid = element if isinstance(element, UUID) else element.element_id
    if eid not in model.elements:
        raise KeyError(f"element {eid} is not in the model")

    # Build adjacency over relationships + typing/subject/annotation refs.
    adj: dict[UUID, set[UUID]] = {}
    for rel in model.relationships():
        s, t = rel.source.target, rel.target.target
        if s in model.elements and t in model.elements:
            adj.setdefault(s, set()).add(t)
            adj.setdefault(t, set()).add(s)
    for el in model.elements.values():
        for _, ref in model._refs_of(el):
            if ref.target in model.elements:
                adj.setdefault(el.element_id, set()).add(ref.target)
                adj.setdefault(ref.target, set()).add(el.element_id)

    visited: set[UUID] = {eid}
    queue: list[UUID] = [eid]
    while queue:
        cur = queue.pop(0)
        for nxt in adj.get(cur, ()):
            if nxt not in visited:
                visited.add(nxt)
                queue.append(nxt)
    visited.discard(eid)

    reqs: list[str] = []
    parts: list[str] = []
    analyses: list[str] = []
    other: list[str] = []
    from sysml2kit.model.analysis import AnalysisCaseUsage, VerificationCaseUsage

    for vid in sorted(visited, key=lambda u: model.qualified_name(u)):
        el = model.elements[vid]
        qname = model.qualified_name(el)
        if isinstance(el, RequirementUsage):
            reqs.append(qname)
        elif isinstance(el, PartUsage):
            parts.append(qname)
        elif isinstance(el, AnalysisCaseUsage | VerificationCaseUsage):
            analyses.append(qname)
        else:
            other.append(qname)
    return {
        "target": [model.qualified_name(eid)],
        "requirements": reqs,
        "parts": parts,
        "analyses": analyses,
        "other": other,
    }


def trace_summary(model: Model) -> dict[str, Any]:
    """Return coverage counts and gap lists for all requirements in ``model``."""
    reqs = requirements_in(model)
    unsat = unsatisfied_requirements(model)
    unver = unverified_requirements(model)
    total = len(reqs)
    return {
        "requirement_count": total,
        "part_count": len(parts_of(model)),
        "satisfied_count": total - len(unsat),
        "verified_count": total - len(unver),
        "satisfied_pct": round(100.0 * (total - len(unsat)) / total, 1) if total else 100.0,
        "verified_pct": round(100.0 * (total - len(unver)) / total, 1) if total else 100.0,
        "unsatisfied": [r.declared_short_name or r.label for r in unsat],
        "unverified": [r.declared_short_name or r.label for r in unver],
    }


@dataclass
class TraceMatrix:
    """Requirement-by-part grid of satisfy and allocate marks."""

    requirements: list[RequirementUsage] = field(default_factory=list)
    parts: list[PartUsage] = field(default_factory=list)
    #: (requirement_id, part_id) -> set of mark strings ("satisfy", "allocate").
    cells: dict[tuple[str, str], set[str]] = field(default_factory=dict)

    def render(self) -> str:
        """Render as a fixed-width text table."""
        if not self.requirements:
            return "(no requirements)"
        req_labels = [r.declared_short_name or r.label for r in self.requirements]
        part_labels = [p.label for p in self.parts]
        width = max((len(label) for label in req_labels), default=8) + 2
        col = max((len(label) for label in part_labels), default=8) + 2
        header = " " * width + "".join(label.ljust(col) for label in part_labels)
        lines = [header]
        for r, rl in zip(self.requirements, req_labels, strict=True):
            row = rl.ljust(width)
            for p in self.parts:
                marks = self.cells.get((str(r.element_id), str(p.element_id)), set())
                cell = ",".join(sorted(m[0].upper() for m in marks)) if marks else "."
                row += cell.ljust(col)
            lines.append(row)
        lines.append("(S=satisfy, A=allocate; '.'=no link)")
        return "\n".join(lines)


def trace_matrix(model: Model) -> TraceMatrix:
    """Build the requirement-to-part traceability matrix."""
    matrix = TraceMatrix(requirements=requirements_in(model), parts=parts_of(model))
    for rel in model.relationships(kind=SatisfyRelationship):
        source = _safe_resolve(model, rel.source.target)
        target = _safe_resolve(model, rel.target.target)
        if isinstance(target, RequirementUsage) and isinstance(source, PartUsage):
            matrix.cells.setdefault((str(target.element_id), str(source.element_id)), set()).add(
                "satisfy"
            )
    for rel in model.relationships(kind=AllocateRelationship):
        source = _safe_resolve(model, rel.source.target)
        target = _safe_resolve(model, rel.target.target)
        if isinstance(source, RequirementUsage) and isinstance(target, PartUsage):
            matrix.cells.setdefault((str(source.element_id), str(target.element_id)), set()).add(
                "allocate"
            )
    return matrix
