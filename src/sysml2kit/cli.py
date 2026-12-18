"""Command line for sysml2kit.

``.json`` inputs are Systems Modeling API interchange files and always work;
``.sysml`` inputs are parsed through the sysmlpy backend, which needs the
``parse`` extra (``pip install sysml2kit[parse]``).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, NoReturn

import typer

import sysml2kit
from sysml2kit.model.container import Model

if TYPE_CHECKING:
    from sysml2kit.api import Project, SysMLApiClient

app = typer.Typer(no_args_is_help=True, help=__doc__)
mcp_app = typer.Typer(help="MCP server (needs the mcp extra).")
app.add_typer(mcp_app, name="mcp")
api_app = typer.Typer(help="Talk to a Systems Modeling API server.")
app.add_typer(api_app, name="api")

UrlOption = Annotated[
    str,
    typer.Option("--url", envvar="SYSML2KIT_API_URL", help="Server base URL."),
]
TokenOption = Annotated[
    str | None,
    typer.Option("--token", envvar="SYSML2KIT_API_TOKEN", help="Bearer token."),
]

_LINE_COMMENT_RE = re.compile(r'(?:"(?:\\.|[^"])*"|\'(?:\\.|[^\'])*\')|(//[^\n]*)')
_NON_DOC_BLOCK_COMMENT_RE = re.compile(
    r'(?:"(?:\\.|[^"])*"|\'(?:\\.|[^\'])*\')|(?<!\bdoc\s)(/\*[\s\S]*?\*/)'
)


def _fail(message: str, *, code: int = 1) -> NoReturn:
    typer.echo(f"error: {message}", err=True)
    raise typer.Exit(code=code)


def _require_url(url: str) -> str:
    if not url:
        raise typer.BadParameter("--url or SYSML2KIT_API_URL is required")
    return url


def _api_client(url: str, token: str | None) -> SysMLApiClient:
    from sysml2kit.api import SysMLApiClient

    try:
        return SysMLApiClient(_require_url(url), token=token)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc


def _find_project(client: SysMLApiClient, name_or_id: str) -> Project | None:
    """Return the matching project, None when absent, or raise on ambiguous name."""
    projects = client.list_projects()
    exact = [p for p in projects if p.id == name_or_id]
    if exact:
        return exact[0]
    named = [p for p in projects if p.name == name_or_id]
    if len(named) == 1:
        return named[0]
    if not named:
        return None
    raise typer.BadParameter(f"project name {name_or_id!r} is ambiguous; use the id")


def _resolve_project(client: SysMLApiClient, name_or_id: str) -> Project:
    found = _find_project(client, name_or_id)
    if found is None:
        raise typer.BadParameter(f"no project named {name_or_id!r}")
    return found


@api_app.command("projects")
def api_projects(url: UrlOption, token: TokenOption = None) -> None:
    """List projects on the server."""
    from sysml2kit.api import ApiError

    try:
        with _api_client(url, token) as client:
            for project in client.list_projects():
                typer.echo(f"{project.id}  {project.name or ''}")
    except ApiError as exc:
        _fail(str(exc))


@api_app.command("branches")
def api_branches(
    project: Annotated[str, typer.Argument(help="Project name or id.")],
    url: UrlOption,
    token: TokenOption = None,
) -> None:
    """List a project's branches."""
    from sysml2kit.api import ApiError

    try:
        with _api_client(url, token) as client:
            resolved = _resolve_project(client, project)
            for branch in client.list_branches(resolved.id):
                head = branch.head or "-"
                typer.echo(f"{branch.id}  {branch.name or ''}  head={head}")
    except ApiError as exc:
        _fail(str(exc))


