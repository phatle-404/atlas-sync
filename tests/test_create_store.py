"""Tests for the OpenAI Vector Store resolution CLI."""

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
    def test_resolves_or_creates_store_without_saving_id(self) -> None:
        store = SimpleNamespace(id="vs_abc123", name="atlas-sync-40")
        with (
            patch.object(
                create_store,
                "get_or_create_vector_store",
                return_value=store,
            ) as get_or_create_vector_store,
        ):
            exit_code, output = _run_cli()

        self.assertEqual(exit_code, 0)
        get_or_create_vector_store.assert_called_once_with("atlas-sync-40")
        self.assertIn("vs_abc123", output)
        self.assertNotIn(".env", output)

    def test_uses_custom_store_name(self) -> None:
        store = SimpleNamespace(id="vs_custom", name="my-store")
        with patch.object(
            create_store,
            "get_or_create_vector_store",
            return_value=store,
        ) as get_or_create_vector_store:
            exit_code, output = _run_cli("--name", "my-store")

        self.assertEqual(exit_code, 0)
        get_or_create_vector_store.assert_called_once_with("my-store")
        self.assertIn("vs_custom", output)

    def test_api_error_returns_1(self) -> None:
        with patch.object(
            create_store,
            "get_or_create_vector_store",
            side_effect=OpenAIError("boom"),
        ):
            exit_code, output = _run_cli()

        self.assertEqual(exit_code, 1)
        self.assertIn("ERROR:", output)
        self.assertIn("boom", output)

    def test_duplicate_store_names_returns_1(self) -> None:
        with patch.object(
            create_store,
            "get_or_create_vector_store",
            side_effect=ValueError("duplicate store name"),
        ):
            exit_code, output = _run_cli()

        self.assertEqual(exit_code, 1)
        self.assertIn("duplicate store name", output)


if __name__ == "__main__":
    unittest.main()
