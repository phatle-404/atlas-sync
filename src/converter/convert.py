"""Convert raw Zendesk article HTML into clean Markdown files."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import cast

from bs4 import BeautifulSoup
from markdownify import BACKSLASH

from src.converter.constants import IMAGE_PARENT_TAGS
from src.converter.html_cleanup import clean_html, parse_html
from src.converter.markdown_helpers import (
    ArticleMarkdownConverter,
    article_filename,
    build_frontmatter,
    code_language,
    escape_markdown_text,
    normalize_markdown,
)
from src.converter.models import Article
from src.paths import MARKDOWN_DIR, RAW_FILE
from src.targets import select_target_articles


def html_to_markdown(soup: BeautifulSoup, article: Article) -> str:
    """Render cleaned HTML and article metadata as Markdown."""
    converter = ArticleMarkdownConverter(
        heading_style="ATX",
        bullets="-",
        newline_style=BACKSLASH,
        escape_misc=True,
        code_language_callback=code_language,
        keep_inline_images_in=list(IMAGE_PARENT_TAGS),
    )
    body = normalize_markdown(converter.convert_soup(soup))

    parts = [
        build_frontmatter(article),
        "",
        f"# {escape_markdown_text(article.title)}",
        "",
        f"Article URL: {article.source_url}",
    ]
    if body:
        parts.extend(["", body])
    return "\n".join(parts) + "\n"


def save_markdown(
    article: Article, markdown: str, output_dir: Path = MARKDOWN_DIR
) -> Path:
    """Write an article's Markdown file and return its path."""
    output_dir.mkdir(parents=True, exist_ok=True)
    output_file = output_dir / article_filename(article)
    output_file.write_text(markdown, encoding="utf-8", newline="\n")
    return output_file


def load_articles(raw_file: Path) -> tuple[Article, ...]:
    """Load and validate all articles from the raw JSON file."""
    raw_data: object = json.loads(raw_file.read_text(encoding="utf-8"))
    if not isinstance(raw_data, list):
        raise TypeError(f"{raw_file}: expected a JSON array of articles")
    items = cast("list[object]", raw_data)

    articles: list[Article] = []
    seen_ids: set[int] = set()
    for index, item in enumerate(items):
        if not isinstance(item, Mapping):
            raise TypeError(f"{raw_file}: article at index {index} is not an object")
        raw_article = cast("Mapping[str, object]", item)
        try:
            article = Article.from_raw(raw_article)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"{raw_file}: invalid article at index {index}: {exc}"
            ) from exc
        if article.id in seen_ids:
            raise ValueError(f"{raw_file}: duplicate article id {article.id}")
        seen_ids.add(article.id)
        articles.append(article)

    if not articles:
        raise ValueError(f"{raw_file}: no articles found")
    articles.sort(key=lambda article: article.id)
    return tuple(articles)


def _convert_articles(articles: Sequence[Article], output_dir: Path) -> int:
    expected_files: set[str] = set()
    for article in articles:
        soup = parse_html(article.body_html)
        soup = clean_html(soup, article.source_url)
        markdown = html_to_markdown(soup, article)
        output_file = save_markdown(article, markdown, output_dir)
        expected_files.add(output_file.name)

    for stale_file in output_dir.glob("*.md"):
        if stale_file.name not in expected_files:
            stale_file.unlink()

    print(f"Converted {len(articles)} articles to {output_dir}")
    return len(articles)


def convert_all_articles(
    raw_file: Path = RAW_FILE, output_dir: Path = MARKDOWN_DIR
) -> int:
    """Convert every raw article to a Markdown file and return the count."""
    return _convert_articles(load_articles(raw_file), output_dir)


def convert_selected_articles(
    article_ids: Sequence[int],
    raw_file: Path = RAW_FILE,
    output_dir: Path = MARKDOWN_DIR,
) -> int:
    """Convert only the articles in the fixed allowlist."""
    articles = load_articles(raw_file)
    selected_articles = select_target_articles(articles, article_ids)
    return _convert_articles(selected_articles, output_dir)
