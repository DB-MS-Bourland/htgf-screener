"""Public LinkedIn hits via a search engine.

QUERIES, sent in this order. Each one is also restricted with
``site:linkedin.com`` so the page is a LinkedIn result list. At most 8
kept hits per query, and 100 per run. ``domain`` stays null.
``source_url`` is the LinkedIn URL.

1. "wir gründen" KI
2. stealth Gründung Deutschland
3. Co-Founder gesucht KI
4. "nach Jahren bei" "bauen" KI
5. Gründung KI Pre-Seed
6. EXIST Gründung KI
7. Dissertation Gründung KI
8. Founding Engineer KI Berlin
9. "erste:n Mitarbeiter:in" KI
10. ML Engineer founding Deutschland
11. stealth startup Berlin KI
12. "wir bauen" Agentic

Engines, in order: DuckDuckGo's HTML endpoint
(https://html.duckduckgo.com/html/?q=), then Bing, then Google. The
first engine that returns a kept LinkedIn hit is used for every query
in the run. A consent, challenge, or interstitial page is not a result
page, so the next engine is tried.

Checked 2026-12-09: DuckDuckGo HTML answered HTTP 202 with a bot
challenge. Bing returned an HTML result list with no LinkedIn URL.
Google answered with an interstitial ("Probleme beim Zugriff auf die
Google Suche"). No engine returned a LinkedIn hit from this network.
"""

from __future__ import annotations

import base64
import logging
from datetime import datetime, timezone
from urllib.parse import parse_qs, quote_plus, unquote, urlsplit, urlunsplit

from bs4 import BeautifulSoup

from pipeline.collect import FetchError, fetch as default_fetch, new_row, slugify

logger = logging.getLogger(__name__)

SOURCE = "linkedin_google"
PER_QUERY = 8
MAX_ROWS = 100
QUERIES = (
    '"wir gründen" KI',
    "stealth Gründung Deutschland",
    "Co-Founder gesucht KI",
    '"nach Jahren bei" "bauen" KI',
    "Gründung KI Pre-Seed",
    "EXIST Gründung KI",
    "Dissertation Gründung KI",
    "Founding Engineer KI Berlin",
    '"erste:n Mitarbeiter:in" KI',
    "ML Engineer founding Deutschland",
    "stealth startup Berlin KI",
    '"wir bauen" Agentic',
)
ENGINES = (
    ("duckduckgo", "https://html.duckduckgo.com/html/?q={query}"),
    ("bing", "https://www.bing.com/search?q={query}"),
    ("google", "https://www.google.com/search?q={query}&num=10&hl=de"),
)
_PATHS = ("/in/", "/posts/", "/jobs/")


def collect(limit: int, fetch=None, now: str | None = None) -> list[dict]:
    getter = fetch or default_fetch
    stamp = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    stop = min(limit, MAX_ROWS) if limit > 0 else 0
    if stop == 0 or not QUERIES:
        return []
    engine = _pick_engine(getter, QUERIES[0])
    if engine is None:
        logger.warning("linkedin_google no engine")
        return []
    rows: list[dict] = []
    seen: set[str] = set()
    for query in QUERIES:
        if len(rows) >= stop:
            break
        try:
            html = getter(_search_url(engine, query))
        except FetchError as exc:
            logger.warning("skip %s", exc)
            continue
        if _blocked(html):
            logger.warning("skip %s blocked", query)
            continue
        kept = 0
        for row in parse_results(html, stamp):
            if kept >= PER_QUERY or len(rows) >= stop:
                break
            if row["source_url"] in seen:
                continue
            seen.add(row["source_url"])
            rows.append(row)
            kept += 1
    logger.warning("%s %s", engine, len(rows))
    return rows


def parse_results(html: str, fetched_at: str) -> list[dict]:
    if _blocked(html):
        return []
    soup = BeautifulSoup(html, "html.parser")
    found = _duckduckgo(soup) or _bing(soup) or _google(soup)
    rows: list[dict] = []
    seen: set[str] = set()
    for href, title, snippet in found:
        url = _linkedin(href)
        name = _title(title)
        if url is None or not name or url in seen:
            continue
        seen.add(url)
        text = " ".join((snippet or "").split())
        rows.append(
            new_row(
                slug=slugify(name),
                name=name,
                domain=None,
                source_channel=SOURCE,
                source_url=url,
                description_raw=text or None,
                fetched_at=fetched_at,
            )
        )
    return rows


