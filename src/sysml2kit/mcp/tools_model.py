"""Model authoring, inspection, querying, and conversion MCP tools.

Rules (family convention): tool name is ``domain_verb``; inputs are flat
scalars with units in the Field description; outputs are JSON-safe dicts
with a "status" key; errors are returned, never raised; heavy imports live
inside function bodies; every path argument is confined to the configured
workspace root; blocking I/O runs in worker threads via ``asyncio.to_thread``.
"""

from __future__ import annotations

import asyncio
import json
import logging
from importlib import metadata as importlib_metadata
from typing import Annotated, Any

from pydantic import Field

from sysml2kit.mcp._common import load_model_file, resolve_path, save_model_file
from sysml2kit.mcp.server import get_mcp
from sysml2kit.model.base import Element
from sysml2kit.model.container import Model

logger = logging.getLogger(__name__)
mcp = get_mcp()

ModelPath = Annotated[str, Field(description="Model file path: .json interchange or .sysml text")]
AllowLossy = Annotated[
    bool,
    Field(
        description=(
            "Overwrite a .sysml input even if that deletes content the model cannot "
            "represent, such as comments and state machines"
        )
    ),
]
OutPath = Annotated[
    str, Field(description="Output file path inside workspace; parent dirs created")
]

LIBRARY_ENTRY_POINT_GROUP = "sysml2kit.libraries"
_DIFF_ENTRY_CAP = 200
_QUERY_RESULT_CAP = 200

_load = load_model_file


def _resolve_element_ref(model: Model, ref_text: str) -> Element:
    """Look up an element by qualified name, short name, or unique declared name."""
    found = model.find_by_qualified_name(ref_text)
    if found is not None:
        return found
    by_short = [el for el in model.elements.values() if el.declared_short_name == ref_text]
    if len(by_short) == 1:
        return by_short[0]
    by_name = [el for el in model.elements.values() if el.declared_name == ref_text]
    if len(by_name) == 1:
        return by_name[0]
    if len(by_name) > 1:
        candidates = ", ".join(model.qualified_name(e) for e in by_name[:5])
        raise ValueError(
            f"ambiguous element reference {ref_text!r}; use qualified name ({candidates})"
        )
    raise ValueError(f"element not found: {ref_text!r}")


