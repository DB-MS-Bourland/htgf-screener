"""HTGF portfolio companies.

This captures HTGF portfolio companies rather than second-time founders.
Second-time detection needs the team pages and is out of scope here.

The public portfolio page is https://www.htgf.de/portfolio/. That page
names the companies. The outbound website is on the linked portfolio
company page, not on a team page. The page loads further companies
through its own list; that response is not stored as source_url.
Most of these companies are old or already financed, so
founded_too_early or announced_round can reject them later. That is
the point: they are rejection fodder.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from pipeline.collect import FetchError, fetch as default_fetch, new_row, slugify

logger = logging.getLogger(__name__)

SOURCE = "portfolio_alumni"
MAX_ROWS = 100
PORTFOLIO = "https://www.htgf.de/portfolio/"
_LIST = "https://www.htgf.de/wp-json/htgf/v1/mq_portfolio"
_PAGE = 20
_IGNORE_HOSTS = {
    "linkedin.com",
    "facebook.com",
    "instagram.com",
    "twitter.com",
    "x.com",
    "youtube.com",
    "youtu.be",
    "xing.com",
    "bsky.app",
}
_LOGO = re.compile(r"\s+logo$", re.I)


def collect(limit: int, fetch=None, now: str | None = None) -> list[dict]:
    """Collect up to ``limit`` portfolio companies, and at most 100."""
    getter = fetch or default_fetch
    stamp = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    stop = min(limit, MAX_ROWS) if limit > 0 else 0
    if stop == 0:
        return []
    try:
        html = getter(PORTFOLIO)
    except FetchError as exc:
        logger.warning("skip %s", exc)
        return []
    links = _discover(getter, html, stop)
    rows: list[dict] = []
    seen: set[str] = set()
    for name, url in links:
        if len(rows) >= stop:
            break
        try:
            page = getter(url)
        except FetchError as exc:
            logger.warning("skip %s", exc)
            continue
        row = parse_company(page, url, stamp, fallback_name=name)
        if row is None:
            logger.warning("skip %s: no company name", url)
            continue
        key = row["name"].casefold()
        if key in seen:
            continue
        seen.add(key)
        rows.append(row)
    logger.warning("%s %s", SOURCE, len(rows))
    return rows


def parse_company(html: str, source_url: str, fetched_at: str, fallback_name: str = "") -> dict | None:
    soup = BeautifulSoup(html, "html.parser")
    heading = soup.find("h1")
    name = " ".join(heading.get_text(" ", strip=True).split()) if heading else ""
    if not _usable_name(name):
        name = " ".join(fallback_name.split())
    if not _usable_name(name):
        return None
    return new_row(
        slug=slugify(name),
        name=name,
        domain=_domain(soup),
        source_channel=SOURCE,
        source_url=source_url,
        fetched_at=fetched_at,
    )


def _discover(getter, html: str, stop: int) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    seen: set[str] = set()

    def take(page: str) -> int:
        added = 0
        for name, url in _cards(page):
            if url in seen:
                continue
            seen.add(url)
            found.append((name, url))
            added += 1
            if len(found) >= stop:
                break
        return added

    take(html)
    offset = 0
    while len(found) < stop and offset <= 2000:
        try:
            body = getter(
                _LIST,
                data={
                    "posts_per_page": str(_PAGE),
                    "offset": str(offset),
                    "lang": "de",
                    "searchterm": "",
                    "orderby": "date",
                    "order": "DESC",
                    "meta_key": "",
                },
            )
        except FetchError as exc:
            logger.warning("skip %s", exc)
            break
        page = _payload_html(body)
        if not page.strip() or take(page) == 0:
            break
        offset += _PAGE
    return found


def _cards(html: str) -> list[tuple[str, str]]:
    soup = BeautifulSoup(html, "html.parser")
    rows: list[tuple[str, str]] = []
    for card in soup.select(".htgf-portfolio-card"):
        anchor = card.select_one("a[href]")
        if anchor is None:
            continue
        url = urljoin(PORTFOLIO, anchor["href"]).split("#", 1)[0].split("?", 1)[0]
        if "/htgffamily/" not in urlsplit(url).path:
            continue
        url = url.rstrip("/") + "/"
        title = card.select_one(".htgf-portfolio-card__title")
        name = " ".join(title.get_text(" ", strip=True).split()) if title else ""
        if not name:
            image = card.find("img")
            alt = (image.get("alt") if image else "") or ""
            name = _LOGO.sub("", " ".join(alt.split())).strip()
        rows.append((name, url))
    return rows


def _payload_html(body: str) -> str:
    text = body.lstrip()
    if not text.startswith("{"):
        return body
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        return body
    if isinstance(payload, dict) and "html" in payload:
        return payload.get("html") or ""
    return body


def _domain(soup) -> str | None:
    for anchor in soup.find_all("a", href=True):
        host = _host(anchor["href"])
        if host:
            return host
    return None


def _host(href: str) -> str | None:
    raw = (href or "").strip()
    if not raw.lower().startswith("http"):
        return None
    host = _bare(urlsplit(raw).hostname or "")
    if (
        not host
        or host == "htgf.de"
        or host.endswith(".htgf.de")
        or host.endswith("-htgf.de")
        or host in _IGNORE_HOSTS
        or any(host.endswith("." + item) for item in _IGNORE_HOSTS)
    ):
        return None
    return host


def _bare(host: str) -> str:
    host = host.lower()
    return host[4:] if host.startswith("www.") else host


def _usable_name(name: str) -> bool:
    if len(name) < 2 or name.endswith(":"):
        return False
    return any(ch.isalpha() for ch in name)
