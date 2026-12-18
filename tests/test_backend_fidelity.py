"""Parse-fidelity tests for the raw-dict sysmlpy backend.

These pin the v0.2 contract: names, short names, docs, feature typing,
multiplicity, attribute values with units, requirement subjects, and satisfy
traceability survive a text parse. Constructs sysmlpy's visitor discards
(dependency statements, allocate/connect endpoints, verification cases) are
pinned as documented losses so an upstream fix shows up as a test failure.
"""

import pytest

pytest.importorskip("sysmlpy")

from sysml2kit.backends import get_backend
from sysml2kit.diff import diff_models
from sysml2kit.model import (
    AttributeUsage,
    Model,
    PartUsage,
    RequirementUsage,
    SatisfyRelationship,
    builder,
)
from sysml2kit.text import write_model
from sysml2kit.verify.binding import extract_bindings

pytestmark = pytest.mark.parse

backend = get_backend("sysmlpy")


def parse(text: str) -> Model:
    return backend.parse(text)


def test_short_name():
    model = parse("package P { requirement <'REQ-001'> Range; }")
    req = model.find(name="Range")[0]
    assert req.declared_short_name == "REQ-001"


def test_cross_package_typing():
    model = parse("package Lib { part def Widget; }\npackage P { part b : Lib::Widget; }")
    b = model.find(name="b")[0]
    assert isinstance(b, PartUsage)
    assert b.definition is not None
    assert model.resolve(b.definition).declared_name == "Widget"


def test_same_package_typing():
    model = parse("package P { part def Amp; part a1 : Amp; }")
    a1 = model.find(name="a1")[0]
    assert isinstance(a1, PartUsage)
    assert a1.definition is not None


@pytest.mark.parametrize(
    ("mult", "expected"), [("[2]", "[2]"), ("[1..*]", "[1..*]"), ("[1..4]", "[1..4]")]
)
def test_multiplicity(mult, expected):
    model = parse(f"package P {{ part motors {mult}; }}")
    motors = model.find(name="motors")[0]
    assert isinstance(motors, PartUsage)
    assert motors.multiplicity == expected


def test_attribute_value_real_with_unit():
    model = parse("package P { part b { attribute cap = 75.5 [kWh]; } }")
    cap = model.find(name="cap")[0]
    assert isinstance(cap, AttributeUsage)
    assert cap.value is not None
    assert cap.value.value == 75.5
    assert cap.value.unit == "kWh"


def test_attribute_value_int_and_string():
    model = parse('package P { attribute n = 4; attribute pol = "RHCP"; }')
    n = model.find(name="n")[0]
    pol = model.find(name="pol")[0]
    assert n.value.value == 4  # type: ignore[union-attr]
    assert pol.value.value == "RHCP"  # type: ignore[union-attr]


def test_requirement_subject_and_text():
    model = parse(
        "package P { part b; requirement <'R1'> A { doc /* the shall text */ subject b; } }"
    )
    req = model.find(name="A")[0]
    assert isinstance(req, RequirementUsage)
    assert req.text == "the shall text"
    assert req.subject is not None
    assert model.resolve(req.subject).declared_name == "b"


def test_docs_at_three_scopes():
    model = parse(
        "package P { doc /* pkg doc */ part b { doc /* part doc */ } "
        "requirement <'R1'> A { doc /* req text */ } }"
    )
    assert model.find(name="P")[0].doc == "pkg doc"
    assert model.find(name="b")[0].doc == "part doc"
    req = model.find(name="A")[0]
    assert isinstance(req, RequirementUsage)
    assert req.text == "req text"


def test_satisfy_at_package_level():
    model = parse("package P { part b; requirement <'R1'> A; satisfy A by b; }")
    rels = model.relationships(kind=SatisfyRelationship)
    assert len(rels) == 1
    assert model.resolve(rels[0].source).declared_name == "b"
    assert model.resolve(rels[0].target).declared_name == "A"


def test_satisfy_inside_part_body():
    # The wrapper-object API drops this; the raw dict keeps it.
    model = parse("package P { requirement <'R1'> A; part amp { satisfy A by amp; } }")
    rels = model.relationships(kind=SatisfyRelationship)
    assert len(rels) == 1


def test_satisfy_dotted_source_path():
    model = parse(
        "package P { requirement <'R1'> A; part t { part array; } satisfy A by t.array; }"
    )
    rels = model.relationships(kind=SatisfyRelationship)
    assert len(rels) == 1
    assert model.resolve(rels[0].source).declared_name == "array"


def test_package_imports():
    model = parse("package Lib { part def W; }\npackage P { public import Lib::*; }")
    pkg = model.find(name="P")[0]
    assert pkg.imports == ["Lib::*"]  # type: ignore[attr-defined]


