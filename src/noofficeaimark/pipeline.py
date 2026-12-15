"""End-to-end inspection, cleaning, and verification pipeline across Layers 1-5."""

from __future__ import annotations

from pathlib import Path

from noofficeaimark.handlers.c2pa import clean_c2pa, inspect_c2pa
from noofficeaimark.handlers.custom_xml import clean_custom_xml, inspect_custom_xml
from noofficeaimark.handlers.doc_props import clean_doc_props, inspect_doc_props
from noofficeaimark.handlers.embeddings import clean_embeddings, inspect_embeddings
from noofficeaimark.handlers.internal_xml import clean_internal_xml, inspect_internal_xml
from noofficeaimark.handlers.media import clean_media, inspect_media
from noofficeaimark.models import (
    CleanAction,
    CleanOptions,
    CleanResult,
    FileStatus,
    Finding,
    InspectResult,
    NormalizeOptions,
    OfficeType,
    Profile,
    Severity,
    VerifyResult,
)
from noofficeaimark.opc.package import OpcPackage
from noofficeaimark.opc.security import (
    EncryptedOfficeError,
    SecurityViolationError,
    SignedOfficeError,
    UnsupportedFormatError,
)
from noofficeaimark.opc.zip_inspector import inspect_zip_container
from noofficeaimark.opc.zip_normalizer import (
    atomic_write_bytes,
    build_clean_zip,
    parse_iso_to_zip_datetime,
)
from noofficeaimark.signatures import SUPPORTED_EXTENSIONS

# ---------------------------------------------------------------------------
# Inspect
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# Verify
# ---------------------------------------------------------------------------


def _filter_violations_for_profile(
    findings: list[Finding],
    profile: Profile,
    *,
    preserve_custom_xml_namespaces: tuple[str, ...] = (),
) -> list[Finding]:
    """Return remaining removable findings that violate the given cleaning profile."""
    violations: list[Finding] = []
    for f in findings:
        if not f.removable:
            continue
        if f.field.startswith("customXml") and preserve_custom_xml_namespaces:
            # Finding.value is formatted as "{namespace}localname"
            if f.value.startswith("{") and "}" in f.value:
                ns = f.value[1 : f.value.index("}")]
                if any(ns.startswith(p) for p in preserve_custom_xml_namespaces):
                    continue
        if profile == Profile.STRICT:
            # Standard Microsoft Office customXml (e.g. bibliography) is intentionally preserved.
            if f.field == "customXml (standard)":
                continue
            violations.append(f)
        else:
            if f.ai_tool_signal:
                violations.append(f)
    return violations


def verify_bytes(
    data: bytes,
    source_name: str,
    *,
    profile: Profile = Profile.AI_TRACES,
    preserve_custom_xml_namespaces: tuple[str, ...] = (),
    allow_signed: bool = False,
) -> VerifyResult:
    """Verify whether an in-memory Office buffer is clean under the chosen profile."""
    insp = inspect_bytes(data, source_name=source_name, allow_signed=allow_signed)
    if insp.status != FileStatus.OK:
        return VerifyResult(
            path=source_name,
            office_type=insp.office_type,
            profile=profile,
            status=insp.status,
            passed=False,
            message=insp.message,
        )

    violations = _filter_violations_for_profile(
        insp.findings,
        profile,
        preserve_custom_xml_namespaces=preserve_custom_xml_namespaces,
    )
    advisories = [f for f in insp.findings if f.severity == Severity.ADVISORY]
    return VerifyResult(
        path=source_name,
        office_type=insp.office_type,
        profile=profile,
        status=FileStatus.OK,
        passed=len(violations) == 0,
        remaining_findings=violations,
        advisories=advisories,
    )


def verify_file(
    path: Path,
    *,
    profile: Profile = Profile.AI_TRACES,
    preserve_custom_xml_namespaces: tuple[str, ...] = (),
    allow_signed: bool = False,
) -> VerifyResult:
    """Verify whether a single Office file on disk is clean under the chosen profile."""
    insp = inspect_file(path, allow_signed=allow_signed)
    if insp.status != FileStatus.OK:
        return VerifyResult(
            path=str(path),
            office_type=insp.office_type,
            profile=profile,
            status=insp.status,
            passed=False,
            message=insp.message,
        )

    violations = _filter_violations_for_profile(
        insp.findings,
        profile,
        preserve_custom_xml_namespaces=preserve_custom_xml_namespaces,
    )
    advisories = [f for f in insp.findings if f.severity == Severity.ADVISORY]
    return VerifyResult(
        path=str(path),
        office_type=insp.office_type,
        profile=profile,
        status=FileStatus.OK,
        passed=len(violations) == 0,
        remaining_findings=violations,
        advisories=advisories,
    )


