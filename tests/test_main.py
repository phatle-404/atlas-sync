"""Tests for the end-to-end atlas-sync entry point."""

from __future__ import annotations

import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import ANY, patch

import main as main_module
import src.settings as settings
from src import targets as targets_module
from src.converter import convert as convert_module
from src.integrations import openai_vector_store
from src.scraper import fetch as fetch_module
from src.services import target_sync
from src.services.target_sync import SyncFailure, TargetSyncSummary


def _summary(
    *,
    failures: tuple[SyncFailure, ...] = (),
    verified: bool = True,
) -> TargetSyncSummary:
    return TargetSyncSummary(
        vector_store_id="vs_resolved",
        target_files=3,
        added=1,
        updated=0,
        skipped=2,
        failed=len(failures),
        completed_documents=3,
        failed_documents=len(failures),
        estimated_chunks=4,
        verified=verified,
        records=(),
        failures=failures,
        manifest_path=Path("data/manifest.json"),
        report_path=Path("data/runs/run-id/report.json"),
        log_path=Path("data/runs/run-id/sync.jsonl"),
    )


class MainEntryPointTests(unittest.TestCase):
    def _run(self, *args: str) -> tuple[int, str, str]:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            exit_code = main_module.main(list(args))
        return exit_code, stdout.getvalue(), stderr.getvalue()

    def test_successful_run_calls_pipeline_in_order(self) -> None:
        events: list[str] = []
        target_ids = (1, 2, 3)

        def fetch() -> None:
            events.append("fetch")

        def convert(ids: tuple[int, ...]) -> None:
            events.append(f"convert:{ids}")

        def validate_store(configured_id: str, store_name: str) -> object:
            events.append(f"validate:{configured_id}:{store_name}")
            return SimpleNamespace(id="vs_explicit")

        def sync(
            vector_store_id: str,
            ids: tuple[int, ...],
            markdown_dir: object,
            *,
            progress: object,
        ) -> TargetSyncSummary:
            events.append(
                f"sync:{vector_store_id}:{ids}:{markdown_dir is not None}:"
                f"{progress is not None}"
            )
            return _summary()

        with (
            patch.object(
                targets_module,
                "load_target_article_ids",
                return_value=target_ids,
            ) as targets_mock,
            patch.object(
                fetch_module,
                "fetch_and_save_articles",
                side_effect=fetch,
            ) as fetch_mock,
            patch.object(
                convert_module,
                "convert_selected_articles",
                side_effect=convert,
            ) as convert_mock,
            patch.object(
                openai_vector_store,
                "resolve_vector_store",
                side_effect=validate_store,
            ) as store_mock,
            patch.object(
                target_sync,
                "sync_target_articles",
                side_effect=sync,
            ) as sync_mock,
            patch.object(settings, "OPENAI_VECTOR_STORE_ID", "vs_explicit"),
        ):
            exit_code, output, error = self._run()

        self.assertEqual(exit_code, 0)
        self.assertEqual(error, "")
        self.assertEqual(
            events,
            [
                "fetch",
                "convert:(1, 2, 3)",
                "validate:vs_explicit:atlas-sync-30",
                "sync:vs_explicit:(1, 2, 3):True:True",
            ],
        )
        targets_mock.assert_called_once_with()
        fetch_mock.assert_called_once_with()
        convert_mock.assert_called_once_with(target_ids)
        store_mock.assert_called_once_with("vs_explicit", "atlas-sync-30")
        sync_mock.assert_called_once_with(
            "vs_explicit",
            target_ids,
            ANY,
            progress=ANY,
        )
        self.assertIn("OpenAI Vector Store: vs_resolved", output)
        self.assertIn("added: 1", output)
        self.assertIn("skipped: 2", output)
        self.assertIn("store verified: True", output)
        self.assertIn("Manifest saved to", output)
        self.assertIn("Log saved to", output)
        self.assertIn("report.json", output)

    def test_missing_store_id_resolves_named_store_and_runs_sync(self) -> None:
        store = SimpleNamespace(id="vs_created_or_reused")
        with (
            patch.object(
                targets_module,
                "load_target_article_ids",
                return_value=(1, 2, 3),
            ),
            patch.object(fetch_module, "fetch_and_save_articles"),
            patch.object(convert_module, "convert_selected_articles"),
            patch.object(openai_vector_store, "get_vector_store") as store_mock,
            patch.object(
                openai_vector_store,
                "resolve_vector_store",
                return_value=store,
            ) as resolve_mock,
            patch.object(target_sync, "sync_target_articles", return_value=_summary()),
            patch.object(settings, "OPENAI_VECTOR_STORE_ID", ""),
        ):
            exit_code, output, error = self._run()

        self.assertEqual(exit_code, 0)
        self.assertEqual(error, "")
        self.assertIn("vs_created_or_reused", output)
        resolve_mock.assert_called_once_with("", "atlas-sync-30")
        store_mock.assert_not_called()

    def test_upload_failures_return_1_after_printing_summary(self) -> None:
        failure = SyncFailure(
            article_id="1",
            file_name="a.md",
            stage="upload",
            error="network down",
        )
        with (
            patch.object(
                targets_module,
                "load_target_article_ids",
                return_value=(1, 2, 3),
            ),
            patch.object(fetch_module, "fetch_and_save_articles"),
            patch.object(convert_module, "convert_selected_articles"),
            patch.object(
                openai_vector_store,
                "resolve_vector_store",
                return_value=SimpleNamespace(id="vs_resolved"),
            ),
            patch.object(
                target_sync,
                "sync_target_articles",
                return_value=_summary(failures=(failure,), verified=False),
            ),
            patch.object(settings, "OPENAI_VECTOR_STORE_ID", "vs_resolved"),
        ):
            exit_code, output, error = self._run()

        self.assertEqual(exit_code, 1)
        self.assertEqual(error, "")
        self.assertIn("failed: 1", output)
        self.assertIn("store verified: False", output)
        self.assertIn("ERROR [a.md] (upload): network down", output)

    def test_unverified_store_returns_1_without_article_failures(self) -> None:
        with (
            patch.object(
                targets_module,
                "load_target_article_ids",
                return_value=(1, 2, 3),
            ),
            patch.object(fetch_module, "fetch_and_save_articles"),
            patch.object(convert_module, "convert_selected_articles"),
            patch.object(
                openai_vector_store,
                "resolve_vector_store",
                return_value=SimpleNamespace(id="vs_resolved"),
            ),
            patch.object(
                target_sync,
                "sync_target_articles",
                return_value=_summary(verified=False),
            ),
            patch.object(settings, "OPENAI_VECTOR_STORE_ID", "vs_resolved"),
        ):
            exit_code, output, _error = self._run()

        self.assertEqual(exit_code, 1)
        self.assertIn("store verified: False", output)

    def test_fetch_failure_stops_pipeline(self) -> None:
        with (
            patch.object(
                targets_module,
                "load_target_article_ids",
                return_value=(1, 2, 3),
            ),
            patch.object(
                fetch_module,
                "fetch_and_save_articles",
                side_effect=RuntimeError("zendesk down"),
            ),
            patch.object(convert_module, "convert_selected_articles") as convert_mock,
            patch.object(openai_vector_store, "resolve_vector_store") as store_mock,
            patch.object(target_sync, "sync_target_articles") as sync_mock,
        ):
            exit_code, _output, error = self._run()

        self.assertEqual(exit_code, 1)
        self.assertIn("ERROR: zendesk down", error)
        convert_mock.assert_not_called()
        store_mock.assert_not_called()
        sync_mock.assert_not_called()

    def test_invalid_store_failure_stops_before_upload(self) -> None:
        with (
            patch.object(
                targets_module,
                "load_target_article_ids",
                return_value=(1, 2, 3),
            ),
            patch.object(fetch_module, "fetch_and_save_articles"),
            patch.object(convert_module, "convert_selected_articles"),
            patch.object(
                openai_vector_store,
                "resolve_vector_store",
                side_effect=ValueError("OpenAI Vector Store not found: vs_missing"),
            ),
            patch.object(target_sync, "sync_target_articles") as sync_mock,
            patch.object(settings, "OPENAI_VECTOR_STORE_ID", "vs_missing"),
        ):
            exit_code, _output, error = self._run()

        self.assertEqual(exit_code, 1)
        self.assertIn("OpenAI Vector Store not found: vs_missing", error)
        sync_mock.assert_not_called()

    def test_help_exits_zero_without_loading_settings(self) -> None:
        stdout = io.StringIO()
        with redirect_stdout(stdout), self.assertRaises(SystemExit) as context:
            main_module.main(["--help"])

        self.assertEqual(context.exception.code, 0)
        self.assertIn("usage:", stdout.getvalue())


if __name__ == "__main__":
    unittest.main()
