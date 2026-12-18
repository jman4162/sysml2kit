"""Mermaid diagram output.

Two views: the ownership tree (packages/parts/ports) and the traceability
graph (requirements, parts, analyses; satisfy/verify/derive/allocate edges).
Node ids derive from qualified names, so output is deterministic and diffs
cleanly. Both mkdocs-material and Claude artifacts render mermaid fences.
"""

from __future__ import annotations

import hashlib
import re
from uuid import UUID

from sysml2kit.model.analysis import AnalysisCaseUsage, VerificationCaseUsage
from sysml2kit.model.base import Element, Relationship
from sysml2kit.model.container import Model
from sysml2kit.model.relations import (
    AllocateRelationship,
    DeriveRelationship,
    SatisfyRelationship,
    VerifyRelationship,
)
from sysml2kit.model.requirements import RequirementUsage
from sysml2kit.model.structure import Package, PartUsage, PortUsage

_EDGE_STYLE: dict[type[Relationship], str] = {
    SatisfyRelationship: "-- satisfy -->",
    VerifyRelationship: "-. verify .->",
    DeriveRelationship: "-. derive .->",
    AllocateRelationship: "== allocate ==>",
}

_MERMAID_RESERVED = frozenset(
    {
        "end",
        "subgraph",
        "graph",
        "flowchart",
        "class",
        "classDef",
        "style",
        "linkStyle",
        "click",
        "default",
    }
)


def _raw_node_id(model: Model, element: Element) -> str:
    candidate = re.sub(r"[^A-Za-z0-9_]", "_", model.qualified_name(element))
    if not candidate or candidate[0].isdigit() or candidate in _MERMAID_RESERVED:
        return f"n_{candidate}"
    return candidate


def _node_id_map(model: Model) -> dict[UUID, str]:
    """Assign collision-free, Mermaid-safe node IDs to all elements."""
    buckets: dict[str, list[Element]] = {}
    for el in model.iter_elements():
        buckets.setdefault(_raw_node_id(model, el), []).append(el)
    mapping: dict[UUID, str] = {}
    for base, elements in buckets.items():
        if len(elements) == 1:
            mapping[elements[0].element_id] = base
        else:
            for el in elements:
                digest = hashlib.sha256(model.qualified_name(el).encode("utf-8")).hexdigest()[:6]
                mapping[el.element_id] = f"{base}_{digest}"
    return mapping


def _label(element: Element) -> str:
    text = element.declared_short_name or element.declared_name or "unnamed"
    return text.replace('"', "'").replace("\r\n", " ").replace("\n", " ").replace("\r", " ")


def to_mermaid_tree(model: Model) -> str:
    """Render the package/part/port ownership tree as a mermaid flowchart."""
    lines = ["flowchart TD"]
    kinds = (Package, PartUsage, PortUsage)
    shapes = {Package: ('["{}"]', ""), PartUsage: ('("{}")', ""), PortUsage: ('(["{}"])', "")}
    ids = _node_id_map(model)
    for element in model.iter_elements():
        if not isinstance(element, kinds):
            continue
        nid = ids[element.element_id]
        shape = shapes[type(element)][0]
        lines.append(f"    {nid}{shape.format(_label(element))}")
        owner = model.owner_of(element)
        while owner is not None and not isinstance(owner, kinds):
            owner = model.owner_of(owner)
        if owner is not None:
            lines.append(f"    {ids[owner.element_id]} --> {nid}")
    return "\n".join(lines) + "\n"


def to_mermaid_trace(model: Model, *, include_untraced: bool = False) -> str:
    """Render the requirement traceability graph as a mermaid flowchart.

    Pass ``include_untraced=True`` to also show requirements that have no
    traceability links yet.
    """
    lines = ["flowchart LR"]
    ids = _node_id_map(model)
    interesting: set[UUID] = set()
    edges: list[str] = []
    for element in model.iter_elements():
        if not isinstance(element, Relationship) or type(element) not in _EDGE_STYLE:
            continue
        source = model.elements.get(element.source.target)
        target = model.elements.get(element.target.target)
        if source is None or target is None:
            continue
        edges.append(
            f"    {ids[source.element_id]} {_EDGE_STYLE[type(element)]} {ids[target.element_id]}"
        )
        interesting.add(source.element_id)
        interesting.add(target.element_id)
    if include_untraced:
        for req in model.iter_elements(kind=RequirementUsage):
            interesting.add(req.element_id)
    for element in model.iter_elements():
        if element.element_id not in interesting:
            continue
        nid = ids[element.element_id]
        if isinstance(element, RequirementUsage):
            lines.append(f'    {nid}{{{{"{_label(element)}"}}}}')
        elif isinstance(element, AnalysisCaseUsage | VerificationCaseUsage):
            lines.append(f'    {nid}[/"{_label(element)}"/]')
        else:
            lines.append(f'    {nid}("{_label(element)}")')
    lines.extend(edges)
    return "\n".join(lines) + "\n"
