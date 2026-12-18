"""Run bound analyses and check requirements against their metrics.

An analysis may carry several bindings at different fidelities (the reserved
``fidelity``/``costSeconds`` metadata keys); the runner's policy decides
which rungs execute:

- ``all`` (default): every binding runs; every requirement gets a verdict
  per rung that produced its metric, with the cross-rung ``spread`` as an
  error bar.
- ``cheapest``: only the lowest-cost rung of each analysis runs.
- ``escalate``: cheapest rungs run first, then the remaining ``budget_s``
  is spent escalating failing and thinnest-margin ``must`` requirements up
  the fidelity ladder iteratively, re-ranking after each rung.

Engine metrics may be plain numbers (interpreted in the requirement's units)
or unit-annotated ``{"value": ..., "unit": ...}`` / ``(value, unit)`` pairs,
which are converted to the requirement's threshold unit via ``sysml2kit.units``.

Rungs are only comparable within one analysis. When several analyses verify the
same requirement, each is judged by its own highest executed rung and the worst
of those verdicts stands, so a failing cross-check is never hidden by a longer
ladder elsewhere.

Engine exceptions and optional per-rung timeouts are captured per rung, never
raised. ``apply_results`` writes that verdict per requirement back into the
model with provenance, idempotently.
"""

from __future__ import annotations

import hashlib
import json
import logging
import queue
import threading
from collections.abc import Iterable, Sequence
from pathlib import Path
from time import perf_counter
from typing import Any, Literal

from pydantic import BaseModel, Field

import sysml2kit
from sysml2kit.interop.requirements import Op, RequirementSpec, Severity, extract_requirements
from sysml2kit.model import builder
from sysml2kit.model.container import Model
from sysml2kit.model.metadata import MetadataUsage
from sysml2kit.model.requirements import RequirementUsage
from sysml2kit.units import convert
from sysml2kit.verify.binding import VerificationBinding, build_payload, extract_bindings
from sysml2kit.verify.engines import EngineRegistry

logger = logging.getLogger(__name__)

VERDICT_NAME = "verificationVerdict"
_RESULT_SOURCE_PREFIX = "sysml2kit.verify"

Policy = Literal["all", "cheapest", "escalate"]


class AnalysisResult(BaseModel):
    """Metrics (or the captured error) from one rung of one analysis."""

    analysis: str
    engine: str
    key: str
    fidelity: str | None = None
    config_ref: str | None = None
    metrics: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
    measured_s: float | None = None
    declared_cost_s: float = 0.0
    rung_index: int = 0
    cached: bool = False


class RequirementVerdict(BaseModel):
    """One requirement checked against one rung's metrics."""

    requirement_id: str
    metric_key: str
    analysis: str
    engine: str | None = None
    fidelity: str | None = None
    op: Op | None = None
    threshold: float | None = None
    units: str | None = None
    actual: float | None = None
    margin: float | None = None
    status: Literal["pass", "fail", "unknown"]
    severity: Severity = "must"
    cost_s: float | None = None
    declared_cost_s: float | None = None
    rung_index: int = 0
    escalated_from: str | None = None
    spread: float | None = None
    note: str | None = None


class VerificationRun(BaseModel):
    """The full result of one verification run."""

    model_path: str | None = None
    timestamp: str | None = None
    sysml2kit_version: str = sysml2kit.__version__
    policy: Policy = "all"
    budget_s: float | None = None
    engine_versions: dict[str, str] = Field(default_factory=dict)
    seconds_by_fidelity: dict[str, float] = Field(default_factory=dict)
    analyses: list[AnalysisResult] = Field(default_factory=list)
    requirements: list[RequirementVerdict] = Field(default_factory=list)

    @property
    def authoritative_verdicts(self) -> dict[str, RequirementVerdict]:
        """The verdict that stands for each requirement id.

        Each analysis is judged by its highest executed rung; across analyses
        the worst status wins (fail, then unknown, then pass).
        """
        return _worst_across_analyses(self.requirements)

    @property
    def passed(self) -> bool:
        """True when no executed rung errored and every authoritative must-verdict passes."""
        if any(a.error for a in self.analyses):
            return False
        return all(
            v.status == "pass" for v in self.authoritative_verdicts.values() if v.severity == "must"
        )


def _margin(op: Op, threshold: float, actual: float) -> float:
    if op in (">=", ">"):
        return actual - threshold
    if op in ("<=", "<"):
        return threshold - actual
    return -abs(actual - threshold)


