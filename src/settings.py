import os
import re
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = PROJECT_ROOT / ".env"

# Load environment variables from .env
load_dotenv(ENV_FILE)


def _required_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise ValueError(f"{name} is missing in .env file")
    return value


def set_env_value(key: str, value: str, env_file: Path | None = None) -> None:
    """Set or append KEY=value in the .env file while preserving other lines."""
    if "\n" in key or "\n" in value:
        raise ValueError("Environment key and value must be single-line strings.")
    target = env_file or ENV_FILE
    lines = (
        target.read_text(encoding="utf-8").splitlines() if target.exists() else []
    )
    pattern = re.compile(rf"^\s*{re.escape(key)}\s*=.*$")
    updated_lines: list[str] = []
    updated = False
    for line in lines:
        if pattern.match(line):
            if not updated:
                updated_lines.append(f"{key}={value}")
                updated = True
            continue
        updated_lines.append(line)
    if not updated:
        updated_lines.append(f"{key}={value}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(updated_lines) + "\n", encoding="utf-8")


# Zendesk
ARTICLE_URL = _required_env("ARTICLE_URL")
ZENDESK_API_VERSION = _required_env("ZENDESK_API_VERSION")

# OpenAI
OPENAI_API_KEY = _required_env("OPENAI_API_KEY")
OPENAI_VECTOR_STORE_ID = os.getenv("OPENAI_VECTOR_STORE_ID", "").strip()
_raw_base_url = os.getenv("OPENAI_BASE_URL", "").strip().rstrip("/")
if _raw_base_url in {"https://api.openai.com", "http://api.openai.com"}:
    _raw_base_url = f"{_raw_base_url}/v1"
OPENAI_BASE_URL = _raw_base_url
OPENAI_MODEL_NAME = (
    os.getenv("OPENAI_MODEL_NAME", "gpt-4.1-mini").strip() or "gpt-4.1-mini"
)
