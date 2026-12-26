"""Persistent manifest describing the last successful Vector Store sync."""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import cast

MANIFEST_SCHEMA_VERSION = 1


@dataclass(frozen=True, slots=True)
class ManifestArticle:
    """Last successfully synchronized version of one target article."""

    article_id: str
    file_name: str
    source_url: str | None
    content_hash: str
    file_id: str
    vector_store_file_id: str
    status: str
    estimated_chunks: int
    synced_at: str


@dataclass(frozen=True, slots=True)
class Manifest:
    """Manifest for a target article set in one pinned Vector Store."""

    schema_version: int
    vector_store_id: str
    target_count: int
    articles: tuple[ManifestArticle, ...]

    def by_article_id(self) -> dict[str, ManifestArticle]:
        """Index manifest entries by article ID."""
        return {article.article_id: article for article in self.articles}


def _required_str(raw: Mapping[str, object], key: str, context: str) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not value:
        raise ValueError(f"{context}: {key!r} must be a non-empty string")
    return value


def _optional_str(raw: Mapping[str, object], key: str, context: str) -> str | None:
    value = raw.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{context}: {key!r} must be a string or null")
    return value or None


def _required_int(raw: Mapping[str, object], key: str, context: str) -> int:
    value = raw.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{context}: {key!r} must be an integer")
    return value


def _parse_article(raw: object, index: int) -> ManifestArticle:
    context = f"manifest article at index {index}"
    if not isinstance(raw, Mapping):
        raise TypeError(f"{context} is not an object")
    item = cast("Mapping[str, object]", raw)
    return ManifestArticle(
        article_id=_required_str(item, "article_id", context),
        file_name=_required_str(item, "file_name", context),
        source_url=_optional_str(item, "source_url", context),
        content_hash=_required_str(item, "content_hash", context),
        file_id=_required_str(item, "file_id", context),
        vector_store_file_id=_required_str(item, "vector_store_file_id", context),
        status=_required_str(item, "status", context),
        estimated_chunks=_required_int(item, "estimated_chunks", context),
        synced_at=_required_str(item, "synced_at", context),
    )


def load_manifest(path: Path) -> Manifest | None:
    """Load a manifest file, returning None when it does not exist yet."""
    if not path.exists():
        return None
    raw_data: object = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw_data, Mapping):
        raise TypeError(f"{path}: expected a JSON object")
    raw = cast("Mapping[str, object]", raw_data)
    schema_version = _required_int(raw, "schema_version", str(path))
    if schema_version != MANIFEST_SCHEMA_VERSION:
        raise ValueError(
            f"{path}: unsupported manifest schema version {schema_version}"
        )
    vector_store_id = _required_str(raw, "vector_store_id", str(path))
    target_count = _required_int(raw, "target_count", str(path))
    raw_articles = raw.get("articles")
    if not isinstance(raw_articles, list):
        raise TypeError(f"{path}: 'articles' must be a list")
    items = cast("list[object]", raw_articles)
    articles = tuple(_parse_article(item, index) for index, item in enumerate(items))
    article_ids = [article.article_id for article in articles]
    if len(article_ids) != len(set(article_ids)):
        raise ValueError(f"{path}: duplicate article IDs in manifest")
    if len(articles) > target_count:
        raise ValueError(f"{path}: manifest has more articles than target_count")
    return Manifest(
        schema_version=schema_version,
        vector_store_id=vector_store_id,
        target_count=target_count,
        articles=articles,
    )


def _serialize_manifest(manifest: Manifest) -> dict[str, object]:
    return {
        "schema_version": manifest.schema_version,
        "vector_store_id": manifest.vector_store_id,
        "target_count": manifest.target_count,
        "articles": [
            {
                "article_id": article.article_id,
                "file_name": article.file_name,
                "source_url": article.source_url,
                "content_hash": article.content_hash,
                "file_id": article.file_id,
                "vector_store_file_id": article.vector_store_file_id,
                "status": article.status,
                "estimated_chunks": article.estimated_chunks,
                "synced_at": article.synced_at,
            }
            for article in manifest.articles
        ],
    }


def write_manifest(path: Path, manifest: Manifest) -> Path:
    """Atomically write the manifest to disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(_serialize_manifest(manifest), ensure_ascii=False, indent=2)
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            newline="\n",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_file.write(content + "\n")
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
            temp_path = Path(temporary_file.name)
        temp_path.replace(path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    return path
