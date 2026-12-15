"""Security guards for OOXML ZIP archives and XML parsing."""

from __future__ import annotations

import posixpath
import zipfile
from pathlib import PurePosixPath

from lxml import etree

ZIP_MAGIC = b"PK\x03\x04"
ZIP_EMPTY_MAGIC = b"PK\x05\x06"
OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

MAX_ARCHIVE_ENTRIES = 10_000
MAX_UNCOMPRESSED_BYTES = 500 * 1024 * 1024  # 500 MiB
MAX_COMPRESSION_RATIO = 100.0
MAX_EMBEDDING_DEPTH = 5


class OpcError(Exception):
    """Base error for OPC package validation."""


class UnsupportedFormatError(OpcError):
    """Raised when the file is not a supported OOXML (.docx/.xlsx/.pptx) package."""


class EncryptedOfficeError(OpcError):
    """Raised when the Office file is password-encrypted (OLE2 EncryptedPackage)."""


class SignedOfficeError(OpcError):
    """Raised when the OOXML package carries digital XML signatures."""


class SecurityViolationError(OpcError):
    """Raised on Zip Slip, ZIP Bomb, or unsafe archive structure."""


def is_ole2_encrypted_ooxml(data: bytes) -> bool:
    """Detect password-protected OOXML wrapped in an OLE2 Compound File Binary container."""
    if not data.startswith(OLE2_MAGIC):
        return False
    # In OLE2 directory entries, stream names are encoded in UTF-16LE.
    enc_info = "EncryptionInfo".encode("utf-16le")
    enc_pkg = "EncryptedPackage".encode("utf-16le")
    return enc_info in data and enc_pkg in data


def validate_zip_magic(data: bytes) -> None:
    """Validate that raw bytes begin with a ZIP header and distinguish encrypted/legacy files."""
    if is_ole2_encrypted_ooxml(data):
        raise EncryptedOfficeError(
            "Password-encrypted OOXML file detected (OLE2 EncryptedPackage); skipping."
        )
    if data.startswith(OLE2_MAGIC):
        raise UnsupportedFormatError(
            "Legacy binary Office format (OLE2 .doc/.xls/.ppt) is not supported."
        )
    if not (data.startswith(ZIP_MAGIC) or data.startswith(ZIP_EMPTY_MAGIC)):
        raise UnsupportedFormatError("File is not a valid ZIP-based OOXML archive.")


def validate_member_path(name: str) -> None:
    """Reject Zip Slip path traversal or absolute paths inside an archive."""
    if "\x00" in name:
        raise SecurityViolationError(f"Null byte in ZIP entry path: {name!r}")
    normalized = name.replace("\\", "/")
    if normalized.startswith("/") or (len(normalized) >= 2 and normalized[1] == ":"):
        raise SecurityViolationError(f"Absolute path in ZIP archive: {name!r}")
    parts = PurePosixPath(normalized).parts
    if ".." in parts:
        raise SecurityViolationError(f"Path traversal ('..') in ZIP archive: {name!r}")
    resolved = posixpath.normpath(normalized)
    if resolved.startswith("..") or resolved.startswith("/"):
        raise SecurityViolationError(f"Unsafe normalized ZIP path: {name!r}")


def validate_zip_safety(zf: zipfile.ZipFile) -> None:
    """Check archive entry count, Zip Slip paths, and ZIP Bomb limits."""
    infos = zf.infolist()
    if len(infos) > MAX_ARCHIVE_ENTRIES:
        raise SecurityViolationError(
            f"Archive contains {len(infos)} entries (limit: {MAX_ARCHIVE_ENTRIES})."
        )

    total_uncompressed = 0
    total_compressed = 0
    for info in infos:
        validate_member_path(info.filename)
        total_uncompressed += info.file_size
        total_compressed += info.compress_size
        if total_uncompressed > MAX_UNCOMPRESSED_BYTES:
            raise SecurityViolationError(
                f"Archive uncompressed size exceeds limit ({MAX_UNCOMPRESSED_BYTES} bytes)."
            )
        if info.compress_size > 0 and info.file_size > 10 * 1024 * 1024:
            ratio = info.file_size / info.compress_size
            if ratio > MAX_COMPRESSION_RATIO:
                raise SecurityViolationError(
                    f"Suspicious compression ratio ({ratio:.1f}x) on entry '{info.filename}'."
                )

    if total_compressed > 0 and total_uncompressed > 10 * 1024 * 1024:
        overall_ratio = total_uncompressed / total_compressed
        if overall_ratio > MAX_COMPRESSION_RATIO:
            raise SecurityViolationError(
                f"Suspicious overall archive compression ratio ({overall_ratio:.1f}x)."
            )


def has_digital_signature(zf: zipfile.ZipFile) -> bool:
    """Detect OOXML digital signatures (_xmlsignatures/ or signature relationship)."""
    for name in zf.namelist():
        lower = name.lower().lstrip("/")
        if lower.startswith("_xmlsignatures/"):
            return True
    if "_rels/.rels" in zf.namelist():
        try:
            rels_bytes = zf.read("_rels/.rels")
            if b"digital-signature/origin" in rels_bytes:
                return True
        except Exception:
            pass
    return False


def create_safe_xml_parser() -> etree.XMLParser:
    """Create a hardened lxml XMLParser that prevents XXE and external DTD fetching."""
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        huge_tree=False,
        remove_comments=False,
        recover=False,
    )


def safe_parse_xml(xml_bytes: bytes) -> etree._Element:
    """Parse XML bytes safely with XXE protections enabled."""
    if b"<!ENTITY" in xml_bytes or b"<!DOCTYPE" in xml_bytes:
        # Reject inline DTD / entity declarations outright to neutralize XXE / Billion Laughs.
        raise SecurityViolationError("DTD or XML ENTITY declarations are disallowed.")
    parser = create_safe_xml_parser()
    return etree.fromstring(xml_bytes, parser=parser)
