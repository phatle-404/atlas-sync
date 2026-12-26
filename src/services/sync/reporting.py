"""Serialize synchronization events, reports, and logs."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

from src.services.sync.models import ACTION_FAILED, SyncFailure, SyncRecord


def make_event(
    *,
    action: str,
    article_id: str | None,
    file_name: str | None,
    stage: str | None = None,
    reason: str | None = None,
    error: str | None = None,
    file_id: str | None = None,
    vector_store_file_id: str | None = None,
) -> dict[str, object]:
    """Build one JSON-loggable event."""
    event: dict[str, object] = {
        "timestamp": datetime.now(UTC).isoformat(),
        "action": action,
        "article_id": article_id,
        "file_name": file_name,
    }
    if stage is not None:
        event["stage"] = stage
    if reason is not None:
        event["reason"] = reason
    if error is not None:
        event["error"] = error
    if file_id is not None:
        event["file_id"] = file_id
    if vector_store_file_id is not None:
        event["vector_store_file_id"] = vector_store_file_id
    return event


def failure_event(failure: SyncFailure) -> dict[str, object]:
    """Build the log event for a cleanup or verification failure."""
    return make_event(
        action=ACTION_FAILED,
        article_id=failure.article_id,
        file_name=failure.file_name,
        stage=failure.stage,
        error=failure.error,
        file_id=failure.file_id,
        vector_store_file_id=failure.vector_store_file_id,
    )


def summary_event(
    *,
    target_files: int,
    added: int,
    updated: int,
    skipped: int,
    failed: int,
    completed_documents: int,
    failed_documents: int,
    verified: bool,
) -> dict[str, object]:
    """Build the final summary log event."""
    return {
        "timestamp": datetime.now(UTC).isoformat(),
        "action": "summary",
        "target_files": target_files,
        "added": added,
        "updated": updated,
        "skipped": skipped,
        "failed": failed,
        "completed_documents": completed_documents,
        "failed_documents": failed_documents,
        "verified": verified,
    }


def report_payload(
    *,
    run_id: str,
    run_timestamp: str,
    vector_store_id: str,
    target_files: int,
    added: int,
    updated: int,
    skipped: int,
    completed_documents: int,
    failed_documents: int,
    estimated_chunks: int,
    verified: bool,
    records: Sequence[SyncRecord],
    failures: Sequence[SyncFailure],
) -> dict[str, object]:
    """Build the JSON-serializable run report."""
    return {
        "timestamp": run_timestamp,
        "run_id": run_id,
        "vector_store_id": vector_store_id,
        "target_files": target_files,
        "added_files": added,
        "updated_files": updated,
        "skipped_files": skipped,
        "failed": len(failures),
        "completed_documents": completed_documents,
        "failed_documents": failed_documents,
        "estimated_chunks": estimated_chunks,
        "store_verified": verified,
        "documents": [
            {
                "article_id": record.article_id,
                "file_name": record.file_name,
                "source_url": record.source_url,
                "content_hash": record.content_hash,
                "previous_hash": record.previous_hash,
                "action": record.action,
                "reason": record.reason,
                "file_id": record.file_id,
                "vector_store_file_id": record.vector_store_file_id,
                "status": record.status,
                "estimated_chunks": record.estimated_chunks,
                "error": record.error,
            }
            for record in records
        ],
        "failures": [
            {
                "article_id": failure.article_id,
                "file_name": failure.file_name,
                "stage": failure.stage,
                "error": failure.error,
                "file_id": failure.file_id,
                "vector_store_file_id": failure.vector_store_file_id,
            }
            for failure in failures
        ],
    }


def write_report(
    report_file: Path | None,
    payload: Mapping[str, object],
) -> Path | None:
    """Write the latest run report as formatted JSON."""
    if report_file is None:
        return None
    report_file.parent.mkdir(parents=True, exist_ok=True)
    report_file.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return report_file


def write_sync_log(
    log_dir: Path | None,
    run_id: str,
    events: Sequence[Mapping[str, object]],
) -> Path | None:
    """Write per-run JSONL events to the log directory."""
    if log_dir is None:
        return None
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"sync-{run_id}.jsonl"
    log_path.write_text(
        "".join(
            json.dumps({"run_id": run_id, **event}, ensure_ascii=False) + "\n"
            for event in events
        ),
        encoding="utf-8",
    )
    return log_path
