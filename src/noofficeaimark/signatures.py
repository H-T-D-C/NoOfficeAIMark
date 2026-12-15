"""Known AI/programmatic Office generator signatures and detection heuristics."""

from __future__ import annotations

import re

SUPPORTED_EXTENSIONS: frozenset[str] = frozenset({".docx", ".xlsx", ".pptx"})

# Known library, tool, and AI platform signatures found in docProps, themes, comments, etc.
TOOL_SIGNATURE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("python-docx", re.compile(r"\bpython-docx\b", re.IGNORECASE)),
    ("python-pptx", re.compile(r"\bpython-pptx\b", re.IGNORECASE)),
    ("openpyxl", re.compile(r"\bopenpyxl\b", re.IGNORECASE)),
    ("XlsxWriter", re.compile(r"\bxlsxwriter\b", re.IGNORECASE)),
    ("PptxGenJS", re.compile(r"\bpptxgenjs\b", re.IGNORECASE)),
    ("python-pptx default author", re.compile(r"\bsteve\s+canny\b", re.IGNORECASE)),
    ("docx (npm) default author", re.compile(r"^\s*un-named\s*$", re.IGNORECASE)),
    ("Apache POI", re.compile(r"\bapache\s+poi\b", re.IGNORECASE)),
    ("LibreOffice", re.compile(r"\blibreoffice\b", re.IGNORECASE)),
    ("OpenOffice", re.compile(r"\bopenoffice\b", re.IGNORECASE)),
    ("Pandoc", re.compile(r"\bpandoc\b", re.IGNORECASE)),
    ("ExcelJS", re.compile(r"\bexceljs\b", re.IGNORECASE)),
    ("ClosedXML", re.compile(r"\bclosedxml\b", re.IGNORECASE)),
    ("EPPlus", re.compile(r"\bepplus\b", re.IGNORECASE)),
    ("Aspose", re.compile(r"\baspose\b", re.IGNORECASE)),
    ("ChatGPT / OpenAI", re.compile(r"\b(chatgpt|openai|dall-?e)\b", re.IGNORECASE)),
    ("Claude / Anthropic", re.compile(r"\b(claude|anthropic)\b", re.IGNORECASE)),
    (
        "Microsoft Copilot / Designer",
        re.compile(r"\b(copilot|microsoft\s+designer)\b", re.IGNORECASE),
    ),
    ("Google Gemini", re.compile(r"\bgemini\b", re.IGNORECASE)),
    ("Generator phrase", re.compile(r"\bgenerated\s+(by|using|with)\b", re.IGNORECASE)),
    ("Sandbox user", re.compile(r"^\s*(sandbox|root|ubuntu|antigravity)\s*$", re.IGNORECASE)),
)

# Known hardcoded template timestamps embedded by Office libraries.
TEMPLATE_TIMESTAMP_PREFIXES: tuple[tuple[str, str], ...] = (
    ("2013-12-23T23:15:00", "python-docx default template timestamp (2013-12-23)"),
    ("2013-01-", "python-pptx default template timestamp (2013-01)"),
    ("1980-01-01", "ZIP/DOS epoch default timestamp (1980-01-01)"),
    ("1970-01-01", "Unix epoch default timestamp (1970-01-01)"),
    ("2006-09-16T00:00:00", "Legacy OOXML template timestamp (2006-09-16)"),
)

# Known hardcoded Word template forensic IDs (e.g. python-docx default template).
KNOWN_TEMPLATE_RSID_ROOTS: dict[str, str] = {
    "00B47730": "python-docx default template rsidRoot (00B47730)",
}
KNOWN_TEMPLATE_DOC_IDS: dict[str, str] = {
    "24062061": "python-docx default template w14:docId (24062061)",
}

# Known hardcoded Excel calcPr/@calcId values emitted by openpyxl and XlsxWriter.
KNOWN_EXCEL_TEMPLATE_CALC_IDS: dict[str, str] = {
    "124519": "openpyxl/XlsxWriter hardcoded calcPr/@calcId (124519)",
}

# Theme names that leak AI or generator tools (e.g. ChatGPT Excel color theme).
THEME_TOOL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("ChatGPT", re.compile(r"\bchatgpt\b", re.IGNORECASE)),
    ("OpenAI", re.compile(r"\bopenai\b", re.IGNORECASE)),
    ("Claude", re.compile(r"\bclaude\b", re.IGNORECASE)),
    ("Anthropic", re.compile(r"\banthropic\b", re.IGNORECASE)),
    ("Copilot", re.compile(r"\bcopilot\b", re.IGNORECASE)),
    ("Gemini", re.compile(r"\bgemini\b", re.IGNORECASE)),
    ("PptxGenJS", re.compile(r"\bpptxgenjs\b", re.IGNORECASE)),
    ("python-docx", re.compile(r"\bpython-docx\b", re.IGNORECASE)),
    ("python-pptx", re.compile(r"\bpython-pptx\b", re.IGNORECASE)),
    ("openpyxl", re.compile(r"\bopenpyxl\b", re.IGNORECASE)),
)

