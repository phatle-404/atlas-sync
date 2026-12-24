"""Shared constants for article conversion."""

from __future__ import annotations

import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
RAW_FILE = PROJECT_ROOT / "data" / "raw" / "articles.json"
OUTPUT_DIR = PROJECT_ROOT / "data" / "markdown"

HEADING_TAGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
RELATED_HEADINGS = frozenset({"related articles", "related documentation"})
CHROME_TAGS = (
    "script",
    "style",
    "noscript",
    "template",
    "nav",
    "header",
    "footer",
    "aside",
    "form",
    "button",
    "input",
    "select",
    "textarea",
    "svg",
    "canvas",
)
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
BARE_DOMAIN_RE = re.compile(
    r"^[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+(?:[/?#].*)?$", re.IGNORECASE
)
MARKDOWN_ESCAPE_RE = re.compile(r"([\\`*_{}\[\]<>])")
SLUG_RE = re.compile(r"[^a-z0-9]+")
IMAGE_PARENT_TAGS = (
    "p",
    "figure",
    "div",
    "strong",
    "span",
    "li",
    "td",
    "th",
    "a",
    "em",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
)
