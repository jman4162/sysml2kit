"""The verification binding convention.

A ``MetadataUsage`` named ``verificationBinding`` (or typed by a
``metadata def verificationBinding``) annotating an ``AnalysisCaseUsage``
or ``VerificationCaseUsage`` binds that case to an engine:

- ``engine`` (required): a registry name, e.g. ``"phased-array-systems"``.
- ``configRef`` (optional): a ``.yaml``/``.yml``/``.json`` payload file,
  resolved relative to the model file's directory and containment-checked —
  configs live next to the model.
- ``modelRef.<dotted.path>`` (optional): pulls a live ``AttributeUsage``
  value from the model by qualified name (optionally with ``[unit]``
  conversion, e.g. ``"Terminal::array::frequency [Hz]"``) and deep-merges
  it into the payload so model attributes stay the single source of truth.
- ``payload.<dotted.path>`` (optional): scalar overrides deep-merged over the
  loaded config and model refs; dotted keys expand to nested dicts.
- ``fidelity`` / ``costSeconds`` (optional): rung label and declared runtime
  estimate for multi-fidelity ladders.

The runner never interprets payload contents; each engine owns its payload
schema. SPEC.md carries the normative statement.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from sysml2kit.model.analysis import AnalysisCaseUsage, VerificationCaseUsage
from sysml2kit.model.container import Model
from sysml2kit.model.metadata import MetadataUsage
from sysml2kit.model.structure import AttributeUsage
from sysml2kit.units import convert
from sysml2kit.workspace import validate_path_within

BINDING_NAME = "verificationBinding"
_PAYLOAD_PREFIX = "payload."
_MODEL_REF_PREFIX = "modelRef."
_MODEL_REF_RE = re.compile(r"^\s*(.+?)(?:\s*\[([^\]]+)\])?\s*$")


def is_binding(model: Model, element: MetadataUsage) -> bool:
    """Whether this metadata usage is a verificationBinding.

    Either the usage itself is named ``verificationBinding`` or it is a
    named usage typed by a ``metadata def verificationBinding`` — the
    typed form is what lets several sibling bindings (a fidelity ladder)
    coexist with distinct names.
    """
    if element.declared_name == BINDING_NAME:
        return True
    if element.definition is not None and element.definition.target in model.elements:
        return model.resolve(element.definition).declared_name == BINDING_NAME
    return False


class BindingError(ValueError):
    """A verificationBinding metadata is malformed or unresolvable."""


class VerificationBinding(BaseModel):
    """One analysis-to-engine binding extracted from a model."""

    analysis_id: str
    analysis: str
    engine: str
    config_ref: str | None = None
    overrides: dict[str, bool | int | float | str] = Field(default_factory=dict)
    #: Dotted payload paths bound to live model attribute qualified names.
    model_refs: dict[str, str] = Field(default_factory=dict)
    #: Rung label from the reserved ``fidelity`` metadata key.
    fidelity: str | None = None
    #: Declared wall-clock estimate from the reserved ``costSeconds`` key.
    cost_s: float | None = None

    @property
    def key(self) -> str:
        """Stable identity for one rung of one analysis."""
        return f"{self.analysis}#{self.fidelity or self.engine}"


def extract_bindings(model: Model) -> list[VerificationBinding]:
    """Return every verificationBinding in the model, in ownership order."""
    bindings: list[VerificationBinding] = []
    for element in model.iter_elements(kind=MetadataUsage):
        assert isinstance(element, MetadataUsage)
        if not is_binding(model, element):
            continue
        if element.annotated is None:
            raise BindingError(f"binding {element.element_id} annotates nothing")
        try:
            analysis = model.resolve(element.annotated)
        except KeyError as exc:
            raise BindingError(f"binding {element.element_id} annotates a missing element") from exc
        if not isinstance(analysis, AnalysisCaseUsage | VerificationCaseUsage):
            raise BindingError(
                f"binding {element.element_id} annotates {type(analysis).__name__}, "
                "expected an analysis or verification case usage"
            )
        engine = element.values.get("engine")
        if not isinstance(engine, str) or not engine:
            raise BindingError(f"binding on '{model.qualified_name(analysis)}' names no engine")
        config_ref = element.values.get("configRef")
        fidelity = element.values.get("fidelity")
        cost = element.values.get("costSeconds")
        cost_s: float | None = None
        if cost is not None:
            if isinstance(cost, bool) or not isinstance(cost, int | float) or cost < 0:
                raise BindingError(
                    f"binding on '{model.qualified_name(analysis)}' has invalid costSeconds {cost!r}"
                )
            cost_s = float(cost)
        overrides = {
            key[len(_PAYLOAD_PREFIX) :]: value
            for key, value in element.values.items()
            if key.startswith(_PAYLOAD_PREFIX)
        }
        model_refs = {
            key[len(_MODEL_REF_PREFIX) :]: str(value)
            for key, value in element.values.items()
            if key.startswith(_MODEL_REF_PREFIX)
        }
        bindings.append(
            VerificationBinding(
                analysis_id=str(analysis.element_id),
                analysis=model.qualified_name(analysis),
                engine=engine,
                config_ref=str(config_ref) if config_ref is not None else None,
                overrides=overrides,
                model_refs=model_refs,
                fidelity=str(fidelity) if fidelity is not None else None,
                cost_s=cost_s,
            )
        )
    return bindings


def _resolve_model_ref(model: Model, spec: str) -> bool | int | float | str:
    """Resolve a ``modelRef`` target (optional ``[unit]`` conversion) to a scalar."""
    match = _MODEL_REF_RE.match(spec)
    if not match:
        raise BindingError(f"invalid modelRef {spec!r}")
    qname = match.group(1).strip().replace(".", "::")
    target_unit = match.group(2).strip() if match.group(2) else None
    element = model.find_by_qualified_name(qname)
    if element is None:
        # Suffix match if the ref omitted the root package name.
        matches = [
            el for el in model.elements.values() if model.qualified_name(el).endswith("::" + qname)
        ]
        if len(matches) == 1:
            element = matches[0]
    if element is None:
        raise BindingError(f"modelRef {spec!r} not found in model")
    if (
        not isinstance(element, AttributeUsage)
        or element.value is None
        or element.value.value is None
    ):
        raise BindingError(f"modelRef {spec!r} is not an attribute with a value")
    val = element.value.value
    if target_unit is not None:
        if isinstance(val, bool) or not isinstance(val, int | float):
            raise BindingError(f"modelRef {spec!r}: cannot unit-convert non-numeric value {val!r}")
        if not element.value.unit:
            raise BindingError(
                f"modelRef {spec!r}: requested unit [{target_unit}] but attribute has no unit"
            )
        return convert(float(val), element.value.unit, target_unit)
    return val


def build_payload(
    binding: VerificationBinding, base_dir: Path, *, model: Model | None = None
) -> dict[str, Any]:
    """Load the binding's config file, resolve modelRefs, and merge dotted overrides."""
    payload: dict[str, Any] = {}
    if binding.config_ref:
        path = validate_path_within(base_dir / binding.config_ref, base_dir)
        if path.suffix == ".json":
            payload = json.loads(path.read_text(encoding="utf-8"))
        elif path.suffix in (".yaml", ".yml"):
            try:
                import yaml
            except ImportError as exc:
                raise ImportError(
                    "YAML configs need the 'verify' extra: pip install sysml2kit[verify]"
                ) from exc
            payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        else:
            raise BindingError(f"configRef {binding.config_ref!r}: expected .json/.yaml/.yml")
        if not isinstance(payload, dict):
            raise BindingError(f"configRef {binding.config_ref!r} did not contain a mapping")
    if binding.model_refs:
        if model is None:
            raise BindingError(
                f"binding '{binding.key}' declares modelRef entries but no model was provided"
            )
        for dotted, ref_spec in binding.model_refs.items():
            _set_dotted(payload, dotted, _resolve_model_ref(model, ref_spec))
    for dotted, value in binding.overrides.items():
        _set_dotted(payload, dotted, value)
    return payload


def _set_dotted(target: dict[str, Any], dotted: str, value: Any) -> None:
    keys = dotted.split(".")
    node = target
    for key in keys[:-1]:
        nxt = node.get(key)
        if not isinstance(nxt, dict):
            nxt = {}
            node[key] = nxt
        node = nxt
    node[keys[-1]] = value
