"""Startupdetector public pages.

The "neue Startups" and state listing pages are marketing HTML. A plain GET
returns no company rows; the database itself sits behind a login. The RSS
feed is blog posts, not companies. The public sitemap at
/startup-sitemap.xml lists profile URLs that render a name and a description,
and that sitemap is the fallback that works.

Profile sitemap last modified 2022-02. The public surface is 13 curated
profiles. Expect founded_too_early on all of them.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from pipeline.collect import FetchError, fetch as default_fetch, new_row, slugify

logger = logging.getLogger(__name__)

SOURCE = "startupdetector"
MAX_ROWS = 200
LISTING_URL = "https://www.startupdetector.de/neue-startups/"
SITEMAP_INDEX = "https://www.startupdetector.de/sitemap_index.xml"
STARTUP_SITEMAP = "https://www.startupdetector.de/startup-sitemap.xml"
_PROFILE = re.compile(r"/startup/[^/?#]+/?$")
_LOC = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>")
_IGNORE_HOSTS = {
    "startupdetector.de",
    "addedval.io",
    "facebook.com",
    "instagram.com",
    "linkedin.com",
    "twitter.com",
    "x.com",
    "youtube.com",
    "youtu.be",
}


def collect(limit: int, fetch=None, now: str | None = None) -> list[dict]:
    getter = fetch or default_fetch
    stamp = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    stop = min(limit, MAX_ROWS) if limit > 0 else 0
    rows: list[dict] = []
    for url in _profile_urls(getter):
        if len(rows) >= stop:
            break
        try:
            html = getter(url)
        except FetchError as exc:
            logger.warning("skip %s", exc)
            continue
        row = parse_profile(html, url, stamp)
        if row is None:
            logger.warning("skip %s: no company name", url)
            continue
        rows.append(row)
    return rows


def parse_profile(html: str, source_url: str, fetched_at: str) -> dict | None:
    soup = BeautifulSoup(html, "html.parser")
    article = soup.find("article") or soup.body or soup
    heading = article.find("h1")
    if heading is None or not heading.get_text(strip=True):
        return None
    name = " ".join(heading.get_text(" ", strip=True).split())
    domain = _domain(article)
    content = article.select_one(".entry-content") or article
    heading.decompose()
    for anchor in list(content.find_all("a")):
        anchor.decompose()
    description = " ".join(content.get_text(" ", strip=True).split()) or None
    return new_row(
        slug=slugify(name),
        name=name,
        domain=domain,
        source_channel=SOURCE,
        source_url=source_url,
        description_raw=description,
        fetched_at=fetched_at,
    )


def _profile_urls(getter) -> list[str]:
    found = _links(_get(getter, LISTING_URL), LISTING_URL)
    if found:
        return _unique(found)
    index = _get(getter, SITEMAP_INDEX)
    sitemaps = [url for url in _locs(index) if "startup-sitemap" in url] if index else []
    if not sitemaps:
        sitemaps = [STARTUP_SITEMAP]
    urls: list[str] = []
    for sitemap in sitemaps:
        urls.extend(_links(_get(getter, sitemap), sitemap))
    return _unique(urls)


def _get(getter, url: str) -> str:
    try:
        return getter(url)
    except FetchError as exc:
        logger.warning("skip %s", exc)
        return ""


def _links(text: str, base: str) -> list[str]:
    if not text:
        return []
    if "<loc>" in text:
        return [url for url in _locs(text) if _PROFILE.search(urlsplit(url).path)]
    soup = BeautifulSoup(text, "html.parser")
    urls = []
    for anchor in soup.find_all("a", href=True):
        absolute = urljoin(base, anchor["href"])
        if _PROFILE.search(urlsplit(absolute).path):
            urls.append(absolute.split("#", 1)[0])
    return urls


def _locs(xml: str) -> list[str]:
    return [match.strip() for match in _LOC.findall(xml or "")]


def _unique(urls: list[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for url in urls:
        if url in seen:
            continue
        seen.add(url)
        ordered.append(url)
    return ordered


def _domain(article: BeautifulSoup) -> str | None:
    """Company site from the profile's own outbound link, or null."""
    hosts: list[tuple[str, str]] = []
    for anchor in article.find_all("a", href=True):
        host = _host(anchor["href"])
        if host is None:
            continue
        label = " ".join(anchor.get_text(" ", strip=True).split()).lower()
        hosts.append((label, host))
    for label, host in hosts:
        if any(word in label for word in ("webseite", "website", "homepage")):
            return host
    if hosts:
        return hosts[0][1]
    return None


def _host(href: str) -> str | None:
    raw = href.strip()
    if not raw.lower().startswith("http"):
        return None
    host = (urlsplit(raw).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if not host or host in _IGNORE_HOSTS or any(host.endswith("." + ignored) for ignored in _IGNORE_HOSTS):
        return None
    return host
