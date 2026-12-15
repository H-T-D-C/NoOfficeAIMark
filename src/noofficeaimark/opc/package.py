"""Safe read-only OPC (Open Packaging Conventions) package abstraction."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from lxml import etree

from noofficeaimark.models import OfficeType
from noofficeaimark.opc.security import (
    SignedOfficeError,
    UnsupportedFormatError,
    has_digital_signature,
    safe_parse_xml,
    validate_zip_magic,
    validate_zip_safety,
)
from noofficeaimark.signatures import SUPPORTED_EXTENSIONS


class OpcPackage:
    """In-memory safe reader for OOXML (.docx, .xlsx, .pptx) packages."""

    def __init__(
        self,
        raw_bytes: bytes,
        source_name: str,
        *,
        allow_signed: bool = False,
    ) -> None:
        self.source_name = source_name
        self.raw_bytes = raw_bytes

        validate_zip_magic(raw_bytes)
        try:
            zf = zipfile.ZipFile(io.BytesIO(raw_bytes), mode="r")
        except zipfile.BadZipFile as exc:
            raise UnsupportedFormatError(f"Corrupted ZIP archive: {exc}") from exc

        with zf:
            validate_zip_safety(zf)
            if not allow_signed and has_digital_signature(zf):
                raise SignedOfficeError(
                    "Digitally signed OOXML package detected (_xmlsignatures); skipping."
                )
            self.archive_comment: bytes = zf.comment
            self._infos: dict[str, zipfile.ZipInfo] = {}
            self._entries: dict[str, bytes] = {}
            self._entry_order: list[str] = []
            for info in zf.infolist():
                self._entry_order.append(info.filename)
                self._infos[info.filename] = info
                if not info.is_dir():
                    self._entries[info.filename] = zf.read(info.filename)

        self.office_type: OfficeType = self._detect_office_type()
        if self.office_type == OfficeType.UNKNOWN:
            raise UnsupportedFormatError(
                "Archive does not appear to be a valid .docx, .xlsx, or .pptx OOXML package."
            )

    @classmethod
    def from_path(cls, path: Path, *, allow_signed: bool = False) -> OpcPackage:
        suffix = path.suffix.lower()
        if suffix not in SUPPORTED_EXTENSIONS:
            raise UnsupportedFormatError(
                f"Unsupported file extension '{suffix}'. Supported: .docx, .xlsx, .pptx."
            )
        return cls(path.read_bytes(), source_name=str(path), allow_signed=allow_signed)

    @classmethod
    def from_bytes(
        cls,
        data: bytes,
        source_name: str,
        *,
        allow_signed: bool = False,
    ) -> OpcPackage:
        return cls(data, source_name=source_name, allow_signed=allow_signed)

    def _detect_office_type(self) -> OfficeType:
        names_lower = {name.lower(): name for name in self._entries}
        if "[content_types].xml" not in names_lower:
            return OfficeType.UNKNOWN

        ct_bytes = self._entries[names_lower["[content_types].xml"]]
        if b"wordprocessingml.document.main+xml" in ct_bytes or "word/document.xml" in names_lower:
            return OfficeType.DOCX
        if b"spreadsheetml.sheet.main+xml" in ct_bytes or "xl/workbook.xml" in names_lower:
            return OfficeType.XLSX
        if (
            b"presentationml.presentation.main+xml" in ct_bytes
            or "ppt/presentation.xml" in names_lower
        ):
            return OfficeType.PPTX
        return OfficeType.UNKNOWN

    def list_parts(self) -> list[str]:
        """Return non-directory part names in archive order."""
        return [name for name in self._entry_order if name in self._entries]

    def list_infos(self) -> list[zipfile.ZipInfo]:
        """Return ZipInfo metadata for all entries in archive order."""
        return [self._infos[name] for name in self._entry_order]

    def has_part(self, name: str) -> bool:
        return name in self._entries

    def find_part_case_insensitive(self, target: str) -> str | None:
        target_lower = target.lower()
        for name in self._entries:
            if name.lower() == target_lower:
                return name
        return None

    def read_bytes(self, name: str) -> bytes:
        return self._entries[name]

    def read_xml(self, name: str) -> etree._Element:
        return safe_parse_xml(self._entries[name])

    def get_zip_info(self, name: str) -> zipfile.ZipInfo:
        return self._infos[name]
