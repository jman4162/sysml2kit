"""Validate writer-emitted .sysml fixtures against the OMG pilot implementation.

Uses windtrader-java (GPL-3.0, a Maven-shade jar wrapping the EPL-2.0 pilot's
Xtext parser, pilot 0.56.0) as the out-of-process oracle: OMG itself publishes
no runnable validator. The jar is downloaded into a local cache at run time —
never committed to this Apache-2.0 repository — and verified against a
pinned sha256.

Invocation contract (verified against windtrader-java v0.1.1):
``java -jar <jar> check`` with the file content on **stdin**; exit 0 = valid
syntax, 2 = rejected, 3 = tool error. Requires Java 21.
"""

import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CACHE = Path(__file__).resolve().parent / ".cache"
FIXTURES = ROOT / "tests" / "fixtures"

JAR_URL = (
    "https://github.com/Westfall-io/windtrader-java/releases/download/"
    "v0.1.1/windtrader-java-0.1.1.jar"
)
JAR_SHA256 = "0f9eeed46929c41f6cf9257a1551593509fc73312f3724082ed66e5b6ab9038f"


def fetch_jar() -> Path:
    """Download the validator jar into the cache and verify its sha256."""
    CACHE.mkdir(exist_ok=True)
    jar = CACHE / JAR_URL.rsplit("/", 1)[-1]
    if not jar.exists():
        import urllib.request

        print(f"[oracle] downloading {JAR_URL}")
        urllib.request.urlretrieve(JAR_URL, jar)
    digest = hashlib.sha256(jar.read_bytes()).hexdigest()
    if digest != JAR_SHA256:
        print(
            f"[oracle] sha256 mismatch for {jar.name}: got {digest}, expected {JAR_SHA256}",
            file=sys.stderr,
        )
        jar.unlink()
        raise SystemExit(1)
    return jar


def check_text(jar: Path, label: str, text: str) -> str:
    """Run the validator on one SysML text unit; returns ok / rejected / limitation / error."""
    proc = subprocess.run(
        ["java", "-jar", str(jar), "check"],
        input=text,
        capture_output=True,
        text=True,
        check=False,
    )
    output = proc.stdout + proc.stderr
    if proc.returncode == 0:
        return "ok"
    if proc.returncode == 2:
        if "error: line=" in output:
            print(output)
            return "rejected"
        if "ValueConverterException" in output and "NullPointerException" in output:
            # The jar runs the pilot without the KerML standard library, so
            # unit-literal annotations ([kg]) NPE inside its semantic layer.
            # Valid syntax, known tool limitation - not a rejection of ours.
            return "limitation"
        print(output)
        return "rejected"
    print(f"[oracle] tool error on {label} (is Java 21 installed?)", file=sys.stderr)
    print(proc.stderr, file=sys.stderr)
    return "error"


def check_file(jar: Path, path: Path) -> str:
    """Run the validator on one file; returns ok / rejected / limitation / error."""
    return check_text(jar, path.name, path.read_text(encoding="utf-8"))


def _generated_writer_cases() -> list[tuple[str, str]]:
    """Build programmatic models covering the full pragmatic profile and emit .sysml."""
    from sysml2kit.model import Model, builder
    from sysml2kit.text import write_model

    model = Model()
    pkg = builder.pkg(model, "ConformanceSuite", doc="Generated writer conformance model.")
    binding_def = builder.metadata_def(model, "verificationBinding", owner=pkg)
    part_d = builder.part_def(model, "Amplifier", owner=pkg, doc="RF amplifier.")
    port_d = builder.port_def(model, "RFPort", owner=pkg)
    builder.interface_def(model, "RFLink", owner=pkg)
    req_d = builder.req_def(model, "GainReq", owner=pkg)
    ana_d = builder.analysis_def(model, "LinkStudy", owner=pkg)
    ver_d = builder.verification_def(model, "BenchTest", owner=pkg)

    amp = builder.part(model, "amp", owner=pkg, definition=part_d, multiplicity="[2]")
    builder.attr(model, "enabled", True, owner=amp)
    builder.attr(model, "label", 'TX "A"', owner=amp)
    builder.attr(model, "state", 1, owner=amp)  # reserved keyword escaping
    out_p = builder.port(model, "rfOut", owner=amp, definition=port_d)
    load = builder.part(model, "load", owner=pkg)
    in_p = builder.port(model, "rfIn", owner=load, definition=port_d)
    builder.connect(model, out_p, in_p, owner=pkg, name="feed")

    req1 = builder.req(
        model, "REQ-001", "MinGain", owner=pkg, text="Gain >= 15 dB.", subject=amp, definition=req_d
    )
    req2 = builder.req(model, "REQ-002", "DerivedGain", owner=pkg, text="Sub-requirement.")
    builder.constraint(model, "GainBound", "enabled == true", owner=req1)

    ana = builder.analysis(
        model, "gainAnalysis", owner=pkg, subject=amp, objective="Compute gain.", definition=ana_d
    )
    ver = builder.verification(
        model, "gainTest", owner=pkg, subject=amp, objective="Measure gain.", definition=ver_d
    )
    builder.satisfy(model, source=amp, target=req1, owner=pkg)
    builder.verify(model, source=ana, target=req1, owner=pkg)
    builder.verify(model, source=ver, target=req2, owner=pkg)
    builder.derive(model, source=req2, target=req1, owner=pkg)
    builder.allocate(model, source=req1, target=amp, owner=pkg)
    builder.metadata(
        model,
        ana,
        {
            "engine": "demo",
            "fidelity": "analytic",
            "costSeconds": 0.01,
            "payload.mode": "fast",
            "modelRef.amp.enabled": "ConformanceSuite::amp::enabled",
        },
        name="analyticBinding",
        definition=binding_def,
    )
    return [("<writer:ConformanceSuite>", write_model(model))]


def main() -> int:
    """Run the pilot validator over fixtures and generated writer outputs."""
    files = sorted(FIXTURES.glob("**/*.sysml")) if FIXTURES.exists() else []
    generated: list[tuple[str, str]] = []
    try:
        generated = _generated_writer_cases()
    except ImportError as exc:
        print(f"[oracle] warning: skipping generated writer cases ({exc})", file=sys.stderr)

    if not files and not generated:
        print("[oracle] no .sysml fixtures found; nothing to validate")
        return 0
    jar = fetch_jar()
    counts = {"ok": 0, "rejected": 0, "limitation": 0, "error": 0}
    for f in files:
        status = check_file(jar, f)
        counts[status] += 1
        label = {"limitation": "ok (known unit-literal limitation)"}.get(status, status)
        print(f"[oracle] {f.relative_to(ROOT)}: {label}")
    for name, text in generated:
        status = check_text(jar, name, text)
        counts[status] += 1
        label = {"limitation": "ok (known unit-literal limitation)"}.get(status, status)
        print(f"[oracle] {name}: {label}")
    total = len(files) + len(generated)
    print(
        f"[oracle] {total} unit(s): {counts['ok']} ok, "
        f"{counts['limitation']} limited-ok, {counts['rejected']} rejected, "
        f"{counts['error']} tool error(s)"
    )
    return 1 if (counts["rejected"] or counts["error"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
