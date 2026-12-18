# Command line

`sysml2kit` accepts `.json` interchange files everywhere; `.sysml` inputs
need the parse extra (`pip install "sysml2kit[parse]"`).

```bash
# Inspect, validate, diff, format, export
sysml2kit show model.json                           # element tree + counts
sysml2kit show model.json --traceability            # + requirement-to-part matrix
sysml2kit validate a.json b.sysml                   # exit 1 on error-severity issues
sysml2kit validate model.json --format sarif        # SARIF 2.1.0 for GitHub Code Scanning
sysml2kit validate model.json --format json --ignore S2K008
sysml2kit diff old.json new.json                    # exit 1 when models differ
sysml2kit diff old.json new.json --by-name          # match by qualified name, not id
sysml2kit export model.sysml --to json -o model.json
sysml2kit export model.json --to sysml
sysml2kit export model.json --to json --stable-ids  # UUIDv5 ids for committing
sysml2kit export model.json --to mermaid --diagram trace --include-untraced
sysml2kit fmt model.sysml                           # refuses lossy rewrites & comment drops
sysml2kit fmt model.sysml --check                   # CI mode: exit 1 if it would change

# Multi-fidelity verification execution
sysml2kit verify model.json --report run.json
sysml2kit verify model.sysml lib.sysml --policy escalate --budget-s 10 --timeout-s 5
sysml2kit verify model.json --report junit.xml --format junit
sysml2kit verify model.json --allow-empty
sysml2kit verify model.json --write-back -o annotated.json

# Systems Modeling API server
export SYSML2KIT_API_URL=http://localhost:9000
sysml2kit api projects
sysml2kit api branches demo
sysml2kit api commits demo
sysml2kit api push model.json --project demo --create -m "baseline"
sysml2kit api pull demo --branch main -o pulled.json

# MCP server for AI agents (mcp extra)
sysml2kit mcp serve --workspace /path/to/project
sysml2kit mcp serve --transport http --host 127.0.0.1 --port 8000 --workspace .

sysml2kit version
```

Exit codes: `validate` returns 1 when any error-severity issue is found;
`diff` returns 1 when the models differ; `fmt --check` returns 1 when the
file would change; `verify` returns 1 when any authoritative `must`
requirement fails, an engine errors, or zero bindings are found (unless
`--allow-empty` is passed). Usage errors return exit code 2. All suit CI gates.
