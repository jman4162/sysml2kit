"""Analysis and verification case elements."""

from __future__ import annotations

from sysml2kit.model.base import Element, Ref


class AnalysisCaseDefinition(Element):
    """A reusable definition of an analysis to run against a subject."""


class AnalysisCaseUsage(Element):
    """An analysis occurrence with a subject and an objective statement."""

    definition: Ref | None = None
    subject: Ref | None = None
    objective: str | None = None


class VerificationCaseDefinition(Element):
    """A reusable definition of a verification case."""


class VerificationCaseUsage(Element):
    """A verification occurrence with a subject and an objective statement."""

    definition: Ref | None = None
    subject: Ref | None = None
    objective: str | None = None
