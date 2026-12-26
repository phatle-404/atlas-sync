"""Fixed allowlist of articles converted and synchronized by atlas-sync."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import cast

from src.converter.models import Article
from src.paths import TARGET_ARTICLE_FILE

ARTICLE_LIST_FILE = TARGET_ARTICLE_FILE
TARGET_ARTICLE_COUNT = 30
SANITY_ARTICLE_ID = 36501302096915


def load_target_article_ids(path: Path = ARTICLE_LIST_FILE) -> tuple[int, ...]:
    """Load and validate the fixed 30-article allowlist."""
    raw_data: object = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw_data, list):
        raise TypeError(f"{path}: expected a JSON array of article IDs")
    items = cast("list[object]", raw_data)

    article_ids: list[int] = []
    seen_ids: set[int] = set()
    for index, item in enumerate(items):
        if isinstance(item, bool) or not isinstance(item, int) or item <= 0:
            raise ValueError(
                f"{path}: article ID at index {index} must be a positive integer"
            )
        if item in seen_ids:
            raise ValueError(f"{path}: duplicate article ID {item}")
        seen_ids.add(item)
        article_ids.append(item)

    if len(article_ids) != TARGET_ARTICLE_COUNT:
        raise ValueError(
            f"{path}: expected exactly {TARGET_ARTICLE_COUNT} article IDs, "
            f"got {len(article_ids)}"
        )
    if SANITY_ARTICLE_ID not in seen_ids:
        raise ValueError(
            f"{path}: sanity test article ID {SANITY_ARTICLE_ID} is required"
        )
    return tuple(article_ids)


def select_target_articles(
    articles: Sequence[Article],
    article_ids: Sequence[int],
) -> tuple[Article, ...]:
    """Return the allowlisted articles or fail if any target is missing."""
    articles_by_id = {article.id: article for article in articles}
    missing_ids = [
        article_id for article_id in article_ids if article_id not in articles_by_id
    ]
    if missing_ids:
        missing = ", ".join(str(article_id) for article_id in missing_ids)
        raise ValueError(f"Target article IDs not found in raw snapshot: {missing}")
    return tuple(articles_by_id[article_id] for article_id in article_ids)
