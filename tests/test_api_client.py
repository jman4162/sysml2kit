import httpx
import pytest
import respx

from sysml2kit.api import ApiError, SysMLApiClient
from sysml2kit.interchange import model_to_json
from sysml2kit.model import Model

BASE = "https://sysml.example.test"


@respx.mock
def test_list_projects():
    respx.get(f"{BASE}/projects").mock(
        return_value=httpx.Response(
            200, json=[{"@id": "p1", "name": "Demo"}, {"@id": "p2", "name": "Other"}]
        )
    )
    with SysMLApiClient(BASE) as client:
        projects = client.list_projects()
    assert [p.id for p in projects] == ["p1", "p2"]
    assert projects[0].name == "Demo"


@respx.mock
def test_bearer_token_sent():
    route = respx.get(f"{BASE}/projects").mock(return_value=httpx.Response(200, json=[]))
    with SysMLApiClient(BASE, token="sekrit") as client:
        client.list_projects()
    assert route.calls.last.request.headers["Authorization"] == "Bearer sekrit"


@respx.mock
def test_error_raises_api_error():
    respx.get(f"{BASE}/projects/missing").mock(
        return_value=httpx.Response(404, text="no such project")
    )
    with SysMLApiClient(BASE) as client, pytest.raises(ApiError) as excinfo:
        client.get_project("missing")
    assert excinfo.value.status == 404


@respx.mock
def test_list_elements_builds_model(vehicle: Model):
    records = model_to_json(vehicle)
    respx.get(f"{BASE}/projects/p1/commits/c1/elements").mock(
        return_value=httpx.Response(200, json=records)
    )
    with SysMLApiClient(BASE) as client:
        model = client.list_elements("p1", "c1")
    assert model_to_json(model) == records


@respx.mock
def test_push_model_sends_elements_then_ownership(vehicle: Model):
    import json

    route = respx.post(f"{BASE}/projects/p1/commits").mock(
        return_value=httpx.Response(200, json={"@id": "c9", "description": "push"})
    )
    # Phase two lists the committed elements to map aliasIds to minted ids.
    listing = [
        {"@id": f"srv-{record['@id']}", "aliasIds": [record["@id"]]}
        for record in model_to_json(vehicle)
    ]
    respx.get(f"{BASE}/projects/p1/commits/c9/elements").mock(
        return_value=httpx.Response(200, json=listing)
    )
    with SysMLApiClient(BASE) as client:
        commit = client.push_model("p1", vehicle, message="push")
    assert commit.id == "c9"

    element_body = json.loads(route.calls[0].request.content)
    assert element_body["@type"] == "Commit"
    assert len(element_body["change"]) == len(vehicle.elements)
    assert all(item["@type"] == "DataVersion" for item in element_body["change"])
    assert all(item["payload"]["aliasIds"] for item in element_body["change"])

    ownership_body = json.loads(route.calls[1].request.content)
    assert ownership_body["previousCommit"] == {"@id": "c9"}
    memberships = [item["payload"] for item in ownership_body["change"]]
    assert all(m["@type"] == "OwningMembership" for m in memberships)
    assert len(memberships) == len(vehicle.owner)
    assert all(
        m["memberElement"]["@id"].startswith("srv-")
        and m["membershipOwningNamespace"]["@id"].startswith("srv-")
        for m in memberships
    )


@respx.mock
def test_branch_query_parameter(vehicle: Model):
    route = respx.post(f"{BASE}/projects/p1/commits", params={"branchId": "dev"}).mock(
        return_value=httpx.Response(200, json={"@id": "c1"})
    )
    respx.get(f"{BASE}/projects/p1/commits/c1/elements").mock(
        return_value=httpx.Response(200, json=[])
    )
    with SysMLApiClient(BASE) as client:
        client.push_model("p1", vehicle, branch="dev")
    assert route.called


@respx.mock
def test_create_project():
    respx.post(f"{BASE}/projects").mock(
        return_value=httpx.Response(200, json={"@id": "p3", "name": "New"})
    )
    with SysMLApiClient(BASE) as client:
        project = client.create_project("New")
    assert project.id == "p3"


@respx.mock
def test_pagination_follows_next_links():
    respx.get(f"{BASE}/projects", params={"page[after]": "p1"}).mock(
        return_value=httpx.Response(200, json=[{"@id": "p2", "name": "Two"}])
    )
    respx.get(f"{BASE}/projects").mock(
        return_value=httpx.Response(
            200,
            json=[{"@id": "p1", "name": "One"}],
            headers={"Link": f'<{BASE}/projects?page%5Bafter%5D=p1>; rel="next"'},
        )
    )
    with SysMLApiClient(BASE) as client:
        projects = client.list_projects()
    assert [p.id for p in projects] == ["p1", "p2"]


