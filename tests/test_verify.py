import json
import subprocess
import sys
from importlib import metadata as importlib_metadata

import pytest

from sysml2kit.model import AttributeUsage, Model, builder
from sysml2kit.model.metadata import MetadataUsage
from sysml2kit.verify import (
    BindingError,
    EngineNotFoundError,
    EngineRegistry,
    apply_results,
    build_payload,
    extract_bindings,
    run_verification,
)


def bound_model(threshold=400.0, op=">=", engine="fake", config_ref=None, overrides=None):
    model = Model()
    pkg = builder.pkg(model, "Vehicle")
    battery = builder.part(model, "battery", owner=pkg)
    req = builder.req(model, "REQ-001", "Range", owner=pkg, subject=battery)
    builder.attr(model, "metricKey", "range_km", owner=req)
    builder.attr(model, "threshold", threshold, owner=req, unit="km")
    builder.attr(model, "op", op, owner=req)
    analysis = builder.analysis(model, "RangeAnalysis", owner=pkg, subject=battery)
    builder.verify(model, source=analysis, target=req, owner=pkg)
    values = {"engine": engine}
    if config_ref:
        values["configRef"] = config_ref
    values.update(overrides or {})
    builder.metadata(model, analysis, values, name="verificationBinding")
    return model


def registry_with(metrics):
    registry = EngineRegistry()
    registry.register("fake", lambda payload: metrics, dist=None)
    return registry


def test_extract_bindings():
    model = bound_model(config_ref="cfg.json", overrides={"payload.scenario.range_km": 500})
    (binding,) = extract_bindings(model)
    assert binding.engine == "fake"
    assert binding.analysis == "Vehicle::RangeAnalysis"
    assert binding.config_ref == "cfg.json"
    assert binding.overrides == {"scenario.range_km": 500}


def test_pass_verdict_with_margin():
    run = run_verification(bound_model(), registry=registry_with({"range_km": 420.0}))
    assert run.passed
    (verdict,) = run.requirements
    assert verdict.status == "pass"
    assert verdict.actual == 420.0
    assert verdict.margin == pytest.approx(20.0)
    assert verdict.units == "km"


def test_fail_verdict():
    run = run_verification(bound_model(), registry=registry_with({"range_km": 380.0}))
    assert not run.passed
    assert run.requirements[0].status == "fail"
    assert run.requirements[0].margin == pytest.approx(-20.0)


def test_missing_metric_is_unknown():
    run = run_verification(bound_model(), registry=registry_with({"other": 1.0}))
    (verdict,) = run.requirements
    assert verdict.status == "unknown"
    assert not run.passed  # a must-requirement stuck at unknown does not pass


def test_non_numeric_metric_is_unknown():
    run = run_verification(bound_model(), registry=registry_with({"range_km": "lots"}))
    assert run.requirements[0].status == "unknown"


def test_engine_exception_captured_not_raised():
    registry = EngineRegistry()

    def boom(payload):
        raise RuntimeError("solver diverged")

    registry.register("fake", boom)
    run = run_verification(bound_model(), registry=registry)
    assert run.analyses[0].error is not None
    assert "solver diverged" in run.analyses[0].error
    assert not run.passed


def test_missing_engine_lists_available():
    registry = EngineRegistry()
    registry.register("present", lambda p: {})
    run = run_verification(bound_model(engine="absent"), registry=registry)
    assert "present" in (run.analyses[0].error or "")


def test_config_ref_loaded_and_overridden(tmp_path):
    (tmp_path / "cfg.json").write_text(json.dumps({"scenario": {"range_km": 100, "keep": 1}}))
    model = bound_model(config_ref="cfg.json", overrides={"payload.scenario.range_km": 999})
    captured = {}

    def spy(payload):
        captured.update(payload)
        return {"range_km": 420.0}

    registry = EngineRegistry()
    registry.register("fake", spy)
    run_verification(model, registry=registry, model_path=tmp_path / "model.json")
    assert captured == {"scenario": {"range_km": 999, "keep": 1}}


def test_config_ref_escape_rejected(tmp_path):
    model = bound_model(config_ref="../outside.json")
    run = run_verification(model, registry=registry_with({}), model_path=tmp_path / "model.json")
    assert "escapes" in (run.analyses[0].error or "")


