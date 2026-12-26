"""CLI entry point for resolving or creating the dedicated Vector Store."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from openai import OpenAIError

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.integrations.openai_vector_store import (  # noqa: E402
    DEFAULT_VECTOR_STORE_NAME,
    get_or_create_vector_store,
)

DEFAULT_STORE_NAME = DEFAULT_VECTOR_STORE_NAME


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Find or create the dedicated OpenAI Vector Store."
    )
    parser.add_argument(
        "--name",
        default=DEFAULT_STORE_NAME,
        help=f"Vector Store name (default: {DEFAULT_STORE_NAME}).",
    )
    args = parser.parse_args()

    try:
        store = get_or_create_vector_store(args.name)
    except (OpenAIError, ValueError) as exc:
        print(f"ERROR: failed to access OpenAI Vector Store: {exc}")
        return 1

    print(f"Using OpenAI Vector Store: {store.id} ({store.name})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