def _apply_edit_operation(model: Model, op: dict[str, Any]) -> str:
    """Apply one structured authoring operation to ``model`` and return affected name."""
    from sysml2kit.model import AttributeUsage, AttributeValue, builder

    kind = op.get("op")
    if not isinstance(kind, str):
        raise TypeError("each edit operation must include a string 'op' field")

    def opt_ref(field: str) -> Element | None:
        raw = op.get(field)
        return _resolve_element_ref(model, str(raw)) if raw else None

    def req_ref(field: str) -> Element:
        raw = op.get(field)
        if not raw:
            raise ValueError(f"operation {kind!r} requires {field!r}")
        return _resolve_element_ref(model, str(raw))

    if kind == "add_package":
        el: Element = builder.pkg(
            model,
            str(op["name"]),
            owner=opt_ref("owner"),
            doc=op.get("doc"),
            imports=list(op.get("imports") or []),
        )
    elif kind == "add_part_def":
        el = builder.part_def(model, str(op["name"]), owner=opt_ref("owner"), doc=op.get("doc"))
    elif kind == "add_part":
        el = builder.part(
            model,
            str(op["name"]),
            owner=opt_ref("owner"),
            definition=opt_ref("definition"),
            multiplicity=op.get("multiplicity"),
            doc=op.get("doc"),
        )
    elif kind == "add_port_def":
        el = builder.port_def(model, str(op["name"]), owner=opt_ref("owner"), doc=op.get("doc"))
    elif kind == "add_port":
        el = builder.port(
            model,
            str(op["name"]),
            owner=opt_ref("owner"),
            definition=opt_ref("definition"),
            doc=op.get("doc"),
        )
    elif kind == "add_interface_def":
        el = builder.interface_def(
            model, str(op["name"]), owner=opt_ref("owner"), doc=op.get("doc")
        )
    elif kind == "add_connect":
        el = builder.connect(
            model,
            req_ref("source"),
            req_ref("target"),
            owner=opt_ref("owner"),
            name=op.get("name"),
            definition=opt_ref("definition"),
            doc=op.get("doc"),
        )
    elif kind == "add_attr_def":
        el = builder.attr_def(
            model,
            str(op["name"]),
            owner=opt_ref("owner"),
            unit=op.get("unit"),
            doc=op.get("doc"),
        )
    elif kind == "add_attr":
        el = builder.attr(
            model,
            str(op["name"]),
            op.get("value"),
            owner=opt_ref("owner"),
            unit=op.get("unit"),
            definition=opt_ref("definition"),
            source=op.get("source"),
            confidence=op.get("confidence"),
            doc=op.get("doc"),
        )
    elif kind == "set_attr":
        target_el = req_ref("target")
        if not isinstance(target_el, AttributeUsage):
            raise ValueError(
                f"set_attr target must be AttributeUsage, got {type(target_el).__name__}"
            )
        existing = target_el.value
        target_el.value = AttributeValue(
            value=op.get("value", existing.value if existing else None),
            unit=op.get("unit", existing.unit if existing else None),
            source=op.get("source", existing.source if existing else None),
            confidence=op.get("confidence", existing.confidence if existing else None),
        )
        return model.qualified_name(target_el)
    elif kind == "add_req_def":
        el = builder.req_def(model, str(op["name"]), owner=opt_ref("owner"), doc=op.get("doc"))
    elif kind == "add_req":
        el = builder.req(
            model,
            op.get("short_name"),
            str(op["name"]),
            owner=opt_ref("owner"),
            text=op.get("text"),
            subject=opt_ref("subject"),
            definition=opt_ref("definition"),
            doc=op.get("doc"),
        )
    elif kind == "add_constraint":
        el = builder.constraint(
            model,
            op.get("name"),
            op.get("expression"),
            owner=opt_ref("owner"),
            doc=op.get("doc"),
        )
    elif kind == "add_analysis_def":
        el = builder.analysis_def(model, str(op["name"]), owner=opt_ref("owner"), doc=op.get("doc"))
    elif kind == "add_analysis":
        el = builder.analysis(
            model,
            str(op["name"]),
            owner=opt_ref("owner"),
            subject=opt_ref("subject"),
            objective=op.get("objective"),
            definition=opt_ref("definition"),
            doc=op.get("doc"),
        )
    elif kind == "add_verification_def":
        el = builder.verification_def(
            model, str(op["name"]), owner=opt_ref("owner"), doc=op.get("doc")
        )
    elif kind == "add_verification":
        el = builder.verification(
            model,
            str(op["name"]),
            owner=opt_ref("owner"),
            subject=opt_ref("subject"),
            objective=op.get("objective"),
            definition=opt_ref("definition"),
            doc=op.get("doc"),
        )
    elif kind == "add_metadata_def":
        el = builder.metadata_def(model, str(op["name"]), owner=opt_ref("owner"), doc=op.get("doc"))
    elif kind == "add_metadata":
        el = builder.metadata(
            model,
            req_ref("annotated"),
            dict(op.get("values") or {}),
            owner=opt_ref("owner"),
            name=op.get("name"),
            definition=opt_ref("definition"),
            doc=op.get("doc"),
        )
    elif kind == "add_satisfy":
        el = builder.satisfy(
            model, source=req_ref("source"), target=req_ref("target"), owner=opt_ref("owner")
        )
    elif kind == "add_verify":
        el = builder.verify(
            model, source=req_ref("source"), target=req_ref("target"), owner=opt_ref("owner")
        )
    elif kind == "add_derive":
        el = builder.derive(
            model, source=req_ref("source"), target=req_ref("target"), owner=opt_ref("owner")
        )
    elif kind == "add_allocate":
        el = builder.allocate(
            model, source=req_ref("source"), target=req_ref("target"), owner=opt_ref("owner")
        )
    elif kind == "reparent":
        target_el = req_ref("target")
        model.reparent(target_el, opt_ref("new_owner"))
        return model.qualified_name(target_el)
    elif kind == "remove":
        target_el = req_ref("target")
        qname = model.qualified_name(target_el)
        model.remove(target_el)
        return qname
    else:
        raise ValueError(f"unknown edit op {kind!r}")
    return model.qualified_name(el)


def _discover_libraries() -> dict[str, Any]:
    providers: dict[str, Any] = {}
    for ep in importlib_metadata.entry_points(group=LIBRARY_ENTRY_POINT_GROUP):
        providers[ep.name] = ep
    return providers


