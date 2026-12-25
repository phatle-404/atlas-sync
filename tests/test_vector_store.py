"""Tests for OpenAI Vector Store synchronization and index content."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from src.services import vector_store

URL = (
    "https://support.optisigns.com/hc/en-us/articles/"
    "36501302096915-How-to-access-the-Troubleshooting-page-of-the-OptiSigns-Player"
)


def _markdown(
    *,
    article_id: str = "36501302096915",
    url: str = URL,
    body: str = "Short body.",
) -> str:
    return (
        "---\n"
        f"id: {article_id}\n"
        'title: "Title"\n'
        "---\n\n"
        "# Title\n\n"
        f"Article URL: {url}\n\n"
        f"{body}\n"
    )


def _index_hash(markdown_text: str) -> str:
    indexed = vector_store.build_index_content(markdown_text)
    return hashlib.sha256(indexed.encode("utf-8")).hexdigest()


def _vector_store_file(
    *,
    vsf_id: str = "vsf-old",
    file_id: str = "file-old",
    file_name: str = "a.md",
    content_hash: str = "old-hash",
    status: str = "completed",
    last_error: object | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=vsf_id,
        status=status,
        attributes={
            "file_name": file_name,
            "file_id": file_id,
            "content_hash": content_hash,
            "article_id": "36501302096915",
            "source_url": URL,
        },
        last_error=last_error,
    )


def _token_chunks(text: str) -> list[str]:
    encoding = vector_store._get_encoding()
    tokens = encoding.encode(text)
    max_tokens = vector_store.UPLOAD_MAX_TOKENS_PER_CHUNK
    overlap = vector_store.UPLOAD_MAX_OVERLAP_TOKENS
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
        self.assertEqual(vector_store.estimate_chunk_count("hello world"), 1)

    def test_empty_text_has_zero_chunks(self) -> None:
        self.assertEqual(vector_store.estimate_chunk_count("   \n"), 0)

    def test_long_text_uses_overlap_step(self) -> None:
        text = " ".join(["word"] * 2000)
        self.assertGreater(vector_store.estimate_chunk_count(text), 1)

    def test_invalid_overlap_raises(self) -> None:
        with self.assertRaises(ValueError):
            vector_store.estimate_chunk_count(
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
        markdown = f'---\nid: 1\ntitle: "Title"\n---\n\n{body}\n'

        indexed = vector_store.build_index_content(markdown)

        self.assertNotIn("36501689295763", indexed)
        self.assertIn("[Image: Screenshot]", indexed)
        chunks = _token_chunks(indexed)
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertIn(f"Article URL: {URL}", chunk)

    def test_short_article_keeps_single_article_url(self) -> None:
        indexed = vector_store.build_index_content(_markdown())
        self.assertEqual(indexed.count("Article URL:"), 1)

    def test_does_not_inject_inside_code_fence(self) -> None:
        paragraph = " ".join(["word"] * 300)
        markdown = (
            "---\nid: 1\n---\n\n# Title\n\n"
            f"Article URL: {URL}\n\n"
            "```\n" + paragraph + "\n```\n"
        )
        indexed = vector_store.build_index_content(markdown)
        fence_start = indexed.index("```")
        fence_end = indexed.index("```", fence_start + 3)
        self.assertEqual(
            indexed[fence_start:fence_end].count("Article URL:"),
            0,
        )


class SyncMarkdownFilesTests(unittest.TestCase):
    def _store_patches(
        self,
        *,
        existing: list[SimpleNamespace] | None = None,
        upload_side_effect: object | None = None,
        attach_side_effect: object | None = None,
        poll_side_effect: object | None = None,
    ) -> dict[str, object]:
        store = SimpleNamespace(id="vs_1", name="atlas-sync")
        return {
            "get_vector_store": patch.object(
                vector_store, "get_vector_store", return_value=store
            ),
            "list_vector_store_files": patch.object(
                vector_store,
                "list_vector_store_files",
                return_value=existing or [],
            ),
            "upload_file": patch.object(
                vector_store,
                "upload_file",
                side_effect=upload_side_effect
                if upload_side_effect is not None
                else self._default_upload,
            ),
            "attach_file_to_store": patch.object(
                vector_store,
                "attach_file_to_store",
                side_effect=attach_side_effect
                if attach_side_effect is not None
                else self._default_attach,
            ),
            "poll_vector_store_file": patch.object(
                vector_store,
                "poll_vector_store_file",
                side_effect=poll_side_effect
                if poll_side_effect is not None
                else self._default_poll,
            ),
            "delete_vector_store_file": patch.object(
                vector_store, "delete_vector_store_file"
            ),
            "delete_file": patch.object(vector_store, "delete_file"),
            "retrieve_file": patch.object(vector_store, "retrieve_file"),
        }

    @staticmethod
    def _default_upload(file_name: str, _content: str) -> SimpleNamespace:
        return SimpleNamespace(id=f"file-{file_name}", filename=file_name)

    @staticmethod
    def _default_attach(
        _vector_store_id: str,
        file_id: str,
        attributes: dict[str, str],
    ) -> SimpleNamespace:
        return SimpleNamespace(
            id=f"vsf-{file_id}",
            status="in_progress",
            attributes=attributes,
            last_error=None,
        )

    @staticmethod
    def _default_poll(
        _vector_store_id: str,
        vector_store_file_id: str,
        *,
        timeout: float,  # noqa: ARG004
        poll_interval: float,  # noqa: ARG004
    ) -> SimpleNamespace:
        return SimpleNamespace(
            id=vector_store_file_id,
            status="completed",
            attributes={},
            last_error=None,
        )

    def test_uploads_new_files_and_writes_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            markdown_dir = root / "markdown"
            markdown_dir.mkdir()
            long_body = " ".join(["word"] * 800)
            markdown_a = _markdown(
                body=(
                    "Short body.\n\n"
                    "![Screenshot](https://support.optisigns.com/hc/"
                    "article_attachments/99999)"
                )
            )
            markdown_b = _markdown(
                article_id="2",
                url="https://support.optisigns.com/hc/en-us/articles/2-Test",
                body=long_body,
            )
            (markdown_dir / "a.md").write_text(markdown_a, encoding="utf-8")
            (markdown_dir / "b.md").write_text(markdown_b, encoding="utf-8")
            report_file = root / "upload_report.json"
            uploaded: dict[str, str] = {}
            attached_attributes: dict[str, dict[str, str]] = {}

            def fake_upload(file_name: str, content: str) -> SimpleNamespace:
                uploaded[file_name] = content
                return self._default_upload(file_name, content)

            def fake_attach(
                _vector_store_id: str,
                file_id: str,
                attributes: dict[str, str],
            ) -> SimpleNamespace:
                attached_attributes[file_id] = attributes
                return self._default_attach(_vector_store_id, file_id, attributes)

            patches = self._store_patches(
                upload_side_effect=fake_upload,
                attach_side_effect=fake_attach,
            )
            with (
                patches["get_vector_store"],
                patches["list_vector_store_files"],
                patches["upload_file"] as upload,
                patches["attach_file_to_store"],
                patches["poll_vector_store_file"],
                patches["delete_vector_store_file"],
                patches["delete_file"],
                patches["retrieve_file"],
            ):
                summary = vector_store.sync_markdown_files(
                    "vs_1",
                    markdown_dir,
                    report_file=report_file,
                    indexing_timeout=1,
                    indexing_poll_interval=0,
                )

            self.assertEqual(upload.call_count, 2)
            self.assertEqual(summary.vector_store_id, "vs_1")
            self.assertEqual(summary.total_files, 2)
            self.assertEqual(summary.uploaded, 2)
            self.assertEqual(summary.reindexed, 0)
            self.assertEqual(summary.skipped_unchanged, 0)
            self.assertEqual(summary.skipped_updated, 0)
            self.assertEqual(summary.failed, 0)
            self.assertEqual(summary.completed_documents, 2)
            self.assertEqual(summary.failed_documents, 0)
            self.assertGreater(summary.estimated_chunks, 2)
            self.assertEqual(len(summary.documents), 2)
            self.assertEqual(summary.failures, ())
            self.assertEqual(summary.report_path, report_file)

            self.assertNotIn("article_attachments", uploaded["a.md"])
            self.assertNotIn("99999", uploaded["a.md"])
            self.assertIn("[Image: Screenshot]", uploaded["a.md"])
            self.assertIn(
                "article_attachments/99999",
                (markdown_dir / "a.md").read_text(encoding="utf-8"),
            )
            attributes = attached_attributes["file-a.md"]
            self.assertEqual(attributes["file_name"], "a.md")
            self.assertEqual(attributes["article_id"], "36501302096915")
            self.assertEqual(attributes["source_url"], URL)
            self.assertEqual(
                attributes["content_hash"],
                hashlib.sha256(uploaded["a.md"].encode("utf-8")).hexdigest(),
            )
            self.assertEqual(attributes["file_id"], "file-a.md")

            report = json.loads(report_file.read_text(encoding="utf-8"))
            self.assertEqual(report["vector_store_id"], "vs_1")
            self.assertEqual(report["total_markdown_files"], 2)
            self.assertEqual(report["uploaded_files"], 2)
            self.assertEqual(report["skipped_unchanged_files"], 0)
            self.assertEqual(report["skipped_updated_files"], 0)
            self.assertEqual(report["failed"], 0)
            self.assertEqual(report["estimated_chunks"], summary.estimated_chunks)
            self.assertIn("chunk_count_note", report)
            self.assertEqual(report["failures"], [])
            documents = {doc["file_name"]: doc for doc in report["documents"]}
            self.assertEqual(documents["a.md"]["file_id"], "file-a.md")
            self.assertEqual(documents["a.md"]["vector_store_file_id"], "vsf-file-a.md")
            self.assertEqual(documents["a.md"]["status"], "completed")
            self.assertEqual(documents["a.md"]["action"], "uploaded")
            self.assertEqual(documents["a.md"]["article_id"], "36501302096915")
            self.assertEqual(documents["a.md"]["source_url"], URL)

    def test_skips_unchanged_files_by_content_hash(self) -> None:
        markdown = _markdown()
        existing = _vector_store_file(content_hash=_index_hash(markdown))
        with tempfile.TemporaryDirectory() as tmp_dir:
            markdown_dir = Path(tmp_dir)
            (markdown_dir / "a.md").write_text(markdown, encoding="utf-8")
            patches = self._store_patches(existing=[existing])
            with (
                patches["get_vector_store"],
                patches["list_vector_store_files"],
                patches["upload_file"] as upload,
                patches["attach_file_to_store"] as attach,
                patches["poll_vector_store_file"] as poll,
                patches["delete_vector_store_file"],
                patches["delete_file"],
                patches["retrieve_file"],
            ):
                summary = vector_store.sync_markdown_files(
                    "vs_1",
                    markdown_dir,
                    report_file=None,
                )

            upload.assert_not_called()
            attach.assert_not_called()
            poll.assert_not_called()
            self.assertEqual(summary.uploaded, 0)
            self.assertEqual(summary.skipped_unchanged, 1)
            self.assertEqual(summary.completed_documents, 1)
            self.assertEqual(summary.documents[0].action, "skipped_unchanged")
            self.assertEqual(summary.documents[0].file_id, "file-old")
            self.assertEqual(summary.documents[0].vector_store_file_id, "vsf-old")

    def test_detects_updated_file_without_reindexing_by_default(self) -> None:
        markdown = _markdown()
        existing = _vector_store_file(content_hash="old-hash")
        with tempfile.TemporaryDirectory() as tmp_dir:
            markdown_dir = Path(tmp_dir)
            (markdown_dir / "a.md").write_text(markdown, encoding="utf-8")
            patches = self._store_patches(existing=[existing])
            with (
                patches["get_vector_store"],
                patches["list_vector_store_files"],
                patches["upload_file"] as upload,
                patches["attach_file_to_store"],
                patches["poll_vector_store_file"],
                patches["delete_vector_store_file"],
                patches["delete_file"],
                patches["retrieve_file"],
            ):
                summary = vector_store.sync_markdown_files(
                    "vs_1",
                    markdown_dir,
                    report_file=None,
                )

            upload.assert_not_called()
            self.assertEqual(summary.skipped_updated, 1)
            self.assertEqual(summary.uploaded, 0)
            self.assertEqual(summary.failed, 0)
            self.assertEqual(summary.documents[0].action, "skipped_updated")

    def test_reindex_uploads_new_file_before_deleting_old(self) -> None:
        markdown = _markdown()
        existing = _vector_store_file(content_hash="old-hash")
        events: list[str] = []

        def fake_upload(file_name: str, _content: str) -> SimpleNamespace:
            events.append("upload")
            return SimpleNamespace(id="file-new", filename=file_name)

        def fake_attach(
            _vector_store_id: str,
            _file_id: str,
            attributes: dict[str, str],
        ) -> SimpleNamespace:
            events.append("attach")
            return SimpleNamespace(
                id="vsf-new",
                status="in_progress",
                attributes=attributes,
                last_error=None,
            )

        def fake_poll(*_args: object, **_kwargs: object) -> SimpleNamespace:
            events.append("poll")
            return SimpleNamespace(
                id="vsf-new",
                status="completed",
                attributes={},
                last_error=None,
            )

        with tempfile.TemporaryDirectory() as tmp_dir:
            markdown_dir = Path(tmp_dir)
            (markdown_dir / "a.md").write_text(markdown, encoding="utf-8")
            patches = self._store_patches(
                existing=[existing],
                upload_side_effect=fake_upload,
                attach_side_effect=fake_attach,
                poll_side_effect=fake_poll,
            )
            with (
                patches["get_vector_store"],
                patches["list_vector_store_files"],
                patches["upload_file"],
                patches["attach_file_to_store"],
                patches["poll_vector_store_file"],
                patches["delete_vector_store_file"] as delete_vsf,
                patches["delete_file"] as delete_file,
                patches["retrieve_file"],
            ):
                delete_vsf.side_effect = lambda *_args: events.append("delete-vsf")
                delete_file.side_effect = lambda *_args: events.append("delete-file")
                summary = vector_store.sync_markdown_files(
                    "vs_1",
                    markdown_dir,
                    reindex=True,
                    report_file=None,
                    indexing_timeout=1,
                    indexing_poll_interval=0,
                )

            self.assertEqual(
                events,
                ["upload", "attach", "poll", "delete-vsf", "delete-file"],
            )
            delete_vsf.assert_called_once_with("vs_1", "vsf-old")
            delete_file.assert_called_once_with("file-old")
            self.assertEqual(summary.reindexed, 1)
            self.assertEqual(summary.uploaded, 0)
            self.assertEqual(summary.failed, 0)
            self.assertEqual(summary.documents[0].action, "reindexed")
            self.assertEqual(summary.documents[0].file_id, "file-new")
            self.assertEqual(summary.documents[0].vector_store_file_id, "vsf-new")

    def test_failed_reindex_keeps_old_file(self) -> None:
        markdown = _markdown()
        existing = _vector_store_file(content_hash="old-hash")
        failed = SimpleNamespace(
            id="vsf-new",
            status="failed",
            attributes={},
            last_error=SimpleNamespace(message="parse error"),
        )
        with tempfile.TemporaryDirectory() as tmp_dir:
            markdown_dir = Path(tmp_dir)
            (markdown_dir / "a.md").write_text(markdown, encoding="utf-8")
            patches = self._store_patches(
                existing=[existing],
                upload_side_effect=lambda name, _content: SimpleNamespace(
                    id="file-new", filename=name
                ),
                poll_side_effect=lambda *_args, **_kwargs: failed,
            )
            with (
                patches["get_vector_store"],
                patches["list_vector_store_files"],
                patches["upload_file"],
                patches["attach_file_to_store"],
                patches["poll_vector_store_file"],
                patches["delete_vector_store_file"] as delete_vsf,
                patches["delete_file"] as delete_file,
                patches["retrieve_file"],
            ):
                summary = vector_store.sync_markdown_files(
                    "vs_1",
                    markdown_dir,
                    reindex=True,
                    report_file=None,
                    indexing_timeout=1,
                    indexing_poll_interval=0,
                )

            delete_vsf.assert_not_called()
            delete_file.assert_not_called()
            self.assertEqual(summary.reindexed, 0)
            self.assertEqual(summary.failed, 1)
            self.assertEqual(summary.failures[0].file_id, "file-new")
            self.assertEqual(summary.failures[0].vector_store_file_id, "vsf-new")
            self.assertIn("parse error", summary.failures[0].error)
            self.assertEqual(summary.documents[0].file_id, "file-old")

    def test_failed_existing_file_is_skipped_and_reported(self) -> None:
        markdown = _markdown()
        existing = _vector_store_file(
            status="failed",
            last_error=SimpleNamespace(message="bad file"),
        )
        with tempfile.TemporaryDirectory() as tmp_dir:
            markdown_dir = Path(tmp_dir)
            (markdown_dir / "a.md").write_text(markdown, encoding="utf-8")
            patches = self._store_patches(existing=[existing])
            with (
                patches["get_vector_store"],
                patches["list_vector_store_files"],
                patches["upload_file"] as upload,
                patches["attach_file_to_store"],
                patches["poll_vector_store_file"],
                patches["delete_vector_store_file"],
                patches["delete_file"],
                patches["retrieve_file"],
            ):
                summary = vector_store.sync_markdown_files(
                    "vs_1",
                    markdown_dir,
                    report_file=None,
                )

            upload.assert_not_called()
            self.assertEqual(summary.failed, 1)
            self.assertEqual(summary.failed_documents, 1)
            self.assertEqual(summary.failures[0].file_name, "a.md")
            self.assertIn("bad file", summary.failures[0].error)
            self.assertEqual(summary.documents[0].action, "failed")

    def test_upload_exception_does_not_stop_batch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            markdown_dir = Path(tmp_dir)
            (markdown_dir / "a.md").write_text(_markdown(), encoding="utf-8")
            (markdown_dir / "b.md").write_text(
                _markdown(article_id="2"),
                encoding="utf-8",
            )

            def fake_upload(file_name: str, _content: str) -> SimpleNamespace:
                if file_name == "a.md":
                    raise RuntimeError("network down")
                return SimpleNamespace(id=f"file-{file_name}", filename=file_name)

            patches = self._store_patches(upload_side_effect=fake_upload)
            with (
                patches["get_vector_store"],
                patches["list_vector_store_files"],
                patches["upload_file"],
                patches["attach_file_to_store"],
                patches["poll_vector_store_file"],
                patches["delete_vector_store_file"],
                patches["delete_file"],
                patches["retrieve_file"],
            ):
                summary = vector_store.sync_markdown_files(
                    "vs_1",
                    markdown_dir,
                    report_file=None,
                    indexing_timeout=1,
                    indexing_poll_interval=0,
                )

            self.assertEqual(summary.uploaded, 1)
            self.assertEqual(summary.failed, 1)
            self.assertEqual(summary.completed_documents, 1)
            self.assertEqual(summary.failures[0].file_name, "a.md")
            self.assertIn("network down", summary.failures[0].error)

    def test_poll_timeout_is_recorded_as_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            markdown_dir = Path(tmp_dir)
            (markdown_dir / "a.md").write_text(_markdown(), encoding="utf-8")
            patches = self._store_patches(
                poll_side_effect=TimeoutError("timed out waiting"),
            )
            with (
                patches["get_vector_store"],
                patches["list_vector_store_files"],
                patches["upload_file"],
                patches["attach_file_to_store"],
                patches["poll_vector_store_file"],
                patches["delete_vector_store_file"],
                patches["delete_file"],
                patches["retrieve_file"],
            ):
                summary = vector_store.sync_markdown_files(
                    "vs_1",
                    markdown_dir,
                    report_file=None,
                    indexing_timeout=0,
                    indexing_poll_interval=0,
                )

            self.assertEqual(summary.uploaded, 0)
            self.assertEqual(summary.failed, 1)
            self.assertIn("timed out", summary.failures[0].error)

    def test_missing_vector_store_id_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            markdown_dir = Path(tmp_dir)
            (markdown_dir / "a.md").write_text(_markdown(), encoding="utf-8")
            with (
                patch.object(vector_store, "get_vector_store") as get_store,
                self.assertRaises(ValueError) as context,
            ):
                vector_store.sync_markdown_files("   ", markdown_dir)
            get_store.assert_not_called()
            self.assertIn("create_store", str(context.exception))

    def test_missing_store_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            markdown_dir = Path(tmp_dir)
            (markdown_dir / "a.md").write_text(_markdown(), encoding="utf-8")
            with (
                patch.object(vector_store, "get_vector_store", return_value=None),
                patch.object(vector_store, "upload_file") as upload,
                self.assertRaises(ValueError),
            ):
                vector_store.sync_markdown_files("vs_missing", markdown_dir)
            upload.assert_not_called()

    def test_missing_or_empty_markdown_directory_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            with (
                patch.object(vector_store, "get_vector_store") as get_store,
                self.assertRaises(ValueError),
            ):
                vector_store.sync_markdown_files("vs_1", root)
            get_store.assert_not_called()

            missing = root / "missing"
            with (
                patch.object(vector_store, "get_vector_store") as get_store,
                self.assertRaises(FileNotFoundError),
            ):
                vector_store.sync_markdown_files("vs_1", missing)
            get_store.assert_not_called()


if __name__ == "__main__":
    unittest.main()
