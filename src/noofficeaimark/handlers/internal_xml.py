"""Layer 3 handler: internal XML traces inspection and surgical cleaning."""

from __future__ import annotations

from lxml import etree

from noofficeaimark.models import (
    CleanAction,
    CleanOptions,
    Finding,
    Layer,
    OfficeType,
    Profile,
    Severity,
)
from noofficeaimark.opc.package import OpcPackage
from noofficeaimark.signatures import (
    KNOWN_EXCEL_TEMPLATE_CALC_IDS,
    KNOWN_TEMPLATE_DOC_IDS,
    KNOWN_TEMPLATE_RSID_ROOTS,
    is_prompt_like_alt_text,
    match_theme_tool_name,
    match_tool_signature,
    match_visible_ai_caption,
    truncate_value,
)

_ANONYMOUS_AUTHOR = "Author"

_WORD_BODY_XML_PREFIXES: tuple[str, ...] = (
    "word/document.xml",
    "word/header",
    "word/footer",
    "word/footnotes.xml",
    "word/endnotes.xml",
)

_WORD_COMMENT_PARTS: frozenset[str] = frozenset(
    {
        "word/comments.xml",
        "word/commentsextended.xml",
        "word/commentsids.xml",
        "word/commentsextensible.xml",
        "word/people.xml",
    }
)

_WORD_FORMAT_CHANGE_TAGS: frozenset[str] = frozenset(
    {
        "rPrChange",
        "pPrChange",
        "sectPrChange",
        "tblPrChange",
        "tblGridChange",
        "trPrChange",
        "tcPrChange",
        "numberingChange",
    }
)


def _is_word_body_xml(lower_part: str) -> bool:
    if not lower_part.endswith(".xml"):
        return False
    return any(lower_part.startswith(p) for p in _WORD_BODY_XML_PREFIXES)


def _is_xr_uid_attr(attr_key: str) -> bool:
    q = etree.QName(attr_key)
    return q.localname == "uid" and "revision" in (q.namespace or "").lower()


def _is_ppt_forensic_elem(tag: str) -> bool:
    q = etree.QName(tag)
    ns = (q.namespace or "").lower()
    return q.localname in {"creationId", "modId"} and (
        "powerpoint/2010/main" in ns
        or "drawing/2014/main" in ns
        or "presentationml/2010/main" in ns
        or "drawingml/2014/main" in ns
    )


# ---------------------------------------------------------------------------
# Inspection
# ---------------------------------------------------------------------------


def _inspect_themes(pkg: OpcPackage) -> list[Finding]:
    findings: list[Finding] = []
    for part in pkg.list_parts():
        lower = part.lower()
        if "/theme/" in lower and lower.endswith(".xml"):
            try:
                root = pkg.read_xml(part)
            except Exception:
                continue
            theme_name = root.get("name", "").strip()
            if not theme_name:
                continue
            tool_match = match_theme_tool_name(theme_name) or match_tool_signature(theme_name)
            if tool_match:
                findings.append(
                    Finding(
                        layer=Layer.LAYER3_INTERNAL_XML,
                        location=part,
                        field="a:theme/@name",
                        value=truncate_value(theme_name),
                        reason=f"Theme name leaks generator/AI tool ({tool_match})",
                        severity=Severity.HIGH,
                        ai_tool_signal=True,
                    )
                )
    return findings


def _inspect_xml_comments(pkg: OpcPackage) -> list[Finding]:
    findings: list[Finding] = []
    for part in pkg.list_parts():
        lower = part.lower()
        if not (lower.endswith(".xml") or lower.endswith(".rels")):
            continue
        raw = pkg.read_bytes(part)
        if b"<!--" not in raw:
            continue
        try:
            root = pkg.read_xml(part)
        except Exception:
            continue

        comments: list[str] = []
        prev = root.getprevious()
        while prev is not None:
            if isinstance(prev, etree._Comment):
                comments.append((prev.text or "").strip())
            prev = prev.getprevious()
        for node in root.iter():
            if isinstance(node, etree._Comment):
                comments.append((node.text or "").strip())
        nxt = root.getnext()
        while nxt is not None:
            if isinstance(nxt, etree._Comment):
                comments.append((nxt.text or "").strip())
            nxt = nxt.getnext()

        for text in comments:
            if not text:
                continue
            tool_match = match_tool_signature(text)
            findings.append(
                Finding(
                    layer=Layer.LAYER3_INTERNAL_XML,
                    location=part,
                    field="XML comment",
                    value=truncate_value(text),
                    reason=(
                        f"XML comment matches generator signature ({tool_match})"
                        if tool_match
                        else "XML comment present (Office apps normally omit XML comments)"
                    ),
                    severity=Severity.HIGH if tool_match else Severity.MEDIUM,
                    ai_tool_signal=True,
                )
            )
    return findings


