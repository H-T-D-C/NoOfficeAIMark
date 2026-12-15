"""Safe OPC (Open Packaging Conventions) package loader and surgical editor."""

from __future__ import annotations

import io
import posixpath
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


def resolve_rel_target(rels_part: str, target: str) -> str:
    """Resolve an OOXML relationship Target relative to the owning part of a .rels file."""
    cleaned_target = target.strip()
    if cleaned_target.startswith("/"):
        return posixpath.normpath(cleaned_target.lstrip("/"))

    # Owner directory of "a/b/_rels/c.xml.rels" is "a/b"; for "_rels/.rels" it is "".
    rels_norm = rels_part.replace("\\", "/").lstrip("/")
    if rels_norm.lower() == "_rels/.rels":
        base_dir = ""
    else:
        parent_rels_dir = posixpath.dirname(rels_norm)  # e.g. "word/_rels"
        if posixpath.basename(parent_rels_dir).lower() == "_rels":
            base_dir = posixpath.dirname(parent_rels_dir)
        else:
            base_dir = parent_rels_dir

    joined = posixpath.join(base_dir, cleaned_target) if base_dir else cleaned_target
    return posixpath.normpath(joined).lstrip("/")


def companion_rels_path(part_name: str) -> str:
    """Return the conventional .rels path for a given OPC part."""
    norm = part_name.replace("\\", "/").lstrip("/")
    dir_name = posixpath.dirname(norm)
    base_name = posixpath.basename(norm)
    if dir_name:
        return f"{dir_name}/_rels/{base_name}.rels"
    return f"_rels/{base_name}.rels"


class OpcPackage:
    """In-memory safe reader and surgical editor for OOXML (.docx, .xlsx, .pptx) packages."""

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
            self._modified_parts: set[str] = set()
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
        return [self._infos[name] for name in self._entry_order if name in self._infos]

    def has_part(self, name: str) -> bool:
        return name in self._entries

    def find_part_case_insensitive(self, target: str) -> str | None:
        target_lower = target.lower().lstrip("/")
        for name in self._entries:
            if name.lower().lstrip("/") == target_lower:
                return name
        return None

    def read_bytes(self, name: str) -> bytes:
        return self._entries[name]

    def read_xml(self, name: str) -> etree._Element:
        return safe_parse_xml(self._entries[name])

    def get_zip_info(self, name: str) -> zipfile.ZipInfo:
        return self._infos[name]

    def set_bytes(self, name: str, data: bytes) -> None:
        """Surgically replace or add a part's byte payload."""
        if name not in self._entries:
            self._entry_order.append(name)
            info = zipfile.ZipInfo(filename=name, date_time=(2025, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 0
            self._infos[name] = info
        self._entries[name] = data
        self._modified_parts.add(name)

    def set_xml(self, name: str, root: etree._Element) -> None:
        """Serialize an XML element cleanly and store it back into the package."""
        serialized = etree.tostring(
            root,
            xml_declaration=True,
            encoding="UTF-8",
            standalone=True,
        )
        self.set_bytes(name, serialized)

    def remove_part(self, name: str, *, remove_companion_rels: bool = True) -> bool:
        """Remove a part and keep [Content_Types].xml and all *.rels consistent."""
        actual = self.find_part_case_insensitive(name)
        if actual is None:
            return False

        target_lower = actual.lower().lstrip("/")
        self._entries.pop(actual, None)
        self._infos.pop(actual, None)
        self._entry_order = [n for n in self._entry_order if n != actual]
        self._modified_parts.discard(actual)

        # 1. Remove matching <Override PartName="/..."> from [Content_Types].xml
        ct_part = self.find_part_case_insensitive("[Content_Types].xml")
        if ct_part:
            try:
                ct_root = self.read_xml(ct_part)
                ct_changed = False
                for elem in list(ct_root):
                    if not isinstance(elem.tag, str):
                        continue
                    if etree.QName(elem.tag).localname != "Override":
                        continue
                    part_name_attr = (elem.get("PartName") or "").lstrip("/").lower()
                    if part_name_attr == target_lower:
                        ct_root.remove(elem)
                        ct_changed = True
                if ct_changed:
                    self.set_xml(ct_part, ct_root)
            except Exception:
                pass

        # 2. Remove dangling <Relationship> entries in all *.rels parts
        for rels_part in list(self.list_parts()):
            if not rels_part.lower().endswith(".rels"):
                continue
            try:
                rels_root = self.read_xml(rels_part)
            except Exception:
                continue
            rels_changed = False
            for rel in list(rels_root):
                if not isinstance(rel.tag, str):
                    continue
                if etree.QName(rel.tag).localname != "Relationship":
                    continue
                if (rel.get("TargetMode") or "").lower() == "external":
                    continue
                rel_target = rel.get("Target") or ""
                if not rel_target:
                    continue
                resolved = resolve_rel_target(rels_part, rel_target).lower()
                if resolved == target_lower:
                    rels_root.remove(rel)
                    rels_changed = True
            if rels_changed:
                self.set_xml(rels_part, rels_root)

        # 3. Remove the part's own companion .rels file if present
        if remove_companion_rels:
            comp_rels = self.find_part_case_insensitive(companion_rels_path(actual))
            if comp_rels:
                self.remove_part(comp_rels, remove_companion_rels=False)

        return True

    def validate_opc_integrity(self) -> list[str]:
        """Verify XML well-formedness, [Content_Types].xml overrides, and *.rels references."""
        errors: list[str] = []
        existing_lower = {p.lower().lstrip("/") for p in self.list_parts()}

        # Validate [Content_Types].xml
        ct_part = self.find_part_case_insensitive("[Content_Types].xml")
        if not ct_part:
            errors.append("Missing required [Content_Types].xml")
        else:
            try:
                ct_root = self.read_xml(ct_part)
                for elem in ct_root:
                    if not isinstance(elem.tag, str):
                        continue
                    if etree.QName(elem.tag).localname == "Override":
                        pn = (elem.get("PartName") or "").lstrip("/").lower()
                        if pn and pn not in existing_lower:
                            errors.append(f"Dangling Content_Types Override: '{pn}'")
            except Exception as exc:
                errors.append(f"Invalid [Content_Types].xml: {exc}")

        # Validate all *.rels
        for rels_part in self.list_parts():
            if not rels_part.lower().endswith(".rels"):
                continue
            try:
                rels_root = self.read_xml(rels_part)
                for rel in rels_root:
                    if not isinstance(rel.tag, str):
                        continue
                    if etree.QName(rel.tag).localname != "Relationship":
                        continue
                    if (rel.get("TargetMode") or "").lower() == "external":
                        continue
                    target = (rel.get("Target") or "").strip()
                    if not target or target.lower() == "null":
                        continue
                    resolved = resolve_rel_target(rels_part, target).lower()
                    if resolved not in existing_lower:
                        errors.append(f"Dangling relationship in '{rels_part}' -> '{resolved}'")
            except Exception as exc:
                errors.append(f"Invalid relationships XML '{rels_part}': {exc}")

        # Validate all modified XML parts parse cleanly
        for mod_part in self._modified_parts:
            if mod_part in self._entries and mod_part.lower().endswith((".xml", ".rels")):
                try:
                    self.read_xml(mod_part)
                except Exception as exc:
                    errors.append(f"Modified XML part '{mod_part}' is invalid: {exc}")

        return errors