@api_app.command("commits")
def api_commits(
    project: Annotated[str, typer.Argument(help="Project name or id.")],
    url: UrlOption,
    token: TokenOption = None,
) -> None:
    """List a project's commits, oldest first."""
    from sysml2kit.api import ApiError

    try:
        with _api_client(url, token) as client:
            resolved = _resolve_project(client, project)
            for commit in client.list_commits(resolved.id):
                created = commit.created or ""
                description = commit.description or ""
                typer.echo(f"{commit.id}  {created}  {description}")
    except ApiError as exc:
        _fail(str(exc))


@api_app.command("pull")
def api_pull(
    project: Annotated[str, typer.Argument(help="Project id or unique name.")],
    commit: Annotated[str | None, typer.Argument(help="Commit id (default: head).")] = None,
    branch: Annotated[str | None, typer.Option("--branch", help="Branch name or id.")] = None,
    output: Annotated[Path, typer.Option("--output", "-o")] = Path("model.json"),
    url: UrlOption = "",
    token: TokenOption = None,
) -> None:
    """Download a commit's elements as interchange JSON."""
    from sysml2kit.api import ApiError
    from sysml2kit.interchange import model_to_json

    try:
        with _api_client(url, token) as client:
            resolved = _resolve_project(client, project)
            selected_branch = branch or resolved.default_branch
            commit_id = commit or client.head_commit(resolved.id, branch=selected_branch).id
            model = client.list_elements(resolved.id, commit_id)
    except ApiError as exc:
        _fail(str(exc))
    output.write_text(json.dumps(model_to_json(model), indent=2) + "\n", encoding="utf-8")
    typer.echo(f"wrote {output} ({len(model.elements)} elements from commit {commit_id})")


@api_app.command("push")
def api_push(
    file: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    project: Annotated[str, typer.Option("--project", help="Project id or unique name.")],
    create: Annotated[
        bool, typer.Option("--create", help="Create the project when the name is unknown.")
    ] = False,
    branch: Annotated[str | None, typer.Option("--branch", help="Target branch id.")] = None,
    message: Annotated[str | None, typer.Option("--message", "-m")] = None,
    url: UrlOption = "",
    token: TokenOption = None,
) -> None:
    """Push a model file to the server as a new commit."""
    from sysml2kit.api import ApiError

    model = _load(file)
    try:
        with _api_client(url, token) as client:
            resolved = _find_project(client, project)
            if resolved is None:
                if not create:
                    raise typer.BadParameter(f"no project named {project!r}")
                resolved = client.create_project(project)
                typer.echo(f"created project {resolved.id}")
            commit = client.push_model(resolved.id, model, branch=branch, message=message)
    except ApiError as exc:
        _fail(str(exc))
    typer.echo(f"pushed {len(model.elements)} elements as commit {commit.id}")


@mcp_app.command()
def serve(
    transport: Annotated[
        str, typer.Option("--transport", help="Transport: stdio or http.")
    ] = "stdio",
    workspace: Annotated[
        Path | None,
        typer.Option(
            "--workspace",
            envvar="SYSML2KIT_WORKSPACE",
            help="Workspace root confining all MCP file access (default: cwd).",
        ),
    ] = None,
    allow_outside_workspace: Annotated[
        bool,
        typer.Option(
            "--allow-outside-workspace",
            help="Opt-in: allow MCP tools to access absolute paths outside --workspace.",
        ),
    ] = False,
    host: Annotated[
        str, typer.Option("--host", help="Bind address for --transport http.")
    ] = "127.0.0.1",
    port: Annotated[int, typer.Option("--port", help="Port for --transport http.")] = 8000,
) -> None:
    """Run the sysml2kit MCP server."""
    if transport not in ("stdio", "http"):
        raise typer.BadParameter("transport must be 'stdio' or 'http'")
    from sysml2kit.mcp.server import run_server

    try:
        run_server(
            transport="streamable-http" if transport == "http" else "stdio",
            workspace=workspace,
            allow_outside=allow_outside_workspace,
            host=host,
            port=port,
        )
    except ImportError as exc:
        _fail(str(exc))


