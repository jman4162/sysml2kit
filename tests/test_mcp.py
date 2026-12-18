import asyncio
import json

import pytest

pytest.importorskip("mcp", reason="mcp extra not installed")

from sysml2kit.interchange import model_to_json
from sysml2kit.mcp import tools_model, tools_requirements
from sysml2kit.mcp.server import get_mcp
from sysml2kit.model import Model, builder
from sysml2kit.workspace import configure_workspace

EXPECTED_TOOLS = {
    "model_create",
    "model_edit",
    "model_query",
    "model_show",
    "model_validate",
    "model_diff",
    "model_export",
    "model_diagram",
    "requirements_trace",
    "requirements_extract",
    "requirements_verify",
    "library_load",
}


@pytest.fixture(autouse=True)
def _workspace_in_tmp(tmp_path):
    configure_workspace(tmp_path)
    yield
    configure_workspace(None)


def write_vehicle(tmp_path, vehicle):
    path = tmp_path / "vehicle.json"
    path.write_text(json.dumps(model_to_json(vehicle)), encoding="utf-8")
    return str(path)


def test_all_tools_registered():
    registered = {t.name for t in asyncio.run(get_mcp().list_tools())}
    assert registered >= EXPECTED_TOOLS


def test_errors_returned_not_raised(tmp_path):
    r = asyncio.run(tools_model.model_validate(str(tmp_path / "missing.json")))
    assert r["status"] == "failed"
    assert "error" in r


def test_path_traversal_rejected():
    r = asyncio.run(tools_model.model_validate("../../etc/passwd"))
    assert r["status"] == "failed"
    assert "traversal" in r["error"]


def test_absolute_path_outside_workspace_rejected(tmp_path, vehicle):
    outside = tmp_path.parent / "outside_escape.json"
    r_read = asyncio.run(tools_model.model_validate(str(outside)))
    assert r_read["status"] == "failed"
    assert "traversal" in r_read["error"]

    r_write = asyncio.run(
        tools_model.model_export(write_vehicle(tmp_path, vehicle), str(outside), to="json")
    )
    assert r_write["status"] == "failed"
    assert not outside.exists()


def test_symlink_escape_rejected(tmp_path):
    outside = tmp_path.parent / "secret_target.json"
    outside.write_text("[]", encoding="utf-8")
    link = tmp_path / "escape_link.json"
    link.symlink_to(outside)
    try:
        r = asyncio.run(tools_model.model_validate(str(link)))
        assert r["status"] == "failed"
        assert "traversal" in r["error"]
    finally:
        outside.unlink(missing_ok=True)


def test_output_path_traversal_rejected(tmp_path, vehicle):
    r = asyncio.run(tools_model.model_export(write_vehicle(tmp_path, vehicle), "../../evil.json"))
    assert r["status"] == "failed"
    assert "traversal" in r["error"]


def test_model_create_edit_and_query_loop(tmp_path):
    model_path = str(tmp_path / "sat.json")
    created = asyncio.run(tools_model.model_create(model_path, "Sat", doc="Demo satellite."))
    assert created["status"] == "ok"
    assert created["element_count"] == 1

    ops = [
        {"op": "add_part", "name": "bus", "owner": "Sat"},
        {"op": "add_attr", "name": "mass", "value": 120.0, "unit": "kg", "owner": "Sat::bus"},
        {
            "op": "add_req",
            "short_name": "REQ-M1",
            "name": "MassLimit",
            "owner": "Sat",
            "text": "Mass <= 150 kg.",
            "subject": "Sat::bus",
        },
        {"op": "add_satisfy", "source": "Sat::bus", "target": "REQ-M1", "owner": "Sat"},
        {"op": "set_attr", "target": "Sat::bus::mass", "value": 135.0},
    ]
    edited = asyncio.run(tools_model.model_edit(model_path, json.dumps(ops), stable_ids=True))
    assert edited["status"] == "ok"
    assert edited["applied"] == 5
    assert edited["error_count"] == 0

    queried = asyncio.run(tools_model.model_query(model_path, kind="PartUsage"))
    assert queried["status"] == "ok"
    assert queried["count"] == 1
    assert queried["elements"][0]["qualified_name"] == "Sat::bus"

    inspected = asyncio.run(tools_model.model_query(model_path, qualified_name="Sat::bus"))
    assert inspected["status"] == "ok"
    assert inspected["element"]["attributes"]["mass"]["value"] == 135.0

    impact = asyncio.run(tools_model.model_query(model_path, impact_of="Sat::bus"))
    assert impact["status"] == "ok"
    assert "Sat::MassLimit" in impact["impact"]["requirements"]


