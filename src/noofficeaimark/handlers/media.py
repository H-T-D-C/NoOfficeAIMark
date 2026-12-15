"""Layer 4 handler: lossless binary inspection of embedded media (PNG, JPEG, WebP, SVG)."""

from __future__ import annotations

import struct
import zlib

from lxml import etree

from noofficeaimark.models import Finding, Layer, Severity
from noofficeaimark.opc.package import OpcPackage
from noofficeaimark.opc.security import safe_parse_xml
from noofficeaimark.signatures import IMAGE_AI_METADATA_RE, truncate_value

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_JPEG_MAGIC = b"\xff\xd8"
_MAX_ZTXT_DECOMPRESS = 512 * 1024  # 512 KiB safety cap


def _decode_preview(data: bytes) -> str:
    text = data.decode("utf-8", errors="ignore")
    printable = "".join(ch if ch.isprintable() or ch in "\t\n\r" else " " for ch in text)
    return truncate_value(printable)


def _inspect_png(data: bytes, location: str, layer: Layer) -> list[Finding]:
    findings: list[Finding] = []
    pos = 8
    total = len(data)
    while pos + 12 <= total:
        length, chunk_type = struct.unpack(">I4s", data[pos : pos + 8])
        data_start = pos + 8
        data_end = data_start + length
        if data_end + 4 > total:
            break
        payload = data[data_start:data_end]
        pos = data_end + 4

        if chunk_type == b"caBX":
            preview = _decode_preview(payload)
            findings.append(
                Finding(
                    layer=layer,
                    location=location,
                    field="PNG caBX (C2PA)",
                    value=preview or f"{length} bytes",
                    reason="Embedded C2PA Content Credentials box in PNG image",
                    severity=Severity.HIGH,
                    ai_tool_signal=True,
                )
            )
        elif chunk_type in {b"tEXt", b"iTXt", b"zTXt"}:
            decoded = ""
            if chunk_type == b"tEXt":
                key, _, val = payload.partition(b"\x00")
                decoded = f"{key.decode('latin-1', errors='ignore')}: {val.decode('latin-1', errors='ignore')}"
            elif chunk_type == b"zTXt":
                key, _, rest = payload.partition(b"\x00")
                if len(rest) >= 2:
                    try:
                        decompressed = zlib.decompressobj().decompress(
                            rest[1:], _MAX_ZTXT_DECOMPRESS
                        )
                        val_str = decompressed.decode("latin-1", errors="ignore")
                    except Exception:
                        val_str = f"({len(rest) - 1} compressed bytes)"
                else:
                    val_str = ""
                decoded = f"{key.decode('latin-1', errors='ignore')}: {val_str}"
            else:  # iTXt
                key, _, rest = payload.partition(b"\x00")
                key_s = key.decode("latin-1", errors="ignore")
                val_s = _decode_preview(rest)
                decoded = f"{key_s}: {val_s}"

            ai_match = IMAGE_AI_METADATA_RE.search(decoded)
            findings.append(
                Finding(
                    layer=layer,
                    location=location,
                    field=f"PNG {chunk_type.decode('ascii')}",
                    value=truncate_value(decoded),
                    reason=(
                        f"PNG text chunk contains AI/generator metadata ('{ai_match.group(0)}')"
                        if ai_match
                        else "PNG text metadata chunk present"
                    ),
                    severity=Severity.HIGH if ai_match else Severity.MEDIUM,
                    ai_tool_signal=bool(ai_match),
                )
            )
        elif chunk_type == b"eXIf":
            preview = _decode_preview(payload)
            ai_match = IMAGE_AI_METADATA_RE.search(preview)
            findings.append(
                Finding(
                    layer=layer,
                    location=location,
                    field="PNG eXIf",
                    value=preview or f"{length} bytes",
                    reason=(
                        f"PNG EXIF contains AI/generator metadata ('{ai_match.group(0)}')"
                        if ai_match
                        else "EXIF metadata present in PNG image"
                    ),
                    severity=Severity.HIGH if ai_match else Severity.MEDIUM,
                    ai_tool_signal=bool(ai_match),
                )
            )
        elif chunk_type == b"tIME":
            findings.append(
                Finding(
                    layer=layer,
                    location=location,
                    field="PNG tIME",
                    value=f"{length} bytes",
                    reason="PNG last-modification timestamp chunk present",
                    severity=Severity.LOW,
                    ai_tool_signal=False,
                )
            )
        elif chunk_type == b"IEND":
            break

    return findings


