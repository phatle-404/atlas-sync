"""Tests for manifest-driven target synchronization."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from src.services import target_sync
from src.services.indexing import build_index_content
from src.services.manifest import (
    MANIFEST_SCHEMA_VERSION,
    Manifest,
    ManifestArticle,
    load_manifest,
    write_manifest,
)


def _markdown(article_id: str, *, body: str = "Short body.") -> str:
    return (
        "---\n"
        f"id: {article_id}\n"
        'title: "Title"\n'
        "---\n\n"
        "# Title\n\n"
        f"Article URL: https://example.com/hc/articles/{article_id}-Title\n\n"
        f"{body}\n"
    )


def _content_hash(markdown: str) -> str:
    return hashlib.sha256(build_index_content(markdown).encode("utf-8")).hexdigest()


def _vector_store_file(
    *,
    article_id: str = "1",
    file_name: str = "one.md",
    content_hash: str = "old-hash",
    file_id: str = "file-old",
    vsf_id: str = "vsf-old",
    status: str = "completed",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=vsf_id,
        status=status,
        attributes={
            "file_name": file_name,
            "file_id": file_id,
            "content_hash": content_hash,
            "article_id": article_id,
            "source_url": f"https://example.com/hc/articles/{article_id}-Title",
        },
        last_error=None,
    )


def _manifest_entry(
    *,
    article_id: str = "1",
    file_name: str = "one.md",
    content_hash: str = "old-hash",
    file_id: str = "file-old",
    vsf_id: str = "vsf-old",
) -> ManifestArticle:
    return ManifestArticle(
        article_id=article_id,
        file_name=file_name,
        source_url=f"https://example.com/hc/articles/{article_id}-Title",
        content_hash=content_hash,
        file_id=file_id,
        vector_store_file_id=vsf_id,
        status="completed",
        estimated_chunks=1,
        synced_at="2026-12-26T00:00:00+00:00",
    )


class TargetSyncTests(unittest.TestCase):
    def _patches(
        self,
        *,
        initial_files: list[SimpleNamespace],
        final_files: list[SimpleNamespace],
        upload_side_effect: object | None = None,
        attach_side_effect: object | None = None,
        poll_side_effect: object | None = None,
    ) -> dict[str, object]:
        store = SimpleNamespace(id="vs_1", name="atlas-sync-30")
        return {
            "get_vector_store": patch.object(
                target_sync, "get_vector_store", return_value=store
            ),
            "list_vector_store_files": patch.object(
                target_sync,
                "list_vector_store_files",
                side_effect=[initial_files, final_files],
            ),
            "upload_file": patch.object(
                target_sync,
                "upload_file",
                side_effect=(
                    upload_side_effect
                    if upload_side_effect is not None
                    else self._default_upload
                ),
            ),
            "attach_file_to_store": patch.object(
                target_sync,
                "attach_file_to_store",
                side_effect=(
                    attach_side_effect
                    if attach_side_effect is not None
                    else self._default_attach
                ),
            ),
            "poll_vector_store_file": patch.object(
                target_sync,
                "poll_vector_store_file",
                side_effect=(
                    poll_side_effect
                    if poll_side_effect is not None
                    else self._default_poll
                ),
            ),
            "delete_vector_store_file": patch.object(
                target_sync, "delete_vector_store_file"
            ),
            "delete_file": patch.object(target_sync, "delete_file"),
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

    def test_initial_run_adds_all_targets_and_writes_manifest_log_and_report(
        self,
    ) -> None:
        markdown_one = _markdown("1")
        markdown_two = _markdown("2")
        hash_one = _content_hash(markdown_one)
        hash_two = _content_hash(markdown_two)
        final_files = [
            _vector_store_file(
                article_id="1",
                file_name="one.md",
                content_hash=hash_one,
                file_id="file-one.md",
                vsf_id="vsf-file-one.md",
            ),
            _vector_store_file(
                article_id="2",
                file_name="two.md",
                content_hash=hash_two,
                file_id="file-two.md",
                vsf_id="vsf-file-two.md",
            ),
        ]
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            markdown_dir = root / "markdown"
            markdown_dir.mkdir()
            (markdown_dir / "one.md").write_text(markdown_one, encoding="utf-8")
            (markdown_dir / "two.md").write_text(markdown_two, encoding="utf-8")
            manifest_file = root / "manifest.json"
            runs_dir = root / "runs"
            stdout_events: list[str] = []
            patches = self._patches(initial_files=[], final_files=final_files)
            with (
                patches["get_vector_store"],
                patches["list_vector_store_files"] as list_files,
                patches["upload_file"] as upload,
                patches["attach_file_to_store"],
                patches["poll_vector_store_file"],
                patches["delete_vector_store_file"] as delete_vsf,
                patches["delete_file"] as delete_file,
            ):
                summary = target_sync.sync_target_articles(
                    "vs_1",
                    ["1", "2"],
                    markdown_dir,
                    manifest_file=manifest_file,
                    runs_dir=runs_dir,
                    indexing_timeout=1,
                    indexing_poll_interval=0,
                    progress=stdout_events.append,
                )

            self.assertEqual(upload.call_count, 2)
            delete_vsf.assert_not_called()
            delete_file.assert_not_called()
            self.assertEqual(list_files.call_count, 2)
            self.assertEqual(summary.target_files, 2)
            self.assertEqual(summary.added, 2)
            self.assertEqual(summary.updated, 0)
            self.assertEqual(summary.skipped, 0)
            self.assertEqual(summary.failed, 0)
            self.assertEqual(summary.completed_documents, 2)
            self.assertTrue(summary.verified)
            self.assertEqual(
                [record.action for record in summary.records],
                ["added", "added"],
            )
            self.assertEqual(summary.manifest_path, manifest_file)
            self.assertIsNotNone(summary.report_path)
            self.assertTrue(summary.log_path and summary.log_path.exists())
            assert summary.report_path is not None
            assert summary.log_path is not None
            run_dir = runs_dir / summary.log_path.parent.name
            self.assertEqual(summary.report_path, run_dir / "report.json")
            self.assertEqual(summary.log_path, run_dir / "sync.jsonl")

            manifest = load_manifest(manifest_file)
            self.assertIsNotNone(manifest)
            assert manifest is not None
            self.assertEqual(manifest.vector_store_id, "vs_1")
            self.assertEqual(manifest.target_count, 2)
            self.assertEqual(
                {entry.article_id: entry.file_id for entry in manifest.articles},
                {"1": "file-one.md", "2": "file-two.md"},
            )

            report = json.loads(summary.report_path.read_text(encoding="utf-8"))
            self.assertEqual(report["added_files"], 2)
            self.assertEqual(report["failed"], 0)
            self.assertTrue(report["store_verified"])

            log_lines = [
                json.loads(line)
                for line in summary.log_path.read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual(
                [line["action"] for line in log_lines],
                ["added", "added", "summary"],
            )
            stdout_json_events = [
                json.loads(line) for line in stdout_events if line.startswith("{")
            ]
            self.assertEqual(
                [line["action"] for line in stdout_json_events],
                ["added", "added", "summary"],
            )

    def test_unchanged_run_skips_everything(self) -> None:
        markdown_one = _markdown("1")
        hash_one = _content_hash(markdown_one)
        existing = _vector_store_file(
            article_id="1",
            file_name="one.md",
            content_hash=hash_one,
            file_id="file-one.md",
            vsf_id="vsf-file-one.md",
        )
        manifest = Manifest(
            schema_version=MANIFEST_SCHEMA_VERSION,
            vector_store_id="vs_1",
            target_count=1,
            articles=(
                _manifest_entry(
                    content_hash=hash_one,
                    file_id="file-one.md",
                    vsf_id="vsf-file-one.md",
                ),
            ),
        )
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            markdown_dir = root / "markdown"
            markdown_dir.mkdir()
            (markdown_dir / "one.md").write_text(markdown_one, encoding="utf-8")
            manifest_file = root / "manifest.json"
            write_manifest(manifest_file, manifest)
            patches = self._patches(
                initial_files=[existing],
                final_files=[existing],
            )
            with (
                patches["get_vector_store"],
                patches["list_vector_store_files"],
                patches["upload_file"] as upload,
                patches["attach_file_to_store"],
                patches["poll_vector_store_file"],
                patches["delete_vector_store_file"],
                patches["delete_file"],
            ):
                summary = target_sync.sync_target_articles(
                    "vs_1",
                    ["1"],
                    markdown_dir,
                    manifest_file=manifest_file,
                    runs_dir=None,
                )

            upload.assert_not_called()
            self.assertEqual(summary.added, 0)
            self.assertEqual(summary.updated, 0)
            self.assertEqual(summary.skipped, 1)
            self.assertEqual(summary.failed, 0)
            self.assertTrue(summary.verified)
            loaded = load_manifest(manifest_file)
            assert loaded is not None
            self.assertEqual(
                loaded.articles[0].synced_at,
                manifest.articles[0].synced_at,
            )

    def test_changed_article_uploads_new_version_before_deleting_old(self) -> None:
        markdown = _markdown("1", body="New body.")
        new_hash = _content_hash(markdown)
        old_file = _vector_store_file(
            article_id="1",
            file_name="one.md",
            content_hash="old-hash",
            file_id="file-old",
            vsf_id="vsf-old",
        )
        new_file = _vector_store_file(
            article_id="1",
            file_name="one.md",
            content_hash=new_hash,
            file_id="file-new",
            vsf_id="vsf-new",
        )
        manifest = Manifest(
            schema_version=MANIFEST_SCHEMA_VERSION,
            vector_store_id="vs_1",
            target_count=1,
            articles=(_manifest_entry(),),
        )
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
            root = Path(tmp_dir)
            markdown_dir = root / "markdown"
            markdown_dir.mkdir()
            (markdown_dir / "one.md").write_text(markdown, encoding="utf-8")
            manifest_file = root / "manifest.json"
            write_manifest(manifest_file, manifest)
            patches = self._patches(
                initial_files=[old_file],
                final_files=[new_file],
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
            ):
                delete_vsf.side_effect = lambda *_args: events.append("delete-vsf")
                delete_file.side_effect = lambda *_args: events.append("delete-file")
                summary = target_sync.sync_target_articles(
                    "vs_1",
                    ["1"],
                    markdown_dir,
                    manifest_file=manifest_file,
                    runs_dir=None,
                    indexing_timeout=1,
                    indexing_poll_interval=0,
                )

            self.assertEqual(
                events,
                ["upload", "attach", "poll", "delete-vsf", "delete-file"],
            )
            delete_vsf.assert_called_once_with("vs_1", "vsf-old")
            delete_file.assert_called_once_with("file-old")
            self.assertEqual(summary.added, 0)
            self.assertEqual(summary.updated, 1)
            self.assertEqual(summary.failed, 0)
            self.assertEqual(summary.records[0].action, "updated")
            self.assertEqual(summary.records[0].previous_hash, "old-hash")
            loaded = load_manifest(manifest_file)
            assert loaded is not None
            self.assertEqual(loaded.articles[0].file_id, "file-new")
            self.assertEqual(loaded.articles[0].content_hash, new_hash)

    def test_failed_update_preserves_old_manifest_entry_and_remote_file(self) -> None:
        markdown = _markdown("1", body="New body.")
        old_file = _vector_store_file(
            article_id="1",
            file_name="one.md",
            content_hash="old-hash",
        )
        manifest = Manifest(
            schema_version=MANIFEST_SCHEMA_VERSION,
            vector_store_id="vs_1",
            target_count=1,
            articles=(_manifest_entry(),),
        )
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            markdown_dir = root / "markdown"
            markdown_dir.mkdir()
            (markdown_dir / "one.md").write_text(markdown, encoding="utf-8")
            manifest_file = root / "manifest.json"
            write_manifest(manifest_file, manifest)
            patches = self._patches(
                initial_files=[old_file],
                final_files=[old_file],
                upload_side_effect=RuntimeError("network down"),
            )
            with (
                patches["get_vector_store"],
                patches["list_vector_store_files"],
                patches["upload_file"],
                patches["attach_file_to_store"],
                patches["poll_vector_store_file"],
                patches["delete_vector_store_file"] as delete_vsf,
                patches["delete_file"],
            ):
                summary = target_sync.sync_target_articles(
                    "vs_1",
                    ["1"],
                    markdown_dir,
                    manifest_file=manifest_file,
                    runs_dir=None,
                )

            delete_vsf.assert_not_called()
            self.assertEqual(summary.updated, 0)
            self.assertEqual(summary.failed, 1)
            self.assertEqual(summary.records[0].action, "failed")
            self.assertEqual(summary.failures[0].stage, "upload")
            self.assertIn("network down", summary.failures[0].error)
            loaded = load_manifest(manifest_file)
            assert loaded is not None
            self.assertEqual(loaded.articles[0].file_id, "file-old")
            self.assertEqual(loaded.articles[0].content_hash, "old-hash")

    def test_rejects_store_with_files_outside_target_list(self) -> None:
        markdown = _markdown("1")
        outside = _vector_store_file(article_id="999", file_name="other.md")
        with tempfile.TemporaryDirectory() as tmp_dir:
            markdown_dir = Path(tmp_dir)
            (markdown_dir / "one.md").write_text(markdown, encoding="utf-8")
            patches = self._patches(
                initial_files=[outside],
                final_files=[],
            )
            with (
                patches["get_vector_store"],
                patches["list_vector_store_files"],
                patches["upload_file"] as upload,
                patches["attach_file_to_store"],
                patches["poll_vector_store_file"],
                patches["delete_vector_store_file"],
                patches["delete_file"],
                self.assertRaises(ValueError) as context,
            ):
                target_sync.sync_target_articles(
                    "vs_1",
                    ["1"],
                    markdown_dir,
                    manifest_file=None,
                    runs_dir=None,
                )

            upload.assert_not_called()
            self.assertIn("outside the target list", str(context.exception))

    def test_verification_fails_when_final_store_has_an_extra_file(self) -> None:
        markdown = _markdown("1")
        new_hash = _content_hash(markdown)
        new_file = _vector_store_file(
            article_id="1",
            file_name="one.md",
            content_hash=new_hash,
            file_id="file-one.md",
            vsf_id="vsf-file-one.md",
        )
        extra_file = _vector_store_file(
            article_id="999",
            file_name="extra.md",
            file_id="file-extra",
            vsf_id="vsf-extra",
        )
        with tempfile.TemporaryDirectory() as tmp_dir:
            markdown_dir = Path(tmp_dir)
            (markdown_dir / "one.md").write_text(markdown, encoding="utf-8")
            patches = self._patches(
                initial_files=[],
                final_files=[new_file, extra_file],
            )
            with (
                patches["get_vector_store"],
                patches["list_vector_store_files"],
                patches["upload_file"],
                patches["attach_file_to_store"],
                patches["poll_vector_store_file"],
                patches["delete_vector_store_file"],
                patches["delete_file"],
            ):
                summary = target_sync.sync_target_articles(
                    "vs_1",
                    ["1"],
                    markdown_dir,
                    manifest_file=None,
                    runs_dir=None,
                    indexing_timeout=1,
                    indexing_poll_interval=0,
                )

            self.assertFalse(summary.verified)
            self.assertEqual(summary.added, 1)
            self.assertEqual(summary.failures[-1].stage, "verification")
            self.assertIn("expected 1 files, found 2", summary.failures[-1].error)

    def test_manifest_for_another_store_is_rejected(self) -> None:
        markdown = _markdown("1")
        manifest = Manifest(
            schema_version=MANIFEST_SCHEMA_VERSION,
            vector_store_id="vs_old",
            target_count=1,
            articles=(),
        )
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            markdown_dir = root / "markdown"
            markdown_dir.mkdir()
            (markdown_dir / "one.md").write_text(markdown, encoding="utf-8")
            manifest_file = root / "manifest.json"
            write_manifest(manifest_file, manifest)
            patches = self._patches(initial_files=[], final_files=[])
            with (
                patches["get_vector_store"],
                patches["list_vector_store_files"],
                patches["upload_file"] as upload,
                patches["attach_file_to_store"],
                patches["poll_vector_store_file"],
                patches["delete_vector_store_file"],
                patches["delete_file"],
                self.assertRaises(ValueError) as context,
            ):
                target_sync.sync_target_articles(
                    "vs_1",
                    ["1"],
                    markdown_dir,
                    manifest_file=manifest_file,
                    runs_dir=None,
                )

            upload.assert_not_called()
            self.assertIn("belongs to Vector Store vs_old", str(context.exception))


if __name__ == "__main__":
    unittest.main()
