"""Execute remote uploads, indexing waits, and obsolete file cleanup."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from openai.types.vector_stores import VectorStoreFile

from src.integrations.openai_vector_store import (
    attach_file_to_store,
    delete_file,
    delete_vector_store_file,
    poll_vector_store_file,
    upload_file,
)
from src.services.indexing import (
    IndexedMarkdown,
    file_attributes,
    string_attribute,
    vector_store_file_error,
)
from src.services.sync.models import ACTION_FAILED, SyncFailure
from src.services.sync.reporting import make_event


@dataclass(frozen=True, slots=True)
class UploadAttempt:
    """Result of uploading, attaching, and waiting for one article."""

    file_id: str | None
    vector_store_file_id: str | None
    stage: str
    error: str | None
    status: str | None
    settled_file: VectorStoreFile | None

    @property
    def succeeded(self) -> bool:
        """Return True when the new attachment finished indexing cleanly."""
        return (
            self.error is None
            and self.settled_file is not None
            and self.settled_file.status == "completed"
        )


def upload_article(
    vector_store_id: str,
    item: IndexedMarkdown,
    *,
    indexing_timeout: float,
    indexing_poll_interval: float,
) -> UploadAttempt:
    """Upload, attach, and poll one article, returning a structured outcome."""
    new_file_id: str | None = None
    new_vector_store_file: VectorStoreFile | None = None
    stage = "upload"
    try:
        uploaded_file = upload_file(item.file_name, item.index_content)
        new_file_id = uploaded_file.id
        stage = "attach"
        attached_file = attach_file_to_store(
            vector_store_id,
            uploaded_file.id,
            file_attributes(
                item.file_name,
                item.article_id,
                item.source_url,
                item.content_hash,
                uploaded_file.id,
            ),
        )
        new_vector_store_file = attached_file
        stage = "index"
        settled_file = poll_vector_store_file(
            vector_store_id,
            attached_file.id,
            timeout=indexing_timeout,
            poll_interval=indexing_poll_interval,
        )
        new_vector_store_file = settled_file
    except Exception as exc:
        return UploadAttempt(
            file_id=new_file_id,
            vector_store_file_id=(
                new_vector_store_file.id
                if new_vector_store_file is not None
                else None
            ),
            stage=stage,
            error=str(exc),
            status=None,
            settled_file=None,
        )

    if settled_file.status != "completed":
        return UploadAttempt(
            file_id=new_file_id,
            vector_store_file_id=settled_file.id,
            stage="index",
            error=vector_store_file_error(settled_file),
            status=settled_file.status,
            settled_file=settled_file,
        )

    return UploadAttempt(
        file_id=new_file_id,
        vector_store_file_id=settled_file.id,
        stage="index",
        error=None,
        status=settled_file.status,
        settled_file=settled_file,
    )


def delete_obsolete_files(
    vector_store_id: str,
    obsolete_files: Sequence[VectorStoreFile],
    *,
    keep_vector_store_file_id: str,
    new_file_id: str | None,
    item: IndexedMarkdown,
) -> tuple[list[SyncFailure], list[dict[str, object]]]:
    """Delete old attachments and their Files API objects after a safe swap."""
    failures: list[SyncFailure] = []
    log_events: list[dict[str, object]] = []
    for old_file in obsolete_files:
        if old_file.id == keep_vector_store_file_id:
            continue
        old_attributes = old_file.attributes or {}
        old_file_id = string_attribute(old_attributes, "file_id")
        try:
            delete_vector_store_file(vector_store_id, old_file.id)
            if old_file_id and old_file_id != new_file_id:
                delete_file(old_file_id)
        except Exception as exc:
            error = f"Failed to delete obsolete file {old_file.id}: {exc}"
            failures.append(
                SyncFailure(
                    article_id=item.article_id,
                    file_name=item.file_name,
                    stage="cleanup",
                    error=error,
                    file_id=old_file_id,
                    vector_store_file_id=old_file.id,
                )
            )
            log_events.append(
                make_event(
                    action=ACTION_FAILED,
                    article_id=item.article_id,
                    file_name=item.file_name,
                    stage="cleanup",
                    error=error,
                    file_id=old_file_id,
                    vector_store_file_id=old_file.id,
                )
            )
    return failures, log_events
