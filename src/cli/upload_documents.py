"""CLI entry point for synchronizing the target articles with a Vector Store."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.integrations.openai_vector_store import (  # noqa: E402
    DEFAULT_VECTOR_STORE_NAME,
    resolve_vector_store,
)
from src.paths import MARKDOWN_DIR  # noqa: E402
from src.services.target_sync import (  # noqa: E402
    TargetSyncSummary,
    sync_target_articles,
)
from src.settings import OPENAI_VECTOR_STORE_ID  # noqa: E402
from src.targets import load_target_article_ids  # noqa: E402


def print_upload_summary(summary: TargetSyncSummary) -> None:
    """Print the outcome of one targeted delta synchronization run."""
    print(f"OpenAI Vector Store: {summary.vector_store_id}")
    print(
        f"Target files: {summary.target_files} | "
        f"added: {summary.added} | "
        f"updated: {summary.updated} | "
        f"skipped: {summary.skipped} | "
        f"failed: {summary.failed}"
    )
    print(
        f"Documents: completed={summary.completed_documents}, "
        f"failed={summary.failed_documents} | "
        f"store verified: {summary.verified}"
    )
    print(f"Estimated chunks: {summary.estimated_chunks} (local tiktoken estimate)")
    for failure in summary.failures:
        name = failure.file_name or failure.article_id or "store"
        print(f"ERROR [{name}] ({failure.stage}): {failure.error}")
    if summary.manifest_path is not None:
        print(f"Manifest saved to {summary.manifest_path}")
    if summary.log_path is not None:
        print(f"Log saved to {summary.log_path}")
    if summary.report_path is not None:
        print(f"Report saved to {summary.report_path}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Synchronize the fixed target articles with an OpenAI Vector Store."
        )
    )
    parser.parse_args()

    try:
        target_article_ids = load_target_article_ids()
        store = resolve_vector_store(
            OPENAI_VECTOR_STORE_ID,
            DEFAULT_VECTOR_STORE_NAME,
        )
        summary = sync_target_articles(
            store.id,
            target_article_ids,
            MARKDOWN_DIR,
            progress=print,
        )
    except Exception as exc:
        print(f"ERROR: {exc}")
        return 1

    print_upload_summary(summary)
    return 1 if summary.failures or not summary.verified else 0


if __name__ == "__main__":
    raise SystemExit(main())
