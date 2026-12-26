"""Central filesystem paths for configuration and runtime data."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")

CONFIG_DIR = PROJECT_ROOT / "config"
TARGET_ARTICLE_FILE = CONFIG_DIR / "articles.json"

_configured_data_dir = os.getenv("DATA_DIR", "").strip()
DATA_DIR = (
    Path(_configured_data_dir).expanduser()
    if _configured_data_dir
    else PROJECT_ROOT / "data"
)
if not DATA_DIR.is_absolute():
    DATA_DIR = PROJECT_ROOT / DATA_DIR

RAW_FILE = DATA_DIR / "raw" / "articles.json"
MARKDOWN_DIR = DATA_DIR / "markdown"
MANIFEST_FILE = DATA_DIR / "manifest.json"
RUNS_DIR = DATA_DIR / "runs"