def _load(path: Path) -> Model:
    if path.suffix == ".json":
        from sysml2kit.interchange import InterchangeError, model_from_json

        try:
            return model_from_json(path)
        except InterchangeError as exc:
            _fail(str(exc))
    if path.suffix == ".sysml":
        from sysml2kit.backends import ParseError, get_backend

        try:
            return get_backend("sysmlpy").parse(
                path.read_text(encoding="utf-8"), filename=str(path)
            )
        except (ImportError, ParseError) as exc:
            _fail(str(exc))
    raise typer.BadParameter(f"unsupported file type: {path} (expected .json or .sysml)")


@app.callback()
def main() -> None:
    """Work with SysML v2 models from the command line."""


@app.command()
def version() -> None:
    """Print the installed sysml2kit version."""
    typer.echo(sysml2kit.__version__)


@app.command()
def show(
    file: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    traceability: Annotated[
        bool, typer.Option("--traceability", help="Print the requirement-to-part trace matrix.")
    ] = False,
) -> None:
    """Print the element tree (and optionally the trace matrix) of a model file."""
    model = _load(file)
    counts: dict[str, int] = {}
    for element in model.iter_elements():
        counts[type(element).__name__] = counts.get(type(element).__name__, 0) + 1
        depth = 0
        current = model.owner.get(element.element_id)
        while current is not None:
            depth += 1
            current = model.owner.get(current)
        typer.echo("    " * depth + f"{type(element).__name__}: {element.label}")
    typer.echo("")
    typer.echo(", ".join(f"{n} {k}" for k, n in sorted(counts.items())))
    if traceability:
        from sysml2kit.query import trace_matrix

        typer.echo("")
        typer.echo(trace_matrix(model).render())


@app.command()
def validate(
    files: Annotated[list[Path], typer.Argument(exists=True, dir_okay=False)],
    fmt: Annotated[
        str, typer.Option("--format", help="Output format: text, json, or sarif.")
    ] = "text",
    ignore: Annotated[
        list[str] | None,
        typer.Option("--ignore", help="Validation rule id(s) to suppress (repeatable)."),
    ] = None,
) -> None:
    """Validate model files; exits 1 if any error-severity issue is found."""
    from sysml2kit.validation import to_sarif
    from sysml2kit.validation import validate as run_rules

    if fmt not in ("text", "json", "sarif"):
        raise typer.BadParameter("--format must be 'text', 'json', or 'sarif'")

    worst_is_error = False
    all_json: list[dict[str, object]] = []
    sarif_runs: list[dict[str, object]] = []

    for file in files:
        issues = run_rules(_load(file), ignore=ignore)
        for issue in issues:
            worst_is_error = worst_is_error or issue.severity == "error"
        if fmt == "text":
            if not issues:
                typer.echo(f"{file}: ok")
                continue
            for issue in issues:
                typer.echo(f"{file}: {issue.severity} {issue.rule_id}: {issue.message}")
        elif fmt == "json":
            all_json.extend(
                {
                    "file": str(file),
                    "severity": i.severity,
                    "rule_id": i.rule_id,
                    "element_id": str(i.element_id) if i.element_id else None,
                    "message": i.message,
                }
                for i in issues
            )
        else:
            sarif_runs.extend(to_sarif(issues, model_uri=str(file))["runs"])

    if fmt == "json":
        typer.echo(json.dumps(all_json, indent=2))
    elif fmt == "sarif":
        sarif_doc = {
            "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
            "version": "2.1.0",
            "runs": sarif_runs,
        }
        typer.echo(json.dumps(sarif_doc, indent=2))

    if worst_is_error:
        raise typer.Exit(code=1)


@app.command()
def diff(
    file_a: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    file_b: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    by_name: Annotated[
        bool,
        typer.Option("--by-name", help="Match elements by qualified name instead of element id."),
    ] = False,
) -> None:
    """Print the element-level differences between two model files."""
    from sysml2kit.diff import diff_models, render_diff

    entries = diff_models(_load(file_a), _load(file_b), by_name=by_name)
    typer.echo(render_diff(entries))
    if entries:
        raise typer.Exit(code=1)


