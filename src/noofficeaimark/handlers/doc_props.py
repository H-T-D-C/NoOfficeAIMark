"""Layer 1 handler: docProps/core.xml, app.xml, custom.xml, and thumbnail inspection & cleaning."""

from __future__ import annotations

from lxml import etree

from noofficeaimark.handlers.media import inspect_image_bytes, strip_image_metadata
from noofficeaimark.models import (
    CleanAction,
    Finding,
    Layer,
    NormalizeOptions,
    Profile,
    Severity,
)
from noofficeaimark.opc.package import OpcPackage
from noofficeaimark.signatures import (
    match_template_timestamp,
    match_tool_signature,
    truncate_value,
)

_CP_NS = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
_DC_NS = "http://purl.org/dc/elements/1.1/"
_DCTERMS_NS = "http://purl.org/dc/terms/"
_DCMITYPE_NS = "http://purl.org/dc/dcmitype/"
_XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"
_EP_NS = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"

_CORE_NSMAP: dict[str, str] = {
    "cp": _CP_NS,
    "dc": _DC_NS,
    "dcterms": _DCTERMS_NS,
    "dcmitype": _DCMITYPE_NS,
    "xsi": _XSI_NS,
}

_NS_PREFIX_MAP: dict[str, str] = {
    _DC_NS: "dc",
    _DCTERMS_NS: "dcterms",
    _CP_NS: "cp",
    _EP_NS: "ep",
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


# ---------------------------------------------------------------------------
# Cleaning
# ---------------------------------------------------------------------------


def _rebuild_core_root_with_canonical_ns(old_root: etree._Element) -> etree._Element:
    """Create a fresh <cp:coreProperties> root with canonical root-level namespaces.

    This avoids the openpyxl pitfall where xmlns:dc is declared locally on <dc:creator>,
    which could otherwise break sibling elements when <dc:creator> is removed.
    """
    nsmap = dict(_CORE_NSMAP)
    for prefix, uri in (old_root.nsmap or {}).items():
        if prefix and prefix not in nsmap:
            nsmap[prefix] = uri
    return etree.Element(f"{{{_CP_NS}}}coreProperties", nsmap=nsmap)


def _upsert_core_elem(
    root: etree._Element,
    ns: str,
    local: str,
    value: str,
    *,
    is_w3cdtf: bool = False,
) -> tuple[str | None, bool]:
    tag = f"{{{ns}}}{local}"
    existing = root.find(tag)
    if existing is not None:
        old_val = (existing.text or "").strip()
        if old_val == value:
            return old_val, False
        existing.text = value
        if is_w3cdtf:
            existing.set(f"{{{_XSI_NS}}}type", "dcterms:W3CDTF")
        return old_val, True
    elem = etree.SubElement(root, tag)
    if is_w3cdtf:
        elem.set(f"{{{_XSI_NS}}}type", "dcterms:W3CDTF")
    elem.text = value
    return None, True


def _clean_core_xml(
    pkg: OpcPackage,
    profile: Profile,
    normalize_options: NormalizeOptions | None,
) -> list[CleanAction]:
    part = pkg.find_part_case_insensitive("docProps/core.xml")
    if not part:
        return []

    actions: list[CleanAction] = []
    old_root = pkg.read_xml(part)
    new_root = _rebuild_core_root_with_canonical_ns(old_root)
    modified = False

    created_val: str | None = None
    modified_val: str | None = None
    for child in old_root:
        if not isinstance(child.tag, str):
            continue
        local = etree.QName(child.tag).localname
        text = (child.text or "").strip()
        if local == "created" and text:
            created_val = text
        elif local == "modified" and text:
            modified_val = text

    identical_timestamps = bool(
        created_val
        and modified_val
        and created_val == modified_val
        and not match_template_timestamp(created_val)
    )

    for child in old_root:
        if not isinstance(child.tag, str):
            # Drop any XML comments inside core.xml
            modified = True
            continue

        field_name = _format_qname(child.tag)
        local = etree.QName(child.tag).localname
        text = (child.text or "").strip()

        should_remove = False
        if profile == Profile.STRICT:
            if text or len(child) > 0:
                should_remove = True
        else:
            if text and match_tool_signature(text):
                should_remove = True
            elif (
                text
                and local in {"created", "modified", "lastPrinted"}
                and match_template_timestamp(text)
            ):
                should_remove = True
            elif identical_timestamps and local == "modified":
                should_remove = True

        if should_remove:
            modified = True
            actions.append(
                CleanAction(
                    layer=Layer.LAYER1_DOC_PROPS,
                    location=part,
                    field=field_name,
                    action="removed",
                    before=truncate_value(text) if text else "(empty)",
                    after="",
                )
            )
            continue

        # Preserve non-removed element cleanly under canonical root namespaces.
        copied = etree.SubElement(new_root, child.tag)
        for k, v in child.attrib.items():
            copied.set(k, v)
        copied.text = child.text

    # Apply explicit replacement fields in normalize mode.
    if profile == Profile.NORMALIZE and normalize_options is not None:
        replacements: list[tuple[str, str, str, str | None, bool]] = [
            (_DC_NS, "creator", "dc:creator", normalize_options.author, False),
            (
                _CP_NS,
                "lastModifiedBy",
                "cp:lastModifiedBy",
                normalize_options.last_modified_by or normalize_options.author,
                False,
            ),
            (_DCTERMS_NS, "created", "dcterms:created", normalize_options.created, True),
            (_DCTERMS_NS, "modified", "dcterms:modified", normalize_options.modified, True),
        ]
        for ns, local, label, new_val, is_dt in replacements:
            if new_val is None:
                continue
            old_val, changed = _upsert_core_elem(new_root, ns, local, new_val, is_w3cdtf=is_dt)
            if changed:
                modified = True
                actions.append(
                    CleanAction(
                        layer=Layer.LAYER1_DOC_PROPS,
                        location=part,
                        field=label,
                        action="replaced",
                        before=truncate_value(old_val) if old_val else "(absent)",
                        after=truncate_value(new_val),
                    )
                )

    if modified:
        pkg.set_xml(part, new_root)

    return actions


def _clean_app_xml(
    pkg: OpcPackage,
    profile: Profile,
    normalize_options: NormalizeOptions | None,
) -> list[CleanAction]:
    part = pkg.find_part_case_insensitive("docProps/app.xml")
    if not part:
        return []

    actions: list[CleanAction] = []
    root = pkg.read_xml(part)
    modified = False
    removed_app = False

    for child in list(root):
        if not isinstance(child.tag, str):
            continue
        local = etree.QName(child.tag).localname
        if local not in _APP_METADATA_FIELDS:
            continue
        text = (child.text or "").strip()
        if not text:
            continue

        should_remove = False
        if profile == Profile.STRICT:
            should_remove = True
        elif match_tool_signature(text):
            should_remove = True

        if should_remove:
            root.remove(child)
            modified = True
            if local == "Application":
                removed_app = True
            actions.append(
                CleanAction(
                    layer=Layer.LAYER1_DOC_PROPS,
                    location=part,
                    field=local,
                    action="removed",
                    before=truncate_value(text),
                    after="",
                )
            )

    # If Application was removed as a tool trace, also drop orphaned AppVersion.
    if removed_app and profile != Profile.STRICT:
        for child in list(root):
            if isinstance(child.tag, str) and etree.QName(child.tag).localname == "AppVersion":
                text = (child.text or "").strip()
                root.remove(child)
                modified = True
                actions.append(
                    CleanAction(
                        layer=Layer.LAYER1_DOC_PROPS,
                        location=part,
                        field="AppVersion",
                        action="removed",
                        before=truncate_value(text),
                        after="",
                    )
                )

    if profile == Profile.NORMALIZE and normalize_options and normalize_options.application:
        root_ns = etree.QName(root.tag).namespace or _EP_NS
        app_tag = f"{{{root_ns}}}Application"
        existing = root.find(app_tag)
        if existing is not None:
            old_val = (existing.text or "").strip()
            if old_val != normalize_options.application:
                existing.text = normalize_options.application
                modified = True
                actions.append(
                    CleanAction(
                        layer=Layer.LAYER1_DOC_PROPS,
                        location=part,
                        field="Application",
                        action="replaced",
                        before=truncate_value(old_val),
                        after=truncate_value(normalize_options.application),
                    )
                )
        else:
            elem = etree.SubElement(root, app_tag)
            elem.text = normalize_options.application
            modified = True
            actions.append(
                CleanAction(
                    layer=Layer.LAYER1_DOC_PROPS,
                    location=part,
                    field="Application",
                    action="replaced",
                    before="(absent)",
                    after=truncate_value(normalize_options.application),
                )
            )

    if modified:
        pkg.set_xml(part, root)

    return actions


def _clean_custom_props(pkg: OpcPackage, profile: Profile) -> list[CleanAction]:
    part = pkg.find_part_case_insensitive("docProps/custom.xml")
    if not part:
        return []

    actions: list[CleanAction] = []
    if profile == Profile.STRICT:
        pkg.remove_part(part)
        actions.append(
            CleanAction(
                layer=Layer.LAYER1_DOC_PROPS,
                location=part,
                field="docProps/custom.xml",
                action="removed",
                before="custom properties part",
                after="(part removed)",
            )
        )
        return actions

    root = pkg.read_xml(part)
    remaining = 0
    modified = False
    for prop in list(root):
        if not isinstance(prop.tag, str) or etree.QName(prop.tag).localname != "property":
            continue
        prop_name = prop.get("name", "(unnamed)")
        prop_val = "".join(prop.itertext()).strip()
        if match_tool_signature(f"{prop_name}={prop_val}"):
            root.remove(prop)
            modified = True
            actions.append(
                CleanAction(
                    layer=Layer.LAYER1_DOC_PROPS,
                    location=part,
                    field=f"custom:{prop_name}",
                    action="removed",
                    before=truncate_value(prop_val),
                    after="",
                )
            )
        else:
            remaining += 1

    if modified:
        if remaining == 0:
            pkg.remove_part(part)
        else:
            pkg.set_xml(part, root)

    return actions


def _clean_thumbnails(pkg: OpcPackage, profile: Profile) -> list[CleanAction]:
    actions: list[CleanAction] = []
    for part in list(pkg.list_parts()):
        if not part.lower().startswith("docprops/thumbnail"):
            continue
        if profile == Profile.STRICT:
            size = len(pkg.read_bytes(part))
            pkg.remove_part(part)
            actions.append(
                CleanAction(
                    layer=Layer.LAYER1_DOC_PROPS,
                    location=part,
                    field="thumbnail",
                    action="removed",
                    before=f"{size} bytes",
                    after="(part removed)",
                )
            )
        else:
            data = pkg.read_bytes(part)
            cleaned_bytes, img_actions = strip_image_metadata(
                data,
                part,
                profile=profile,
                layer_override=Layer.LAYER1_DOC_PROPS,
            )
            if img_actions:
                pkg.set_bytes(part, cleaned_bytes)
                actions.extend(img_actions)
    return actions


def clean_doc_props(
    pkg: OpcPackage,
    profile: Profile,
    *,
    normalize_options: NormalizeOptions | None = None,
) -> list[CleanAction]:
    """Run all Layer 1 cleaning operations against an OPC package."""
    actions: list[CleanAction] = []
    actions.extend(_clean_core_xml(pkg, profile, normalize_options))
    actions.extend(_clean_app_xml(pkg, profile, normalize_options))
    actions.extend(_clean_custom_props(pkg, profile))
    actions.extend(_clean_thumbnails(pkg, profile))
    return actions
