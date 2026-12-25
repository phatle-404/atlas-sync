"""Tests for HTML-to-Markdown article conversion."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.ingestion.convert import (
    convert_all_articles,
    html_to_markdown,
    load_articles,
    save_markdown,
)
from src.ingestion.helpers.constants import RAW_FILE
from src.ingestion.helpers.html_cleanup import clean_html, parse_html
from src.ingestion.helpers.markdown_helpers import article_filename, slugify
from src.ingestion.models import Article


def _article(body: str, *, title: str = "Sample Article") -> Article:
    raw: dict[str, object] = {
        "id": 12345,
        "title": title,
        "html_url": (
            "https://support.optisigns.com/hc/en-us/articles/12345-Sample-Article"
        ),
        "updated_at": "2026-12-07T22:56:50Z",
        "locale": "en-us",
        "section_id": 99,
        "label_names": ["guide", "how-to"],
        "body": body,
    }
    return Article.from_raw(raw)


def _convert(article: Article) -> str:
    soup = parse_html(article.body_html)
    soup = clean_html(soup, article.source_url)
    return html_to_markdown(soup, article)


def _body(markdown: str) -> str:
    return markdown.split("---\n", 2)[2]


class ConversionTests(unittest.TestCase):
    def test_frontmatter_title_and_preserved_headings(self) -> None:
        article = _article(
            "<h1>Section One</h1><h3>Sub</h3><h4>Detail</h4>",
            title='How to: "Use" <X> & More',
        )
        markdown = _convert(article)

        self.assertIn("id: 12345\n", markdown)
        self.assertIn('title: "How to: \\"Use\\" <X> & More"\n', markdown)
        self.assertNotIn("source_url:", markdown)
        self.assertIn('updated_at: "2026-12-07T22:56:50Z"\n', markdown)
        self.assertIn('labels: ["guide", "how-to"]\n', markdown)
        body = _body(markdown)
        self.assertIn(r'# How to: "Use" \<X\> & More', body)
        self.assertIn(
            "\nArticle URL: "
            "https://support.optisigns.com/hc/en-us/articles/12345-Sample-Article\n",
            body,
        )
        self.assertIn("\n# Section One\n", body)
        self.assertIn("\n### Sub\n", body)
        self.assertIn("\n#### Detail\n", body)

    def test_preserves_relative_links_anchors_and_images(self) -> None:
        body = (
            '<p><a name="WhatYoullNeed"></a></p>'
            '<h2 id="h_123">What You\'ll Need</h2>'
            "<p>"
            '<a href="#WhatYoullNeed">jump</a> '
            '<a href="/hc/foo">relative</a> '
            '<a href="../other">parent</a> '
            '<a href="//cdn.example.com/file">protocol relative</a> '
            '<a href="support@optisigns.com">email</a> '
            '<a href="javascript:alert(1)">unsafe</a>'
            "</p>"
            '<p><img src="/images/example.png" alt="A simple image"></p>'
        )
        markdown = _convert(_article(body))
        content = _body(markdown)

        self.assertIn('<a id="WhatYoullNeed"></a>', content)
        self.assertIn("## What You'll Need", content)
        self.assertIn("[jump](#WhatYoullNeed)", content)
        self.assertIn("[relative](https://support.optisigns.com/hc/foo)", content)
        self.assertIn("[parent](https://support.optisigns.com/hc/en-us/other)", content)
        self.assertIn("[protocol relative](https://cdn.example.com/file)", content)
        self.assertIn("[email](mailto:support@optisigns.com)", content)
        self.assertIn("unsafe", content)
        self.assertNotIn("javascript:", content)
        self.assertIn(
            "![A simple image](https://support.optisigns.com/images/example.png)",
            content,
        )

    def test_preserves_code_blocks_and_inline_code(self) -> None:
        body = (
            "<p>Run <code>printf `hi`</code> now.</p>"
            '<pre><code class="language-json">{\n  "a": 1\n}\n</code></pre>'
            '<pre class="wysiwyg-code-block"><code class="language-auto">'
            "line 1\n\nline 3\n</code></pre>"
        )
        markdown = _convert(_article(body))
        content = _body(markdown)

        self.assertIn("`` printf `hi` ``", content)
        self.assertIn('```json\n{\n  "a": 1\n}\n```', content)
        self.assertIn("```\nline 1\n\nline 3\n```", content)

    def test_preserves_images_in_tables_and_converts_cells_safely(self) -> None:
        body = (
            "<figure><table><thead><tr><th>Name</th><th>Value</th></tr></thead>"
            "<tbody><tr><td><img src='https://example.com/a.png' alt='A'>"
            "</td><td><h4>Heading</h4>a | b</td></tr></tbody>"
            "</table></figure>"
        )
        markdown = _convert(_article(body))
        content = _body(markdown)

        self.assertIn("| Name | Value |", content)
        self.assertIn("| --- | --- |", content)
        self.assertIn(
            "| ![A](https://example.com/a.png) | **Heading** a \\| b |",
            content,
        )

    def test_preserves_headerless_tables_with_valid_gfm_header(self) -> None:
        body = (
            "<table><tbody>"
            "<tr><td><p><strong>NOTE</strong></p></td></tr>"
            "<tr><td>Body text</td></tr>"
            "</tbody></table>"
        )
        markdown = _convert(_article(body))
        content = _body(markdown)

        self.assertIn("|  |\n| --- |\n| **NOTE** |\n| Body text |", content)

    def test_converts_media_to_markdown_links(self) -> None:
        body = (
            '<iframe src="//www.youtube-nocookie.com/embed/GyWZd10ure0" '
            'width="560" height="315"></iframe>'
            '<video title="Demo Video" '
            'src="https://support.optisigns.com/hc/article_attachments/1">'
            "</video>"
            '<iframe src="https://www.canva.com/design/abc/view?embed"></iframe>'
        )
        markdown = _convert(_article(body))
        content = _body(markdown)

        self.assertIn(
            "[Embedded content](https://www.youtube-nocookie.com/embed/GyWZd10ure0)",
            content,
        )
        self.assertIn(
            "[Video: Demo Video](https://support.optisigns.com/hc/article_attachments/1)",
            content,
        )
        self.assertIn(
            "[Embedded content](https://www.canva.com/design/abc/view?embed)",
            content,
        )

    def test_removes_navigation_and_chrome_but_keeps_content(self) -> None:
        body = (
            "<script>alert(1)</script><style>.x{}</style>"
            '<nav><a href="/home">Home</a></nav>'
            "<p>Before content</p>"
            "<aside>Share on Facebook</aside>"
            "<hr>"
            '<p><a name="RelatedArticles"></a></p>'
            "<h2>Related Articles</h2>"
            "<ul><li><a href='https://example.com/related'>Related link</a></li></ul>"
            "<h2>Related documentation</h2>"
            "<p>See <a href='https://example.com/docs'>the docs</a>.</p>"
            "<h2>Related Articles in Practice</h2>"
            "<p>Keep this section</p>"
            "<h3>Next Section</h3>"
            "<p>Keep this content</p>"
        )
        markdown = _convert(_article(body))
        content = _body(markdown)

        self.assertIn("Before content", content)
        self.assertIn("## Related Articles in Practice", content)
        self.assertIn("Keep this section", content)
        self.assertIn("## Next Section", content)
        self.assertIn("Keep this content", content)
        self.assertNotIn("Related Articles\n", content)
        self.assertNotIn("Related documentation", content)
        self.assertNotIn("Related link", content)
        self.assertNotIn("the docs", content)
        self.assertNotIn("RelatedArticles", content)
        self.assertNotIn("Share on Facebook", content)
        self.assertNotIn("alert(1)", content)
        self.assertNotIn(".x{}", content)
        self.assertNotIn("Home", content)

    def test_escapes_literal_angle_brackets_in_prose(self) -> None:
        markdown = _convert(
            _article("<p>Grant consent for &lt;your tenant&gt; now.</p>")
        )
        content = _body(markdown)

        self.assertIn("Grant consent for \\<your tenant\\> now.", content)

    def test_removes_empty_headings_and_unwraps_image_only_headings(self) -> None:
        body = (
            "<h2> </h2>"
            "<h4><img src='https://example.com/pic.png' alt='pic'></h4>"
            "<p>Text</p>"
        )
        markdown = _convert(_article(body))
        content = _body(markdown)

        self.assertNotIn("##\n##", content)
        self.assertIn("![pic](https://example.com/pic.png)", content)
        self.assertNotIn("####", content)

    def test_slugify_and_filename_include_id(self) -> None:
        article = _article("<p>Body</p>", title="How to Use Trash & Restore!")
        self.assertEqual(
            slugify("How to Use Trash & Restore!"), "how-to-use-trash-restore"
        )
        self.assertEqual(article_filename(article), "how-to-use-trash-restore-12345.md")
        self.assertEqual(slugify("!!!"), "article")

    def test_save_markdown_writes_expected_file(self) -> None:
        article = _article("<p>Body</p>")
        markdown = _convert(article)

        with tempfile.TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir)
            output_file = save_markdown(article, markdown, output_dir)

            self.assertEqual(output_file.name, "sample-article-12345.md")
            self.assertEqual(output_file.read_text(encoding="utf-8"), markdown)


class RealDataEndToEndTests(unittest.TestCase):
    def test_loads_all_articles_and_converts_to_markdown_files(self) -> None:
        articles = load_articles(RAW_FILE)
        self.assertEqual(len(articles), 399)

        with tempfile.TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir)
            stale_file = output_dir / "stale.md"
            stale_file.write_text("old content", encoding="utf-8")
            count = convert_all_articles(RAW_FILE, output_dir)
            self.assertEqual(count, 399)
            self.assertFalse(stale_file.exists())
            files = list(output_dir.glob("*.md"))
            self.assertEqual(len(files), 399)

            for article in articles:
                output_file = output_dir / article_filename(article)
                self.assertTrue(output_file.exists(), output_file)
                text = output_file.read_text(encoding="utf-8")
                self.assertTrue(text.startswith("---\n"))
                self.assertNotIn("source_url:", text)
                self.assertIn(f"\nArticle URL: {article.source_url}\n", text)
                self.assertEqual(text.count("Article URL:"), 1)
                self.assertIn(f"id: {article.id}\n", text)
                self.assertNotRegex(text, r"(?m)^#{1,6} Related Articles\s*$")
                self.assertNotRegex(text, r"(?m)^#{1,6} Related documentation\s*$")

            sample = (
                output_dir
                / "how-to-use-trash-to-restore-deleted-content-58353855836307.md"
            ).read_text(encoding="utf-8")
            self.assertIn('<a id="WhatYoullNeed"></a>', sample)
            self.assertIn("## What You'll Need", sample)
            self.assertIn(
                "[What You'll Need and How Trash Works](#WhatYoullNeed)", sample
            )
            self.assertNotIn("Related Articles", sample)


if __name__ == "__main__":
    unittest.main()
