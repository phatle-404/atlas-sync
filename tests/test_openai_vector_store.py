"""Tests for the OpenAI Vector Store integration."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from openai import APIStatusError, NotFoundError

import src.settings as settings
from src.integrations import openai_vector_store as store_client


def _api_error(error_cls: type[Exception], status_code: int) -> Exception:
    response = MagicMock(status_code=status_code, headers={})
    return error_cls("error", response=response, body=None)


class OpenAIClientTests(unittest.TestCase):
    def setUp(self) -> None:
        store_client.get_client.cache_clear()

    def tearDown(self) -> None:
        store_client.get_client.cache_clear()

    def test_get_client_uses_configured_settings(self) -> None:
        with patch.object(store_client, "OpenAI") as openai_cls:
            client = store_client.get_client()

        self.assertIs(client, openai_cls.return_value)
        kwargs = openai_cls.call_args.kwargs
        self.assertEqual(kwargs["api_key"], settings.OPENAI_API_KEY)
        self.assertEqual(kwargs["base_url"], settings.OPENAI_BASE_URL)

    def test_get_client_omits_empty_base_url(self) -> None:
        with (
            patch.object(store_client, "OPENAI_BASE_URL", ""),
            patch.object(store_client, "OpenAI") as openai_cls,
        ):
            store_client.get_client()

        self.assertNotIn("base_url", openai_cls.call_args.kwargs)

    def test_static_chunking_strategy_uses_500_50(self) -> None:
        self.assertEqual(
            store_client.static_chunking_strategy(),
            {
                "type": "static",
                "static": {
                    "max_chunk_size_tokens": 500,
                    "chunk_overlap_tokens": 50,
                },
            },
        )

    def test_create_vector_store_sends_name(self) -> None:
        client = MagicMock()
        created = SimpleNamespace(id="vs_new", name="atlas-sync")
        client.vector_stores.create.return_value = created

        with patch.object(store_client, "get_client", return_value=client):
            result = store_client.create_vector_store("atlas-sync")

        self.assertIs(result, created)
        client.vector_stores.create.assert_called_once_with(name="atlas-sync")

    def test_get_vector_store_returns_store(self) -> None:
        client = MagicMock()
        store = SimpleNamespace(id="vs_1")
        client.vector_stores.retrieve.return_value = store

        with patch.object(store_client, "get_client", return_value=client):
            result = store_client.get_vector_store("vs_1")

        self.assertIs(result, store)
        client.vector_stores.retrieve.assert_called_once_with("vs_1")

    def test_get_vector_store_returns_none_when_missing(self) -> None:
        client = MagicMock()
        client.vector_stores.retrieve.side_effect = _api_error(NotFoundError, 404)

        with patch.object(store_client, "get_client", return_value=client):
            result = store_client.get_vector_store("vs_missing")

        self.assertIsNone(result)

    def test_get_vector_store_reraises_other_errors(self) -> None:
        client = MagicMock()
        client.vector_stores.retrieve.side_effect = _api_error(APIStatusError, 500)

        with (
            patch.object(store_client, "get_client", return_value=client),
            self.assertRaises(APIStatusError),
        ):
            store_client.get_vector_store("vs_1")

    def test_upload_file_sends_markdown_bytes(self) -> None:
        client = MagicMock()
        uploaded = SimpleNamespace(id="file-1")
        client.files.create.return_value = uploaded

        with patch.object(store_client, "get_client", return_value=client):
            result = store_client.upload_file("a.md", "# Title\n\nBody")

        self.assertIs(result, uploaded)
        kwargs = client.files.create.call_args.kwargs
        self.assertEqual(kwargs["purpose"], "assistants")
        self.assertEqual(
            kwargs["file"],
            ("a.md", b"# Title\n\nBody", "text/markdown"),
        )

    def test_attach_file_to_store_sends_attributes_and_chunking(self) -> None:
        client = MagicMock()
        attached = SimpleNamespace(id="vsf-1")
        client.vector_stores.files.create.return_value = attached
        attributes = {"file_name": "a.md", "content_hash": "abc"}

        with patch.object(store_client, "get_client", return_value=client):
            result = store_client.attach_file_to_store("vs_1", "file-1", attributes)

        self.assertIs(result, attached)
        kwargs = client.vector_stores.files.create.call_args.kwargs
        self.assertEqual(kwargs["vector_store_id"], "vs_1")
        self.assertEqual(kwargs["file_id"], "file-1")
        self.assertEqual(kwargs["attributes"], attributes)
        self.assertEqual(
            kwargs["chunking_strategy"],
            {
                "type": "static",
                "static": {
                    "max_chunk_size_tokens": 500,
                    "chunk_overlap_tokens": 50,
                },
            },
        )

    def test_list_vector_store_files_follows_pagination(self) -> None:
        client = MagicMock()
        page_one = MagicMock()
        page_one.data = [SimpleNamespace(id="vsf-1")]
        page_two = MagicMock()
        page_two.data = [SimpleNamespace(id="vsf-2")]
        page_one.iter_pages.return_value = iter([page_one, page_two])
        client.vector_stores.files.list.return_value = page_one

        with patch.object(store_client, "get_client", return_value=client):
            result = store_client.list_vector_store_files("vs_1")

        self.assertEqual([item.id for item in result], ["vsf-1", "vsf-2"])
        client.vector_stores.files.list.assert_called_once_with(
            vector_store_id="vs_1",
            limit=100,
        )

    def test_get_and_delete_vector_store_file(self) -> None:
        client = MagicMock()
        attached = SimpleNamespace(id="vsf-1")
        client.vector_stores.files.retrieve.return_value = attached

        with patch.object(store_client, "get_client", return_value=client):
            result = store_client.get_vector_store_file("vs_1", "vsf-1")
            store_client.delete_vector_store_file("vs_1", "vsf-1")

        self.assertIs(result, attached)
        client.vector_stores.files.retrieve.assert_called_once_with(
            "vsf-1",
            vector_store_id="vs_1",
        )
        client.vector_stores.files.delete.assert_called_once_with(
            "vsf-1",
            vector_store_id="vs_1",
        )

    def test_retrieve_and_delete_file(self) -> None:
        client = MagicMock()
        uploaded = SimpleNamespace(id="file-1", filename="a.md")
        client.files.retrieve.return_value = uploaded

        with patch.object(store_client, "get_client", return_value=client):
            result = store_client.retrieve_file("file-1")
            store_client.delete_file("file-1")

        self.assertIs(result, uploaded)
        client.files.retrieve.assert_called_once_with("file-1")
        client.files.delete.assert_called_once_with("file-1")

    def test_poll_vector_store_file_waits_for_completion(self) -> None:
        in_progress = SimpleNamespace(id="vsf-1", status="in_progress")
        completed = SimpleNamespace(id="vsf-1", status="completed")
        with patch.object(
            store_client,
            "get_vector_store_file",
            side_effect=[in_progress, completed],
        ) as get_file:
            result = store_client.poll_vector_store_file(
                "vs_1",
                "vsf-1",
                timeout=1,
                poll_interval=0,
            )

        self.assertIs(result, completed)
        self.assertEqual(get_file.call_count, 2)

    def test_poll_vector_store_file_times_out(self) -> None:
        in_progress = SimpleNamespace(id="vsf-1", status="in_progress")
        with (
            patch.object(
                store_client,
                "get_vector_store_file",
                return_value=in_progress,
            ),
            self.assertRaises(TimeoutError),
        ):
            store_client.poll_vector_store_file(
                "vs_1",
                "vsf-1",
                timeout=0,
                poll_interval=0,
            )

    def test_find_vector_stores_by_name_returns_exact_matches_across_pages(
        self,
    ) -> None:
        client = MagicMock()
        page_one = MagicMock()
        page_one.data = [
            SimpleNamespace(id="vs_old", name="atlas-sync", created_at=10),
            SimpleNamespace(id="vs_other", name="other", created_at=99),
        ]
        page_two = MagicMock()
        page_two.data = [
            SimpleNamespace(id="vs_new", name="atlas-sync", created_at=20),
            SimpleNamespace(id="vs_similar", name="atlas-sync-old", created_at=100),
        ]
        page_one.iter_pages.return_value = iter([page_one, page_two])
        client.vector_stores.list.return_value = page_one

        with patch.object(store_client, "get_client", return_value=client):
            result = store_client.find_vector_stores_by_name("atlas-sync")

        self.assertEqual([store.id for store in result], ["vs_old", "vs_new"])
        client.vector_stores.list.assert_called_once_with(limit=100)

    def test_find_vector_stores_by_name_returns_empty_when_absent(self) -> None:
        client = MagicMock()
        page = MagicMock()
        page.data = [SimpleNamespace(id="vs_1", name="other", created_at=10)]
        page.iter_pages.return_value = iter([page])
        client.vector_stores.list.return_value = page

        with patch.object(store_client, "get_client", return_value=client):
            result = store_client.find_vector_stores_by_name("atlas-sync")

        self.assertEqual(result, [])

    def test_get_or_create_retrieves_the_unique_named_store(self) -> None:
        listed_store = SimpleNamespace(id="vs_listed", name="atlas-sync-30")
        retrieved_store = SimpleNamespace(id="vs_retrieved", name="atlas-sync-30")
        with (
            patch.object(
                store_client,
                "find_vector_stores_by_name",
                return_value=[listed_store],
            ),
            patch.object(
                store_client,
                "get_vector_store",
                return_value=retrieved_store,
            ) as retrieve,
            patch.object(store_client, "create_vector_store") as create,
        ):
            result = store_client.get_or_create_vector_store("atlas-sync-30")

        self.assertIs(result, retrieved_store)
        retrieve.assert_called_once_with("vs_listed")
        create.assert_not_called()

    def test_get_or_create_creates_store_when_no_match_exists(self) -> None:
        created_store = SimpleNamespace(id="vs_new", name="atlas-sync-30")
        with (
            patch.object(
                store_client,
                "find_vector_stores_by_name",
                return_value=[],
            ),
            patch.object(
                store_client,
                "create_vector_store",
                return_value=created_store,
            ) as create,
            patch.object(store_client, "get_vector_store") as retrieve,
        ):
            result = store_client.get_or_create_vector_store("atlas-sync-30")

        self.assertIs(result, created_store)
        create.assert_called_once_with("atlas-sync-30")
        retrieve.assert_not_called()

    def test_get_or_create_rejects_duplicate_named_stores(self) -> None:
        matches = [
            SimpleNamespace(id="vs_a", name="atlas-sync-30"),
            SimpleNamespace(id="vs_b", name="atlas-sync-30"),
        ]
        with (
            patch.object(
                store_client,
                "find_vector_stores_by_name",
                return_value=matches,
            ),
            patch.object(store_client, "get_vector_store") as retrieve,
            patch.object(store_client, "create_vector_store") as create,
            self.assertRaisesRegex(ValueError, "Multiple OpenAI Vector Stores"),
        ):
            store_client.get_or_create_vector_store("atlas-sync-30")

        retrieve.assert_not_called()
        create.assert_not_called()

    def test_get_or_create_errors_if_listed_store_cannot_be_retrieved(self) -> None:
        listed_store = SimpleNamespace(id="vs_gone", name="atlas-sync-30")
        with (
            patch.object(
                store_client,
                "find_vector_stores_by_name",
                return_value=[listed_store],
            ),
            patch.object(store_client, "get_vector_store", return_value=None),
            patch.object(store_client, "create_vector_store") as create,
            self.assertRaisesRegex(ValueError, "disappeared"),
        ):
            store_client.get_or_create_vector_store("atlas-sync-30")

        create.assert_not_called()

    def test_get_or_create_errors_if_listed_store_was_renamed(self) -> None:
        listed_store = SimpleNamespace(id="vs_renamed", name="atlas-sync-30")
        retrieved_store = SimpleNamespace(id="vs_renamed", name="other-name")
        with (
            patch.object(
                store_client,
                "find_vector_stores_by_name",
                return_value=[listed_store],
            ),
            patch.object(
                store_client,
                "get_vector_store",
                return_value=retrieved_store,
            ),
            patch.object(store_client, "create_vector_store") as create,
            self.assertRaisesRegex(ValueError, "renamed before retrieval"),
        ):
            store_client.get_or_create_vector_store("atlas-sync-30")

        create.assert_not_called()

    def test_resolve_vector_store_retrieves_configured_id(self) -> None:
        store = SimpleNamespace(id="vs_pinned")
        with (
            patch.object(store_client, "get_vector_store", return_value=store) as get,
            patch.object(store_client, "get_or_create_vector_store") as get_or_create,
        ):
            result = store_client.resolve_vector_store("vs_pinned", "atlas-sync-30")

        self.assertIs(result, store)
        get.assert_called_once_with("vs_pinned")
        get_or_create.assert_not_called()

    def test_resolve_vector_store_uses_named_lookup_without_configured_id(self) -> None:
        store = SimpleNamespace(id="vs_named")
        with (
            patch.object(
                store_client,
                "get_or_create_vector_store",
                return_value=store,
            ) as get_or_create,
            patch.object(store_client, "get_vector_store") as get,
        ):
            result = store_client.resolve_vector_store("  ", "atlas-sync-30")

        self.assertIs(result, store)
        get_or_create.assert_called_once_with("atlas-sync-30")
        get.assert_not_called()


if __name__ == "__main__":
    unittest.main()