def _inspect_alt_texts(pkg: OpcPackage) -> list[Finding]:
    findings: list[Finding] = []
    for part in pkg.list_parts():
        lower = part.lower()
        if not lower.endswith(".xml"):
            continue
        if not (
            lower.startswith("word/")
            or lower.startswith("ppt/slides/")
            or lower.startswith("xl/drawings/")
        ):
            continue
        raw = pkg.read_bytes(part)
        if b"descr=" not in raw and b"title=" not in raw:
            continue
        try:
            root = pkg.read_xml(part)
        except Exception:
            continue

        for elem in root.iter():
            if not isinstance(elem.tag, str):
                continue
            local = etree.QName(elem.tag).localname
            if local not in {"docPr", "cNvPr"}:
                continue
            for attr in ("descr", "title"):
                val = (elem.get(attr) or "").strip()
                if not val:
                    continue
                prompt_reason = is_prompt_like_alt_text(val)
                tool_match = match_tool_signature(val)
                if prompt_reason or tool_match:
                    findings.append(
                        Finding(
                            layer=Layer.LAYER3_INTERNAL_XML,
                            location=part,
                            field=f"{local}/@{attr}",
                            value=truncate_value(val),
                            reason=prompt_reason
                            or f"Generator/AI keyword in Alt Text ({tool_match})",
                            severity=Severity.HIGH,
                            ai_tool_signal=True,
                        )
                    )
    return findings


def _record_author(
    findings: list[Finding],
    part: str,
    field: str,
    author: str,
    seen: set[tuple[str, str, str]],
) -> None:
    cleaned = author.strip()
    if not cleaned or cleaned == _ANONYMOUS_AUTHOR:
        return
    key = (part, field, cleaned)
    if key in seen:
        return
    seen.add(key)
    tool_match = match_tool_signature(cleaned)
    findings.append(
        Finding(
            layer=Layer.LAYER3_INTERNAL_XML,
            location=part,
            field=field,
            value=truncate_value(cleaned),
            reason=(
                f"Author/reviewer matches generator signature ({tool_match})"
                if tool_match
                else "Comment/revision author metadata present"
            ),
            severity=Severity.HIGH if tool_match else Severity.MEDIUM,
            ai_tool_signal=bool(tool_match),
        )
    )


def _inspect_authors_and_revisions(pkg: OpcPackage) -> list[Finding]:
    findings: list[Finding] = []
    seen: set[tuple[str, str, str]] = set()

    for part in pkg.list_parts():
        lower = part.lower()
        if not lower.endswith(".xml"):
            continue

        if lower in {"word/comments.xml", "word/people.xml"} or _is_word_body_xml(lower):
            try:
                root = pkg.read_xml(part)
            except Exception:
                continue
            for elem in root.iter():
                if not isinstance(elem.tag, str):
                    continue
                local = etree.QName(elem.tag).localname
                if lower == "word/comments.xml" and local == "comment":
                    for k, v in elem.attrib.items():
                        if etree.QName(k).localname == "author":
                            _record_author(findings, part, "w:comment/@w:author", v, seen)
                elif lower == "word/people.xml" and local == "person":
                    for k, v in elem.attrib.items():
                        if etree.QName(k).localname == "author":
                            _record_author(findings, part, "w15:person/@w15:author", v, seen)
                elif _is_word_body_xml(lower) and (
                    local in {"ins", "del", "moveFrom", "moveTo"}
                    or local in _WORD_FORMAT_CHANGE_TAGS
                ):
                    for k, v in elem.attrib.items():
                        if etree.QName(k).localname == "author":
                            _record_author(findings, part, f"w:{local}/@w:author", v, seen)

        elif lower.startswith("xl/comments") or lower == "xl/persons/person.xml":
            try:
                root = pkg.read_xml(part)
            except Exception:
                continue
            for elem in root.iter():
                if not isinstance(elem.tag, str):
                    continue
                local = etree.QName(elem.tag).localname
                if lower.startswith("xl/comments") and local == "author" and elem.text:
                    _record_author(findings, part, "authors/author", elem.text, seen)
                elif lower == "xl/persons/person.xml" and local == "person":
                    name = elem.get("displayName", "")
                    if name:
                        _record_author(findings, part, "person/@displayName", name, seen)

        elif lower in {"ppt/commentauthors.xml", "ppt/authors.xml"}:
            try:
                root = pkg.read_xml(part)
            except Exception:
                continue
            for elem in root.iter():
                if not isinstance(elem.tag, str):
                    continue
                local = etree.QName(elem.tag).localname
                if local in {"cmAuthor", "author"}:
                    name = elem.get("name", "")
                    if name:
                        _record_author(findings, part, f"{local}/@name", name, seen)

    return findings


