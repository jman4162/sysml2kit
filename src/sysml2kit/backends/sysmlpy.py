"""The sysmlpy parse backend (``pip install sysml2kit[parse]``).

Parses with ``sysmlpy.load_grammar_antlr`` and walks the raw ANTLR dict it
returns directly, without runtime monkey-patching: names, short names,
reserved-keyword identifiers, docs, feature typing, multiplicity, attribute
values with units (numbers, booleans, escaped strings), requirement subjects,
``satisfy``/``allocate``/``connect`` endpoints, named ``verify_``/``derive_``
dependencies, standard ``verification`` cases with ``objective { verify ... }``,
and package-level metadata bindings all round-trip natively on sysmlpy 0.106+.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

from sysml2kit.backends._expressions import (
    UnsupportedExpressionError,
    appears_in,
    literal_operand,
    render,
    squash,
)
from sysml2kit.model.analysis import (
    AnalysisCaseDefinition,
    AnalysisCaseUsage,
    VerificationCaseDefinition,
    VerificationCaseUsage,
)
from sysml2kit.model.base import Element, OpaqueElement, Ref
from sysml2kit.model.container import Model
from sysml2kit.model.metadata import MetadataDefinition, MetadataUsage
from sysml2kit.model.relations import (
    AllocateRelationship,
    DeriveRelationship,
    SatisfyRelationship,
    VerifyRelationship,
)
from sysml2kit.model.requirements import (
    ConstraintUsage,
    RequirementDefinition,
    RequirementUsage,
)
from sysml2kit.model.structure import (
    AttributeDefinition,
    AttributeUsage,
    ConnectionUsage,
    InterfaceDefinition,
    Package,
    PartDefinition,
    PartUsage,
    PortDefinition,
    PortUsage,
)
from sysml2kit.model.values import AttributeValue

logger = logging.getLogger(__name__)

#: Raw-dict node type -> profile class.
_NODE_MAP: dict[str, type[Element]] = {
    "Package": Package,
    "PartDefinition": PartDefinition,
    "PartUsage": PartUsage,
    "PortDefinition": PortDefinition,
    "PortUsage": PortUsage,
    "InterfaceDefinition": InterfaceDefinition,
    "AttributeDefinition": AttributeDefinition,
    "AttributeUsage": AttributeUsage,
    "RequirementDefinition": RequirementDefinition,
    "RequirementUsage": RequirementUsage,
    "ConstraintUsage": ConstraintUsage,
    "AnalysisCaseDefinition": AnalysisCaseDefinition,
    "AnalysisCaseUsage": AnalysisCaseUsage,
    "VerificationCaseDefinition": VerificationCaseDefinition,
    "VerificationCaseUsage": VerificationCaseUsage,
    "ConnectionUsage": ConnectionUsage,
    "MetadataDefinition": MetadataDefinition,
}

#: Keys never descended when extracting declaration-level facts.
_BODY_KEYS = frozenset({"body", "completion"})


def _require_sysmlpy() -> Any:
    try:
        import sysmlpy
    except ImportError as exc:  # pragma: no cover - exercised via the error message test
        raise ImportError("parsing needs the 'parse' extra: pip install sysml2kit[parse]") from exc
    return sysmlpy


# ------------------------------------------------------------- dict walkers
def _iter_nodes(
    node: Any, name: str, *, skip_keys: frozenset[str] = frozenset()
) -> Iterator[dict[str, Any]]:
    if isinstance(node, dict):
        if node.get("name") == name:
            yield node
        for key, value in node.items():
            if key == "name" or key in skip_keys:
                continue
            yield from _iter_nodes(value, name, skip_keys=skip_keys)
    elif isinstance(node, list):
        for item in node:
            yield from _iter_nodes(item, name, skip_keys=skip_keys)


def _first(
    node: Any, name: str, *, skip_keys: frozenset[str] = frozenset()
) -> dict[str, Any] | None:
    return next(_iter_nodes(node, name, skip_keys=skip_keys), None)


def _unescape_string(raw: str) -> str:
    """Strip surrounding quotes and unescape standard SysML string escapes."""
    inner = raw[1:-1] if len(raw) >= 2 and raw[0] == '"' and raw[-1] == '"' else raw
    out: list[str] = []
    i = 0
    while i < len(inner):
        if inner[i] == "\\" and i + 1 < len(inner):
            nxt = inner[i + 1]
            mapping = {"n": "\n", "r": "\r", "t": "\t", '"': '"', "'": "'", "\\": "\\"}
            out.append(mapping.get(nxt, nxt))
            i += 2
        else:
            out.append(inner[i])
            i += 1
    return "".join(out)


def _unescape_ident(raw: str) -> str:
    """Strip single quotes and unescape unrestricted SysML identifiers."""
    if len(raw) >= 2 and raw[0] == "'" and raw[-1] == "'":
        return _unescape_string(f'"{raw[1:-1]}"')
    return raw


def _identification(node: dict[str, Any]) -> tuple[str | None, str | None]:
    """Return (declared_name, declared_short_name) from the declaration scope."""
    ident = _first(node, "Identification", skip_keys=_BODY_KEYS)
    if ident is None:
        return None, None
    declared = ident.get("declaredName")
    if isinstance(declared, str):
        declared = _unescape_ident(declared)
    short = ident.get("declaredShortName")
    if isinstance(short, str):
        short = _unescape_ident(short.strip("<>").strip())
    return declared, short


def _typing_names(node: dict[str, Any]) -> list[str] | None:
    """Return the qualified-name segments of the first feature typing, if any."""
    typing = _first(node, "FeatureTyping", skip_keys=_BODY_KEYS)
    if typing is None:
        return None
    qualified = _first(typing, "QualifiedName")
    names = qualified.get("names") if qualified else None
    return [_unescape_ident(n) for n in names] if names else None


def _multiplicity_text(node: dict[str, Any]) -> str | None:
    """Reconstruct multiplicity text like ``[2]`` or ``[1..*]``."""
    part = _first(node, "MultiplicityPart", skip_keys=_BODY_KEYS)
    if part is None:
        return None
    bounds: list[str] = []
    for member in _iter_nodes(part, "MultiplicityExpressionMember"):
        for literal_kind in ("LiteralInteger", "LiteralReal", "LiteralInfinity"):
            literal = _first(member, literal_kind)
            if literal is not None:
                bounds.append(str(literal.get("value")))
                break
    if not bounds:
        return None
    return f"[{bounds[0]}]" if len(bounds) == 1 else f"[{bounds[0]}..{bounds[1]}]"


_QUANTITY_LITERAL_RE = re.compile(
    r"^([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*\[\s*([^\]]+?)\s*\]$"
)


def _parse_number(raw: str) -> int | float:
    if any(ch in raw for ch in (".", "e", "E")):
        return float(raw)
    return int(raw)


def _attribute_value(node: dict[str, Any]) -> AttributeValue | None:
    """Extract ``= 52.0 [dBW]`` style values from the usage completion."""
    value_part = _first(node, "ValuePart", skip_keys=frozenset({"body"}))
    if value_part is None:
        return None
    unary = literal_operand(_first(value_part, "OwnedExpression"))
    unary_op = unary.get("operator") if unary is not None else None
    primary = _first(unary, "PrimaryExpression") if unary is not None else None
    literal: bool | int | float | str | None = None
    unit: str | None = None
    if primary is not None:
        base = primary.get("base")
        for kind, convert in (
            ("LiteralReal", float),
            ("LiteralInteger", int),
            ("LiteralString", lambda s: _unescape_string(str(s))),
            ("LiteralBoolean", lambda s: str(s).lower() == "true"),
        ):
            found = _first(base, kind)
            if found is not None:
                literal = convert(found.get("value"))  # type: ignore[arg-type]
                break
        if literal is None:
            # sysmlpy parses bare `true`/`false` and signed/scientific quantities
            # (e.g. `-16.0 [dB]`, `1.5e-3 [Hz]`) as FeatureReferenceExpression.
            ref_expr = _first(base, "FeatureReferenceExpression")
            qualified_ref = _first(ref_expr, "QualifiedName") if ref_expr is not None else None
            ref_names = qualified_ref.get("names") if qualified_ref else None
            if ref_names == ["true"]:
                literal = True
            elif ref_names == ["false"]:
                literal = False
            elif isinstance(ref_names, list) and len(ref_names) == 1:
                match = _QUANTITY_LITERAL_RE.match(str(ref_names[0]).strip())
                if match:
                    literal = _parse_number(match.group(1))
                    unit = match.group(2).strip()
        if unary_op == "-" and isinstance(literal, int | float) and not isinstance(literal, bool):
            literal = -literal
        elif unary_op == "not" and isinstance(literal, bool):
            literal = not literal
        if unit is None and primary.get("operator") == ["["]:
            qualified = _first(primary.get("operand"), "QualifiedName")
            if qualified and qualified.get("names"):
                unit = "::".join(qualified["names"])
    if literal is None:
        # An AttributeValue holds a literal. Storing part of an expression, or
        # its text as a string, would give the attribute a value nobody wrote.
        return None
    return AttributeValue(value=literal, unit=unit)


def _doc_texts(node: dict[str, Any]) -> list[str]:
    """Documentation bodies directly inside this element (not nested elements)."""
    texts = []
    for doc in _iter_nodes_stopping(
        node, "Documentation", stop_names=frozenset(_NODE_MAP), is_root=True
    ):
        body = doc.get("body", "")
        texts.append(re.sub(r"^/\*\s?|\s?\*/$", "", body).strip())
    return texts


def _iter_nodes_stopping(
    node: Any, name: str, *, stop_names: frozenset[str], is_root: bool = False
) -> Iterator[dict[str, Any]]:
    """Like _iter_nodes but does not descend into nested element nodes."""
    if isinstance(node, dict):
        node_name = node.get("name")
        if node_name == name:
            yield node
            return
        if not is_root and isinstance(node_name, str) and node_name in stop_names:
            return
        for key, value in node.items():
            if key != "name":
                yield from _iter_nodes_stopping(value, name, stop_names=stop_names)
    elif isinstance(node, list):
        for item in node:
            yield from _iter_nodes_stopping(item, name, stop_names=stop_names)


def _subject_name(node: dict[str, Any]) -> list[str] | None:
    member = _first(node.get("body"), "SubjectMember")
    if member is None:
        return None
    typing = _first(member, "FeatureTyping")
    if typing is not None:
        qualified = _first(typing, "QualifiedName")
        if qualified and qualified.get("names"):
            return [_unescape_ident(n) for n in qualified["names"]]
    ident = _first(member, "Identification")
    if ident and ident.get("declaredName"):
        return [_unescape_ident(str(ident["declaredName"]))]
    return None


def _satisfy_endpoints(node: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Return (source path names, target requirement names) for a satisfy node."""
    target = _first(node.get("ors") or node.get("declaration"), "QualifiedName")
    target_names = list(target["names"]) if target and target.get("names") else []
    source_names: list[str] = []
    for qualified in _iter_nodes(node.get("ssm"), "QualifiedName"):
        for name in qualified.get("names") or []:
            # Feature chains arrive as one dotted string ("t.array").
            source_names.extend(name.split("."))
    return source_names, target_names


