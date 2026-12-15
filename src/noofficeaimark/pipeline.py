"""End-to-end inspection pipeline coordinating all 5 metadata layers."""

from __future__ import annotations

from pathlib import Path

from noofficeaimark.handlers.c2pa import inspect_c2pa
from noofficeaimark.handlers.custom_xml import inspect_custom_xml
from noofficeaimark.handlers.doc_props import inspect_doc_props
from noofficeaimark.handlers.embeddings import inspect_embeddings
from noofficeaimark.handlers.internal_xml import inspect_internal_xml
from noofficeaimark.handlers.media import inspect_media
from noofficeaimark.models import FileStatus, Finding, InspectResult, OfficeType
from noofficeaimark.opc.package import OpcPackage
from noofficeaimark.opc.security import (
    EncryptedOfficeError,
    SecurityViolationError,
    SignedOfficeError,
    UnsupportedFormatError,
)
from noofficeaimark.opc.zip_inspector import inspect_zip_container
from noofficeaimark.signatures import SUPPORTED_EXTENSIONS


def inspect_package(pkg: OpcPackage, depth: int = 0) -> list[Finding]:
    """Run all Layer 1-5 inspection handlers on an already loaded OPC package."""
    findings: list[Finding] = []
    findings.extend(inspect_doc_props(pkg))
    findings.extend(inspect_c2pa(pkg))
    findings.extend(inspect_custom_xml(pkg))
    findings.extend(inspect_internal_xml(pkg))
    findings.extend(inspect_media(pkg))
    findings.extend(inspect_embeddings(pkg, inspect_package, depth=depth))
    findings.extend(inspect_zip_container(pkg))
    return findings


def inspect_bytes(
    data: bytes,
    source_name: str,
    *,
    allow_signed: bool = False,
) -> InspectResult:
    """Inspect an in-memory Office file buffer safely."""
    try:
        pkg = OpcPackage.from_bytes(data, source_name=source_name, allow_signed=allow_signed)
        findings = inspect_package(pkg, depth=0)
        return InspectResult(
            path=source_name,
            office_type=pkg.office_type,
            status=FileStatus.OK,
            findings=findings,
        )
    except EncryptedOfficeError as exc:
        return InspectResult(
            path=source_name,
            office_type=OfficeType.UNKNOWN,
            status=FileStatus.SKIPPED_ENCRYPTED,
            message=str(exc),
        )
    except SignedOfficeError as exc:
        return InspectResult(
            path=source_name,
            office_type=OfficeType.UNKNOWN,
            status=FileStatus.SKIPPED_SIGNED,
            message=str(exc),
        )
    except UnsupportedFormatError as exc:
        return InspectResult(
            path=source_name,
            office_type=OfficeType.UNKNOWN,
            status=FileStatus.SKIPPED_UNSUPPORTED,
            message=str(exc),
        )
    except SecurityViolationError as exc:
        return InspectResult(
            path=source_name,
            office_type=OfficeType.UNKNOWN,
            status=FileStatus.ERROR,
            message=f"Security check failed: {exc}",
        )
    except Exception as exc:
        return InspectResult(
            path=source_name,
            office_type=OfficeType.UNKNOWN,
            status=FileStatus.ERROR,
            message=f"Unexpected inspection error: {exc}",
        )


def inspect_file(path: Path, *, allow_signed: bool = False) -> InspectResult:
    """Inspect a single Office file from disk."""
    if not path.exists():
        return InspectResult(
            path=str(path),
            office_type=OfficeType.UNKNOWN,
            status=FileStatus.ERROR,
            message="File does not exist.",
        )
    if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        return InspectResult(
            path=str(path),
            office_type=OfficeType.UNKNOWN,
            status=FileStatus.SKIPPED_UNSUPPORTED,
            message=(
                f"Unsupported file extension '{path.suffix.lower()}'. "
                "Supported: .docx, .xlsx, .pptx."
            ),
        )
    try:
        data = path.read_bytes()
    except OSError as exc:
        return InspectResult(
            path=str(path),
            office_type=OfficeType.UNKNOWN,
            status=FileStatus.ERROR,
            message=f"Cannot read file: {exc}",
        )
    return inspect_bytes(data, source_name=str(path), allow_signed=allow_signed)


def collect_target_files(target: Path, *, recursive: bool = False) -> list[Path]:
    """Collect target Office files from a file path or directory."""
    if target.is_file():
        return [target]
    if not target.is_dir():
        return []

    iterator = target.rglob("*") if recursive else target.iterdir()
    files = [
        p
        for p in iterator
        if p.is_file() and not p.name.startswith("~$") and p.suffix.lower() in SUPPORTED_EXTENSIONS
    ]
    return sorted(files)


def inspect_target(
    target: Path,
    *,
    recursive: bool = False,
    allow_signed: bool = False,
) -> list[InspectResult]:
    """Inspect a file or directory of supported Office files."""
    files = collect_target_files(target, recursive=recursive)
    return [inspect_file(f, allow_signed=allow_signed) for f in files]