def _inspect_forensic_ids(pkg: OpcPackage) -> list[Finding]:
    findings: list[Finding] = []

    if pkg.office_type == OfficeType.DOCX:
        settings_part = pkg.find_part_case_insensitive("word/settings.xml")
        if settings_part:
            try:
                root = pkg.read_xml(settings_part)
                has_rsids = False
                for elem in root.iter():
                    if not isinstance(elem.tag, str):
                        continue
                    local = etree.QName(elem.tag).localname
                    if local == "rsids":
                        has_rsids = True
                    elif local == "rsidRoot":
                        for k, v in elem.attrib.items():
                            if etree.QName(k).localname == "val":
                                val_up = v.strip().upper()
                                if val_up in KNOWN_TEMPLATE_RSID_ROOTS:
                                    findings.append(
                                        Finding(
                                            layer=Layer.LAYER3_INTERNAL_XML,
                                            location=settings_part,
                                            field="w:rsidRoot",
                                            value=val_up,
                                            reason=KNOWN_TEMPLATE_RSID_ROOTS[val_up],
                                            severity=Severity.MEDIUM,
                                            ai_tool_signal=True,
                                            removable=True,
                                        )
                                    )
                    elif local == "docId":
                        for k, v in elem.attrib.items():
                            if etree.QName(k).localname == "val":
                                val_up = v.strip().upper()
                                if val_up in KNOWN_TEMPLATE_DOC_IDS:
                                    findings.append(
                                        Finding(
                                            layer=Layer.LAYER3_INTERNAL_XML,
                                            location=settings_part,
                                            field="w14:docId",
                                            value=val_up,
                                            reason=KNOWN_TEMPLATE_DOC_IDS[val_up],
                                            severity=Severity.MEDIUM,
                                            ai_tool_signal=True,
                                            removable=True,
                                        )
                                    )
                if not has_rsids:
                    findings.append(
                        Finding(
                            layer=Layer.LAYER3_INTERNAL_XML,
                            location=settings_part,
                            field="w:rsids",
                            value="(absent)",
                            reason="No Word revision session IDs (w:rsids) found; typical of programmatically generated DOCX",
                            severity=Severity.LOW,
                            ai_tool_signal=True,
                            removable=False,
                        )
                    )
            except Exception:
                pass

    elif pkg.office_type == OfficeType.XLSX:
        wb_part = pkg.find_part_case_insensitive("xl/workbook.xml")
        if wb_part:
            try:
                root = pkg.read_xml(wb_part)
                for elem in root.iter():
                    if not isinstance(elem.tag, str):
                        continue
                    if etree.QName(elem.tag).localname == "calcPr":
                        calc_id = (elem.get("calcId") or "").strip()
                        if calc_id in KNOWN_EXCEL_TEMPLATE_CALC_IDS:
                            findings.append(
                                Finding(
                                    layer=Layer.LAYER3_INTERNAL_XML,
                                    location=wb_part,
                                    field="calcPr/@calcId",
                                    value=calc_id,
                                    reason=KNOWN_EXCEL_TEMPLATE_CALC_IDS[calc_id],
                                    severity=Severity.MEDIUM,
                                    ai_tool_signal=True,
                                    removable=True,
                                )
                            )
            except Exception:
                pass

        # Report revision GUIDs (xr*:uid) as informational forensic IDs (removable via --strip-forensic-ids).
        uid_count = 0
        for part in pkg.list_parts():
            lower = part.lower()
            if not (lower == "xl/workbook.xml" or lower.startswith("xl/worksheets/")):
                continue
            if not lower.endswith(".xml"):
                continue
            raw = pkg.read_bytes(part)
            if b"uid=" not in raw:
                continue
            try:
                root = pkg.read_xml(part)
                for elem in root.iter():
                    if not isinstance(elem.tag, str):
                        continue
                    for k in elem.attrib:
                        if _is_xr_uid_attr(k):
                            uid_count += 1
            except Exception:
                continue
        if uid_count:
            findings.append(
                Finding(
                    layer=Layer.LAYER3_INTERNAL_XML,
                    location="xl/workbook.xml & worksheets",
                    field="xr:uid",
                    value=f"{uid_count} revision GUID(s)",
                    reason="Excel revision tracking GUIDs present (strip with --strip-forensic-ids)",
                    severity=Severity.LOW,
                    ai_tool_signal=False,
                    removable=False,
                )
            )

    elif pkg.office_type == OfficeType.PPTX:
        ppt_id_count = 0
        for part in pkg.list_parts():
            lower = part.lower()
            if not (lower == "ppt/presentation.xml" or lower.startswith("ppt/slides/slide")):
                continue
            if not lower.endswith(".xml"):
                continue
            raw = pkg.read_bytes(part)
            if b"creationId" not in raw and b"modId" not in raw:
                continue
            try:
                root = pkg.read_xml(part)
                for elem in root.iter():
                    if isinstance(elem.tag, str) and _is_ppt_forensic_elem(elem.tag):
                        ppt_id_count += 1
            except Exception:
                continue
        if ppt_id_count:
            findings.append(
                Finding(
                    layer=Layer.LAYER3_INTERNAL_XML,
                    location="ppt/presentation.xml & slides",
                    field="p14:creationId / modId",
                    value=f"{ppt_id_count} session ID(s)",
                    reason="PowerPoint creation/modification IDs present (strip with --strip-forensic-ids)",
                    severity=Severity.LOW,
                    ai_tool_signal=False,
                    removable=False,
                )
            )

    return findings


