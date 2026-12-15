"""Tests for idempotency, dry-run, atomic backup, security skips, and clean/verify CLI."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from typer.testing import CliRunner

from noofficeaimark.cli import app
from noofficeaimark.models import FileStatus, NormalizeOptions, Profile
from noofficeaimark.opc.security import OLE2_MAGIC
from noofficeaimark.pipeline import clean_file
from tests.fixtures.generator import (
    make_chatgpt_style_pptx,
    make_claude_style_docx,
    make_openpyxl_xlsx,
    make_python_docx,
)

runner = CliRunner()


def test_clean_is_idempotent_across_all_profiles(tmp_path: Path) -> None:
    for profile, opts in (
        (Profile.AI_TRACES, None),
        (Profile.STRICT, None),
        (
            Profile.NORMALIZE,
            NormalizeOptions(
                author="Taro",
                created="2026-10-01T08:00:00Z",
                modified="2026-10-02T09:00:00Z",
                application="Microsoft Office Word",
            ),
        ),
    ):
        src = make_claude_style_docx(tmp_path / f"src_{profile.value}.docx")
        pass1 = tmp_path / f"pass1_{profile.value}.docx"
        pass2 = tmp_path / f"pass2_{profile.value}.docx"

        r1 = clean_file(
            src, output_path=pass1, profile=profile, normalize_options=opts, verify=True
        )
        assert r1.status == FileStatus.OK
        assert r1.verified is True
        assert r1.modified is True

        r2 = clean_file(
            pass1, output_path=pass2, profile=profile, normalize_options=opts, verify=True
        )
        assert r2.status == FileStatus.OK
        assert r2.verified is True
        assert r2.actions == []
        assert pass1.read_bytes() == pass2.read_bytes()


def test_clean_dry_run_and_in_place_backup(tmp_path: Path) -> None:
    src = make_python_docx(tmp_path / "doc.docx")
    original_bytes = src.read_bytes()
    out = tmp_path / "should_not_exist.docx"

    # Dry-run writes nothing
    r_dry = clean_file(src, output_path=out, dry_run=True, verify=True)
    assert r_dry.status == FileStatus.OK
    assert r_dry.dry_run is True
    assert r_dry.modified is True
    assert not out.exists()
    assert src.read_bytes() == original_bytes

    # In-place with backup creates .bak and atomically replaces src
    r_inplace = clean_file(src, in_place=True, backup=True, verify=True)
    assert r_inplace.status == FileStatus.OK
    assert r_inplace.verified is True
    assert r_inplace.backup_path is not None
    bak = Path(r_inplace.backup_path)
    assert bak.exists()
    assert bak.read_bytes() == original_bytes
    assert src.read_bytes() != original_bytes


def test_clean_safely_skips_encrypted_and_signed_files(tmp_path: Path) -> None:
    enc = tmp_path / "encrypted.docx"
    enc.write_bytes(
        OLE2_MAGIC
        + b"\x00" * 32
        + "EncryptionInfo".encode("utf-16le")
        + b"\x00" * 16
        + "EncryptedPackage".encode("utf-16le")
    )
    r_enc = clean_file(enc, in_place=True)
    assert r_enc.status == FileStatus.SKIPPED_ENCRYPTED

    signed = make_python_docx(tmp_path / "signed.docx")
    buf = io.BytesIO()
    with zipfile.ZipFile(signed, "r") as zin, zipfile.ZipFile(buf, "w") as zout:
        for info in zin.infolist():
            zout.writestr(info, zin.read(info.filename))
        zout.writestr("_xmlsignatures/origin.sigs", b"<Signatures/>")
    signed.write_bytes(buf.getvalue())
    r_sig = clean_file(signed, in_place=True)
    assert r_sig.status == FileStatus.SKIPPED_SIGNED


def test_cli_clean_and_verify_end_to_end(tmp_path: Path) -> None:
    in_dir = tmp_path / "input"
    out_dir = tmp_path / "cleaned"
    in_dir.mkdir()
    make_claude_style_docx(in_dir / "a.docx")
    make_openpyxl_xlsx(in_dir / "b.xlsx")
    make_chatgpt_style_pptx(in_dir / "c.pptx")

    # Verify before cleaning must fail with exit code 1
    v_before = runner.invoke(app, ["verify", str(in_dir), "--format", "json"])
    assert v_before.exit_code == 1
    before_json = json.loads(v_before.stdout)
    assert before_json["summary"]["files_failed"] == 3

    # Batch clean into output directory
    c_res = runner.invoke(
        app,
        ["clean", str(in_dir), "-o", str(out_dir), "--format", "json"],
    )
    assert c_res.exit_code == 0
    clean_json = json.loads(c_res.stdout)
    assert clean_json["summary"]["files_processed"] == 3
    assert clean_json["summary"]["all_verified"] is True

    # Verify after cleaning must pass with exit code 0
    v_after = runner.invoke(app, ["verify", str(out_dir), "--format", "json"])
    assert v_after.exit_code == 0
    after_json = json.loads(v_after.stdout)
    assert after_json["summary"]["files_passed"] == 3
    assert after_json["summary"]["total_remaining_findings"] == 0
