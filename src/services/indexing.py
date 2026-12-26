"""Prepare Markdown content and metadata for Vector Store indexing."""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import tiktoken
from openai.types.vector_stores import VectorStoreFile

from src.integrations.openai_vector_store import (
    UPLOAD_MAX_OVERLAP_TOKENS,
    UPLOAD_MAX_TOKENS_PER_CHUNK,
)

TIKTOKEN_ENCODING_NAME = "cl100k_base"
INDEX_ARTICLE_URL_REPEAT_TOKENS = 200

_ARTICLE_URL_LINE_RE = re.compile(r"(?m)^Article URL:\s*(\S+)\s*$")
_FRONTMATTER_SOURCE_URL_RE = re.compile(r'(?m)^source_url:\s*"?([^"\n]+)"?\s*$')
_FRONTMATTER_ID_RE = re.compile(r'(?m)^id:\s*"?([^"\n]+?)"?\s*$')
_ATTACHMENT_URL_PATTERN = r"https://support\.optisigns\.com/hc/article_attachments/\d+"
_LINKED_ATTACHMENT_IMAGE_RE = re.compile(
    r"\[!\[([^\]]*)\]\("
    + _ATTACHMENT_URL_PATTERN
    + r"\)\]\("
    + _ATTACHMENT_URL_PATTERN
    + r"\)"
)
_ATTACHMENT_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(" + _ATTACHMENT_URL_PATTERN + r"\)")
_ATTACHMENT_LINK_RE = re.compile(r"\[([^\]]*)\]\(" + _ATTACHMENT_URL_PATTERN + r"\)")
_RAW_ATTACHMENT_URL_RE = re.compile(_ATTACHMENT_URL_PATTERN)


@dataclass(frozen=True)
class IndexedMarkdown:
    """One Markdown file ready for upload and diffing."""

    file_name: str
    index_content: str
    content_hash: str
    article_id: str | None
    source_url: str | None
    estimated_chunks: int


@lru_cache(maxsize=1)
def _get_encoding() -> tiktoken.Encoding:
    return tiktoken.get_encoding(TIKTOKEN_ENCODING_NAME)


def count_tokens(text: str) -> int:
    """Count tokens with the configured tiktoken encoding."""
    if not text:
        return 0
    return len(_get_encoding().encode(text))


def estimate_chunk_count(
    text: str,
    max_tokens_per_chunk: int = UPLOAD_MAX_TOKENS_PER_CHUNK,
    max_overlap_tokens: int = UPLOAD_MAX_OVERLAP_TOKENS,
) -> int:
    """Estimate static chunk count for the given text."""
    if max_overlap_tokens < 0 or max_overlap_tokens > max_tokens_per_chunk // 2:
        raise ValueError(
            "max_overlap_tokens must be between 0 and half of max_tokens_per_chunk"
        )
    if not text.strip():
        return 0
    total_tokens = count_tokens(text)
    if total_tokens == 0:
        return 0
    if total_tokens <= max_tokens_per_chunk:
        return 1
    step = max_tokens_per_chunk - max_overlap_tokens
    return 1 + math.ceil((total_tokens - max_tokens_per_chunk) / step)


def _split_frontmatter(text: str) -> tuple[str, str]:
    if not text.startswith("---\n"):
        return "", text
    end = text.find("\n---\n", 4)
    if end == -1:
        return "", text
    marker_end = end + len("\n---\n")
    return text[:marker_end], text[marker_end:]


def _extract_article_url(text: str) -> str | None:
    match = _ARTICLE_URL_LINE_RE.search(text)
    if match:
        return match.group(1)
    match = _FRONTMATTER_SOURCE_URL_RE.search(text)
    if match:
        return match.group(1).strip()
    return None


def _extract_article_id(frontmatter: str) -> str | None:
    match = _FRONTMATTER_ID_RE.search(frontmatter)
    if match:
        return match.group(1).strip() or None
    return None


def _strip_attachment_ids(text: str) -> str:
    def image_replacement(match: re.Match[str]) -> str:
        alt = match.group(1).strip()
        return f"[Image: {alt}]" if alt else "[Image]"

    def link_replacement(match: re.Match[str]) -> str:
        label = match.group(1).strip()
        return label or "[Attachment]"

    text = _LINKED_ATTACHMENT_IMAGE_RE.sub(image_replacement, text)
    text = _ATTACHMENT_IMAGE_RE.sub(image_replacement, text)
    text = _ATTACHMENT_LINK_RE.sub(link_replacement, text)
    return _RAW_ATTACHMENT_URL_RE.sub("[Attachment]", text)


def _split_long_line(line: str, max_tokens: int) -> list[str]:
    """Split a very long non-code line so markers stay close to the text."""
    if count_tokens(line) <= max_tokens:
        return [line]
    parts: list[str] = []
    current: list[str] = []
    current_tokens = 0
    for word in line.split(" "):
        word_tokens = count_tokens(word + " ")
        if current and current_tokens + word_tokens > max_tokens:
            parts.append(" ".join(current))
            current = []
            current_tokens = 0
        current.append(word)
        current_tokens += word_tokens
    if current:
        parts.append(" ".join(current))
    return parts or [line]