def verify_target(
    target: Path,
    *,
    profile: Profile = Profile.AI_TRACES,
    recursive: bool = False,
    allow_signed: bool = False,
) -> list[VerifyResult]:
    """Verify a file or directory of Office files."""
    files = collect_target_files(target, recursive=recursive)
    return [verify_file(f, profile=profile, allow_signed=allow_signed) for f in files]


# ---------------------------------------------------------------------------
# Clean
# ---------------------------------------------------------------------------


def _clean_package_bytes(
    raw_bytes: bytes,
    source_name: str,
    profile: Profile,
    normalize_options: NormalizeOptions | None = None,
    clean_options: CleanOptions | None = None,
    depth: int = 0,
    *,
    allow_signed: bool = False,
) -> tuple[bytes, list[CleanAction]]:
    pkg = OpcPackage.from_bytes(raw_bytes, source_name=source_name, allow_signed=allow_signed)
    actions: list[CleanAction] = []

    actions.extend(clean_doc_props(pkg, profile, normalize_options=normalize_options))
    actions.extend(clean_c2pa(pkg, profile))
    actions.extend(clean_custom_xml(pkg, profile, options=clean_options))
    actions.extend(clean_internal_xml(pkg, profile, options=clean_options))
    actions.extend(clean_media(pkg, profile))
    actions.extend(
        clean_embeddings(
            pkg,
            _clean_package_bytes,
            profile=profile,
            normalize_options=normalize_options,
            clean_options=clean_options,
            depth=depth,
        )
    )

    integrity_errors = pkg.validate_opc_integrity()
    if integrity_errors:
        raise RuntimeError(
            "OPC integrity validation failed after cleaning: " + "; ".join(integrity_errors)
        )

    target_dt = None
    if normalize_options:
        target_dt = parse_iso_to_zip_datetime(
            normalize_options.modified or normalize_options.created
        )

    rebuilt_bytes, zip_actions = build_clean_zip(pkg, profile=profile, target_datetime=target_dt)
    actions.extend(zip_actions)

    if not actions:
        return raw_bytes, []
    return rebuilt_bytes, actions


def clean_bytes(
    data: bytes,
    source_name: str,
    *,
    profile: Profile = Profile.AI_TRACES,
    normalize_options: NormalizeOptions | None = None,
    clean_options: CleanOptions | None = None,
    allow_signed: bool = False,
    verify: bool = True,
) -> tuple[bytes | None, CleanResult]:
    """Clean an in-memory Office buffer and optionally verify the cleaned output."""
    try:
        pkg = OpcPackage.from_bytes(data, source_name=source_name, allow_signed=allow_signed)
        office_type = pkg.office_type
        pre_findings = inspect_package(pkg, depth=0)
        advisories = [f for f in pre_findings if f.severity == Severity.ADVISORY]
    except EncryptedOfficeError as exc:
        return None, CleanResult(
            source_path=source_name,
            output_path=None,
            office_type=OfficeType.UNKNOWN,
            profile=profile,
            status=FileStatus.SKIPPED_ENCRYPTED,
            message=str(exc),
        )
    except SignedOfficeError as exc:
        return None, CleanResult(
            source_path=source_name,
            output_path=None,
            office_type=OfficeType.UNKNOWN,
            profile=profile,
            status=FileStatus.SKIPPED_SIGNED,
            message=str(exc),
        )
    except UnsupportedFormatError as exc:
        return None, CleanResult(
            source_path=source_name,
            output_path=None,
            office_type=OfficeType.UNKNOWN,
            profile=profile,
            status=FileStatus.SKIPPED_UNSUPPORTED,
            message=str(exc),
        )
    except SecurityViolationError as exc:
        return None, CleanResult(
            source_path=source_name,
            output_path=None,
            office_type=OfficeType.UNKNOWN,
            profile=profile,
            status=FileStatus.ERROR,
            message=f"Security check failed: {exc}",
        )
    except Exception as exc:
        return None, CleanResult(
            source_path=source_name,
            output_path=None,
            office_type=OfficeType.UNKNOWN,
            profile=profile,
            status=FileStatus.ERROR,
            message=f"Unexpected error: {exc}",
        )

    try:
        cleaned_bytes, actions = _clean_package_bytes(
            data,
            source_name,
            profile,
            normalize_options,
            clean_options,
            depth=0,
            allow_signed=allow_signed,
        )
    except Exception as exc:
        return None, CleanResult(
            source_path=source_name,
            output_path=None,
            office_type=office_type,
            profile=profile,
            status=FileStatus.ERROR,
            message=f"Cleaning failed: {exc}",
        )

    verified: bool | None = None
    remaining_traces: int | None = None
    if verify:
        preserved_ns = clean_options.preserve_custom_xml_namespaces if clean_options else ()
        vr = verify_bytes(
            cleaned_bytes,
            source_name,
            profile=profile,
            preserve_custom_xml_namespaces=preserved_ns,
            allow_signed=allow_signed,
        )
        verified = vr.passed
        remaining_traces = len(vr.remaining_findings)

    return cleaned_bytes, CleanResult(
        source_path=source_name,
        output_path=None,
        office_type=office_type,
        profile=profile,
        status=FileStatus.OK,
        actions=actions,
        advisories=advisories,
        verified=verified,
        remaining_traces=remaining_traces,
    )


