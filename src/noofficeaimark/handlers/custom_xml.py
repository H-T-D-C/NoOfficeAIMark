"""Layer 2 handler: customXml/* parts inspection, classification, and selective removal."""

from __future__ import annotations

from lxml import etree

from noofficeaimark.models import CleanAction, CleanOptions, Finding, Layer, Profile, Severity
from noofficeaimark.opc.package import OpcPackage, companion_rels_path, resolve_rel_target
from noofficeaimark.signatures import (
    STANDARD_CUSTOM_XML_NAMESPACE_PREFIXES,
    match_tool_signature,
    truncate_value,
)


def _is_standard_namespace(ns: str | None) -> bool:
    if not ns:
        return False
    return any(ns.startswith(prefix) for prefix in STANDARD_CUSTOM_XML_NAMESPACE_PREFIXES)


def _is_preserved_by_user(ns: str | None, extra_prefixes: tuple[str, ...]) -> bool:
    if not ns or not extra_prefixes:
        return False
    return any(ns.startswith(prefix) for prefix in extra_prefixes)


def _classify_custom_xml_part(pkg: OpcPackage, part: str) -> tuple[str, str, str | None]:
    """Return (root_label, namespace, matched_tool_or_None)."""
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
    return root_label, ns, match_tool_signature(full_text)


def inspect_custom_xml(pkg: OpcPackage) -> list[Finding]:
    """Inspect customXml/item*.xml parts and classify standard vs tool/unknown XML."""
    findings: list[Finding] = []
    for part in pkg.list_parts():
        lower = part.lower()
        if not lower.startswith("customxml/") or not lower.endswith(".xml"):
            continue
        if "/_rels/" in lower or "itemprops" in lower:
            continue

        root_label, ns, tool_match = _classify_custom_xml_part(pkg, part)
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
                    reason="Standard Microsoft Office customXml part (e.g. bibliography/cover page/MIP label)",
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


def _find_linked_item_props(pkg: OpcPackage, item_part: str) -> list[str]:
    """Find associated itemPropsN.xml targets referenced by a customXml item's .rels."""
    rels_part = pkg.find_part_case_insensitive(companion_rels_path(item_part))
    if not rels_part:
        return []
    targets: list[str] = []
    try:
        rels_root = pkg.read_xml(rels_part)
        for rel in rels_root:
            if not isinstance(rel.tag, str) or etree.QName(rel.tag).localname != "Relationship":
                continue
            target = (rel.get("Target") or "").strip()
            if not target:
                continue
            resolved = resolve_rel_target(rels_part, target)
            actual = pkg.find_part_case_insensitive(resolved)
            if actual and "itemprops" in actual.lower():
                targets.append(actual)
    except Exception:
        pass
    return targets


def clean_custom_xml(
    pkg: OpcPackage,
    profile: Profile,
    *,
    options: CleanOptions | None = None,
) -> list[CleanAction]:
    """Selectively remove customXml parts while honoring standard and user whitelists."""
    opts = options or CleanOptions()
    actions: list[CleanAction] = []

    for part in list(pkg.list_parts()):
        lower = part.lower()
        if not lower.startswith("customxml/") or not lower.endswith(".xml"):
            continue
        if "/_rels/" in lower or "itemprops" in lower:
            continue

        root_label, ns, tool_match = _classify_custom_xml_part(pkg, part)

        if _is_preserved_by_user(ns, opts.preserve_custom_xml_namespaces):
            continue

        should_remove = False
        if opts.strip_all_custom_xml:
            should_remove = True
        elif tool_match:
            should_remove = True
        elif profile == Profile.STRICT and not _is_standard_namespace(ns):
            should_remove = True

        if should_remove:
            linked_props = _find_linked_item_props(pkg, part)
            pkg.remove_part(part)
            for props_part in linked_props:
                pkg.remove_part(props_part)
            actions.append(
                CleanAction(
                    layer=Layer.LAYER2_PROVENANCE,
                    location=part,
                    field="customXml",
                    action="removed",
                    before=truncate_value(root_label),
                    after="(part removed)",
                )
            )

    return actions
