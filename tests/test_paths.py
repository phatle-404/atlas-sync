"""Tests for configurable runtime data paths."""

from __future__ import annotations

import importlib
import os
import unittest
from unittest.mock import patch

import src.paths as paths


class RuntimePathTests(unittest.TestCase):
    def test_data_dir_environment_override_updates_runtime_paths(self) -> None:
        with patch.dict(os.environ, {"DATA_DIR": "railway-data"}):
            configured = importlib.reload(paths)
            self.assertEqual(
                configured.DATA_DIR,
                configured.PROJECT_ROOT / "railway-data",
            )
            self.assertEqual(
                configured.MANIFEST_FILE,
                configured.PROJECT_ROOT / "railway-data" / "manifest.json",
            )
            self.assertEqual(
                configured.RUNS_DIR,
                configured.PROJECT_ROOT / "railway-data" / "runs",
            )

        importlib.reload(paths)

    def test_default_data_dir_is_in_project_root(self) -> None:
        with patch.dict(os.environ, {"DATA_DIR": ""}):
            configured = importlib.reload(paths)
            self.assertEqual(configured.DATA_DIR, configured.PROJECT_ROOT / "data")

        importlib.reload(paths)


if __name__ == "__main__":
    unittest.main()
