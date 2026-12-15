"""Layer 5 handler: ZIP container-level metadata inspection."""

from __future__ import annotations

import struct

from noofficeaimark.models import Finding, Layer, Severity
from noofficeaimark.opc.package import OpcPackage
from noofficeaimark.signatures import truncate_value

# ZIP extra field header IDs that expose Unix/OS environment metadata.
_UNIX_EXTRA_IDS: dict[int, str] = {
    0x5455: "UT (Extended Timestamp)",
    0x7875: "ux (Info-ZIP Unix UID/GID)",
    0x5855: "UX (Info-ZIP Unix)",
    0x7855: "Ux (Info-ZIP Unix)",
}


def _parse_extra_fields(extra: bytes) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    pos = 0
    total = len(extra)
    while pos + 4 <= total:
        header_id, size = struct.unpack("<HH", extra[pos : pos + 4])
        payload = extra[pos + 4 : pos + 4 + size]
        pos += 4 + size
        if header_id in _UNIX_EXTRA_IDS:
            detail = _UNIX_EXTRA_IDS[header_id]
            if header_id == 0x7875 and len(payload) >= 3:
                # Format: version(1), uid_size(1), uid(uid_size), gid_size(1), gid(gid_size)
                try:
                    uid_len = payload[1]
                    uid = int.from_bytes(payload[2 : 2 + uid_len], "little")
                    gid_pos = 2 + uid_len
                    gid_len = payload[gid_pos]
                    gid = int.from_bytes(payload[gid_pos + 1 : gid_pos + 1 + gid_len], "little")
                    detail = f"ux (UID={uid}, GID={gid})"
                except Exception:
                    pass
            found.append((header_id, detail))
    return found


def inspect_zip_container(pkg: OpcPackage) -> list[Finding]:
    """Inspect ZIP-level headers: create_system, extra fields, template timestamps, archive comment."""
    findings: list[Finding] = []
    infos = pkg.list_infos()
    if not infos:
        return findings

    unix_entries: list[str] = []
    extra_details: dict[str, int] = {}
    template_dt_entries: dict[str, int] = {}

    for info in infos:
        # create_system: 0 = MS-DOS/Windows (standard MS Office), 3 = Unix (Linux/macOS sandbox)
        if info.create_system == 3:
            unix_entries.append(info.filename)

        if info.extra:
            for _, detail in _parse_extra_fields(info.extra):
                extra_details[detail] = extra_details.get(detail, 0) + 1

        y, m, d, hh, mm, ss = info.date_time
        if (y, m, d) == (1980, 1, 1):
            key = f"1980-01-01 {hh:02d}:{mm:02d}:{ss:02d} (ZIP epoch)"
            template_dt_entries[key] = template_dt_entries.get(key, 0) + 1
        elif (y, m, d) == (2013, 12, 23):
            key = "2013-12-23 (python-docx template date)"
            template_dt_entries[key] = template_dt_entries.get(key, 0) + 1
        elif (y, m) == (2013, 1):
            key = f"2013-01-{d:02d} (python-pptx template date)"
            template_dt_entries[key] = template_dt_entries.get(key, 0) + 1

    if unix_entries:
        findings.append(
            Finding(
                layer=Layer.LAYER5_ZIP_CONTAINER,
                location="(ZIP container)",
                field="create_system",
                value=f"Unix (3) on {len(unix_entries)}/{len(infos)} entries",
                reason="ZIP entries carry Unix create_system flag (typical of Linux AI sandboxes / scripts)",
                severity=Severity.MEDIUM,
                ai_tool_signal=True,
            )
        )

    if extra_details:
        summary = ", ".join(f"{k} x{v}" for k, v in sorted(extra_details.items()))
        findings.append(
            Finding(
                layer=Layer.LAYER5_ZIP_CONTAINER,
                location="(ZIP container)",
                field="extra_fields",
                value=truncate_value(summary),
                reason="ZIP Unix extra fields expose OS timestamps or UID/GID",
                severity=Severity.MEDIUM,
                ai_tool_signal=True,
            )
        )

    for dt_label, count in sorted(template_dt_entries.items()):
        findings.append(
            Finding(
                layer=Layer.LAYER5_ZIP_CONTAINER,
                location="(ZIP container)",
                field="entry date_time",
                value=f"{dt_label} on {count} entries",
                reason="Hardcoded library/epoch ZIP entry timestamp detected",
                severity=Severity.MEDIUM,
                ai_tool_signal=True,
            )
        )

    if pkg.archive_comment:
        comment_str = pkg.archive_comment.decode("utf-8", errors="ignore").strip()
        findings.append(
            Finding(
                layer=Layer.LAYER5_ZIP_CONTAINER,
                location="(ZIP container)",
                field="archive comment",
                value=truncate_value(comment_str) or f"{len(pkg.archive_comment)} bytes",
                reason="ZIP archive trailing comment present",
                severity=Severity.MEDIUM,
                ai_tool_signal=True,
            )
        )

    return findings
