"""Typed data model for articles fetched from the OptiSigns help center."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import cast
from urllib.parse import urlsplit

_WHITESPACE_RE = re.compile(r"\s+")


def _require_str(raw: Mapping[str, object], key: str) -> str:
    value = raw.get(key)
    if not isinstance(value, str):
        raise TypeError(f"Field {key!r} must be a string, got {type(value).__name__}")
    return value


def _require_int(raw: Mapping[str, object], key: str) -> int:
    value = raw.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"Field {key!r} must be an integer, got {type(value).__name__}")
    return value


def _optional_int(raw: Mapping[str, object], key: str) -> int | None:
    value = raw.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(
            f"Field {key!r} must be an integer or null, got {type(value).__name__}"
        )
    return value


def _string_tuple(raw: Mapping[str, object], key: str) -> tuple[str, ...]:
    value = raw.get(key, [])
    if not isinstance(value, list):
        raise TypeError(
            f"Field {key!r} must be a list of strings, got {type(value).__name__}"
        )
    items = cast("list[object]", value)
    result: list[str] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, str):
            raise TypeError(
                f"Field {key!r} contains a non-string item: {type(item).__name__}"
            )
        normalized = _WHITESPACE_RE.sub(" ", item).strip()
        if normalized and normalized not in seen:
            seen.add(normalized)
            result.append(normalized)
    return tuple(result)


def _parse_timestamp(value: str) -> datetime:
    normalized = f"{value[:-1]}+00:00" if value.endswith(("Z", "z")) else value
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError(
            f"Field 'updated_at' is not a valid ISO timestamp: {value!r}"
        ) from exc
    if parsed.tzinfo is None:
        raise ValueError(f"Field 'updated_at' must include a timezone: {value!r}")
    return parsed


@dataclass(frozen=True, slots=True)
class Article:
    """Validated, cleaned article record parsed from the raw JSON feed."""

    id: int
    title: str
    source_url: str
    updated_at: datetime
    locale: str
    section_id: int | None
    labels: tuple[str, ...]
    body_html: str

    @classmethod
    def from_raw(cls, raw: Mapping[str, object]) -> Article:
        """Build and validate an ``Article`` from a raw JSON mapping."""
        article_id = _require_int(raw, "id")
        title = _WHITESPACE_RE.sub(" ", _require_str(raw, "title")).strip()
        if not title:
            raise ValueError(f"Article {article_id}: title is empty")

        source_url = _require_str(raw, "html_url").strip()
        parsed_url = urlsplit(source_url)
        if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
            raise ValueError(
                f"Article {article_id}: 'html_url' must be an absolute "
                f"HTTP(S) URL: {source_url!r}"
            )

        updated_at = _parse_timestamp(_require_str(raw, "updated_at").strip())
        locale = _require_str(raw, "locale").strip()
        if not locale:
            raise ValueError(f"Article {article_id}: locale is empty")

        body_html = _require_str(raw, "body")
        if not body_html.strip():
            raise ValueError(f"Article {article_id}: body is empty")

        return cls(
            id=article_id,
            title=title,
            source_url=source_url,
            updated_at=updated_at,
            locale=locale,
            section_id=_optional_int(raw, "section_id"),
            labels=_string_tuple(raw, "label_names"),
            body_html=body_html,
        )
