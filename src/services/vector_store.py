"""OpenAI Vector Store management and Markdown synchronization logic."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

import tiktoken
from openai.types.vector_stores import VectorStoreFile

from src.ingestion.helpers.constants import OUTPUT_DIR
from src.integrations.openai_vector_store import (
    UPLOAD_MAX_OVERLAP_TOKENS,
    UPLOAD_MAX_TOKENS_PER_CHUNK,
    attach_file_to_store,
    delete_file,
    delete_vector_store_file,
    get_vector_store,
    list_vector_store_files,
    poll_vector_store_file,
    retrieve_file,
    upload_file,
)
from src.settings import PROJECT_ROOT

UPLOAD_REPORT_FILE = PROJECT_ROOT / "data" / "upload_report.json"

DEFAULT_INDEXING_TIMEOUT_SECONDS = 600.0
DEFAULT_INDEXING_POLL_INTERVAL_SECONDS = 5.0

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
class DocumentRecord:
    """Synchronization outcome and identifiers for one Markdown file."""

    file_name: str
    article_id: str | None
    source_url: str | None
    content_hash: str
    file_id: str | None
    vector_store_file_id: str | None
    status: str | None
    action: str
    estimated_chunks: int


@dataclass(frozen=True)
class UploadFailure:
    """A failed upload, failed indexing status, or failed reindex cleanup."""

    file_name: str | None
    file_id: str | None
    vector_store_file_id: str | None
    error: str


@dataclass(frozen=True)
class UploadSummary:
    """Result of one synchronization run over the Markdown output directory."""

    vector_store_id: str
    total_files: int
    uploaded: int
    reindexed: int
    skipped_unchanged: int
    skipped_updated: int
    failed: int
    completed_documents: int
    failed_documents: int
    estimated_chunks: int
    documents: tuple[DocumentRecord, ...]
    failures: tuple[UploadFailure, ...]
    report_path: Path | None


@dataclass(frozen=True)
class _IndexedMarkdown:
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


def _content_hash(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _vector_store_file_error(vector_store_file: VectorStoreFile) -> str:
    last_error = vector_store_file.last_error
    message = getattr(last_error, "message", None) if last_error else None
    if message:
        return str(message)
    return f"Vector store file status is {vector_store_file.status}."


def _file_attributes(
    file_name: str,
    article_id: str | None,
    source_url: str | None,
    content_hash: str,
    file_id: str,
) -> dict[str, str]:
    attributes = {
        "file_name": file_name,
        "content_hash": content_hash,
        "file_id": file_id,
    }
    if article_id:
        attributes["article_id"] = article_id
    if source_url:
        attributes["source_url"] = source_url
    return attributes


def _string_attribute(attributes: Mapping[str, object], key: str) -> str | None:
    value = attributes.get(key)
    if isinstance(value, str) and value:
        return value
    return None


def _existing_file_name(vector_store_file: VectorStoreFile) -> str | None:
    attributes = vector_store_file.attributes or {}
    file_name = _string_attribute(attributes, "file_name")
    if file_name:
        return file_name
    try:
        return retrieve_file(vector_store_file.id).filename
    except Exception:
        return None


def _select_existing(
    candidates: list[VectorStoreFile],
) -> VectorStoreFile | None:
    if not candidates:
        return None
    for candidate in candidates:
        if candidate.status == "completed":
            return candidate
    return candidates[0]


def _record_existing(
    item: _IndexedMarkdown,
    vector_store_file: VectorStoreFile,
    *,
    action: str,
) -> DocumentRecord:
    attributes = vector_store_file.attributes or {}
    file_id = _string_attribute(attributes, "file_id")
    return DocumentRecord(
        file_name=item.file_name,
        article_id=item.article_id,
        source_url=item.source_url,
        content_hash=item.content_hash,
        file_id=file_id or vector_store_file.id,
        vector_store_file_id=vector_store_file.id,
        status=vector_store_file.status,
        action=action,
        estimated_chunks=item.estimated_chunks,
    )


def _record_uploaded(
    item: _IndexedMarkdown,
    file_id: str | None,
    vector_store_file: VectorStoreFile | None,
    *,
    action: str,
) -> DocumentRecord:
    return DocumentRecord(
        file_name=item.file_name,
        article_id=item.article_id,
        source_url=item.source_url,
        content_hash=item.content_hash,
        file_id=file_id,
        vector_store_file_id=vector_store_file.id if vector_store_file else None,
        status=vector_store_file.status if vector_store_file else "failed",
        action=action,
        estimated_chunks=item.estimated_chunks,
    )


def _write_report(
    report_file: Path | None,
    report: dict[str, object],
) -> Path | None:
    if report_file is None:
        return None
    report_file.parent.mkdir(parents=True, exist_ok=True)
    report_file.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return report_file


def _load_markdown_items(markdown_dir: Path) -> list[_IndexedMarkdown]:
    if not markdown_dir.is_dir():
        raise FileNotFoundError(f"Markdown directory not found: {markdown_dir}")
    markdown_files = sorted(markdown_dir.glob("*.md"), key=lambda path: path.name)
    if not markdown_files:
        raise ValueError(
            f"No Markdown files found in {markdown_dir}. Run convert_markdown first."
        )

    items: list[_IndexedMarkdown] = []
    for path in markdown_files:
        markdown_text = path.read_text(encoding="utf-8")
        frontmatter, _ = _split_frontmatter(markdown_text)
        index_content = build_index_content(markdown_text)
        items.append(
            _IndexedMarkdown(
                file_name=path.name,
                index_content=index_content,
                content_hash=_content_hash(index_content),
                article_id=_extract_article_id(frontmatter),
                source_url=_extract_article_url(markdown_text),
                estimated_chunks=estimate_chunk_count(index_content),
            )
        )
    return items


def sync_markdown_files(
    vector_store_id: str,
    markdown_dir: Path = OUTPUT_DIR,
    *,
    reindex: bool = False,
    indexing_timeout: float = DEFAULT_INDEXING_TIMEOUT_SECONDS,
    indexing_poll_interval: float = DEFAULT_INDEXING_POLL_INTERVAL_SECONDS,
    report_file: Path | None = UPLOAD_REPORT_FILE,
    progress: Callable[[str], None] | None = None,
) -> UploadSummary:
    """Synchronize Markdown files into an existing OpenAI Vector Store."""
    if not vector_store_id or not vector_store_id.strip():
        raise ValueError(
            "OPENAI_VECTOR_STORE_ID is missing in .env. "
            "Run `python -m src.cli.create_store` to create one."
        )
    items = _load_markdown_items(markdown_dir)

    if get_vector_store(vector_store_id) is None:
        raise ValueError(f"OpenAI Vector Store not found: {vector_store_id}")

    existing_files = list_vector_store_files(vector_store_id)
    existing_by_name: dict[str, list[VectorStoreFile]] = {}
    for vector_store_file in existing_files:
        file_name = _existing_file_name(vector_store_file)
        if file_name:
            existing_by_name.setdefault(file_name, []).append(vector_store_file)

    failures: list[UploadFailure] = []
    records: list[DocumentRecord] = []
    uploaded_count = 0
    reindexed_count = 0
    skipped_unchanged_count = 0
    skipped_updated_count = 0
    total_files = len(items)

    def report_progress(message: str) -> None:
        if progress is not None:
            progress(message)

    for index, item in enumerate(items, start=1):
        existing_list = existing_by_name.get(item.file_name, [])
        existing = _select_existing(existing_list)

        if existing is not None:
            existing_attributes = existing.attributes or {}
            existing_status = existing.status
            if existing_status != "completed":
                error = _vector_store_file_error(existing)
                failures.append(
                    UploadFailure(
                        file_name=item.file_name,
                        file_id=(
                            _string_attribute(existing_attributes, "file_id")
                            or existing.id
                        ),
                        vector_store_file_id=existing.id,
                        error=(
                            f"Existing vector store file is in status "
                            f"{existing_status}; skipped. {error}"
                        ),
                    )
                )
                records.append(_record_existing(item, existing, action="failed"))
                report_progress(
                    f"[{index}/{total_files}] Skipped (failed): "
                    f"{item.file_name}: {error}"
                )
                continue

            existing_hash = _string_attribute(existing_attributes, "content_hash")
            if existing_hash == item.content_hash:
                skipped_unchanged_count += 1
                records.append(
                    _record_existing(item, existing, action="skipped_unchanged")
                )
                report_progress(
                    f"[{index}/{total_files}] Skipped (unchanged): {item.file_name}"
                )
                continue

            if not reindex:
                skipped_updated_count += 1
                records.append(
                    _record_existing(item, existing, action="skipped_updated")
                )
                report_progress(
                    f"[{index}/{total_files}] Skipped (updated; use --reindex): "
                    f"{item.file_name}"
                )
                continue

            new_file_id: str | None = None
            new_vector_store_file: VectorStoreFile | None = None
            try:
                uploaded_file = upload_file(item.file_name, item.index_content)
                new_file_id = uploaded_file.id
                attached_file = attach_file_to_store(
                    vector_store_id,
                    uploaded_file.id,
                    _file_attributes(
                        item.file_name,
                        item.article_id,
                        item.source_url,
                        item.content_hash,
                        uploaded_file.id,
                    ),
                )
                new_vector_store_file = attached_file
                settled_file = poll_vector_store_file(
                    vector_store_id,
                    attached_file.id,
                    timeout=indexing_timeout,
                    poll_interval=indexing_poll_interval,
                )
                new_vector_store_file = settled_file
            except Exception as exc:
                failures.append(
                    UploadFailure(
                        file_name=item.file_name,
                        file_id=new_file_id,
                        vector_store_file_id=(
                            new_vector_store_file.id
                            if new_vector_store_file is not None
                            else None
                        ),
                        error=str(exc),
                    )
                )
                records.append(_record_existing(item, existing, action="failed"))
                report_progress(
                    f"[{index}/{total_files}] Failed: {item.file_name}: {exc}"
                )
                continue

            if settled_file.status != "completed":
                error = _vector_store_file_error(settled_file)
                failures.append(
                    UploadFailure(
                        file_name=item.file_name,
                        file_id=new_file_id,
                        vector_store_file_id=settled_file.id,
                        error=error,
                    )
                )
                records.append(_record_existing(item, existing, action="failed"))
                report_progress(
                    f"[{index}/{total_files}] Failed: {item.file_name}: {error}"
                )
                continue

            for old_file in existing_list:
                if old_file.id == settled_file.id:
                    continue
                old_attributes = old_file.attributes or {}
                old_file_id = _string_attribute(old_attributes, "file_id")
                try:
                    delete_vector_store_file(vector_store_id, old_file.id)
                    if old_file_id and old_file_id != new_file_id:
                        delete_file(old_file_id)
                except Exception as exc:
                    failures.append(
                        UploadFailure(
                            file_name=item.file_name,
                            file_id=old_file_id,
                            vector_store_file_id=old_file.id,
                            error=(
                                "Reindexed new file, but failed to delete old "
                                f"vector store file: {exc}"
                            ),
                        )
                    )

            reindexed_count += 1
            records.append(
                _record_uploaded(
                    item,
                    new_file_id,
                    settled_file,
                    action="reindexed",
                )
            )
            report_progress(f"[{index}/{total_files}] Reindexed: {item.file_name}")
            continue

        new_file_id = None
        new_vector_store_file = None
        try:
            uploaded_file = upload_file(item.file_name, item.index_content)
            new_file_id = uploaded_file.id
            attached_file = attach_file_to_store(
                vector_store_id,
                uploaded_file.id,
                _file_attributes(
                    item.file_name,
                    item.article_id,
                    item.source_url,
                    item.content_hash,
                    uploaded_file.id,
                ),
            )
            new_vector_store_file = attached_file
            settled_file = poll_vector_store_file(
                vector_store_id,
                attached_file.id,
                timeout=indexing_timeout,
                poll_interval=indexing_poll_interval,
            )
            new_vector_store_file = settled_file
        except Exception as exc:
            failures.append(
                UploadFailure(
                    file_name=item.file_name,
                    file_id=new_file_id,
                    vector_store_file_id=(
                        new_vector_store_file.id
                        if new_vector_store_file is not None
                        else None
                    ),
                    error=str(exc),
                )
            )
            records.append(
                _record_uploaded(
                    item,
                    new_file_id,
                    new_vector_store_file,
                    action="failed",
                )
            )
            report_progress(f"[{index}/{total_files}] Failed: {item.file_name}: {exc}")
            continue

        if settled_file.status != "completed":
            error = _vector_store_file_error(settled_file)
            failures.append(
                UploadFailure(
                    file_name=item.file_name,
                    file_id=new_file_id,
                    vector_store_file_id=settled_file.id,
                    error=error,
                )
            )
            records.append(
                _record_uploaded(
                    item,
                    new_file_id,
                    settled_file,
                    action="failed",
                )
            )
            report_progress(
                f"[{index}/{total_files}] Failed: {item.file_name}: {error}"
            )
            continue

        uploaded_count += 1
        records.append(
            _record_uploaded(item, new_file_id, settled_file, action="uploaded")
        )
        report_progress(f"[{index}/{total_files}] Uploaded: {item.file_name}")

    records.sort(key=lambda record: record.file_name)
    total_estimated_chunks = sum(item.estimated_chunks for item in items)
    completed_documents = sum(1 for record in records if record.status == "completed")
    failed_documents = sum(1 for record in records if record.status == "failed")

    report: dict[str, object] = {
        "timestamp": datetime.now(UTC).isoformat(),
        "vector_store_id": vector_store_id,
        "total_markdown_files": total_files,
        "uploaded_files": uploaded_count,
        "reindexed_files": reindexed_count,
        "skipped_unchanged_files": skipped_unchanged_count,
        "skipped_updated_files": skipped_updated_count,
        "failed": len(failures),
        "estimated_chunks": total_estimated_chunks,
        "chunk_count_note": (
            "OpenAI Vector Store uses static chunking "
            f"({UPLOAD_MAX_TOKENS_PER_CHUNK} tokens, "
            f"{UPLOAD_MAX_OVERLAP_TOKENS} overlap) and does not expose an exact "
            "embedded chunk count; estimated_chunks is a local estimate using "
            f"tiktoken {TIKTOKEN_ENCODING_NAME}."
        ),
        "documents": [
            {
                "file_name": record.file_name,
                "article_id": record.article_id,
                "source_url": record.source_url,
                "content_hash": record.content_hash,
                "file_id": record.file_id,
                "vector_store_file_id": record.vector_store_file_id,
                "status": record.status,
                "action": record.action,
                "estimated_chunks": record.estimated_chunks,
            }
            for record in records
        ],
        "failures": [
            {
                "file_name": failure.file_name,
                "file_id": failure.file_id,
                "vector_store_file_id": failure.vector_store_file_id,
                "error": failure.error,
            }
            for failure in failures
        ],
    }
    saved_report_path = _write_report(report_file, report)

    return UploadSummary(
        vector_store_id=vector_store_id,
        total_files=total_files,
        uploaded=uploaded_count,
        reindexed=reindexed_count,
        skipped_unchanged=skipped_unchanged_count,
        skipped_updated=skipped_updated_count,
        failed=len(failures),
        completed_documents=completed_documents,
        failed_documents=failed_documents,
        estimated_chunks=total_estimated_chunks,
        documents=tuple(records),
        failures=tuple(failures),
        report_path=saved_report_path,
    )