def _import_texts(node: dict[str, Any]) -> list[str]:
    """Import statements directly inside this package, as ``Name::*`` texts.

    A NamespaceImport is the ``X::*`` form; a MembershipImport (``X::member``)
    keeps its plain qualified name.
    """
    texts = []
    stop = frozenset(_NODE_MAP)
    for kind, suffix in (("NamespaceImport", "::*"), ("MembershipImport", "")):
        for imp in _iter_nodes_stopping(node, kind, stop_names=stop, is_root=True):
            qualified = _first(imp, "QualifiedName")
            if qualified and qualified.get("names"):
                texts.append("::".join(qualified["names"]) + suffix)
    return texts


#: Grammar node names counted by :func:`grammar_signature`; infrastructure
#: wrappers whose names merely end in Usage are excluded.
_SIGNATURE_EXTRA = frozenset(
    {
        "Package",
        "Documentation",
        "NamespaceImport",
        "MembershipImport",
        # Metadata and annotation nodes carry verification bindings; missing
        # them let fmt silently delete bindings before 0.3.1.
        "MetadataFeature",
        "MetadataDefinition",
        "AnnotatingElement",
        "Dependency",
    }
)
_SIGNATURE_EXCLUDE = frozenset({"Usage", "SubjectUsage"})


def grammar_signature(text: str) -> dict[str, int]:
    """Count element-level grammar nodes in the raw parse of ``text``.

    ``fmt`` compares signatures of input and output: a construct the model
    layer cannot represent (a state machine, say) still appears here, so
    dropping it shows up as a count mismatch even though ``diff_models``
    cannot see it. Operators, literals, and feature references are counted
    too, so a dropped or altered expression is also a mismatch.
    """
    sysmlpy = _require_sysmlpy()
    raw = sysmlpy.load_grammar_antlr(text)
    counts: dict[str, int] = {}

    def count(kind: str) -> None:
        counts[kind] = counts.get(kind, 0) + 1

    def count_expression(node: dict[str, Any], node_name: Any) -> None:
        operators = node.get("operator") or []
        for operator in [operators] if isinstance(operators, str) else operators:
            count(f"operator {operator}")
        if isinstance(node_name, str) and node_name.startswith("Literal"):
            count("literal")
        elif node_name == "FeatureReferenceExpression":
            names = (_first(node, "QualifiedName") or {}).get("names") or []
            text = str(names[0]).strip() if len(names) == 1 else ""
            if _QUANTITY_LITERAL_RE.match(text):
                # Signed and scientific quantities arrive as one raw name; count
                # them like `5.0 [kg]`, since the writer may respell the number.
                count("literal")
                count("operator [")
                if text.startswith("-"):
                    count("operator -")
            elif text in ("true", "false"):
                count("literal")
            else:
                count("feature reference")

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            node_name = node.get("name")
            count_expression(node, node_name)
            unit_operand = node_name == "PrimaryExpression" and node.get("operator") == ["["]
            if (
                isinstance(node_name, str)
                and node_name not in _SIGNATURE_EXCLUDE
                and (node_name.endswith(("Usage", "Definition")) or node_name in _SIGNATURE_EXTRA)
            ):
                count(node_name)
            for key, value in node.items():
                if key != "name" and not (unit_operand and key == "operand"):
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(raw)
    return counts


