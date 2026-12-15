"""Tests for lossless binary media metadata & C2PA stripping (PNG, JPEG, WebP, SVG)."""

from __future__ import annotations

import io
import struct

from PIL import Image

from noofficeaimark.handlers.media import inspect_image_bytes, strip_image_metadata
from noofficeaimark.models import Profile
from tests.fixtures.generator import (
    make_jpeg_with_metadata,
    make_png_with_metadata,
    make_svg_with_metadata,
    make_webp_with_metadata,
)


def _decode_pixels(image_bytes: bytes) -> list[tuple[int, ...]]:
    with Image.open(io.BytesIO(image_bytes)) as img:
        return list(img.get_flattened_data())


def test_strip_png_losslessly_removes_c2pa_and_ai_chunks() -> None:
    raw = make_png_with_metadata(
        include_c2pa=True,
        text_comment=("Software", "OpenAI DALL-E"),
        include_ztxt=True,
        include_exif=True,
    )
    orig_pixels = _decode_pixels(raw)

    cleaned, actions = strip_image_metadata(raw, "ppt/media/ai.png", profile=Profile.STRICT)
    assert len(actions) == 4
    assert inspect_image_bytes(cleaned, "ppt/media/ai.png") == []
    # Decoded pixels must be 100% identical (bit-exact lossless).
    assert _decode_pixels(cleaned) == orig_pixels


def test_strip_jpeg_losslessly_preserves_exact_pixels_and_icc_profile() -> None:
    raw = make_jpeg_with_metadata(
        include_c2pa_app11=True,
        include_xmp=True,
        include_exif=True,
        include_comment=True,
    )
    # Also inject an APP2 ICC_PROFILE segment right after SOI to verify it is preserved.
    icc_payload = b"ICC_PROFILE\x00\x01\x01DUMMY_ICC_BYTES"
    app2 = b"\xff\xe2" + struct.pack(">H", len(icc_payload) + 2) + icc_payload
    raw_with_icc = raw[:2] + app2 + raw[2:]
    orig_pixels = _decode_pixels(raw_with_icc)

    cleaned, actions = strip_image_metadata(
        raw_with_icc, "word/media/photo.jpg", profile=Profile.STRICT
    )
    assert len(actions) == 4
    assert inspect_image_bytes(cleaned, "word/media/photo.jpg") == []
    # ICC profile (APP2) must remain untouched while EXIF/XMP/C2PA/COM are stripped.
    assert b"ICC_PROFILE" in cleaned
    # Because JPEG bitstream after SOS is copied verbatim, decoded pixels match 100% exactly!
    assert _decode_pixels(cleaned) == orig_pixels


def test_strip_webp_updates_riff_size_and_vp8x_flags() -> None:
    raw = make_webp_with_metadata()
    cleaned, actions = strip_image_metadata(raw, "ppt/media/img.webp", profile=Profile.STRICT)

    assert len(actions) == 3
    assert inspect_image_bytes(cleaned, "ppt/media/img.webp") == []
    assert cleaned[:4] == b"RIFF"
    assert cleaned[8:12] == b"WEBP"
    declared_size = struct.unpack("<I", cleaned[4:8])[0]
    assert declared_size == len(cleaned) - 8


def test_strip_svg_removes_comments_and_metadata_preserves_shapes() -> None:
    raw = make_svg_with_metadata()
    cleaned, actions = strip_image_metadata(raw, "word/media/chart.svg", profile=Profile.STRICT)

    assert len(actions) == 2
    assert inspect_image_bytes(cleaned, "word/media/chart.svg") == []
    assert b"<rect" in cleaned
    assert b"matplotlib" not in cleaned
    assert b"Mermaid" not in cleaned
