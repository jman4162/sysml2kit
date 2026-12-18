# MCP server

`pip install "sysml2kit[mcp]"` and run:

```bash
sysml2kit mcp serve --workspace /path/to/project
sysml2kit mcp serve --transport http --host 127.0.0.1 --port 8000 --workspace /path/to/project
```

Client config:

```json
{
  "mcpServers": {
    "sysml2kit": {
      "command": "sysml2kit",
      "args": ["mcp", "serve", "--workspace", "/path/to/project"]
    }
  }
}
```

## Workspace confinement

Every input and output path is resolved and confined inside the workspace root
(`--workspace` or `SYSML2KIT_WORKSPACE`, defaulting to the current working
directory). Paths with `..`, NUL bytes, absolute paths outside the workspace,
and symlinks escaping the workspace are rejected. Pass
`--allow-outside-workspace` only in trusted single-user setups.

Blocking file, parser, and verification work runs off the asyncio event loop
via `asyncio.to_thread`.

## Tools

Every tool accepts flat scalar parameters, returns a JSON dict with a `status`
key, and reports failures as `{"error": ..., "status": "failed"}` instead of
raising. Artifacts are written to workspace paths and returned by path.

| Tool | What it does |
|---|---|
| `model_create(out, package_name, doc, imports, stable_ids)` | Bootstrap a new `.json` or `.sysml` model with a root package |
| `model_edit(path, operations_json, out, stable_ids, allow_lossy)` | Apply a batch of structured authoring ops (`add_part`, `add_req`, `add_attr`, `set_attr`, `add_satisfy`, `add_verify`, `reparent`, `remove`, ...) and run validation |
| `model_query(path, name, kind, qualified_name, impact_of)` | Filter elements, inspect attributes/metadata, or run transitive change-impact analysis |
| `model_show(path, traceability)` | Element tree, kind counts, optional trace matrix |
| `model_validate(path)` | S2K001–S2K012 rule issues with severity counts |
| `model_diff(path_a, path_b, by_name)` | Element-level differences (capped list) |
| `model_export(path, out, to, stable_ids, allow_lossy)` | Convert to interchange JSON or `.sysml` |
| `model_diagram(path, out, kind, include_untraced)` | Write a mermaid `.mmd` (trace or tree view) |
| `requirements_trace(path)` | Matrix, coverage percentages, unsatisfied and unverified lists |
| `requirements_extract(path)` | `RequirementSpec` list (the adapter payload) |
| `requirements_verify(path, report_out, write_back_out, policy, budget_s, extra_paths, report_format, timeout_s)` | Execute bound multi-fidelity analyses and write JSON/JUnit/Markdown/CSV reports |
| `library_load(name, out)` | Load a packaged model from the `sysml2kit.libraries` entry-point group |

Tools refuse to overwrite a `.sysml` file they were given as input when the
rewrite would delete content the model cannot represent, such as comments or
state machines. The error lists what would be lost. Write to a different `out`
path to keep the original, or pass `allow_lossy=true` to `model_edit` or
`model_export`.

A typical agent loop: `model_create` to start a package, `model_edit` to add
parts, requirements, attributes, and bindings without hand-formatting syntax,
`model_query` with `impact_of` before modifying components, `requirements_trace`
to spot gaps, `requirements_verify` to run bound solvers, and `model_diagram`
to render the architecture.
