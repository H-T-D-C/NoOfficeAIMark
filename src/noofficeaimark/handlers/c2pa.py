"""Layer 2 handler: C2PA Content Credentials detection and removal in ZIP-based OOXML packages."""

from __future__ import annotations

import re

from noofficeaimark.models import CleanAction, Finding, Layer, Profile, Severity
from noofficeaimark.opc.package import OpcPackage
from noofficeaimark.signatures import truncate_value

_PRINTABLE_TOKEN_RE = re.compile(
    rb"(?:c2pa|jumbf|openai|chatgpt|anthropic|claude|microsoft|designer|gemini|google|"
    rb"claim_generator|trainedAlgorithmicMedia|digitalSourceType)[A-Za-z0-9_.\-/ :]{0,60}",
    re.IGNORECASE,
)


def _extract_c2pa_hints(data: bytes) -> str:
    matches: list[str] = []
    seen: set[str] = set()
    for match in _PRINTABLE_TOKEN_RE.finditer(data):
        token = match.group(0).decode("ascii", errors="ignore").strip()
        low = token.lower()
        if token and low not in seen:
            seen.add(low)
            matches.append(token)
        if len(matches) >= 5:
            break
    if not matches:
        return f"{len(data)} bytes (JUMBF/C2PA manifest store)"
    return truncate_value(", ".join(matches))


def inspect_c2pa(pkg: OpcPackage) -> list[Finding]:
    """Detect C2PA Content Credentials embedded as ZIP entries (C2PA 2.2-2.5 spec)."""
    findings: list[Finding] = []
    for part in pkg.list_parts():
        lower = part.lower()
        if lower == "meta-inf/content_credential.c2pa" or lower.endswith(".c2pa"):
            data = pkg.read_bytes(part)
            findings.append(
                Finding(
                    layer=Layer.LAYER2_PROVENANCE,
                    location=part,
                    field="C2PA Manifest Store",
                    value=_extract_c2pa_hints(data),
                    reason="Embedded C2PA Content Credentials manifest store (AI/provenance signing)",
                    severity=Severity.HIGH,
                    ai_tool_signal=True,
                )
            )
    return findings


def clean_c2pa(pkg: OpcPackage, profile: Profile) -> list[CleanAction]:
    """Remove all embedded C2PA Content Credentials entries from the package."""
    _ = profile  # Removed under all profiles
    actions: list[CleanAction] = []
    for part in list(pkg.list_parts()):
        lower = part.lower()
        if lower == "meta-inf/content_credential.c2pa" or lower.endswith(".c2pa"):
            hints = _extract_c2pa_hints(pkg.read_bytes(part))
            pkg.remove_part(part)
            actions.append(
                CleanAction(
                    layer=Layer.LAYER2_PROVENANCE,
                    location=part,
                    field="C2PA Manifest Store",
                    action="removed",
                    before=hints,
                    after="(part removed)",
                )
            )
    return actions