# Heuristics for AI image-generation prompts leaked into Alt Text (descr / title).
_UNDERSCORE_SLUG_RE = re.compile(r"^[a-z0-9]+(?:_[a-z0-9]+){4,}", re.IGNORECASE)
_AI_ALT_KEYWORD_RE = re.compile(
    r"\b(ai[- ]generated|dall-?e|midjourney|stable\s+diffusion|chatgpt|openai|"
    r"microsoft\s+designer|photorealistic|close[- ]to[- ]medium\s+shot|prompt:)\b",
    re.IGNORECASE,
)

# Visible captions auto-inserted by AI tools (advisory only; never auto-deleted).
VISIBLE_AI_CAPTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bai[- ]generated\s+image\b", re.IGNORECASE),
    re.compile(r"\bgenerated\s+(?:with|by)\s+ai\b", re.IGNORECASE),
    re.compile(r"\bcreated\s+(?:with|by)\s+ai\b", re.IGNORECASE),
    re.compile(r"AI(?:によって|で)?生成された画像"),
)

# Standard Microsoft Office customXml namespaces (protected unless --strip-all-custom-xml is set).
STANDARD_CUSTOM_XML_NAMESPACE_PREFIXES: tuple[str, ...] = (
    "http://schemas.openxmlformats.org/officeDocument/2006/bibliography",
    "http://schemas.openxmlformats.org/officeDocument/2006/custom-properties",
    "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
    "http://schemas.microsoft.com/office/2006/coverPageProps",
    "http://schemas.microsoft.com/office/2006/metadata/",
    "http://schemas.microsoft.com/office/2006/activeX",
    "http://schemas.microsoft.com/office/2009/07/customui",
    "http://schemas.microsoft.com/office/word/2010/wordprocessingCanvas",
    "http://schemas.microsoft.com/office/word/2012/wordprocessingDrawing",
    "http://schemas.microsoft.com/office/2020/mipLabels",
)

# Image metadata keywords that strongly indicate AI or programmatic generation.
IMAGE_AI_METADATA_RE = re.compile(
    r"(c2pa|jumbf|content\s+credentials|openai|chatgpt|dall-?e|anthropic|claude|"
    r"microsoft\s+designer|azure\s+openai|responsible\s+ai|generated\s+with\s+ai|"
    r"ai[- ]generated|midjourney|stable\s+diffusion|comfyui|automatic1111|"
    r"matplotlib|graphviz|mermaid|pillow|cairo|inkscape)",
    re.IGNORECASE,
)


def match_tool_signature(value: str) -> str | None:
    """Return the matched tool label if value contains a known generator signature."""
    if not value:
        return None
    for label, pattern in TOOL_SIGNATURE_PATTERNS:
        if pattern.search(value):
            return label
    return None


def match_template_timestamp(value: str) -> str | None:
    """Return explanation if an ISO timestamp matches a known fixed library template date."""
    if not value:
        return None
    stripped = value.strip()
    for prefix, reason in TEMPLATE_TIMESTAMP_PREFIXES:
        if stripped.startswith(prefix):
            return reason
    return None


def match_theme_tool_name(name: str) -> str | None:
    """Return matched tool label if a theme name indicates AI/programmatic generation."""
    if not name:
        return None
    for label, pattern in THEME_TOOL_PATTERNS:
        if pattern.search(name):
            return label
    return None


def is_prompt_like_alt_text(text: str) -> str | None:
    """Detect whether an image/shape Alt Text looks like a leaked AI generation prompt."""
    if not text:
        return None
    stripped = text.strip()
    if _UNDERSCORE_SLUG_RE.match(stripped) and len(stripped) >= 25:
        return "Underscore-joined AI prompt slug in Alt Text"
    match = _AI_ALT_KEYWORD_RE.search(stripped)
    if match:
        return f"AI image keyword ('{match.group(0)}') found in Alt Text"
    return None


def match_visible_ai_caption(text: str) -> str | None:
    """Return the matched phrase if visible text contains an AI-generated caption."""
    if not text:
        return None
    for pattern in VISIBLE_AI_CAPTION_PATTERNS:
        match = pattern.search(text)
        if match:
            return match.group(0)
    return None


def truncate_value(value: str, max_len: int = 120) -> str:
    """Normalize whitespace and truncate long values for readable reports."""
    collapsed = " ".join(value.split())
    if len(collapsed) <= max_len:
        return collapsed
    return collapsed[: max_len - 3] + "..."
