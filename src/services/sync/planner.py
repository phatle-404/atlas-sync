"""Pure planning logic that decides added, updated, and skipped actions."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from openai.types.vector_stores import VectorStoreFile

from src.services.indexing import IndexedMarkdown, string_attribute
from src.services.manifest import ManifestArticle
from src.services.sync.models import ACTION_ADDED, ACTION_SKIPPED, ACTION_UPDATED


@dataclass(frozen=True, slots=True)
class ArticlePlan:
    """Planned action for one article before any remote mutation."""

    article_id: str
    item: IndexedMarkdown
    action: str
    reason: str
    previous_hash: str | None
    candidates: tuple[VectorStoreFile, ...]
    matching: VectorStoreFile | None
    previous_manifest: ManifestArticle | None


def normalize_article_ids(article_ids: Sequence[int | str]) -> tuple[str, ...]:
    """Normalize target IDs into a unique tuple of non-empty strings."""
    normalized: list[str] = []
    for article_id in article_ids:
        value = str(article_id).strip()
        if not value:
            raise ValueError("Target article IDs cannot be empty")
        normalized.append(value)
    if not normalized:
        raise ValueError("At least one target article ID is required")
    if len(normalized) != len(set(normalized)):
        raise ValueError("Target article IDs must be unique")
    return tuple(normalized)


def select_target_items(
    items: list[IndexedMarkdown],
    target_ids: tuple[str, ...],
) -> dict[str, IndexedMarkdown]:
    """Validate that Markdown files match the target list exactly."""
    target_set = set(target_ids)
    by_article_id: dict[str, IndexedMarkdown] = {}
    for item in items:
        if item.article_id is None:
            raise ValueError(f"{item.file_name}: Markdown is missing article ID")
        if item.article_id not in target_set:
            raise ValueError(
                f"{item.file_name}: article {item.article_id} is not in the target list"
            )
        if item.article_id in by_article_id:
            raise ValueError(f"Duplicate Markdown files for article {item.article_id}")
        by_article_id[item.article_id] = item
    missing = [
        article_id for article_id in target_ids if article_id not in by_article_id
    ]
    if missing:
        raise ValueError(
            "Markdown directory does not match the target list "
            f"(expected {len(target_ids)} articles; missing articles: "
            f"{', '.join(missing)})"
        )
    return by_article_id


def group_existing_files(
    existing_files: Sequence[VectorStoreFile],
    target_ids: tuple[str, ...],
) -> dict[str, list[VectorStoreFile]]:
    """Group remote files by article ID, rejecting files outside the target."""
    target_set = set(target_ids)
    existing_by_article_id: dict[str, list[VectorStoreFile]] = {}
    outside_target: list[str] = []
    for vector_store_file in existing_files:
        attributes = vector_store_file.attributes or {}
        article_id = string_attribute(attributes, "article_id")
        if article_id is None or article_id not in target_set:
            outside_target.append(vector_store_file.id)
            continue
        existing_by_article_id.setdefault(article_id, []).append(vector_store_file)
    if outside_target:
        raise ValueError(
            "Vector Store contains files outside the target list: "
            f"{', '.join(outside_target)}. Use a clean dedicated store."
        )
    return existing_by_article_id


def build_plan(
    target_ids: tuple[str, ...],
    items_by_article_id: Mapping[str, IndexedMarkdown],
    previous_by_article_id: Mapping[str, ManifestArticle],
    existing_by_article_id: Mapping[str, Sequence[VectorStoreFile]],
) -> tuple[ArticlePlan, ...]:
    """Build the ordered synchronization plan without calling any API."""
    plans: list[ArticlePlan] = []
    for article_id in sorted(target_ids):
        item = items_by_article_id[article_id]
        previous = previous_by_article_id.get(article_id)
        candidates = tuple(existing_by_article_id.get(article_id, ()))
        completed = [
            vector_store_file
            for vector_store_file in candidates
            if vector_store_file.status == "completed"
        ]
        matching = [
            vector_store_file
            for vector_store_file in completed
            if string_attribute(
                vector_store_file.attributes or {},
                "content_hash",
            )
            == item.content_hash
        ]

        old_completed = completed[0] if completed else None
        previous_hash = (
            previous.content_hash
            if previous is not None
            else (
                string_attribute(old_completed.attributes or {}, "content_hash")
                if old_completed is not None
                else None
            )
        )

        if matching:
            plans.append(
                ArticlePlan(
                    article_id=article_id,
                    item=item,
                    action=ACTION_SKIPPED,
                    reason="Content hash unchanged",
                    previous_hash=previous_hash,
                    candidates=candidates,
                    matching=matching[0],
                    previous_manifest=previous,
                )
            )
            continue

        plans.append(
            ArticlePlan(
                article_id=article_id,
                item=item,
                action=(
                    ACTION_UPDATED if previous_hash is not None else ACTION_ADDED
                ),
                reason=(
                    "Changed article uploaded before removing old version"
                    if previous_hash is not None
                    else "New article uploaded"
                ),
                previous_hash=previous_hash,
                candidates=candidates,
                matching=None,
                previous_manifest=previous,
            )
        )
    return tuple(plans)