def _inspect_jpeg(data: bytes, location: str, layer: Layer) -> list[Finding]:
    findings: list[Finding] = []
    pos = 2
    total = len(data)
    while pos + 2 <= total:
        if data[pos] != 0xFF:
            break
        while pos < total and data[pos] == 0xFF:
            pos += 1
        if pos >= total:
            break
        marker = data[pos]
        pos += 1

        # EOI or SOS terminates header metadata scanning.
        if marker in {0xD9, 0xDA}:
            break
        # Standalone markers without length payload.
        if marker == 0x01 or 0xD0 <= marker <= 0xD8:
            continue
        if pos + 2 > total:
            break
        seg_len = struct.unpack(">H", data[pos : pos + 2])[0]
        if seg_len < 2 or pos + seg_len > total:
            break
        payload = data[pos + 2 : pos + seg_len]
        pos += seg_len

        if marker == 0xEB:  # APP11 (JUMBF / C2PA)
            preview = _decode_preview(payload)
            is_c2pa = (
                b"jumb" in payload.lower()
                or b"c2pa" in payload.lower()
                or bool(IMAGE_AI_METADATA_RE.search(preview))
            )
            findings.append(
                Finding(
                    layer=layer,
                    location=location,
                    field="JPEG APP11 (JUMBF/C2PA)" if is_c2pa else "JPEG APP11",
                    value=preview or f"{len(payload)} bytes",
                    reason=(
                        "Embedded C2PA / JUMBF Content Credentials in JPEG image"
                        if is_c2pa
                        else "JPEG APP11 extended metadata segment present"
                    ),
                    severity=Severity.HIGH if is_c2pa else Severity.MEDIUM,
                    ai_tool_signal=is_c2pa,
                )
            )
        elif marker == 0xE1:  # APP1 (EXIF or XMP)
            is_xmp = payload.startswith(b"http://ns.adobe.com/xap/1.0/")
            is_exif = payload.startswith(b"Exif\x00\x00")
            kind = "JPEG APP1 (XMP)" if is_xmp else ("JPEG APP1 (EXIF)" if is_exif else "JPEG APP1")
            preview = _decode_preview(payload)
            ai_match = IMAGE_AI_METADATA_RE.search(preview)
            findings.append(
                Finding(
                    layer=layer,
                    location=location,
                    field=kind,
                    value=preview or f"{len(payload)} bytes",
                    reason=(
                        f"{kind} contains AI/generator metadata ('{ai_match.group(0)}')"
                        if ai_match
                        else f"{kind} metadata segment present"
                    ),
                    severity=Severity.HIGH if ai_match else Severity.MEDIUM,
                    ai_tool_signal=bool(ai_match),
                )
            )
        elif marker == 0xED:  # APP13 (IPTC / Photoshop)
            preview = _decode_preview(payload)
            ai_match = IMAGE_AI_METADATA_RE.search(preview)
            findings.append(
                Finding(
                    layer=layer,
                    location=location,
                    field="JPEG APP13 (IPTC)",
                    value=preview or f"{len(payload)} bytes",
                    reason=(
                        f"JPEG IPTC contains AI/generator metadata ('{ai_match.group(0)}')"
                        if ai_match
                        else "JPEG IPTC metadata segment present"
                    ),
                    severity=Severity.HIGH if ai_match else Severity.MEDIUM,
                    ai_tool_signal=bool(ai_match),
                )
            )
        elif marker == 0xFE:  # COM
            preview = _decode_preview(payload)
            ai_match = IMAGE_AI_METADATA_RE.search(preview)
            findings.append(
                Finding(
                    layer=layer,
                    location=location,
                    field="JPEG COM",
                    value=preview or f"{len(payload)} bytes",
                    reason=(
                        f"JPEG comment contains AI/generator metadata ('{ai_match.group(0)}')"
                        if ai_match
                        else "JPEG comment segment present"
                    ),
                    severity=Severity.HIGH if ai_match else Severity.MEDIUM,
                    ai_tool_signal=bool(ai_match),
                )
            )

    return findings