@app.command()
def verify(
    files: Annotated[
        list[Path],
        typer.Argument(
            exists=True,
            dir_okay=False,
            help="Model file, or several .sysml files parsed as one model "
            "(a model that types its bindings needs the library file that "
            "declares the metadata def).",
        ),
    ],
    engine: Annotated[
        list[str] | None,
        typer.Option(
            "--engine",
            help="Extra engine as name=module:function (operator input; repeatable).",
        ),
    ] = None,
    analysis: Annotated[
        list[str] | None,
        typer.Option("--analysis", help="Only run these analyses (qualified names; repeatable)."),
    ] = None,
    report: Annotated[
        Path | None, typer.Option("--report", help="Write the verification report here.")
    ] = None,
    report_format: Annotated[
        str, typer.Option("--format", help="Report format: json, junit, markdown, or csv.")
    ] = "json",
    policy: Annotated[
        str,
        typer.Option("--policy", help="Rung selection: all, cheapest, or escalate."),
    ] = "all",
    budget_s: Annotated[
        float | None,
        typer.Option("--budget-s", help="Wall-clock budget for the escalate policy (seconds)."),
    ] = None,
    timeout_s: Annotated[
        float | None,
        typer.Option("--timeout-s", help="Per-rung engine timeout (seconds)."),
    ] = None,
    fidelity: Annotated[
        list[str] | None,
        typer.Option("--fidelity", help="Only run these rung labels (repeatable)."),
    ] = None,
    allow_empty: Annotated[
        bool,
        typer.Option(
            "--allow-empty",
            help="Exit 0 even when no verificationBinding metadata is found.",
        ),
    ] = False,
    write_back: Annotated[
        bool, typer.Option("--write-back", help="Record results into the model (needs -o).")
    ] = False,
    output: Annotated[
        Path | None, typer.Option("--output", "-o", help="Updated model JSON for --write-back.")
    ] = None,
) -> None:
    """Run bound analyses and check the requirements they verify.

    Exit codes: 0 all must-requirements pass; 1 a must-requirement failed,
    an engine errored, or zero bindings were found (unless --allow-empty);
    2 usage errors.
    """
    from datetime import UTC, datetime

    from sysml2kit.verify import (
        BindingError,
        EngineRegistry,
        apply_results,
        run_verification,
        to_csv,
        to_junit_xml,
        to_markdown,
    )

    if write_back and output is None:
        raise typer.BadParameter("--write-back needs -o/--output")
    if policy not in ("all", "cheapest", "escalate"):
        raise typer.BadParameter("--policy must be all, cheapest, or escalate")
    if report_format not in ("json", "junit", "markdown", "csv"):
        raise typer.BadParameter("--format must be json, junit, markdown, or csv")
    if budget_s is not None and budget_s < 0:
        raise typer.BadParameter("--budget-s must be non-negative")
    if timeout_s is not None and timeout_s <= 0:
        raise typer.BadParameter("--timeout-s must be positive")

    registry = EngineRegistry.discover()
    for item in engine or []:
        if "=" not in item or ":" not in item.split("=", 1)[1]:
            raise typer.BadParameter(f"--engine {item!r}: expected name=module:function")
        name, target = item.split("=", 1)
        module_name, func_name = target.split(":", 1)
        import importlib

        try:
            fn = getattr(importlib.import_module(module_name), func_name)
        except (ImportError, AttributeError) as exc:
            _fail(f"cannot load engine {item!r}: {exc}")
        if not callable(fn):
            _fail(f"engine target {item!r} is not callable")
        registry.register(name, fn)

    if len(files) > 1:
        if any(path.suffix != ".sysml" for path in files):
            raise typer.BadParameter("multiple files must all be .sysml")
        from sysml2kit.backends import ParseError, get_backend

        try:
            model = get_backend("sysmlpy").parse_files(files)
        except (ImportError, ParseError) as exc:
            _fail(str(exc))
    else:
        model = _load(files[0])

    try:
        run = run_verification(
            model,
            model_path=files[0],
            registry=registry,
            timestamp=datetime.now(UTC).isoformat(timespec="seconds"),
            analyses=analysis,
            policy=policy,  # type: ignore[arg-type]
            budget_s=budget_s,
            fidelities=fidelity,
            timeout_s=timeout_s,
        )
    except (BindingError, ValueError) as exc:
        _fail(str(exc))

    if not run.analyses:
        typer.echo(
            "warning: no verificationBinding metadata found (a typed binding "
            "needs the file declaring its metadata def in the same parse)",
            err=True,
        )
    for result in run.analyses:
        state = f"error: {result.error}" if result.error else f"{len(result.metrics)} metrics"
        typer.echo(f"analysis {result.analysis} [{result.engine}]: {state}")
    for v in run.requirements:
        threshold = f"{v.op} {v.threshold}" if v.op is not None else "(no threshold)"
        actual = "-" if v.actual is None else f"{v.actual:g}"
        margin = "-" if v.margin is None else f"{v.margin:+g}"
        rung = v.fidelity or v.engine or "-"
        escalation = f" (from {v.escalated_from})" if v.escalated_from else ""
        typer.echo(
            f"{v.status.upper():7s} {v.requirement_id:20s} {v.metric_key:40s} "
            f"{threshold:12s} actual={actual} margin={margin} "
            f"[{v.severity}] @{rung}{escalation}"
        )
    if run.seconds_by_fidelity:
        spent = ", ".join(f"{k}={v:.3g}s" for k, v in run.seconds_by_fidelity.items())
        typer.echo(f"seconds by fidelity: {spent}")
    typer.echo(f"passed: {run.passed}")

    if report is not None:
        if report_format == "json":
            report_text = run.model_dump_json(indent=2) + "\n"
        elif report_format == "junit":
            report_text = to_junit_xml(run)
        elif report_format == "markdown":
            report_text = to_markdown(run)
        else:
            report_text = to_csv(run)
        report.write_text(report_text, encoding="utf-8")
        typer.echo(f"wrote {report}")
    if write_back and output is not None:
        from sysml2kit.interchange import model_to_json

        apply_results(model, run)
        output.write_text(json.dumps(model_to_json(model), indent=2) + "\n", encoding="utf-8")
        typer.echo(f"wrote {output}")
    if not run.passed or (not run.analyses and not allow_empty):
        raise typer.Exit(code=1)