def _inject_article_url_markers(body: str, article_url: str) -> str:
    marker = f"Article URL: {article_url}"
    out: list[str] = []
    fence: str | None = None
    marker_seen = False
    tokens_since_marker = 0

    def append_line(line: str) -> None:
        if line == "" and out and out[-1] == "":
            return
        out.append(line)

    def insert_marker() -> None:
        while out and out[-1] == "":
            out.pop()
        if out:
            out.append("")
        out.append(marker)
        out.append("")

    for line in body.splitlines():
        stripped = line.strip()
        if fence is not None:
            append_line(line)
            tokens_since_marker += count_tokens(line + "\n")
            if stripped.startswith(fence):
                fence = None
            continue
        if stripped.startswith("```") or stripped.startswith("~~~"):
            fence = stripped[:3]
            append_line(line)
            tokens_since_marker += count_tokens(line + "\n")
            continue
        if stripped.startswith("Article URL:"):
            marker_seen = True
            tokens_since_marker = 0
            append_line(line)
            continue
        if re.match(r"^#{2,3}\s", line):
            if marker_seen and tokens_since_marker >= INDEX_ARTICLE_URL_REPEAT_TOKENS:
                insert_marker()
                tokens_since_marker = 0
            append_line(line)
            tokens_since_marker += count_tokens(line + "\n")
            continue
        if stripped == "":
            if marker_seen and tokens_since_marker >= INDEX_ARTICLE_URL_REPEAT_TOKENS:
                insert_marker()
                tokens_since_marker = 0
            else:
                append_line(line)
            continue
        if marker_seen and tokens_since_marker >= INDEX_ARTICLE_URL_REPEAT_TOKENS:
            insert_marker()
            tokens_since_marker = 0
        parts = _split_long_line(line, INDEX_ARTICLE_URL_REPEAT_TOKENS)
        for part_index, part in enumerate(parts):
            append_line(part)
            tokens_since_marker += count_tokens(part + "\n")
            if marker_seen and part_index < len(parts) - 1:
                insert_marker()
                tokens_since_marker = 0

    if not marker_seen:
        inserted = False
        rebuilt: list[str] = []
        for line in out:
            rebuilt.append(line)
            if not inserted and line.startswith("# "):
                rebuilt.extend(["", marker])
                inserted = True
        if not inserted:
            rebuilt = [marker, "", *rebuilt]
        out = rebuilt
    elif tokens_since_marker > 0:
        total_tokens = count_tokens("\n".join(out))
        if (
            total_tokens > UPLOAD_MAX_TOKENS_PER_CHUNK
            or tokens_since_marker >= INDEX_ARTICLE_URL_REPEAT_TOKENS
        ):
            insert_marker()

    while out and out[-1] == "":
        out.pop()
    return "\n".join(out) + "\n" if out else ""


def build_index_content(markdown_text: str) -> str:
    """Prepare Markdown for indexing without modifying the local source file."""
    frontmatter, body = _split_frontmatter(markdown_text)
    article_url = _extract_article_url(markdown_text)
    body = _strip_attachment_ids(body)
    if not article_url:
        return f"{frontmatter}{body}"
    indexed_body = _inject_article_url_markers(body, article_url)
    return f"{frontmatter}{indexed_body}"


def content_hash(content: str) -> str:
    """Return the SHA-256 hash of the indexed content."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def vector_store_file_error(vector_store_file: VectorStoreFile) -> str:
    """Return a human-readable error for an unsuccessful Vector Store file."""
    last_error = vector_store_file.last_error
    message = getattr(last_error, "message", None) if last_error else None
    if message:
        return str(message)
    return f"Vector store file status is {vector_store_file.status}."


def file_attributes(
    file_name: str,
    article_id: str | None,
    source_url: str | None,
    content_hash_value: str,
    file_id: str,
) -> dict[str, str]:
    """Build the Vector Store metadata stored with an uploaded file."""
    attributes = {
        "file_name": file_name,
        "content_hash": content_hash_value,
        "file_id": file_id,
    }
    if article_id:
        attributes["article_id"] = article_id
    if source_url:
        attributes["source_url"] = source_url
    return attributes


def string_attribute(attributes: Mapping[str, object], key: str) -> str | None:
    """Read a non-empty string attribute from Vector Store metadata."""
    value = attributes.get(key)
    if isinstance(value, str) and value:
        return value
    return None


def load_markdown_items(markdown_dir: Path) -> list[IndexedMarkdown]:
    """Load every Markdown file in a directory and prepare it for indexing."""
    if not markdown_dir.is_dir():
        raise FileNotFoundError(f"Markdown directory not found: {markdown_dir}")
    markdown_files = sorted(markdown_dir.glob("*.md"), key=lambda path: path.name)
    if not markdown_files:
        raise ValueError(
            f"No Markdown files found in {markdown_dir}. Run convert_markdown first."
        )

    items: list[IndexedMarkdown] = []
    for path in markdown_files:
        markdown_text = path.read_text(encoding="utf-8")
        frontmatter, _ = _split_frontmatter(markdown_text)
        index_content = build_index_content(markdown_text)
        items.append(
            IndexedMarkdown(
                file_name=path.name,
                index_content=index_content,
                content_hash=content_hash(index_content),
                article_id=_extract_article_id(frontmatter),
                source_url=_extract_article_url(markdown_text),
                estimated_chunks=estimate_chunk_count(index_content),
            )
        )
    return items
