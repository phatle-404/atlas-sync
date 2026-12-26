"""Tests for the fixed target article allowlist."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.targets import (
    ARTICLE_LIST_FILE,
    SANITY_ARTICLE_ID,
    TARGET_ARTICLE_COUNT,
    load_target_article_ids,
)


class TargetAllowlistTests(unittest.TestCase):
    def test_repository_allowlist_has_30_unique_articles_including_sanity(
        self,
    ) -> None:
        article_ids = load_target_article_ids()

        self.assertEqual(len(article_ids), TARGET_ARTICLE_COUNT)
        self.assertEqual(len(set(article_ids)), TARGET_ARTICLE_COUNT)
        self.assertIn(SANITY_ARTICLE_ID, article_ids)
        self.assertTrue(ARTICLE_LIST_FILE.exists())

    def test_rejects_wrong_count(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "articles.json"
            path.write_text(
                json.dumps([SANITY_ARTICLE_ID]),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError) as context:
                load_target_article_ids(path)

        self.assertIn("expected exactly 30", str(context.exception))

    def test_rejects_duplicates(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "articles.json"
            raw_ids = [SANITY_ARTICLE_ID, *range(1, 29), SANITY_ARTICLE_ID]
            path.write_text(json.dumps(raw_ids), encoding="utf-8")
            with self.assertRaises(ValueError) as context:
                load_target_article_ids(path)

        self.assertIn("duplicate", str(context.exception))

    def test_rejects_missing_sanity_article(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "articles.json"
            path.write_text(json.dumps(list(range(1, 31))), encoding="utf-8")
            with self.assertRaises(ValueError) as context:
                load_target_article_ids(path)

        self.assertIn(str(SANITY_ARTICLE_ID), str(context.exception))


if __name__ == "__main__":
    unittest.main()