def _inspect_visible_captions(pkg: OpcPackage) -> list[Finding]:
    """Detect visible AI-generated captions as non-removable advisories."""
    findings: list[Finding] = []
    seen: set[tuple[str, str]] = set()

    for part in pkg.list_parts():
        lower = part.lower()
        if not (
            lower == "word/document.xml"
            or lower.startswith("ppt/slides/slide")
            or lower.startswith("ppt/notesslides/notesslide")
            or lower == "xl/sharedstrings.xml"
        ):
            continue
        if not lower.endswith(".xml"):
            continue
        try:
            root = pkg.read_xml(part)
        except Exception:
            continue

        container_tags = {"p", "si"}
        for elem in root.iter():
            if not isinstance(elem.tag, str):
                continue
            if etree.QName(elem.tag).localname not in container_tags:
                continue
            text = "".join(
                t.text or ""
                for t in elem.iter()
                if isinstance(t.tag, str) and etree.QName(t.tag).localname == "t"
            ).strip()
            if not text or len(text) > 200:
                continue
            matched = match_visible_ai_caption(text)
            if matched and (part, text) not in seen:
                seen.add((part, text))
                findings.append(
                    Finding(
                        layer=Layer.LAYER3_INTERNAL_XML,
                        location=part,
                        field="visible text caption",
                        value=truncate_value(text),
                        reason=(
                            f"Visible AI caption ('{matched}') detected in document body "
                            "(advisory only; edit manually if unintended)"
                        ),
                        severity=Severity.ADVISORY,
                        ai_tool_signal=True,
                        removable=False,
                    )
                )

    return findings


def inspect_internal_xml(pkg: OpcPackage) -> list[Finding]:
    """Run all Layer 3 internal XML inspections."""
    findings: list[Finding] = []
    findings.extend(_inspect_themes(pkg))
    findings.extend(_inspect_xml_comments(pkg))
    findings.extend(_inspect_alt_texts(pkg))
    findings.extend(_inspect_authors_and_revisions(pkg))
    findings.extend(_inspect_forensic_ids(pkg))
    findings.extend(_inspect_visible_captions(pkg))
    return findings


# ---------------------------------------------------------------------------
# Cleaning
# ---------------------------------------------------------------------------


def _clean_themes(pkg: OpcPackage) -> list[CleanAction]:
    actions: list[CleanAction] = []
    for part in list(pkg.list_parts()):
        lower = part.lower()
        if "/theme/" in lower and lower.endswith(".xml"):
            try:
                root = pkg.read_xml(part)
            except Exception:
                continue
            theme_name = (root.get("name") or "").strip()
            if not theme_name:
                continue
            if match_theme_tool_name(theme_name) or match_tool_signature(theme_name):
                root.set("name", "Office Theme")
                pkg.set_xml(part, root)
                actions.append(
                    CleanAction(
                        layer=Layer.LAYER3_INTERNAL_XML,
                        location=part,
                        field="a:theme/@name",
                        action="replaced",
                        before=truncate_value(theme_name),
                        after="Office Theme",
                    )
                )
    return actions