def _check(op: Op, threshold: float, actual: float) -> bool:
    return {
        ">=": actual >= threshold,
        "<=": actual <= threshold,
        "==": actual == threshold,
        ">": actual > threshold,
        "<": actual < threshold,
    }[op]


def _extract_numeric_metric(raw: Any, target_unit: str | None) -> tuple[float | None, str | None]:
    """Extract numeric value and convert units when metric carries an explicit unit."""
    if isinstance(raw, bool):
        return None, None
    metric_unit: str | None = None
    numeric: float | None = None
    if isinstance(raw, int | float):
        numeric = float(raw)
    elif isinstance(raw, dict) and "value" in raw:
        val = raw["value"]
        if not isinstance(val, bool) and isinstance(val, int | float):
            numeric = float(val)
            raw_unit = raw.get("unit")
            metric_unit = str(raw_unit) if raw_unit is not None else None
    elif (
        isinstance(raw, tuple | list)
        and len(raw) == 2
        and not isinstance(raw[0], bool)
        and isinstance(raw[0], int | float)
        and isinstance(raw[1], str)
    ):
        numeric = float(raw[0])
        metric_unit = raw[1]
    if numeric is None:
        return None, None
    if metric_unit and target_unit and metric_unit != target_unit:
        try:
            return convert(numeric, metric_unit, target_unit), None
        except ValueError as exc:
            return None, f"unit mismatch ({metric_unit} -> {target_unit}): {exc}"
    return numeric, None


def _verdict(spec: RequirementSpec, result: AnalysisResult) -> RequirementVerdict:
    base = RequirementVerdict(
        requirement_id=spec.id,
        metric_key=spec.metric_key,
        analysis=result.analysis,
        engine=result.engine,
        fidelity=result.fidelity,
        op=spec.op,
        threshold=spec.value,
        units=spec.units,
        severity=spec.severity,
        status="unknown",
        cost_s=result.measured_s,
        declared_cost_s=result.declared_cost_s,
        rung_index=result.rung_index,
    )
    if spec.op is None or spec.value is None or result.error is not None:
        return base
    if spec.metric_key not in result.metrics:
        return base
    actual_f, note = _extract_numeric_metric(result.metrics[spec.metric_key], spec.units)
    if actual_f is None:
        return base.model_copy(update={"note": note}) if note else base
    return base.model_copy(
        update={
            "actual": actual_f,
            "margin": _margin(spec.op, spec.value, actual_f),
            "status": "pass" if _check(spec.op, spec.value, actual_f) else "fail",
        }
    )


def _cost_order(binding: VerificationBinding) -> float:
    return binding.cost_s if binding.cost_s is not None else 0.0


def _fidelity_label(item: VerificationBinding | AnalysisResult) -> str:
    return item.fidelity or item.engine


def _escalation_priority(verdict: RequirementVerdict) -> tuple[int, float]:
    """Rank failing must-requirements ahead of passing ones; handle zero thresholds."""
    if verdict.margin is None:
        return (2, float("inf"))
    scale = abs(verdict.threshold) if verdict.threshold not in (None, 0) else 1.0
    normalized = abs(verdict.margin) / scale
    # Failing (margin < 0 or status == 'fail') always gets priority tier 0.
    tier = 0 if verdict.status == "fail" else 1
    return (tier, normalized)