_METADATA_FEATURE_TEXT = re.compile(
    r"^(?:(?:attribute|ref)\s*)?(?::>>|redefines\s*)?(?:'((?:\\.|[^'])+)'|([A-Za-z_][\w.]*))=(.+?);?$"
)


def _parse_scalar_text(raw: str) -> str | float | int | bool:
    raw = raw.strip()
    if raw.startswith('"') and raw.endswith('"'):
        return _unescape_string(raw)
    if raw in ("true", "false"):
        return raw == "true"
    try:
        return int(raw)
    except ValueError:
        try:
            return float(raw)
        except ValueError:
            return raw


def _connector_endpoints(part_node: dict[str, Any]) -> tuple[list[str], list[str]] | None:
    """Extract (source_segments, target_segments) from a ConnectorPart node."""
    members = list(_iter_nodes(part_node, "ConnectorEndMember"))
    if len(members) >= 2:
        ends: list[list[str]] = []
        for member in members[:2]:
            segs: list[str] = []
            for qualified in _iter_nodes(member, "QualifiedName"):
                for name in qualified.get("names") or []:
                    segs.extend(seg_split(_unescape_ident(str(name))))
            ends.append(segs)
        if ends[0] and ends[1]:
            return ends[0], ends[1]
    names = [
        qualified["names"]
        for qualified in _iter_nodes(part_node, "QualifiedName")
        if qualified.get("names")
    ]
    if len(names) >= 2:
        source = [seg for name in names[0] for seg in seg_split(_unescape_ident(str(name)))]
        target = [seg for name in names[1] for seg in seg_split(_unescape_ident(str(name)))]
        return source, target
    return None


