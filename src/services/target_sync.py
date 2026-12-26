"""Manifest-driven synchronization for the fixed target article set."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from openai.types import FileObject
from openai.types.vector_stores import VectorStoreFile

from src.integrations.openai_vector_store import (
    attach_file_to_store,
    delete_file,
    delete_vector_store_file,
    get_vector_store,
    list_vector_store_files,
    poll_vector_store_file,
    upload_file,
)
from src.paths import MANIFEST_FILE, RUNS_DIR
from src.services.indexing import (
    IndexedMarkdown,
    file_attributes,
    load_markdown_items,
    string_attribute,
    vector_store_file_error,
)
from src.services.manifest import (
    MANIFEST_SCHEMA_VERSION,
    Manifest,
    ManifestArticle,
    load_manifest,
    write_manifest,
)

DEFAULT_INDEXING_TIMEOUT_SECONDS = 600.0
DEFAULT_INDEXING_POLL_INTERVAL_SECONDS = 5.0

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


def _normalize_article_ids(article_ids: Sequence[int | str]) -> tuple[str, ...]:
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


def _select_target_items(
    items: list[IndexedMarkdown],
    target_ids: tuple[str, ...],
) -> dict[str, IndexedMarkdown]:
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
    unexpected = sorted(set(by_article_id) - target_set)
    if missing or unexpected:
        details: list[str] = []
        if missing:
            details.append(f"missing articles: {', '.join(missing)}")
        if unexpected:
            details.append(f"unexpected articles: {', '.join(unexpected)}")
        raise ValueError(
            "Markdown directory does not match the target list "
            f"(expected {len(target_ids)} articles; {'; '.join(details)})"
        )
    return by_article_id


def _delete_obsolete_files(
    vector_store_id: str,
    obsolete_files: Sequence[VectorStoreFile],
    *,
    keep_vector_store_file_id: str,
    new_file_id: str | None,
    item: IndexedMarkdown,
) -> tuple[list[SyncFailure], list[dict[str, object]]]:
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
                {
                    "timestamp": datetime.now(UTC).isoformat(),
                    "action": ACTION_FAILED,
                    "article_id": item.article_id,
                    "file_name": item.file_name,
                    "stage": "cleanup",
                    "error": error,
                    "file_id": old_file_id,
                    "vector_store_file_id": old_file.id,
                }
            )
    return failures, log_events


def _load_previous_manifest(
    manifest_file: Path | None,
    vector_store_id: str,
) -> dict[str, ManifestArticle]:
    if manifest_file is None:
        return {}
    previous = load_manifest(manifest_file)
    if previous is None:
        return {}
    if previous.vector_store_id != vector_store_id:
        raise ValueError(
            f"{manifest_file}: manifest belongs to Vector Store "
            f"{previous.vector_store_id}, not {vector_store_id}. Use a new "
            "manifest path when switching stores."
        )
    return previous.by_article_id()


def _verify_store(
    vector_store_id: str,
    target_ids: tuple[str, ...],
) -> list[SyncFailure]:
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
        errors.append(
            f"expected {len(target_ids)} files, found {len(files)}"
        )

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


def _write_json(path: Path, payload: Mapping[str, object]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return path


def _write_log(
    run_dir: Path | None,
    run_id: str,
    events: list[dict[str, object]],
) -> Path | None:
    if run_dir is None:
        return None
    run_dir.mkdir(parents=True, exist_ok=True)
    log_path = run_dir / "sync.jsonl"
    log_path.write_text(
        "".join(
            json.dumps({"run_id": run_id, **event}, ensure_ascii=False) + "\n"
            for event in events
        ),
        encoding="utf-8",
    )
    return log_path


def sync_target_articles(
    vector_store_id: str,
    target_article_ids: Sequence[int | str],
    markdown_dir: Path,
    *,
    manifest_file: Path | None = MANIFEST_FILE,
    runs_dir: Path | None = RUNS_DIR,
    indexing_timeout: float = DEFAULT_INDEXING_TIMEOUT_SECONDS,
    indexing_poll_interval: float = DEFAULT_INDEXING_POLL_INTERVAL_SECONDS,
    progress: Callable[[str], None] | None = None,
) -> TargetSyncSummary:
    """Synchronize only target articles and enforce an exact clean final store."""
    vector_store_id = vector_store_id.strip()
    if not vector_store_id:
        raise ValueError(
            "OPENAI_VECTOR_STORE_ID is required. Create a dedicated clean store "
            "with `python -m src.cli.create_store --name atlas-sync-30 --force` "
            "and pin its ID in the environment."
        )

    target_ids = _normalize_article_ids(target_article_ids)
    items = load_markdown_items(markdown_dir)
    items_by_article_id = _select_target_items(items, target_ids)

    if get_vector_store(vector_store_id) is None:
        raise ValueError(f"OpenAI Vector Store not found: {vector_store_id}")

    previous_by_article_id = _load_previous_manifest(manifest_file, vector_store_id)
    existing_files = list_vector_store_files(vector_store_id)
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

    run_started_at = datetime.now(UTC)
    run_id = run_started_at.strftime("%Y%m%dT%H%M%S%fZ")
    run_timestamp = run_started_at.isoformat()
    run_dir = runs_dir / run_id if runs_dir is not None else None
    records: list[SyncRecord] = []
    failures: list[SyncFailure] = []
    events: list[dict[str, object]] = []
    manifest_by_article_id: dict[str, ManifestArticle] = {
        article_id: entry
        for article_id, entry in previous_by_article_id.items()
        if article_id in target_set
    }

    def report_progress(message: str) -> None:
        if progress is not None:
            progress(message)

    def emit_event(event: dict[str, object]) -> None:
        events.append(event)
        report_progress(
            json.dumps({"run_id": run_id, **event}, ensure_ascii=False)
        )

    def append_event(
        *,
        action: str,
        article_id: str | None,
        file_name: str | None,
        stage: str | None = None,
        reason: str | None = None,
        error: str | None = None,
        file_id: str | None = None,
        vector_store_file_id: str | None = None,
    ) -> None:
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
        emit_event(event)

    total_targets = len(target_ids)
    for position, article_id in enumerate(sorted(target_ids), start=1):
        item = items_by_article_id[article_id]
        previous = previous_by_article_id.get(article_id)
        candidates = existing_by_article_id.get(article_id, [])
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
            chosen = matching[0]
            chosen_file_id = (
                string_attribute(chosen.attributes or {}, "file_id") or chosen.id
            )
            obsolete = [
                candidate for candidate in candidates if candidate.id != chosen.id
            ]
            cleanup_failures, cleanup_events = _delete_obsolete_files(
                vector_store_id,
                obsolete,
                keep_vector_store_file_id=chosen.id,
                new_file_id=chosen_file_id,
                item=item,
            )
            failures.extend(cleanup_failures)
            for cleanup_event in cleanup_events:
                emit_event(cleanup_event)

            synced_at = run_timestamp
            if (
                previous is not None
                and previous.content_hash == item.content_hash
                and previous.vector_store_file_id == chosen.id
            ):
                synced_at = previous.synced_at
            manifest_by_article_id[article_id] = ManifestArticle(
                article_id=article_id,
                file_name=item.file_name,
                source_url=item.source_url,
                content_hash=item.content_hash,
                file_id=chosen_file_id,
                vector_store_file_id=chosen.id,
                status=chosen.status,
                estimated_chunks=item.estimated_chunks,
                synced_at=synced_at,
            )
            record = SyncRecord(
                article_id=article_id,
                file_name=item.file_name,
                source_url=item.source_url,
                content_hash=item.content_hash,
                previous_hash=previous_hash,
                action=ACTION_SKIPPED,
                reason="Content hash unchanged",
                file_id=chosen_file_id,
                vector_store_file_id=chosen.id,
                status=chosen.status,
                estimated_chunks=item.estimated_chunks,
            )
            records.append(record)
            append_event(
                action=ACTION_SKIPPED,
                article_id=article_id,
                file_name=item.file_name,
                reason=record.reason,
                file_id=chosen_file_id,
                vector_store_file_id=chosen.id,
            )
            report_progress(
                f"[{position}/{total_targets}] skipped: {item.file_name}"
            )
            continue

        action = ACTION_UPDATED if previous_hash is not None else ACTION_ADDED
        new_file_id: str | None = None
        new_vector_store_file: VectorStoreFile | None = None
        stage = "upload"
        try:
            uploaded_file: FileObject = upload_file(
                item.file_name,
                item.index_content,
            )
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
            error = str(exc)
            failures.append(
                SyncFailure(
                    article_id=article_id,
                    file_name=item.file_name,
                    stage=stage,
                    error=error,
                    file_id=new_file_id,
                    vector_store_file_id=(
                        new_vector_store_file.id
                        if new_vector_store_file is not None
                        else None
                    ),
                )
            )
            records.append(
                SyncRecord(
                    article_id=article_id,
                    file_name=item.file_name,
                    source_url=item.source_url,
                    content_hash=item.content_hash,
                    previous_hash=previous_hash,
                    action=ACTION_FAILED,
                    reason=f"Failed during {stage}",
                    file_id=new_file_id,
                    vector_store_file_id=(
                        new_vector_store_file.id
                        if new_vector_store_file is not None
                        else None
                    ),
                    status="failed",
                    estimated_chunks=item.estimated_chunks,
                    error=error,
                )
            )
            append_event(
                action=ACTION_FAILED,
                article_id=article_id,
                file_name=item.file_name,
                stage=stage,
                error=error,
                file_id=new_file_id,
                vector_store_file_id=(
                    new_vector_store_file.id
                    if new_vector_store_file is not None
                    else None
                ),
            )
            report_progress(
                f"[{position}/{total_targets}] failed ({stage}): {item.file_name}: "
                f"{error}"
            )
            continue

        if settled_file.status != "completed":
            error = vector_store_file_error(settled_file)
            failures.append(
                SyncFailure(
                    article_id=article_id,
                    file_name=item.file_name,
                    stage="index",
                    error=error,
                    file_id=new_file_id,
                    vector_store_file_id=settled_file.id,
                )
            )
            records.append(
                SyncRecord(
                    article_id=article_id,
                    file_name=item.file_name,
                    source_url=item.source_url,
                    content_hash=item.content_hash,
                    previous_hash=previous_hash,
                    action=ACTION_FAILED,
                    reason="Vector Store indexing did not complete",
                    file_id=new_file_id,
                    vector_store_file_id=settled_file.id,
                    status=settled_file.status,
                    estimated_chunks=item.estimated_chunks,
                    error=error,
                )
            )
            append_event(
                action=ACTION_FAILED,
                article_id=article_id,
                file_name=item.file_name,
                stage="index",
                error=error,
                file_id=new_file_id,
                vector_store_file_id=settled_file.id,
            )
            report_progress(
                f"[{position}/{total_targets}] failed (index): {item.file_name}: "
                f"{error}"
            )
            continue

        cleanup_failures, cleanup_events = _delete_obsolete_files(
            vector_store_id,
            candidates,
            keep_vector_store_file_id=settled_file.id,
            new_file_id=new_file_id,
            item=item,
        )
        failures.extend(cleanup_failures)
        events.extend(cleanup_events)

        if new_file_id is None:
            raise RuntimeError(f"{item.file_name}: upload succeeded without file ID")
        manifest_by_article_id[article_id] = ManifestArticle(
            article_id=article_id,
            file_name=item.file_name,
            source_url=item.source_url,
            content_hash=item.content_hash,
            file_id=new_file_id,
            vector_store_file_id=settled_file.id,
            status=settled_file.status,
            estimated_chunks=item.estimated_chunks,
            synced_at=run_timestamp,
        )
        record = SyncRecord(
            article_id=article_id,
            file_name=item.file_name,
            source_url=item.source_url,
            content_hash=item.content_hash,
            previous_hash=previous_hash,
            action=action,
            reason=(
                "New article uploaded"
                if action == ACTION_ADDED
                else "Changed article uploaded before removing old version"
            ),
            file_id=new_file_id,
            vector_store_file_id=settled_file.id,
            status=settled_file.status,
            estimated_chunks=item.estimated_chunks,
        )
        records.append(record)
        append_event(
            action=action,
            article_id=article_id,
            file_name=item.file_name,
            reason=record.reason,
            file_id=new_file_id,
            vector_store_file_id=settled_file.id,
        )
        report_progress(
            f"[{position}/{total_targets}] {action}: {item.file_name}"
        )

    verification_failures = _verify_store(vector_store_id, target_ids)
    failures.extend(verification_failures)
    for failure in verification_failures:
        append_event(
            action=ACTION_FAILED,
            article_id=failure.article_id,
            file_name=failure.file_name,
            stage=failure.stage,
            error=failure.error,
        )
    verified = not verification_failures

    records.sort(key=lambda record: record.article_id)
    ordered_ids = sorted(target_ids)
    manifest = Manifest(
        schema_version=MANIFEST_SCHEMA_VERSION,
        vector_store_id=vector_store_id,
        target_count=len(target_ids),
        articles=tuple(
            manifest_by_article_id[article_id]
            for article_id in ordered_ids
            if article_id in manifest_by_article_id
        ),
    )
    saved_manifest_path: Path | None = None
    if manifest_file is not None:
        saved_manifest_path = write_manifest(manifest_file, manifest)

    added_count = sum(1 for record in records if record.action == ACTION_ADDED)
    updated_count = sum(1 for record in records if record.action == ACTION_UPDATED)
    skipped_count = sum(1 for record in records if record.action == ACTION_SKIPPED)
    failed_documents = sum(
        1 for record in records if record.action == ACTION_FAILED
    )
    completed_documents = sum(
        1 for record in records if record.status == "completed"
    )
    total_estimated_chunks = sum(
        item.estimated_chunks for item in items_by_article_id.values()
    )

    emit_event(
        {
            "timestamp": datetime.now(UTC).isoformat(),
            "action": "summary",
            "target_files": total_targets,
            "added": added_count,
            "updated": updated_count,
            "skipped": skipped_count,
            "failed": len(failures),
            "completed_documents": completed_documents,
            "failed_documents": failed_documents,
            "verified": verified,
        }
    )
    log_path = _write_log(run_dir, run_id, events)

    report: dict[str, object] = {
        "timestamp": run_timestamp,
        "run_id": run_id,
        "vector_store_id": vector_store_id,
        "target_files": total_targets,
        "added_files": added_count,
        "updated_files": updated_count,
        "skipped_files": skipped_count,
        "failed": len(failures),
        "completed_documents": completed_documents,
        "failed_documents": failed_documents,
        "estimated_chunks": total_estimated_chunks,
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
    report_path = (
        _write_json(run_dir / "report.json", report) if run_dir is not None else None
    )

    return TargetSyncSummary(
        vector_store_id=vector_store_id,
        target_files=total_targets,
        added=added_count,
        updated=updated_count,
        skipped=skipped_count,
        failed=len(failures),
        completed_documents=completed_documents,
        failed_documents=failed_documents,
        estimated_chunks=total_estimated_chunks,
        verified=verified,
        records=tuple(records),
        failures=tuple(failures),
        manifest_path=saved_manifest_path,
        report_path=report_path,
        log_path=log_path,
    )
