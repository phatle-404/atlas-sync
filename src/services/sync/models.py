"""Data models and action names for targeted Vector Store synchronization."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

ACTION_ADDED = "added"
ACTION_UPDATED = "updated"
ACTION_SKIPPED = "skipped"
ACTION_FAILED = "failed"


@dataclass(frozen=True, slots=True)
class SyncRecord:
    """Primary outcome for one target article."""

    article_id: str
    file_name: str
    source_url: str | None
    content_hash: str
    previous_hash: str | None
    action: str
    reason: str
    file_id: str | None
    vector_store_file_id: str | None
    status: str | None
    estimated_chunks: int
    error: str | None = None


@dataclass(frozen=True, slots=True)
class SyncFailure:
    """A failed stage or cleanup operation during synchronization."""

    article_id: str | None
    file_name: str | None
    stage: str
    error: str
    file_id: str | None = None
    vector_store_file_id: str | None = None


@dataclass(frozen=True, slots=True)
class TargetSyncSummary:
    """Counts and details for one targeted delta synchronization run."""

    vector_store_id: str
    target_files: int
    added: int
    updated: int
    skipped: int
    failed: int
    completed_documents: int
    failed_documents: int
    estimated_chunks: int
    verified: bool
    records: tuple[SyncRecord, ...]
    failures: tuple[SyncFailure, ...]
    manifest_path: Path | None
    report_path: Path | None
    log_path: Path | None
