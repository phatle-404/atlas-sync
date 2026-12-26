"""Tests for converting only the fixed target article set."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.converter.convert import convert_selected_articles
from src.targets import SANITY_ARTICLE_ID, load_target_article_ids


def _raw_article(article_id: int) -> dict[str, object]:
    return {
        "id": article_id,
        "title": f"Article {article_id}",
        "html_url": f"https://example.com/hc/articles/{article_id}-Article",
        "updated_at": "2026-12-07T22:56:50Z",
        "locale": "en-us",
        "section_id": 99,
        "label_names": ["guide"],
        "body": f"<p>Body {article_id}</p>",
    }


class ConvertSelectedArticlesTests(unittest.TestCase):
    def test_converts_only_selected_articles_and_prunes_stale_files(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            raw_file = root / "articles.json"
            raw_file.write_text(
                json.dumps([_raw_article(1), _raw_article(2), _raw_article(3)]),
                encoding="utf-8",
            )
            output_dir = root / "markdown"
            output_dir.mkdir()
            stale_file = output_dir / "stale.md"
            stale_file.write_text("old", encoding="utf-8")

            count = convert_selected_articles([1, 3], raw_file, output_dir)

            self.assertEqual(count, 2)
            self.assertFalse(stale_file.exists())
            self.assertEqual(
                sorted(path.name for path in output_dir.glob("*.md")),
                ["article-1-1.md", "article-3-3.md"],
            )

    def test_missing_target_aborts_before_pruning_existing_markdown(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            raw_file = root / "articles.json"
            raw_file.write_text(json.dumps([_raw_article(1)]), encoding="utf-8")
            output_dir = root / "markdown"
            output_dir.mkdir()
            existing_file = output_dir / "existing.md"
            existing_file.write_text("old", encoding="utf-8")

            with self.assertRaises(ValueError) as context:
                convert_selected_articles([1, 999], raw_file, output_dir)

            self.assertIn("999", str(context.exception))
            self.assertTrue(existing_file.exists())

    def test_converts_all_allowlisted_articles_from_synthetic_snapshot(self) -> None:
        target_ids = load_target_article_ids()

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            raw_file = root / "articles.json"
            raw_file.write_text(
                json.dumps([_raw_article(article_id) for article_id in target_ids]),
                encoding="utf-8",
            )
            output_dir = root / "markdown"
            count = convert_selected_articles(target_ids, raw_file, output_dir)
            files = list(output_dir.glob("*.md"))

        self.assertEqual(count, 40)
        self.assertEqual(len(files), 40)
        self.assertTrue(
            any(str(SANITY_ARTICLE_ID) in file.name for file in files)
        )


if __name__ == "__main__":
    unittest.main()