@mcp.tool()
async def model_create(
    out: OutPath,
    package_name: Annotated[str, Field(description="Root package name")],
    doc: Annotated[str, Field(description="Optional package documentation")] = "",
    imports: Annotated[
        str, Field(description="Comma-separated package imports, e.g. 'ISQ::*,SI::*'")
    ] = "",
    stable_ids: Annotated[
        bool, Field(description="Assign deterministic UUIDv5 ids before saving")
    ] = True,
) -> dict[str, Any]:
    """Create a new SysML v2 model file (.json or .sysml) with a root package."""
    logger.info("model_create %s (%s)", out, package_name)

    def _run() -> dict[str, Any]:
        from sysml2kit.model import Model, builder

        model = Model()
        imp_list = [item.strip() for item in imports.split(",") if item.strip()]
        builder.pkg(model, package_name, doc=doc or None, imports=imp_list)
        saved = save_model_file(model, out, fmt="auto", stable_ids=stable_ids)
        return {
            "status": "ok",
            "out": str(saved),
            "package": package_name,
            "element_count": len(model.elements),
        }

    try:
        return await asyncio.to_thread(_run)
    except Exception as e:
        logger.exception("model_create failed")
        return {"error": str(e), "status": "failed"}


@mcp.tool()
async def model_edit(
    path: ModelPath,
    operations_json: Annotated[
        str,
        Field(
            description=(
                "JSON array of edit ops (add_package, add_part_def, add_part, add_port_def, "
                "add_port, add_interface_def, add_connect, add_attr_def, add_attr, set_attr, "
                "add_req_def, add_req, add_constraint, add_analysis_def, add_analysis, "
                "add_verification_def, add_verification, add_metadata_def, add_metadata, "
                "add_satisfy, add_verify, add_derive, add_allocate, reparent, remove), e.g. "
                '[{"op":"add_part","name":"battery","owner":"Vehicle"},'
                '{"op":"add_req","short_name":"REQ-1","name":"Range","owner":"Vehicle"},'
                '{"op":"add_satisfy","source":"Vehicle::battery","target":"REQ-1"}]'
            )
        ),
    ],
    out: Annotated[
        str, Field(description="Optional output path; empty overwrites input file")
    ] = "",
    stable_ids: Annotated[
        bool, Field(description="Rewrite ids as UUIDv5 name hashes before saving")
    ] = False,
    allow_lossy: AllowLossy = False,
) -> dict[str, Any]:
    """Apply a batch of structured authoring operations to a model and validate it."""
    logger.info("model_edit %s", path)

    def _run() -> dict[str, Any]:
        from sysml2kit.validation import validate

        ops = json.loads(operations_json)
        if not isinstance(ops, list):
            raise TypeError("operations_json must be a JSON array of operation objects")
        model = _load(path)
        touched: list[str] = []
        for op in ops:
            if not isinstance(op, dict):
                raise TypeError("each operation in operations_json must be a JSON object")
            touched.append(_apply_edit_operation(model, op))
        target = out or path
        saved = save_model_file(
            model,
            target,
            fmt="auto",
            stable_ids=stable_ids,
            inputs=(path,),
            allow_lossy=allow_lossy,
        )
        issues = validate(model)
        errors = sum(1 for i in issues if i.severity == "error")
        return {
            "status": "ok" if errors == 0 else "issues",
            "out": str(saved),
            "applied": len(touched),
            "touched": touched,
            "element_count": len(model.elements),
            "error_count": errors,
            "issues": [
                {"severity": i.severity, "rule_id": i.rule_id, "message": i.message} for i in issues
            ],
        }

    try:
        return await asyncio.to_thread(_run)
    except Exception as e:
        logger.exception("model_edit failed")
        return {"error": str(e), "status": "failed"}