def test_documented_loss_dependency_statements():
    """Pinned upstream loss: dependency never reaches the visitor output.

    When this starts failing, sysmlpy fixed it - wire verify/derive through.
    """
    model = parse("package P { part b; requirement <'R1'> A; dependency b to A; }")
    kinds = {type(el).__name__ for el in model.iter_elements()}
    assert "DeriveRelationship" not in kinds
    assert "VerifyRelationship" not in kinds


def test_connection_endpoints_round_trip():
    """Connection endpoints survive parsing natively on sysmlpy 0.106+."""
    model = parse(
        "package P { part a { port pa; } part b { port pb; } connection c connect a.pa to b.pb; }"
    )
    conn = model.find(name="c")[0]
    assert conn.source is not None  # type: ignore[attr-defined]
    assert conn.target is not None  # type: ignore[attr-defined]
    assert model.qualified_name(conn.source.target) == "P::a::pa"  # type: ignore[attr-defined]
    assert model.qualified_name(conn.target.target) == "P::b::pb"  # type: ignore[attr-defined]


def test_standard_verification_case_and_objective_verify():
    """Standard SysML v2 verification cases with objective { verify req; } parse natively."""
    from sysml2kit.model import VerificationCaseUsage, VerifyRelationship

    model = parse(
        "package P {\n"
        "    requirement <'R1'> A;\n"
        "    verification def BenchDef;\n"
        "    verification bench : BenchDef { objective { verify A; } }\n"
        "}\n"
    )
    ver = model.find_by_qualified_name("P::bench")
    assert isinstance(ver, VerificationCaseUsage)
    assert ver.definition is not None
    assert model.resolve(ver.definition).declared_name == "BenchDef"
    rels = model.relationships(kind=VerifyRelationship)
    assert len(rels) == 1
    assert model.resolve(rels[0].source).declared_name == "bench"
    assert model.resolve(rels[0].target).declared_name == "A"


def test_builder_write_parse_round_trip_is_lossless_for_covered_subset():
    model = Model()
    pkg = builder.pkg(model, "Terminal")
    amp_def = builder.part_def(model, "Amplifier", owner=pkg)
    amp = builder.part(model, "amp", owner=pkg, definition=amp_def, multiplicity="[2]")
    builder.attr(model, "power", 52.0, owner=amp, unit="dBW")
    req = builder.req(
        model, "REQ-P", "PowerFloor", owner=pkg, text="Power shall exceed 50 dBW.", subject=amp
    )
    builder.satisfy(model, source=amp, target=req, owner=pkg)

    reparsed = backend.parse(write_model(model))
    entries = diff_models(model, reparsed, by_name=True)
    # provenance fields (source/confidence) do not exist in textual notation
    real = [e for e in entries if "source" not in e.detail or "->" not in e.detail]
    assert [e for e in real if e.kind in ("added", "removed")] == []


def test_named_dependency_reifies_verify_and_derive():
    model = parse(
        "package P { requirement <'R1'> A; requirement <'R2'> B; analysis ana; "
        "dependency verify_1 from ana to A; dependency derive_1 from B to A; }"
    )
    kinds = {type(el).__name__ for el in model.iter_elements()}
    assert "VerifyRelationship" in kinds
    assert "DeriveRelationship" in kinds


def test_allocate_endpoints_survive_with_shim():
    model = parse("package P { part b; requirement <'R1'> A; allocate A to b; }")
    from sysml2kit.model import AllocateRelationship

    rels = model.relationships(kind=AllocateRelationship)
    assert len(rels) == 1
    assert model.resolve(rels[0].source).declared_name == "A"
    assert model.resolve(rels[0].target).declared_name == "b"


def test_metadata_binding_survives_text():
    model = parse(
        "package P { analysis ana; metadata verificationBinding about ana { "
        'engine = "fake"; configRef = "cfg.yaml"; payload.x = 5.0; flag = true; } }'
    )
    from sysml2kit.model.metadata import MetadataUsage

    (metadata,) = [el for el in model.iter_elements() if isinstance(el, MetadataUsage)]
    assert metadata.declared_name == "verificationBinding"
    assert metadata.values == {
        "engine": "fake",
        "configRef": "cfg.yaml",
        "payload.x": 5.0,
        "flag": True,
    }
    assert metadata.annotated is not None
    assert model.resolve(metadata.annotated).declared_name == "ana"


