"""Accelerator cohort and portfolio listings.

Each key in TARGETS is one public page. A dead URL is logged and the
other pages still run. ``collect(limit)`` takes at most ``limit`` rows
from each target and at most 400 rows for the run. The first page of
every reachable target is fetched before any target's second page.

Routes that worked:

- APX: the homepage slider on https://apx.vc/. The portfolio app at
  apx.network returns 400, and the portfolio sitemap URLs 404, so the
  companies there have no outbound site.
- Entrepreneur First Berlin: tiles are read from the public load-more
  response, which is an endpoint and is never stored. Each row is cited
  from https://www.joinef.com/companies/<slug>/ when that page exists,
  and from the Berlin portfolio page
  https://www.joinef.com/portfolio/?filter-location=berlin when it 404s.
  The tiles do not link to the company's own site, so domain stays null.
  Enrichment resolves those domains by name.
- Antler Berlin: the server-rendered portfolio at
  https://www.antler.co/portfolio. Its sitemap 404s. The Berlin program
  is the set of cards whose country is Germany.
- Techstars Berlin: /portfolio is a JS shell with no company rows. The
  sitemap's Berlin class announcements are the pages that name the
  companies and link to their sites.
- SpinLab Leipzig: /startups is a HubSpot shell. The sitemap's
  /portfolio/{slug} pages name each company and link to its site.
- Merantix: the portfolio table at
  https://www.merantix-capital.com/portfolio.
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

SOURCE = "accelerator"
MAX_ROWS = 400
TARGETS = {
    "apx": "https://apx.vc/",
    "entrepreneur-first-berlin": "https://www.joinef.com/portfolio/",
    "antler-berlin": "https://www.antler.co/portfolio",
    "techstars-berlin": "https://www.techstars.com/portfolio",
    "spinlab": "https://www.spinlab.co/startups",
    "merantix": "https://www.merantix-capital.com/portfolio",
}
_PLACE = {
    "entrepreneur-first-berlin": "Berlin",
    "antler-berlin": "Germany",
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
    "techstars.org",
    "brandfolder.com",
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
    "apply",
    "site",
}
_EF_AJAX = "https://www.joinef.com/wp-admin/admin-ajax.php"
EF_BERLIN = "https://www.joinef.com/portfolio/?filter-location=berlin"


def collect(limit: int, fetch=None, now: str | None = None) -> list[dict]:
    """Collect up to ``limit`` rows from each target, and at most ``MAX_ROWS`` overall."""
    getter = fetch or default_fetch
    stamp = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    per_target = limit if limit > 0 else 0
    rows: list[dict] = []
    seen: set[str] = set()
    cursors = [
        {"key": key, "root": url, "pending": [{"url": url}], "taken": 0, "seen": set()}
        for key, url in TARGETS.items()
    ]
    while len(rows) < MAX_ROWS and any(c["pending"] and c["taken"] < per_target for c in cursors):
        for cursor in cursors:
            if len(rows) >= MAX_ROWS or not cursor["pending"] or cursor["taken"] >= per_target:
                continue
            item = cursor["pending"].pop(0)
            url = item["url"]
            token = url if not item.get("data") else f"{url}?page={item['data'].get('page')}"
            if token in cursor["seen"]:
                continue
            cursor["seen"].add(token)
            try:
                html = _load(getter, url, item.get("data"))
            except FetchError as exc:
                logger.warning("skip %s", exc)
                continue
            locs = _sitemap_locs(html, url, cursor["key"])
            if locs is not None:
                cursor["pending"] = [{"url": loc} for loc in locs if loc not in cursor["seen"]] + cursor["pending"]
                continue
            found, parsed = parse_listing(html, url, stamp, place=_PLACE.get(cursor["key"]))
            root = url == cursor["root"]
            if root and not found:
                sitemap = _sitemap_url(url)
                if sitemap and sitemap not in cursor["seen"]:
                    cursor["pending"].insert(0, {"url": sitemap})
                continue
            for row in parsed:
                if cursor["taken"] >= per_target or len(rows) >= MAX_ROWS:
                    break
                key = row["name"].casefold()
                if key in seen:
                    continue
                seen.add(key)
                if cursor["key"] == "entrepreneur-first-berlin":
                    _cite_ef(getter, row)
                else:
                    row.pop("_company_slug", None)
                rows.append(row)
                cursor["taken"] += 1
            if cursor["taken"] >= per_target or len(rows) >= MAX_ROWS:
                continue
            nxt = _ef_next(html, cursor) if cursor["key"] == "entrepreneur-first-berlin" else None
            if nxt is None:
                nxt_url = _next_link(html, url)
                nxt = {"url": nxt_url} if nxt_url and nxt_url not in cursor["seen"] else None
            if nxt is not None:
                cursor["pending"].insert(0, nxt)
    for cursor in cursors:
        logger.warning("%s %s", cursor["key"], cursor["taken"])
    return rows


def parse_listing(
    html: str, page_url: str, fetched_at: str, *, place: str | None = None
) -> tuple[bool, list[dict]]:
    soup = BeautifulSoup(html, "html.parser")
    page_host = _bare(urlsplit(page_url).hostname or "")
    cards = _cards(soup, page_host, page_url, fetched_at, place)
    if cards is not None:
        return True, cards
    profile = _profile(soup, page_host, page_url, fetched_at)
    if profile is not None and (_company_path(page_url) or profile[0]["domain"]):
        return True, profile
    if _company_path(page_url):
        return True, []
    return False, _generic(soup, page_host, page_url, fetched_at)


def _company_path(page_url: str) -> bool:
    parts = [part for part in urlsplit(page_url).path.split("/") if part]
    return len(parts) == 2 and parts[0] == "portfolio"


def _cards(soup, page_host: str, page_url: str, fetched_at: str, place: str | None):
    tiles = soup.select("div.tile--company")
    if tiles:
        return _kept(_tile(node, page_host, page_url, fetched_at) for node in tiles if _place_ok(node, place))
    articles = soup.select("article.company_wrap, [data-filter-item]")
    if articles:
        return _kept(_article(node, page_host, page_url, fetched_at) for node in articles if _place_ok(node, place))
    named = soup.select("[data-companyname]")
    if named:
        return _kept(_named(node, page_url, fetched_at) for node in named)
    table = [
        node
        for node in soup.select(".portfolio_table_list > div")
        if node.select_one("a.portfolio_table_link")
    ]
    if table:
        return _kept(_table_row(node, page_host, page_url, fetched_at) for node in table)
    return None


def _kept(rows) -> list[dict]:
    return [row for row in rows if row]


def _tile(node, page_host: str, page_url: str, fetched_at: str) -> dict | None:
    heading = node.select_one("h4.tile__name") or node.select_one("[data-companyname]")
    name = " ".join(heading.get_text(" ", strip=True).split()) if heading else ""
    desc = node.select_one(".tile__description")
    row = _row(
        name,
        _first_host(node, page_host),
        _text(desc) if desc else None,
        page_url,
        fetched_at,
    )
    slug_node = node.select_one("[data-companyslug]")
    if row is not None and slug_node is not None and slug_node.get("data-companyslug"):
        row["_company_slug"] = slug_node["data-companyslug"].strip()
    return row


def _cite_ef(getter, row: dict) -> None:
    slug = (row.pop("_company_slug", None) or slugify(row["name"])).strip("/")
    page = f"https://www.joinef.com/companies/{slug}/"
    try:
        _load(getter, page, None)
    except FetchError as exc:
        logger.warning("skip %s", exc)
        page = EF_BERLIN
    row["source_url"] = page


def _article(node, page_host: str, page_url: str, fetched_at: str) -> dict | None:
    heading = node.find(["h2", "h3", "h4"])
    name = " ".join(heading.get_text(" ", strip=True).split()) if heading else ""
    if not name:
        name = node.get("data-ph-capture-attribute-company") or ""
    blurb = node.find("p")
    return _row(name, _first_host(node, page_host), _text(blurb) if blurb else None, page_url, fetched_at)


def _named(node, page_url: str, fetched_at: str) -> dict | None:
    name = " ".join(node.get_text(" ", strip=True).split())
    para = node.find_next("p")
    return _row(name, None, _text(para) if para else None, page_url, fetched_at)


def _table_row(node, page_host: str, page_url: str, fetched_at: str) -> dict | None:
    link = node.select_one("a.portfolio_table_link")
    name = " ".join(link.get_text(" ", strip=True).split()) if link else ""
    desc = None
    for cell in node.select("[fs-cmssort-field]"):
        if cell.find("a"):
            continue
        text = " ".join(cell.get_text(" ", strip=True).split())
        if len(text) > 20:
            desc = text
            break
    return _row(name, _host(link.get("href") if link else "", page_host), desc, page_url, fetched_at)


def _profile(soup, page_host: str, page_url: str, fetched_at: str) -> list[dict] | None:
    heading = soup.find("h1")
    if heading is None:
        return None
    name = " ".join(heading.get_text(" ", strip=True).split())
    if not _usable_name(name) or len(name.split()) > 6:
        return None
    domain = None
    for anchor in soup.find_all("a", href=True):
        label = " ".join(anchor.get_text(" ", strip=True).split()).casefold()
        if "website" not in label and "visit" not in label:
            continue
        domain = _host(anchor["href"], page_host)
        if domain:
            break
    if not domain:
        return None
    desc = None
    for para in soup.find_all("p"):
        text = " ".join(para.get_text(" ", strip=True).split())
        if len(text) > 40 and text.casefold() != name.casefold():
            desc = text[:500]
            break
    row = _row(name, domain, desc, page_url, fetched_at)
    return [row] if row else None


def _generic(soup, page_host: str, page_url: str, fetched_at: str) -> list[dict]:
    rows: list[dict] = []
    seen: set[str] = set()
    for anchor in soup.find_all("a", href=True):
        domain = _host(anchor["href"], page_host)
        name = " ".join(anchor.get_text(" ", strip=True).split()) or (anchor.get("aria-label") or "")
        row = _row(name, domain, _aside(anchor.parent, name) if anchor.parent else None, page_url, fetched_at)
        if row is None or domain is None or row["name"].casefold() in seen:
            continue
        if "click here" in row["name"].casefold():
            continue
        seen.add(row["name"].casefold())
        rows.append(row)
    return rows


def _row(name: str, domain: str | None, description: str | None, page_url: str, fetched_at: str) -> dict | None:
    cleaned = " ".join((name or "").split())
    if not _usable_name(cleaned):
        return None
    if description and (description.casefold() == cleaned.casefold() or len(description) > 500):
        description = description[:500] if description and description.casefold() != cleaned.casefold() else None
    return new_row(
        slug=slugify(cleaned),
        name=cleaned,
        domain=domain,
        source_channel=SOURCE,
        source_url=page_url,
        description_raw=description,
        fetched_at=fetched_at,
    )


def _place_ok(node, place: str | None) -> bool:
    if not place:
        return True
    loc = node.select_one("a.locationtag")
    if loc is not None:
        return loc.get_text(strip=True).casefold() == place.casefold()
    country = node.get("data-filter-country")
    if isinstance(country, str) and country:
        return country.casefold() == place.casefold()
    return place.casefold() in node.get_text(" ", strip=True).casefold()


def _ef_next(html: str, cursor: dict) -> dict | None:
    if "tile--company" not in html and cursor.get("ef_page", 1) > 1:
        return None
    if "var php_variables" in html and "ef_query" not in cursor:
        match = re.search(r"var php_variables = (\{.*?\});", html)
        if match:
            try:
                cursor["ef_query"] = json.loads(match.group(1))["posts"]
            except (json.JSONDecodeError, KeyError):
                return None
    query = cursor.get("ef_query")
    page = cursor.get("ef_page", 1) + 1
    if not query or page > 20:
        return None
    cursor["ef_page"] = page
    return {
        "url": _EF_AJAX,
        "data": {"action": "loadmore", "query": query, "page": str(page), "format": "row"},
    }


def _sitemap_url(page_url: str) -> str | None:
    parts = urlsplit(page_url)
    if not parts.scheme or not parts.hostname:
        return None
    return f"{parts.scheme}://{parts.hostname}/sitemap.xml"


def _sitemap_locs(body: str, page_url: str, key: str) -> list[str] | None:
    head = body.lstrip()[:800]
    if "<urlset" not in head and "<sitemapindex" not in head:
        return None
    locs: list[str] = []
    seen: set[str] = set()
    for loc in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", body):
        if loc.rstrip("/") == page_url.rstrip("/") or loc in seen:
            continue
        path = urlsplit(loc).path
        if loc.endswith(".xml"):
            kept = True
        else:
            kept = _keep_loc(key, path.lower())
        if not kept:
            continue
        seen.add(loc)
        locs.append(loc)
    return locs


def _keep_loc(key: str, path: str) -> bool:
    if key == "spinlab":
        parts = [part for part in path.split("/") if part]
        return len(parts) == 2 and parts[0] == "portfolio"
    if key == "techstars-berlin":
        return "berlin" in path and "class-of" in path
    return not any(token in path for token in ("/news/", "/press/", "/blog/", "/tag/"))


def _next_link(html: str, base: str) -> str | None:
    soup = BeautifulSoup(html, "html.parser")
    anchor = soup.find("a", attrs={"rel": "next"}) or soup.select_one("a.next")
    if anchor is None or not anchor.get("href"):
        return None
    return urljoin(base, anchor["href"])


def _first_host(container, page_host: str) -> str | None:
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
    if len(name) < 3 or name.endswith(":") or "click here" in name.casefold():
        return False
    return name.casefold() not in _SKIP_NAMES and any(ch.isalpha() for ch in name)


def _text(node) -> str | None:
    text = " ".join(node.get_text(" ", strip=True).split())
    return text or None


def _aside(parent, name: str) -> str | None:
    if parent is None:
        return None
    text = " ".join(parent.get_text(" ", strip=True).split())
    if text.lower().startswith(name.lower()):
        text = text[len(name) :].strip(" -|")
    if not text or text.casefold() == name.casefold() or len(text) > 500:
        return None
    return text


def _load(getter, url: str, data: dict | None):
    if data is None:
        return getter(url)
    return getter(url, data=data)
