"""Tests for Layer 4 lossless binary media metadata & C2PA inspection."""

from __future__ import annotations

from noofficeaimark.handlers.media import inspect_image_bytes
from noofficeaimark.models import Severity
from tests.fixtures.generator import (
    make_jpeg_with_metadata,
    make_png_with_metadata,
    make_svg_with_metadata,
    make_webp_with_metadata,
)


def test_inspect_png_c2pa_text_ztxt_exif() -> None:
    data = make_png_with_metadata(
        include_c2pa=True,
        text_comment=("Software", "OpenAI DALL-E"),
        include_ztxt=True,
        include_exif=True,
    )
    findings = inspect_image_bytes(data, "ppt/media/image1.png")
    fields = {f.field: f for f in findings}

    assert "PNG caBX (C2PA)" in fields
    assert fields["PNG caBX (C2PA)"].severity == Severity.HIGH
    assert fields["PNG caBX (C2PA)"].ai_tool_signal is True

    assert "PNG tEXt" in fields
    assert fields["PNG tEXt"].ai_tool_signal is True

    assert "PNG zTXt" in fields
    assert "matplotlib" in fields["PNG zTXt"].value
    assert fields["PNG zTXt"].ai_tool_signal is True

    assert "PNG eXIf" in fields


def test_inspect_jpeg_c2pa_app11_xmp_exif_com() -> None:
    data = make_jpeg_with_metadata(
        include_c2pa_app11=True,
        include_xmp=True,
        include_exif=True,
        include_comment=True,
    )
    findings = inspect_image_bytes(data, "word/media/photo.jpg")
    fields = {f.field: f for f in findings}

    assert "JPEG APP11 (JUMBF/C2PA)" in fields
    assert fields["JPEG APP11 (JUMBF/C2PA)"].severity == Severity.HIGH
    assert fields["JPEG APP11 (JUMBF/C2PA)"].ai_tool_signal is True

    assert "JPEG APP1 (XMP)" in fields
    assert fields["JPEG APP1 (XMP)"].ai_tool_signal is True

    assert "JPEG APP1 (EXIF)" in fields
    assert fields["JPEG APP1 (EXIF)"].ai_tool_signal is True

    assert "JPEG COM" in fields
    assert fields["JPEG COM"].ai_tool_signal is True


def test_inspect_webp_chunks() -> None:
    data = make_webp_with_metadata()
    findings = inspect_image_bytes(data, "ppt/media/banner.webp")
    fields = {f.field: f for f in findings}

    assert "WebP C2PA (C2PA)" in fields
    assert fields["WebP C2PA (C2PA)"].ai_tool_signal is True
    assert "WebP XMP" in fields
    assert fields["WebP XMP"].ai_tool_signal is True
    assert "WebP EXIF" in fields


def test_inspect_svg_metadata_and_comment() -> None:
    data = make_svg_with_metadata()
    findings = inspect_image_bytes(data, "word/media/chart.svg")
    fields = {f.field: f for f in findings}

    assert "SVG XML comment" in fields
    assert fields["SVG XML comment"].ai_tool_signal is True
    assert "SVG <metadata>" in fields
    assert fields["SVG <metadata>"].ai_tool_signal is True
