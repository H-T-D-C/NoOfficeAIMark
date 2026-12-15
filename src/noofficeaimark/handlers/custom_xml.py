"""Layer 2 handler: customXml/* parts inspection and classification."""

from __future__ import annotations

from lxml import etree

from noofficeaimark.models import Finding, Layer, Severity
from noofficeaimark.opc.package import OpcPackage
from noofficeaimark.signatures import (
    STANDARD_CUSTOM_XML_NAMESPACE_PREFIXES,
    match_tool_signature,
    truncate_value,
)


def _is_standard_namespace(ns: str | None) -> bool:
    if not ns:
        return False
    return any(ns.startswith(prefix) for prefix in STANDARD_CUSTOM_XML_NAMESPACE_PREFIXES)


def inspect_custom_xml(pkg: OpcPackage) -> list[Finding]:
    """Inspect customXml/item*.xml parts and classify standard vs tool/unknown XML."""
    findings: list[Finding] = []
    for part in pkg.list_parts():
        lower = part.lower()
        if not lower.startswith("customxml/") or not lower.endswith(".xml"):
            continue
        if "/_rels/" in lower or "itemprops" in lower:
            continue

        raw_bytes = pkg.read_bytes(part)
        try:
            root = pkg.read_xml(part)
            qname = etree.QName(root.tag)
            ns = qname.namespace or ""
            root_label = f"{{{ns}}}{qname.localname}" if ns else qname.localname
            full_text = etree.tostring(root, encoding="unicode")
        except Exception:
            ns = ""
            root_label = "(unparsed xml)"
            full_text = raw_bytes.decode("utf-8", errors="ignore")

        tool_match = match_tool_signature(full_text)
        if tool_match:
            findings.append(
                Finding(
                    layer=Layer.LAYER2_PROVENANCE,
                    location=part,
                    field="customXml",
                    value=truncate_value(root_label),
                    reason=f"Custom XML part contains generator/AI signature ({tool_match})",
                    severity=Severity.HIGH,
                    ai_tool_signal=True,
                )
            )
        elif _is_standard_namespace(ns):
            findings.append(
                Finding(
                    layer=Layer.LAYER2_PROVENANCE,
                    location=part,
                    field="customXml (standard)",
                    value=truncate_value(root_label),
                    reason="Standard Microsoft Office customXml part (e.g. bibliography/cover page)",
                    severity=Severity.LOW,
                    ai_tool_signal=False,
                )
            )
        else:
            findings.append(
                Finding(
                    layer=Layer.LAYER2_PROVENANCE,
                    location=part,
                    field="customXml (custom)",
                    value=truncate_value(root_label),
                    reason="Non-standard customXml part present",
                    severity=Severity.MEDIUM,
                    ai_tool_signal=False,
                )
            )

    return findings
