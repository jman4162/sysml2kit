"""Verification report formatters for CI pipelines and engineering reviews."""

from __future__ import annotations

import csv
import io
from xml.etree import ElementTree as ET

from sysml2kit.verify.runner import VerificationRun


def to_junit_xml(run: VerificationRun, *, suite_name: str = "sysml2kit.verify") -> str:
    """Format a verification run as JUnit XML for CI test-summary integration."""
    authoritative = list(run.authoritative_verdicts.values())
    analysis_errors = [a for a in run.analyses if a.error]
    failures = sum(1 for v in authoritative if v.severity == "must" and v.status != "pass")
    skipped = sum(1 for v in authoritative if v.severity != "must" and v.status != "pass")
    total_time = sum(run.seconds_by_fidelity.values())

    suite = ET.Element(
        "testsuite",
        attrib={
            "name": suite_name,
            "tests": str(len(authoritative) + len(analysis_errors)),
            "failures": str(failures),
            "errors": str(len(analysis_errors)),
            "skipped": str(skipped),
            "time": f"{total_time:.6f}",
        },
    )
    for err in analysis_errors:
        tc = ET.SubElement(
            suite,
            "testcase",
            attrib={
                "classname": err.analysis,
                "name": f"{err.analysis}@{err.fidelity or err.engine}",
                "time": f"{err.measured_s or 0.0:.6f}",
            },
        )
        ET.SubElement(tc, "error", attrib={"message": err.error or "engine error"})

    for v in authoritative:
        rung = v.fidelity or v.engine or "-"
        tc = ET.SubElement(
            suite,
            "testcase",
            attrib={
                "classname": v.analysis,
                "name": f"{v.requirement_id} ({v.metric_key} @{rung})",
                "time": f"{v.cost_s or 0.0:.6f}",
            },
        )
        if v.status != "pass":
            detail = (
                f"{v.metric_key} {v.op} {v.threshold} {v.units or ''} "
                f"(actual={v.actual}, margin={v.margin}, severity={v.severity})"
            ).strip()
            if v.note:
                detail = f"{detail}; {v.note}"
            if v.severity == "must":
                ET.SubElement(tc, "failure", attrib={"message": detail})
            else:
                ET.SubElement(tc, "skipped", attrib={"message": detail})

    return (
        '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(suite, encoding="unicode") + "\n"
    )


def to_markdown(run: VerificationRun) -> str:
    """Format a verification run as a GitHub-flavored Markdown report."""
    status = "PASS" if run.passed else "FAIL"
    lines = [
        f"## Verification Report ({status})",
        "",
        f"- **Policy**: `{run.policy}`"
        + (f" (budget `{run.budget_s:g}s`)" if run.budget_s is not None else ""),
        f"- **Analyses executed**: {len(run.analyses)}",
        f"- **Requirements checked**: {len(run.authoritative_verdicts)}",
    ]
    if run.timestamp:
        lines.append(f"- **Timestamp**: `{run.timestamp}`")
    if run.seconds_by_fidelity:
        timing = ", ".join(f"`{k}`={v:.3g}s" for k, v in run.seconds_by_fidelity.items())
        lines.append(f"- **Time by fidelity**: {timing}")

    errors = [a for a in run.analyses if a.error]
    if errors:
        lines.extend(["", "### Analysis Errors", ""])
        for a in errors:
            lines.append(f"- `{a.analysis}` (`{a.fidelity or a.engine}`): {a.error}")

    if run.requirements:
        lines.extend(
            [
                "",
                "| Requirement | Metric | Threshold | Actual | Margin | Spread | Rung | Severity | Status |",
                "|---|---|---:|---:|---:|---:|---|---|---|",
            ]
        )
        for v in run.requirements:
            unit = f" {v.units}" if v.units else ""
            thresh = f"`{v.op} {v.threshold:g}{unit}`" if v.op and v.threshold is not None else "-"
            actual = f"{v.actual:g}" if v.actual is not None else "-"
            margin = f"{v.margin:+g}" if v.margin is not None else "-"
            spread = f"{v.spread:g}" if v.spread is not None else "-"
            rung = v.fidelity or v.engine or "-"
            if v.escalated_from:
                rung = f"{rung} (from {v.escalated_from})"
            lines.append(
                f"| `{v.requirement_id}` | `{v.metric_key}` | {thresh} | {actual} | "
                f"{margin} | {spread} | {rung} | {v.severity} | **{v.status.upper()}** |"
            )
    lines.append("")
    return "\n".join(lines)


def to_csv(run: VerificationRun) -> str:
    """Format requirement verdicts as an RFC-4180 CSV table."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "requirement_id",
            "metric_key",
            "analysis",
            "engine",
            "fidelity",
            "op",
            "threshold",
            "units",
            "actual",
            "margin",
            "spread",
            "severity",
            "status",
            "escalated_from",
            "cost_s",
            "note",
        ]
    )
    for v in run.requirements:
        writer.writerow(
            [
                v.requirement_id,
                v.metric_key,
                v.analysis,
                v.engine or "",
                v.fidelity or "",
                v.op or "",
                "" if v.threshold is None else v.threshold,
                v.units or "",
                "" if v.actual is None else v.actual,
                "" if v.margin is None else v.margin,
                "" if v.spread is None else v.spread,
                v.severity,
                v.status,
                v.escalated_from or "",
                "" if v.cost_s is None else v.cost_s,
                v.note or "",
            ]
        )
    return buf.getvalue()
