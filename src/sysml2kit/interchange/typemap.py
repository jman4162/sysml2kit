"""The ``@type`` vocabulary mapping, pinned to SysML-v2-Release 2026-05.

This is the only module allowed to hard-code spec ``@type`` strings; spec
bumps start (and mostly end) here. The reified traceability relationships
serialize under the closest standard names with a simplified
``source``/``target`` structure — a documented deviation, see SPEC.md.
"""

from __future__ import annotations

from sysml2kit.model.analysis import (
    AnalysisCaseDefinition,
    AnalysisCaseUsage,
    VerificationCaseDefinition,
    VerificationCaseUsage,
)
from sysml2kit.model.base import Element
from sysml2kit.model.metadata import MetadataDefinition, MetadataUsage
from sysml2kit.model.relations import (
    AllocateRelationship,
    DeriveRelationship,
    SatisfyRelationship,
    VerifyRelationship,
)
from sysml2kit.model.requirements import (
    ConstraintUsage,
    RequirementDefinition,
    RequirementUsage,
)
from sysml2kit.model.structure import (
    AttributeDefinition,
    AttributeUsage,
    ConnectionUsage,
    InterfaceDefinition,
    Package,
    PartDefinition,
    PartUsage,
    PortDefinition,
    PortUsage,
)

#: Standard Systems Modeling API / KerML structural and envelope ``@type`` names.
OWNING_MEMBERSHIP_TYPE = "OwningMembership"
DEPENDENCY_TYPE = "Dependency"
VERIFY_REQUIREMENT_TYPE = "VerifyRequirementUsage"
DERIVE_REQUIREMENT_TYPE = "DeriveRequirementUsage"
PROJECT_TYPE = "Project"
BRANCH_TYPE = "Branch"
COMMIT_TYPE = "Commit"
DATA_VERSION_TYPE = "DataVersion"
QUERY_TYPE = "Query"

#: Class -> interchange ``@type`` string.
CLASS_TO_TYPE: dict[type[Element], str] = {
    Package: "Package",
    PartDefinition: "PartDefinition",
    PartUsage: "PartUsage",
    PortDefinition: "PortDefinition",
    PortUsage: "PortUsage",
    InterfaceDefinition: "InterfaceDefinition",
    ConnectionUsage: "ConnectionUsage",
    AttributeDefinition: "AttributeDefinition",
    AttributeUsage: "AttributeUsage",
    RequirementDefinition: "RequirementDefinition",
    RequirementUsage: "RequirementUsage",
    ConstraintUsage: "ConstraintUsage",
    AnalysisCaseDefinition: "AnalysisCaseDefinition",
    AnalysisCaseUsage: "AnalysisCaseUsage",
    VerificationCaseDefinition: "VerificationCaseDefinition",
    VerificationCaseUsage: "VerificationCaseUsage",
    MetadataDefinition: "MetadataDefinition",
    MetadataUsage: "MetadataUsage",
    SatisfyRelationship: "SatisfyRequirementUsage",
    VerifyRelationship: VERIFY_REQUIREMENT_TYPE,
    DeriveRelationship: DERIVE_REQUIREMENT_TYPE,
    AllocateRelationship: "AllocationUsage",
}

#: Interchange ``@type`` string -> class (inverse of CLASS_TO_TYPE).
TYPE_TO_CLASS: dict[str, type[Element]] = {name: cls for cls, name in CLASS_TO_TYPE.items()}
