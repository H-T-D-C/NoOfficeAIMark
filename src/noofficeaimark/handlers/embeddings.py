"""Layer 4 handler: recursive inspection and cleaning of embedded OOXML files (*/embeddings/*)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import PurePosixPath

from noofficeaimark.models import (
    CleanAction,
    CleanOptions,
    Finding,
    Layer,
    NormalizeOptions,
    Profile,
    Severity,
)
from noofficeaimark.opc.package import OpcPackage
from noofficeaimark.opc.security import (
    MAX_EMBEDDING_DEPTH,
    ZIP_MAGIC,
    OpcError,
)
from noofficeaimark.signatures import SUPPORTED_EXTENSIONS

PackageInspectorFn = Callable[[OpcPackage, int], list[Finding]]
PackageCleanerFn = Callable[
    [bytes, str, Profile, NormalizeOptions | None, CleanOptions | None, int],
    tuple[bytes, list[CleanAction]],
]


def inspect_embeddings(
    pkg: OpcPackage,
    inspect_package_fn: PackageInspectorFn,
    *,
    depth: int = 0,
) -> list[Finding]:
    """Recursively inspect embedded .docx/.xlsx/.pptx files under */embeddings/*."""
    if depth >= MAX_EMBEDDING_DEPTH:
        return []

    findings: list[Finding] = []
    for part in pkg.list_parts():
        lower = part.lower()
        if "/embeddings/" not in lower:
            continue
        raw = pkg.read_bytes(part)
        suffix = PurePosixPath(lower).suffix
        if suffix not in SUPPORTED_EXTENSIONS and not raw.startswith(ZIP_MAGIC):
            continue

        try:
            nested_pkg = OpcPackage.from_bytes(raw, source_name=part)
        except OpcError:
            continue

        nested_findings = inspect_package_fn(nested_pkg, depth + 1)
        if nested_findings:
            ai_count = sum(1 for f in nested_findings if f.ai_tool_signal)
            findings.append(
                Finding(
                    layer=Layer.LAYER4_EMBEDDED_OFFICE,
                    location=part,
                    field=f"Embedded {nested_pkg.office_type.value.upper()}",
                    value=f"{len(nested_findings)} finding(s) ({ai_count} AI/tool signal(s))",
                    reason="Embedded OOXML package contains metadata traces (requires recursive cleaning)",
                    severity=Severity.HIGH if ai_count > 0 else Severity.MEDIUM,
                    ai_tool_signal=ai_count > 0,
                )
            )
            for nf in nested_findings:
                nf.nested_in = f"{part} -> {nf.nested_in}" if nf.nested_in else part
                findings.append(nf)

    return findings


def clean_embeddings(
    pkg: OpcPackage,
    clean_package_bytes_fn: PackageCleanerFn,
    *,
    profile: Profile,
    normalize_options: NormalizeOptions | None = None,
    clean_options: CleanOptions | None = None,
    depth: int = 0,
) -> list[CleanAction]:
    """Recursively clean embedded .docx/.xlsx/.pptx files under */embeddings/*."""
    if depth >= MAX_EMBEDDING_DEPTH:
        return []

    actions: list[CleanAction] = []
    for part in list(pkg.list_parts()):
        lower = part.lower()
        if "/embeddings/" not in lower:
            continue
        raw = pkg.read_bytes(part)
        suffix = PurePosixPath(lower).suffix
        if suffix not in SUPPORTED_EXTENSIONS and not raw.startswith(ZIP_MAGIC):
            continue

        try:
            OpcPackage.from_bytes(raw, source_name=part)
        except OpcError:
            continue

        cleaned_bytes, nested_actions = clean_package_bytes_fn(
            raw,
            part,
            profile,
            normalize_options,
            clean_options,
            depth + 1,
        )
        if nested_actions:
            pkg.set_bytes(part, cleaned_bytes)
            for act in nested_actions:
                act.nested_in = f"{part} -> {act.nested_in}" if act.nested_in else part
                actions.append(act)

    return actions
