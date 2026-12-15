"""Core data models for inspection findings and results."""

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
    """Inspection status of a target file."""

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