@mcp.tool()
async def model_query(
    path: ModelPath,
    name: Annotated[str, Field(description="Filter by exact declared name; empty = any")] = "",
    kind: Annotated[
        str, Field(description="Filter by element class name (e.g. PartUsage); empty = any")
    ] = "",
    qualified_name: Annotated[
        str, Field(description="Inspect one element by exact qualified name; empty = list")
    ] = "",
    impact_of: Annotated[
        str, Field(description="Qualified name or id to run change-impact trace from; empty = skip")
    ] = "",
) -> dict[str, Any]:
    """Query elements by name/kind, inspect element details, or run change-impact analysis."""
    logger.info("model_query %s", path)

    def _run() -> dict[str, Any]:
        from sysml2kit.model import AttributeUsage, MetadataUsage
        from sysml2kit.query import impact_analysis

        model = _load(path)
        if impact_of:
            target = _resolve_element_ref(model, impact_of)
            return {"status": "ok", "impact": impact_analysis(model, target)}

        if qualified_name:
            el = _resolve_element_ref(model, qualified_name)
            attrs = {
                c.declared_name or c.label: (c.value.model_dump() if c.value is not None else None)
                for c in model.owned_by(el)
                if isinstance(c, AttributeUsage)
            }
            metas = [
                {"name": c.declared_name, "values": c.values}
                for c in model.iter_elements(kind=MetadataUsage)
                if isinstance(c, MetadataUsage)
                and c.annotated is not None
                and c.annotated.target == el.element_id
            ]
            return {
                "status": "ok",
                "element": {
                    "id": str(el.element_id),
                    "kind": type(el).__name__,
                    "qualified_name": model.qualified_name(el),
                    "declared_name": el.declared_name,
                    "declared_short_name": el.declared_short_name,
                    "doc": el.doc,
                    "children": [model.qualified_name(c) for c in model.owned_by(el)],
                    "attributes": attrs,
                    "metadata": metas,
                },
            }

        matches = []
        for el in model.iter_elements():
            if name and el.declared_name != name:
                continue
            if kind and type(el).__name__ != kind:
                continue
            matches.append(
                {
                    "id": str(el.element_id),
                    "kind": type(el).__name__,
                    "qualified_name": model.qualified_name(el),
                    "declared_name": el.declared_name,
                    "declared_short_name": el.declared_short_name,
                }
            )
        return {
            "status": "ok",
            "count": len(matches),
            "elements": matches[:_QUERY_RESULT_CAP],
            "truncated": len(matches) > _QUERY_RESULT_CAP,
        }

    try:
        return await asyncio.to_thread(_run)
    except Exception as e:
        logger.exception("model_query failed")
        return {"error": str(e), "status": "failed"}


@mcp.tool()
async def model_show(
    path: ModelPath,
    traceability: Annotated[
        bool, Field(description="Include the requirement-to-part trace matrix")
    ] = False,
) -> dict[str, Any]:
    """Summarize a model file: element tree, kind counts, optional trace matrix."""
    logger.info("model_show %s", path)

    def _run() -> dict[str, Any]:
        model = _load(path)
        counts: dict[str, int] = {}
        lines = []
        for element in model.iter_elements():
            counts[type(element).__name__] = counts.get(type(element).__name__, 0) + 1
            depth = 0
            current = model.owner.get(element.element_id)
            while current is not None:
                depth += 1
                current = model.owner.get(current)
            lines.append("    " * depth + f"{type(element).__name__}: {element.label}")
        result: dict[str, Any] = {
            "status": "ok",
            "element_count": len(model.elements),
            "kinds": counts,
            "tree": "\n".join(lines),
        }
        if traceability:
            from sysml2kit.query import trace_matrix

            result["trace_matrix"] = trace_matrix(model).render()
        logger.info("model_show ok: %d elements", len(model.elements))
        return result

    try:
        return await asyncio.to_thread(_run)
    except Exception as e:
        logger.exception("model_show failed")
        return {"error": str(e), "status": "failed"}


@mcp.tool()
async def model_validate(path: ModelPath) -> dict[str, Any]:
    """Validate a model file against the S2K rule set."""
    logger.info("model_validate %s", path)

    def _run() -> dict[str, Any]:
        from sysml2kit.validation import validate

        issues = validate(_load(path))
        payload = [
            {
                "severity": i.severity,
                "rule_id": i.rule_id,
                "message": i.message,
                "element_id": str(i.element_id) if i.element_id else None,
            }
            for i in issues
        ]
        errors = sum(1 for i in issues if i.severity == "error")
        warnings = sum(1 for i in issues if i.severity == "warning")
        logger.info("model_validate: %d errors, %d warnings", errors, warnings)
        return {
            "status": "ok" if errors == 0 else "issues",
            "issues": payload,
            "error_count": errors,
            "warning_count": warnings,
        }

    try:
        return await asyncio.to_thread(_run)
    except Exception as e:
        logger.exception("model_validate failed")
        return {"error": str(e), "status": "failed"}


@mcp.tool()
async def model_diff(
    path_a: ModelPath,
    path_b: ModelPath,
    by_name: Annotated[
        bool, Field(description="Match elements by qualified name instead of element id")
    ] = False,
) -> dict[str, Any]:
    """Compare two model files element by element."""
    logger.info("model_diff %s %s", path_a, path_b)

    def _run() -> dict[str, Any]:
        from sysml2kit.diff import diff_models

        entries = diff_models(_load(path_a), _load(path_b), by_name=by_name)
        payload = [
            {"kind": e.kind, "qualified_name": e.qualified_name, "detail": e.detail}
            for e in entries[:_DIFF_ENTRY_CAP]
        ]
        logger.info("model_diff: %d entries", len(entries))
        return {
            "status": "ok",
            "identical": not entries,
            "entry_count": len(entries),
            "entries": payload,
            "entries_truncated": len(entries) > _DIFF_ENTRY_CAP,
        }

    try:
        return await asyncio.to_thread(_run)
    except Exception as e:
        logger.exception("model_diff failed")
        return {"error": str(e), "status": "failed"}