def _clean_xml_comments(pkg: OpcPackage) -> list[CleanAction]:
    actions: list[CleanAction] = []
    for part in list(pkg.list_parts()):
        lower = part.lower()
        if not (lower.endswith(".xml") or lower.endswith(".rels")):
            continue
        raw = pkg.read_bytes(part)
        if b"<!--" not in raw:
            continue
        try:
            root = pkg.read_xml(part)
        except Exception:
            continue

        removed_texts: list[str] = []
        prev = root.getprevious()
        while prev is not None:
            if isinstance(prev, etree._Comment):
                removed_texts.append((prev.text or "").strip())
            prev = prev.getprevious()
        nxt = root.getnext()
        while nxt is not None:
            if isinstance(nxt, etree._Comment):
                removed_texts.append((nxt.text or "").strip())
            nxt = nxt.getnext()

        for node in list(root.iter()):
            if isinstance(node, etree._Comment):
                removed_texts.append((node.text or "").strip())
                parent = node.getparent()
                if parent is not None:
                    parent.remove(node)

        if removed_texts:
            pkg.set_xml(part, root)
            for text in removed_texts:
                if not text:
                    continue
                actions.append(
                    CleanAction(
                        layer=Layer.LAYER3_INTERNAL_XML,
                        location=part,
                        field="XML comment",
                        action="removed",
                        before=truncate_value(text),
                        after="",
                    )
                )
    return actions


def _clean_alt_texts(pkg: OpcPackage) -> list[CleanAction]:
    actions: list[CleanAction] = []
    for part in list(pkg.list_parts()):
        lower = part.lower()
        if not lower.endswith(".xml"):
            continue
        if not (
            lower.startswith("word/")
            or lower.startswith("ppt/slides/")
            or lower.startswith("xl/drawings/")
        ):
            continue
        raw = pkg.read_bytes(part)
        if b"descr=" not in raw and b"title=" not in raw:
            continue
        try:
            root = pkg.read_xml(part)
        except Exception:
            continue

        modified = False
        for elem in root.iter():
            if not isinstance(elem.tag, str):
                continue
            local = etree.QName(elem.tag).localname
            if local not in {"docPr", "cNvPr"}:
                continue
            for attr in ("descr", "title"):
                val = (elem.get(attr) or "").strip()
                if not val:
                    continue
                if is_prompt_like_alt_text(val) or match_tool_signature(val):
                    del elem.attrib[attr]
                    modified = True
                    actions.append(
                        CleanAction(
                            layer=Layer.LAYER3_INTERNAL_XML,
                            location=part,
                            field=f"{local}/@{attr}",
                            action="removed",
                            before=truncate_value(val),
                            after="",
                        )
                    )
        if modified:
            pkg.set_xml(part, root)
    return actions


def _strip_all_comments(pkg: OpcPackage) -> list[CleanAction]:
    """Completely remove comments, comment author lists, and inline Word comment markers."""
    actions: list[CleanAction] = []

    # 1. Remove comment & author parts across DOCX, XLSX, PPTX
    for part in list(pkg.list_parts()):
        lower = part.lower()
        is_comment_part = (
            lower in _WORD_COMMENT_PARTS
            or (lower.startswith("xl/comments") and lower.endswith(".xml"))
            or (lower.startswith("xl/threadedcomments/") and lower.endswith(".xml"))
            or lower == "xl/persons/person.xml"
            or (lower.startswith("ppt/comments/") and lower.endswith(".xml"))
            or lower in {"ppt/commentauthors.xml", "ppt/authors.xml"}
        )
        if is_comment_part:
            pkg.remove_part(part)
            actions.append(
                CleanAction(
                    layer=Layer.LAYER3_INTERNAL_XML,
                    location=part,
                    field="comments part",
                    action="removed",
                    before=part,
                    after="(part removed)",
                )
            )

    # 2. Remove inline Word comment markers (commentRangeStart/End/Reference) from body XML
    if pkg.office_type == OfficeType.DOCX:
        for part in list(pkg.list_parts()):
            lower = part.lower()
            if not _is_word_body_xml(lower):
                continue
            raw = pkg.read_bytes(part)
            if b"commentRange" not in raw and b"commentReference" not in raw:
                continue
            try:
                root = pkg.read_xml(part)
            except Exception:
                continue

            removed_markers = 0
            for elem in list(root.iter()):
                if not isinstance(elem.tag, str):
                    continue
                local = etree.QName(elem.tag).localname
                if local in {"commentRangeStart", "commentRangeEnd"}:
                    parent = elem.getparent()
                    if parent is not None:
                        parent.remove(elem)
                        removed_markers += 1
                elif local == "commentReference":
                    run = elem.getparent()
                    if run is not None:
                        run.remove(elem)
                        removed_markers += 1
                        # Drop now-empty wrapper <w:r> if it only held <w:rPr> / commentReference.
                        if isinstance(run.tag, str) and etree.QName(run.tag).localname == "r":
                            remaining_content = [
                                c
                                for c in run
                                if isinstance(c.tag, str) and etree.QName(c.tag).localname != "rPr"
                            ]
                            if not remaining_content and run.getparent() is not None:
                                run.getparent().remove(run)

            if removed_markers:
                pkg.set_xml(part, root)
                actions.append(
                    CleanAction(
                        layer=Layer.LAYER3_INTERNAL_XML,
                        location=part,
                        field="w:comment markers",
                        action="removed",
                        before=f"{removed_markers} inline comment marker(s)",
                        after="",
                    )
                )

    return actions


