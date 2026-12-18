"""Element-kind to textual-notation keyword mapping and name escaping."""

from __future__ import annotations

import re

from sysml2kit.model.analysis import (
    AnalysisCaseDefinition,
    AnalysisCaseUsage,
    VerificationCaseDefinition,
    VerificationCaseUsage,
)
from sysml2kit.model.base import Element
from sysml2kit.model.metadata import MetadataDefinition
from sysml2kit.model.requirements import (
    ConstraintUsage,
    RequirementDefinition,
    RequirementUsage,
)
from sysml2kit.model.structure import (
    AttributeDefinition,
    AttributeUsage,
    InterfaceDefinition,
    Package,
    PartDefinition,
    PartUsage,
    PortDefinition,
    PortUsage,
)

#: Declaration keyword per element class (relationships and connections are
#: rendered specially by the writer).
KEYWORDS: dict[type[Element], str] = {
    Package: "package",
    PartDefinition: "part def",
    PartUsage: "part",
    PortDefinition: "port def",
    PortUsage: "port",
    InterfaceDefinition: "interface def",
    AttributeDefinition: "attribute def",
    AttributeUsage: "attribute",
    RequirementDefinition: "requirement def",
    RequirementUsage: "requirement",
    ConstraintUsage: "constraint",
    AnalysisCaseDefinition: "analysis def",
    AnalysisCaseUsage: "analysis",
    VerificationCaseDefinition: "verification def",
    VerificationCaseUsage: "verification",
    MetadataDefinition: "metadata def",
}

#: SysML v2 / KerML reserved words that must be quoted as unrestricted names.
RESERVED_KEYWORDS: frozenset[str] = frozenset(
    {
        "about",
        "abstract",
        "accept",
        "action",
        "actor",
        "after",
        "alias",
        "all",
        "allocate",
        "allocation",
        "analysis",
        "and",
        "as",
        "assert",
        "assign",
        "assume",
        "at",
        "attribute",
        "bind",
        "binding",
        "by",
        "calc",
        "case",
        "comment",
        "concern",
        "connect",
        "connection",
        "const",
        "constant",
        "constraint",
        "crosses",
        "decide",
        "def",
        "default",
        "defined",
        "dependency",
        "derived",
        "do",
        "doc",
        "else",
        "end",
        "entry",
        "enum",
        "event",
        "exhibit",
        "exit",
        "expose",
        "false",
        "filter",
        "first",
        "flow",
        "for",
        "fork",
        "frame",
        "from",
        "hastype",
        "if",
        "implies",
        "import",
        "in",
        "include",
        "individual",
        "inout",
        "interface",
        "istype",
        "item",
        "join",
        "language",
        "library",
        "locale",
        "loop",
        "merge",
        "message",
        "meta",
        "metadata",
        "new",
        "nonunique",
        "not",
        "null",
        "objective",
        "occurrence",
        "of",
        "or",
        "ordered",
        "out",
        "package",
        "parallel",
        "part",
        "perform",
        "port",
        "private",
        "protected",
        "public",
        "redefines",
        "ref",
        "references",
        "render",
        "rendering",
        "rep",
        "require",
        "requirement",
        "return",
        "satisfy",
        "send",
        "snapshot",
        "specializes",
        "stakeholder",
        "standard",
        "state",
        "subject",
        "subsets",
        "succession",
        "terminate",
        "then",
        "timeslice",
        "to",
        "transition",
        "true",
        "until",
        "use",
        "var",
        "variant",
        "variation",
        "verification",
        "verify",
        "via",
        "view",
        "viewpoint",
        "when",
        "while",
        "xor",
    }
)

_PLAIN_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def escape_name(name: str) -> str:
    """Quote a name that is a reserved word or not a plain identifier."""
    if _PLAIN_NAME.match(name) and name not in RESERVED_KEYWORDS:
        return name
    escaped = (
        name.replace("\\", "\\\\")
        .replace("'", "\\'")
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return f"'{escaped}'"