def test_yaml_config_needs_extra_or_works(tmp_path):
    pytest.importorskip("yaml")
    (tmp_path / "cfg.yaml").write_text("scenario:\n  range_km: 123\n")
    binding = extract_bindings(bound_model(config_ref="cfg.yaml"))[0]
    assert build_payload(binding, tmp_path) == {"scenario": {"range_km": 123}}


def test_analyses_filter():
    run = run_verification(
        bound_model(),
        registry=registry_with({"range_km": 420.0}),
        analyses=["Vehicle::SomethingElse"],
    )
    assert run.analyses == []
    assert run.requirements == []


def test_binding_on_non_analysis_rejected():
    model = Model()
    pkg = builder.pkg(model, "P")
    part = builder.part(model, "b", owner=pkg)
    builder.metadata(model, part, {"engine": "fake"}, name="verificationBinding")
    with pytest.raises(BindingError, match="analysis"):
        extract_bindings(model)


def test_registry_discovery_via_entry_points(monkeypatch):
    class FakeDist:
        name = "fake-dist"

    class FakeEntryPoint:
        name = "discovered"
        dist = FakeDist()

        def load(self):
            return lambda payload: {"m": 1.0}

    monkeypatch.setattr(importlib_metadata, "entry_points", lambda group: [FakeEntryPoint()])
    registry = EngineRegistry.discover()
    assert registry.names() == ["discovered"]
    assert registry.get("discovered")({}) == {"m": 1.0}
    with pytest.raises(EngineNotFoundError, match="discovered"):
        registry.get("nope")


def test_write_back_provenance_and_idempotency():
    model = bound_model()
    registry = registry_with({"range_km": 420.0})
    run = run_verification(model, registry=registry, timestamp="2026-08-21T12:00:00Z")
    added_first = apply_results(model, run)
    assert added_first == 2  # one attribute + one verdict metadata

    analysis = model.find(name="RangeAnalysis")[0]
    written = [
        el
        for el in model.owned_by(analysis)
        if isinstance(el, AttributeUsage) and el.declared_name == "range_km"
    ]
    assert len(written) == 1
    assert written[0].value.value == 420.0
    assert written[0].value.unit == "km"
    assert written[0].value.source.startswith("sysml2kit.verify")
    assert "2026-08-21T12:00:00Z" in written[0].value.source

    req = model.find(name="Range")[0]
    verdicts = [
        el
        for el in model.owned_by(req)
        if isinstance(el, MetadataUsage) and el.declared_name == "verificationVerdict"
    ]
    assert len(verdicts) == 1
    assert verdicts[0].values["status"] == "pass"

    # second application replaces, not duplicates
    apply_results(model, run)
    assert (
        len(
            [
                el
                for el in model.owned_by(analysis)
                if isinstance(el, AttributeUsage) and el.declared_name == "range_km"
            ]
        )
        == 1
    )
    assert (
        len(
            [
                el
                for el in model.owned_by(req)
                if isinstance(el, MetadataUsage) and el.declared_name == "verificationVerdict"
            ]
        )
        == 1
    )


def test_multiple_bindings_all_policy_checks_every_rung():
    """v0.4: every rung yields a verdict; spread is the cross-rung error bar."""
    model = bound_model()
    analysis = model.find(name="RangeAnalysis")[0]
    builder.metadata(model, analysis, {"engine": "second"}, name="verificationBinding")
    registry = EngineRegistry()
    registry.register("fake", lambda p: {"range_km": 420.0})
    registry.register("second", lambda p: {"range_km": 430.0})
    run = run_verification(model, registry=registry)
    assert len(run.analyses) == 2
    assert len(run.requirements) == 2
    assert all(v.status == "pass" for v in run.requirements)
    assert all(v.spread == pytest.approx(10.0) for v in run.requirements)
    assert run.passed