def _pick_engine(getter, query: str) -> str | None:
    for name, _template in ENGINES:
        try:
            html = getter(_search_url(name, query))
        except FetchError as exc:
            logger.warning("skip %s", exc)
            continue
        if _blocked(html):
            logger.warning("skip %s blocked", name)
            continue
        if parse_results(html, "probe"):
            return name
        logger.warning("skip %s no linkedin hit", name)


def _search_url(engine: str, query: str) -> str:
    text = query if "site:linkedin.com" in query else f"{query} site:linkedin.com"
    encoded = quote_plus(text)
    for name, template in ENGINES:
        if name == engine:
            return template.format(query=encoded)
    raise KeyError(engine)


def _duckduckgo(soup) -> list[tuple[str, str, str]]:
    rows = []
    for block in soup.select(".result"):
        anchor = block.select_one("a.result__a")
        if anchor is None or not anchor.get("href"):
            continue
        snippet = block.select_one(".result__snippet")
        rows.append((anchor["href"], anchor.get_text(" ", strip=True), snippet.get_text(" ", strip=True) if snippet else ""))
    return rows


def _bing(soup) -> list[tuple[str, str, str]]:
    rows = []
    for block in soup.select("li.b_algo"):
        anchor = block.select_one("h2 a")
        if anchor is None or not anchor.get("href"):
            continue
        snippet = block.select_one(".b_caption p") or block.select_one("p")
        rows.append((anchor["href"], anchor.get_text(" ", strip=True), snippet.get_text(" ", strip=True) if snippet else ""))
    return rows


def _google(soup) -> list[tuple[str, str, str]]:
    rows = []
    for anchor in soup.select("a"):
        href = anchor.get("href") or ""
        if "linkedin.com" not in href and "url?q=" not in href:
            continue
        parent = anchor.find_parent("div")
        snippet = ""
        if parent is not None:
            snippet = parent.get_text(" ", strip=True)
            title = anchor.get_text(" ", strip=True)
            if snippet.startswith(title):
                snippet = snippet[len(title) :].strip()
        rows.append((href, anchor.get_text(" ", strip=True), snippet))
    return rows


def _linkedin(href: str) -> str | None:
    raw = _unwrap(href)
    if not raw:
        return None
    parts = urlsplit(raw)
    host = (parts.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if host != "linkedin.com" and not host.endswith(".linkedin.com"):
        return None
    path = parts.path or ""
    if not any(token in path for token in _PATHS):
        return None
    shown = host if host != "linkedin.com" else "www.linkedin.com"
    return urlunsplit(("https", shown, path.rstrip("/"), "", ""))


def _unwrap(href: str) -> str:
    text = unquote((href or "").strip())
    if text.startswith("//"):
        text = "https:" + text
    parts = urlsplit(text)
    query = parse_qs(parts.query)
    if "uddg" in query:
        return query["uddg"][0]
    if "q" in query and "linkedin.com" in query["q"][0]:
        return query["q"][0]
    marker = "u=a1"
    if marker in text:
        token = text.split(marker, 1)[1].split("&", 1)[0]
        pad = "=" * ((4 - len(token) % 4) % 4)
        try:
            return base64.b64decode(token + pad).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return text
    return text


def _title(title: str) -> str:
    text = " ".join((title or "").split())
    marker = "| LinkedIn"
    if text.lower().endswith(marker.lower()):
        text = text[: -len(marker)].rstrip(" |")
    return text.strip()


def _blocked(html: str) -> bool:
    text = html.lower()
    return any(
        token in text
        for token in (
            "bots use duckduckgo",
            "complete the following challenge",
            "trouble accessing google",
            "probleme beim zugriff auf die google suche",
            "unusual traffic",
            "before you continue to google",
            "consent.google.com",
            "g-recaptcha",
        )
    )
