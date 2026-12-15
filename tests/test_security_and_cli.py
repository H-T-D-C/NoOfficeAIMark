"""Tests for security guards (XXE, Zip Slip, encryption, digital signatures) and CLI output."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from typer.testing import CliRunner

from noofficeaimark.cli import app
from noofficeaimark.models import FileStatus
from noofficeaimark.opc.security import OLE2_MAGIC
from noofficeaimark.pipeline import inspect_bytes, inspect_file
from tests.fixtures.generator import (
    make_clean_docx,
    make_python_docx,
    make_python_pptx,
)

runner = CliRunner()


def test_reject_xxe_payload(tmp_path: Path) -> None:
    path = make_python_docx(tmp_path / "xxe.docx")
    xxe_core = (
        b'<?xml version="1.0"?>'
        b'<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
        b'<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties">'
        b"<dc:creator xmlns:dc='http://purl.org/dc/elements/1.1/'>&xxe;</dc:creator>"
        b"</cp:coreProperties>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(path, "r") as zin, zipfile.ZipFile(buf, "w") as zout:
        for info in zin.infolist():
            data = xxe_core if info.filename == "docProps/core.xml" else zin.read(info.filename)
            zout.writestr(info, data)
    path.write_bytes(buf.getvalue())

    res = inspect_file(path)
    assert res.status == FileStatus.ERROR
    assert "Security check failed" in (res.message or "")


def test_reject_zip_slip_path() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("../../evil.txt", "pwned")
    res = inspect_bytes(buf.getvalue(), "evil.docx")
    assert res.status == FileStatus.ERROR
    assert "Security check failed" in (res.message or "")


def test_skip_encrypted_ooxml(tmp_path: Path) -> None:
    encrypted_blob = (
        OLE2_MAGIC
        + b"\x00" * 64
        + "EncryptionInfo".encode("utf-16le")
        + b"\x00" * 16
        + "EncryptedPackage".encode("utf-16le")
    )
    path = tmp_path / "locked.docx"
    path.write_bytes(encrypted_blob)

    res = inspect_file(path)
    assert res.status == FileStatus.SKIPPED_ENCRYPTED


def test_skip_legacy_ole2_and_unsupported_extensions(tmp_path: Path) -> None:
    legacy = tmp_path / "old.doc"
    legacy.write_bytes(OLE2_MAGIC + b"\x00" * 128)
    assert inspect_file(legacy).status == FileStatus.SKIPPED_UNSUPPORTED

    fake_docx = tmp_path / "renamed_legacy.docx"
    fake_docx.write_bytes(OLE2_MAGIC + b"\x00" * 128)
    assert inspect_file(fake_docx).status == FileStatus.SKIPPED_UNSUPPORTED


def test_skip_digitally_signed_ooxml_unless_allowed(tmp_path: Path) -> None:
    path = make_python_docx(tmp_path / "signed.docx")
    buf = io.BytesIO()
    with zipfile.ZipFile(path, "r") as zin, zipfile.ZipFile(buf, "w") as zout:
        for info in zin.infolist():
            zout.writestr(info, zin.read(info.filename))
        zout.writestr("_xmlsignatures/origin.sigs", b"<Signatures/>")
    path.write_bytes(buf.getvalue())

    assert inspect_file(path).status == FileStatus.SKIPPED_SIGNED
    assert inspect_file(path, allow_signed=True).status == FileStatus.OK


def test_cli_inspect_json_and_fail_on_traces(tmp_path: Path) -> None:
    dirty = make_python_docx(tmp_path / "dirty.docx")
    clean = make_clean_docx(tmp_path / "clean.docx")
    sub = tmp_path / "nested"
    sub.mkdir()
    make_python_pptx(sub / "slides.pptx", with_chart=False)
    # Lock file should be ignored automatically
    (tmp_path / "~$temp.docx").write_bytes(b"lock")

    # Single file JSON output
    r1 = runner.invoke(app, ["inspect", str(dirty), "--format", "json"])
    assert r1.exit_code == 0
    payload = json.loads(r1.stdout)
    assert payload["summary"]["files_scanned"] == 1
    assert payload["summary"]["total_ai_tool_signals"] >= 3

    # --fail-on-traces exits 1 on dirty, 0 on clean
    r2 = runner.invoke(app, ["inspect", str(dirty), "--fail-on-traces"])
    assert r2.exit_code == 1
    r3 = runner.invoke(app, ["inspect", str(clean), "--fail-on-traces"])
    assert r3.exit_code == 0

    # Directory recursive scan finds all 3 valid files and ignores ~$temp.docx
    r4 = runner.invoke(app, ["inspect", str(tmp_path), "--recursive", "--format", "json"])
    assert r4.exit_code == 0
    dir_payload = json.loads(r4.stdout)
    assert dir_payload["summary"]["files_scanned"] == 3
