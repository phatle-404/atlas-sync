"""Tests for application settings helpers."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src import settings


class SetEnvValueTests(unittest.TestCase):
    def test_updates_existing_key_and_preserves_other_lines(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            env_file = Path(tmp_dir) / ".env"
            env_file.write_text(
                "# comment\nOPENAI_API_KEY=secret\n"
                "OPENAI_VECTOR_STORE_ID=vs_old\n\nOTHER=value\n",
                encoding="utf-8",
            )

            with patch.object(settings, "ENV_FILE", env_file):
                settings.set_env_value("OPENAI_VECTOR_STORE_ID", "vs_new")

            self.assertEqual(
                env_file.read_text(encoding="utf-8"),
                "# comment\nOPENAI_API_KEY=secret\n"
                "OPENAI_VECTOR_STORE_ID=vs_new\n\nOTHER=value\n",
            )

    def test_appends_missing_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            env_file = Path(tmp_dir) / ".env"
            env_file.write_text("OPENAI_API_KEY=secret\n", encoding="utf-8")

            with patch.object(settings, "ENV_FILE", env_file):
                settings.set_env_value("OPENAI_VECTOR_STORE_ID", "vs_new")

            self.assertEqual(
                env_file.read_text(encoding="utf-8"),
                "OPENAI_API_KEY=secret\nOPENAI_VECTOR_STORE_ID=vs_new\n",
            )

    def test_creates_env_file_when_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            env_file = Path(tmp_dir) / "nested" / ".env"

            settings.set_env_value(
                "OPENAI_VECTOR_STORE_ID",
                "vs_new",
                env_file=env_file,
            )

            self.assertEqual(
                env_file.read_text(encoding="utf-8"),
                "OPENAI_VECTOR_STORE_ID=vs_new\n",
            )

    def test_replaces_duplicate_keys_with_single_value(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            env_file = Path(tmp_dir) / ".env"
            env_file.write_text(
                "OPENAI_VECTOR_STORE_ID=vs_one\nOTHER=1\n"
                "OPENAI_VECTOR_STORE_ID=vs_two\n",
                encoding="utf-8",
            )

            settings.set_env_value(
                "OPENAI_VECTOR_STORE_ID",
                "vs_new",
                env_file=env_file,
            )

            self.assertEqual(
                env_file.read_text(encoding="utf-8"),
                "OPENAI_VECTOR_STORE_ID=vs_new\nOTHER=1\n",
            )

    def test_rejects_multiline_values(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            env_file = Path(tmp_dir) / ".env"
            with self.assertRaises(ValueError):
                settings.set_env_value(
                    "OPENAI_VECTOR_STORE_ID",
                    "vs_new\nINJECTED=1",
                    env_file=env_file,
                )
            self.assertFalse(env_file.exists())


if __name__ == "__main__":
    unittest.main()
