"""Fetch Zendesk help center articles into the raw JSON file."""

from __future__ import annotations

import json
from typing import Any

from src.integrations.zendesk import fetch_articles
from src.paths import RAW_FILE


def save_articles(articles: list[dict[str, Any]]) -> None:
    RAW_FILE.parent.mkdir(parents=True, exist_ok=True)

    with RAW_FILE.open("w", encoding="utf-8") as file:
        json.dump(articles, file, ensure_ascii=False, indent=2)

    print(f"Saved {len(articles)} articles.")


def fetch_and_save_articles() -> int:
    articles = fetch_articles()
    save_articles(articles)
    return len(articles)