def _metadata_values(features: list[Any]) -> dict[str, str | float | int | bool]:
    """Parse sysmlpy bodyFeatures (structured dicts on 0.106+ or raw strings)."""
    values: dict[str, str | float | int | bool] = {}
    for item in features:
        if isinstance(item, dict):
            raw_name = item.get("name")
            if not isinstance(raw_name, str) or not raw_name:
                continue
            key = _unescape_ident(raw_name.strip())
            value_part = item.get("valuePart")
            parsed_val: bool | int | float | str | None = None
            if isinstance(value_part, dict):
                av = _attribute_value({"completion": {"valuepart": value_part}})
                if av is not None and av.value is not None:
                    parsed_val = av.value
            if parsed_val is None and isinstance(item.get("value"), str):
                raw_val = item["value"].strip().lstrip("=").strip()
                parsed_val = _parse_scalar_text(raw_val)
            if parsed_val is not None:
                values[key] = parsed_val
            continue
        if isinstance(item, str):
            match = _METADATA_FEATURE_TEXT.match(item.strip())
            if not match:
                logger.warning("unparsed metadata body feature %r", item)
                continue
            raw_key = match.group(1) or match.group(2)
            key = _unescape_ident(f"'{raw_key}'") if match.group(1) else raw_key
            values[key] = _parse_scalar_text(match.group(3))
    return values


