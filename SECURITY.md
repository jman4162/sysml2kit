# Security policy

## Supported versions

Only the latest release line receives fixes.

## Reporting

Report vulnerabilities privately via GitHub Security Advisories
(https://github.com/jman4162/sysml2kit/security/advisories/new) or email
jhodge007@gmail.com. Expect an acknowledgment within a week.

## Notes for deployers

- **MCP server workspace confinement**: `sysml2kit mcp serve` confines all
  file reads and writes to the configured workspace root (`--workspace` or
  `SYSML2KIT_WORKSPACE`, defaulting to the process working directory). Paths
  containing `..`, NUL bytes, absolute paths outside the root, and symlinks
  pointing outside the root are rejected. Only pass `--allow-outside-workspace`
  in trusted single-user environments.
- **MCP HTTP transport**: `--transport http` binds to `127.0.0.1:8000` by
  default and provides no built-in authentication. Do not bind `--host 0.0.0.0`
  without placing an authenticated TLS reverse proxy in front of it.
- **Verification engines and configs**: Models name engines by registry key
  only (`sysml2kit.engines` entry points), never importable code paths.
  `configRef` files are containment-checked inside the model file's directory.
  `timeout_s` / `--timeout-s` stops waiting for a slow engine but does not kill
  it; run untrusted solvers in a separate process or container.
- **API client**: `sysml2kit.api.SysMLApiClient` sends the bearer token you
  give it to the base URL you give it, over whatever scheme that URL uses.
  Use HTTPS. Pagination links to any other origin are refused.
- **Parser DoS surface**: Model files are data, not code; the JSON and
  `.sysml` readers do not execute model content. The optional `sysmlpy`
  backend parses untrusted text with an ANTLR-generated parser; treat very
  large inputs as a denial-of-service surface and bound file sizes upstream if
  you accept models from strangers.
