"""Tests for the top-level sysml2kit convenience facade."""

from __future__ import annotations

import pytest

import sysml2kit
from sysml2kit.model import Model, builder
from sysml2kit.verify import EngineRegistry


def test_save_load_validate_json_facade(tmp_path):
    model = Model()
    pkg = builder.pkg(model, "Demo")
    car = builder.part(model, "car", owner=pkg)
    req = builder.req(model, "R1", "Range", owner=pkg)
    builder.attr(model, "metricKey", "range_km", owner=req)
    builder.attr(model, "threshold", 300.0, owner=req, unit="km")
    builder.attr(model, "op", ">=", owner=req)
    builder.satisfy(model, source=car, target=req, owner=pkg)

    out_json = sysml2kit.save(model, tmp_path / "demo.json", stable_ids=True)
    assert out_json.exists()

    loaded = sysml2kit.load(out_json)
    assert len(loaded.elements) == len(model.elements)
    assert sysml2kit.load([out_json]).find(name="car")

    issues = sysml2kit.validate(loaded)
    assert not [i for i in issues if i.severity == "error"]

    out_sysml = sysml2kit.save(loaded, tmp_path / "demo.sysml")
    assert "package Demo" in out_sysml.read_text(encoding="utf-8")

    with pytest.raises(ValueError, match="cannot infer format"):
        sysml2kit.save(loaded, tmp_path / "demo.txt")

    with pytest.raises(ValueError, match="unsupported file type"):
        sysml2kit.load(tmp_path / "demo.txt")

    with pytest.raises(ValueError, match="at least one"):
        sysml2kit.load([])

    with pytest.raises(ValueError, match="multi-file load"):
        sysml2kit.load([out_json, out_json])


def test_facade_verify_and_sysml_load(tmp_path):
    model = Model()
    pkg = builder.pkg(model, "V")
    req = builder.req(model, "R1", "Req", owner=pkg)
    builder.attr(model, "metricKey", "m", owner=req)
    builder.attr(model, "threshold", 1.0, owner=req)
    builder.attr(model, "op", ">=", owner=req)
    analysis = builder.analysis(model, "check", owner=pkg)
    builder.verify(model, source=analysis, target=req, owner=pkg)
    builder.metadata(model, analysis, {"engine": "fake"}, name="verificationBinding")

    reg = EngineRegistry()
    reg.register("fake", lambda payload: {"m": 2.0})
    run = sysml2kit.run_verification(model, registry=reg)
    assert run.passed is True

    pytest.importorskip("sysmlpy")
    p1 = sysml2kit.save(model, tmp_path / "a.sysml")
    m_single = sysml2kit.load(p1)
    assert m_single.find(name="check")

    other = Model()
    builder.pkg(other, "Extra")
    p2 = sysml2kit.save(other, tmp_path / "b.sysml")
    m_multi = sysml2kit.load([p1, p2])
    assert m_multi.find(name="check")
    assert m_multi.find(name="Extra")
