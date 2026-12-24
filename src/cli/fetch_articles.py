"""CLI entry point for fetching raw Zendesk articles."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.ingestion.fetch import fetch_and_save_articles  # noqa: E402


def main() -> int:
    fetch_and_save_articles()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
