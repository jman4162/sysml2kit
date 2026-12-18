"""Check what rewriting a ``.sysml`` file through the model would lose.

The model covers a subset of SysML v2, so parsing a file and writing it back can
drop comments, state machines, or anything else outside the profile. Anything
that overwrites a file a person may have written calls :func:`check_rewrite`
first and refuses when ``losses`` is not empty.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from sysml2kit.model.container import Model

#: One left-to-right pass, so an apostrophe inside a doc or a ``//`` inside a
#: string is consumed with its token instead of being read as a delimiter.
_TOKEN_RE = re.compile(
    r"""
      "(?:\\.|[^"\\])*"               # string
    | '(?:\\.|[^'\\\n])*'             # unrestricted name
    | (?P<doc>\bdoc\s*/\*.*?\*/)      # documentation, which the model keeps
    | (?P<comment>//\*.*?\*/          # multi-line note
                 |//[^\n]*            # single-line note
                 |/\*.*?\*/)          # block comment
    """,
    re.VERBOSE | re.DOTALL,
)
_COUNTED_KEYWORDS = ("dependency", "metadata", "satisfy", "allocate")


@dataclass(frozen=True)
class Rewrite:
    """A source file parsed, rewritten, and compared with the original."""

    model: Model
    formatted: str
    losses: list[str] = field(default_factory=list)


def count_comments(text: str) -> int:
    """Count comments and notes, excluding ``doc`` bodies and string contents."""
    return sum(1 for match in _TOKEN_RE.finditer(text) if match.group("comment"))


def check_rewrite(source: str, *, filename: str | None = None) -> Rewrite:
    """Parse and rewrite ``source``, listing content the rewrite would change."""
    from sysml2kit.backends import get_backend
    from sysml2kit.backends.sysmlpy import grammar_signature
    from sysml2kit.diff import diff_models, render_diff
    from sysml2kit.text import write_model

    backend = get_backend("sysmlpy")
    model = backend.parse(source, filename=filename)
    formatted = write_model(model)

    losses: list[str] = []
    before, after = grammar_signature(source), grammar_signature(formatted)
    for kind in sorted(set(before) | set(after)):
        if before.get(kind, 0) != after.get(kind, 0):
            losses.append(f"{kind}: {before.get(kind, 0)} -> {after.get(kind, 0)}")
    comments_before, comments_after = count_comments(source), count_comments(formatted)
    if comments_before != comments_after:
        losses.append(f"comments: {comments_before} -> {comments_after}")
    for keyword in _COUNTED_KEYWORDS:
        n_before = len(re.findall(rf"\b{keyword}\b", source))
        n_after = len(re.findall(rf"\b{keyword}\b", formatted))
        if n_before != n_after:
            losses.append(f"'{keyword}' statements: {n_before} -> {n_after}")
    entries = diff_models(model, backend.parse(formatted), by_name=True)
    if entries:
        losses.append(render_diff(entries))
    return Rewrite(model=model, formatted=formatted, losses=losses)
