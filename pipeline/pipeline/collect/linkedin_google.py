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

Automated engines are best-effort only, in this order: Mojeek
(https://www.mojeek.com/search?q=), then Bing RSS
(https://www.bing.com/search?q=&format=rss&count=30). The first one
that returns a kept LinkedIn hit is used for the rest of the run. As
of 2026-12-09 both return near-zero LinkedIn hits, so this source is
manual by default.

Manual rows use source_channel ``linkedin_manual`` and are one JSON
object per line in ``data/candidates.jsonl``. ``domain`` is null and
``slug_candidate`` is true: the slug is the person or company named in
the post, not a confirmed company domain.
"""

from __future__ import annotations

import base64
import json
import logging
import re
from datetime import datetime, timezone
from urllib.parse import parse_qs, quote_plus, unquote, urlsplit, urlunsplit

from bs4 import BeautifulSoup

from pipeline.collect import FetchError, fetch as default_fetch, new_row, slugify

logger = logging.getLogger(__name__)

SOURCE = "linkedin_google"
MANUAL_SOURCE = "linkedin_manual"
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
    ("mojeek", "https://www.mojeek.com/search?q={query}"),
    ("bing-rss", "https://www.bing.com/search?q={query}&format=rss&count=30"),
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
    found = _bing_rss(html) or _mojeek(soup) or _bing(soup) or _duckduckgo(soup) or _google(soup)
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


def manual_row(name: str, source_url: str, description_raw: str, fetched_at: str) -> dict:
    """One sparse manual line. ``slug_candidate`` marks an unconfirmed slug."""
    cleaned = " ".join(name.split())
    text = " ".join(description_raw.split())
    return {
        "slug": slugify(cleaned),
        "name": cleaned,
        "domain": None,
        "source_channel": MANUAL_SOURCE,
        "source_url": source_url.strip(),
        "description_raw": text,
        "fetched_at": fetched_at,
        "slug_candidate": True,
    }


def validate_manual(row: dict) -> list[str]:
    """Problems with a linkedin_manual line. An empty list means the line is valid."""
    problems: list[str] = []
    required = (
        "slug",
        "name",
        "domain",
        "source_channel",
        "source_url",
        "description_raw",
        "fetched_at",
        "slug_candidate",
    )
    for key in required:
        if key not in row:
            problems.append(f"missing {key}")
    if problems:
        return problems
    name = row["name"] if isinstance(row["name"], str) else ""
    if not name.strip():
        problems.append("name")
    elif row["slug"] != slugify(name):
        problems.append("slug")
    if row["domain"] is not None:
        problems.append("domain")
    if row["source_channel"] != MANUAL_SOURCE:
        problems.append("source_channel")
    if _linkedin(str(row["source_url"] or "")) is None:
        problems.append("source_url")
    description = row["description_raw"]
    if not isinstance(description, str) or not description.strip() or description != " ".join(description.split()):
        problems.append("description_raw")
    fetched = row["fetched_at"]
    if not isinstance(fetched, str) or "T" not in fetched:
        problems.append("fetched_at")
    if row["slug_candidate"] is not True:
        problems.append("slug_candidate")
    return problems


def append_manual(rows: list[dict], path) -> None:
    """Append validated manual rows, one JSON object per line."""
    problems = [f"{index}: {problem}" for index, row in enumerate(rows) for problem in validate_manual(row)]
    if problems:
        raise ValueError("; ".join(problems))
    from pathlib import Path

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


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


def _mojeek(soup) -> list[tuple[str, str, str]]:
    rows = []
    for block in soup.select("ul.results-standard li"):
        anchor = block.select_one("h2 a") or block.select_one("a")
        if anchor is None or not anchor.get("href"):
            continue
        snippet = block.select_one("p")
        rows.append((anchor["href"], anchor.get_text(" ", strip=True), snippet.get_text(" ", strip=True) if snippet else ""))
    return rows


_RSS_ITEM = re.compile(r"<item\b[^>]*>(.*?)</item>", re.IGNORECASE | re.DOTALL)
_RSS_FIELD = re.compile(r"<(title|link|description)\b[^>]*>(.*?)</\1>", re.IGNORECASE | re.DOTALL)


def _bing_rss(html: str) -> list[tuple[str, str, str]]:
    """Read RSS items from the raw feed. An HTML parser treats link as empty."""
    rows = []
    for block in _RSS_ITEM.findall(html):
        fields = {name.lower(): _rss_text(value) for name, value in _RSS_FIELD.findall(block)}
        link = fields.get("link", "")
        if not link:
            continue
        rows.append((link, fields.get("title", ""), fields.get("description", "")))
    return rows


def _rss_text(value: str) -> str:
    text = re.sub(r"<!\[CDATA\[(.*?)\]\]>", r"\1", value, flags=re.DOTALL).strip()
    if text.startswith(("http://", "https://")):
        return text
    return BeautifulSoup(text, "html.parser").get_text(" ", strip=True)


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