def _count_non_doc_comments(text: str) -> int:
    """Count standalone ``//`` and non-``doc`` ``/* ... */`` comments outside strings."""
    line_comments = sum(1 for m in _LINE_COMMENT_RE.finditer(text) if m.group(1) is not None)
    block_comments = sum(
        1 for m in _NON_DOC_BLOCK_COMMENT_RE.finditer(text) if m.group(1) is not None
    )
    return line_comments + block_comments


@app.command()
def fmt(
    file: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    output: Annotated[
        Path | None, typer.Option("--output", "-o", help="Output file (default: rewrite in place).")
    ] = None,
    check: Annotated[
        bool, typer.Option("--check", help="Exit 1 if the file would change; write nothing.")
    ] = False,
    lossy: Annotated[
        bool,
        typer.Option("--lossy", help="Format even when the rewrite would lose content."),
    ] = False,
) -> None:
    """Reformat a .sysml file through the writer, refusing lossy rewrites.

    Safety gate: the input and the formatted output are both re-parsed; a
    grammar-node count mismatch, dropped comments, or a model-level diff
    means the rewrite would lose content, and fmt refuses unless --lossy
    is passed.
    """
    if file.suffix != ".sysml":
        raise typer.BadParameter("fmt operates on .sysml files")
    from sysml2kit.backends import ParseError, get_backend
    from sysml2kit.backends.sysmlpy import grammar_signature
    from sysml2kit.diff import diff_models, render_diff
    from sysml2kit.text import write_model

    source = file.read_text(encoding="utf-8")
    try:
        backend = get_backend("sysmlpy")
        model = backend.parse(source, filename=str(file))
        formatted = write_model(model)
        before, after = grammar_signature(source), grammar_signature(formatted)
        reparsed = backend.parse(formatted)
    except (ImportError, ParseError, ValueError) as exc:
        _fail(str(exc))

    losses: list[str] = []
    for kind in sorted(set(before) | set(after)):
        if before.get(kind, 0) != after.get(kind, 0):
            losses.append(f"{kind}: {before.get(kind, 0)} -> {after.get(kind, 0)}")
    comments_before = _count_non_doc_comments(source)
    comments_after = _count_non_doc_comments(formatted)
    if comments_before != comments_after:
        losses.append(f"comments: {comments_before} -> {comments_after}")
    for keyword in ("dependency", "metadata", "satisfy", "allocate"):
        n_before = len(re.findall(rf"\b{keyword}\b", source))
        n_after = len(re.findall(rf"\b{keyword}\b", formatted))
        if n_before != n_after:
            losses.append(f"'{keyword}' statements: {n_before} -> {n_after}")
    entries = diff_models(model, reparsed, by_name=True)
    if entries:
        losses.append(render_diff(entries))
    if losses and not lossy:
        typer.echo(f"{file}: refusing to format, the rewrite would change content:")
        for loss in losses:
            typer.echo(f"  {loss}")
        typer.echo("Pass --lossy to format anyway.")
        raise typer.Exit(code=1)

    if check:
        if formatted != source:
            typer.echo(f"{file}: would be reformatted")
            raise typer.Exit(code=1)
        typer.echo(f"{file}: already formatted")
        return
    target = output or file
    target.write_text(formatted, encoding="utf-8")
    typer.echo(f"wrote {target}")


