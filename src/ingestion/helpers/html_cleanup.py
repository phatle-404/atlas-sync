"""HTML parsing and cleanup helpers for article bodies."""

from __future__ import annotations

from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from bs4.element import Comment, NavigableString, Tag

from src.ingestion.helpers.constants import (
    BARE_DOMAIN_RE,
    CHROME_TAGS,
    EMAIL_RE,
    HEADING_TAGS,
    RELATED_HEADINGS,
)


def _resolve_url(value: str, base_url: str) -> str | None:
    candidate = value.strip()
    if not candidate:
        return None
    if candidate.startswith("#"):
        return candidate
    if candidate.lower().startswith(("mailto:", "tel:")):
        return candidate
    if EMAIL_RE.fullmatch(candidate):
        return f"mailto:{candidate}"

    scheme = urlsplit(candidate).scheme.lower()
    if scheme:
        if scheme in {"http", "https"}:
            return candidate
        return None

    if candidate.startswith("//"):
        return urljoin(base_url, candidate)
    if BARE_DOMAIN_RE.fullmatch(candidate):
        return f"https://{candidate}"
    return urljoin(base_url, candidate)


def _normalized_text(el: Tag) -> str:
    return " ".join(el.get_text(" ", strip=True).split())


def _create_link_paragraph(soup: BeautifulSoup, href: str, label: str) -> Tag:
    paragraph = soup.new_tag("p")
    link = soup.new_tag("a", href=href)
    link.string = label
    paragraph.append(link)
    return paragraph


def _remove_chrome(soup: BeautifulSoup) -> None:
    for comment in list(soup.find_all(string=lambda value: isinstance(value, Comment))):
        comment.extract()

    for tag_name in CHROME_TAGS:
        for element in list(soup.find_all(tag_name)):
            element.decompose()


def _remove_related_sections(soup: BeautifulSoup) -> None:
    for heading in list(soup.find_all(sorted(HEADING_TAGS))):
        if heading.parent is None:
            continue
        title = _normalized_text(heading).casefold()
        if title not in RELATED_HEADINGS:
            continue

        to_remove: list[Tag] = [heading]
        previous = heading.find_previous_sibling()
        if (
            isinstance(previous, Tag)
            and previous.name == "p"
            and not previous.get_text(strip=True)
        ):
            to_remove.append(previous)

        sibling = heading.find_next_sibling()
        if isinstance(sibling, Tag) and (
            sibling.name in {"ul", "ol"}
            or (title == "related documentation" and sibling.name == "p")
        ):
            to_remove.append(sibling)

        for element in to_remove:
            element.decompose()


def _resolve_links_and_media(soup: BeautifulSoup, base_url: str) -> None:
    for iframe in list(soup.find_all("iframe")):
        src = iframe.get("src")
        resolved = _resolve_url(src, base_url) if isinstance(src, str) else None
        if resolved:
            iframe.replace_with(
                _create_link_paragraph(soup, resolved, "Embedded content")
            )
        else:
            iframe.decompose()

    for video in list(soup.find_all("video")):
        src = video.get("src")
        if not isinstance(src, str) or not src.strip():
            source = video.find("source")
            src = source.get("src") if isinstance(source, Tag) else None
        resolved = _resolve_url(src, base_url) if isinstance(src, str) else None
        title = video.get("title")
        label = (
            f"Video: {title.strip()}"
            if isinstance(title, str) and title.strip()
            else "Video"
        )
        if resolved:
            video.replace_with(_create_link_paragraph(soup, resolved, label))
        else:
            video.decompose()

    for img in list(soup.find_all("img")):
        src = img.get("src") or img.get("data-src")
        resolved = _resolve_url(src, base_url) if isinstance(src, str) else None
        if resolved:
            img["src"] = resolved
        else:
            img.decompose()

    for link in list(soup.find_all("a")):
        name = link.get("name")
        if isinstance(name, str) and name.strip() and not link.get("id"):
            link["id"] = name.strip()

        href = link.get("href")
        if isinstance(href, str):
            resolved = _resolve_url(href, base_url)
            if resolved:
                link["href"] = resolved
            else:
                del link["href"]

        if not link.get("href") and not link.get("id"):
            link.unwrap()


def _strip_unwanted_attributes(soup: BeautifulSoup) -> None:
    for element in soup.find_all(True):
        for attribute in list(element.attrs):
            if (
                attribute == "style"
                or attribute.startswith("on")
                or attribute.startswith("data-")
                or attribute.startswith("aria-")
            ):
                del element[attribute]


def _cleanup_headings(soup: BeautifulSoup) -> None:
    for heading in list(soup.find_all(sorted(HEADING_TAGS))):
        if heading.parent is None:
            continue
        if not heading.get_text(strip=True):
            if heading.find("img") is not None:
                heading.name = "p"
            else:
                heading.decompose()
            continue
        if heading.find_parent(["td", "th"]) is not None:
            heading.name = "strong"
            heading.insert_after(NavigableString(" "))


def parse_html(html: str) -> BeautifulSoup:
    """Parse an article's raw HTML body."""
    return BeautifulSoup(html, "html.parser")


def clean_html(soup: BeautifulSoup, base_url: str) -> BeautifulSoup:
    """Remove boilerplate and normalize links/media before conversion."""
    _remove_chrome(soup)
    _remove_related_sections(soup)
    _resolve_links_and_media(soup, base_url)
    _strip_unwanted_attributes(soup)
    _cleanup_headings(soup)
    return soup