def test_fidelity_ladder_escalate_policy():
    model = bound_model()
    analysis = model.find(name="RangeAnalysis")[0]
    # bound_model's binding has no fidelity; rebuild bindings explicitly
    for el in list(model.owned_by(model.find(name="Vehicle")[0])):
        if getattr(el, "declared_name", None) == "verificationBinding":
            model.remove(el)
    builder.metadata(
        model,
        analysis,
        {"engine": "cheap", "fidelity": "analytic", "costSeconds": 0.001},
        name="verificationBinding",
    )
    builder.metadata(
        model,
        analysis,
        {"engine": "costly", "fidelity": "pattern", "costSeconds": 1.0},
        name="verificationBinding",
    )
    calls = []
    registry = EngineRegistry()
    registry.register("cheap", lambda p: calls.append("cheap") or {"range_km": 401.0})
    registry.register("costly", lambda p: calls.append("costly") or {"range_km": 405.0})
    run = run_verification(model, registry=registry, policy="escalate", budget_s=10.0)
    assert calls == ["cheap", "costly"]  # thin margin (401 vs 400) escalated
    escalated = [v for v in run.requirements if v.escalated_from]
    assert escalated
    assert escalated[0].escalated_from == "analytic"
    assert escalated[0].fidelity == "pattern"
    assert set(run.seconds_by_fidelity) == {"analytic", "pattern"}
    assert run.passed


def test_escalate_respects_budget():
    model = bound_model()
    analysis = model.find(name="RangeAnalysis")[0]
    for el in list(model.owned_by(model.find(name="Vehicle")[0])):
        if getattr(el, "declared_name", None) == "verificationBinding":
            model.remove(el)
    builder.metadata(
        model,
        analysis,
        {"engine": "cheap", "fidelity": "analytic", "costSeconds": 0.001},
        name="verificationBinding",
    )
    builder.metadata(
        model,
        analysis,
        {"engine": "costly", "fidelity": "pattern", "costSeconds": 100.0},
        name="verificationBinding",
    )
    calls = []
    registry = EngineRegistry()
    registry.register("cheap", lambda p: calls.append("cheap") or {"range_km": 401.0})
    registry.register("costly", lambda p: calls.append("costly") or {"range_km": 405.0})
    run = run_verification(model, registry=registry, policy="escalate", budget_s=1.0)
    assert calls == ["cheap"]  # declared cost 100s exceeds the 1s budget
    assert not any(v.escalated_from for v in run.requirements)


def test_cheapest_policy_runs_one_rung():
    model = bound_model()
    analysis = model.find(name="RangeAnalysis")[0]
    for el in list(model.owned_by(model.find(name="Vehicle")[0])):
        if getattr(el, "declared_name", None) == "verificationBinding":
            model.remove(el)
    builder.metadata(
        model,
        analysis,
        {"engine": "cheap", "fidelity": "analytic", "costSeconds": 0.001},
        name="verificationBinding",
    )
    builder.metadata(
        model,
        analysis,
        {"engine": "costly", "fidelity": "pattern", "costSeconds": 1.0},
        name="verificationBinding",
    )
    calls = []
    registry = EngineRegistry()
    registry.register("cheap", lambda p: calls.append("cheap") or {"range_km": 420.0})
    registry.register("costly", lambda p: calls.append("costly") or {"range_km": 425.0})
    run = run_verification(model, registry=registry, policy="cheapest")
    assert calls == ["cheap"]
    assert run.passed


def test_apply_results_uses_highest_fidelity():
    """Highest-fidelity rung wins by ladder rank even when the cheap rung is slower."""
    model = bound_model()
    analysis = model.find(name="RangeAnalysis")[0]
    for el in list(model.owned_by(model.find(name="Vehicle")[0])):
        if getattr(el, "declared_name", None) == "verificationBinding":
            model.remove(el)
    builder.metadata(
        model,
        analysis,
        {"engine": "cheap", "fidelity": "analytic", "costSeconds": 0.001},
        name="verificationBinding",
    )
    builder.metadata(
        model,
        analysis,
        {"engine": "costly", "fidelity": "pattern", "costSeconds": 1.0},
        name="verificationBinding",
    )
    registry = EngineRegistry()

    def slow_cheap(p):
        import time

        time.sleep(0.01)  # intentionally slower than costly rung
        return {"range_km": 401.0}

    registry.register("cheap", slow_cheap)
    registry.register("costly", lambda p: {"range_km": 405.0})
    run = run_verification(model, registry=registry, policy="all", timestamp="T")
    apply_results(model, run)
    written = next(
        el for el in model.owned_by(analysis) if getattr(el, "declared_name", "") == "range_km"
    )
    assert written.value.value == 405.0  # higher ladder rung wins regardless of runtime jitter
    assert "fidelity=pattern" in written.value.source