@mcp.tool()
async def model_export(
    path: ModelPath,
    out: OutPath,
    to: Annotated[str, Field(description="Output format: json or sysml")] = "json",
    stable_ids: Annotated[
        bool, Field(description="Rewrite ids as UUIDv5 name hashes before export")
    ] = False,
    allow_lossy: AllowLossy = False,
) -> dict[str, Any]:
    """Convert a model file to interchange JSON or textual notation."""
    logger.info("model_export %s -> %s (%s)", path, out, to)

    def _run() -> dict[str, Any]:
        if to not in ("json", "sysml"):
            raise ValueError("to must be 'json' or 'sysml'")
        model = _load(path)
        saved = save_model_file(
            model,
            out,
            fmt=to,  # type: ignore[arg-type]
            stable_ids=stable_ids,
            inputs=(path,),
            allow_lossy=allow_lossy,
        )
        logger.info("model_export ok: %s", saved)
        return {
            "status": "ok",
            "out": str(saved),
            "format": to,
            "element_count": len(model.elements),
        }

    try:
        return await asyncio.to_thread(_run)
    except Exception as e:
        logger.exception("model_export failed")
        return {"error": str(e), "status": "failed"}


@mcp.tool()
async def model_diagram(
    path: ModelPath,
    out: OutPath,
    kind: Annotated[
        str, Field(description="Diagram view: trace (requirements) or tree (ownership)")
    ] = "trace",
    include_untraced: Annotated[
        bool, Field(description="For trace view, include requirements with no links yet")
    ] = False,
) -> dict[str, Any]:
    """Write a mermaid diagram (.mmd) of a model file."""
    logger.info("model_diagram %s -> %s (%s)", path, out, kind)

    def _run() -> dict[str, Any]:
        from sysml2kit.views import to_mermaid_trace, to_mermaid_tree

        out_path = resolve_path(out)
        model = _load(path)
        if kind == "trace":
            text = to_mermaid_trace(model, include_untraced=include_untraced)
        elif kind == "tree":
            text = to_mermaid_tree(model)
        else:
            raise ValueError("kind must be 'trace' or 'tree'")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text, encoding="utf-8")
        logger.info("model_diagram ok: %s", out_path)
        return {"status": "ok", "out": str(out_path), "kind": kind}

    try:
        return await asyncio.to_thread(_run)
    except Exception as e:
        logger.exception("model_diagram failed")
        return {"error": str(e), "status": "failed"}


@mcp.tool()
async def library_load(
    name: Annotated[
        str,
        Field(
            description="Packaged model name provided by a sysml2kit.libraries entry-point package"
        ),
    ] = "rf-library",
    out: OutPath = "library.json",
) -> dict[str, Any]:
    """Write a packaged domain-library model as an interchange JSON file."""
    logger.info("library_load %s -> %s", name, out)

    def _run() -> dict[str, Any]:
        out_path = resolve_path(out)
        providers = _discover_libraries()
        model: Model | None = None
        if name in providers:
            loader = providers[name].load()
            model = loader(name) if callable(loader) else loader
        elif providers:
            for ep in providers.values():
                loader = ep.load()
                if callable(loader):
                    try:
                        model = loader(name)
                        break
                    except KeyError:
                        continue
        if model is None:
            # Backward-compatible fallback for companion packages predating entry points.
            try:
                from sysml2kit_rf_library import load_model

                model = load_model(name)
            except ImportError as exc:
                available = ", ".join(sorted(providers)) or "(none installed)"
                raise ImportError(
                    f"no installed model library provides {name!r}; "
                    f"entry-point libraries: {available}"
                ) from exc
        assert model is not None
        from sysml2kit.interchange import write_json

        out_path.parent.mkdir(parents=True, exist_ok=True)
        write_json(model, out_path)
        logger.info("library_load ok: %s", out_path)
        return {"status": "ok", "out": str(out_path), "element_count": len(model.elements)}

    try:
        return await asyncio.to_thread(_run)
    except Exception as e:
        logger.exception("library_load failed")
        return {"error": str(e), "status": "failed"}
