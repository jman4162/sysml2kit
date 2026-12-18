# Verification execution

`sysml2kit.verify` closes the loop the traceability queries only describe:
it runs the analyses or verification cases a model's verify links point at
and checks each requirement against real metrics.

## The binding convention

An analysis case (`AnalysisCaseUsage`) or verification case
(`VerificationCaseUsage`) becomes executable when it carries a
`verificationBinding` metadata (see `SPEC.md` for the normative statement):

```python
from sysml2kit.model import builder

analysis = builder.analysis(model, "pasStudy", owner=pkg, subject=terminal)
builder.verify(model, source=analysis, target=link_margin_req, owner=pkg)
builder.metadata(
    model,
    analysis,
    {
        "engine": "phased-array-systems",
        "configRef": "study.yaml",
        "modelRef.array.frequency_ghz": "Terminal::array::frequency [GHz]",
    },
    name="verificationBinding",
)
```

- `engine` names an entry in the engine registry — never a code path.
  Models are data; the registry decides what runs.
- `configRef` points at a YAML/JSON payload next to the model file (containment-checked).
- `modelRef.<dotted>` pulls live `AttributeUsage` values from the model by
  qualified name (with optional `[unit]` conversion via `pint`), keeping the
  model as the single source of truth.
- `payload.<dotted>` values override entries in the loaded config and model refs
  (`payload.scenario.range_km: 500`).

## Engines and units

An engine is a callable: payload dict in, flat metrics mapping out. Metric
values may be plain numbers (interpreted in the requirement's threshold unit)
or unit-annotated (`{"value": 420000.0, "unit": "m"}` or `(420000.0, "m")`),
which the runner converts to the requirement's unit via `sysml2kit.units` and
flags as `unknown` on dimensional mismatch.

Packages ship engines through the `sysml2kit.engines` entry-point group:

```toml
[project.entry-points."sysml2kit.engines"]
phased-array-systems = "phased_array_systems.interop.sysml:run_study"
```

Installing such a package makes its engine available by name. The CLI also
accepts operator-supplied engines (`--engine name=module:function`), and
library callers register directly on an `EngineRegistry`.

## Running

```bash
sysml2kit verify model.json --report run.json
sysml2kit verify model.json --report junit.xml --format junit
sysml2kit verify model.json --report summary.md --format markdown --timeout-s 30
sysml2kit verify model.json --write-back -o annotated.json
```

```python
from sysml2kit.verify import apply_results, run_verification, to_junit_xml, to_markdown

run = run_verification(model, model_path=path, timeout_s=30.0)
print(run.passed)
for req_id, verdict in run.authoritative_verdicts.items():
    print(req_id, verdict.status, verdict.margin)
print(to_markdown(run))
apply_results(model, run)  # record results into the model, idempotent
```

Each requirement verdict carries the metric key, operator, threshold,
actual value, and margin. `passed` is true when no executed rung errored and
every authoritative `must`-severity verdict passes. Each analysis is judged by
its highest executed rung. When several analyses verify one requirement, the
worst of their verdicts is authoritative, so a failing cross-check fails the
requirement even if another analysis passes. Metrics that are absent, non-numeric, or unit-incompatible yield
`unknown`, which does not pass. Engine exceptions and per-rung timeouts are
captured per rung, never raised. A timed-out engine is abandoned, not killed:
its thread keeps running until the process exits. Pass `cache={}` to reuse results across runs
keyed by engine name, version, and payload hash.

Write-back records each checked metric as an attribute on its analysis with a
provenance `source`
(`sysml2kit.verify <analysis> <engine>==<version> [fidelity=<rung>] [<timestamp>]`)
and a `verificationVerdict` metadata on each requirement, replacing prior
results so reruns do not accumulate.

## Fidelity ladders and allocation

An analysis may carry several sibling bindings at different fidelities. To
give sibling bindings distinct names (required by rule `S2K003` and
`assign_stable_ids()`), declare a `metadata def verificationBinding` and type
each sibling usage by it, labeling rungs with `fidelity` and `costSeconds`:

```python
binding_def = builder.metadata_def(model, "verificationBinding", owner=pkg)
builder.metadata(
    model,
    analysis,
    {
        "engine": "phased-array-systems",
        "configRef": "study.yaml",
        "fidelity": "analytic",
        "costSeconds": 0.001,
    },
    name="analyticBinding",
    definition=binding_def,
)
builder.metadata(
    model,
    analysis,
    {
        "engine": "phased-array-systems-pattern",
        "configRef": "study.yaml",
        "fidelity": "pattern",
        "costSeconds": 1.0,
    },
    name="patternBinding",
    definition=binding_def,
)
```

The runner's `policy` decides which rungs execute:

- `all` (default) runs every rung and reports a verdict per rung, with the
  cross-rung `spread` as an error bar.
- `cheapest` runs only the lowest-cost rung per analysis.
- `escalate` runs the cheapest rungs, then spends the remaining `budget_s`
  iteratively escalating failing `must` requirements first, followed by the
  thinnest-margin passing requirements (handling zero thresholds cleanly),
  re-ranking after each rung across multi-rung ladders. Escalated verdicts
  carry `escalated_from`.

Every run records `seconds_by_fidelity`, and both `passed` and `apply_results`
use deterministic ladder rank (`rung_index`, `costSeconds`), never wall-clock
timing jitter.

```bash
sysml2kit verify model.sysml lib.sysml --policy escalate --budget-s 5 --report run.json
```

Validation rules `S2K010` and `S2K012` catch duplicate fidelity labels, mixed
labeling, missing engines, invalid target kinds, and invalid `costSeconds`.

Over MCP, `requirements_verify` runs the same flow with `policy`, `budget_s`,
`timeout_s`, multi-file `extra_paths`, and `json`/`junit`/`markdown`/`csv`
report formats.

## End to end with the RF library

With `phased-array-systems` and `sysml2kit-rf-library` installed:

```bash
MODEL=$(python -c 'import sysml2kit_rf_library as m; print(m.models_dir())')/interchange/satcom_terminal_pas.json
sysml2kit verify "$MODEL" --report run.json
```

runs a phased-array study and checks link margin, EIRP, sidelobes, prime
power, and cost against the model's thresholds.
