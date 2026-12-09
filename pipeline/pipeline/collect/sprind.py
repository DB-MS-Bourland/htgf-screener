"""SPRIND public project and challenge listings.

sprunginnovationen.de does not serve the agency: TLS fails with an
unrecognized name, and plain HTTP is a parked page. The listings that work
are the server-rendered pages https://www.sprind.org/taten/projekte and
https://www.sprind.org/taten/challenges. The first page of each is in the
HTML. The full set is paginated by the same public CMS the site uses,
https://cms.system.sprind.org/api/graduated-projects (218 rows, page size
200) and /api/challenges (25 rows). That CMS pagination is the route that
worked. The sitemap was not needed.

Many rows are consortia rather than companies. They are collected as-is.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

from pipeline.collect import FetchError, fetch as default_fetch, new_row, slugify

logger = logging.getLogger(__name__)

SOURCE = "sprind"
MAX_ROWS = 100
PROJECTS_URL = "https://www.sprind.org/taten/projekte"
CHALLENGES_URL = "https://www.sprind.org/taten/challenges"
GRADUATED_API = "https://cms.system.sprind.org/api/graduated-projects"
CHALLENGES_API = "https://cms.system.sprind.org/api/challenges"
LISTINGS = (PROJECTS_URL, CHALLENGES_URL)
_IGNORE_HOSTS = {
    "sprind.org",
    "linkedin.com",
    "facebook.com",
    "instagram.com",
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
    seen_names: set[str] = set()
    for start in LISTINGS:
        if len(rows) >= stop:
            break
        rows.extend(_walk(getter, start, stamp, stop - len(rows), seen_names))
    if not rows:
        rows.extend(_from_sitemap(getter, stamp, stop, seen_names))
    return rows[:stop]


def parse_page(body: str, page_url: str, fetched_at: str) -> tuple[list[dict], str | None]:
    stripped = body.lstrip()
    if stripped.startswith("{") or stripped.startswith("["):
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            logger.warning("skip %s: not JSON", page_url)
            return [], None
        return _from_api(payload, page_url, fetched_at)
    articles = _articles(body, page_url, fetched_at)
    if articles:
        return articles, _next_link(body, page_url)
    records, page_info = _from_nuxt(body, page_url, fetched_at)
    return records, _api_next(page_url, page_info, len(records))


def _walk(getter, start: str, stamp: str, stop: int, seen_names: set[str]) -> list[dict]:
    rows: list[dict] = []
    seen_urls: set[str] = set()
    url: str | None = start
    while url and url not in seen_urls and len(rows) < stop:
        seen_urls.add(url)
        try:
            body = getter(url)
        except FetchError as exc:
            logger.warning("skip %s", exc)
            break
        batch, nxt = parse_page(body, url, stamp)
        fresh = [row for row in batch if row["name"] not in seen_names]
        if batch and not fresh:
            break
        for row in fresh:
            if len(rows) >= stop:
                break
            seen_names.add(row["name"])
            rows.append(row)
        url = nxt if nxt and nxt not in seen_urls else None
    return rows


def _articles(html: str, page_url: str, fetched_at: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    rows = []
    for article in soup.find_all("article"):
        heading = article.find(["h1", "h2", "h3"])
        if heading is None or not heading.get_text(strip=True):
            continue
        name = " ".join(heading.get_text(" ", strip=True).split())
        paragraph = article.find("p")
        description = " ".join(paragraph.get_text(" ", strip=True).split()) if paragraph else None
        rows.append(_row(name, _domain(article), description, page_url, fetched_at))
    return rows


def _from_nuxt(html: str, page_url: str, fetched_at: str) -> tuple[list[dict], tuple[int, int, int] | None]:
    soup = BeautifulSoup(html, "html.parser")
    script = soup.find("script", id="__NUXT_DATA__")
    if script is None or not script.string:
        return [], None
    try:
        data = json.loads(script.string)
    except json.JSONDecodeError:
        logger.warning("skip %s: nuxt payload is not JSON", page_url)
        return [], None
    rows = []
    infos: list[tuple[int, int, int, int]] = []
    challenges = "/challenges" in urlsplit(page_url).path
    for item in data:
        if not isinstance(item, dict):
            continue
        if {"page", "pageSize", "pageCount", "total"} <= item.keys():
            info = _page_info(data, item)
            if info is not None:
                infos.append(info)
            continue
        if challenges and {"headline_de", "meta_description_de", "slug_de"} <= item.keys():
            name = _deref(data, item.get("headline_de"))
            slug = _deref(data, item.get("slug_de"))
            if not isinstance(name, str) or not name.strip():
                continue
            source = f"https://www.sprind.org/taten/challenges/{slug}" if isinstance(slug, str) and slug else page_url
            rows.append(_row(name, None, _text(data, item.get("meta_description_de")), source, fetched_at))
        elif not challenges and {"name_de", "description_de", "website"} <= item.keys():
            name = _deref(data, item.get("name_de"))
            if not isinstance(name, str) or not name.strip():
                continue
            source = _deref(data, item.get("project_url_de"))
            if not isinstance(source, str) or not source.startswith("http"):
                source = page_url
            rows.append(
                _row(
                    name,
                    _host(_deref(data, item.get("website")) or ""),
                    _text(data, item.get("description_de")),
                    source,
                    fetched_at,
                )
            )
    return rows, _pick_page_info(infos, len(rows))


def _from_api(payload: dict, page_url: str, fetched_at: str) -> tuple[list[dict], str | None]:
    rows = []
    for item in payload.get("data") or []:
        attrs = item.get("attributes") or {}
        if attrs.get("name_de"):
            source = attrs.get("project_url_de")
            if not isinstance(source, str) or not source.startswith("http"):
                source = page_url
            rows.append(
                _row(attrs["name_de"], _host(attrs.get("website") or ""), _plain(attrs.get("description_de")), source, fetched_at)
            )
        elif attrs.get("headline_de"):
            slug = attrs.get("slug_de")
            source = f"https://www.sprind.org/taten/challenges/{slug}" if slug else page_url
            rows.append(_row(attrs["headline_de"], None, _plain(attrs.get("meta_description_de")), source, fetched_at))
    meta = (payload.get("meta") or {}).get("pagination") or {}
    page = meta.get("page") or 0
    page_count = meta.get("pageCount") or 0
    nxt = _set_page(page_url, page + 1) if page and page_count and page < page_count else None
    return rows, nxt


def _from_sitemap(getter, stamp: str, stop: int, seen_names: set[str]) -> list[dict]:
    try:
        xml = getter("https://www.sprind.org/__sitemap__/de-DE.xml")
    except FetchError as exc:
        logger.warning("skip %s", exc)
        return []
    urls = [
        url
        for url in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", xml)
        if "/taten/projekte/" in url or "/taten/challenges/" in url
    ]
    rows: list[dict] = []
    for url in urls:
        if len(rows) >= stop:
            break
        try:
            body = getter(url)
        except FetchError as exc:
            logger.warning("skip %s", exc)
            continue
        batch, _nxt = parse_page(body, url, stamp)
        for row in batch:
            if row["name"] in seen_names or len(rows) >= stop:
                continue
            seen_names.add(row["name"])
            rows.append(row)
    return rows


def _row(name: str, domain: str | None, description: str | None, source_url: str, fetched_at: str) -> dict:
    return new_row(
        slug=slugify(name),
        name=" ".join(name.split()),
        domain=domain or None,
        source_channel=SOURCE,
        source_url=source_url,
        description_raw=description or None,
        fetched_at=fetched_at,
    )


def _domain(article: BeautifulSoup) -> str | None:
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
    raw = (href or "").strip()
    if not raw.lower().startswith("http"):
        return None
    host = (urlsplit(raw).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if not host or host in _IGNORE_HOSTS or any(host.endswith("." + ignored) for ignored in _IGNORE_HOSTS):
        return None
    return host


def _next_link(html: str, base: str) -> str | None:
    soup = BeautifulSoup(html, "html.parser")
    anchor = soup.find("a", attrs={"rel": "next"}) or soup.select_one("a.next")
    if anchor is None or not anchor.get("href"):
        return None
    return urljoin(base, anchor["href"])


def _deref(data: list, ref: object) -> object:
    if isinstance(ref, str):
        return ref
    if isinstance(ref, int) and 0 <= ref < len(data):
        value = data[ref]
        if isinstance(value, str) or value is None or isinstance(value, (int, float, bool)):
            return value
    return None


def _text(data: list, ref: object) -> str | None:
    value = _deref(data, ref)
    return _plain(value if isinstance(value, str) else None)


def _plain(value: str | None) -> str | None:
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    return text or None


def _page_info(data: list, item: dict) -> tuple[int, int, int, int] | None:
    numbers = []
    for key in ("page", "pageSize", "pageCount", "total"):
        value = _deref(data, item.get(key))
        if not isinstance(value, int):
            return None
        numbers.append(value)
    return numbers[0], numbers[1], numbers[2], numbers[3]


def _pick_page_info(infos: list[tuple[int, int, int, int]], extracted: int) -> tuple[int, int, int] | None:
    if not infos or extracted <= 0:
        return None
    page, page_size, page_count, _total = min(infos, key=lambda info: abs(info[1] - extracted))
    if page_count <= page:
        return None
    return page, page_size, page_count


def _api_next(page_url: str, page_info: tuple[int, int, int] | None, extracted: int) -> str | None:
    if page_info is None or extracted <= 0:
        return None
    page, page_size, _page_count = page_info
    if "/challenges" in urlsplit(page_url).path:
        base = CHALLENGES_API
    else:
        base = GRADUATED_API
    return f"{base}?status=published&pagination[page]={page + 1}&pagination[pageSize]={page_size}"


def _set_page(url: str, page: int) -> str:
    parts = urlsplit(url)
    query = [(key, value) for key, value in parse_qsl(parts.query) if key != "pagination[page]"]
    query.append(("pagination[page]", str(page)))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))
