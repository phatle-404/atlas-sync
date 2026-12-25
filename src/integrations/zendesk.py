"""Zendesk Help Center API client."""

from __future__ import annotations

from typing import Any

import requests

from src.settings import ARTICLE_URL, ZENDESK_API_VERSION

base_url = (
    ARTICLE_URL
    if ARTICLE_URL.startswith(("http://", "https://"))
    else f"https://{ARTICLE_URL}"
)
GET_ARTICLES_URL = (
    f"{base_url.rstrip('/')}/{ZENDESK_API_VERSION.strip('/')}/help_center/articles.json"
)


def fetch_articles() -> list[dict[str, Any]]:
    articles: list[dict[str, Any]] = []
    url: str | None = GET_ARTICLES_URL

    while url:
        response = requests.get(url, timeout=30)
        response.raise_for_status()
        data = response.json()

        page_articles = data.get("articles", [])
        articles.extend(page_articles)

        print(f"Fetched {len(page_articles)} articles. Total: {len(articles)}")

        url = data.get("next_page")

    return articles
