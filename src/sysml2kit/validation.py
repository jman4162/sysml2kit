"""Rule-based model validation.

Rules are registered in a module-level table and identified as ``S2K0NN``.
``validate(model)`` runs them all and returns issues sorted by severity.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection, Iterator
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

import sysml2kit
from sysml2kit.model.analysis import AnalysisCaseUsage, VerificationCaseUsage
from sysml2kit.model.base import Element, OpaqueElement, Relationship
from sysml2kit.model.container import Model
from sysml2kit.model.metadata import MetadataUsage
from sysml2kit.model.relations import (
    AllocateRelationship,
    DeriveRelationship,
    SatisfyRelationship,
    VerifyRelationship,
)
from sysml2kit.model.requirements import RequirementUsage
from sysml2kit.model.structure import (
    AttributeDefinition,
    AttributeUsage,
    Package,
    PartDefinition,
    PartUsage,
    PortDefinition,
    PortUsage,
)
from sysml2kit.units import is_valid_unit

Severity = Literal["error", "warning", "info"]
_ORDER: dict[Severity, int] = {"error": 0, "warning": 1, "info": 2}
_SARIF_LEVEL: dict[Severity, str] = {"error": "error", "warning": "warning", "info": "note"}
_VALID_OPS = frozenset({">=", "<=", "==", ">", "<"})
_VALID_SEVERITIES = frozenset({"must", "should", "nice"})
_STRUCTURAL_TARGETS = (PartUsage, PartDefinition, PortUsage, PortDefinition, Package)


@dataclass(frozen=True)
class ValidationIssue:
    """One finding from one rule against one element."""

    rule_id: str
    severity: Severity
    element_id: UUID | None
    message: str


Rule = Callable[[Model], Iterator[ValidationIssue]]
RULES: dict[str, Rule] = {}


def rule(rule_id: str) -> Callable[[Rule], Rule]:
    """Register a validation rule under an ``S2K`` id."""

    def register(fn: Rule) -> Rule:
        RULES[rule_id] = fn
        return fn

    return register


def validate(
    model: Model,
    *,
    rules: Collection[str] | None = None,
    ignore: Collection[str] | None = None,
) -> list[ValidationIssue]:
    """Run selected rules (all by default); issues return sorted errors-first."""
    selected = set(RULES) if rules is None else (set(rules) & set(RULES))
    if ignore is not None:
        selected -= set(ignore)
    issues = [issue for rid, fn in RULES.items() if rid in selected for issue in fn(model)]
    return sorted(issues, key=lambda i: (_ORDER[i.severity], i.rule_id))


def to_sarif(issues: list[ValidationIssue], *, model_uri: str = "model") -> dict[str, Any]:
    """Format validation issues as a SARIF 2.1.0 log for CI code scanning."""
    rules_meta = [
        {
            "id": rid,
            "shortDescription": {"text": (fn.__doc__ or rid).strip().splitlines()[0]},
        }
        for rid, fn in sorted(RULES.items())
    ]
    results = [
        {
            "ruleId": issue.rule_id,
            "level": _SARIF_LEVEL[issue.severity],
            "message": {"text": issue.message},
            "locations": [
                {
                    "physicalLocation": {"artifactLocation": {"uri": model_uri}},
                    **(
                        {"logicalLocations": [{"fullyQualifiedName": str(issue.element_id)}]}
                        if issue.element_id is not None
                        else {}
                    ),
                }
            ],
        }
        for issue in issues
    ]
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "sysml2kit",
                        "version": sysml2kit.__version__,
                        "informationUri": "https://jman4162.github.io/sysml2kit/",
                        "rules": rules_meta,
                    }
                },
                "results": results,
            }
        ],
    }


@rule("S2K001")
def dangling_refs(model: Model) -> Iterator[ValidationIssue]:
    """error: a reference points at an element that is not in the model."""
    for eid, fieldname, missing in model.check_refs():
        yield ValidationIssue(
            "S2K001", "error", eid, f"field '{fieldname}' references missing element {missing}"
        )


@rule("S2K002")
def duplicate_short_names(model: Model) -> Iterator[ValidationIssue]:
    """error: two requirements share a declared short name (requirement id)."""
    counts = Counter(
        el.declared_short_name
        for el in model.iter_elements(kind=RequirementUsage)
        if el.declared_short_name
    )
    for short, n in counts.items():
        if n > 1:
            yield ValidationIssue(
                "S2K002", "error", None, f"requirement id '{short}' is declared {n} times"
            )


@rule("S2K003")
def sibling_name_clash(model: Model) -> Iterator[ValidationIssue]:
    """error: two named siblings clash, which also breaks stable-id hashing."""
    scopes: list[list[Element]] = [
        [model.elements[r] for r in model.roots],
        *([model.owned_by(eid) for eid in model.owned]),
    ]
    for siblings in scopes:
        counts = Counter(el.declared_name for el in siblings if el.declared_name)
        for name, n in counts.items():
            if n > 1:
                yield ValidationIssue(
                    "S2K003", "error", None, f"sibling name '{name}' is used {n} times in one scope"
                )


@rule("S2K004")
def relationship_endpoint_kinds(model: Model) -> Iterator[ValidationIssue]:
    """error: a traceability relationship points at the wrong element kind."""
    req_expectations: list[tuple[type[Relationship], str]] = [
        (SatisfyRelationship, "target"),
        (VerifyRelationship, "target"),
        (DeriveRelationship, "source"),
        (DeriveRelationship, "target"),
    ]
    for kind, end in req_expectations:
        for rel in model.relationships(kind=kind):
            ref = getattr(rel, end)
            if ref.target not in model.elements:
                continue  # S2K001 reports it
            element = model.resolve(ref)
            if not isinstance(element, RequirementUsage):
                yield ValidationIssue(
                    "S2K004",
                    "error",
                    rel.element_id,
                    f"{type(rel).__name__} {end} must be a requirement, "
                    f"got {type(element).__name__} '{element.label}'",
                )
    for rel in model.relationships(kind=AllocateRelationship):
        if rel.target.target not in model.elements:
            continue  # S2K001 reports it
        target_el = model.resolve(rel.target)
        if not isinstance(target_el, _STRUCTURAL_TARGETS):
            yield ValidationIssue(
                "S2K004",
                "error",
                rel.element_id,
                f"AllocateRelationship target must be a part/port/package, "
                f"got {type(target_el).__name__} '{target_el.label}'",
            )


@rule("S2K005")
def unresolvable_definition(model: Model) -> Iterator[ValidationIssue]:
    """error: a usage's definition ref resolves to nothing.

    A subset of S2K001 kept separate because typing errors deserve their own id.
    """
    for el in model.iter_elements():
        definition = getattr(el, "definition", None)
        if definition is not None and definition.target not in model.elements:
            yield ValidationIssue(
                "S2K005", "error", el.element_id, f"'{el.label}' is typed by a missing definition"
            )


@rule("S2K006")
def unparseable_units(model: Model) -> Iterator[ValidationIssue]:
    """warning: an attribute value or attribute definition carries a unit pint cannot parse."""
    for el in model.iter_elements(kind=AttributeUsage):
        assert isinstance(el, AttributeUsage)
        if el.value is not None and el.value.unit and not is_valid_unit(el.value.unit):
            yield ValidationIssue(
                "S2K006",
                "warning",
                el.element_id,
                f"attribute '{el.label}' has unparseable unit '{el.value.unit}'",
            )
    for el in model.iter_elements(kind=AttributeDefinition):
        assert isinstance(el, AttributeDefinition)
        if el.unit and not is_valid_unit(el.unit):
            yield ValidationIssue(
                "S2K006",
                "warning",
                el.element_id,
                f"attribute definition '{el.label}' has unparseable unit '{el.unit}'",
            )


@rule("S2K007")
def requirement_without_subject(model: Model) -> Iterator[ValidationIssue]:
    """warning: a requirement names no subject and nothing satisfies it."""
    for el in model.iter_elements(kind=RequirementUsage):
        assert isinstance(el, RequirementUsage)
        has_satisfier = bool(model.relationships(kind=SatisfyRelationship, target=el))
        if el.subject is None and not has_satisfier:
            yield ValidationIssue(
                "S2K007",
                "warning",
                el.element_id,
                f"requirement '{el.label}' has no subject and no satisfier",
            )


@rule("S2K008")
def empty_package(model: Model) -> Iterator[ValidationIssue]:
    """info: a package owns nothing."""
    for el in model.iter_elements(kind=Package):
        if not model.owned_by(el):
            yield ValidationIssue("S2K008", "info", el.element_id, f"package '{el.label}' is empty")


@rule("S2K009")
def opaque_share(model: Model) -> Iterator[ValidationIssue]:
    """info: opaque elements are present (fine, but worth knowing)."""
    opaque = sum(1 for el in model.iter_elements(kind=OpaqueElement))
    if opaque:
        yield ValidationIssue(
            "S2K009", "info", None, f"{opaque} element(s) outside the pragmatic profile"
        )


@rule("S2K010")
def fidelity_ladder_shape(model: Model) -> Iterator[ValidationIssue]:
    """error: two bindings on one analysis share a fidelity label; warning: mixed labeling."""
    from sysml2kit.verify.binding import is_binding

    per_analysis: dict[UUID, list[str | None]] = {}
    for el in model.iter_elements(kind=MetadataUsage):
        assert isinstance(el, MetadataUsage)
        if not is_binding(model, el) or el.annotated is None:
            continue
        label = el.values.get("fidelity")
        per_analysis.setdefault(el.annotated.target, []).append(
            str(label) if label is not None else None
        )
    for analysis_id, labels in per_analysis.items():
        if len(labels) < 2:
            continue
        named = [label for label in labels if label is not None]
        duplicates = {label for label in named if named.count(label) > 1}
        if duplicates:
            yield ValidationIssue(
                "S2K010",
                "error",
                analysis_id,
                f"multiple bindings share fidelity label(s) {sorted(duplicates)}",
            )
        if named and len(named) != len(labels):
            yield ValidationIssue(
                "S2K010",
                "warning",
                analysis_id,
                "some sibling bindings declare a fidelity label and some do not",
            )


@rule("S2K011")
def metric_key_convention(model: Model) -> Iterator[ValidationIssue]:
    """error/warning: malformed metricKey requirement attributes."""
    for req in model.iter_elements(kind=RequirementUsage):
        assert isinstance(req, RequirementUsage)
        attrs = {
            child.declared_name: child
            for child in model.owned_by(req)
            if isinstance(child, AttributeUsage) and child.declared_name
        }
        metric = attrs.get("metricKey")
        if metric is None:
            continue
        if (
            metric.value is None
            or not isinstance(metric.value.value, str)
            or not metric.value.value
        ):
            yield ValidationIssue(
                "S2K011",
                "error",
                req.element_id,
                f"requirement '{req.label}' has non-string or empty metricKey",
            )
            continue
        threshold = attrs.get("threshold")
        op_attr = attrs.get("op")
        if threshold is not None and threshold.value is not None:
            val = threshold.value.value
            if isinstance(val, bool) or not isinstance(val, int | float):
                yield ValidationIssue(
                    "S2K011",
                    "error",
                    req.element_id,
                    f"requirement '{req.label}' threshold must be numeric, got {val!r}",
                )
        if (
            op_attr is not None
            and op_attr.value is not None
            and op_attr.value.value not in _VALID_OPS
        ):
            yield ValidationIssue(
                "S2K011",
                "error",
                req.element_id,
                f"requirement '{req.label}' has invalid op {op_attr.value.value!r}",
            )
        if (threshold is None) != (op_attr is None):
            yield ValidationIssue(
                "S2K011",
                "warning",
                req.element_id,
                f"requirement '{req.label}' declares metricKey with incomplete threshold/op pair",
            )
        sev_attr = attrs.get("severity")
        if (
            sev_attr is not None
            and sev_attr.value is not None
            and sev_attr.value.value not in _VALID_SEVERITIES
        ):
            yield ValidationIssue(
                "S2K011",
                "warning",
                req.element_id,
                f"requirement '{req.label}' has unrecognized severity {sev_attr.value.value!r}",
            )


@rule("S2K012")
def verification_binding_shape(model: Model) -> Iterator[ValidationIssue]:
    """error: malformed verificationBinding metadata."""
    from sysml2kit.verify.binding import is_binding

    for el in model.iter_elements(kind=MetadataUsage):
        assert isinstance(el, MetadataUsage)
        if not is_binding(model, el):
            continue
        if el.annotated is None:
            yield ValidationIssue(
                "S2K012", "error", el.element_id, f"binding '{el.label}' annotates nothing"
            )
        elif el.annotated.target in model.elements:
            target = model.resolve(el.annotated)
            if not isinstance(target, AnalysisCaseUsage | VerificationCaseUsage):
                yield ValidationIssue(
                    "S2K012",
                    "error",
                    el.element_id,
                    f"binding '{el.label}' annotates {type(target).__name__}, "
                    "expected AnalysisCaseUsage or VerificationCaseUsage",
                )
        engine = el.values.get("engine")
        if not isinstance(engine, str) or not engine:
            yield ValidationIssue(
                "S2K012", "error", el.element_id, f"binding '{el.label}' names no engine"
            )
        cost = el.values.get("costSeconds")
        if cost is not None and (
            isinstance(cost, bool) or not isinstance(cost, int | float) or cost < 0
        ):
            yield ValidationIssue(
                "S2K012",
                "error",
                el.element_id,
                f"binding '{el.label}' has invalid costSeconds {cost!r}",
            )
