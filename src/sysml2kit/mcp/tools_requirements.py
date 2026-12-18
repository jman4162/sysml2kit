"""Requirement traceability, extraction, and verification MCP tools.

Same rules as tools_model: flat scalar inputs, "status" key on every return,
errors returned not raised, workspace-confined paths, blocking work offloaded
via ``asyncio.to_thread``.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Annotated, Any

from pydantic import Field

from sysml2kit.mcp._common import (
    load_model_file as _load,
)
from sysml2kit.mcp._common import (
    load_model_files,
    resolve_path,
    save_model_file,
)
from sysml2kit.mcp.server import get_mcp

logger = logging.getLogger(__name__)
mcp = get_mcp()

ModelPath = Annotated[str, Field(description="Model file path: .json interchange or .sysml text")]


@mcp.tool()
async def requirements_trace(path: ModelPath) -> dict[str, Any]:
    """Report requirement traceability: matrix, coverage percentages, unsatisfied, unverified."""
    logger.info("requirements_trace %s", path)

    def _run() -> dict[str, Any]:
        from sysml2kit.query import trace_matrix, trace_summary

        model = _load(path)
        summary = trace_summary(model)
        result = {
            "status": "ok",
            **summary,
            "matrix": trace_matrix(model).render(),
        }
        logger.info(
            "requirements_trace: %d requirements, %d unsatisfied",
            summary["requirement_count"],
            len(summary["unsatisfied"]),
        )
        return result

    try:
        return await asyncio.to_thread(_run)
    except Exception as e:
        logger.exception("requirements_trace failed")
        return {"error": str(e), "status": "failed"}


@mcp.tool()
async def requirements_extract(path: ModelPath) -> dict[str, Any]:
    """Extract machine-checkable requirements (the metricKey convention) as specs."""
    logger.info("requirements_extract %s", path)

    def _run() -> dict[str, Any]:
        from sysml2kit.interop import extract_requirements

        specs = extract_requirements(_load(path))
        logger.info("requirements_extract: %d specs", len(specs))
        return {
            "status": "ok",
            "count": len(specs),
            "requirements": [spec.model_dump() for spec in specs],
        }

    try:
        return await asyncio.to_thread(_run)
    except Exception as e:
        logger.exception("requirements_extract failed")
        return {"error": str(e), "status": "failed"}


@mcp.tool()
async def requirements_verify(
    path: ModelPath,
    report_out: Annotated[
        str, Field(description="Where to write the verification report inside workspace")
    ] = "verification_run.json",
    write_back_out: Annotated[
        str, Field(description="Optional path for the results-annotated model; empty skips")
    ] = "",
    policy: Annotated[str, Field(description="Rung selection: all, cheapest, or escalate")] = "all",
    budget_s: Annotated[
        float, Field(description="Wall-clock budget for escalate, in seconds; 0 = unlimited")
    ] = 0.0,
    extra_paths: Annotated[
        str,
        Field(
            description=(
                "Optional comma-separated extra .sysml files parsed with path "
                "(e.g. a library declaring metadata def verificationBinding)"
            )
        ),
    ] = "",
    report_format: Annotated[
        str, Field(description="Report format: json, junit, markdown, or csv")
    ] = "json",
    timeout_s: Annotated[
        float, Field(description="Per-rung engine timeout in seconds; 0 = no timeout")
    ] = 0.0,
) -> dict[str, Any]:
    """Run bound analyses (verificationBinding metadata) and check their requirements."""
    logger.info("requirements_verify %s", path)

    def _run() -> dict[str, Any]:
        from datetime import UTC, datetime

        from sysml2kit.verify import (
            EngineRegistry,
            apply_results,
            run_verification,
            to_csv,
            to_junit_xml,
            to_markdown,
        )

        report_path = resolve_path(report_out)
        if policy not in ("all", "cheapest", "escalate"):
            raise ValueError("policy must be all, cheapest, or escalate")
        if report_format not in ("json", "junit", "markdown", "csv"):
            raise ValueError("report_format must be json, junit, markdown, or csv")
        if budget_s < 0:
            raise ValueError("budget_s must be non-negative")
        if timeout_s < 0:
            raise ValueError("timeout_s must be non-negative")

        extras = [item.strip() for item in extra_paths.split(",") if item.strip()]
        model, primary_path = load_model_files([path, *extras])
        run = run_verification(
            model,
            model_path=primary_path,
            registry=EngineRegistry.discover(),
            timestamp=datetime.now(UTC).isoformat(timespec="seconds"),
            policy=policy,  # type: ignore[arg-type]
            budget_s=budget_s or None,
            timeout_s=timeout_s or None,
        )
        report_path.parent.mkdir(parents=True, exist_ok=True)
        if report_format == "json":
            report_text = run.model_dump_json(indent=2) + "\n"
        elif report_format == "junit":
            report_text = to_junit_xml(run)
        elif report_format == "markdown":
            report_text = to_markdown(run)
        else:
            report_text = to_csv(run)
        report_path.write_text(report_text, encoding="utf-8")

        authoritative = run.authoritative_verdicts
        result: dict[str, Any] = {
            "status": "ok",
            "passed": run.passed,
            "report": str(report_path),
            "report_format": report_format,
            "must_failures": [
                v.requirement_id
                for v in authoritative.values()
                if v.severity == "must" and v.status != "pass"
            ],
            "analysis_errors": [a.analysis for a in run.analyses if a.error],
            "seconds_by_fidelity": run.seconds_by_fidelity,
        }
        if not run.analyses:
            result["warning"] = (
                "no verificationBinding metadata found; pass extra_paths if bindings are typed "
                "by a metadata def in another file"
            )
        if write_back_out:
            apply_results(model, run)
            saved = save_model_file(model, write_back_out, fmt="auto", inputs=(path, *extras))
            result["write_back"] = str(saved)
        logger.info("requirements_verify: passed=%s", run.passed)
        return result

    try:
        return await asyncio.to_thread(_run)
    except Exception as e:
        logger.exception("requirements_verify failed")
        return {"error": str(e), "status": "failed"}
