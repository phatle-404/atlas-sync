"""CLI entry point for creating an OpenAI Vector Store and saving its ID to .env."""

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
    create_vector_store,
    get_or_create_vector_store,
    get_vector_store,
)
from src.settings import OPENAI_VECTOR_STORE_ID, set_env_value  # noqa: E402

DEFAULT_STORE_NAME = DEFAULT_VECTOR_STORE_NAME


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Create an OpenAI Vector Store and save its ID to .env."
    )
    parser.add_argument(
        "--name",
        default=DEFAULT_STORE_NAME,
        help=f"Vector Store name (default: {DEFAULT_STORE_NAME}).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Create a new Vector Store and overwrite OPENAI_VECTOR_STORE_ID.",
    )
    args = parser.parse_args()

    try:
        if OPENAI_VECTOR_STORE_ID and not args.force:
            existing = get_vector_store(OPENAI_VECTOR_STORE_ID)
            if existing is not None:
                print(
                    f"Using existing OpenAI Vector Store: "
                    f"{existing.id} ({existing.name})"
                )
                print(
                    "OPENAI_VECTOR_STORE_ID is already set in .env. "
                    "Use --force to create a new store."
                )
                return 0

        store = (
            create_vector_store(args.name)
            if args.force
            else get_or_create_vector_store(args.name)
        )
    except (OpenAIError, ValueError) as exc:
        print(f"ERROR: failed to access OpenAI Vector Store: {exc}")
        return 1

    try:
        set_env_value("OPENAI_VECTOR_STORE_ID", store.id)
    except OSError as exc:
        print(
            f"ERROR: created OpenAI Vector Store {store.id} "
            f"but failed to save OPENAI_VECTOR_STORE_ID to .env: {exc}"
        )
        return 1

    print(f"Using OpenAI Vector Store: {store.id} ({store.name})")
    print("Saved OPENAI_VECTOR_STORE_ID to .env")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
