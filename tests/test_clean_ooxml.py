"""Tests for surgical OOXML cleaning across docx, xlsx, and pptx."""

from __future__ import annotations

from pathlib import Path

import docx
import openpyxl

from noofficeaimark.models import FileStatus, NormalizeOptions, Profile
from noofficeaimark.opc.package import OpcPackage
from noofficeaimark.pipeline import clean_file, inspect_file, verify_file
from tests.fixtures.generator import (
    make_chatgpt_style_xlsx,
    make_claude_style_docx,
    make_clean_docx,
    make_openpyxl_xlsx,
    make_python_docx,
    make_xlsxwriter_xlsx,
)


def test_clean_real_python_docx_preserves_content_and_passes_verify(tmp_path: Path) -> None:
    src = make_python_docx(tmp_path / "report.docx")
    out = tmp_path / "report_clean.docx"

    res = clean_file(src, output_path=out, profile=Profile.AI_TRACES, verify=True)
    assert res.status == FileStatus.OK
    assert res.modified is True
    assert res.verified is True
    assert res.remaining_traces == 0

    # Verify via standalone verify_file as well
    vr = verify_file(out, profile=Profile.AI_TRACES)
    assert vr.passed is True

    # Verify OPC integrity
    pkg = OpcPackage.from_path(out)
    assert pkg.validate_opc_integrity() == []

    # Verify body content is 100% preserved when reopened in python-docx
    reopened = docx.Document(str(out))
    texts = [p.text for p in reopened.paragraphs]
    assert "Quarterly Summary" in texts
    assert "This report summarizes Q4 performance." in texts


def test_clean_real_openpyxl_xlsx_handles_local_namespaces(tmp_path: Path) -> None:
    src = make_openpyxl_xlsx(tmp_path / "metrics.xlsx")
    out = tmp_path / "metrics_clean.xlsx"

    res = clean_file(src, output_path=out, profile=Profile.AI_TRACES, verify=True)
    assert res.status == FileStatus.OK
    assert res.verified is True
    assert res.remaining_traces == 0

    pkg = OpcPackage.from_path(out)
    assert pkg.validate_opc_integrity() == []

    # Reopen with openpyxl to confirm core.xml namespaces and sheet data are intact
    wb = openpyxl.load_workbook(str(out))
    assert wb.sheetnames == ["Metrics"]
    ws = wb["Metrics"]
    assert ws["A1"].value == "Quarter"
    assert ws["B2"].value == 1200


def test_clean_real_xlsxwriter_xlsx(tmp_path: Path) -> None:
    src = make_xlsxwriter_xlsx(tmp_path / "summary.xlsx")
    out = tmp_path / "summary_clean.xlsx"

    res = clean_file(src, output_path=out, profile=Profile.STRICT, verify=True)
    assert res.status == FileStatus.OK
    assert res.verified is True
    assert verify_file(out, profile=Profile.STRICT).passed is True

    wb = openpyxl.load_workbook(str(out))
    assert wb["Summary"]["A2"].value == "Budget"
    assert wb["Summary"]["B2"].value == 5000


def test_clean_chatgpt_style_xlsx_removes_theme_custom_props_and_zip_meta(tmp_path: Path) -> None:
    src = make_chatgpt_style_xlsx(tmp_path / "chatgpt.xlsx")
    out = tmp_path / "chatgpt_clean.xlsx"

    res = clean_file(src, output_path=out, profile=Profile.AI_TRACES, verify=True)
    assert res.status == FileStatus.OK
    assert res.verified is True
    assert res.remaining_traces == 0

    pkg = OpcPackage.from_path(out)
    assert pkg.validate_opc_integrity() == []
    assert not pkg.has_part("docProps/custom.xml")
    assert pkg.archive_comment == b""

    theme_root = pkg.read_xml("xl/theme/theme1.xml")
    assert theme_root.get("name") == "Office Theme"


def test_clean_claude_style_docx_removes_c2pa_custom_xml_and_anonymizes_comment(
    tmp_path: Path,
) -> None:
    src = make_claude_style_docx(tmp_path / "claude.docx")
    out = tmp_path / "claude_clean.docx"

    res = clean_file(src, output_path=out, profile=Profile.AI_TRACES, verify=True)
    assert res.status == FileStatus.OK
    assert res.verified is True
    assert res.remaining_traces == 0

    pkg = OpcPackage.from_path(out)
    assert pkg.validate_opc_integrity() == []
    assert not pkg.has_part("META-INF/content_credential.c2pa")
    assert not pkg.has_part("customXml/item1.xml")

    comments_xml = pkg.read_bytes("word/comments.xml").decode("utf-8")
    assert "Claude" not in comments_xml
    assert 'w:author="Author"' in comments_xml


def test_clean_strict_removes_all_user_metadata_and_thumbnail(tmp_path: Path) -> None:
    src = make_clean_docx(tmp_path / "human.docx")
    out = tmp_path / "human_strict.docx"

    res = clean_file(src, output_path=out, profile=Profile.STRICT, verify=True)
    assert res.status == FileStatus.OK
    assert res.verified is True
    assert res.remaining_traces == 0

    vr = verify_file(out, profile=Profile.STRICT)
    assert vr.passed is True

    pkg = OpcPackage.from_path(out)
    assert pkg.validate_opc_integrity() == []
    assert not pkg.has_part("docProps/thumbnail.jpeg")


def test_clean_normalize_applies_custom_author_and_timestamps(tmp_path: Path) -> None:
    src = make_python_docx(tmp_path / "norm.docx")
    out = tmp_path / "norm_out.docx"
    opts = NormalizeOptions(
        author="Hanako Sato",
        last_modified_by="Hanako Sato",
        created="2026-12-01T09:00:00Z",
        modified="2026-12-02T15:30:00Z",
        application="Microsoft Office Word",
    )

    res = clean_file(
        src,
        output_path=out,
        profile=Profile.NORMALIZE,
        normalize_options=opts,
        verify=True,
    )
    assert res.status == FileStatus.OK
    assert res.verified is True
    assert res.remaining_traces == 0

    insp = inspect_file(out)
    values = {f.field: f.value for f in insp.findings}
    assert values["dc:creator"] == "Hanako Sato"
    assert values["cp:lastModifiedBy"] == "Hanako Sato"
    assert values["dcterms:created"] == "2026-12-01T09:00:00Z"
    assert values["dcterms:modified"] == "2026-12-02T15:30:00Z"
    assert values["Application"] == "Microsoft Office Word"