def _inspect_webp(data: bytes, location: str, layer: Layer) -> list[Finding]:
    findings: list[Finding] = []
    pos = 12
    total = len(data)
    while pos + 8 <= total:
        fourcc = data[pos : pos + 4]
        chunk_size = struct.unpack("<I", data[pos + 4 : pos + 8])[0]
        payload_start = pos + 8
        payload_end = payload_start + chunk_size
        if payload_end > total:
            break
        payload = data[payload_start:payload_end]
        pos = payload_end + (chunk_size % 2)

        if fourcc in {b"C2PA", b"JUMB"}:
            preview = _decode_preview(payload)
            findings.append(
                Finding(
                    layer=layer,
                    location=location,
                    field=f"WebP {fourcc.decode('ascii')} (C2PA)",
                    value=preview or f"{chunk_size} bytes",
                    reason="Embedded C2PA / JUMBF chunk in WebP image",
                    severity=Severity.HIGH,
                    ai_tool_signal=True,
                )
            )
        elif fourcc in {b"EXIF", b"XMP "}:
            preview = _decode_preview(payload)
            ai_match = IMAGE_AI_METADATA_RE.search(preview)
            kind = fourcc.decode("ascii").strip()
            findings.append(
                Finding(
                    layer=layer,
                    location=location,
                    field=f"WebP {kind}",
                    value=preview or f"{chunk_size} bytes",
                    reason=(
                        f"WebP {kind} contains AI/generator metadata ('{ai_match.group(0)}')"
                        if ai_match
                        else f"WebP {kind} metadata chunk present"
                    ),
                    severity=Severity.HIGH if ai_match else Severity.MEDIUM,
                    ai_tool_signal=bool(ai_match),
                )
            )
    return findings


def _inspect_svg(data: bytes, location: str, layer: Layer) -> list[Finding]:
    findings: list[Finding] = []
    try:
        root = safe_parse_xml(data)
    except Exception:
        return findings

    comment_texts: list[str] = []
    prev = root.getprevious()
    while prev is not None:
        if isinstance(prev, etree._Comment):
            comment_texts.append((prev.text or "").strip())
        prev = prev.getprevious()
    for node in root.iter():
        if isinstance(node, etree._Comment):
            comment_texts.append((node.text or "").strip())
    nxt = root.getnext()
    while nxt is not None:
        if isinstance(nxt, etree._Comment):
            comment_texts.append((nxt.text or "").strip())
        nxt = nxt.getnext()

    for text in comment_texts:
        if not text:
            continue
        ai_match = IMAGE_AI_METADATA_RE.search(text)
        findings.append(
            Finding(
                layer=layer,
                location=location,
                field="SVG XML comment",
                value=truncate_value(text),
                reason=(
                    f"SVG comment contains generator metadata ('{ai_match.group(0)}')"
                    if ai_match
                    else "SVG XML comment present"
                ),
                severity=Severity.HIGH if ai_match else Severity.MEDIUM,
                ai_tool_signal=True,
            )
        )

    for node in root.iter():
        if isinstance(node.tag, str) and etree.QName(node.tag).localname == "metadata":
            text = " ".join("".join(node.itertext()).split())
            ai_match = IMAGE_AI_METADATA_RE.search(text)
            findings.append(
                Finding(
                    layer=layer,
                    location=location,
                    field="SVG <metadata>",
                    value=truncate_value(text) if text else "(xml metadata)",
                    reason=(
                        f"SVG <metadata> contains generator info ('{ai_match.group(0)}')"
                        if ai_match
                        else "SVG <metadata> element present"
                    ),
                    severity=Severity.HIGH if ai_match else Severity.MEDIUM,
                    ai_tool_signal=bool(ai_match),
                )
            )
    return findings


def inspect_image_bytes(
    data: bytes,
    location: str,
    *,
    layer_override: Layer | None = None,
) -> list[Finding]:
    """Inspect a single image byte buffer for embedded metadata and C2PA credentials."""
    layer = layer_override or Layer.LAYER4_EMBEDDED_MEDIA
    if data.startswith(_PNG_MAGIC):
        return _inspect_png(data, location, layer)
    if data.startswith(_JPEG_MAGIC):
        return _inspect_jpeg(data, location, layer)
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return _inspect_webp(data, location, layer)
    if location.lower().endswith(".svg") or (b"<svg" in data[:512].lower()):
        return _inspect_svg(data, location, layer)
    return []


def inspect_media(pkg: OpcPackage) -> list[Finding]:
    """Inspect all media parts (word/media/*, xl/media/*, ppt/media/*) in an OPC package."""
    findings: list[Finding] = []
    for part in pkg.list_parts():
        lower = part.lower()
        if "/media/" not in lower:
            continue
        data = pkg.read_bytes(part)
        findings.extend(inspect_image_bytes(data, part))
    return findings
