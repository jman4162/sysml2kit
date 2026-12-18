# API client

`sysml2kit.api.SysMLApiClient` is a hand-written httpx client for the OMG
Systems Modeling API and Services endpoints (the REST binding any conformant
model server exposes).

```python
from sysml2kit.api import SysMLApiClient

with SysMLApiClient("https://models.example.com", token="…") as client:
    for project in client.list_projects():
        print(project.id, project.name, project.default_branch)
    commit = client.head_commit(project_id, branch="main")
    model = client.list_elements(project_id, commit.id)  # paginated -> sysml2kit Model
    client.push_model(project_id, model, branch="main", message="update")
```

Covered endpoints: `list_projects`, `get_project`, `create_project`,
`delete_project`, `list_branches`, `create_branch`, `list_commits`,
`get_commit`, `head_commit` (branch-aware), `get_element`, `list_elements`
(returns a `Model` via the interchange reader), `query_elements`, and
`push_model` (two-phase commit pushing elements with `aliasIds` followed by
`OwningMembership` records).

All list endpoints follow RFC-5988 `Link: <...>; rel="next"` pagination
automatically and retry transient `429`/`502`/`503`/`504` and transport errors.
Failures raise `ApiError(status, detail)`. The client sends the bearer token
to whatever base URL you configure; use HTTPS.

## Local live server and the pilot dialect

`docker compose -f docker/compose.yaml up -d` starts the pilot
implementation (sha-pinned image + postgres); `scripts/wait_for_api.sh`
polls until it answers, and `SYSML2KIT_API_URL=http://localhost:9000
pytest -m api` runs the live round-trip suite (a weekly advisory workflow
does the same in CI). The CLI mirrors the client:

```bash
export SYSML2KIT_API_URL=http://localhost:9000
sysml2kit api projects
sysml2kit api branches demo
sysml2kit api commits demo
sysml2kit api push model.json --project demo --create
sysml2kit api pull demo --branch main -o pulled.json
```

The pilot speaks the full abstract syntax, so `push_model` adapts records on
the way out (two commits: elements with `aliasIds`, then `OwningMembership`
records mapped to server-minted IDs) and the interchange reader folds
`OwningMembership` back into the owner map on read. What survives a server
round trip: element kinds, names, short names, requirement text, and
ownership. What degrades (documented pilot-dialect differences — full
fidelity lives in interchange JSON files): verify/derive kinds push as
`Dependency` (carrying `verify_`/`derive_` names), multiplicity and doc
strings are dropped by the pilot, and element ids are server-minted.
