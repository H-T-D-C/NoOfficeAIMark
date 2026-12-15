"""Layer 1 handler: docProps/core.xml, app.xml, custom.xml, and thumbnail inspection."""

from __future__ import annotations

from lxml import etree

from noofficeaimark.handlers.media import inspect_image_bytes
from noofficeaimark.models import Finding, Layer, Severity
from noofficeaimark.opc.package import OpcPackage
from noofficeaimark.signatures import (
    match_template_timestamp,
    match_tool_signature,
    truncate_value,
)

_NS_PREFIX_MAP: dict[str, str] = {
    "http://purl.org/dc/elements/1.1/": "dc",
    "http://purl.org/dc/terms/": "dcterms",
    "http://schemas.openxmlformats.org/package/2006/metadata/core-properties": "cp",
    "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties": "ep",
    "http://schemas.openxmlformats.org/officeDocument/2006/custom-properties": "cust",
}

_APP_METADATA_FIELDS: frozenset[str] = frozenset(
    {
        "Application",
        "AppVersion",
        "Company",
        "Manager",
        "Template",
        "TotalTime",
        "HyperlinkBase",
    }
)


def _format_qname(tag: str) -> str:
    qname = etree.QName(tag)
    prefix = _NS_PREFIX_MAP.get(qname.namespace or "")
    if prefix:
        return f"{prefix}:{qname.localname}"
    return qname.localname


def _inspect_core_xml(pkg: OpcPackage) -> list[Finding]:
    part = pkg.find_part_case_insensitive("docProps/core.xml")
    if not part:
        return []

    findings: list[Finding] = []
    root = pkg.read_xml(part)

    created_val: str | None = None
    modified_val: str | None = None

    for child in root:
        if not isinstance(child.tag, str):
            continue
        text = (child.text or "").strip()
        if not text:
            continue

        field_name = _format_qname(child.tag)
        local = etree.QName(child.tag).localname

        if local == "created":
            created_val = text
        elif local == "modified":
            modified_val = text

        tool_match = match_tool_signature(text)
        ts_match = (
            match_template_timestamp(text)
            if local in {"created", "modified", "lastPrinted"}
            else None
        )

        if tool_match:
            findings.append(
                Finding(
                    layer=Layer.LAYER1_DOC_PROPS,
                    location=part,
                    field=field_name,
                    value=truncate_value(text),
                    reason=f"Known generator signature matched ({tool_match})",
                    severity=Severity.HIGH,
                    ai_tool_signal=True,
                )
            )
        elif ts_match:
            findings.append(
                Finding(
                    layer=Layer.LAYER1_DOC_PROPS,
                    location=part,
                    field=field_name,
                    value=truncate_value(text),
                    reason=ts_match,
                    severity=Severity.HIGH,
                    ai_tool_signal=True,
                )
            )
        else:
            findings.append(
                Finding(
                    layer=Layer.LAYER1_DOC_PROPS,
                    location=part,
                    field=field_name,
                    value=truncate_value(text),
                    reason="Core document property present",
                    severity=Severity.LOW,
                    ai_tool_signal=False,
                )
            )

    if (
        created_val
        and modified_val
        and created_val == modified_val
        and not match_template_timestamp(created_val)
    ):
        findings.append(
            Finding(
                layer=Layer.LAYER1_DOC_PROPS,
                location=part,
                field="dcterms:created == dcterms:modified",
                value=created_val,
                reason="Creation and modification timestamps are identical to the second (common in programmatic generation)",
                severity=Severity.LOW,
                ai_tool_signal=True,
            )
        )

    return findings


def _inspect_app_xml(pkg: OpcPackage) -> list[Finding]:
    part = pkg.find_part_case_insensitive("docProps/app.xml")
    if not part:
        return []

    findings: list[Finding] = []
    root = pkg.read_xml(part)

    for child in root:
        if not isinstance(child.tag, str):
            continue
        local = etree.QName(child.tag).localname
        if local not in _APP_METADATA_FIELDS:
            continue
        text = (child.text or "").strip()
        if not text:
            continue

        tool_match = match_tool_signature(text)
        if tool_match:
            findings.append(
                Finding(
                    layer=Layer.LAYER1_DOC_PROPS,
                    location=part,
                    field=local,
                    value=truncate_value(text),
                    reason=f"Known generator signature in app properties ({tool_match})",
                    severity=Severity.HIGH,
                    ai_tool_signal=True,
                )
            )
        elif local == "TotalTime" and text == "0":
            findings.append(
                Finding(
                    layer=Layer.LAYER1_DOC_PROPS,
                    location=part,
                    field=local,
                    value=text,
                    reason="Editing time is 0 minutes (typical for generated documents)",
                    severity=Severity.LOW,
                    ai_tool_signal=False,
                )
            )
        else:
            findings.append(
                Finding(
                    layer=Layer.LAYER1_DOC_PROPS,
                    location=part,
                    field=local,
                    value=truncate_value(text),
                    reason="Extended application property present",
                    severity=Severity.LOW,
                    ai_tool_signal=False,
                )
            )

    return findings


def _inspect_custom_xml_props(pkg: OpcPackage) -> list[Finding]:
    part = pkg.find_part_case_insensitive("docProps/custom.xml")
    if not part:
        return []

    findings: list[Finding] = []
    root = pkg.read_xml(part)
    found_any = False

    for prop in root:
        if not isinstance(prop.tag, str):
            continue
        if etree.QName(prop.tag).localname != "property":
            continue
        found_any = True
        prop_name = prop.get("name", "(unnamed)")
        prop_val = "".join(prop.itertext()).strip()
        combined = f"{prop_name}={prop_val}"
        tool_match = match_tool_signature(combined)
        findings.append(
            Finding(
                layer=Layer.LAYER1_DOC_PROPS,
                location=part,
                field=f"custom:{prop_name}",
                value=truncate_value(prop_val),
                reason=(
                    f"Custom property matches generator/AI signature ({tool_match})"
                    if tool_match
                    else "Custom document property present"
                ),
                severity=Severity.HIGH if tool_match else Severity.MEDIUM,
                ai_tool_signal=bool(tool_match),
            )
        )

    if not found_any:
        findings.append(
            Finding(
                layer=Layer.LAYER1_DOC_PROPS,
                location=part,
                field="docProps/custom.xml",
                value="(empty)",
                reason="Custom properties part exists",
                severity=Severity.LOW,
                ai_tool_signal=False,
            )
        )

    return findings


def _inspect_thumbnails(pkg: OpcPackage) -> list[Finding]:
    findings: list[Finding] = []
    for part in pkg.list_parts():
        lower = part.lower()
        if lower.startswith("docprops/thumbnail"):
            data = pkg.read_bytes(part)
            findings.append(
                Finding(
                    layer=Layer.LAYER1_DOC_PROPS,
                    location=part,
                    field="thumbnail",
                    value=f"{len(data)} bytes",
                    reason="Embedded document thumbnail present",
                    severity=Severity.MEDIUM,
                    ai_tool_signal=False,
                )
            )
            findings.extend(inspect_image_bytes(data, part, layer_override=Layer.LAYER1_DOC_PROPS))
    return findings


def inspect_doc_props(pkg: OpcPackage) -> list[Finding]:
    """Run all Layer 1 inspections against an OPC package."""
    findings: list[Finding] = []
    findings.extend(_inspect_core_xml(pkg))
    findings.extend(_inspect_app_xml(pkg))
    findings.extend(_inspect_custom_xml_props(pkg))
    findings.extend(_inspect_thumbnails(pkg))
    return findings