def run_verification(
    model: Model,
    *,
    model_path: Path | None = None,
    registry: EngineRegistry | None = None,
    timestamp: str | None = None,
    analyses: Sequence[str] | None = None,
    policy: Policy = "all",
    budget_s: float | None = None,
    fidelities: Sequence[str] | None = None,
    timeout_s: float | None = None,
    cache: dict[str, dict[str, Any]] | None = None,
) -> VerificationRun:
    """Execute bound analyses per the policy and check their requirements.

    ``analyses`` filters bindings by analysis qualified name; ``fidelities``
    by rung label. ``timestamp`` is caller-supplied so the library stays
    deterministic. ``timeout_s`` bounds individual engine invocations; ``cache``
    reuses results keyed by engine name, version, and canonical payload hash.
    """
    if budget_s is not None and budget_s < 0:
        raise ValueError(f"budget_s must be non-negative, got {budget_s}")
    if timeout_s is not None and timeout_s <= 0:
        raise ValueError(f"timeout_s must be positive, got {timeout_s}")
    if registry is None:
        registry = EngineRegistry.discover()
    base_dir = model_path.parent if model_path is not None else Path.cwd()

    bindings = extract_bindings(model)
    if analyses is not None:
        wanted = set(analyses)
        bindings = [b for b in bindings if b.analysis in wanted]
    if fidelities is not None:
        wanted_labels = set(fidelities)
        bindings = [b for b in bindings if _fidelity_label(b) in wanted_labels]

    ladder: dict[str, list[VerificationBinding]] = {}
    for binding in bindings:
        ladder.setdefault(binding.analysis, []).append(binding)
    rung_ranks: dict[str, int] = {}
    for rungs in ladder.values():
        rungs.sort(key=_cost_order)
        for idx, rung in enumerate(rungs):
            rung_ranks[rung.key] = idx

    specs = extract_requirements(model)
    run = VerificationRun(
        model_path=str(model_path) if model_path else None,
        timestamp=timestamp,
        policy=policy,
        budget_s=budget_s,
    )

    if policy == "all":
        _execute(
            [rung for rungs in ladder.values() for rung in rungs],
            model,
            registry,
            base_dir,
            run,
            rung_ranks,
            timeout_s=timeout_s,
            cache=cache,
        )
        run.requirements = _verdicts_for(specs, run.analyses, {})
    elif policy == "cheapest":
        _execute(
            [rungs[0] for rungs in ladder.values() if rungs],
            model,
            registry,
            base_dir,
            run,
            rung_ranks,
            timeout_s=timeout_s,
            cache=cache,
        )
        run.requirements = _verdicts_for(specs, run.analyses, {})
    else:
        _run_escalation(
            ladder,
            rung_ranks,
            specs,
            model,
            registry,
            base_dir,
            run,
            budget_s,
            timeout_s=timeout_s,
            cache=cache,
        )

    _annotate_spread(run.requirements)
    return run


def _execute(
    bindings: Sequence[VerificationBinding],
    model: Model,
    registry: EngineRegistry,
    base_dir: Path,
    run: VerificationRun,
    rung_ranks: dict[str, int],
    *,
    timeout_s: float | None = None,
    cache: dict[str, dict[str, Any]] | None = None,
) -> list[AnalysisResult]:
    executed: list[AnalysisResult] = []
    for binding in bindings:
        result = _run_binding(
            binding,
            model,
            registry,
            base_dir,
            run.engine_versions,
            rung_index=rung_ranks.get(binding.key, 0),
            timeout_s=timeout_s,
            cache=cache,
        )
        run.analyses.append(result)
        executed.append(result)
        if result.measured_s is not None:
            label = _fidelity_label(result)
            run.seconds_by_fidelity[label] = (
                run.seconds_by_fidelity.get(label, 0.0) + result.measured_s
            )
    return executed


def _verdicts_for(
    specs: Sequence[RequirementSpec],
    results: Sequence[AnalysisResult],
    base_fidelity: dict[str, str],
) -> list[RequirementVerdict]:
    verdicts: list[RequirementVerdict] = []
    for spec in specs:
        for result in results:
            if result.analysis in spec.verified_by:
                verdict = _verdict(spec, result)
                base = base_fidelity.get(result.analysis)
                if base is not None and _fidelity_label(result) != base:
                    verdict = verdict.model_copy(update={"escalated_from": base})
                verdicts.append(verdict)
    return verdicts


def _run_escalation(
    ladder: dict[str, list[VerificationBinding]],
    rung_ranks: dict[str, int],
    specs: Sequence[RequirementSpec],
    model: Model,
    registry: EngineRegistry,
    base_dir: Path,
    run: VerificationRun,
    budget_s: float | None,
    *,
    timeout_s: float | None = None,
    cache: dict[str, dict[str, Any]] | None = None,
) -> None:
    first_pass = _execute(
        [rungs[0] for rungs in ladder.values() if rungs],
        model,
        registry,
        base_dir,
        run,
        rung_ranks,
        timeout_s=timeout_s,
        cache=cache,
    )
    base_fidelity = {r.analysis: _fidelity_label(r) for r in first_pass}
    spent = sum(r.measured_s or 0.0 for r in first_pass)
    remaining = None if budget_s is None else budget_s - spent
    executed_keys = {r.key for r in run.analyses}

    # Iteratively escalate the highest-priority must requirement to the next
    # unexecuted rung on its analysis until no affordable rungs remain.
    while True:
        latest = _highest_rung_per_analysis(_verdicts_for(specs, run.analyses, base_fidelity))
        candidates = sorted(
            (v for v in latest if v.severity == "must" and v.margin is not None),
            key=_escalation_priority,
        )
        escalated_this_round = False
        for verdict in candidates:
            rungs = ladder.get(verdict.analysis, [])
            next_rungs = [r for r in rungs if r.key not in executed_keys]
            if not next_rungs:
                continue
            rung = next_rungs[0]
            declared = rung.cost_s if rung.cost_s is not None else 0.0
            if remaining is not None and declared > remaining:
                logger.info(
                    "budget exhausted; not escalating %s to %s",
                    verdict.requirement_id,
                    _fidelity_label(rung),
                )
                continue
            (result,) = _execute(
                [rung],
                model,
                registry,
                base_dir,
                run,
                rung_ranks,
                timeout_s=timeout_s,
                cache=cache,
            )
            executed_keys.add(result.key)
            if remaining is not None:
                remaining -= result.measured_s or 0.0
            escalated_this_round = True
            break
        if not escalated_this_round:
            break

    run.requirements = _verdicts_for(specs, run.analyses, base_fidelity)


