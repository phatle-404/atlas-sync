"""Tests for the OpenAI Vector Store creation CLI."""

from __future__ import annotations

import io
import sys
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

from openai import OpenAIError

from src.cli import create_store


def _run_cli(*args: str) -> tuple[int, str]:
    buffer = io.StringIO()
    with (
        patch.object(sys, "argv", ["create_store", *args]),
        redirect_stdout(buffer),
    ):
        exit_code = create_store.main()
    return exit_code, buffer.getvalue()


class CreateStoreCliTests(unittest.TestCase):
    def test_creates_store_and_saves_id_when_env_is_empty(self) -> None:
        store = SimpleNamespace(id="vs_abc123", name="atlas-sync-30")
        with (
            patch.object(create_store, "OPENAI_VECTOR_STORE_ID", ""),
            patch.object(
                create_store,
                "get_or_create_vector_store",
                return_value=store,
            ) as get_or_create_vector_store,
            patch.object(create_store, "set_env_value") as set_env_value,
        ):
            exit_code, output = _run_cli()

        self.assertEqual(exit_code, 0)
        get_or_create_vector_store.assert_called_once_with("atlas-sync-30")
        set_env_value.assert_called_once_with(
            "OPENAI_VECTOR_STORE_ID",
            "vs_abc123",
        )
        self.assertIn("vs_abc123", output)
        self.assertIn("Saved OPENAI_VECTOR_STORE_ID to .env", output)

    def test_uses_custom_store_name(self) -> None:
        store = SimpleNamespace(id="vs_custom", name="my-store")
        with (
            patch.object(create_store, "OPENAI_VECTOR_STORE_ID", ""),
            patch.object(
                create_store,
                "get_or_create_vector_store",
                return_value=store,
            ) as get_or_create_vector_store,
            patch.object(create_store, "set_env_value"),
        ):
            exit_code, _ = _run_cli("--name", "my-store")

        self.assertEqual(exit_code, 0)
        get_or_create_vector_store.assert_called_once_with("my-store")

    def test_skips_creation_when_existing_store_is_valid(self) -> None:
        existing = SimpleNamespace(id="vs_existing", name="atlas-sync")
        with (
            patch.object(create_store, "OPENAI_VECTOR_STORE_ID", "vs_existing"),
            patch.object(
                create_store,
                "get_vector_store",
                return_value=existing,
            ) as get_vector_store,
            patch.object(create_store, "create_vector_store") as create_vector_store,
            patch.object(create_store, "set_env_value") as set_env_value,
        ):
            exit_code, output = _run_cli()

        self.assertEqual(exit_code, 0)
        get_vector_store.assert_called_once_with("vs_existing")
        create_vector_store.assert_not_called()
        set_env_value.assert_not_called()
        self.assertIn("Using existing OpenAI Vector Store", output)
        self.assertIn("--force", output)

    def test_force_creates_new_store_and_overwrites_env(self) -> None:
        store = SimpleNamespace(id="vs_new", name="atlas-sync-30")
        with (
            patch.object(create_store, "OPENAI_VECTOR_STORE_ID", "vs_existing"),
            patch.object(
                create_store,
                "get_vector_store",
                return_value=SimpleNamespace(id="vs_existing"),
            ) as get_vector_store,
            patch.object(
                create_store,
                "create_vector_store",
                return_value=store,
            ) as create_vector_store,
            patch.object(create_store, "set_env_value") as set_env_value,
        ):
            exit_code, _ = _run_cli("--force")

        self.assertEqual(exit_code, 0)
        get_vector_store.assert_not_called()
        create_vector_store.assert_called_once_with("atlas-sync-30")
        set_env_value.assert_called_once_with(
            "OPENAI_VECTOR_STORE_ID",
            "vs_new",
        )

    def test_creates_new_store_when_existing_id_no_longer_exists(self) -> None:
        store = SimpleNamespace(id="vs_new", name="atlas-sync-30")
        with (
            patch.object(create_store, "OPENAI_VECTOR_STORE_ID", "vs_missing"),
            patch.object(create_store, "get_vector_store", return_value=None),
            patch.object(
                create_store,
                "get_or_create_vector_store",
                return_value=store,
            ) as get_or_create_vector_store,
            patch.object(create_store, "set_env_value") as set_env_value,
        ):
            exit_code, _ = _run_cli()

        self.assertEqual(exit_code, 0)
        get_or_create_vector_store.assert_called_once_with("atlas-sync-30")
        set_env_value.assert_called_once_with(
            "OPENAI_VECTOR_STORE_ID",
            "vs_new",
        )

    def test_api_error_returns_1_and_does_not_write_env(self) -> None:
        with (
            patch.object(create_store, "OPENAI_VECTOR_STORE_ID", ""),
            patch.object(
                create_store,
                "get_or_create_vector_store",
                side_effect=OpenAIError("boom"),
            ),
            patch.object(create_store, "set_env_value") as set_env_value,
        ):
            exit_code, output = _run_cli()

        self.assertEqual(exit_code, 1)
        set_env_value.assert_not_called()
        self.assertIn("ERROR:", output)
        self.assertIn("boom", output)

    def test_env_write_error_returns_1_and_reports_store_id(self) -> None:
        store = SimpleNamespace(id="vs_created", name="atlas-sync-30")
        with (
            patch.object(create_store, "OPENAI_VECTOR_STORE_ID", ""),
            patch.object(
                create_store,
                "get_or_create_vector_store",
                return_value=store,
            ),
            patch.object(
                create_store,
                "set_env_value",
                side_effect=OSError("disk full"),
            ),
        ):
            exit_code, output = _run_cli()

        self.assertEqual(exit_code, 1)
        self.assertIn("vs_created", output)
        self.assertIn("disk full", output)


if __name__ == "__main__":
    unittest.main()
