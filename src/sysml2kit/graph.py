"""NetworkX export (``pip install sysml2kit[graph]``)."""

from __future__ import annotations

from typing import Any

from sysml2kit.model.base import Ref, Relationship
from sysml2kit.model.container import Model
from sysml2kit.model.metadata import MetadataUsage
from sysml2kit.model.structure import ConnectionUsage


def to_networkx(model: Model, *, include_refs: bool = False) -> Any:
    """Build a directed multigraph: ownership, relationships, and connections become edges.

    Uses :class:`networkx.MultiDiGraph` so parallel edges between the same pair
    (for example ``SatisfyRelationship`` and ``AllocateRelationship``) are both
    preserved. Nodes are element-id strings with ``kind``, ``name``, and
    ``qualified_name`` attributes; dangling references are skipped rather than
    synthesizing untyped phantom nodes. Pass ``include_refs=True`` to also emit
    ``definition``, ``subject``, and ``annotates`` edges.
    """
    try:
        import networkx as nx
    except ImportError as exc:
        raise ImportError(
            "graph export needs the 'graph' extra: pip install sysml2kit[graph]"
        ) from exc

    graph = nx.MultiDiGraph()
    for eid, element in model.elements.items():
        graph.add_node(
            str(eid),
            kind=type(element).__name__,
            name=element.label,
            qualified_name=model.qualified_name(eid),
        )
    for child, owner in model.owner.items():
        if owner in model.elements and child in model.elements:
            graph.add_edge(str(owner), str(child), kind="owns")
    for element in model.iter_elements():
        if isinstance(element, Relationship):
            if element.source.target in model.elements and element.target.target in model.elements:
                graph.add_edge(
                    str(element.source.target),
                    str(element.target.target),
                    kind=type(element).__name__,
                )
        elif (
            isinstance(element, ConnectionUsage)
            and element.source is not None
            and element.target is not None
            and element.source.target in model.elements
            and element.target.target in model.elements
        ):
            graph.add_edge(
                str(element.source.target),
                str(element.target.target),
                kind="ConnectionUsage",
                name=element.declared_name or "",
            )
        if include_refs:
            if (
                isinstance(element, MetadataUsage)
                and element.annotated is not None
                and element.annotated.target in model.elements
            ):
                graph.add_edge(
                    str(element.element_id),
                    str(element.annotated.target),
                    kind="annotates",
                )
            for field in ("definition", "subject"):
                ref = getattr(element, field, None)
                if isinstance(ref, Ref) and ref.target in model.elements:
                    graph.add_edge(str(element.element_id), str(ref.target), kind=field)
    return graph
