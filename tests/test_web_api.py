"""Integration tests for the Phase 4 local FastAPI Web UI backend."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from noofficeaimark.models import Profile
from noofficeaimark.pipeline import verify_bytes
from noofficeaimark.web.app import create_app
from tests.fixtures.generator import (
    make_chatgpt_style_pptx,
    make_claude_style_docx,
    make_openpyxl_xlsx,
    make_python_docx,
)


def test_web_static_and_health() -> None:
    client = TestClient(create_app())
    r_idx = client.get("/")
    assert r_idx.status_code == 200
    assert "NoOfficeAIMark" in r_idx.text
    assert 'id="themeSwitch"' in r_idx.text
    assert "noofficeaimark.theme" in r_idx.text
    assert "prefers-color-scheme: dark" in r_idx.text

    r_css = client.get("/static/styles.css")
    assert r_css.status_code == 200
    assert ':root[data-theme="dark"]' in r_css.text

    r_js = client.get("/static/app.js")
    assert r_js.status_code == 200
    assert "noofficeaimark.theme" in r_js.text

    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"


def test_web_api_inspect_multiple_and_unsupported(tmp_path: Path) -> None:
    client = TestClient(create_app())
    doc_path = make_claude_style_docx(tmp_path / "議事録.docx")
    xlsx_path = make_openpyxl_xlsx(tmp_path / "sheet.xlsx")

    files = [
        ("files", ("議事録.docx", doc_path.read_bytes(), "application/octet-stream")),
        ("files", ("sheet.xlsx", xlsx_path.read_bytes(), "application/octet-stream")),
        ("files", ("notes.txt", b"plain text", "text/plain")),
    ]
    r = client.post("/api/inspect", files=files)
    assert r.status_code == 200
    body = r.json()

    assert body["summary"]["files_scanned"] == 3
    assert body["summary"]["files_ok"] == 2
    assert body["summary"]["files_with_ai_traces"] == 2
    assert body["files"][0]["path"] == "議事録.docx"
    assert body["files"][2]["status"] == "skipped_unsupported"


def test_web_api_clean_single_download_and_job_deletion(tmp_path: Path) -> None:
    client = TestClient(create_app())
    src = make_python_docx(tmp_path / "報告書.docx")

    r = client.post(
        "/api/clean",
        files=[("files", ("報告書.docx", src.read_bytes(), "application/octet-stream"))],
        data={
            "profile": "normalize",
            "author": "Sato Hanako",
            "created": "2026-12-01T09:00:00Z",
            "modified": "2026-12-02T14:00:00Z",
            "application": "Microsoft Office Word",
            "strip_forensic_ids": "true",
        },
    )
    assert r.status_code == 200
    payload = r.json()
    assert payload["summary"]["all_verified"] is True
    assert payload["zip_download_url"] is None

    file_rep = payload["files"][0]
    assert file_rep["cleaned_filename"] == "報告書_clean.docx"
    assert file_rep["download_url"] is not None

    # Download cleaned file and confirm it passes verification
    dl = client.get(file_rep["download_url"])
    assert dl.status_code == 200
    assert "filename*=UTF-8''" in dl.headers["content-disposition"]
    assert verify_bytes(dl.content, "報告書_clean.docx", profile=Profile.AI_TRACES).passed is True

    # Explicit job deletion immediately invalidates download URL
    job_id = payload["job_id"]
    del_res = client.delete(f"/api/jobs/{job_id}")
    assert del_res.status_code == 200
    assert del_res.json()["deleted"] is True
    assert client.get(file_rep["download_url"]).status_code == 404


def test_web_api_clean_batch_zip_download_and_duplicate_names(tmp_path: Path) -> None:
    client = TestClient(create_app())
    p1 = make_claude_style_docx(tmp_path / "deck1.docx")
    p2 = make_chatgpt_style_pptx(tmp_path / "deck2.pptx")

    r = client.post(
        "/api/clean",
        files=[
            ("files", ("report.docx", p1.read_bytes(), "application/octet-stream")),
            ("files", ("report.docx", p1.read_bytes(), "application/octet-stream")),
            ("files", ("slides.pptx", p2.read_bytes(), "application/octet-stream")),
        ],
        data={
            "profile": "strict",
            "strip_comments": "true",
            "accept_revisions": "true",
            "strip_forensic_ids": "true",
        },
    )
    assert r.status_code == 200
    payload = r.json()
    assert payload["summary"]["files_processed"] == 3
    assert payload["summary"]["all_verified"] is True
    assert payload["zip_download_url"] is not None

    z_res = client.get(payload["zip_download_url"])
    assert z_res.status_code == 200
    assert z_res.headers["content-type"] == "application/zip"

    with zipfile.ZipFile(io.BytesIO(z_res.content), "r") as zf:
        names = sorted(zf.namelist())
        assert names == ["report_clean.docx", "report_clean_2.docx", "slides_clean.pptx"]
        for name in names:
            vr = verify_bytes(zf.read(name), name, profile=Profile.STRICT)
            assert vr.passed is True


def test_web_api_invalid_profile_returns_400(tmp_path: Path) -> None:
    client = TestClient(create_app())
    src = make_python_docx(tmp_path / "doc.docx")
    r = client.post(
        "/api/clean",
        files=[("files", ("doc.docx", src.read_bytes(), "application/octet-stream"))],
        data={"profile": "unknown-mode"},
    )
    assert r.status_code == 400


def test_web_cli_open_flag_and_browser_helper(monkeypatch) -> None:
    import socket
    import webbrowser

    from typer.testing import CliRunner

    from noofficeaimark.cli import _open_browser_when_ready, app

    res = CliRunner().invoke(app, ["web", "--help"])
    assert res.exit_code == 0
    assert "--open" in res.stdout

    opened: list[str] = []
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url) or True)

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        _open_browser_when_ready("127.0.0.1", port, timeout=2.0)

    assert opened == [f"http://127.0.0.1:{port}"]