@app.command()
def export(
    file: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    to: Annotated[
        str, typer.Option("--to", help="Output format: json, sysml, or mermaid.")
    ] = "json",
    output: Annotated[
        Path | None, typer.Option("--output", "-o", help="Output file (default: stdout).")
    ] = None,
    stable_ids: Annotated[
        bool,
        typer.Option("--stable-ids", help="Rewrite ids as UUIDv5 name hashes before export."),
    ] = False,
    diagram: Annotated[
        str,
        typer.Option("--diagram", help="Mermaid view: trace (default) or tree."),
    ] = "trace",
    include_untraced: Annotated[
        bool,
        typer.Option(
            "--include-untraced",
            help="Include requirements with no traceability links in mermaid trace view.",
        ),
    ] = False,
) -> None:
    """Convert a model file to interchange JSON, textual notation, or a mermaid diagram."""
    model = _load(file)
    try:
        if stable_ids:
            model.assign_stable_ids()
        if to == "json":
            from sysml2kit.interchange import model_to_json

            text = json.dumps(model_to_json(model), indent=2) + "\n"
        elif to == "sysml":
            from sysml2kit.text import write_model

            text = write_model(model)
        elif to == "mermaid":
            from sysml2kit.views import to_mermaid_trace, to_mermaid_tree

            if diagram == "trace":
                text = to_mermaid_trace(model, include_untraced=include_untraced)
            elif diagram == "tree":
                text = to_mermaid_tree(model)
            else:
                raise typer.BadParameter("--diagram must be 'trace' or 'tree'")
        else:
            raise typer.BadParameter("--to must be 'json', 'sysml', or 'mermaid'")
    except ValueError as exc:
        _fail(str(exc))
    if output is None:
        typer.echo(text, nl=False)
    else:
        output.write_text(text, encoding="utf-8")
        typer.echo(f"wrote {output}")


if __name__ == "__main__":
    app()