def test_passed_uses_authoritative_highest_fidelity_verdict():
    model = bound_model(threshold=400.0)
    analysis = model.find(name="RangeAnalysis")[0]
    for el in list(model.owned_by(model.find(name="Vehicle")[0])):
        if getattr(el, "declared_name", None) == "verificationBinding":
            model.remove(el)
    builder.metadata(
        model,
        analysis,
        {"engine": "cheap", "fidelity": "analytic", "costSeconds": 0.001},
        name="verificationBinding",
    )
    builder.metadata(
        model,
        analysis,
        {"engine": "costly", "fidelity": "fullwave", "costSeconds": 1.0},
        name="verificationBinding",
    )
    registry = EngineRegistry()
    registry.register("cheap", lambda p: {"range_km": 399.0})  # cheap rung fails slightly
    registry.register("costly", lambda p: {"range_km": 405.0})  # authoritative rung passes
    run = run_verification(model, registry=registry, policy="escalate", budget_s=10.0)
    assert run.passed is True
    assert run.authoritative_verdicts["REQ-001"].fidelity == "fullwave"


def test_escalate_zero_threshold_and_three_rungs():
    model = bound_model(threshold=0.0, op=">=")
    analysis = model.find(name="RangeAnalysis")[0]
    for el in list(model.owned_by(model.find(name="Vehicle")[0])):
        if getattr(el, "declared_name", None) == "verificationBinding":
            model.remove(el)
    for idx, (eng, fid, cost) in enumerate(
        [("r1", "coarse", 0.001), ("r2", "mid", 0.01), ("r3", "fine", 0.1)]
    ):
        builder.metadata(
            model,
            analysis,
            {"engine": eng, "fidelity": fid, "costSeconds": cost},
            name=f"bind_{idx}",
        )
    # Give them a shared metadata def so all 3 are recognized bindings.
    bdef = builder.metadata_def(model, "verificationBinding", owner=model.find(name="Vehicle")[0])
    for m in model.iter_elements(kind=MetadataUsage):
        m.definition = m.definition or None
        if (m.declared_name or "").startswith("bind_"):
            from sysml2kit.model import Ref

            m.definition = Ref.to(bdef)
    calls = []
    registry = EngineRegistry()
    registry.register("r1", lambda p: calls.append("r1") or {"range_km": -0.2})
    registry.register("r2", lambda p: calls.append("r2") or {"range_km": 0.05})
    registry.register("r3", lambda p: calls.append("r3") or {"range_km": 0.5})
    run = run_verification(model, registry=registry, policy="escalate", budget_s=5.0)
    assert calls == ["r1", "r2", "r3"]
    assert run.passed is True


def test_unit_aware_verification_and_mismatch():
    model = bound_model(threshold=400.0, op=">=")  # unit = "km"
    # Metric returned in meters converts to 420.0 km -> PASS
    run_ok = run_verification(
        model, registry=registry_with({"range_km": {"value": 420_000.0, "unit": "m"}})
    )
    assert run_ok.passed is True
    assert run_ok.requirements[0].actual == pytest.approx(420.0)
    assert run_ok.requirements[0].margin == pytest.approx(20.0)

    # Incompatible unit ("kg" vs "km") -> unknown with diagnostic note
    run_bad = run_verification(
        model, registry=registry_with({"range_km": {"value": 420.0, "unit": "kg"}})
    )
    assert run_bad.passed is False
    assert run_bad.requirements[0].status == "unknown"
    assert run_bad.requirements[0].note is not None
    assert "unit mismatch" in run_bad.requirements[0].note


