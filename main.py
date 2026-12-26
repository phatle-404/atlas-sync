"""Run the complete atlas-sync pipeline once."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.services.target_sync import TargetSyncSummary


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser without loading application settings."""
    parser = argparse.ArgumentParser(
        description=(
            "Fetch Zendesk articles, convert the fixed 40 target articles to "
            "Markdown, and delta-synchronize them with an OpenAI Vector Store."
        )
    )
    return parser


def run_pipeline(
    *,
    progress: Callable[[str], None] = print,
) -> TargetSyncSummary:
    """Run fetch, targeted convert, and manifest-driven synchronization once."""
    from src.converter.convert import convert_selected_articles
    from src.integrations.openai_vector_store import (
        DEFAULT_VECTOR_STORE_NAME,
        resolve_vector_store,
    )
    from src.paths import MARKDOWN_DIR
    from src.scraper.fetch import fetch_and_save_articles
    from src.services.target_sync import sync_target_articles
    from src.settings import OPENAI_VECTOR_STORE_ID
    from src.targets import load_target_article_ids

    target_article_ids = load_target_article_ids()

    progress("==> Fetching Zendesk articles...")
    fetch_and_save_articles()

    progress(
        f"==> Converting {len(target_article_ids)} target articles to Markdown..."
    )
    convert_selected_articles(target_article_ids)

    configured_store_id = OPENAI_VECTOR_STORE_ID.strip()
    if configured_store_id:
        progress("==> Validating pinned OpenAI Vector Store...")
    else:
        progress(
            f"==> Resolving OpenAI Vector Store named {DEFAULT_VECTOR_STORE_NAME!r}..."
        )
    store = resolve_vector_store(configured_store_id, DEFAULT_VECTOR_STORE_NAME)

    vector_store_id = store.id
    progress(f"Using OpenAI Vector Store: {vector_store_id}")

    progress("==> Synchronizing target Markdown files...")
    return sync_target_articles(
        vector_store_id,
        target_article_ids,
        MARKDOWN_DIR,
        progress=progress,
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Run the pipeline once and return a process exit code."""
    build_parser().parse_args(argv)

    try:
        from src.cli.upload_documents import print_upload_summary

        summary = run_pipeline()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print_upload_summary(summary)
    return 1 if summary.failures or not summary.verified else 0


if __name__ == "__main__":
    raise SystemExit(main())