def test_model_show(tmp_path, vehicle):
    r = asyncio.run(tools_model.model_show(write_vehicle(tmp_path, vehicle), traceability=True))
    assert r["status"] == "ok"
    assert r["element_count"] == len(vehicle.elements)
    assert "Package: Vehicle" in r["tree"]
    assert "REQ-001" in r["trace_matrix"]


def test_model_validate_reports_issue_counts(tmp_path, vehicle):
    r = asyncio.run(tools_model.model_validate(write_vehicle(tmp_path, vehicle)))
    assert r["status"] == "ok"
    assert r["error_count"] == 0


def test_model_diff(tmp_path, vehicle):
    path = write_vehicle(tmp_path, vehicle)
    r = asyncio.run(tools_model.model_diff(path, path))
    assert r["status"] == "ok"
    assert r["identical"] is True


def test_model_export_writes_artifact(tmp_path, vehicle):
    out = tmp_path / "out" / "v.sysml"
    r = asyncio.run(
        tools_model.model_export(write_vehicle(tmp_path, vehicle), str(out), to="sysml")
    )
    assert r["status"] == "ok"
    assert out.exists()
    assert "package Vehicle {" in out.read_text(encoding="utf-8")


def test_model_diagram_writes_mmd(tmp_path, vehicle):
    out = tmp_path / "trace.mmd"
    r = asyncio.run(tools_model.model_diagram(write_vehicle(tmp_path, vehicle), str(out)))
    assert r["status"] == "ok"
    assert out.read_text(encoding="utf-8").startswith("flowchart LR")


def test_requirements_trace(tmp_path, vehicle):
    r = asyncio.run(tools_requirements.requirements_trace(write_vehicle(tmp_path, vehicle)))
    assert r["status"] == "ok"
    assert r["requirement_count"] == 2
    assert r["unsatisfied"] == ["REQ-001"]
    assert r["unverified"] == ["REQ-002"]
    assert r["satisfied_pct"] == 50.0


def test_requirements_extract_returns_specs(tmp_path, vehicle):
    r = asyncio.run(tools_requirements.requirements_extract(write_vehicle(tmp_path, vehicle)))
    assert r["status"] == "ok"
    # the vehicle fixture has no metricKey attributes, so zero specs is correct
    assert r["count"] == 0


def test_library_load_via_entry_point(tmp_path, monkeypatch):
    class FakeEP:
        name = "demo-lib"

        def load(self):
            def _loader(model_name):
                m = Model()
                builder.pkg(m, f"Lib_{model_name}")
                return m

            return _loader

    monkeypatch.setattr(tools_model, "_discover_libraries", lambda: {"demo-lib": FakeEP()})
    out = tmp_path / "lib.json"
    r = asyncio.run(tools_model.library_load(name="demo-lib", out=str(out)))
    assert r["status"] == "ok"
    assert out.exists()
    assert r["element_count"] == 1


def test_requirements_verify(tmp_path, vehicle):
    # the vehicle fixture has no bindings, so the run is empty but well-formed
    report = tmp_path / "run.json"
    r = asyncio.run(
        tools_requirements.requirements_verify(
            write_vehicle(tmp_path, vehicle), report_out=str(report)
        )
    )
    assert r["status"] == "ok"
    assert r["passed"] is True
    assert "warning" in r
    assert report.exists()