def _accept_word_revisions(pkg: OpcPackage) -> list[CleanAction]:
    """Accept Word tracked changes (unwrap w:ins/w:moveTo, drop w:del/w:moveFrom & *PrChange)."""
    if pkg.office_type != OfficeType.DOCX:
        return []

    actions: list[CleanAction] = []
    for part in list(pkg.list_parts()):
        lower = part.lower()
        if not _is_word_body_xml(lower):
            continue
        try:
            root = pkg.read_xml(part)
        except Exception:
            continue

        accepted_ins = 0
        dropped_del = 0
        dropped_fmt = 0

        # Process bottom-up by reversing iter() so nested revision wrappers unwrap cleanly.
        for elem in reversed(list(root.iter())):
            if not isinstance(elem.tag, str):
                continue
            local = etree.QName(elem.tag).localname
            parent = elem.getparent()
            if parent is None:
                continue

            if local in {"del", "moveFrom"}:
                parent.remove(elem)
                dropped_del += 1
            elif local in {"ins", "moveTo"}:
                idx = list(parent).index(elem)
                for offset, child in enumerate(list(elem)):
                    parent.insert(idx + offset, child)
                parent.remove(elem)
                accepted_ins += 1
            elif local in _WORD_FORMAT_CHANGE_TAGS:
                parent.remove(elem)
                dropped_fmt += 1

        if accepted_ins or dropped_del or dropped_fmt:
            pkg.set_xml(part, root)
            summary = []
            if accepted_ins:
                summary.append(f"{accepted_ins} insertion(s) accepted")
            if dropped_del:
                summary.append(f"{dropped_del} deletion(s) removed")
            if dropped_fmt:
                summary.append(f"{dropped_fmt} format-change record(s) removed")
            actions.append(
                CleanAction(
                    layer=Layer.LAYER3_INTERNAL_XML,
                    location=part,
                    field="tracked changes",
                    action="accepted",
                    before=", ".join(summary),
                    after="clean body XML",
                )
            )

    return actions


def _should_anonymize_author(author: str, profile: Profile) -> bool:
    cleaned = author.strip()
    if not cleaned:
        return False
    if profile == Profile.STRICT:
        return cleaned != _ANONYMOUS_AUTHOR
    return bool(match_tool_signature(cleaned))


