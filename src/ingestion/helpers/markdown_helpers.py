"""Helpers for rendering Markdown and article metadata."""

from __future__ import annotations

import json
import re
import unicodedata
from html import escape
from typing import Protocol, cast

from bs4.element import Tag
from markdownify import MarkdownConverter

from src.ingestion.helpers.constants import MARKDOWN_ESCAPE_RE, SLUG_RE
from src.ingestion.models import Article


class _MarkdownConverterBase(Protocol):
    """Base method used from markdownify's incomplete type stub."""

    def convert_a(self, el: Tag, text: str, parent_tags: set[str]) -> str: ...


class ArticleMarkdownConverter(MarkdownConverter):
    """Preserve empty anchor elements that markdownify normally drops."""

    def convert_a(self, el: Tag, text: str, parent_tags: set[str]) -> str:
        anchor_id = el.get("id")
        anchor_html = ""
        if isinstance(anchor_id, str) and anchor_id:
            anchor_html = f'<a id="{escape(anchor_id, quote=True)}"></a>'

        href = el.get("href")
        if not isinstance(href, str) or not href:
            return anchor_html + text

        base = cast("_MarkdownConverterBase", super())
        return anchor_html + base.convert_a(el, text, parent_tags)


def code_language(pre: Tag) -> str:
    """Return a Markdown fence language for a ``<pre>`` element."""
    code = pre.find("code")
    node = code if isinstance(code, Tag) else pre
    candidates: list[object] = [pre.get("data-language"), node.get("data-language")]
    for element in (node, pre):
        for class_name in element.get_attribute_list("class"):
            if class_name.startswith("language-"):
                candidates.append(class_name.removeprefix("language-"))

    for candidate in candidates:
        if not isinstance(candidate, str):
            continue
        language = candidate.strip()
        if not language or language.casefold() in {"auto", "none", "text"}:
            continue
        if re.fullmatch(r"[A-Za-z0-9_+-]+", language):
            return language
    return ""


def normalize_markdown(markdown: str) -> str:
    """Normalize line endings and trim leading/trailing whitespace."""
    text = markdown.replace("\r\n", "\n").replace("\r", "\n").strip()
    return f"{text}\n" if text else ""


def escape_markdown_text(value: str) -> str:
    """Escape Markdown punctuation in a plain text value."""
    return MARKDOWN_ESCAPE_RE.sub(r"\\\1", value)


def build_frontmatter(article: Article) -> str:
    """Build the YAML frontmatter block for an article."""
    updated_at = article.updated_at.isoformat().replace("+00:00", "Z")
    section_id = "null" if article.section_id is None else str(article.section_id)
    labels = json.dumps(list(article.labels), ensure_ascii=False)
    lines = [
        "---",
        f"id: {article.id}",
        f"title: {json.dumps(article.title, ensure_ascii=False)}",
        f"source_url: {json.dumps(article.source_url, ensure_ascii=False)}",
        f"updated_at: {json.dumps(updated_at, ensure_ascii=False)}",
        f"locale: {json.dumps(article.locale, ensure_ascii=False)}",
        f"section_id: {section_id}",
        f"labels: {labels}",
        "---",
    ]
    return "\n".join(lines)


def slugify(value: str) -> str:
    """Create a lowercase ASCII URL/filename slug."""
    normalized = (
        unicodedata.normalize("NFKD", value)
        .encode("ascii", "ignore")
        .decode("ascii")
        .lower()
    )
    slug = SLUG_RE.sub("-", normalized).strip("-")
    return slug[:80].rstrip("-") or "article"


def article_filename(article: Article) -> str:
    """Return the stable output filename for an article."""
    return f"{slugify(article.title)}-{article.id}.md"
