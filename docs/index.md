# sysml2kit

API-first Python tooling for building, querying, validating, verifying, and
automating SysML v2 models — from Python scripts, CI pipelines, and AI agents.

```bash
pip install sysml2kit              # core: model, writer, interchange, query, validate, diff, verify, API client
pip install "sysml2kit[parse]"     # + read .sysml files (sysmlpy backend)
pip install "sysml2kit[mcp]"       # + 12-tool workspace-confined MCP server
pip install "sysml2kit[graph]"     # + NetworkX MultiDiGraph export
pip install "sysml2kit[verify]"    # + YAML verification-binding configs
```

`sysml2kit` is the requirements, architecture, traceability, and verification
layer for engineering automation stacks: author or load a SysML v2 model,
emit standard textual notation and Systems Modeling API JSON, answer
traceability and change-impact queries, validate (including SARIF 2.1.0),
diff, render mermaid diagrams, push/pull against a Systems Modeling API
server, and execute multi-fidelity verification engines with provenance
write-back and JUnit/Markdown/CSV reports.

Reference spec release: OMG `SysML-v2-Release` tag `2026-05`. The element
subset and known deviations are documented in
[concepts](concepts.md) and the repo's `SPEC.md`.

Start with the [quickstart](quickstart.md), then explore
[traceability](traceability.md), [verification](verification.md), and the
[MCP server](mcp.md). For antenna/RF domain content, see
[the RF library](rf-library.md).
