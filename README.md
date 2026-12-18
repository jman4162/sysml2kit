# sysml2kit

[![CI](https://github.com/jman4162/sysml2kit/actions/workflows/ci.yml/badge.svg)](https://github.com/jman4162/sysml2kit/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/sysml2kit)](https://pypi.org/project/sysml2kit/)
[![Python](https://img.shields.io/pypi/pyversions/sysml2kit)](https://pypi.org/project/sysml2kit/)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)
[![Docs](https://img.shields.io/badge/docs-jman4162.github.io-blue)](https://jman4162.github.io/sysml2kit/)

API-first Python tooling for building, querying, validating, and automating
SysML v2 models.

> **Status: alpha.** The 0.5.x line covers the full engineering and agent
> loop: model, deterministic writer, JSON interchange, traceability and impact
> queries, S2K validation (with SARIF), diff, mermaid views, pluggable parse
> backends, a workspace-confined 12-tool MCP server (including model authoring
> and querying), a paginated Systems Modeling API client, and unit-aware,
> model-bound multi-fidelity verification execution with CI reporters. The API
> may still shift before 1.0; pin a minor range if you depend on it. Changes:
> [CHANGELOG.md](CHANGELOG.md).

`sysml2kit` is the requirements/architecture/traceability layer for
engineering automation stacks: build a system model in Python, emit standard
SysML v2 textual notation and Systems Modeling API JSON, run traceability
queries (which requirements are unsatisfied? unverified? allocated where?),
validate, diff, and **execute verification**: analyses bound to registered
engines run for real, and their metrics check the model's requirements. It
targets the OMG SysML v2 standard, not any vendor tool. Docs:
https://jman4162.github.io/sysml2kit/

## What it does

- **Object model**: a documented subset of SysML v2 (packages, parts, ports,
  interfaces, connections, attributes with units, requirements, constraints,
  satisfy/verify/derive/allocate, analysis and verification cases, metadata) as
  pydantic models, with an opaque passthrough for elements outside the subset
  so richer models survive a round trip.
- **Textual notation writer & pluggable parsers**: deterministic `.sysml`
  output with reserved-keyword quoting. `fmt` refuses a rewrite that would drop
  comments, expressions, or constructs outside the subset.
  Parsing delegates to pluggable backends (`sysml2kit.backends` entry points;
  `pip install sysml2kit[parse]` installs [sysmlpy](https://github.com/mycr0ft/sysmlpy)).
- **JSON interchange**: read/write the Systems Modeling API serialization with
  cycle/duplicate guards and `OpaqueElement` ownership/stable-id preservation.
- **Traceability & impact queries**: unsatisfied/unverified requirements,
  allocation tables, requirement-to-part trace matrices, coverage summaries,
  and transitive change-impact analysis.
- **Validation and diff**: rules `S2K001`–`S2K012` with rule filtering, SARIF
  2.1.0 output for GitHub Code Scanning, and element-level diffs.
- **Verification execution**: `verificationBinding` metadata binds an
  analysis or verification case to an engine from the `sysml2kit.engines`
  entry-point group; `modelRef.<dotted>` pulls live model attribute values
  (with `pint` unit conversion) directly into engine payloads; `sysml2kit verify`
  runs bound analyses with unit-aware checking, per-rung timeouts, payload
  caching, and JUnit XML / Markdown / CSV reports, and writes authoritative
  results back into the model with provenance. Sibling bindings labeled with
  `fidelity`/`costSeconds` form a fidelity ladder: `--policy all` reports the
  cross-rung spread as an error bar, `--policy escalate --budget-s N` spends a
  compute budget escalating failing and thin-margin `must` requirements up the
  ladder iteratively, and write-back/pass verdicts follow deterministic ladder
  rank rather than wall-clock timing.
- **Mermaid views & NetworkX export**: ownership-tree and requirement-trace
  diagrams (with `--include-untraced`) plus `MultiDiGraph` export.
- **MCP server**: twelve workspace-confined tools for AI agents (`sysml2kit mcp
  serve`), covering authoring (`model_create`, `model_edit`), querying and
  change-impact analysis (`model_query`), inspection, validation, diffing,
  export, diagrams, traceability, requirement extraction, multi-fidelity
  verification, and entry-point library loading (`sysml2kit.libraries`).
- **API client**: a hand-written HTTP client for the OMG Systems Modeling API
  with RFC-5988 `Link` pagination, transient retries, branch/query endpoints,
  and a docker compose harness running the pilot implementation.

## Install

```bash
pip install sysml2kit            # core: build, write, query, validate, diff
pip install "sysml2kit[parse]"   # + read .sysml files (sysmlpy backend)
pip install "sysml2kit[graph]"   # + NetworkX export
pip install "sysml2kit[mcp]"     # + MCP server for agents
pip install "sysml2kit[verify]"  # + YAML verification-binding configs
```

## Quick start

```python
from sysml2kit import Model, builder

model = Model()
pkg = builder.pkg(model, "Vehicle")
battery = builder.part(model, "battery", owner=pkg)
range_req = builder.req(
    model,
    "REQ-001",
    "Range",
    owner=pkg,
    text="The vehicle shall travel at least 400 km on one charge.",
)
builder.satisfy(model, source=battery, target=range_req)

from sysml2kit.text import write_model

print(write_model(model))  # standard SysML v2 textual notation

from sysml2kit.query import unverified_requirements

print(unverified_requirements(model))  # [REQ-001] — no verify link yet
```

## Architecture

```
sysml2kit
├── model         # element classes, Model container, builder API
├── text          # SysML v2 textual notation writer
├── interchange   # Systems Modeling API JSON reader/writer
├── query         # traceability queries
├── validation    # rule-based checks (S2K001...)
├── diff          # element-level model diff
├── views         # mermaid diagrams (trace, tree)
├── verify        # verification bindings, engine registry, runner
├── api           # Systems Modeling API HTTP client
├── backends      # parser backends (sysmlpy behind the [parse] extra)
├── interop       # tool-agnostic requirement extraction
├── mcp           # MCP server (behind the [mcp] extra)
├── graph, units, workspace   # NetworkX export, pint helpers, path safety
└── cli           # `sysml2kit` command line
```

The spec pin, element subset, and known deviations are documented in
[SPEC.md](SPEC.md). Reference spec release: OMG `SysML-v2-Release` tag
`2026-05`.

Domain content lives outside the kit. For antenna/RF systems engineering, see
[sysml2kit-rf-library](https://github.com/jman4162/sysml2kit-rf-library), a
SysML v2 model library consumed through this package. Downstream bridges are
merged in [phased-array-systems](https://github.com/jman4162/phased-array-systems)
(`interop.sysml`: requirement sets and the `phased-array-systems` verification
engine) and [aedl](https://github.com/jman4162/aedl-electromagnetic-design-agent)
(`aedl.interop`: bound-form requirements).

## For agents

An MCP server ships behind the `mcp` extra with twelve workspace-confined tools:
`model_create`, `model_edit`, `model_query`, `model_show`, `model_validate`,
`model_diff`, `model_export`, `model_diagram`, `requirements_trace`,
`requirements_extract`, `requirements_verify`, and `library_load`. All paths are
confined to `--workspace` / `SYSML2KIT_WORKSPACE` (default: current directory).
Artifacts are returned as file paths, not raw payloads.

```bash
pip install "sysml2kit[mcp,parse]"
sysml2kit mcp serve --workspace /path/to/project   # stdio; --transport http also supported
```

```json
{"mcpServers": {"sysml2kit": {"command": "sysml2kit", "args": ["mcp", "serve", "--workspace", "/path/to/project"]}}}
```

The CLI covers the same operations for shell use:
`sysml2kit show | validate | diff | export | fmt | verify | api | mcp serve`
(`export --to mermaid` renders diagrams).

## Development

```bash
uv sync --all-extras --group dev
uv run pytest                     # core suite (no extras needed)
uv run pytest -m parse            # round-trip tests against sysmlpy
uv run ruff check . && uv run ruff format --check .
uv run mypy
scripts/slopcheck.sh              # prose lint, advisory
uv run mkdocs serve               # docs preview
```

## Citation

```bibtex
@software{hodge2026sysml2kit,
  author  = {Hodge, John},
  title   = {sysml2kit: API-first Python tooling for SysML v2 models},
  year    = {2026},
  url     = {https://github.com/jman4162/sysml2kit},
  license = {Apache-2.0}
}
```

## License

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE). This project contains
no code or model text from the EPL-2.0 OMG pilot implementation; conformance
checks run it out of process only.