def test_full_traceability_round_trip():
    """The v0.4 M1 claim: all four relationship kinds and bindings survive text."""
    from sysml2kit.model import (
        AllocateRelationship,
        DeriveRelationship,
        SatisfyRelationship,
        VerifyRelationship,
    )
    from sysml2kit.model.metadata import MetadataUsage

    model = Model()
    pkg = builder.pkg(model, "Loop")
    part = builder.part(model, "amp", owner=pkg)
    req_a = builder.req(model, "R1", "Power", owner=pkg)
    req_b = builder.req(model, "R2", "DerivedPower", owner=pkg)
    ana = builder.analysis(model, "study", owner=pkg)
    builder.satisfy(model, source=part, target=req_a, owner=pkg)
    builder.verify(model, source=ana, target=req_a, owner=pkg)
    builder.derive(model, source=req_b, target=req_a, owner=pkg)
    builder.allocate(model, source=req_a, target=part, owner=pkg)
    builder.metadata(
        model, ana, {"engine": "fake", "configRef": "c.json"}, name="verificationBinding"
    )

    reparsed = backend.parse(write_model(model))
    for kind in (SatisfyRelationship, VerifyRelationship, DeriveRelationship, AllocateRelationship):
        assert len(reparsed.relationships(kind=kind)) == 1, kind.__name__
    (metadata,) = [el for el in reparsed.iter_elements() if isinstance(el, MetadataUsage)]
    assert metadata.values["engine"] == "fake"

    from sysml2kit.verify import extract_bindings

    (binding,) = extract_bindings(reparsed)
    assert binding.engine == "fake"
    assert binding.config_ref == "c.json"


def test_typed_binding_ladder_round_trip():
    """Named usages typed by 'metadata def verificationBinding' survive text."""
    model = Model()
    pkg = builder.pkg(model, "Ladder")
    binding_def = builder.metadata_def(model, "verificationBinding", owner=pkg)
    analysis = builder.analysis(model, "study", owner=pkg)
    builder.metadata(
        model,
        analysis,
        {"engine": "a", "fidelity": "analytic", "costSeconds": 0.001},
        name="analyticBinding",
        definition=binding_def,
    )
    builder.metadata(
        model,
        analysis,
        {"engine": "b", "fidelity": "pattern", "costSeconds": 1.0},
        name="patternBinding",
        definition=binding_def,
    )
    model.assign_stable_ids()  # distinct names: no sibling clash

    reparsed = backend.parse(write_model(model))
    bindings = {b.fidelity: b for b in extract_bindings(reparsed)}
    assert set(bindings) == {"analytic", "pattern"}
    assert bindings["analytic"].engine == "a"
    assert bindings["pattern"].cost_s == 1.0


def test_plain_named_metadata_is_not_a_binding():
    model = Model()
    pkg = builder.pkg(model, "P")
    analysis = builder.analysis(model, "study", owner=pkg)
    builder.metadata(model, analysis, {"engine": "a"}, name="somethingElse")
    assert extract_bindings(model) == []


def test_boolean_and_negative_and_escaped_attributes_round_trip():
    src = (
        "package P {\n"
        "    attribute flag = true;\n"
        "    attribute off = false;\n"
        "    attribute sll = -16.0 [dB];\n"
        "    attribute offset = -5;\n"
        "    attribute gain = -3.25;\n"
        "    attribute step = 1.5e-3 [Hz];\n"
        '    attribute note = "a \\"quoted\\" value";\n'
        "    part 'state';\n"
        "}\n"
    )
    model = parse(src)
    assert model.find(name="flag")[0].value.value is True  # type: ignore[attr-defined]
    assert model.find(name="off")[0].value.value is False  # type: ignore[attr-defined]
    sll_val = model.find(name="sll")[0].value  # type: ignore[attr-defined]
    assert sll_val.value == pytest.approx(-16.0)
    assert sll_val.unit == "dB"
    assert model.find(name="offset")[0].value.value == -5  # type: ignore[attr-defined]
    assert model.find(name="gain")[0].value.value == pytest.approx(-3.25)  # type: ignore[attr-defined]
    step_val = model.find(name="step")[0].value  # type: ignore[attr-defined]
    assert step_val.value == pytest.approx(1.5e-3)
    assert step_val.unit == "Hz"
    assert model.find(name="note")[0].value.value == 'a "quoted" value'  # type: ignore[attr-defined]
    assert model.find(name="state")[0].declared_name == "state"

    reparsed = parse(write_model(model))
    assert reparsed.find(name="flag")[0].value.value is True  # type: ignore[attr-defined]
    assert reparsed.find(name="sll")[0].value.value == pytest.approx(-16.0)  # type: ignore[attr-defined]
    assert reparsed.find(name="sll")[0].value.unit == "dB"  # type: ignore[attr-defined]
    assert reparsed.find(name="offset")[0].value.value == -5  # type: ignore[attr-defined]
    assert reparsed.find(name="note")[0].value.value == 'a "quoted" value'  # type: ignore[attr-defined]


