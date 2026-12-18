"""A thin, hand-written client for the OMG Systems Modeling API.

Covers the read paths (projects, branches, commits, elements, queries) plus
creating projects/branches, deleting projects, and pushing models as commits,
with RFC-5988 ``Link: rel="next"`` pagination and transient retry support.
Hand-written on purpose: the official generated Python client is LGPL and
unmaintained; this one is small, strictly typed, and returns sysml2kit models.
"""

from __future__ import annotations

import re
import time
import types
import uuid
from typing import Any, Self
from urllib.parse import quote

import httpx

from sysml2kit.interchange import model_from_json, model_to_json
from sysml2kit.interchange.typemap import (
    BRANCH_TYPE,
    COMMIT_TYPE,
    DATA_VERSION_TYPE,
    DEPENDENCY_TYPE,
    DERIVE_REQUIREMENT_TYPE,
    OWNING_MEMBERSHIP_TYPE,
    PROJECT_TYPE,
    QUERY_TYPE,
    VERIFY_REQUIREMENT_TYPE,
)
from sysml2kit.model.container import Model

from .errors import ApiError
from .models import Branch, Commit, Project

#: Deterministic ids for pushed OwningMembership records.
_MEMBERSHIP_NAMESPACE = uuid.UUID("6ba7b811-9dad-11d1-80b4-00c04fd430c8")
_LINK_NEXT_RE = re.compile(r'<([^>]+)>\s*;\s*[^,]*rel="?next"?')
_RETRYABLE_STATUSES = frozenset({429, 502, 503, 504})
_MAX_PAGES = 1000


def _seg(value: str) -> str:
    return quote(value, safe="")


def _next_link(response: httpx.Response) -> str | None:
    header = response.headers.get("Link") or response.headers.get("link")
    if not header:
        return None
    match = _LINK_NEXT_RE.search(header)
    return match.group(1) if match else None