def _metadata_name(node: dict[str, Any]) -> str | None:
    ident = node.get("identification")
    if isinstance(ident, dict) and ident.get("declaredName"):
        return _unescape_ident(str(ident["declaredName"]))
    typing = _first(node.get("ownedFeatureTyping"), "QualifiedName")
    if typing and typing.get("names"):
        return _unescape_ident(str(typing["names"][-1]))
    return None


# ------------------------------------------------------------- the backend
class SysmlpyBackend:
    """Parse SysML v2 text with sysmlpy's ANTLR visitor and map the raw dict."""

    name = "sysmlpy"

    def parse(self, text: str, *, filename: str | None = None) -> Model:
        """Parse one unit of textual notation."""
        sysmlpy = _require_sysmlpy()
        from sysml2kit.backends.protocol import ParseError

        try:
            raw = sysmlpy.load_grammar_antlr(text)
        except sysmlpy.SysMLSyntaxError as exc:
            raise ParseError(str(exc), filename=filename) from exc

        model = Model()
        state = _WalkState()
        state.squashed_source = squash(text)
        self._walk(raw, model, owner=None, state=state)
        _resolve(model, state)
        return model

    def parse_files(self, paths: Sequence[Path]) -> Model:
        """Parse several files into one model (each file's packages become roots)."""
        model = Model()
        state = _WalkState()
        sysmlpy = _require_sysmlpy()
        from sysml2kit.backends.protocol import ParseError

        for path in paths:
            text = path.read_text(encoding="utf-8")
            try:
                raw = sysmlpy.load_grammar_antlr(text)
            except sysmlpy.SysMLSyntaxError as exc:
                raise ParseError(str(exc), filename=str(path)) from exc
            state.squashed_source = squash(text)
            self._walk(raw, model, owner=None, state=state)
        _resolve(model, state)
        return model

    def _walk(self, node: Any, model: Model, owner: Element | None, state: _WalkState) -> None:
        if isinstance(node, list):
            for item in node:
                self._walk(item, model, owner, state)
            return
        if not isinstance(node, dict):
            return
        node_name = node.get("name")

        if node_name == "SatisfyRequirementUsage":
            source, target = _satisfy_endpoints(node)
            if source and target:
                state.satisfies.append((owner, source, target))
            else:
                logger.warning("satisfy statement with unresolvable endpoints kept as-is")
            return
        if node_name == "Dependency":
            self._handle_dependency(node, owner, state)
            return
        if node_name == "AllocationUsage" and node.get("part") is not None:
            endpoints = _connector_endpoints(node["part"])
            if endpoints is not None:
                state.allocates.append((owner, endpoints[0], endpoints[1]))
            else:
                logger.warning("allocate statement with unresolvable endpoints dropped")
            return
        if node_name == "VerifyRequirementUsage":
            target_q = _first(node.get("ors") or node.get("declaration"), "QualifiedName")
            target_names = (
                [_unescape_ident(str(n)) for n in target_q["names"]]
                if target_q and target_q.get("names")
                else []
            )
            if owner is not None and target_names:
                state.case_verifies.append((owner, target_names))
            return
        if node_name == "MetadataFeature":
            name = _metadata_name(node)
            values = _metadata_values(node.get("bodyFeatures") or [])
            annotation = _first(node.get("ownedRelationship_about"), "QualifiedName")
            annotated = (
                [seg for part in annotation["names"] for seg in seg_split(_unescape_ident(part))]
                if annotation and annotation.get("names")
                else None
            )
            metadata_element = MetadataUsage(declared_name=name, values=values)
            model.add(metadata_element, owner=owner)
            # A named-and-typed usage (``metadata x : verificationBinding``)
            # keeps its typing as a definition ref; when the name itself came
            # from the typing slot there is nothing separate to resolve.
            ident = node.get("identification")
            if isinstance(ident, dict) and ident.get("declaredName"):
                typing = _first(node.get("ownedFeatureTyping"), "QualifiedName")
                if typing and typing.get("names"):
                    state.typings.append(
                        (metadata_element, [_unescape_ident(n) for n in typing["names"]])
                    )
            if annotated:
                state.annotations.append((metadata_element, annotated))
            return

        cls = _NODE_MAP.get(node_name) if isinstance(node_name, str) else None
        if cls is None:
            for key, value in node.items():
                if key != "name":
                    self._walk(value, model, owner, state)
            return

        element = self._build_element(cls, node, model, owner, state)
        body = node.get("body") or (_first(node, "UsageBody", skip_keys=frozenset()) or {})
        self._walk(body, model, element, state)

    def _handle_dependency(
        self, node: dict[str, Any], owner: Element | None, state: _WalkState
    ) -> None:
        ident = node.get("identification") or {}
        name = (
            _unescape_ident(ident["declaredName"])
            if isinstance(ident, dict) and ident.get("declaredName")
            else None
        )
        kind: type[VerifyRelationship | DeriveRelationship] | None = None
        if isinstance(name, str):
            if name.startswith("verify_"):
                kind = VerifyRelationship
            elif name.startswith("derive_"):
                kind = DeriveRelationship
        clients = [
            [_unescape_ident(n) for n in q["names"]]
            for q in (node.get("clients") or node.get("client") or [])
            if q.get("names")
        ]
        suppliers = [
            [_unescape_ident(n) for n in q["names"]]
            for q in (node.get("suppliers") or node.get("supplier") or [])
            if q.get("names")
        ]
        if kind is None or not clients or not suppliers:
            logger.warning("dependency %r kept opaque (no verify_/derive_ name prefix)", name)
            state.opaque_dependencies.append((owner, name, clients, suppliers))
            return
        source = [seg for part in clients[0] for seg in seg_split(part)]
        target = [seg for part in suppliers[0] for seg in seg_split(part)]
        state.dependencies.append((owner, kind, source, target))

    def _build_element(
        self,
        cls: type[Element],
        node: dict[str, Any],
        model: Model,
        owner: Element | None,
        state: _WalkState,
    ) -> Element:
        declared, short = _identification(node)
        kwargs: dict[str, Any] = {"declared_name": declared, "declared_short_name": short}

        docs = _doc_texts(node)
        if cls is RequirementUsage:
            if len(docs) >= 2:
                kwargs["doc"], kwargs["text"] = docs[0], docs[1]
            elif docs:
                kwargs["text"] = docs[0]
        elif cls in (AnalysisCaseUsage, VerificationCaseUsage):
            if len(docs) >= 2:
                kwargs["doc"], kwargs["objective"] = docs[0], docs[1]
            elif docs:
                kwargs["objective"] = docs[0]
        elif docs:
            kwargs["doc"] = docs[0]

        if cls is Package:
            kwargs["imports"] = _import_texts(node)
        if cls is PartUsage:
            kwargs["multiplicity"] = _multiplicity_text(node)
        if cls is AttributeUsage:
            kwargs["value"] = _attribute_value(node)
            if kwargs["value"] is None and _first(node, "ValuePart", skip_keys=frozenset({"body"})):
                logger.warning("attribute %r: non-literal value expression dropped", declared)
        if cls is ConstraintUsage:
            expr_node = _first(node.get("body"), "OwnedExpression")
            if expr_node is not None:
                kwargs["expression"] = _constraint_expression(expr_node, declared, state)

        element = cls(**{k: v for k, v in kwargs.items() if v is not None})
        model.add(element, owner=owner)

        typing = _typing_names(node)
        if typing and cls is not Package:
            state.typings.append((element, typing))
        if cls in (RequirementUsage, AnalysisCaseUsage, VerificationCaseUsage):
            subject = _subject_name(node)
            if subject:
                state.subjects.append((element, subject))
        if cls is ConnectionUsage and isinstance(node.get("part"), dict):
            endpoints = _connector_endpoints(node["part"])
            if endpoints is not None:
                assert isinstance(element, ConnectionUsage)
                state.connections.append((element, owner, endpoints[0], endpoints[1]))
        return element