def test_requirements_verify_markdown_and_junit(tmp_path, vehicle):
    md_out = tmp_path / "run.md"
    r_md = asyncio.run(
        tools_requirements.requirements_verify(
            write_vehicle(tmp_path, vehicle),
            report_out=str(md_out),
            report_format="markdown",
        )
    )
    assert r_md["status"] == "ok"
    assert "## Verification Report" in md_out.read_text(encoding="utf-8")

    xml_out = tmp_path / "run.xml"
    r_xml = asyncio.run(
        tools_requirements.requirements_verify(
            write_vehicle(tmp_path, vehicle),
            report_out=str(xml_out),
            report_format="junit",
        )
    )
    assert r_xml["status"] == "ok"
    assert "<testsuite" in xml_out.read_text(encoding="utf-8")


def test_requirements_verify_report_traversal_rejected(tmp_path, vehicle):
    r = asyncio.run(
        tools_requirements.requirements_verify(
            write_vehicle(tmp_path, vehicle), report_out="../../evil.json"
        )
    )
    assert r["status"] == "failed"
    assert "traversal" in r["error"]


def test_model_edit_full_op_coverage_and_query_views(tmp_path):
    model_path = str(tmp_path / "full.json")
    assert asyncio.run(tools_model.model_create(model_path, "Sys"))["status"] == "ok"
    ops = [
        {"op": "add_part_def", "name": "Unit", "owner": "Sys"},
        {"op": "add_part", "name": "tx", "definition": "Sys::Unit", "owner": "Sys"},
        {"op": "add_part", "name": "rx", "definition": "Sys::Unit", "owner": "Sys"},
        {"op": "add_port", "name": "out", "owner": "Sys::tx"},
        {"op": "add_port", "name": "in", "owner": "Sys::rx"},
        {
            "op": "add_connect",
            "name": "link",
            "source": "Sys::tx::out",
            "target": "Sys::rx::in",
            "owner": "Sys",
        },
        {"op": "add_req", "short_name": "R1", "name": "Gain", "owner": "Sys"},
        {"op": "add_analysis", "name": "study", "subject": "Sys::tx", "owner": "Sys"},
        {"op": "add_verification", "name": "bench", "subject": "Sys::tx", "owner": "Sys"},
        {"op": "add_verify", "source": "Sys::study", "target": "R1", "owner": "Sys"},
        {"op": "add_allocate", "source": "R1", "target": "Sys::tx", "owner": "Sys"},
        {
            "op": "add_metadata",
            "name": "verificationBinding",
            "annotated": "Sys::study",
            "owner": "Sys",
            "values": {"engine": "demo"},
        },
        {"op": "remove", "target": "Sys::bench"},
    ]
    res = asyncio.run(tools_model.model_edit(model_path, json.dumps(ops)))
    assert res["status"] == "ok"
    assert res["applied"] == len(ops)

    impact = asyncio.run(tools_model.model_query(model_path, impact_of="Sys::tx"))
    assert impact["status"] == "ok"
    assert impact["impact"]["target"] == ["Sys::tx"]

    inspected = asyncio.run(tools_model.model_query(model_path, qualified_name="Sys::study"))
    assert inspected["status"] == "ok"
    assert inspected["element"]["kind"] == "AnalysisCaseUsage"
    assert inspected["element"]["metadata"][0]["values"]["engine"] == "demo"

    bad = asyncio.run(tools_model.model_edit(model_path, json.dumps([{"op": "unknown_op"}])))
    assert bad["status"] == "failed"


