"""University spin-off and transfer listings.

Each key in TARGETS is one public page. A dead URL is logged and the
other pages still run. ``collect(limit)`` takes at most ``limit`` rows
from each target and stops at 400 rows for the run. The first page of
every reachable target is fetched before any target's second page.
Listed companies are often years old; they are not filtered, so
founded_too_early can reject them later.

Max Planck Innovation publishes the spin-off list as outbound links.
Fraunhofer Venture's own portfolio page does not. The investment-hub
lookbook, linked from that page, is the listing that names the ventures.

dfki.de returns 403 at the edge even with a browser user agent, so it
is not a target. ELLIS is read from its sitemap. Paths containing
/news/ or /press/ are skipped, and the remaining pages are parsed like
any other listing.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from pipeline.collect import FetchError, fetch as default_fetch, new_row, slugify

logger = logging.getLogger(__name__)

SOURCE = "university"
MAX_ROWS = 400
TARGETS = {
    "max-planck-innovation": "https://max-planck-innovation.de/ausgründung/innovative-ausgründungen.html",
    "fraunhofer-venture": "https://fraunhoferinvestmenthub.de/start-ups/",
    "unternehmertum": "https://www.unternehmertum.de/angebot/startups-scaleups/",
    "ellis": "https://ellis.eu/sitemap.xml",
    "mcml": "https://mcml.ai/transfer/entrepreneurship/",
    "tuebingen-ai": "https://transfer.tuebingen.ai/",
    "bifold": "https://www.bifold.berlin/impact-transfer",
    "kit": "https://www.kit-forge.de/en/startups/portfolio/",
    "rwth": "https://www.rwth-aachen.de/cms/root/transfer/~bpgfbi/Gruendungsunterstuetzung/lidx/1/",
}
_IGNORE_HOSTS = {
    "linkedin.com",
    "facebook.com",
    "instagram.com",
    "twitter.com",
    "x.com",
    "youtube.com",
    "youtu.be",
    "bsky.app",
}
_SKIP_NAMES = {
    "home",
    "english",
    "deutsch",
    "german",
    "mehr",
    "more",
    "download",
    "website",
    "webseite",
    "homepage",
    "next",
    "weiter",
    "zurück",
    "login",
    "menu",
    "navigation",
    "news",
    "events",
    "kontakt",
    "contact",
    "impressum",
    "datenschutz",
    "linkedin",
    "portfolio",
    "startups",
    "transfer",
}
_SUFFIX = re.compile(r"\b(gmbh|ag|ug|inc|ltd|labs|lab|se|kg|gbr|bv|oy|ab)\b", re.I)


def collect(limit: int, fetch=None, now: str | None = None) -> list[dict]:
    """Collect up to ``limit`` rows from each target, and at most ``MAX_ROWS`` overall.

    Pages are visited round-robin: every reachable target's first page is
    fetched before any target's second page.
    """
    getter = fetch or default_fetch
    stamp = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    per_target = limit if limit > 0 else 0
    rows: list[dict] = []
    seen: set[str] = set()
    cursors = [
        {"key": key, "pending": [url], "taken": 0, "seen_urls": set()}
        for key, url in TARGETS.items()
    ]
    while len(rows) < MAX_ROWS and any(c["pending"] and c["taken"] < per_target for c in cursors):
        for cursor in cursors:
            if len(rows) >= MAX_ROWS:
                break
            if not cursor["pending"] or cursor["taken"] >= per_target:
                continue
            url = cursor["pending"].pop(0)
            if url in cursor["seen_urls"]:
                continue
            cursor["seen_urls"].add(url)
            try:
                html = getter(url)
            except FetchError as exc:
                logger.warning("skip %s", exc)
                continue
            locs = _sitemap_locs(html, url)
            if locs is not None:
                cursor["pending"] = [loc for loc in locs if loc not in cursor["seen_urls"]] + cursor["pending"]
                continue
            for row in parse_listing(html, url, stamp):
                if cursor["taken"] >= per_target or len(rows) >= MAX_ROWS:
                    break
                key = row["name"].casefold()
                if key in seen:
                    continue
                seen.add(key)
                rows.append(row)
                cursor["taken"] += 1
            if cursor["taken"] >= per_target or len(rows) >= MAX_ROWS:
                continue
            nxt = _next_link(html, url)
            if nxt and nxt not in cursor["seen_urls"]:
                cursor["pending"].insert(0, nxt)
    for cursor in cursors:
        logger.warning("%s %s", cursor["key"], cursor["taken"])
    return rows


def parse_listing(html: str, page_url: str, fetched_at: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    page_host = _bare(urlsplit(page_url).hostname or "")
    rows: list[dict] = []
    seen: set[str] = set()

    def add(name: str, domain: str | None, description: str | None) -> None:
        cleaned = " ".join(name.split())
        if not _usable_name(cleaned) or cleaned.casefold() in seen:
            return
        seen.add(cleaned.casefold())
        rows.append(
            new_row(
                slug=slugify(cleaned),
                name=cleaned,
                domain=domain,
                source_channel=SOURCE,
                source_url=page_url,
                description_raw=description,
                fetched_at=fetched_at,
            )
        )

    for anchor in soup.find_all("a", href=True):
        domain = _host(anchor["href"], page_host)
        name = " ".join(anchor.get_text(" ", strip=True).split())
        if domain is None or not _usable_name(name):
            continue
        add(name, domain, _aside(anchor.parent, name) if anchor.parent else None)

    for heading in soup.find_all(["h2", "h3", "h4"]):
        name = " ".join(heading.get_text(" ", strip=True).split())
        card = _card(heading)
        if not _usable_name(name):
            continue
        if card is None and not _SUFFIX.search(name):
            continue
        container = card or heading.parent or heading
        add(name, _first_host(container, page_host), _blurb(container, name))
    return rows


def _card(heading):
    node = heading
    for _ in range(6):
        node = getattr(node, "parent", None)
        if node is None:
            return None
        classes = " ".join(node.get("class") or [])
        if any(token in classes for token in ("lookbook", "startup", "spin-off", "spinoff", "portfolio", "card")):
            return node
        if node.name in {"article", "li"}:
            return node
    return None


def _blurb(container, name: str) -> str | None:
    node = None
    if hasattr(container, "select_one"):
        node = container.select_one(".lookbook__text, p")
    text = " ".join(node.get_text(" ", strip=True).split()) if node else ""
    if text.lower().startswith(name.lower()):
        text = text[len(name) :].strip(" -|")
    if not text or text.casefold() == name.casefold() or len(text) > 500:
        return None
    return text


def _aside(parent, name: str) -> str | None:
    if parent is None:
        return None
    text = " ".join(parent.get_text(" ", strip=True).split())
    if text.lower().startswith(name.lower()):
        text = text[len(name) :].strip(" -|")
    if not text or text.casefold() == name.casefold() or len(text) > 500:
        return None
    return text


def _first_host(container, page_host: str) -> str | None:
    if not hasattr(container, "find_all"):
        return None
    for anchor in container.find_all("a", href=True):
        host = _host(anchor["href"], page_host)
        if host:
            return host
    return None


def _host(href: str, page_host: str) -> str | None:
    raw = (href or "").strip()
    if not raw.lower().startswith("http"):
        return None
    host = _bare(urlsplit(raw).hostname or "")
    if (
        not host
        or host == page_host
        or _org(host) == _org(page_host)
        or host in _IGNORE_HOSTS
        or any(host.endswith("." + item) for item in _IGNORE_HOSTS)
    ):
        return None
    return host


def _org(host: str) -> str:
    parts = _bare(host).split(".")
    return parts[-2] if len(parts) >= 2 else parts[0]


def _bare(host: str) -> str:
    host = host.lower()
    return host[4:] if host.startswith("www.") else host


def _usable_name(name: str) -> bool:
    if len(name) < 3 or name.endswith(":"):
        return False
    return name.casefold() not in _SKIP_NAMES and any(ch.isalpha() for ch in name)


def _sitemap_locs(body: str, page_url: str) -> list[str] | None:
    head = body.lstrip()[:800]
    if "<urlset" not in head and "<sitemapindex" not in head:
        return None
    locs: list[str] = []
    seen: set[str] = set()
    for loc in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", body):
        path = urlsplit(loc).path
        if "/news/" in path or "/press/" in path:
            continue
        if loc.rstrip("/") == page_url.rstrip("/") or loc in seen:
            continue
        seen.add(loc)
        locs.append(loc)
    return locs


def _next_link(html: str, base: str) -> str | None:
    soup = BeautifulSoup(html, "html.parser")
    anchor = soup.find("a", attrs={"rel": "next"}) or soup.select_one("a.next")
    if anchor is None or not anchor.get("href"):
        return None
    return urljoin(base, anchor["href"])