class SysMLApiClient:
    """Synchronous client; use as a context manager to reuse one connection."""

    def __init__(
        self,
        base_url: str,
        *,
        token: str | None = None,
        timeout: float = 30.0,
        max_retries: int = 2,
        page_size: int | None = None,
    ) -> None:
        if not base_url or not base_url.startswith(("http://", "https://")):
            raise ValueError(f"base_url must start with http:// or https://, got {base_url!r}")
        headers = {"Accept": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self._base_url = base_url.rstrip("/")
        self._max_retries = max(0, max_retries)
        self._page_size = page_size
        self._client = httpx.Client(base_url=self._base_url, headers=headers, timeout=timeout)

    # ------------------------------------------------------------- lifecycle
    def close(self) -> None:
        """Close the underlying connection pool."""
        self._client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: types.TracebackType | None,
    ) -> None:
        self.close()

    # ------------------------------------------------------------- plumbing
    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: Any = None,
        retry: bool = False,
    ) -> httpx.Response:
        attempts = (self._max_retries + 1) if retry else 1
        last_exc: Exception | None = None
        for attempt in range(attempts):
            try:
                response = self._client.request(method, path, params=params, json=json_body)
            except httpx.HTTPError as exc:
                last_exc = exc
                if attempt + 1 < attempts:
                    time.sleep(0.2 * (2**attempt))
                    continue
                raise ApiError(0, f"request failed: {exc}") from exc
            if response.status_code in _RETRYABLE_STATUSES and attempt + 1 < attempts:
                time.sleep(0.2 * (2**attempt))
                continue
            if response.status_code >= 400:
                raise ApiError(response.status_code, response.text)
            return response
        raise ApiError(0, f"request failed: {last_exc}")

    def _get(self, path: str, *, params: dict[str, Any] | None = None) -> Any:
        response = self._request("GET", path, params=params, retry=True)
        return response.json()

    def _next_url(self, response: httpx.Response) -> str | None:
        """Resolve the next-page link, refusing any origin but the configured server.

        The client attaches the bearer token to every request, so following a
        link to another host would hand that host the token.
        """
        link = _next_link(response)
        if link is None:
            return None
        base = httpx.URL(self._base_url)
        target = response.url.join(link)
        if (base.scheme, target.scheme, target.port) == ("https", "http", None):
            # Servers behind a TLS-terminating proxy advertise http links.
            target = target.copy_with(scheme="https")
        if (target.scheme, target.host, target.port) != (base.scheme, base.host, base.port):
            raise ApiError(
                0, f"refusing next-page link to {target.scheme}://{target.netloc.decode()}"
            )
        return str(target)

    def _get_paginated(self, path: str) -> list[Any]:
        """Follow RFC-5988 ``Link: <...>; rel="next"`` pagination across all pages."""
        items: list[Any] = []
        next_url: str | None = path
        params: dict[str, Any] | None = (
            {"page[size]": self._page_size} if self._page_size is not None else None
        )
        seen_urls: set[str] = set()
        for _ in range(_MAX_PAGES):
            if next_url is None or next_url in seen_urls:
                break
            seen_urls.add(next_url)
            response = self._request("GET", next_url, params=params, retry=True)
            params = None  # subsequent Link URLs already embed query parameters
            body = response.json()
            if isinstance(body, list):
                items.extend(body)
            else:
                items.append(body)
            next_url = self._next_url(response)
        return items

    def _post(self, path: str, payload: Any, *, params: dict[str, Any] | None = None) -> Any:
        response = self._request("POST", path, params=params, json_body=payload, retry=False)
        return response.json()

    def _delete(self, path: str) -> None:
        self._request("DELETE", path, retry=False)

    # ---------------------------------------------------------------- reads
    def list_projects(self) -> list[Project]:
        """List projects on the server (follows pagination)."""
        return [Project.model_validate(item) for item in self._get_paginated("/projects")]

    def get_project(self, project_id: str) -> Project:
        """Fetch one project."""
        return Project.model_validate(self._get(f"/projects/{_seg(project_id)}"))

    def list_branches(self, project_id: str) -> list[Branch]:
        """List a project's branches (follows pagination)."""
        return [
            Branch.model_validate(item)
            for item in self._get_paginated(f"/projects/{_seg(project_id)}/branches")
        ]

    def list_commits(self, project_id: str) -> list[Commit]:
        """List a project's commits (follows pagination)."""
        return [
            Commit.model_validate(item)
            for item in self._get_paginated(f"/projects/{_seg(project_id)}/commits")
        ]

    def get_commit(self, project_id: str, commit_id: str) -> Commit:
        """Fetch one commit."""
        return Commit.model_validate(
            self._get(f"/projects/{_seg(project_id)}/commits/{_seg(commit_id)}")
        )

    def get_element(self, project_id: str, commit_id: str, element_id: str) -> dict[str, Any]:
        """Fetch one element's raw interchange record."""
        record = self._get(
            f"/projects/{_seg(project_id)}/commits/{_seg(commit_id)}/elements/{_seg(element_id)}"
        )
        return dict(record)

    def list_elements(self, project_id: str, commit_id: str) -> Model:
        """Fetch every element at a commit (paginated) and build a Model from them."""
        records = self._get_paginated(
            f"/projects/{_seg(project_id)}/commits/{_seg(commit_id)}/elements"
        )
        return model_from_json(records)

    def query_elements(
        self,
        project_id: str,
        commit_id: str,
        *,
        where: dict[str, Any] | None = None,
        select: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Execute an OMG Systems Modeling API query against a commit."""
        payload: dict[str, Any] = {"@type": QUERY_TYPE}
        if where is not None:
            payload["where"] = where
        if select is not None:
            payload["select"] = select
        result = self._post(
            f"/projects/{_seg(project_id)}/query-results",
            payload,
            params={"commitId": commit_id},
        )
        return list(result) if isinstance(result, list) else [dict(result)]

    # --------------------------------------------------------------- writes
    def create_project(self, name: str, *, description: str | None = None) -> Project:
        """Create a project."""
        payload: dict[str, Any] = {"@type": PROJECT_TYPE, "name": name}
        if description:
            payload["description"] = description
        return Project.model_validate(self._post("/projects", payload))

    def delete_project(self, project_id: str) -> None:
        """Delete a project."""
        self._delete(f"/projects/{_seg(project_id)}")

    def create_branch(self, project_id: str, name: str, *, head: str | None = None) -> Branch:
        """Create a branch within a project."""
        payload: dict[str, Any] = {"@type": BRANCH_TYPE, "name": name}
        if head is not None:
            payload["head"] = {"@id": head}
        return Branch.model_validate(self._post(f"/projects/{_seg(project_id)}/branches", payload))

    @staticmethod
    def _to_server_record(record: dict[str, Any]) -> dict[str, Any]:
        """Adapt one interchange record to the pilot server's dialect.

        The abstract syntax types relationship ``source``/``target`` as lists
        of related elements; sysml2kit's records carry a single ``{"@id"}``
        (a documented profile simplification). Wrap them on the way out; the
        interchange reader unwraps single-element lists on the way back.
        """
        adapted = dict(record)
        for key in ("source", "target", "definition"):
            value = adapted.get(key)
            if isinstance(value, dict) and set(value) == {"@id"}:
                adapted[key] = [value]
        # Profile simplifications with no server-side shape are dropped on
        # push (multiplicity is opaque text here, a Multiplicity element
        # there). Fidelity lives in interchange JSON files, not the server.
        adapted.pop("multiplicity", None)
        # RequirementUsage/RequirementDefinition `text` is List<String> there.
        if isinstance(adapted.get("text"), str):
            adapted["text"] = [adapted["text"]]
        # The pilot's type vocabulary has no DeriveRequirementUsage or
        # VerifyRequirementUsage; those push as Dependency (client/supplier).
        # Preserve a verify_/derive_ prefix on declaredName so pull can
        # distinguish them when needed.
        if adapted.get("@type") in (DERIVE_REQUIREMENT_TYPE, VERIFY_REQUIREMENT_TYPE):
            prefix = "verify_" if adapted["@type"] == VERIFY_REQUIREMENT_TYPE else "derive_"
            if not adapted.get("declaredName"):
                adapted["declaredName"] = f"{prefix}{record.get('@id', '')[:8]}"
            adapted["@type"] = DEPENDENCY_TYPE
            adapted["client"] = adapted.pop("source", None) or []
            adapted["supplier"] = adapted.pop("target", None) or []
        return adapted

    def push_model(
        self,
        project_id: str,
        model: Model,
        *,
        branch: str | None = None,
        message: str | None = None,
    ) -> Commit:
        """Push a model as one or two commits (elements, then ownership).

        The pilot re-mints element ids and resolves references only against
        already-committed rows, so ownership cannot ride along with the
        elements. Each element therefore carries its local id in
        ``aliasIds``; after the element commit, the aliases map local ids to
        server-minted ids and a second commit adds one ``OwningMembership``
        per ownership pair. A model without ownership pushes as a single
        commit. The returned commit is the head (the membership commit when
        one was needed).
        """
        change = []
        for record in model_to_json(model):
            adapted = self._to_server_record(record)
            adapted["aliasIds"] = [record["@id"]]
            change.append({"@type": DATA_VERSION_TYPE, "payload": adapted})
        payload: dict[str, Any] = {"@type": COMMIT_TYPE, "change": change}
        if message:
            payload["description"] = message
        path = f"/projects/{_seg(project_id)}/commits"
        params = {"branchId": branch} if branch else None
        element_commit = Commit.model_validate(self._post(path, payload, params=params))
        if not model.owner:
            return element_commit

        try:
            minted: dict[str, str] = {}
            listing = self._get_paginated(
                f"/projects/{_seg(project_id)}/commits/{_seg(element_commit.id)}/elements"
            )
            for summary in listing:
                record = summary
                if "aliasIds" not in record:
                    record = self.get_element(project_id, element_commit.id, summary["@id"])
                for alias in record.get("aliasIds") or []:
                    minted[str(alias)] = record["@id"]

            memberships = []
            for member, owner in model.owner.items():
                member_id, owner_id = minted.get(str(member)), minted.get(str(owner))
                if member_id is None or owner_id is None:
                    continue  # e.g. an element the server rejected
                memberships.append(
                    {
                        "@type": DATA_VERSION_TYPE,
                        "payload": {
                            "@type": OWNING_MEMBERSHIP_TYPE,
                            "@id": str(uuid.uuid5(_MEMBERSHIP_NAMESPACE, f"{owner}->{member}")),
                            "memberElement": {"@id": member_id},
                            "membershipOwningNamespace": {"@id": owner_id},
                        },
                    }
                )
            if not memberships:
                return element_commit
            ownership_payload: dict[str, Any] = {
                "@type": COMMIT_TYPE,
                "previousCommit": {"@id": element_commit.id},
                "change": memberships,
            }
            if message:
                ownership_payload["description"] = f"{message} (ownership)"
            return Commit.model_validate(self._post(path, ownership_payload, params=params))
        except ApiError as exc:
            raise ApiError(
                exc.status,
                f"phase-2 ownership commit failed after element commit {element_commit.id}: "
                f"{exc.detail}",
            ) from exc

    def head_commit(self, project_id: str, *, branch: str | None = None) -> Commit:
        """Return the head commit of a branch (or newest commit); raises ApiError if empty."""
        if branch is not None:
            branches = self.list_branches(project_id)
            match = next((b for b in branches if b.id == branch or b.name == branch), None)
            if match is None:
                raise ApiError(404, f"project {project_id} has no branch {branch!r}")
            if not match.head:
                raise ApiError(404, f"branch {branch!r} in project {project_id} has no head commit")
            return self.get_commit(project_id, match.head)
        commits = self.list_commits(project_id)
        if not commits:
            raise ApiError(404, f"project {project_id} has no commits")
        return commits[-1]
