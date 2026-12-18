import pytest

pytest.importorskip("networkx", reason="graph extra not installed")

from uuid import uuid4

from sysml2kit.graph import to_networkx
from sysml2kit.model import Model, Ref, SatisfyRelationship, builder


def test_parallel_edges_preserved():
    model = Model()
    pkg = builder.pkg(model, "P")
    part = builder.part(model, "amp", owner=pkg)
    req = builder.req(model, "R1", "Gain", owner=pkg)
    builder.satisfy(model, source=part, target=req, owner=pkg)
    builder.allocate(model, source=part, target=req, owner=pkg)

    graph = to_networkx(model)
    assert graph.is_multigraph()
    edges = graph.get_edge_data(str(part.element_id), str(req.element_id))
    kinds = {data["kind"] for data in edges.values()}
    assert kinds == {"SatisfyRelationship", "AllocateRelationship"}


def test_connections_and_refs_included(vehicle: Model):
    graph = to_networkx(vehicle, include_refs=True)
    edge_kinds = {data["kind"] for _, _, data in graph.edges(data=True)}
    assert "owns" in edge_kinds
    assert "SatisfyRelationship" in edge_kinds
    assert "VerifyRelationship" in edge_kinds
    assert "ConnectionUsage" in edge_kinds
    assert "definition" in edge_kinds
    assert "subject" in edge_kinds


def test_dangling_ref_does_not_create_phantom_node(vehicle: Model):
    battery = vehicle.find(name="battery")[0]
    missing = uuid4()
    vehicle.add(SatisfyRelationship(source=Ref.to(battery), target=Ref(target=missing)))
    graph = to_networkx(vehicle)
    assert str(missing) not in graph.nodes