def test_multi_package_scoped_typing_and_typed_subject():
    src = (
        "package A { part def Sensor; part s : Sensor; }\n"
        "package B {\n"
        "    part def Sensor;\n"
        "    part s : Sensor;\n"
        "    requirement <'R1'> Check { subject x : Sensor; }\n"
        "}\n"
    )
    model = parse(src)
    sa = model.find_by_qualified_name("A::s")
    sb = model.find_by_qualified_name("B::s")
    assert isinstance(sa, PartUsage)
    assert sa.definition is not None
    assert isinstance(sb, PartUsage)
    assert sb.definition is not None
    assert model.qualified_name(sa.definition.target) == "A::Sensor"
    assert model.qualified_name(sb.definition.target) == "B::Sensor"
    req = model.find_by_qualified_name("B::Check")
    assert isinstance(req, RequirementUsage)
    assert req.subject is not None
    assert model.qualified_name(req.subject.target) == "B::Sensor"


def test_metadata_redefines_syntax_and_satcom_fixture_verify_links():
    from pathlib import Path

    from sysml2kit.model import VerifyRelationship

    model = parse(
        "package P { analysis ana; metadata verificationBinding about ana { "
        ':>> engine = "fake"; payload.msg = "hi \\"there\\""; } }'
    )
    (binding,) = extract_bindings(model)
    assert binding.engine == "fake"
    assert binding.overrides["msg"] == 'hi "there"'

    satcom = parse(Path("tests/fixtures/SatcomTerminal28GHz.sysml").read_text(encoding="utf-8"))
    assert len(satcom.relationships(kind=VerifyRelationship)) == 8


def test_backend_entry_point_registration():
    from sysml2kit.backends import available_backends, register_backend

    class DummyBackend:
        name = "dummy-test"

        def parse(self, text: str, *, filename: str | None = None) -> Model:
            return Model()

        def parse_files(self, paths):
            return Model()

    register_backend("dummy-test", DummyBackend)
    assert "dummy-test" in available_backends()
    assert get_backend("dummy-test").name == "dummy-test"


@pytest.mark.parametrize(
    "expression",
    [
        "enabled",
        "not enabled",
        "gain >= 15.0",
        "a + b - c <= d * 2",
        "(a + b) * c > 1",
        "a == 1 and b != 2 or c",
        "a ** 2 > 1",
        "a implies b",
        "a or b xor c",
        "a and (b or not c)",
        "x.gain >= 2",
        "Lib::limit >= 1",
        'name == "x"',
        "-a < b",
        "mass <= 5.0 [kg]",
    ],
)
def test_constraint_expression_survives_exactly(expression):
    model = parse(f"package P {{ constraint c {{ {expression} }} }}")
    assert model.find(name="c")[0].expression == expression  # type: ignore[attr-defined]
    again = parse(write_model(model))
    assert again.find(name="c")[0].expression == expression  # type: ignore[attr-defined]


def test_unsupported_constraint_expression_is_dropped_with_a_warning(caplog):
    model = parse("package P { constraint c { f(a, b) > 1 } }")
    assert model.find(name="c")[0].expression is None  # type: ignore[attr-defined]
    assert "expression" in caplog.text


@pytest.mark.parametrize(
    "expression",
    ["a + 2.0", "a", "not a", "1.0 + 2.0", "2 * 3", "true and false", "5 [kg] * 2", '"a" + "b"'],
)
def test_non_literal_attribute_value_is_not_turned_into_a_string(expression, caplog):
    model = parse(f"package P {{ attribute a = 1.0; attribute b = {expression}; }}")
    b = model.find(name="b")[0]
    assert isinstance(b, AttributeUsage)
    assert b.value is None
    assert "expression" in caplog.text


@pytest.mark.parametrize(
    ("text", "value", "unit"),
    [
        ("-5", -5, None),
        ("(1.0)", 1.0, None),
        ("-16.0 [dB]", -16.0, "dB"),
        ("1.5e-3 [m/s]", 0.0015, "m/s"),
        ("not true", False, None),
    ],
)
def test_literal_attribute_values_still_parse(text, value, unit):
    model = parse(f"package P {{ attribute b = {text}; }}")
    parsed = model.find(name="b")[0].value  # type: ignore[attr-defined]
    assert (parsed.value, parsed.unit) == (value, unit)


def test_constraint_expression_in_a_multi_file_parse(tmp_path):
    paths = []
    for name, expression in (("A", "x >= 1"), ("B", "y <= 2")):
        path = tmp_path / f"{name}.sysml"
        path.write_text(f"package {name} {{ constraint c {{ {expression} }} }}", encoding="utf-8")
        paths.append(path)
    model = backend.parse_files(paths)
    found = {model.qualified_name(c): c.expression for c in model.find(name="c")}  # type: ignore[attr-defined]
    assert found == {"A::c": "x >= 1", "B::c": "y <= 2"}
