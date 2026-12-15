"""Tests for recursive cleaning of embedded OOXML files (e.g. PPTX chart workbooks)."""

from __future__ import annotations

from pathlib import Path

from pptx import Presentation

from noofficeaimark.models import FileStatus, Profile
from noofficeaimark.opc.package import OpcPackage
from noofficeaimark.pipeline import clean_file, inspect_bytes, verify_file
from tests.fixtures.generator import make_chatgpt_style_pptx, make_python_pptx


def test_clean_python_pptx_recursively_cleans_embedded_chart_xlsx(tmp_path: Path) -> None:
    src = make_python_pptx(tmp_path / "deck.pptx", with_chart=True)
    out = tmp_path / "deck_clean.pptx"

    res = clean_file(src, output_path=out, profile=Profile.AI_TRACES, verify=True)
    assert res.status == FileStatus.OK
    assert res.verified is True
    assert res.remaining_traces == 0
    assert any(a.nested_in and "ppt/embeddings/" in a.nested_in for a in res.actions)

    # Confirm the embedded .xlsx itself is clean and passes verify
    pkg = OpcPackage.from_path(out)
    assert pkg.validate_opc_integrity() == []
    embedded_parts = [
        p for p in pkg.list_parts() if "/embeddings/" in p.lower() and p.endswith(".xlsx")
    ]
    assert len(embedded_parts) == 1
    embedded_insp = inspect_bytes(pkg.read_bytes(embedded_parts[0]), embedded_parts[0])
    assert embedded_insp.ai_trace_count == 0

    # Confirm presentation & chart still open cleanly in python-pptx
    prs = Presentation(str(out))
    assert len(prs.slides) == 1
    assert prs.slides[0].shapes.title is not None
    assert prs.slides[0].shapes.title.text == "Growth Overview"
    assert any(shape.has_chart for shape in prs.slides[0].shapes)


def test_clean_chatgpt_style_pptx_all_layers_keeps_visible_caption_as_advisory(
    tmp_path: Path,
) -> None:
    src = make_chatgpt_style_pptx(tmp_path / "chatgpt_deck.pptx")
    out = tmp_path / "chatgpt_deck_clean.pptx"

    res = clean_file(src, output_path=out, profile=Profile.AI_TRACES, verify=True)
    assert res.status == FileStatus.OK
    assert res.verified is True
    assert res.remaining_traces == 0

    # Visible caption must NOT be auto-deleted; it must be reported as an advisory
    assert len(res.advisories) == 1
    assert "AI-generated image" in res.advisories[0].value

    vr = verify_file(out, profile=Profile.AI_TRACES)
    assert vr.passed is True
    assert len(vr.advisories) == 1

    # Also test strict mode on the same complex deck
    out_strict = tmp_path / "chatgpt_deck_strict.pptx"
    res_strict = clean_file(src, output_path=out_strict, profile=Profile.STRICT, verify=True)
    assert res_strict.status == FileStatus.OK
    assert res_strict.verified is True
    assert verify_file(out_strict, profile=Profile.STRICT).passed is True