def test_run_server_dispatch_mcp1_and_mcp2(monkeypatch, tmp_path):
    from sysml2kit.mcp import server as mcp_server

    calls = []

    class FakeMcp2:
        def run(self, transport="stdio", **kwargs):
            calls.append(("v2", transport, kwargs))

    monkeypatch.setattr(mcp_server, "_get_server", lambda: FakeMcp2())
    mcp_server.run_server("streamable-http", workspace=tmp_path, host="127.0.0.1", port=9001)
    assert calls[-1] == ("v2", "streamable-http", {"host": "127.0.0.1", "port": 9001})

    class FakeSettings:
        host = ""
        port = 0

    class FakeMcp1:
        settings = FakeSettings()

        def run(self, transport="stdio"):
            calls.append(("v1", transport, self.settings.host, self.settings.port))

    monkeypatch.setattr(mcp_server, "_get_server", lambda: FakeMcp1())
    mcp_server.run_server("streamable-http", workspace=tmp_path, host="127.0.0.1", port=9002)
    assert calls[-1] == ("v1", "streamable-http", "127.0.0.1", 9002)


def documented_edit_ops():
    tool = next(t for t in asyncio.run(get_mcp().list_tools()) if t.name == "model_edit")
    schema = getattr(tool, "input_schema", None) or tool.inputSchema
    description = schema["properties"]["operations_json"]["description"]
    listing = description.split("(", 1)[1].split(")", 1)[0]
    return [item.strip() for item in listing.split(",")]


def test_every_documented_edit_op_is_implemented(vehicle):
    ops = documented_edit_ops()
    assert "add_package" in ops
    unknown = []
    for op in ops:
        # Most ops fail here for lack of arguments; only an op the dispatcher
        # does not know reports "unknown edit op".
        try:
            tools_model._apply_edit_operation(vehicle, {"op": op})
        except (KeyError, ValueError) as exc:
            if "unknown edit op" in str(exc):
                unknown.append(op)
    assert unknown == []


HAND_WRITTEN = """package P {
    // design note worth keeping
    part def A;
    part a : A;
    state def Modes;
}
"""


@pytest.mark.parse
def test_model_edit_refuses_to_delete_content_in_place(tmp_path):
    pytest.importorskip("sysmlpy")
    path = tmp_path / "m.sysml"
    path.write_text(HAND_WRITTEN, encoding="utf-8")
    ops = json.dumps([{"op": "add_part", "name": "b", "owner": "P"}])

    refused = asyncio.run(tools_model.model_edit(str(path), ops))
    assert refused["status"] == "failed"
    assert "comments" in refused["error"]
    assert "StateDefinition" in refused["error"]
    assert path.read_text(encoding="utf-8") == HAND_WRITTEN

    elsewhere = asyncio.run(tools_model.model_edit(str(path), ops, out="edited.sysml"))
    assert elsewhere["status"] == "ok"
    assert path.read_text(encoding="utf-8") == HAND_WRITTEN

    forced = asyncio.run(tools_model.model_edit(str(path), ops, allow_lossy=True))
    assert forced["status"] == "ok"
    assert "part b;" in path.read_text(encoding="utf-8")


@pytest.mark.parse
def test_model_edit_updates_a_lossless_file_in_place(tmp_path):
    pytest.importorskip("sysmlpy")
    path = tmp_path / "m.sysml"
    path.write_text("package P {\n    part a;\n}\n", encoding="utf-8")
    ops = json.dumps([{"op": "add_part", "name": "b", "owner": "P"}])
    result = asyncio.run(tools_model.model_edit(str(path), ops))
    assert result["status"] == "ok"
    assert "part b;" in path.read_text(encoding="utf-8")


@pytest.mark.parse
def test_model_export_refuses_to_delete_content_over_its_input(tmp_path):
    pytest.importorskip("sysmlpy")
    path = tmp_path / "m.sysml"
    path.write_text(HAND_WRITTEN, encoding="utf-8")
    refused = asyncio.run(tools_model.model_export(str(path), str(path), to="sysml"))
    assert refused["status"] == "failed"
    assert path.read_text(encoding="utf-8") == HAND_WRITTEN
