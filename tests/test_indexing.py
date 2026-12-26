"""Tests for preparing Markdown content for Vector Store indexing."""

from __future__ import annotations

import unittest

from src.services import indexing

URL = (
    "https://support.optisigns.com/hc/en-us/articles/"
    "36501302096915-How-to-access-the-Troubleshooting-page-of-the-OptiSigns-Player"
)


def _markdown(body: str = "Short body.") -> str:
    return (
        "---\n"
        "id: 36501302096915\n"
        'title: "Title"\n'
        "---\n\n"
        "# Title\n\n"
        f"Article URL: {URL}\n\n"
        f"{body}\n"
    )


def _token_chunks(text: str) -> list[str]:
    encoding = indexing._get_encoding()
    tokens = encoding.encode(text)
    max_tokens = indexing.UPLOAD_MAX_TOKENS_PER_CHUNK
    overlap = indexing.UPLOAD_MAX_OVERLAP_TOKENS
    step = max_tokens - overlap
    chunks: list[str] = []
    start = 0
    while start < len(tokens):
        chunks.append(encoding.decode(tokens[start : start + max_tokens]))
        if start + max_tokens >= len(tokens):
            break
        start += step
    return chunks


class EstimateChunkCountTests(unittest.TestCase):
    def test_short_text_is_one_chunk(self) -> None:
        self.assertEqual(indexing.estimate_chunk_count("hello world"), 1)

    def test_empty_text_has_zero_chunks(self) -> None:
        self.assertEqual(indexing.estimate_chunk_count("   \n"), 0)

    def test_long_text_uses_overlap_step(self) -> None:
        text = " ".join(["word"] * 2000)
        self.assertGreater(indexing.estimate_chunk_count(text), 1)

    def test_invalid_overlap_raises(self) -> None:
        with self.assertRaises(ValueError):
            indexing.estimate_chunk_count(
                "word " * 100,
                max_tokens_per_chunk=500,
                max_overlap_tokens=500,
            )


class BuildIndexContentTests(unittest.TestCase):
    def test_repeats_article_url_and_removes_attachment_ids(self) -> None:
        paragraph = " ".join(
            ["This sentence explains how to troubleshoot the OptiSigns player."] * 40
        )
        body = "\n".join(
            [
                "# How to access",
                "",
                f"Article URL: {URL}",
                "",
                "## Section One",
                "",
                paragraph,
                "",
                "![Screenshot](https://support.optisigns.com/hc/"
                "article_attachments/36501689295763)",
                "",
                "## Section Two",
                "",
                paragraph,
                "",
                "## Section Three",
                "",
                paragraph,
            ]
        )

        indexed = indexing.build_index_content(_markdown(body))

        self.assertNotIn("36501689295763", indexed)
        self.assertIn("[Image: Screenshot]", indexed)
        chunks = _token_chunks(indexed)
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertIn(f"Article URL: {URL}", chunk)

    def test_short_article_keeps_single_article_url(self) -> None:
        indexed = indexing.build_index_content(_markdown())
        self.assertEqual(indexed.count("Article URL:"), 1)

    def test_does_not_inject_inside_code_fence(self) -> None:
        paragraph = " ".join(["word"] * 300)
        markdown = _markdown("```\n" + paragraph + "\n```")
        indexed = indexing.build_index_content(markdown)
        fence_start = indexed.index("```")
        fence_end = indexed.index("```", fence_start + 3)
        self.assertEqual(
            indexed[fence_start:fence_end].count("Article URL:"),
            0,
        )


if __name__ == "__main__":
    unittest.main()