def test_model_ref_parameter_binding_with_unit_conversion(tmp_path):
    model = bound_model()
    battery = model.find(name="battery")[0]
    builder.attr(model, "capacity", 75.0, owner=battery, unit="kWh")
    binding_meta = next(
        el
        for el in model.iter_elements(kind=MetadataUsage)
        if el.declared_name == "verificationBinding"
    )
    binding_meta.values["modelRef.battery.capacity_wh"] = "Vehicle::battery::capacity [Wh]"
    captured = {}

    def spy(payload):
        captured.update(payload)
        return {"range_km": 420.0}

    registry = EngineRegistry()
    registry.register("fake", spy)
    run = run_verification(model, registry=registry, model_path=tmp_path / "m.json")
    assert run.passed is True
    assert captured["battery"]["capacity_wh"] == pytest.approx(75_000.0)


def test_timeout_and_cache_and_reporters():
    from sysml2kit.verify import to_csv, to_junit_xml, to_markdown

    model = bound_model()

    def hangs(payload):
        import time

        time.sleep(0.5)
        return {"range_km": 420.0}

    reg_hang = EngineRegistry()
    reg_hang.register("fake", hangs)
    timed_out = run_verification(model, registry=reg_hang, timeout_s=0.05)
    assert not timed_out.passed
    assert "TimeoutError" in (timed_out.analyses[0].error or "")

    calls = 0

    def counted(payload):
        nonlocal calls
        calls += 1
        return {"range_km": 420.0}

    reg_fast = EngineRegistry()
    reg_fast.register("fake", counted)
    cache: dict[str, dict] = {}
    r1 = run_verification(model, registry=reg_fast, cache=cache)
    r2 = run_verification(model, registry=reg_fast, cache=cache)
    assert calls == 1
    assert r1.analyses[0].cached is False
    assert r2.analyses[0].cached is True

    assert "<testsuite" in to_junit_xml(r1)
    assert "## Verification Report (PASS)" in to_markdown(r1)
    assert "requirement_id,metric_key" in to_csv(r1)

    # Error + failure + skipped (should) + escalated_from rendering paths.
    xml_err = to_junit_xml(timed_out)
    assert "<error " in xml_err
    assert "TimeoutError" in xml_err
    md_err = to_markdown(timed_out)
    assert "### Analysis Errors" in md_err
    assert "## Verification Report (FAIL)" in md_err

    from sysml2kit.verify.runner import RequirementVerdict, VerificationRun

    mixed = VerificationRun(
        policy="escalate",
        budget_s=5.0,
        timestamp="2026-01-01T00:00:00Z",
        seconds_by_fidelity={"coarse": 0.1, "fine": 0.4},
        requirements=[
            RequirementVerdict(
                requirement_id="R-MUST",
                metric_key="m1",
                analysis="a",
                engine="e",
                fidelity="fine",
                escalated_from="coarse",
                op=">=",
                threshold=10.0,
                units="dB",
                actual=8.0,
                margin=-2.0,
                severity="must",
                status="fail",
                note="below floor",
            ),
            RequirementVerdict(
                requirement_id="R-SHOULD",
                metric_key="m2",
                analysis="a",
                engine="e",
                fidelity="coarse",
                op="<=",
                threshold=1.0,
                actual=2.0,
                margin=-1.0,
                severity="should",
                status="fail",
            ),
        ],
    )
    mixed_xml = to_junit_xml(mixed)
    assert "<failure " in mixed_xml
    assert "below floor" in mixed_xml
    assert "<skipped " in mixed_xml
    mixed_md = to_markdown(mixed)
    assert "fine (from coarse)" in mixed_md
    assert "2026-01-01T00:00:00Z" in mixed_md


def test_boolean_and_negative_cost_seconds_rejected():
    model = bound_model(overrides={"costSeconds": True})
    with pytest.raises(BindingError, match="costSeconds"):
        extract_bindings(model)

    model_neg = bound_model(overrides={"costSeconds": -1.0})
    with pytest.raises(BindingError, match="costSeconds"):
        extract_bindings(model_neg)


def test_verification_case_usage_binding():
    model = Model()
    pkg = builder.pkg(model, "V")
    req = builder.req(model, "R1", "Req", owner=pkg)
    builder.attr(model, "metricKey", "m", owner=req)
    builder.attr(model, "threshold", 1.0, owner=req)
    builder.attr(model, "op", ">=", owner=req)
    ver = builder.verification(model, "BenchTest", owner=pkg)
    builder.verify(model, source=ver, target=req, owner=pkg)
    builder.metadata(model, ver, {"engine": "fake"}, name="verificationBinding")
    run = run_verification(model, registry=registry_with({"m": 2.0}))
    assert run.passed is True