def _annotate_spread(verdicts: list[RequirementVerdict]) -> None:
    spreads: dict[str, float] = {}
    actuals_by_requirement: dict[str, list[float]] = {}
    for verdict in verdicts:
        if verdict.actual is not None:
            actuals_by_requirement.setdefault(verdict.requirement_id, []).append(verdict.actual)
    for requirement_id, actuals in actuals_by_requirement.items():
        if len(actuals) >= 2:
            spreads[requirement_id] = max(actuals) - min(actuals)
    for index, verdict in enumerate(verdicts):
        spread = spreads.get(verdict.requirement_id)
        if spread is not None:
            verdicts[index] = verdict.model_copy(update={"spread": spread})


def _cache_key(engine_name: str, version: str, payload: dict[str, Any]) -> str:
    blob = json.dumps(
        {"engine": engine_name, "version": version, "payload": payload},
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _invoke_with_timeout(engine: Any, payload: dict[str, Any], timeout_s: float | None) -> Any:
    """Call an engine, giving up after ``timeout_s``.

    Python cannot kill a thread, so a timed-out engine is abandoned rather than
    stopped. The worker is a daemon thread because a pool worker would be joined
    at interpreter exit, and a hung engine would then hang the process.
    """
    if timeout_s is None:
        return engine(payload)
    outcome: queue.SimpleQueue[tuple[Any, BaseException | None]] = queue.SimpleQueue()

    def work() -> None:
        try:
            outcome.put((engine(payload), None))
        except BaseException as exc:  # noqa: BLE001 - re-raised in the calling thread
            outcome.put((None, exc))

    threading.Thread(target=work, name="sysml2kit-engine", daemon=True).start()
    try:
        result, error = outcome.get(timeout=timeout_s)
    except queue.Empty:
        raise TimeoutError(f"engine timed out after {timeout_s:g}s") from None
    if error is not None:
        raise error
    return result


def _run_binding(
    binding: VerificationBinding,
    model: Model,
    registry: EngineRegistry,
    base_dir: Path,
    engine_versions: dict[str, str],
    *,
    rung_index: int = 0,
    timeout_s: float | None = None,
    cache: dict[str, dict[str, Any]] | None = None,
) -> AnalysisResult:
    declared_cost = _cost_order(binding)
    start = perf_counter()
    try:
        engine = registry.get(binding.engine)
        version = registry.version_of(binding.engine)
        engine_versions.setdefault(binding.engine, version)
        payload = build_payload(binding, base_dir, model=model)
        ckey = _cache_key(binding.engine, version, payload) if cache is not None else None
        if cache is not None and ckey is not None and ckey in cache:
            return AnalysisResult(
                analysis=binding.analysis,
                engine=binding.engine,
                key=binding.key,
                fidelity=binding.fidelity,
                config_ref=binding.config_ref,
                metrics=dict(cache[ckey]),
                measured_s=perf_counter() - start,
                declared_cost_s=declared_cost,
                rung_index=rung_index,
                cached=True,
            )
        metrics = dict(_invoke_with_timeout(engine, payload, timeout_s))
        if cache is not None and ckey is not None:
            cache[ckey] = dict(metrics)
    except Exception as exc:  # noqa: BLE001 - engines are third-party code; capture, don't crash
        return AnalysisResult(
            analysis=binding.analysis,
            engine=binding.engine,
            key=binding.key,
            fidelity=binding.fidelity,
            config_ref=binding.config_ref,
            error=f"{type(exc).__name__}: {exc}",
            measured_s=perf_counter() - start,
            declared_cost_s=declared_cost,
            rung_index=rung_index,
        )
    return AnalysisResult(
        analysis=binding.analysis,
        engine=binding.engine,
        key=binding.key,
        fidelity=binding.fidelity,
        config_ref=binding.config_ref,
        metrics=metrics,
        measured_s=perf_counter() - start,
        declared_cost_s=declared_cost,
        rung_index=rung_index,
    )


def _rank_key(verdict: RequirementVerdict) -> tuple[int, float]:
    return (verdict.rung_index, verdict.declared_cost_s or 0.0)


def _highest_rung_per_analysis(
    verdicts: Iterable[RequirementVerdict],
) -> list[RequirementVerdict]:
    """Keep the top executed rung for each (requirement, analysis) pair."""
    top: dict[tuple[str, str], RequirementVerdict] = {}
    for verdict in verdicts:
        key = (verdict.requirement_id, verdict.analysis)
        current = top.get(key)
        if current is None or _rank_key(verdict) >= _rank_key(current):
            top[key] = verdict
    return list(top.values())


_STATUS_RANK = {"pass": 0, "unknown": 1, "fail": 2}


def _worst_across_analyses(
    verdicts: Iterable[RequirementVerdict],
) -> dict[str, RequirementVerdict]:
    """One verdict per requirement: each analysis's top rung, then the worst status."""
    worst: dict[str, RequirementVerdict] = {}
    for verdict in _highest_rung_per_analysis(verdicts):
        current = worst.get(verdict.requirement_id)
        if current is None or (_STATUS_RANK[verdict.status], _rank_key(verdict)) >= (
            _STATUS_RANK[current.status],
            _rank_key(current),
        ):
            worst[verdict.requirement_id] = verdict
    return worst


def _best_verdicts(run: VerificationRun) -> dict[str, RequirementVerdict]:
    """Pick the verdict to write back per requirement, ignoring rungs with no value."""
    return _worst_across_analyses(
        v for v in run.requirements if v.status != "unknown" and v.actual is not None
    )


def apply_results(model: Model, run: VerificationRun) -> int:
    """Write run results back into the model; returns the element count added.

    Each analysis is represented by its highest checked rung, and the worst of
    those verdicts is recorded per requirement: its metric becomes an attribute
    on its analysis (with a provenance ``source``), the verdict a
    ``verificationVerdict`` metadata on its requirement. Idempotent: prior
    results of the same names are removed.
    """
    added = 0
    analyses = {model.qualified_name(el): el for el in model.elements.values()}
    for verdict in _best_verdicts(run).values():
        analysis = analyses.get(verdict.analysis)
        requirement = next(
            (
                el
                for el in model.iter_elements(kind=RequirementUsage)
                if el.declared_short_name == verdict.requirement_id
                or str(el.element_id) == verdict.requirement_id
            ),
            None,
        )
        if analysis is None or requirement is None or verdict.actual is None:
            continue
        engine = verdict.engine or "unknown"
        source = (
            f"{_RESULT_SOURCE_PREFIX} {verdict.analysis} "
            f"{engine}=={run.engine_versions.get(engine, 'unknown')}"
            + (f" fidelity={verdict.fidelity}" if verdict.fidelity else "")
            + (f" {run.timestamp}" if run.timestamp else "")
        )
        for prior in list(model.owned_by(analysis)):
            if prior.declared_name == verdict.metric_key and _is_written_result(prior):
                model.remove(prior)
        builder.attr(
            model,
            verdict.metric_key,
            verdict.actual,
            owner=analysis,
            unit=verdict.units,
            source=source,
        )
        added += 1
        for prior in list(model.owned_by(requirement)):
            if isinstance(prior, MetadataUsage) and prior.declared_name == VERDICT_NAME:
                model.remove(prior)
        builder.metadata(
            model,
            requirement,
            {
                "status": verdict.status,
                "actual": verdict.actual,
                "margin": verdict.margin if verdict.margin is not None else 0.0,
                "engine": engine,
                **({"fidelity": verdict.fidelity} if verdict.fidelity else {}),
                **({"timestamp": run.timestamp} if run.timestamp else {}),
            },
            owner=requirement,
            name=VERDICT_NAME,
        )
        added += 1
    return added


def _is_written_result(element: object) -> bool:
    value = getattr(element, "value", None)
    source = getattr(value, "source", None)
    return isinstance(source, str) and source.startswith(_RESULT_SOURCE_PREFIX)
