# Quickstart

Build a model, run traceability queries, validate, and emit both output formats.

```python
import sysml2kit
from sysml2kit import Model, builder
from sysml2kit.query import impact_analysis, trace_matrix, unverified_requirements
from sysml2kit.text import write_model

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

print(unverified_requirements(model))  # [REQ-001] - nothing verifies it yet
print(trace_matrix(model).render())  # requirement-by-part grid
print(impact_analysis(model, battery))  # elements affected by battery changes
for issue in sysml2kit.validate(model):
    print(issue.rule_id, issue.severity, issue.message)

print(write_model(model))  # SysML v2 textual notation
sysml2kit.save(model, "vehicle.json", stable_ids=True)  # Systems Modeling API JSON
```

The same operations from the command line:

```bash
sysml2kit show vehicle.json --traceability
sysml2kit validate vehicle.json --format sarif
sysml2kit export vehicle.json --to sysml -o vehicle.sysml
```

Reloading `.json` or `.sysml` (multi-file `.sysml` included) uses `sysml2kit.load`
(reading `.sysml` text requires `pip install "sysml2kit[parse]"`):

```python
model = sysml2kit.load("vehicle.sysml")
```