def two_analysis_model(*analyses):
    """One must-requirement (margin >= 3) verified by each (name, [(engine, cost), ...])."""
    model = Model()
    pkg = builder.pkg(model, "P")
    binding_def = builder.metadata_def(model, "verificationBinding", owner=pkg)
    part = builder.part(model, "sys", owner=pkg)
    req = builder.req(model, "R1", "Margin", owner=pkg, subject=part)
    builder.attr(model, "metricKey", "margin", owner=req)
    builder.attr(model, "threshold", 3.0, owner=req)
    builder.attr(model, "op", ">=", owner=req)
    for name, rungs in analyses:
        analysis = builder.analysis(model, name, owner=pkg, subject=part)
        builder.verify(model, source=analysis, target=req, owner=pkg)
        for index, (engine, cost) in enumerate(rungs):
            builder.metadata(
                model,
                analysis,
                {"engine": engine, "fidelity": f"rung{index}", "costSeconds": cost},
                owner=pkg,
                name=f"{name}_b{index}",
                definition=binding_def,
            )
    return model


def good_bad_registry():
    registry = EngineRegistry()
    registry.register("good", lambda p: {"margin": 5.0})
    registry.register("bad", lambda p: {"margin": -9.0})
    return registry


@pytest.mark.parametrize(
    "analyses",
    [
        [("a", [("bad", 0.0)]), ("b", [("good", 0.0)])],
        [("a", [("good", 0.0)]), ("b", [("bad", 0.0)])],
        [("crosscheck", [("bad", 0.0)]), ("ladder", [("good", 0.0), ("good", 1.0)])],
    ],
    ids=["fail-then-pass", "pass-then-fail", "single-rung-fail-vs-ladder"],
)
def test_failing_analysis_is_not_masked_by_another_analysis(analyses):
    run = run_verification(two_analysis_model(*analyses), registry=good_bad_registry())
    assert run.passed is False
    assert run.authoritative_verdicts["R1"].status == "fail"


def test_unknown_analysis_is_not_masked_by_a_passing_one():
    registry = good_bad_registry()
    registry.register("silent", lambda p: {})
    model = two_analysis_model(("a", [("silent", 0.0)]), ("b", [("good", 0.0)]))
    run = run_verification(model, registry=registry)
    assert run.passed is False
    assert run.authoritative_verdicts["R1"].status == "unknown"


def test_write_back_records_the_failing_analysis():
    model = two_analysis_model(("a", [("bad", 0.0)]), ("b", [("good", 0.0)]))
    apply_results(model, run_verification(model, registry=good_bad_registry()))
    (verdict,) = model.find(name="verificationVerdict")
    assert verdict.values["status"] == "fail"


def test_escalation_climbs_a_failing_ladder_beside_an_exhausted_analysis():
    model = two_analysis_model(
        ("ladder", [("bad", 0.0), ("good", 1.0)]), ("single", [("good", 0.0)])
    )
    run = run_verification(model, registry=good_bad_registry(), policy="escalate", budget_s=10.0)
    executed = {(a.analysis, a.fidelity) for a in run.analyses}
    assert ("P::ladder", "rung1") in executed
    assert run.passed is True


def test_timed_out_engine_does_not_keep_the_process_alive():
    code = (
        "import time\n"
        "from sysml2kit.verify.runner import _invoke_with_timeout\n"
        "try:\n"
        "    _invoke_with_timeout(lambda p: time.sleep(60), {}, 0.2)\n"
        "except TimeoutError as exc:\n"
        "    print(exc)\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=30, check=True
    )
    assert "timed out after 0.2s" in proc.stdout


def test_engine_error_under_a_timeout_is_captured():
    registry = EngineRegistry()

    def broken(payload):
        raise RuntimeError("solver diverged")

    registry.register("fake", broken)
    run = run_verification(bound_model(), registry=registry, timeout_s=5.0)
    assert run.analyses[0].error == "RuntimeError: solver diverged"
