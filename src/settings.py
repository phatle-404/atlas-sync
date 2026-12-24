import os

from dotenv import load_dotenv

# Load environment variables from .env
load_dotenv()


def _required_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise ValueError(f"{name} is missing in .env file")
    return value


# Application settings
BASE_URL = _required_env("BASE_URL")
API_VERSION = _required_env("API_VERSION")

# API Keys
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
