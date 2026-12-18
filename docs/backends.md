# Parser backends

sysml2kit does not implement the SysML v2 grammar. Reading textual notation
goes through a `ParserBackend` (see `sysml2kit.backends.protocol`):

```python
from sysml2kit.backends import available_backends, get_backend, register_backend

backend = get_backend("sysmlpy")
model = backend.parse(text)
model = backend.parse_files([path_a, path_b])
```

External backends register through the `sysml2kit.backends` entry-point group
(or programmatically via `register_backend(name, factory)`):

```toml
[project.entry-points."sysml2kit.backends"]
my-parser = "my_pkg.sysml_backend:MyBackend"
```

## The sysmlpy backend

`pip install "sysml2kit[parse]"` installs
[sysmlpy](https://github.com/mycr0ft/sysmlpy) (MIT, ANTLR4-based). The
backend parses with `sysmlpy.load_grammar_antlr` and walks the raw ANTLR
dict directly with no runtime monkey-patching.

Fidelity: names, short names, reserved-keyword escaping, docs, feature typing
(including cross-package and scoped names), multiplicity, attribute values
(numbers, booleans, escaped strings) with units, requirement subjects
(`subject b;` and `subject s : Type;`), `connect a.pa to b.pb;` endpoints,
`satisfy`, `allocate`, named `verify_N`/`derive_N` dependencies, standard
`verification` cases with `objective { verify req; }`, and package-level
metadata bindings (including `:>>` redefinition syntax) all round-trip
natively. Unnamed `dependency` statements are preserved as `OpaqueElement`.
Remaining losses (metadata nested inside `analysis`/`part def` bodies, value
provenance) are listed in `SPEC.md` and pinned by
`tests/test_backend_fidelity.py`.

The dependency is pinned to the verified minor (`sysmlpy>=0.106.5,<0.107`);
bumps are deliberate after verifying the fidelity suite against upstream
releases.

## Conformance oracle

A workflow (`conformance.yml`, triggered on PRs touching `text/` or
`fixtures/` and weekly on schedule) downloads the EPL-2.0 OMG pilot
implementation at run time via `windtrader-java` (never vendored) and checks
both the repository fixtures and dynamically generated writer output covering
the pragmatic profile. See `tools/conformance/run_oracle.py`.
