import os


def _required_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise ValueError(f"{name} is missing in .env file")
    return value


# Zendesk
ARTICLE_URL = _required_env("ARTICLE_URL")
ZENDESK_API_VERSION = _required_env("ZENDESK_API_VERSION")

# OpenAI
OPENAI_API_KEY = _required_env("OPENAI_API_KEY")
_raw_base_url = os.getenv("OPENAI_BASE_URL", "").strip().rstrip("/")
if _raw_base_url in {"https://api.openai.com", "http://api.openai.com"}:
    _raw_base_url = f"{_raw_base_url}/v1"
OPENAI_BASE_URL = _raw_base_url
OPENAI_MODEL_NAME = (
    os.getenv("OPENAI_MODEL_NAME", "gpt-4.1-mini").strip() or "gpt-4.1-mini"
)
