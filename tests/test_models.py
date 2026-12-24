"""Tests for the Article model validation."""

from __future__ import annotations

import unittest

from src.ingestion.models import Article


def _raw(**overrides: object) -> dict[str, object]:
    raw: dict[str, object] = {
        "id": 123,
        "title": "  Sample   Article  ",
        "html_url": "https://support.optisigns.com/hc/en-us/articles/123-Sample",
        "updated_at": "2026-12-07T22:56:50Z",
        "locale": "en-us",
        "section_id": 456,
        "label_names": ["news", "news", " updates "],
        "body": "<p>Hello</p>",
    }
    raw.update(overrides)
    return raw


class ArticleModelTests(unittest.TestCase):
    def test_from_raw_normalizes_and_validates_fields(self) -> None:
        article = Article.from_raw(_raw())

        self.assertEqual(article.id, 123)
        self.assertEqual(article.title, "Sample Article")
        self.assertEqual(article.locale, "en-us")
        self.assertEqual(article.section_id, 456)
        self.assertEqual(article.labels, ("news", "updates"))
        self.assertEqual(article.updated_at.isoformat(), "2026-12-07T22:56:50+00:00")
        self.assertEqual(article.body_html, "<p>Hello</p>")

    def test_optional_section_can_be_missing_or_null(self) -> None:
        missing = _raw()
        del missing["section_id"]
        self.assertIsNone(Article.from_raw(missing).section_id)

        null_section = Article.from_raw(_raw(section_id=None))
        self.assertIsNone(null_section.section_id)

    def test_invalid_types_raise_type_error(self) -> None:
        with self.assertRaises(TypeError):
            Article.from_raw(_raw(id="123"))
        with self.assertRaises(TypeError):
            Article.from_raw(_raw(id=True))
        with self.assertRaises(TypeError):
            Article.from_raw(_raw(label_names="news"))
        with self.assertRaises(TypeError):
            Article.from_raw(_raw(label_names=["news", 1]))

    def test_invalid_values_raise_value_error(self) -> None:
        with self.assertRaises(ValueError):
            Article.from_raw(_raw(title="   "))
        with self.assertRaises(ValueError):
            Article.from_raw(_raw(html_url="/relative/path"))
        with self.assertRaises(ValueError):
            Article.from_raw(_raw(updated_at="not-a-date"))
        with self.assertRaises(ValueError):
            Article.from_raw(_raw(updated_at="2026-12-07T22:56:50"))
        with self.assertRaises(ValueError):
            Article.from_raw(_raw(locale=" "))
        with self.assertRaises(ValueError):
            Article.from_raw(_raw(body="  "))


if __name__ == "__main__":
    unittest.main()
