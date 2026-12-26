"""CLI entry point for converting allowlisted raw articles to Markdown."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.converter.convert import convert_selected_articles  # noqa: E402
from src.targets import load_target_article_ids  # noqa: E402


def main() -> int:
    try:
        article_ids = load_target_article_ids()
        convert_selected_articles(article_ids)
    except (FileNotFoundError, ValueError) as exc:
        print(f"ERROR: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
