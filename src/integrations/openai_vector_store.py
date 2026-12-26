"""OpenAI Vector Store API client."""

from __future__ import annotations

import time
from collections.abc import Mapping
from functools import lru_cache

from openai import NotFoundError, OpenAI
from openai.types import FileObject, VectorStore
from openai.types.static_file_chunking_strategy_object_param import (
    StaticFileChunkingStrategyObjectParam,
)
from openai.types.vector_stores import VectorStoreFile

from src.settings import OPENAI_API_KEY, OPENAI_BASE_URL

UPLOAD_MAX_TOKENS_PER_CHUNK = 500
UPLOAD_MAX_OVERLAP_TOKENS = 50
DEFAULT_VECTOR_STORE_NAME = "atlas-sync-40"

_TERMINAL_STATUSES = frozenset({"completed", "failed", "cancelled", "expired"})


@lru_cache(maxsize=1)
def get_client() -> OpenAI:
    """Return a cached OpenAI client configured from environment settings."""
    if OPENAI_BASE_URL:
        return OpenAI(api_key=OPENAI_API_KEY, base_url=OPENAI_BASE_URL)
    return OpenAI(api_key=OPENAI_API_KEY)


def static_chunking_strategy() -> StaticFileChunkingStrategyObjectParam:
    """Return the static chunking strategy used for every uploaded file."""
    return {
        "type": "static",
        "static": {
            "max_chunk_size_tokens": UPLOAD_MAX_TOKENS_PER_CHUNK,
            "chunk_overlap_tokens": UPLOAD_MAX_OVERLAP_TOKENS,
        },
    }


def create_vector_store(name: str) -> VectorStore:
    """Create a new Vector Store with the given name."""
    return get_client().vector_stores.create(name=name)


def get_vector_store(vector_store_id: str) -> VectorStore | None:
    """Return a Vector Store by ID, or None if it does not exist."""
    try:
        return get_client().vector_stores.retrieve(vector_store_id)
    except NotFoundError:
        return None


def find_vector_stores_by_name(name: str) -> list[VectorStore]:
    """Return all Vector Stores with the exact name."""
    page = get_client().vector_stores.list(limit=100)
    matches: list[VectorStore] = []
    for current_page in page.iter_pages():
        matches.extend(store for store in current_page.data if store.name == name)
    return matches


def get_or_create_vector_store(name: str) -> VectorStore:
    """Retrieve a uniquely named Vector Store or create it if none exists."""
    matches = find_vector_stores_by_name(name)
    if len(matches) > 1:
        store_ids = ", ".join(sorted(store.id for store in matches))
        raise ValueError(
            f"Multiple OpenAI Vector Stores named {name!r} were found: "
            f"{store_ids}. Set OPENAI_VECTOR_STORE_ID to select one explicitly."
        )
    if not matches:
        return create_vector_store(name)

    store = get_vector_store(matches[0].id)
    if store is None:
        raise ValueError(
            f"OpenAI Vector Store {matches[0].id} named {name!r} "
            "disappeared before it could be retrieved."
        )
    if store.name != name:
        raise ValueError(
            f"OpenAI Vector Store {matches[0].id} was renamed before retrieval "
            f"(expected {name!r}, found {store.name!r})."
        )
    return store


def resolve_vector_store(configured_id: str, default_name: str) -> VectorStore:
    """Use a configured store ID, or resolve the dedicated named store."""
    configured_id = configured_id.strip()
    if not configured_id:
        return get_or_create_vector_store(default_name)

    store = get_vector_store(configured_id)
    if store is None:
        raise ValueError(f"OpenAI Vector Store not found: {configured_id}")
    return store


def upload_file(filename: str, content: str) -> FileObject:
    """Upload Markdown content to the OpenAI Files API."""
    return get_client().files.create(
        file=(filename, content.encode("utf-8"), "text/markdown"),
        purpose="assistants",
    )


def attach_file_to_store(
    vector_store_id: str,
    file_id: str,
    attributes: Mapping[str, str | float | bool],
) -> VectorStoreFile:
    """Attach an uploaded file to a Vector Store with static chunking."""
    return get_client().vector_stores.files.create(
        vector_store_id=vector_store_id,
        file_id=file_id,
        attributes=dict(attributes),
        chunking_strategy=static_chunking_strategy(),
    )


def list_vector_store_files(vector_store_id: str) -> list[VectorStoreFile]:
    """List every file attached to a Vector Store, following pagination."""
    page = get_client().vector_stores.files.list(
        vector_store_id=vector_store_id,
        limit=100,
    )
    files: list[VectorStoreFile] = []
    for current_page in page.iter_pages():
        files.extend(current_page.data)
    return files


def get_vector_store_file(
    vector_store_id: str,
    vector_store_file_id: str,
) -> VectorStoreFile:
    """Return one file attachment in a Vector Store."""
    return get_client().vector_stores.files.retrieve(
        vector_store_file_id,
        vector_store_id=vector_store_id,
    )


def delete_vector_store_file(
    vector_store_id: str,
    vector_store_file_id: str,
) -> None:
    """Remove a file attachment from a Vector Store."""
    get_client().vector_stores.files.delete(
        vector_store_file_id,
        vector_store_id=vector_store_id,
    )


def retrieve_file(file_id: str) -> FileObject:
    """Return Files API metadata for a file."""
    return get_client().files.retrieve(file_id)


def delete_file(file_id: str) -> None:
    """Delete a file from the OpenAI Files API."""
    get_client().files.delete(file_id)


def poll_vector_store_file(
    vector_store_id: str,
    vector_store_file_id: str,
    *,
    timeout: float,
    poll_interval: float,
) -> VectorStoreFile:
    """Poll a Vector Store file until it reaches a terminal status."""
    deadline = time.monotonic() + timeout
    current = get_vector_store_file(vector_store_id, vector_store_file_id)
    while current.status not in _TERMINAL_STATUSES:
        if time.monotonic() >= deadline:
            raise TimeoutError(
                "Timed out waiting for vector store file "
                f"{vector_store_file_id} (status: {current.status})"
            )
        time.sleep(poll_interval)
        current = get_vector_store_file(vector_store_id, vector_store_file_id)
    return current
