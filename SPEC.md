# sysml2kit specification notes

## Reference spec release

This package targets the OMG SysML v2 standard as published in the
`Systems-Modeling/SysML-v2-Release` repository, tag **`2026-05`** (still the
newest release tag as of 2026-08-21).

Policy: the pin moves at most quarterly, in a minor release, with the change
noted in the changelog. `src/sysml2kit/interchange/typemap.py` is the single
module coupled to the spec's `@type` vocabulary; spec bumps start there.

## The pragmatic profile

sysml2kit does not implement the full KerML/SysML v2 abstract syntax
(~270 metaclasses). It implements a documented subset — the *pragmatic
profile* — chosen to cover requirements-driven architecture work:

| Category | Elements |
|---|---|
| Base | `Element` (abstract), `Relationship` (abstract), `OpaqueElement` |
| Structure | `Package`, `PartDefinition`, `PartUsage`, `PortDefinition`, `PortUsage`, `InterfaceDefinition`, `ConnectionUsage` |
| Values | `AttributeDefinition`, `AttributeUsage` |
| Requirements | `RequirementDefinition`, `RequirementUsage`, `ConstraintUsage` |
| Analysis & Verification | `AnalysisCaseDefinition`, `AnalysisCaseUsage`, `VerificationCaseDefinition`, `VerificationCaseUsage` |
| Traceability | `SatisfyRelationship`, `VerifyRelationship`, `DeriveRelationship`, `AllocateRelationship` |
| Annotation | `MetadataDefinition`, `MetadataUsage` |

Everything else round-trips through `OpaqueElement`: on JSON import, an
unrecognized `@type` keeps its raw record and ownership links verbatim, and
re-exports unchanged. Reading a model with sysml2kit and writing it back does
not drop elements the profile lacks classes for.

## Known deviations from the abstract syntax

- **Satisfy/verify/derive/allocate are reified relationship elements.** The
  spec models several of these as membership/annotation forms; sysml2kit
  represents each as a first-class `Relationship` with `source`/`target`
  refs. The JSON writer emits the corresponding standard `@type` names.
- **Feature typing is a field, not a relationship element.** A usage carries
  `definition: Ref | None` instead of an owned `FeatureTyping` element.
- **Multiplicity is opaque text** (`"[1..4]"`), not a modeled expression.
- **Constraint expressions are opaque strings**; no expression tree. The text
  parser keeps an expression only when it can reproduce the source exactly,
  and otherwise drops it with a logged warning.
- **Attribute values are literals.** A computed value (`= a + 2.0`) parses as no
  value, with a logged warning; it is never stored as a string or as one of its
  operands.
- **Units are strings on `AttributeValue`** (e.g. `"dBW"`), checked against
  pint on validation, not references into the ISQ/SI model libraries. The
  textual writer emits them in `[...]` value annotations.
- **Documentation is stored directly on `Element.doc`** rather than as an owned
  `Documentation` element; the writer emits `doc /* ... */` bodies.

## Text parse fidelity (sysmlpy backend, 0.106+)

The backend parses via ``sysmlpy.load_grammar_antlr`` and walks the raw
ANTLR dict directly with no runtime monkey-patching.

| Round-trips natively | Still lost |
|---|---|
| names, short names, reserved keywords (quoted) | unnamed `dependency A to B;` statements (preserved as `OpaqueElement` on parse, not re-emitted as executable `verify`/`derive`; the writer emits named `verify_N`/`derive_N` dependencies) |
| docs (package/part/requirement/attribute/connection scope) | metadata inside `analysis`/`part def` bodies (hence the package-level placement convention below) |
| feature typing, incl. cross-package and scoped names | value provenance (`source`/`confidence` have no textual slot) |
| multiplicity | computed attribute values (`= a + 2.0`) |
| attribute values (numbers, booleans, escaped strings) with units | constraint expressions that use function calls |
| constraint expressions built from operators, literals, and names | comments and `//` notes |
| requirement subject (`subject b;` and `subject s : Type;`) and text | |
| `connect a.pa to b.pb;` endpoints | |
| `satisfy`, `verify`, `derive`, `allocate` | |
| `verification` case definitions and usages, incl. `objective { verify req; }` | |
| package-level metadata with scalar values, incl. `:>>` redefinition syntax (`verificationBinding` included) | |