def _constraint_expression(node: Any, name: str | None, state: _WalkState) -> str | None:
    """Return a constraint body's text, or None when it cannot be kept exactly."""
    try:
        text = render(node)
    except UnsupportedExpressionError as exc:
        logger.warning("constraint %r: expression dropped, unsupported %s", name, exc)
        return None
    if not appears_in(text, state.squashed_source):
        logger.warning("constraint %r: expression dropped, could not be kept exactly", name)
        return None
    return text


def seg_split(name: str) -> list[str]:
    """Split a possibly dotted feature-chain segment into name parts."""
    return name.split(".")


class _WalkState:
    def __init__(self) -> None:
        #: The current file without whitespace, to check rendered expressions.
        self.squashed_source = ""
        self.typings: list[tuple[Element, list[str]]] = []
        self.subjects: list[tuple[Element, list[str]]] = []
        self.satisfies: list[tuple[Element | None, list[str], list[str]]] = []
        self.dependencies: list[
            tuple[
                Element | None,
                type[VerifyRelationship | DeriveRelationship],
                list[str],
                list[str],
            ]
        ] = []
        self.allocates: list[tuple[Element | None, list[str], list[str]]] = []
        self.connections: list[tuple[ConnectionUsage, Element | None, list[str], list[str]]] = []
        self.case_verifies: list[tuple[Element, list[str]]] = []
        self.annotations: list[tuple[MetadataUsage, list[str]]] = []
        self.opaque_dependencies: list[
            tuple[Element | None, str | None, list[list[str]], list[list[str]]]
        ] = []