def _clean_authors_and_revisions(pkg: OpcPackage, profile: Profile) -> list[CleanAction]:
    actions: list[CleanAction] = []
    for part in list(pkg.list_parts()):
        lower = part.lower()
        if not lower.endswith(".xml"):
            continue

        if lower in {"word/comments.xml", "word/people.xml"} or _is_word_body_xml(lower):
            try:
                root = pkg.read_xml(part)
            except Exception:
                continue
            modified = False
            for elem in root.iter():
                if not isinstance(elem.tag, str):
                    continue
                local = etree.QName(elem.tag).localname
                target_tag = (
                    (lower == "word/comments.xml" and local == "comment")
                    or (lower == "word/people.xml" and local == "person")
                    or (
                        _is_word_body_xml(lower)
                        and (
                            local in {"ins", "del", "moveFrom", "moveTo"}
                            or local in _WORD_FORMAT_CHANGE_TAGS
                        )
                    )
                )
                if not target_tag:
                    continue
                for k, v in list(elem.attrib.items()):
                    if etree.QName(k).localname == "author" and _should_anonymize_author(
                        v, profile
                    ):
                        elem.set(k, _ANONYMOUS_AUTHOR)
                        modified = True
                        actions.append(
                            CleanAction(
                                layer=Layer.LAYER3_INTERNAL_XML,
                                location=part,
                                field=f"{local}/@author",
                                action="replaced",
                                before=truncate_value(v),
                                after=_ANONYMOUS_AUTHOR,
                            )
                        )
            if modified:
                pkg.set_xml(part, root)

        elif lower.startswith("xl/comments") or lower == "xl/persons/person.xml":
            try:
                root = pkg.read_xml(part)
            except Exception:
                continue
            modified = False
            for elem in root.iter():
                if not isinstance(elem.tag, str):
                    continue
                local = etree.QName(elem.tag).localname
                if (
                    lower.startswith("xl/comments")
                    and local == "author"
                    and elem.text
                    and _should_anonymize_author(elem.text, profile)
                ):
                    old_val = elem.text
                    elem.text = _ANONYMOUS_AUTHOR
                    modified = True
                    actions.append(
                        CleanAction(
                            layer=Layer.LAYER3_INTERNAL_XML,
                            location=part,
                            field="authors/author",
                            action="replaced",
                            before=truncate_value(old_val),
                            after=_ANONYMOUS_AUTHOR,
                        )
                    )
                elif lower == "xl/persons/person.xml" and local == "person":
                    name = elem.get("displayName", "")
                    if _should_anonymize_author(name, profile):
                        elem.set("displayName", _ANONYMOUS_AUTHOR)
                        modified = True
                        actions.append(
                            CleanAction(
                                layer=Layer.LAYER3_INTERNAL_XML,
                                location=part,
                                field="person/@displayName",
                                action="replaced",
                                before=truncate_value(name),
                                after=_ANONYMOUS_AUTHOR,
                            )
                        )
            if modified:
                pkg.set_xml(part, root)

        elif lower in {"ppt/commentauthors.xml", "ppt/authors.xml"}:
            try:
                root = pkg.read_xml(part)
            except Exception:
                continue
            modified = False
            for elem in root.iter():
                if not isinstance(elem.tag, str):
                    continue
                local = etree.QName(elem.tag).localname
                if local in {"cmAuthor", "author"}:
                    name = elem.get("name", "")
                    if _should_anonymize_author(name, profile):
                        elem.set("name", _ANONYMOUS_AUTHOR)
                        modified = True
                        actions.append(
                            CleanAction(
                                layer=Layer.LAYER3_INTERNAL_XML,
                                location=part,
                                field=f"{local}/@name",
                                action="replaced",
                                before=truncate_value(name),
                                after=_ANONYMOUS_AUTHOR,
                            )
                        )
            if modified:
                pkg.set_xml(part, root)

    return actions


