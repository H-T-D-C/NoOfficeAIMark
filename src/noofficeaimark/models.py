"""Core data models for inspection, cleaning, and verification results."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Layer(StrEnum):
    """OOXML metadata storage layers."""

    LAYER1_DOC_PROPS = "layer1_doc_props"
    LAYER2_PROVENANCE = "layer2_provenance"
    LAYER3_INTERNAL_XML = "layer3_internal_xml"
    LAYER4_EMBEDDED_MEDIA = "layer4_embedded_media"
    LAYER4_EMBEDDED_OFFICE = "layer4_embedded_office"
    LAYER5_ZIP_CONTAINER = "layer5_zip_container"


class Severity(StrEnum):
    """Finding severity levels."""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    ADVISORY = "advisory"


class FileStatus(StrEnum):
    """Processing status of a target file."""

    OK = "ok"
    SKIPPED_ENCRYPTED = "skipped_encrypted"
    SKIPPED_SIGNED = "skipped_signed"
    SKIPPED_UNSUPPORTED = "skipped_unsupported"
    ERROR = "error"


class OfficeType(StrEnum):
    """Supported OOXML document types."""

    DOCX = "docx"
    XLSX = "xlsx"
    PPTX = "pptx"
    UNKNOWN = "unknown"


class Profile(StrEnum):
    """Cleaning and verification strength profiles."""

    AI_TRACES = "ai-traces"
    STRICT = "strict"
    NORMALIZE = "normalize"


@dataclass(slots=True)
class NormalizeOptions:
    """Optional replacement metadata values used with the 'normalize' profile."""

    author: str | None = None
    last_modified_by: str | None = None
    created: str | None = None
    modified: str | None = None
    application: str | None = None


@dataclass(slots=True)
class CleanOptions:
    """Fine-grained Phase 3 cleaning controls for comments, revisions, forensic IDs, and customXml."""

    strip_comments: bool = False
    accept_revisions: bool = False
    strip_forensic_ids: bool = False
    strip_all_custom_xml: bool = False
    preserve_custom_xml_namespaces: tuple[str, ...] = ()


@dataclass(slots=True)
class Finding:
    """A single detected metadata trace or advisory warning."""

    layer: Layer
    location: str
    field: str
    value: str
    reason: str
    severity: Severity
    ai_tool_signal: bool = True
    removable: bool = True
    nested_in: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "layer": self.layer.value,
            "location": self.location,
            "field": self.field,
            "value": self.value,
            "reason": self.reason,
            "severity": self.severity.value,
            "ai_tool_signal": self.ai_tool_signal,
            "removable": self.removable,
            "nested_in": self.nested_in,
        }


@dataclass(slots=True)
class InspectResult:
    """Aggregated inspection result for one Office file."""

    path: str
    office_type: OfficeType
    status: FileStatus
    message: str | None = None
    findings: list[Finding] = field(default_factory=list)

    @property
    def ai_trace_count(self) -> int:
        return sum(1 for f in self.findings if f.ai_tool_signal and f.removable)

    @property
    def removable_count(self) -> int:
        return sum(1 for f in self.findings if f.removable)

    @property
    def advisory_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == Severity.ADVISORY)

    @property
    def is_clean_ai_traces(self) -> bool:
        return self.status == FileStatus.OK and self.ai_trace_count == 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "office_type": self.office_type.value,
            "status": self.status.value,
            "message": self.message,
            "summary": {
                "total_findings": len(self.findings),
                "ai_tool_signals": self.ai_trace_count,
                "removable": self.removable_count,
                "advisories": self.advisory_count,
                "clean_ai_traces": self.is_clean_ai_traces,
            },
            "findings": [f.to_dict() for f in self.findings],
        }


@dataclass(slots=True)
class CleanAction:
    """A single surgical modification performed during cleaning."""

    layer: Layer
    location: str
    field: str
    action: str
    before: str
    after: str = ""
    nested_in: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "layer": self.layer.value,
            "location": self.location,
            "field": self.field,
            "action": self.action,
            "before": self.before,
            "after": self.after,
            "nested_in": self.nested_in,
        }


@dataclass(slots=True)
class CleanResult:
    """Result of cleaning one Office file."""

    source_path: str
    output_path: str | None
    office_type: OfficeType
    profile: Profile
    status: FileStatus
    dry_run: bool = False
    message: str | None = None
    backup_path: str | None = None
    actions: list[CleanAction] = field(default_factory=list)
    advisories: list[Finding] = field(default_factory=list)
    verified: bool | None = None
    remaining_traces: int | None = None

    @property
    def modified(self) -> bool:
        return len(self.actions) > 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_path": self.source_path,
            "output_path": self.output_path,
            "office_type": self.office_type.value,
            "profile": self.profile.value,
            "status": self.status.value,
            "dry_run": self.dry_run,
            "message": self.message,
            "backup_path": self.backup_path,
            "summary": {
                "actions_count": len(self.actions),
                "advisories_count": len(self.advisories),
                "modified": self.modified,
                "verified": self.verified,
                "remaining_traces": self.remaining_traces,
            },
            "actions": [a.to_dict() for a in self.actions],
            "advisories": [f.to_dict() for f in self.advisories],
        }


@dataclass(slots=True)
class VerifyResult:
    """Result of verifying whether an Office file is clean under a profile."""

    path: str
    office_type: OfficeType
    profile: Profile
    status: FileStatus
    passed: bool
    message: str | None = None
    remaining_findings: list[Finding] = field(default_factory=list)
    advisories: list[Finding] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "office_type": self.office_type.value,
            "profile": self.profile.value,
            "status": self.status.value,
            "passed": self.passed,
            "message": self.message,
            "summary": {
                "remaining_findings": len(self.remaining_findings),
                "advisories": len(self.advisories),
            },
            "remaining_findings": [f.to_dict() for f in self.remaining_findings],
            "advisories": [f.to_dict() for f in self.advisories],
        }
