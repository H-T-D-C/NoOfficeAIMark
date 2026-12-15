"""Local-only FastAPI backend for NoOfficeAIMark Web UI."""

from __future__ import annotations

import io
import re
import threading
import time
import urllib.parse
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from noofficeaimark import __version__
from noofficeaimark.models import CleanOptions, FileStatus, NormalizeOptions, Profile
from noofficeaimark.pipeline import clean_bytes, inspect_bytes
from noofficeaimark.signatures import SUPPORTED_EXTENSIONS

STATIC_DIR = Path(__file__).parent / "static"

MAX_FILE_BYTES = 100 * 1024 * 1024  # 100 MiB per file
MAX_BATCH_BYTES = 250 * 1024 * 1024  # 250 MiB total per request
JOB_TTL_SECONDS = 30 * 60  # 30 minutes
MAX_STORED_JOBS = 32

_OFFICE_MIME_TYPES: dict[str, str] = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}


@dataclass(slots=True)
class CleanedArtifact:
    """In-memory cleaned Office file ready for local download."""

    original_name: str
    cleaned_name: str
    media_type: str
    data: bytes


@dataclass(slots=True)
class _StoredJob:
    created_at: float
    artifacts: list[CleanedArtifact]


class JobStore:
    """Thread-safe ephemeral in-memory download store with TTL and size cap."""

    def __init__(
        self, *, ttl_seconds: int = JOB_TTL_SECONDS, max_jobs: int = MAX_STORED_JOBS
    ) -> None:
        self._ttl = ttl_seconds
        self._max_jobs = max_jobs
        self._lock = threading.Lock()
        self._jobs: dict[str, _StoredJob] = {}

    def _evict_locked(self, now: float) -> None:
        expired = [jid for jid, job in self._jobs.items() if now - job.created_at > self._ttl]
        for jid in expired:
            self._jobs.pop(jid, None)
        while len(self._jobs) > self._max_jobs:
            oldest = min(self._jobs.items(), key=lambda item: item[1].created_at)[0]
            self._jobs.pop(oldest, None)

    def create(self, artifacts: list[CleanedArtifact]) -> str:
        now = time.monotonic()
        job_id = uuid.uuid4().hex
        with self._lock:
            self._jobs[job_id] = _StoredJob(created_at=now, artifacts=artifacts)
            self._evict_locked(now)
        return job_id

    def get(self, job_id: str) -> list[CleanedArtifact] | None:
        now = time.monotonic()
        with self._lock:
            self._evict_locked(now)
            job = self._jobs.get(job_id)
            return list(job.artifacts) if job is not None else None

    def delete(self, job_id: str) -> bool:
        with self._lock:
            return self._jobs.pop(job_id, None) is not None


def _sanitize_filename(raw_name: str | None) -> str:
    name = Path(raw_name or "document").name
    name = name.replace("\x00", "").strip()
    return name or "document"


def _make_clean_filename(filename: str) -> str:
    p = Path(filename)
    return f"{p.stem}_clean{p.suffix}"


def _content_disposition_attachment(filename: str) -> str:
    ascii_fallback = re.sub(r"[^A-Za-z0-9._-]", "_", filename) or "cleaned_file"
    quoted_utf8 = urllib.parse.quote(filename, safe="")
    return f"attachment; filename=\"{ascii_fallback}\"; filename*=UTF-8''{quoted_utf8}"


def _parse_namespace_list(raw: str | None) -> tuple[str, ...]:
    if not raw:
        return ()
    parts = [line.strip() for line in re.split(r"[\r\n,]+", raw) if line.strip()]
    return tuple(parts)


async def _read_uploads(files: list[UploadFile]) -> list[tuple[str, bytes]]:
    if not files:
        raise HTTPException(status_code=400, detail="At least one file is required.")

    loaded: list[tuple[str, bytes]] = []
    total_size = 0
    for upload in files:
        safe_name = _sanitize_filename(upload.filename)
        data = await upload.read()
        if len(data) > MAX_FILE_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"File '{safe_name}' exceeds maximum size ({MAX_FILE_BYTES // (1024 * 1024)} MiB).",
            )
        total_size += len(data)
        if total_size > MAX_BATCH_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"Total upload size exceeds maximum limit ({MAX_BATCH_BYTES // (1024 * 1024)} MiB).",
            )
        loaded.append((safe_name, data))
    return loaded


