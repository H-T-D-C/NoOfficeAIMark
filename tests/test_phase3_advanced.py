"""Phase 3 tests: comment stripping, Word tracked-changes acceptance, forensic IDs, customXml whitelist, and complex document regression."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import docx
import openpyxl
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Font, PatternFill
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches
from typer.testing import CliRunner

from noofficeaimark.cli import app
from noofficeaimark.models import CleanOptions, FileStatus, Profile
from noofficeaimark.opc.package import OpcPackage
from noofficeaimark.pipeline import clean_file, inspect_file, verify_file
from tests.fixtures.generator import make_png_with_metadata

runner = CliRunner()


def _build_complex_docx(path: Path) -> Path:
    """Create a rich Word document with table, header/footer, image, comments, revisions, rsids, and 3 customXml parts."""
    doc = docx.Document()
    doc.sections[0].header.paragraphs[0].text = "CONFIDENTIAL HEADER"
    doc.sections[0].footer.paragraphs[0].text = "Page Footer"
    doc.add_heading("Complex Architecture Spec", level=1)
    doc.add_paragraph("Base paragraph content.")

    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Component"
    table.cell(0, 1).text = "Status"
    table.cell(1, 0).text = "Cleaner"
    table.cell(1, 1).text = "Active"

    img_path = path.parent / "_tmp_embed.png"
    img_path.write_bytes(make_png_with_metadata(include_c2pa=True))
    doc.add_picture(str(img_path), width=Inches(1.0))
    img_path.unlink(missing_ok=True)
    doc.save(str(path))

    # Inject tracked changes, inline comment markers, rsid/paraId attrs, comments/people, and customXmls.
    with zipfile.ZipFile(path, "r") as zin:
        doc_xml = zin.read("word/document.xml").decode("utf-8")
        ct_xml = zin.read("[Content_Types].xml").decode("utf-8")
        doc_rels = zin.read("word/_rels/document.xml.rels").decode("utf-8")

    # Add w14 namespace if missing on document root
    if "xmlns:w14=" not in doc_xml:
        doc_xml = doc_xml.replace(
            "<w:document ",
            '<w:document xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" ',
            1,
        )

    rich_xml_fragment = (
        '<w:p w:rsidR="00AA11BB" w:rsidP="00CC22DD" w14:paraId="12345678" w14:textId="87654321">'
        '<w:commentRangeStart w:id="0"/>'
        '<w:r w:rsidRPr="00EE33FF">'
        "<w:rPr><w:b/>"
        '<w:rPrChange w:id="10" w:author="Bob Reviewer" w:date="2026-12-01T10:00:00Z"><w:rPr/></w:rPrChange>'
        "</w:rPr>"
        "<w:t>Keep </w:t></w:r>"
        '<w:ins w:id="11" w:author="Alice Editor" w:date="2026-12-02T11:00:00Z">'
        "<w:r><w:t>AcceptedText</w:t></w:r>"
        "</w:ins>"
        '<w:del w:id="12" w:author="Bob Reviewer" w:date="2026-12-02T12:00:00Z">'
        "<w:r><w:delText>DeletedText</w:delText></w:r>"
        "</w:del>"
        '<w:commentRangeEnd w:id="0"/>'
        '<w:r><w:commentReference w:id="0"/></w:r>'
        "</w:p>"
    )
    doc_xml = doc_xml.replace("</w:body>", rich_xml_fragment + "</w:body>")

    comments_xml = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        b'<w:comment w:id="0" w:author="Claude" w:date="2026-12-02T10:00:00Z">'
        b"<w:p><w:r><w:t>Check this wording</w:t></w:r></w:p>"
        b"</w:comment></w:comments>"
    )
    people_xml = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<w15:people xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml">'
        b'<w15:person w15:author="Bob Reviewer"/>'
        b"</w15:people>"
    )
    # customXml/item1.xml already exists in python-docx (standard Bibliography).
    # Add item2 (AI tool) and item3 (corporate custom schema we want to preserve).
    ai_custom_xml = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<aiTool xmlns="https://ai.example.com/meta"><engine>ChatGPT</engine></aiTool>'
    )
    corp_custom_xml = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<corpDoc xmlns="https://corp.example.com/schema"><docId>DOC-42</docId></corpDoc>'
    )

    ct_additions = (
        '<Override PartName="/word/comments.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"/>'
        '<Override PartName="/word/people.xml" '
        'ContentType="application/vnd.ms-word.people+xml"/>'
    )
    ct_xml = ct_xml.replace("</Types>", ct_additions + "</Types>")

    rels_additions = (
        '<Relationship Id="rId901" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments" '
        'Target="comments.xml"/>'
        '<Relationship Id="rId902" '
        'Type="http://schemas.microsoft.com/office/2011/relationships/people" '
        'Target="people.xml"/>'
        '<Relationship Id="rId903" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml" '
        'Target="../customXml/item2.xml"/>'
        '<Relationship Id="rId904" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml" '
        'Target="../customXml/item3.xml"/>'
    )
    doc_rels = doc_rels.replace("</Relationships>", rels_additions + "</Relationships>")

    buf = io.BytesIO()
    with zipfile.ZipFile(path, "r") as zin, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename == "word/document.xml":
                data = doc_xml.encode("utf-8")
            elif info.filename == "[Content_Types].xml":
                data = ct_xml.encode("utf-8")
            elif info.filename == "word/_rels/document.xml.rels":
                data = doc_rels.encode("utf-8")
            zout.writestr(info, data)
        zout.writestr("word/comments.xml", comments_xml)
        zout.writestr("word/people.xml", people_xml)
        zout.writestr("customXml/item2.xml", ai_custom_xml)
        zout.writestr("customXml/item3.xml", corp_custom_xml)

    path.write_bytes(buf.getvalue())
    return path


def _build_complex_xlsx(path: Path) -> Path:
    """Create a multi-sheet styled Excel workbook with formulas, conditional formatting, autofilter, xr:uid, and comments."""
    wb = openpyxl.Workbook()
    ws1 = wb.active
    assert ws1 is not None
    ws1.title = "Sales"
    ws1.append(["Product", "Amount"])
    ws1.append(["Alpha", 100])
    ws1.append(["Beta", 250])
    ws1.append(["Total", "=SUM(B2:B3)"])

    ws1["A1"].font = Font(bold=True, color="FFFFFF")
    ws1["A1"].fill = PatternFill(start_color="1F4E79", end_color="1F4E79", fill_type="solid")
    ws1["B4"].number_format = "#,##0"
    ws1.auto_filter.ref = "A1:B3"
    ws1.conditional_formatting.add(
        "B2:B3",
        CellIsRule(operator="greaterThan", formula=["150"], stopIfTrue=True),
    )

    ws2 = wb.create_sheet("Summary")
    ws2["A1"] = "Grand Total"
    ws2["B1"] = "=Sales!B4"
    wb.save(str(path))

    # Inject xr:uid on sheet1, threaded comment + person, legacy comment, and ChatGPT theme.
    with zipfile.ZipFile(path, "r") as zin:
        sheet1 = zin.read("xl/worksheets/sheet1.xml").decode("utf-8")
        theme1 = zin.read("xl/theme/theme1.xml").decode("utf-8")
        ct_xml = zin.read("[Content_Types].xml").decode("utf-8")
        wb_rels = zin.read("xl/_rels/workbook.xml.rels").decode("utf-8")

    sheet1 = sheet1.replace(
        "<worksheet ",
        '<worksheet xmlns:xr="http://schemas.microsoft.com/office/spreadsheetml/2014/revision" '
        'xr:uid="{11111111-2222-3333-4444-555555555555}" ',
        1,
    )
    theme1 = theme1.replace('name="Office Theme"', 'name="ChatGPT"', 1)

    threaded_xml = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<ThreadedComments xmlns="http://schemas.microsoft.com/office/spreadsheetml/2018/threadedcomments">'
        b'<threadedComment ref="B2" dT="2026-12-01T10:00:00Z" personId="{AAA}" id="{BBB}">'
        b"<text>Verify Q4 figure</text></threadedComment></ThreadedComments>"
    )
    person_xml = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<personList xmlns="http://schemas.microsoft.com/office/spreadsheetml/2018/threadedcomments">'
        b'<person displayName="Carol Analyst" id="{AAA}" userId="carol@example.com"/>'
        b"</personList>"
    )
    ct_xml = ct_xml.replace(
        "</Types>",
        '<Override PartName="/xl/persons/person.xml" '
        'ContentType="application/vnd.ms-excel.person+xml"/>'
        '<Override PartName="/xl/threadedComments/threadedComment1.xml" '
        'ContentType="application/vnd.ms-excel.threadedcomments+xml"/>'
        "</Types>",
    )
    wb_rels = wb_rels.replace(
        "</Relationships>",
        '<Relationship Id="rId99" '
        'Type="http://schemas.microsoft.com/office/2017/10/relationships/person" '
        'Target="persons/person.xml"/>'
        "</Relationships>",
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(path, "r") as zin, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename == "xl/worksheets/sheet1.xml":
                data = sheet1.encode("utf-8")
            elif info.filename == "xl/theme/theme1.xml":
                data = theme1.encode("utf-8")
            elif info.filename == "[Content_Types].xml":
                data = ct_xml.encode("utf-8")
            elif info.filename == "xl/_rels/workbook.xml.rels":
                data = wb_rels.encode("utf-8")
            zout.writestr(info, data)
        zout.writestr("xl/persons/person.xml", person_xml)
        zout.writestr("xl/threadedComments/threadedComment1.xml", threaded_xml)

    path.write_bytes(buf.getvalue())
    return path


def _build_complex_pptx(path: Path) -> Path:
    """Create a multi-slide PPTX with chart, table, speaker notes, comments, and p14 creationId."""
    prs = Presentation()
    s1 = prs.slides.add_slide(prs.slide_layouts[5])
    if s1.shapes.title:
        s1.shapes.title.text = "Slide One"
    chart_data = CategoryChartData()
    chart_data.categories = ["A", "B"]
    chart_data.add_series("Series 1", (10, 25))
    s1.shapes.add_chart(
        XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(2), Inches(5), Inches(3), chart_data
    )
    s1.notes_slide.notes_text_frame.text = "Speaker note: AI-generated image reference"

    s2 = prs.slides.add_slide(prs.slide_layouts[5])
    if s2.shapes.title:
        s2.shapes.title.text = "Slide Two"
    tbl = s2.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(4), Inches(1.5)).table
    tbl.cell(0, 0).text = "Metric"
    tbl.cell(0, 1).text = "Target"
    tbl.cell(1, 0).text = "Latency"
    tbl.cell(1, 1).text = "<100ms"
    prs.save(str(path))

    with zipfile.ZipFile(path, "r") as zin:
        slide1 = zin.read("ppt/slides/slide1.xml").decode("utf-8")
        ct_xml = zin.read("[Content_Types].xml").decode("utf-8")
        pres_rels = zin.read("ppt/_rels/presentation.xml.rels").decode("utf-8")

    # Inject p14:creationId / p14:modId extLst in slide1 + commentAuthors.xml
    ext_lst = (
        '<p:extLst xmlns:p14="http://schemas.microsoft.com/office/powerpoint/2010/main">'
        '<p:ext uri="{BB962C8B-B14F-4D97-AF65-F5344CB8AC3E}">'
        '<p14:creationId val="987654321"/>'
        '<p14:modId val="123456789"/>'
        "</p:ext></p:extLst>"
    )
    slide1 = slide1.replace("</p:sld>", ext_lst + "</p:sld>")

    comment_authors_xml = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<p:cmAuthorLst xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
        b'<p:cmAuthor id="0" name="Dave Presenter" initials="DP" lastIdx="1" clrIdx="0"/>'
        b"</p:cmAuthorLst>"
    )
    ct_xml = ct_xml.replace(
        "</Types>",
        '<Override PartName="/ppt/commentAuthors.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.presentationml.commentAuthors+xml"/>'
        "</Types>",
    )
    pres_rels = pres_rels.replace(
        "</Relationships>",
        '<Relationship Id="rId999" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/commentAuthors" '
        'Target="commentAuthors.xml"/>'
        "</Relationships>",
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(path, "r") as zin, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename == "ppt/slides/slide1.xml":
                data = slide1.encode("utf-8")
            elif info.filename == "[Content_Types].xml":
                data = ct_xml.encode("utf-8")
            elif info.filename == "ppt/_rels/presentation.xml.rels":
                data = pres_rels.encode("utf-8")
            zout.writestr(info, data)
        zout.writestr("ppt/commentAuthors.xml", comment_authors_xml)

    path.write_bytes(buf.getvalue())
    return path


def test_complex_docx_strip_comments_accept_revisions_forensic_ids_and_whitelist(
    tmp_path: Path,
) -> None:
    src = _build_complex_docx(tmp_path / "complex.docx")
    out = tmp_path / "complex_clean.docx"
    opts = CleanOptions(
        strip_comments=True,
        accept_revisions=True,
        strip_forensic_ids=True,
        preserve_custom_xml_namespaces=("https://corp.example.com/schema",),
    )

    res = clean_file(src, output_path=out, profile=Profile.STRICT, clean_options=opts, verify=True)
    assert res.status == FileStatus.OK
    assert res.verified is True
    assert (
        verify_file(
            out,
            profile=Profile.STRICT,
            preserve_custom_xml_namespaces=opts.preserve_custom_xml_namespaces,
        ).passed
        is True
    )

    pkg = OpcPackage.from_path(out)
    assert pkg.validate_opc_integrity() == []

    # Comments & people removed cleanly
    assert not pkg.has_part("word/comments.xml")
    assert not pkg.has_part("word/people.xml")
    doc_xml = pkg.read_bytes("word/document.xml").decode("utf-8")
    assert "commentRangeStart" not in doc_xml
    assert "commentReference" not in doc_xml

    # Tracked changes accepted cleanly: insertion kept, deletion & format history removed
    assert "AcceptedText" in doc_xml
    assert "DeletedText" not in doc_xml
    assert "<w:ins" not in doc_xml
    assert "<w:del" not in doc_xml
    assert "rPrChange" not in doc_xml

    # All forensic IDs stripped
    assert "rsid" not in doc_xml
    assert "paraId" not in doc_xml
    settings_xml = pkg.read_bytes("word/settings.xml").decode("utf-8")
    assert "rsids" not in settings_xml
    assert "docId" not in settings_xml

    # CustomXml whitelist: standard Bibliography (item1) + user-preserved corp (item3) kept; AI (item2) removed
    assert pkg.has_part("customXml/item1.xml")
    assert not pkg.has_part("customXml/item2.xml")
    assert pkg.has_part("customXml/item3.xml")

    # Document structure (header, footer, heading, table, accepted text) intact in python-docx
    reopened = docx.Document(str(out))
    assert reopened.sections[0].header.paragraphs[0].text == "CONFIDENTIAL HEADER"
    assert reopened.sections[0].footer.paragraphs[0].text == "Page Footer"
    body_text = "\n".join(p.text for p in reopened.paragraphs)
    assert "Complex Architecture Spec" in body_text
    assert "Keep AcceptedText" in body_text
    assert len(reopened.tables) == 1
    assert reopened.tables[0].cell(1, 0).text == "Cleaner"

    # Idempotency check
    out2 = tmp_path / "complex_clean_pass2.docx"
    r2 = clean_file(out, output_path=out2, profile=Profile.STRICT, clean_options=opts, verify=True)
    assert r2.actions == []
    assert out.read_bytes() == out2.read_bytes()


def test_strip_all_custom_xml_removes_even_standard_bibliography(tmp_path: Path) -> None:
    src = _build_complex_docx(tmp_path / "all_cxml.docx")
    out = tmp_path / "all_cxml_clean.docx"
    opts = CleanOptions(strip_all_custom_xml=True)

    res = clean_file(
        src, output_path=out, profile=Profile.AI_TRACES, clean_options=opts, verify=True
    )
    assert res.status == FileStatus.OK
    assert res.verified is True

    pkg = OpcPackage.from_path(out)
    assert pkg.validate_opc_integrity() == []
    assert not any(p.lower().startswith("customxml/") for p in pkg.list_parts())


def test_complex_xlsx_formulas_styles_calcid_xruid_and_threaded_comments(tmp_path: Path) -> None:
    src = _build_complex_xlsx(tmp_path / "complex.xlsx")

    # Inspect catches calcPr/@calcId=124519 and xr:uid
    insp = inspect_file(src)
    fields = {f.field for f in insp.findings}
    assert "calcPr/@calcId" in fields
    assert "xr:uid" in fields

    out = tmp_path / "complex_clean.xlsx"
    opts = CleanOptions(strip_comments=True, strip_forensic_ids=True)
    res = clean_file(src, output_path=out, profile=Profile.STRICT, clean_options=opts, verify=True)
    assert res.status == FileStatus.OK
    assert res.verified is True

    pkg = OpcPackage.from_path(out)
    assert pkg.validate_opc_integrity() == []
    assert not pkg.has_part("xl/persons/person.xml")
    assert not pkg.has_part("xl/threadedComments/threadedComment1.xml")

    wb_xml = pkg.read_bytes("xl/workbook.xml").decode("utf-8")
    assert "calcId=" not in wb_xml
    assert 'fullCalcOnLoad="1"' in wb_xml
    sheet1_xml = pkg.read_bytes("xl/worksheets/sheet1.xml").decode("utf-8")
    assert "uid=" not in sheet1_xml

    # Reopen with openpyxl: sheets, formulas, styles, autofilter, conditional formatting all intact
    wb = openpyxl.load_workbook(str(out))
    assert wb.sheetnames == ["Sales", "Summary"]
    assert wb["Sales"]["B4"].value == "=SUM(B2:B3)"
    assert wb["Sales"]["B4"].number_format == "#,##0"
    assert wb["Sales"].auto_filter.ref == "A1:B3"
    assert len(wb["Sales"].conditional_formatting) == 1
    assert wb["Summary"]["B1"].value == "=Sales!B4"

    # Idempotency check
    out2 = tmp_path / "complex_clean_pass2.xlsx"
    r2 = clean_file(out, output_path=out2, profile=Profile.STRICT, clean_options=opts, verify=True)
    assert r2.actions == []
    assert out.read_bytes() == out2.read_bytes()


def test_complex_pptx_notes_comments_p14_ids_and_embedded_chart(tmp_path: Path) -> None:
    src = _build_complex_pptx(tmp_path / "complex.pptx")

    insp = inspect_file(src)
    fields = {f.field for f in insp.findings}
    assert "p14:creationId / modId" in fields
    assert "visible text caption" in fields  # from speaker notes

    out = tmp_path / "complex_clean.pptx"
    opts = CleanOptions(strip_comments=True, strip_forensic_ids=True)
    res = clean_file(src, output_path=out, profile=Profile.STRICT, clean_options=opts, verify=True)
    assert res.status == FileStatus.OK
    assert res.verified is True
    assert len(res.advisories) == 1

    pkg = OpcPackage.from_path(out)
    assert pkg.validate_opc_integrity() == []
    assert not pkg.has_part("ppt/commentAuthors.xml")

    slide1_xml = pkg.read_bytes("ppt/slides/slide1.xml").decode("utf-8")
    assert "creationId" not in slide1_xml
    assert "modId" not in slide1_xml

    # Reopen in python-pptx: slides, chart, table, and speaker notes preserved
    prs = Presentation(str(out))
    assert len(prs.slides) == 2
    assert prs.slides[0].shapes.title.text == "Slide One"
    assert any(s.has_chart for s in prs.slides[0].shapes)
    assert "Speaker note:" in prs.slides[0].notes_slide.notes_text_frame.text
    assert prs.slides[1].shapes.title.text == "Slide Two"
    tables = [s.table for s in prs.slides[1].shapes if s.has_table]
    assert len(tables) == 1
    assert tables[0].cell(1, 1).text == "<100ms"


def test_cli_phase3_flags(tmp_path: Path) -> None:
    src = _build_complex_docx(tmp_path / "cli_p3.docx")
    out = tmp_path / "cli_p3_clean.docx"

    r = runner.invoke(
        app,
        [
            "clean",
            str(src),
            "-o",
            str(out),
            "--profile",
            "strict",
            "--strip-comments",
            "--accept-revisions",
            "--strip-forensic-ids",
            "--preserve-custom-xml-ns",
            "https://corp.example.com/schema",
            "--format",
            "json",
        ],
    )
    assert r.exit_code == 0
    payload = json.loads(r.stdout)
    assert payload["summary"]["all_verified"] is True

    pkg = OpcPackage.from_path(out)
    assert pkg.has_part("customXml/item3.xml")
    assert not pkg.has_part("word/comments.xml")