def _resolve(model: Model, state: _WalkState) -> None:
    table = {model.qualified_name(eid): eid for eid in model.elements}

    def root_prefix(element: Element | None) -> str | None:
        if element is None:
            return None
        return model.qualified_name(element).split("::", 1)[0]

    def lookup(names: list[str], scope: str | None = None) -> Element | None:
        path = "::".join(names)
        if path in table:
            return model.elements[table[path]]
        suffix_matches = [eid for qname, eid in table.items() if qname.endswith("::" + path)]
        if scope is not None and len(suffix_matches) > 1:
            # Prefer matches under the same root package as the statement:
            # cross-package short names are otherwise ambiguous.
            scoped = [
                eid
                for eid in suffix_matches
                if model.qualified_name(eid).split("::", 1)[0] == scope
            ]
            if len(scoped) == 1:
                return model.elements[scoped[0]]
        if len(suffix_matches) == 1:
            return model.elements[suffix_matches[0]]
        if len(names) == 1:
            name_matches = [el for el in model.elements.values() if el.declared_name == names[0]]
            if len(name_matches) == 1:
                return name_matches[0]
            if scope is not None:
                scoped_named = [
                    el for el in name_matches if model.qualified_name(el).split("::", 1)[0] == scope
                ]
                if len(scoped_named) == 1:
                    return scoped_named[0]
        return None

    for element, names in state.typings:
        target = lookup(names, root_prefix(element))
        if target is not None and hasattr(element, "definition"):
            element.definition = Ref.to(target)
    for element, names in state.subjects:
        target = lookup(names, root_prefix(element))
        if target is not None and hasattr(element, "subject"):
            element.subject = Ref.to(target)
    for owner, source_names, target_names in state.satisfies:
        scope = root_prefix(owner)
        source = lookup(source_names, scope)
        target = lookup(target_names, scope)
        if source is None or target is None:
            logger.warning("unresolved satisfy endpoints: %s -> %s", source_names, target_names)
            continue
        model.add(SatisfyRelationship(source=Ref.to(source), target=Ref.to(target)), owner=owner)
    for owner, kind, source_names, target_names in state.dependencies:
        scope = root_prefix(owner)
        source = lookup(source_names, scope)
        target = lookup(target_names, scope)
        if source is None or target is None:
            logger.warning(
                "unresolved %s endpoints: %s -> %s", kind.__name__, source_names, target_names
            )
            continue
        model.add(kind(source=Ref.to(source), target=Ref.to(target)), owner=owner)
    for owner, source_names, target_names in state.allocates:
        scope = root_prefix(owner)
        source = lookup(source_names, scope)
        target = lookup(target_names, scope)
        if source is None or target is None:
            logger.warning("unresolved allocate endpoints: %s -> %s", source_names, target_names)
            continue
        model.add(AllocateRelationship(source=Ref.to(source), target=Ref.to(target)), owner=owner)
    for conn, owner, source_names, target_names in state.connections:
        scope = root_prefix(owner)
        source = lookup(source_names, scope)
        target = lookup(target_names, scope)
        if source is not None:
            conn.source = Ref.to(source)
        if target is not None:
            conn.target = Ref.to(target)
    for case_el, target_names in state.case_verifies:
        scope = root_prefix(case_el)
        target = lookup(target_names, scope)
        if target is None:
            logger.warning("unresolved verification objective target: %s", target_names)
            continue
        model.add(
            VerifyRelationship(source=Ref.to(case_el), target=Ref.to(target)),
            owner=model.owner_of(case_el),
        )
    for metadata_usage, annotated_names in state.annotations:
        annotation_target = lookup(annotated_names, root_prefix(metadata_usage))
        if annotation_target is not None:
            metadata_usage.annotated = Ref.to(annotation_target)
        else:
            logger.warning("unresolved metadata annotation target: %s", annotated_names)
    for owner, dep_name, clients, suppliers in state.opaque_dependencies:
        scope = root_prefix(owner)
        client_refs = [
            {"@id": str(el.element_id)}
            for q in clients
            if (el := lookup([seg for p in q for seg in seg_split(p)], scope)) is not None
        ]
        supplier_refs = [
            {"@id": str(el.element_id)}
            for q in suppliers
            if (el := lookup([seg for p in q for seg in seg_split(p)], scope)) is not None
        ]
        opaque = OpaqueElement(declared_name=dep_name, type_name="Dependency")
        raw_dep: dict[str, Any] = {
            "@id": str(opaque.element_id),
            "@type": "Dependency",
            "client": client_refs,
            "supplier": supplier_refs,
        }
        if dep_name is not None:
            raw_dep["declaredName"] = dep_name
        if owner is not None:
            raw_dep["owningRelatedElement"] = {"@id": str(owner.element_id)}
        opaque.raw = raw_dep
        model.add(opaque, owner=owner)
