"""Fetch Zendesk help center articles into the raw JSON file."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.integrations.zendesk import fetch_articles

PROJECT_ROOT = Path(__file__).resolve().parents[2]
OUTPUT_FILE = PROJECT_ROOT / "data/raw/articles.json"


def save_articles(articles: list[dict[str, Any]]) -> None:
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)

    with OUTPUT_FILE.open("w", encoding="utf-8") as file:
        json.dump(articles, file, ensure_ascii=False, indent=2)

    print(f"Saved {len(articles)} articles.")


def fetch_and_save_articles() -> int:
    articles = fetch_articles()
    save_articles(articles)
    return len(articles)
