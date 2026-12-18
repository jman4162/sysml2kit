# Concepts

## The pragmatic profile

sysml2kit implements ~22 element kinds (packages, part/port/attribute
definitions and usages, interfaces, connections, requirements, constraints,
analysis and verification cases, metadata, and four traceability
relationships), not the full ~270-metaclass abstract syntax. Anything outside
the profile round-trips through `OpaqueElement`: on JSON import an unrecognized
`@type` keeps its raw record, name, and ownership links (including folded
`OwningMembership` records), remaps `@id` references under
`assign_stable_ids()`, and re-exports unchanged.

The repo's `SPEC.md` lists the profile, the pinned spec release
(`SysML-v2-Release` tag `2026-05`), and every known deviation.

## Identity, ownership, refs

- Every element has a UUID `element_id`, matching the API JSON `@id`.
- Cross-references are `Ref` objects (UUID wrappers) resolved through the
  model, never direct Python references, so any element serializes alone.
- Ownership lives in the `Model` container (`owner`/`owned` maps);
  `Model.add()` and `Model.reparent()` prevent ownership cycles.
- `Model.assign_stable_ids()` rewrites ids as UUIDv5 hashes of qualified
  names in place (so existing element handles remain valid), ensuring generated
  interchange files diff cleanly under version control.

## Values with units and provenance

`AttributeValue` holds a literal plus optional `unit` (text, e.g. `"dBW"`),
`source`, and `confidence`. Units stay text in the model for round-trip
fidelity; `sysml2kit.units` (pint) checks them during validation and converts
them during verification. Referenced RF decibel units (`dBi`, `dBd`, `dBc`,
`dBK`) carry distinct dimensions so incompatible references cannot convert
silently, while `dBd` and `dBi` convert with the 2.1506 dB dipole gain offset.

## Two output formats, one lossless

- **JSON interchange** (`sysml2kit.interchange`) is the lossless format and
  what the Systems Modeling API speaks.
- **Textual notation** (`sysml2kit.text`) is deterministic and parseable;
  verify and derive emit as named dependencies (`dependency verify_1 from A to B;`)
  so all four traceability links and package-level bindings round-trip through
  `.sysml` text. Round-tripping JSON preserves everything, including opaque
  elements and value provenance.

## Spec churn policy

The `@type` vocabulary lives in one module
(`sysml2kit/interchange/typemap.py`). The spec pin moves at most quarterly,
in a minor release, noted in the changelog.