@respx.mock
def test_branch_head_query_delete_and_owning_project():
    respx.get(f"{BASE}/projects/p1").mock(
        return_value=httpx.Response(
            200, json={"@id": "p1", "name": "P", "defaultBranch": {"@id": "b-main"}}
        )
    )
    respx.get(f"{BASE}/projects/p1/branches").mock(
        return_value=httpx.Response(
            200, json=[{"@id": "b-main", "name": "main", "head": {"@id": "c-head"}}]
        )
    )
    respx.get(f"{BASE}/projects/p1/commits/c-head").mock(
        return_value=httpx.Response(200, json={"@id": "c-head", "owningProject": {"@id": "p1"}})
    )
    respx.post(f"{BASE}/projects/p1/branches").mock(
        return_value=httpx.Response(200, json={"@id": "b-dev", "name": "dev"})
    )
    respx.post(f"{BASE}/projects/p1/query-results", params={"commitId": "c-head"}).mock(
        return_value=httpx.Response(200, json=[{"@id": "e1", "@type": "PartUsage"}])
    )
    respx.delete(f"{BASE}/projects/p1").mock(return_value=httpx.Response(204))

    with SysMLApiClient(BASE) as client:
        proj = client.get_project("p1")
        assert proj.default_branch == "b-main"
        head = client.head_commit("p1", branch="main")
        assert head.id == "c-head"
        assert head.owning_project == "p1"
        branch = client.create_branch("p1", "dev", head="c-head")
        assert branch.id == "b-dev"
        rows = client.query_elements("p1", "c-head", where={"@type": "PartUsage"})
        assert len(rows) == 1
        client.delete_project("p1")


@respx.mock
def test_transient_retry_and_network_error_wrapping():
    route = respx.get(f"{BASE}/projects").mock(
        side_effect=[
            httpx.Response(503, text="busy"),
            httpx.Response(200, json=[{"@id": "p1"}]),
        ]
    )
    with SysMLApiClient(BASE, max_retries=1) as client:
        assert [p.id for p in client.list_projects()] == ["p1"]
    assert route.call_count == 2

    respx.get(f"{BASE}/projects/fail").mock(side_effect=httpx.ConnectError("refused"))
    with SysMLApiClient(BASE, max_retries=0) as client, pytest.raises(ApiError, match="refused"):
        client.get_project("fail")


def _page(link):
    return httpx.Response(200, json=[{"@id": "p1", "name": "A"}], headers={"Link": link})


@respx.mock
def test_pagination_never_sends_the_token_to_another_host():
    respx.get(f"{BASE}/projects").mock(
        return_value=_page('<https://elsewhere.example.test/projects?page=2>; rel="next"')
    )
    other = respx.get("https://elsewhere.example.test/projects").mock(
        return_value=httpx.Response(200, json=[])
    )
    with SysMLApiClient(BASE, token="sekrit") as client, pytest.raises(ApiError, match="next"):
        client.list_projects()
    assert not other.called


@respx.mock
def test_pagination_refuses_another_port():
    respx.get(f"{BASE}/projects").mock(
        return_value=_page('<https://sysml.example.test:8443/projects?page=2>; rel="next"')
    )
    with SysMLApiClient(BASE) as client, pytest.raises(ApiError, match="next"):
        client.list_projects()


@respx.mock
def test_pagination_upgrades_http_links_from_a_tls_proxy():
    respx.get(f"{BASE}/projects", params={"page": "2"}).mock(
        return_value=httpx.Response(200, json=[{"@id": "p2", "name": "B"}])
    )
    respx.get(f"{BASE}/projects").mock(
        return_value=_page('<http://sysml.example.test/projects?page=2>; rel="next"')
    )
    with SysMLApiClient(BASE) as client:
        assert [p.id for p in client.list_projects()] == ["p1", "p2"]


@respx.mock
def test_pagination_resolves_relative_links_under_a_base_path():
    respx.get(f"{BASE}/api/projects", params={"page": "2"}).mock(
        return_value=httpx.Response(200, json=[{"@id": "p2", "name": "B"}])
    )
    respx.get(f"{BASE}/api/projects").mock(return_value=_page('</api/projects?page=2>; rel="next"'))
    with SysMLApiClient(f"{BASE}/api") as client:
        assert [p.id for p in client.list_projects()] == ["p1", "p2"]
