"""CLI entry point for synchronizing Markdown files with an OpenAI Vector Store."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.services.vector_store import sync_markdown_files  # noqa: E402
from src.settings import OPENAI_VECTOR_STORE_ID  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Upload and synchronize Markdown files with an OpenAI Vector Store."
    )
    parser.add_argument(
        "--reindex",
        action="store_true",
        help=(
            "Reindex updated files by uploading the new version before "
            "deleting the old one."
        ),
    )
    args = parser.parse_args()

    try:
        summary = sync_markdown_files(
            OPENAI_VECTOR_STORE_ID,
            reindex=args.reindex,
            progress=print,
        )
    except (FileNotFoundError, ValueError) as exc:
        print(f"ERROR: {exc}")
        return 1

    print(f"OpenAI Vector Store: {summary.vector_store_id}")
    print(
        f"Markdown files: {summary.total_files} | "
        f"uploaded: {summary.uploaded} | "
        f"reindexed: {summary.reindexed} | "
        f"skipped unchanged: {summary.skipped_unchanged} | "
        f"skipped updated: {summary.skipped_updated} | "
        f"failed: {summary.failed}"
    )
    print(
        f"Documents: completed={summary.completed_documents}, "
        f"failed={summary.failed_documents}"
    )
    print(f"Estimated chunks: {summary.estimated_chunks} (local tiktoken estimate)")
    for failure in summary.failures:
        name = failure.file_name or failure.vector_store_file_id or "unknown"
        print(f"ERROR [{name}]: {failure.error}")
    if summary.report_path is not None:
        print(f"Report saved to {summary.report_path}")

    return 1 if summary.failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
