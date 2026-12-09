"""de:hub regional member and portfolio pages.

Each key in TARGETS is one public page that names companies. A dead URL
is logged and the other pages still run. ``collect(limit)`` takes at
most ``limit`` rows from each target and stops at 400 rows for the run.
The first page of every reachable target is fetched before any target's
second page.

Pure marketing pages are not targets: program pitches, membership
forms, and partner-logo walls whose images have no company name. A
listing that only links to same-site company profiles is followed, and
the profile page is the ``source_url``.

Checked 2026-12-09:

- Logistics Hamburg publishes startup logos, with the name in the image
  alt, at https://www.digitalhub.hamburg/community.
- Chemistry & Health (5-HT) names ecosystem companies at
  https://www.5-ht.com/oekosystem.
- AgriFood Seedhouse lists startups at
  https://www.seedhouse.de/de/growing-startups. The website and the
  description are on each /growing-startups/<slug> profile.
- Renewable Energy GATEWAY49 names alumni teams, with a short
  description and no outbound site, at https://gateway49.com/alumni/.
- Health Medical Valley names members at
  https://www.medical-valley-emn.de/ueber-uns/mitglieder-partner/.
  Those headings do not link out, so domain stays null.
- MediaTech Potsdam names portfolio companies and links to their sites
  at https://mth-potsdam.de/startup-portfolio/.

Skipped: de:hub's own hub essays are marketing. MotionLab's startup
page is a pitch and the member directory needs JavaScript. InsurLab
Germany answers with a Cloudflare challenge. Zollhof returns an empty
shell. TechQuartier's community HTML names no company. CODE_n's
membership page and digihub's program page are pitches. The Smart
Infrastructure Hub does not list companies. Jena's member logos mostly
have an empty alt. Dortmund's community headings are product slogans;
the company name sits in a contact tab.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from urllib.parse import urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

from pipeline.collect import FetchError, fetch as default_fetch, new_row, slugify

logger = logging.getLogger(__name__)

SOURCE = "dehub"
MAX_ROWS = 400
TARGETS = {
    "logistics-hamburg": "https://www.digitalhub.hamburg/community",
    "chemistry-health": "https://www.5-ht.com/oekosystem",
    "agrifood-seedhouse": "https://www.seedhouse.de/de/growing-startups",
    "renewable-luebeck": "https://gateway49.com/alumni/",
    "health-erlangen": "https://www.medical-valley-emn.de/ueber-uns/mitglieder-partner/",
    "mediatech-potsdam": "https://mth-potsdam.de/startup-portfolio/",
}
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
    "calendly.com",
    "eepurl.com",
    "lnkd.in",
    "google.com",
    "forms.office.com",
    "office.com",
    "microsoft.com",
    "wixstatic.com",
    "parastorage.com",
}
_GOV_SUFFIXES = (
    "baden-wuerttemberg.de",
    "rlp.de",
    "bund.de",
    "bayern.de",
    "nrw.de",
    "sachsen.de",
    "thueringen.de",
)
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
    "start-ups",
    "community",
    "about",
    "team",
    "early stage",
    "later stage",
    "excellence track",
    "share this page",
    "newsletteranmeldung",
}
_PROFILE_SKIP = {
    "news",
    "blog",
    "kontakt",
    "contact",
    "about",
    "feed",
    "impressum",
    "datenschutz",
}
_SUFFIX = re.compile(
    r"\b(gmbh|ag|ug|inc|ltd|labs|lab|se|kg|gbr|ohg|e\.?\s?k\.?|bv|oy|ab)\b",
    re.I,
)
_CLASS_TITLE = re.compile(r"(?:^|[\s_-])title(?:$|[\s_-])")
_CLASS_TEXT = re.compile(r"(?:^|[\s_-])text(?:$|[\s_-])")


def collect(limit: int, fetch=None, now: str | None = None) -> list[dict]:
    """Collect up to ``limit`` rows from each target, and at most ``MAX_ROWS`` overall.

    Pages are visited round-robin: every reachable target's first page is
    fetched before any target's second page. A listing with no outbound
    company link is followed into its company profiles.
    """
    getter = fetch or default_fetch
    stamp = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    per_target = limit if limit > 0 else 0
    rows: list[dict] = []
    seen: set[str] = set()
    cursors = [
        {"key": key, "root": url, "pending": [url], "taken": 0, "seen_urls": set()}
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
            found = parse_listing(html, url, stamp)
            if not found and url.rstrip("/") == cursor["root"].rstrip("/"):
                for link in profile_links(html, url):
                    if link not in cursor["seen_urls"]:
                        cursor["pending"].append(link)
                continue
            for row in found:
                if cursor["taken"] >= per_target or len(rows) >= MAX_ROWS:
                    break
                key = row["name"].casefold()
                if key in seen:
                    continue
                seen.add(key)
                rows.append(row)
                cursor["taken"] += 1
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
                description_raw=_clean_desc(description or "", cleaned),
                fetched_at=fetched_at,
            )
        )

    for anchor in soup.find_all("a", href=True):
        if _in_chrome(anchor):
            continue
        title = _titled(anchor)
        domain = _host(anchor["href"], page_host)
        if title and domain:
            add(title, domain, _class_text(anchor))

    for anchor in soup.find_all("a", href=True):
        if _in_chrome(anchor):
            continue
        domain = _host(anchor["href"], page_host)
        name = _anchor_name(anchor)
        if domain and name:
            add(name, domain, None)

    for heading in soup.find_all(["h2", "h3", "h4"]):
        name = " ".join(heading.get_text(" ", strip=True).split())
        description = _heading_blurb(heading, name)
        if not _heading_name(heading.name, name, description):
            continue
        container = heading.parent or heading
        add(name, _first_host(container, page_host), description)

    if not rows:
        profile = _profile(soup, page_host)
        if profile is not None:
            add(*profile)
    return rows


def profile_links(html: str, page_url: str) -> list[str]:
    """Same-site company profiles linked one level under ``page_url``."""
    soup = BeautifulSoup(html, "html.parser")
    base = urlsplit(page_url)
    base_host = _bare(base.hostname or "")
    prefix = base.path.rstrip("/") + "/"
    found: list[str] = []
    seen: set[str] = set()
    for anchor in soup.find_all("a", href=True):
        full = urljoin(page_url, anchor["href"].split("#", 1)[0])
        parts = urlsplit(full)
        if _bare(parts.hostname or "") != base_host:
            continue
        path = parts.path
        if not path.startswith(prefix):
            continue
        rest = path[len(prefix) :].strip("/")
        if not rest or "/" in rest or "." in rest or rest.casefold() in _PROFILE_SKIP:
            continue
        url = urlunsplit((parts.scheme or base.scheme or "https", parts.netloc, path.rstrip("/"), "", ""))
        if url.rstrip("/") == page_url.rstrip("/") or url in seen:
            continue
        seen.add(url)
        found.append(url)
    return found


def _profile(soup, page_host: str) -> tuple[str, str, str | None] | None:
    headings = soup.find_all("h1")
    if len(headings) != 1:
        return None
    name = " ".join(headings[0].get_text(" ", strip=True).split())
    if not _usable_name(name) or len(name) > 80:
        return None
    domain = None
    for anchor in soup.find_all("a", href=True):
        if not _is_site_link(anchor.get_text(" ", strip=True)):
            continue
        domain = _host(anchor["href"], page_host)
        if domain:
            break
    if not domain:
        return None
    paragraph = None
    for candidate in headings[0].find_all_next("p"):
        if len(" ".join(candidate.get_text(" ", strip=True).split())) >= 40:
            paragraph = candidate
            break
    description = _clean_desc(paragraph.get_text(" ", strip=True), name) if paragraph else None
    return name, domain, description


def _titled(anchor) -> str | None:
    for el in anchor.find_all(class_=True):
        classes = " ".join(el.get("class", [])).lower()
        if "subtitle" in classes or not _CLASS_TITLE.search(classes):
            continue
        text = " ".join(el.get_text(" ", strip=True).split())
        if _usable_name(text) and len(text) <= 80:
            return text
    return None


def _class_text(anchor) -> str | None:
    for el in anchor.find_all(class_=True):
        classes = " ".join(el.get("class", [])).lower()
        if not _CLASS_TEXT.search(classes):
            continue
        text = " ".join(el.get_text(" ", strip=True).split())
        if text:
            return text
    return None


def _anchor_name(anchor) -> str | None:
    if _titled(anchor):
        return None
    title = " ".join((anchor.get("title") or "").split())
    if _usable_name(title) and len(title) <= 80 and not _looks_like_url(title):
        return title
    image = anchor.find("img")
    alt = " ".join((image.get("alt") or "").split()) if image is not None else ""
    if (
        _usable_name(alt)
        and len(alt) <= 80
        and "logo" not in alt.casefold()
        and "_" not in alt
        and not _looks_like_url(alt)
    ):
        return alt
    text = " ".join(anchor.get_text(" ", strip=True).split())
    if (
        _usable_name(text)
        and len(text) <= 80
        and not _looks_like_url(text)
        and not _is_site_link(text)
    ):
        return text
    return None


def _heading_name(tag: str, name: str, description: str | None) -> bool:
    if not _usable_name(name) or len(name) > 90:
        return False
    if _SUFFIX.search(name):
        return True
    if tag == "h2" or not description:
        return False
    return len(name) <= 40 and len(name.split()) <= 4


def _heading_blurb(heading, name: str) -> str | None:
    sibling = heading.find_next_sibling()
    if sibling is None or sibling.name != "p":
        return None
    return _clean_desc(sibling.get_text(" ", strip=True), name)


def _clean_desc(text: str, name: str) -> str | None:
    cleaned = " ".join(text.split())
    if cleaned.lower().startswith(name.lower()):
        rest = cleaned[len(name) :].lstrip(" -|:")
        if rest[:1].isupper():
            cleaned = rest
    if not cleaned or cleaned.casefold() == name.casefold() or len(cleaned) > 500:
        return None
    return cleaned


def _is_site_link(text: str) -> bool:
    folded = " ".join(text.split()).casefold()
    if any(word in folded for word in ("website", "webseite", "homepage")):
        return True
    return folded.startswith(("zur ", "zum ", "zu ", "visit ", "to "))


def _in_chrome(node) -> bool:
    while node is not None:
        if getattr(node, "name", None) in {"nav", "header", "footer"}:
            return True
        classes = " ".join(node.get("class", [])).lower() if hasattr(node, "get") else ""
        if re.search(r"(?:^|[\s_-])(nav|menu|footer|header)(?:$|[\s_-])", classes) or any(
            token in classes for token in ("nav-", "footer", "menu")
        ):
            return True
        node = getattr(node, "parent", None)
    return False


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
        or any(host.endswith("." + item) or host == item for item in _IGNORE_HOSTS)
        or any(host == suffix or host.endswith("." + suffix) for suffix in _GOV_SUFFIXES)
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
    if len(name) < 2 or name.endswith(":"):
        return False
    folded = name.casefold()
    if folded in _SKIP_NAMES:
        return False
    if any(token in folded for token in ("ministerium", "initiative ", "newsletter", "folgen sie")):
        return False
    if "." in name and " " not in name:
        return False
    return any(ch.isalpha() for ch in name)


def _looks_like_url(text: str) -> bool:
    folded = text.casefold()
    return folded.startswith("http") or folded.startswith("www.") or "://" in folded