Verify/derive encode as **named dependencies**: ``dependency verify_1 from
ana to R1;`` — the ``verify_``/``derive_`` name prefix is the round-trip
convention. Metadata annotations are placed at package level (the ``about``
reference carries the attachment); ``builder.metadata`` defaults to this.
Endpoint resolution prefers candidates under the same root package, so
multi-package files with repeated short names resolve correctly.

Consequence: **a `.sysml` file is a complete verification artifact** —
`sysml2kit verify` on text produces the same verdicts as on interchange
JSON. Remaining losses are pinned by tests in
`tests/test_backend_fidelity.py`. `sysml2kit fmt` and the MCP editing tools
refuse to overwrite a file when any of them would apply.

## Identity and ownership

- Every element has a UUID `element_id`, mapping to the API JSON `@id`.
- Cross-references are `Ref` objects (UUID wrappers), never direct Python
  object references, so any element serializes independently.
- Ownership is kept in the `Model` container (owner/owned maps), not on
  elements, mirroring the API's `owningRelatedElement` records.
- `Model.assign_stable_ids()` rewrites ids as UUIDv5 hashes of qualified
  names so generated interchange files diff cleanly under version control.

## Verification binding convention

A ``MetadataUsage`` annotating an ``AnalysisCaseUsage`` or
``VerificationCaseUsage`` binds that case to an executable engine when it is
recognizable as a ``verificationBinding`` in either of two forms:

- the usage itself is named ``verificationBinding``
  (``metadata verificationBinding about study {...}``), or
- the usage is a *named* usage typed by a
  ``metadata def verificationBinding``
  (``metadata analyticBinding : verificationBinding about study {...}``).

The typed form is required for a fidelity ladder: sibling usages must
carry distinct names for stable-id hashing, so they share the annotation
kind through the definition instead of the name. Values (flat scalars,
per the metadata model):

| key | type | meaning |
|---|---|---|
| ``engine`` | str, required | registry name, e.g. ``"phased-array-systems"`` |
| ``configRef`` | str, optional | ``.yaml``/``.yml``/``.json`` payload file next to the model file (resolved relative to its directory, containment-checked; no ``..``) |
| ``modelRef.<dotted>`` | str, optional | qualified attribute path in the model (optionally with ``[unit]`` conversion, e.g. ``"Vehicle::battery::capacity [Wh]"``), pulled live into the payload before ``payload.*`` overrides |
| ``payload.<dotted>`` | scalar, optional | override deep-merged over the loaded config and model refs; dotted keys expand to nested dicts |
| ``fidelity`` | str, optional | rung label; sibling bindings on one analysis form a fidelity ladder (labels must be distinct, rule S2K010) |
| ``costSeconds`` | number, optional | non-negative declared wall-clock estimate; orders the ladder, determines authoritative write-back rank, and gates the escalate policy's budget (rule S2K012) |

Engines may return plain numbers (interpreted in the requirement's threshold
unit) or unit-annotated values (``{"value": 420000.0, "unit": "m"}`` or
``(420000.0, "m")``), which the runner converts to the requirement unit via
``sysml2kit.units`` and flags as ``unknown`` on dimensional mismatch.

Engines resolve **by name** against a registry populated from the
``sysml2kit.engines`` entry-point group and explicit caller registration.
Model text never names importable code paths — models are data. The runner
does not interpret payload contents; each engine owns its payload schema
(engines needing a config plus scalar arguments define reserved top-level
keys such as ``config``/``args``).

Results written back by ``sysml2kit.verify.apply_results`` are attributes on
the analysis (``source`` starts with ``sysml2kit.verify``) and a
``verificationVerdict`` metadata on each requirement; both replace prior
same-named results, so reruns do not accumulate.

Bindings round-trip through interchange JSON and, at package level, through
the textual notation (see the fidelity table above).

## Provenance on values

`AttributeValue` carries optional `source` and `confidence` fields, following
the `Assumption` pattern from `spacedc-mdao`: a number in a model should say
where it came from. These fields serialize into the JSON interchange as
metadata and are omitted from the textual notation (which has no standard slot
for them).
