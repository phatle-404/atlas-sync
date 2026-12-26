"""Final verification that a Vector Store matches the target article set."""

from __future__ import annotations

from src.integrations.openai_vector_store import list_vector_store_files
from src.services.indexing import string_attribute
from src.services.sync.models import SyncFailure


def verify_store(
    vector_store_id: str,
    target_ids: tuple[str, ...],
) -> list[SyncFailure]:
    """Return failures unless the store has exactly the target completed files."""
    try:
        files = list_vector_store_files(vector_store_id)
    except Exception as exc:
        return [
            SyncFailure(
                article_id=None,
                file_name=None,
                stage="verification",
                error=f"Failed to list Vector Store files: {exc}",
            )
        ]

    target_set = set(target_ids)
    errors: list[str] = []
    if len(files) != len(target_ids):
        errors.append(f"expected {len(target_ids)} files, found {len(files)}")

    seen_ids: list[str | None] = []
    for vector_store_file in files:
        attributes = vector_store_file.attributes or {}
        article_id = string_attribute(attributes, "article_id")
        seen_ids.append(article_id)
        if article_id not in target_set:
            errors.append(f"file {vector_store_file.id} is outside the target list")
        if vector_store_file.status != "completed":
            errors.append(
                f"file {vector_store_file.id} for article {article_id} has status "
                f"{vector_store_file.status}"
            )

    for article_id in target_ids:
        count = seen_ids.count(article_id)
        if count == 0:
            errors.append(f"article {article_id} is missing")
        elif count > 1:
            errors.append(f"article {article_id} has {count} duplicate files")

    if not errors:
        return []
    return [
        SyncFailure(
            article_id=None,
            file_name=None,
            stage="verification",
            error="Vector Store verification failed: " + "; ".join(errors),
        )
    ]