def default_clean_output_path(path: Path) -> Path:
    """Derive a safe sibling output filename (<stem>_clean<suffix>) when not modifying in place."""
    return path.with_name(f"{path.stem}_clean{path.suffix}")


def clean_file(
    path: Path,
    *,
    output_path: Path | None = None,
    in_place: bool = False,
    backup: bool = False,
    dry_run: bool = False,
    profile: Profile = Profile.AI_TRACES,
    normalize_options: NormalizeOptions | None = None,
    clean_options: CleanOptions | None = None,
    allow_signed: bool = False,
    verify: bool = True,
) -> CleanResult:
    """Clean a single Office file on disk using atomic write."""
    if not path.exists():
        return CleanResult(
            source_path=str(path),
            output_path=None,
            office_type=OfficeType.UNKNOWN,
            profile=profile,
            status=FileStatus.ERROR,
            dry_run=dry_run,
            message="File does not exist.",
        )
    if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        return CleanResult(
            source_path=str(path),
            output_path=None,
            office_type=OfficeType.UNKNOWN,
            profile=profile,
            status=FileStatus.SKIPPED_UNSUPPORTED,
            dry_run=dry_run,
            message=(
                f"Unsupported file extension '{path.suffix.lower()}'. "
                "Supported: .docx, .xlsx, .pptx."
            ),
        )

    try:
        raw_bytes = path.read_bytes()
    except OSError as exc:
        return CleanResult(
            source_path=str(path),
            output_path=None,
            office_type=OfficeType.UNKNOWN,
            profile=profile,
            status=FileStatus.ERROR,
            dry_run=dry_run,
            message=f"Cannot read file: {exc}",
        )

    dest = path if in_place else (output_path or default_clean_output_path(path))
    cleaned_bytes, result = clean_bytes(
        raw_bytes,
        source_name=str(path),
        profile=profile,
        normalize_options=normalize_options,
        clean_options=clean_options,
        allow_signed=allow_signed,
        verify=verify,
    )
    result.dry_run = dry_run
    result.output_path = str(dest) if result.status == FileStatus.OK else None

    if result.status != FileStatus.OK or cleaned_bytes is None or dry_run:
        return result

    # When editing in place and zero modifications were needed, avoid touching the file unnecessarily.
    if in_place and not result.modified:
        return result

    try:
        backup_created = atomic_write_bytes(dest, cleaned_bytes, backup=backup and dest.exists())
        result.backup_path = str(backup_created) if backup_created else None
    except OSError as exc:
        result.status = FileStatus.ERROR
        result.message = f"Failed to write cleaned file: {exc}"

    return result


def clean_target(
    target: Path,
    *,
    output: Path | None = None,
    in_place: bool = False,
    backup: bool = False,
    dry_run: bool = False,
    recursive: bool = False,
    profile: Profile = Profile.AI_TRACES,
    normalize_options: NormalizeOptions | None = None,
    clean_options: CleanOptions | None = None,
    allow_signed: bool = False,
    verify: bool = True,
) -> list[CleanResult]:
    """Clean a single Office file or a directory of Office files."""
    files = collect_target_files(target, recursive=recursive)
    results: list[CleanResult] = []

    for f in files:
        file_out: Path | None = None
        if not in_place and output is not None:
            if target.is_file():
                file_out = output / f.name if output.is_dir() else output
            else:
                rel = f.relative_to(target)
                file_out = output / rel
        results.append(
            clean_file(
                f,
                output_path=file_out,
                in_place=in_place,
                backup=backup,
                dry_run=dry_run,
                profile=profile,
                normalize_options=normalize_options,
                clean_options=clean_options,
                allow_signed=allow_signed,
                verify=verify,
            )
        )
    return results