def create_app() -> FastAPI:
    """Build and configure the local NoOfficeAIMark FastAPI application."""
    app = FastAPI(
        title="NoOfficeAIMark Local Web UI",
        version=__version__,
        docs_url=None,
        redoc_url=None,
    )
    store = JobStore()
    app.state.job_store = store

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        index_file = STATIC_DIR / "index.html"
        if not index_file.exists():
            raise HTTPException(status_code=500, detail="Web UI assets not found.")
        return FileResponse(index_file)

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.post("/api/inspect")
    async def api_inspect(
        files: Annotated[list[UploadFile], File(...)],
        allow_signed: Annotated[bool, Form()] = False,
    ) -> dict[str, object]:
        uploads = await _read_uploads(files)
        results = []
        for name, data in uploads:
            suffix = Path(name).suffix.lower()
            if suffix not in SUPPORTED_EXTENSIONS:
                results.append(
                    {
                        "path": name,
                        "office_type": "unknown",
                        "status": FileStatus.SKIPPED_UNSUPPORTED.value,
                        "message": f"Unsupported file extension '{suffix}'. Supported: .docx, .xlsx, .pptx.",
                        "summary": {
                            "total_findings": 0,
                            "ai_tool_signals": 0,
                            "removable": 0,
                            "advisories": 0,
                            "clean_ai_traces": False,
                        },
                        "findings": [],
                    }
                )
                continue
            res = inspect_bytes(data, source_name=name, allow_signed=allow_signed)
            results.append(res.to_dict())

        return {
            "summary": {
                "files_scanned": len(results),
                "files_ok": sum(1 for r in results if r["status"] == FileStatus.OK.value),
                "files_with_ai_traces": sum(
                    1 for r in results if r["summary"]["ai_tool_signals"] > 0
                ),
                "total_findings": sum(r["summary"]["total_findings"] for r in results),
                "total_ai_tool_signals": sum(r["summary"]["ai_tool_signals"] for r in results),
                "total_advisories": sum(r["summary"]["advisories"] for r in results),
            },
            "files": results,
        }

    @app.post("/api/clean")
    async def api_clean(
        files: Annotated[list[UploadFile], File(...)],
        profile: Annotated[str, Form()] = Profile.AI_TRACES.value,
        author: Annotated[str | None, Form()] = None,
        last_modified_by: Annotated[str | None, Form()] = None,
        created: Annotated[str | None, Form()] = None,
        modified: Annotated[str | None, Form()] = None,
        application: Annotated[str | None, Form()] = None,
        strip_comments: Annotated[bool, Form()] = False,
        accept_revisions: Annotated[bool, Form()] = False,
        strip_forensic_ids: Annotated[bool, Form()] = False,
        strip_all_custom_xml: Annotated[bool, Form()] = False,
        preserve_custom_xml_ns: Annotated[str | None, Form()] = None,
    ) -> dict[str, object]:
        try:
            selected_profile = Profile(profile.strip().lower())
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid profile '{profile}'. Choose ai-traces, strict, or normalize.",
            ) from exc

        uploads = await _read_uploads(files)

        norm_opts = (
            NormalizeOptions(
                author=author.strip() if author and author.strip() else None,
                last_modified_by=(
                    last_modified_by.strip()
                    if last_modified_by and last_modified_by.strip()
                    else None
                ),
                created=created.strip() if created and created.strip() else None,
                modified=modified.strip() if modified and modified.strip() else None,
                application=application.strip() if application and application.strip() else None,
            )
            if selected_profile == Profile.NORMALIZE
            else None
        )
        clean_opts = CleanOptions(
            strip_comments=strip_comments,
            accept_revisions=accept_revisions,
            strip_forensic_ids=strip_forensic_ids,
            strip_all_custom_xml=strip_all_custom_xml,
            preserve_custom_xml_namespaces=_parse_namespace_list(preserve_custom_xml_ns),
        )

        file_reports: list[dict[str, object]] = []
        artifacts: list[CleanedArtifact] = []
        artifact_indices: list[int | None] = []

        for name, data in uploads:
            suffix = Path(name).suffix.lower()
            if suffix not in SUPPORTED_EXTENSIONS:
                file_reports.append(
                    {
                        "source_path": name,
                        "output_path": None,
                        "office_type": "unknown",
                        "profile": selected_profile.value,
                        "status": FileStatus.SKIPPED_UNSUPPORTED.value,
                        "dry_run": False,
                        "message": f"Unsupported file extension '{suffix}'. Supported: .docx, .xlsx, .pptx.",
                        "backup_path": None,
                        "summary": {
                            "actions_count": 0,
                            "advisories_count": 0,
                            "modified": False,
                            "verified": None,
                            "remaining_traces": None,
                        },
                        "actions": [],
                        "advisories": [],
                        "download_url": None,
                        "cleaned_filename": None,
                        "original_size": len(data),
                        "cleaned_size": None,
                    }
                )
                artifact_indices.append(None)
                continue

            cleaned_bytes, res = clean_bytes(
                data,
                source_name=name,
                profile=selected_profile,
                normalize_options=norm_opts,
                clean_options=clean_opts,
                verify=True,
            )
            report = res.to_dict()
            report["original_size"] = len(data)
            if res.status == FileStatus.OK and cleaned_bytes is not None:
                cleaned_name = _make_clean_filename(name)
                art_idx = len(artifacts)
                artifacts.append(
                    CleanedArtifact(
                        original_name=name,
                        cleaned_name=cleaned_name,
                        media_type=_OFFICE_MIME_TYPES.get(suffix, "application/octet-stream"),
                        data=cleaned_bytes,
                    )
                )
                artifact_indices.append(art_idx)
                report["cleaned_filename"] = cleaned_name
                report["cleaned_size"] = len(cleaned_bytes)
            else:
                artifact_indices.append(None)
                report["cleaned_filename"] = None
                report["cleaned_size"] = None
            report["download_url"] = None
            file_reports.append(report)

        job_id: str | None = None
        zip_download_url: str | None = None
        if artifacts:
            job_id = store.create(artifacts)
            for report, art_idx in zip(file_reports, artifact_indices, strict=True):
                if art_idx is not None:
                    report["download_url"] = f"/api/download/{job_id}/{art_idx}"
            if len(artifacts) > 1:
                zip_download_url = f"/api/download/{job_id}/all.zip"

        return {
            "job_id": job_id,
            "zip_download_url": zip_download_url,
            "summary": {
                "files_processed": len(file_reports),
                "files_ok": sum(1 for r in file_reports if r["status"] == FileStatus.OK.value),
                "files_modified": sum(1 for r in file_reports if r["summary"]["modified"]),
                "total_actions": sum(r["summary"]["actions_count"] for r in file_reports),
                "total_advisories": sum(r["summary"]["advisories_count"] for r in file_reports),
                "all_verified": all(
                    r["summary"]["verified"] is not False
                    for r in file_reports
                    if r["status"] == FileStatus.OK.value
                ),
            },
            "files": file_reports,
        }

    @app.get("/api/download/{job_id}/all.zip")
    async def download_zip(job_id: str) -> Response:
        artifacts = store.get(job_id)
        if not artifacts:
            raise HTTPException(status_code=404, detail="Download session expired or not found.")

        buf = io.BytesIO()
        used_names: set[str] = set()
        with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            for art in artifacts:
                candidate = art.cleaned_name
                stem = Path(candidate).stem
                suffix = Path(candidate).suffix
                idx = 2
                while candidate.lower() in used_names:
                    candidate = f"{stem}_{idx}{suffix}"
                    idx += 1
                used_names.add(candidate.lower())
                zf.writestr(candidate, art.data)

        return Response(
            content=buf.getvalue(),
            media_type="application/zip",
            headers={
                "Content-Disposition": _content_disposition_attachment(
                    "noofficeaimark_cleaned.zip"
                ),
                "Cache-Control": "no-store",
            },
        )

    @app.get("/api/download/{job_id}/{file_index}")
    async def download_single(job_id: str, file_index: int) -> Response:
        artifacts = store.get(job_id)
        if not artifacts or file_index < 0 or file_index >= len(artifacts):
            raise HTTPException(status_code=404, detail="Cleaned file expired or not found.")
        art = artifacts[file_index]
        return Response(
            content=art.data,
            media_type=art.media_type,
            headers={
                "Content-Disposition": _content_disposition_attachment(art.cleaned_name),
                "Cache-Control": "no-store",
            },
        )

    @app.delete("/api/jobs/{job_id}")
    async def delete_job(job_id: str) -> dict[str, bool]:
        return {"deleted": store.delete(job_id)}

    return app


app = create_app()