def _clean_forensic_ids(pkg: OpcPackage, *, strip_all: bool = False) -> list[CleanAction]:
    actions: list[CleanAction] = []

    if pkg.office_type == OfficeType.DOCX:
        settings_part = pkg.find_part_case_insensitive("word/settings.xml")
        if settings_part:
            try:
                root = pkg.read_xml(settings_part)
                modified = False
                for elem in list(root.iter()):
                    if not isinstance(elem.tag, str):
                        continue
                    local = etree.QName(elem.tag).localname
                    parent = elem.getparent()
                    if parent is None:
                        continue
                    if strip_all and local in {"rsids", "docId"}:
                        parent.remove(elem)
                        modified = True
                        actions.append(
                            CleanAction(
                                layer=Layer.LAYER3_INTERNAL_XML,
                                location=settings_part,
                                field=f"w:{local}" if local == "rsids" else "w14:docId",
                                action="removed",
                                before=f"<{local}>",
                                after="",
                            )
                        )
                    elif local == "rsidRoot":
                        for k, v in elem.attrib.items():
                            if etree.QName(k).localname == "val":
                                val_up = v.strip().upper()
                                if val_up in KNOWN_TEMPLATE_RSID_ROOTS:
                                    parent.remove(elem)
                                    modified = True
                                    actions.append(
                                        CleanAction(
                                            layer=Layer.LAYER3_INTERNAL_XML,
                                            location=settings_part,
                                            field="w:rsidRoot",
                                            action="removed",
                                            before=val_up,
                                            after="",
                                        )
                                    )
                    elif local == "docId":
                        for k, v in elem.attrib.items():
                            if etree.QName(k).localname == "val":
                                val_up = v.strip().upper()
                                if val_up in KNOWN_TEMPLATE_DOC_IDS:
                                    parent.remove(elem)
                                    modified = True
                                    actions.append(
                                        CleanAction(
                                            layer=Layer.LAYER3_INTERNAL_XML,
                                            location=settings_part,
                                            field="w14:docId",
                                            action="removed",
                                            before=val_up,
                                            after="",
                                        )
                                    )
                if modified:
                    pkg.set_xml(settings_part, root)
            except Exception:
                pass

        if strip_all:
            for part in list(pkg.list_parts()):
                lower = part.lower()
                if not (lower.startswith("word/") and lower.endswith(".xml")):
                    continue
                raw = pkg.read_bytes(part)
                if b"rsid" not in raw and b"paraId" not in raw and b"textId" not in raw:
                    continue
                try:
                    root = pkg.read_xml(part)
                except Exception:
                    continue
                removed_attrs = 0
                for elem in root.iter():
                    if not isinstance(elem.tag, str):
                        continue
                    for k in list(elem.attrib):
                        local_attr = etree.QName(k).localname
                        if local_attr.startswith("rsid") or local_attr in {"paraId", "textId"}:
                            del elem.attrib[k]
                            removed_attrs += 1
                if removed_attrs:
                    pkg.set_xml(part, root)
                    actions.append(
                        CleanAction(
                            layer=Layer.LAYER3_INTERNAL_XML,
                            location=part,
                            field="w:rsid* / w14:paraId",
                            action="removed",
                            before=f"{removed_attrs} forensic attribute(s)",
                            after="",
                        )
                    )

    elif pkg.office_type == OfficeType.XLSX:
        wb_part = pkg.find_part_case_insensitive("xl/workbook.xml")
        if wb_part:
            try:
                root = pkg.read_xml(wb_part)
                modified = False
                for elem in root.iter():
                    if not isinstance(elem.tag, str):
                        continue
                    if etree.QName(elem.tag).localname == "calcPr":
                        calc_id = (elem.get("calcId") or "").strip()
                        if calc_id and (strip_all or calc_id in KNOWN_EXCEL_TEMPLATE_CALC_IDS):
                            del elem.attrib["calcId"]
                            modified = True
                            actions.append(
                                CleanAction(
                                    layer=Layer.LAYER3_INTERNAL_XML,
                                    location=wb_part,
                                    field="calcPr/@calcId",
                                    action="removed",
                                    before=calc_id,
                                    after="",
                                )
                            )
                if modified:
                    pkg.set_xml(wb_part, root)
            except Exception:
                pass

        if strip_all:
            for part in list(pkg.list_parts()):
                lower = part.lower()
                if not (lower == "xl/workbook.xml" or lower.startswith("xl/worksheets/")):
                    continue
                if not lower.endswith(".xml"):
                    continue
                raw = pkg.read_bytes(part)
                if b"uid=" not in raw:
                    continue
                try:
                    root = pkg.read_xml(part)
                except Exception:
                    continue
                removed_uids = 0
                for elem in root.iter():
                    if not isinstance(elem.tag, str):
                        continue
                    for k in list(elem.attrib):
                        if _is_xr_uid_attr(k):
                            del elem.attrib[k]
                            removed_uids += 1
                if removed_uids:
                    pkg.set_xml(part, root)
                    actions.append(
                        CleanAction(
                            layer=Layer.LAYER3_INTERNAL_XML,
                            location=part,
                            field="xr:uid",
                            action="removed",
                            before=f"{removed_uids} revision GUID(s)",
                            after="",
                        )
                    )

    elif pkg.office_type == OfficeType.PPTX and strip_all:
        for part in list(pkg.list_parts()):
            lower = part.lower()
            if not (lower == "ppt/presentation.xml" or lower.startswith("ppt/slides/slide")):
                continue
            if not lower.endswith(".xml"):
                continue
            raw = pkg.read_bytes(part)
            if b"creationId" not in raw and b"modId" not in raw:
                continue
            try:
                root = pkg.read_xml(part)
            except Exception:
                continue
            removed_ids = 0
            for elem in list(root.iter()):
                if isinstance(elem.tag, str) and _is_ppt_forensic_elem(elem.tag):
                    parent = elem.getparent()
                    if parent is not None:
                        parent.remove(elem)
                        removed_ids += 1
            if removed_ids:
                pkg.set_xml(part, root)
                actions.append(
                    CleanAction(
                        layer=Layer.LAYER3_INTERNAL_XML,
                        location=part,
                        field="p14:creationId / modId",
                        action="removed",
                        before=f"{removed_ids} session ID(s)",
                        after="",
                    )
                )

    return actions


def clean_internal_xml(
    pkg: OpcPackage,
    profile: Profile,
    *,
    options: CleanOptions | None = None,
) -> list[CleanAction]:
    """Run all Layer 3 internal XML cleaning operations."""
    opts = options or CleanOptions()
    actions: list[CleanAction] = []
    actions.extend(_clean_themes(pkg))
    actions.extend(_clean_xml_comments(pkg))
    actions.extend(_clean_alt_texts(pkg))
    if opts.strip_comments:
        actions.extend(_strip_all_comments(pkg))
    if opts.accept_revisions:
        actions.extend(_accept_word_revisions(pkg))
    actions.extend(_clean_authors_and_revisions(pkg, profile))
    actions.extend(_clean_forensic_ids(pkg, strip_all=opts.strip_forensic_ids))
    return actions
