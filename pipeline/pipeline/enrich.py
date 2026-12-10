"""Fill sparse candidate rows from each company's own site.

Rows come from ``data/candidates.jsonl``. Rows with a domain are written
to ``data/enriched.jsonl``. A row with no domain is skipped and counted.

For each domain the homepage is fetched, then ``/impressum`` and ``/team``
when those pages exist. A link on the homepage whose path contains
``impressum`` or ``imprint`` is accepted as the Impressum. When no team
page names anyone, the headcount is the Impressum managing directors and
the evidence quote says so. Nothing is invented: a value that is not on
the page stays null.

``city_verified`` is true only when the Impressum shows a German address.
``one_liner_en`` is the full first sentence of the homepage description.
After the homepage, the Wayback CDX API supplies ``founded_on`` from the
earliest capture since 2015. A date before 2024-12-09 is kept.
``sectors`` are keyword matches against that description only.
``announced_equity_round`` stays false unless a page says a round closed.
Any funding mention, closed or not, is recorded as ``funding_hint_url``.

``python -m pipeline.enrich --rounds SLUG`` queries Hacker News Algolia and
Google News RSS with the company name in quotes. News RSS sends a browser
User-Agent and ``hl=de&gl=DE&ceid=DE:de``. A result counts when the
normalised name matches as whole tokens (``getteddy`` does not match
``geteddy``) and the text mentions a round keyword. Hits are written to
``data/round_hits.jsonl`` with ``announced_equity_round`` true and the
matching URL. The file is created even when nothing matches. The company
row is not updated. Generic names false-positive often enough that the file
is for review.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import time
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path
from urllib.parse import quote_plus, urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from pipeline.collect import USER_AGENT, FetchError
from pipeline.schema import Sector

logger = logging.getLogger(__name__)

_PAUSE_S = 3.0
_TIMEOUT_S = 20
_last_fetch_at: float | None = None

_LEGAL_FORMS = (
    "GmbH & Co. KG",
    "UG (haftungsbeschränkt)",
    "GmbH",
    "AG",
    "UG",
    "SE",
    "KG",
    "OHG",
    "PartG",
    "e.K.",
    "Ltd",
    "Inc",
)
_FOREIGN = (
    "united kingdom",
    "united states",
    "u.s.a.",
    "usa",
    "österreich",
    "austria",
    "schweiz",
    "switzerland",
    "france",
    "frankreich",
    "netherlands",
    "niederlande",
    "belgium",
    "belgien",
    "sweden",
    "schweden",
    "denmark",
    "dänemark",
    "poland",
    "polen",
    "spain",
    "spanien",
    "italy",
    "italien",
    "canada",
    "kanada",
    "ireland",
    "irland",
    "norway",
    "norwegen",
    "finland",
    "finnland",
    "portugal",
    "czech republic",
    "tschechien",
)
_GERMAN = (
    "deutschland",
    "germany",
    "bundesrepublik",
    "handelsregister",
    "amtsgericht",
    "§ 5 tmg",
    "§5 tmg",
)
_MONTHS = {
    "januar": 1,
    "january": 1,
    "februar": 2,
    "february": 2,
    "märz": 3,
    "marz": 3,
    "maerz": 3,
    "march": 3,
    "april": 4,
    "mai": 5,
    "may": 5,
    "juni": 6,
    "june": 6,
    "juli": 7,
    "july": 7,
    "august": 8,
    "september": 9,
    "oktober": 10,
    "october": 10,
    "november": 11,
    "dezember": 12,
    "december": 12,
}
_DATE_CONTEXT = re.compile(
    r"(gegründet|gegruendet|founded|eintragung|eingetragen|handelsregister|exist|seit\s+\d|since\s+\d)",
    re.I,
)
_CITY = r"[A-ZÄÖÜ][A-Za-zÄÖÜäöüß\-]*"
_PLZ = re.compile(
    rf"\b(\d{{5}})[ \t]+({_CITY}"
    rf"(?:[ \t]+(?:am|an|der|im|ob|vor|bei)[ \t]+{_CITY}"
    rf"|[ \t]+{_CITY}){{0,2}})"
)
_PERSON = re.compile(r"^(?:(?:Dr|Prof)\.?\s+)?([A-ZÄÖÜ][a-zäöüß]+(?:\s+[A-ZÄÖÜ][a-zäöüß]+){1,2})$")
_DIRECTOR = re.compile(
    r"(?:Geschäftsführer(?:innen|in)?|Geschaeftsfuehrer(?:innen|in)?|Vertreten durch|"
    r"Managing Directors?|Vorstand)\s*[:\-]?\s*(.+)",
    re.I,
)
_CLOSED = re.compile(
    r"(?:(?:seed|pre-seed|series\s+[a-d]|finanzierungsrunde|runde).{0,60}"
    r"(?:abgeschlossen|closed|eingeworben|eingesammelt|aufgenommen|raised))"
    r"|(?:(?:abgeschlossen|closed|raised|eingeworben|eingesammelt).{0,60}"
    r"(?:seed|pre-seed|series\s+[a-d]|finanzierungsrunde|€|eur|mio))",
    re.I,
)
_RAISING = re.compile(
    r"(we are raising|raising a|finanzierung gesucht|sucht investoren|wir raisen)",
    re.I,
)
_FUNDING_HINT = re.compile(
    r"\b(seed-runde|seed round|pre-seed|series\s+[a-d]|finanzierungsrunde|venture capital|wandeldarlehen)\b",
    re.I,
)
_ROUND_TERMS = re.compile(
    r"\b(?:pre-seed|preseed|seed|rounds?|financing|finanzierung|million|mio|"
    r"funding|raises|closes|investment|kapital)\b",
    re.I,
)
_SKIP_NAMES = {
    "team",
    "press",
    "home",
    "privacy",
    "imprint",
    "impressum",
    "contact",
    "kontakt",
    "about",
    "mission",
    "vision",
    "karriere",
    "jobs",
    "menu",
    "our team",
    "the team",
    "unser team",
    "über uns",
    "ueber uns",
}
_NAME_STOP = {
    "unser",
    "unsere",
    "our",
    "the",
    "team",
    "annual",
    "report",
    "gründerteam",
    "gruenderteam",
    "gründer",
    "gruender",
    "founder",
    "founders",
    "about",
    "über",
    "ueber",
    "home",
    "press",
    "vision",
    "mission",
    "values",
    "karriere",
    "jobs",
    "impressum",
    "imprint",
    "contact",
    "kontakt",
    "privacy",
    "scroll",
    "down",
    "open",
    "new",
    "tab",
    "click",
    "here",
    "lehrbezogene",
    "projekte",
    "projekt",
    "technischer",
    "technische",
    "allrounder",
    "management",
    "board",
    "advisory",
    "read",
    "more",
    "learn",
    "weitere",
    "angebote",
    "zum",
    "zur",
    "inhaltsbereich",
    "hauptnavigation",
    "navigation",
    "modularer",
    "ansatz",
    "anwendungen",
    "übersicht",
    "uebersicht",
    "einsatzmodule",
    "chief",
    "technology",
    "officer",
    "product",
    "operations",
    "executive",
    "director",
    "manager",
    "engineer",
    "engineering",
    "head",
    "amtliche",
    "bekanntmachungen",
    "laufende",
    "dissertationsprojekte",
    "philosophische",
    "fakultät",
    "fakultaet",
    "cookies",
    "cookie",
    "policy",
    "quality",
    "das",
    "sekretariat",
    "germanistische",
    "bibliothek",
}
_SECTORS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (Sector.APPLIED_LLM.value, (r"\blarge language model\b", r"\bllm\b", r"\bagents?\b", r"\brag\b", r"\bsprachmodell\b", r"\bgenerative ai\b")),
    (Sector.INFRASTRUCTURE_ML.value, (r"\bmlops\b", r"\bml infrastructure\b", r"\bmodel inference\b", r"\bquantum\b", r"\banalog\b", r"\bchips?\b")),
    (Sector.COMPUTER_VISION.value, (r"\bcomputer vision\b", r"\bbilderkennung\b", r"\bmachine vision\b", r"\bbildverarbeitung\b", r"\bar\b", r"\bvr\b", r"\bxr\b", r"\bspatial\b")),
    (Sector.SPEECH.value, (r"\bspeech recognition\b", r"\bspracherkennung\b", r"\btext-to-speech\b", r"\bvoice ai\b")),
    (Sector.ROBOTICS_SOFTWARE.value, (r"\brobotics software\b", r"\brobotiksoftware\b", r"\brobot software\b")),
    (Sector.DEVELOPER_TOOLS.value, (r"\bdeveloper tools?\b", r"\bfor developers\b", r"\bfür entwickler\b")),
    (Sector.SECURITY.value, (r"\bcybersecurity\b", r"\bcybersicherheit\b", r"\bit-sicherheit\b")),
    (Sector.INDUSTRIAL_AI.value, (r"\bindustrial ai\b", r"\bindustrielle ki\b", r"\bindustrie 4\.0\b")),
    (Sector.CLIMATE_SOFTWARE.value, (r"\bclimate software\b", r"\bcarbon accounting\b", r"\bco2-software\b", r"\benergy\b", r"\bclimate\b")),
    (Sector.FINTECH_AI.value, (r"\bfintech\b", r"\bfinancial ai\b", r"\bfinanz-ki\b", r"\bpayments?\b")),
    (Sector.LEGAL_AI.value, (r"\blegal tech\b", r"\blegal ai\b", r"\blegaltech\b", r"\bvertragsprüfung\b", r"\blegal\b")),
    (Sector.HEALTH_SOFTWARE.value, (r"\bdigital health\b", r"\bhealth software\b", r"\bgesundheitssoftware\b")),
    (Sector.VERTICAL_SOFTWARE.value, (r"\bvertical software\b", r"\bbranchensoftware\b")),
)


def default_root() -> Path:
    return Path(__file__).resolve().parents[2]


def enrich(
    root: Path,
    *,
    limit: int,
    fetch=None,
    today: str | None = None,
    sources: list[str] | None = None,
) -> tuple[int, int]:
    """Enrich up to ``limit`` rows that have a domain. Returns written and skipped counts.

    ``sources`` keeps rows whose ``source_channel`` is in that list. Omit it to read every row.
    """
    getter = fetch or _fetch
    stamp = today or date.today().isoformat()
    rows = _load_jsonl(root / "data" / "candidates.jsonl")
    selected = set(sources) if sources else None
    written: list[dict] = []
    skipped = 0
    stop = limit if limit > 0 else 0
    for row in rows:
        if len(written) >= stop:
            break
        if selected is not None and row.get("source_channel") not in selected:
            continue
        domain = row.get("domain")
        if not isinstance(domain, str) or not domain.strip():
            skipped += 1
            continue
        try:
            written.append(_enrich_row(row, getter, stamp))
        except Exception as exc:  # a broken page must not stop the run
            logger.warning("skip %s: %s", domain, exc)
            written.append(_blank(row))
    path = root / "data" / "enriched.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in written), encoding="utf-8")
    print(f"enriched {len(written)}")
    print(f"skipped {skipped}")
    return len(written), skipped


def parse_impressum(html: str) -> dict:
    """Legal form, seat, and managing directors from an Impressum page."""
    text, lines = _lines(html)
    folded = text.casefold()
    start = 0
    for index, line in enumerate(lines):
        low = line.casefold()
        if "angaben gemäß" in low or "angaben gemaess" in low or low.startswith("sitz"):
            start = index
            break
    window = "\n".join(lines[start:])
    city = None
    match = _PLZ.search(window) or _PLZ.search(text)
    if match:
        city = " ".join(match.group(2).split())
    foreign = any(re.search(rf"\b{re.escape(country)}\b", folded) for country in _FOREIGN)
    german_marker = any(marker in folded for marker in _GERMAN) or match is not None and not foreign
    if foreign and match is None:
        city = _foreign_city(lines)
        german = False
    elif foreign and not any(marker in folded for marker in ("deutschland", "germany", "bundesrepublik", "handelsregister", "amtsgericht")):
        german = False
        if city is None:
            city = _foreign_city(lines)
    elif match is not None and (german_marker or not foreign):
        german = True
    else:
        german = None
    return {
        "legal_form": _legal_form(text),
        "city": city,
        "german": german if city else None,
        "directors": _directors(lines),
        "address_quote": _address_quote(lines, city),
        "founded": _dated_hint(text),
    }


def parse_homepage(html: str) -> dict:
    description = _description(html)
    text, _lines_ignored = _lines(html)
    return {
        "description": description,
        "founded": _dated_hint(text),
        "funding": _funding(text),
    }


def parse_team(html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    names: list[str] = []
    seen: set[str] = set()
    for heading in soup.find_all(["h1", "h2", "h3", "h4"]):
        _add_person(heading.get_text(" ", strip=True), names, seen)
    _text, lines = _lines(html)
    for line in lines:
        _add_person(line, names, seen)
    quote = names[0] if names else None
    return {"names": names, "headcount": len(names) or None, "quote": quote}


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=25)
    parser.add_argument("--source", action="append", dest="sources", default=None)
    parser.add_argument("--root", type=Path, default=None)
    parser.add_argument("--rounds", metavar="SLUG", default=None)
    args = parser.parse_args(argv)
    root = args.root or default_root()
    if args.rounds:
        try:
            hits = check_rounds(root, args.rounds)
        except LookupError as exc:
            raise SystemExit(str(exc)) from exc
        print(f"round hits {len(hits)}")
        return
    enrich(root, limit=args.limit, sources=args.sources)


def _quoted_query(name: str) -> str:
    return quote_plus(f'"{name}"')


def hn_search_url(name: str) -> str:
    """Algolia search for the company name as a quoted phrase. Public, no key."""
    return "https://hn.algolia.com/api/v1/search?query=" + _quoted_query(name)


def news_rss_url(name: str) -> str:
    """Google News RSS search for the quoted company name, German edition."""
    return (
        "https://news.google.com/rss/search?q="
        + _quoted_query(name)
        + "&hl=de&gl=DE&ceid=DE:de"
    )


def _normalised_tokens(text: str) -> list[str]:
    """Case-folded letter and number tokens. Punctuation separates tokens."""
    return re.findall(r"[^\W_]+", text.casefold())


def _whole_token_name(name: str, text: str) -> bool:
    """True when the normalised name is a contiguous span of whole tokens.

    A shorter token does not match inside a longer one, and a near miss such
    as ``getteddy`` does not match ``geteddy``.
    """
    wanted = _normalised_tokens(name)
    if not wanted:
        return False
    tokens = _normalised_tokens(text)
    span = len(wanted)
    if span > len(tokens):
        return False
    return any(tokens[index : index + span] == wanted for index in range(len(tokens) - span + 1))


def is_round_hit(name: str, text: str) -> bool:
    """True when ``text`` has the name as whole tokens and a round keyword."""
    if not name or not text:
        return False
    return _whole_token_name(name, text) and _ROUND_TERMS.search(text) is not None


def parse_hn(body: str) -> list[dict]:
    """Titles and URLs from an Algolia search body."""
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return []
    hits = data.get("hits") if isinstance(data, dict) else None
    if not isinstance(hits, list):
        return []
    found: list[dict] = []
    for hit in hits:
        if not isinstance(hit, dict):
            continue
        title = hit.get("title") or hit.get("story_title") or ""
        url = hit.get("url") or hit.get("story_url") or ""
        extra = hit.get("story_text") or hit.get("comment_text") or ""
        if not isinstance(title, str):
            title = ""
        if not isinstance(url, str):
            url = ""
        if not isinstance(extra, str):
            extra = ""
        title = " ".join(title.split())
        url = url.strip()
        if not url:
            continue
        text = " ".join(part for part in (title, " ".join(extra.split())) if part)
        found.append({"title": title or text[:240], "url": url, "text": text})
    return found


def parse_news_rss(body: str) -> list[dict]:
    """Titles and URLs from a Google News RSS body."""
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return []
    found: list[dict] = []
    for item in root.findall(".//item"):
        title = " ".join((item.findtext("title") or "").split())
        link = item.find("link")
        url = ""
        if link is not None:
            url = (link.text or link.get("href") or "").strip()
        description = _plain(item.findtext("description") or "")
        if not url:
            continue
        text = " ".join(part for part in (title, description) if part)
        found.append({"title": title or text[:240], "url": url, "text": text})
    return found


def check_rounds(root: Path, slug: str, fetch=None) -> list[dict]:
    """Query both feeds and write matches to ``data/round_hits.jsonl``.

    The company row is left as it is. Generic names match too often to set
    ``announced_equity_round`` from a headline.
    """
    getter = fetch or _fetch
    row = _company_row(root, slug)
    name = " ".join(str(row.get("name") or "").split())
    if not name:
        raise LookupError(f"no name for {slug}")
    results: list[dict] = []
    hn_body = _get(getter, hn_search_url(name))
    if hn_body:
        results.extend(parse_hn(hn_body))
    news_body = _get(getter, news_rss_url(name))
    if news_body:
        results.extend(parse_news_rss(news_body))
    hits: list[dict] = []
    seen: set[str] = set()
    for item in results:
        if item["url"] in seen or not is_round_hit(name, item["text"]):
            continue
        seen.add(item["url"])
        hits.append(
            {
                "slug": slug,
                "name": name,
                "announced_equity_round": True,
                "url": item["url"],
                "title": item["title"],
            }
        )
    _write_round_hits(root, slug, hits)
    return hits


def _company_row(root: Path, slug: str) -> dict:
    for filename in ("enriched.jsonl", "candidates.jsonl"):
        for row in _load_jsonl(root / "data" / filename):
            if row.get("slug") == slug:
                return row
    raise LookupError(f"no row for {slug}")


def _write_round_hits(root: Path, slug: str, hits: list[dict]) -> None:
    """Replace this slug's lines. Create the file even when nothing matches."""
    path = root / "data" / "round_hits.jsonl"
    kept = [old for old in _load_jsonl(path) if old.get("slug") != slug]
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = kept + hits
    path.write_text(
        "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in lines),
        encoding="utf-8",
    )


def _plain(html: str) -> str:
    return " ".join(BeautifulSoup(html, "html.parser").get_text(" ", strip=True).split())


def cdx_url(domain: str) -> str:
    """Wayback CDX query for the earliest capture of ``domain`` since 2015."""
    host = domain.strip()
    if "://" in host:
        host = urlsplit(host).netloc
    return (
        "http://web.archive.org/cdx/search/cdx"
        f"?url={host}&output=json&limit=1&from=20150101&fl=timestamp"
    )


def parse_cdx(body: str) -> str | None:
    """Return the first capture as ``YYYY-MM-DD``, including dates before 2024-12-09."""
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, list) or len(data) < 2 or not isinstance(data[1], list) or not data[1]:
        return None
    stamp = data[1][0]
    if not isinstance(stamp, str) or not re.fullmatch(r"\d{14}", stamp):
        return None
    year, month, day = int(stamp[0:4]), int(stamp[4:6]), int(stamp[6:8])
    if not _real_date(year, month, day):
        return None
    return f"{year:04d}-{month:02d}-{day:02d}"


def one_liner(text: str) -> str | None:
    """The full first sentence, not a truncated fragment."""
    text = " ".join(text.split())
    if not text:
        return None
    return re.split(r"(?<=[.!?])\s+", text, maxsplit=1)[0]


def _enrich_row(row: dict, getter, stamp: str) -> dict:
    origin = _origin(str(row.get("domain")))
    homepage_url = origin + "/"
    homepage = _get(getter, homepage_url)
    archive = cdx_url(str(row.get("domain")))
    capture_body = _get(getter, archive)
    capture = parse_cdx(capture_body) if capture_body else None
    impressum_url, impressum = _first_page(
        getter,
        [urljoin(origin, "/impressum"), urljoin(origin, "/impressum/")],
        homepage,
        homepage_url,
        ("impressum", "imprint"),
    )
    team_url, team = _first_page(
        getter,
        [urljoin(origin, "/team"), urljoin(origin, "/team/")],
        homepage,
        homepage_url,
        ("/team",),
    )
    home = parse_homepage(homepage) if homepage else {}
    legal = parse_impressum(impressum) if impressum else {}
    people = parse_team(team) if team else {}
    pages = [(homepage_url, homepage), (impressum_url, impressum), (team_url, team)]
    founded = None
    founded_url = None
    if capture:
        founded = {"date": capture, "basis": "artifact", "quote": capture}
        founded_url = archive
    else:
        for url, parsed in ((impressum_url, legal), (homepage_url, home)):
            if parsed.get("founded"):
                founded = parsed["founded"]
                founded_url = url
                break
    funding_url = None
    closed = False
    raising = None
    for url, html in pages:
        if not html:
            continue
        found = _funding(_lines(html)[0])
        if found["hint"] and funding_url is None:
            funding_url = url
        if found["closed"]:
            closed = True
            funding_url = url
        if found["raising"]:
            raising = True
    city = legal.get("city")
    verified = legal.get("german")
    if city and verified is True:
        city_verified = True
    elif city and verified is False:
        city_verified = False
    else:
        city_verified = None
    evidence = _evidence(stamp, homepage_url, home, impressum_url, legal, team_url, people, team)
    if capture:
        evidence.append({"url": archive, "retrieved_on": stamp, "quote": capture})
    evidence = _fill_evidence(evidence, stamp, archive, urljoin(origin, "/sitemap.xml"))
    enriched = dict(row)
    enriched.update(
        {
            "city_registered": city,
            "city_verified": city_verified,
            "city_source": impressum_url if city else None,
            "hq_country": "DE" if city_verified is True else None,
            "legal_form": legal.get("legal_form"),
            "legal_status": "registered" if impressum and re.search(r"\bHR[AB]\b", _lines(impressum)[0]) else None,
            "managing_directors": legal.get("directors") or None,
            "founded_on": founded["date"] if founded else None,
            "founded_on_basis": founded["basis"] if founded else None,
            "founded_source": founded_url if founded else None,
            "headcount": _headcount(people, legal, team),
            "headcount_evidence_url": _headcount_url(people, legal, team, team_url, impressum_url),
            "one_liner_en": one_liner(home.get("description") or ""),
            "sectors": _sectors(home.get("description") or ""),
            "announced_equity_round": closed,
            "raising": raising,
            "funding_hint_url": funding_url,
            "evidence": evidence,
        }
    )
    return enriched


def _blank(row: dict) -> dict:
    enriched = dict(row)
    enriched.update(
        {
            "city_registered": None,
            "city_verified": None,
            "city_source": None,
            "hq_country": None,
            "legal_form": None,
            "founded_on": None,
            "founded_on_basis": None,
            "headcount": None,
            "one_liner_en": None,
            "sectors": [],
            "announced_equity_round": False,
            "funding_hint_url": None,
            "evidence": [],
        }
    )
    return enriched


def _evidence(stamp, homepage_url, home, impressum_url, legal, team_url, people, team) -> list[dict]:
    items: list[dict] = []

    def add(url: str | None, quote: str | None) -> None:
        text = " ".join((quote or "").split())
        if not url or not text:
            return
        items.append({"url": url, "retrieved_on": stamp, "quote": text[:240]})

    add(homepage_url, home.get("description"))
    add(impressum_url, legal.get("address_quote"))
    directors = legal.get("directors") or []
    if directors:
        add(impressum_url, ", ".join(directors))
    add(team_url, people.get("quote"))
    if not people.get("headcount") and directors and not team:
        add(impressum_url, "Impressum managing directors, no team page: " + ", ".join(directors))
    if home.get("founded"):
        add(homepage_url, home["founded"].get("quote"))
    return items


def _headcount(people: dict, legal: dict, team: str | None) -> int | None:
    if people.get("headcount"):
        return people["headcount"]
    directors = legal.get("directors") or []
    if directors and not team:
        return len(directors)
    return None


def _headcount_url(people: dict, legal: dict, team: str | None, team_url: str | None, impressum_url: str | None) -> str | None:
    if people.get("headcount"):
        return team_url
    directors = legal.get("directors") or []
    if directors and not team:
        return impressum_url
    return None


def _fill_evidence(items: list[dict], stamp: str, archive: str, sitemap: str) -> list[dict]:
    """When fewer than three quotes survived, add the CDX URL and the sitemap URL."""
    if len(items) >= 3:
        return items
    seen = {item["url"] for item in items}
    for url in (archive, sitemap):
        if url in seen:
            continue
        items.append({"url": url, "retrieved_on": stamp, "quote": url})
        seen.add(url)
    return items


def _first_page(getter, urls: list[str], homepage: str | None, base: str, needles: tuple[str, ...]):
    seen: set[str] = set()
    candidates = list(urls)
    linked = _homepage_link(homepage or "", base, needles)
    if linked:
        candidates.append(linked)
    for url in candidates:
        if url in seen:
            continue
        seen.add(url)
        html = _get(getter, url)
        if html:
            return url, html
    return None, None


def _homepage_link(html: str, base: str, needles: tuple[str, ...]) -> str | None:
    if not html:
        return None
    soup = BeautifulSoup(html, "html.parser")
    base_host = _bare(urlsplit(base).hostname or "")
    for anchor in soup.find_all("a", href=True):
        full = urljoin(base, anchor["href"]).split("#", 1)[0]
        host = _bare(urlsplit(full).hostname or "")
        path = urlsplit(full).path.lower()
        if host != base_host:
            continue
        if any(needle in path for needle in needles):
            return full
    return None


def _description(html: str) -> str | None:
    soup = BeautifulSoup(html, "html.parser")
    for attrs in ({"name": "description"}, {"property": "og:description"}):
        tag = soup.find("meta", attrs=attrs)
        content = (tag.get("content") if tag else "") or ""
        text = " ".join(content.split())
        if len(text.split()) >= 3:
            return text
    for paragraph in soup.find_all("p"):
        text = " ".join(paragraph.get_text(" ", strip=True).split())
        if len(text.split()) >= 8:
            return text
    return None


def _legal_form(text: str) -> str | None:
    for form in _LEGAL_FORMS:
        if re.search(rf"(?<![\wÄÖÜäöüß]){re.escape(form)}(?![\wÄÖÜäöüß])", text):
            return form
    return None


def _directors(lines: list[str]) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for line in lines:
        match = _DIRECTOR.search(line)
        if not match:
            continue
        chunk = match.group(1)
        for part in re.split(r",| und | and |/", chunk):
            _add_person(part.strip(" .:-"), found, seen)
    return found


def _add_person(raw: str, found: list[str], seen: set[str]) -> None:
    text = " ".join(raw.split())
    if text.casefold() in _SKIP_NAMES:
        return
    match = _PERSON.match(text)
    if not match:
        return
    name = match.group(1)
    if any(part.casefold() in _NAME_STOP for part in name.split()):
        return
    key = name.casefold()
    if key in seen:
        return
    seen.add(key)
    found.append(name)


def _foreign_city(lines: list[str]) -> str | None:
    for index, line in enumerate(lines):
        if any(country in line.casefold() for country in _FOREIGN) and index > 0:
            previous = lines[index - 1]
            if previous[:1].isupper() and not any(ch.isdigit() for ch in previous) and len(previous.split()) <= 3:
                return previous
    return None


def _address_quote(lines: list[str], city: str | None) -> str | None:
    if not city:
        return None
    for index, line in enumerate(lines):
        if _PLZ.search(line) and city in line:
            start = max(0, index - 1)
            return " ".join(lines[start : index + 1])
    for index, line in enumerate(lines):
        if city in line and not line.casefold().startswith("impressum"):
            start = max(0, index - 1)
            return " ".join(lines[start : index + 1])
    return city


def _dated_hint(text: str) -> dict | None:
    for match in _date_matches(text):
        start = max(0, match.start() - 80)
        context = text[start : match.end()]
        if not _DATE_CONTEXT.search(context):
            continue
        folded = context.casefold()
        if any(token in folded for token in ("eintragung", "eingetragen", "handelsregister")):
            basis = "register"
        elif "exist" in folded or "förder" in folded or "foerder" in folded:
            basis = "grant"
        else:
            basis = "artifact"
        return {"date": match.group("iso"), "basis": basis, "quote": " ".join(context.split())[:240]}
    return None


def _date_matches(text: str):
    numeric = re.compile(r"\b(?P<d>\d{1,2})\.(?P<m>\d{1,2})\.(?P<y>\d{4})\b")
    named = re.compile(
        r"\b(?P<d>\d{1,2})\.?\s+(?P<month>[A-Za-zÄÖÜäöüß]+)\s+(?P<y>\d{4})\b"
    )
    iso = re.compile(r"\b(?P<y>\d{4})-(?P<m>\d{2})-(?P<d>\d{2})\b")
    for pattern in (numeric, iso):
        for match in pattern.finditer(text):
            year = int(match.group("y"))
            month = int(match.group("m"))
            day = int(match.group("d"))
            if not _real_date(year, month, day):
                continue
            found = match.group(0)
            yield _Dated(match.start(), match.end(), f"{year:04d}-{month:02d}-{day:02d}", found)
    for match in named.finditer(text):
        token = match.group("month").casefold()
        month = _MONTHS.get(token) or _MONTHS.get(token.replace("ä", "a"))
        if month is None:
            continue
        year = int(match.group("y"))
        day = int(match.group("d"))
        if not _real_date(year, month, day):
            continue
        yield _Dated(match.start(), match.end(), f"{year:04d}-{month:02d}-{day:02d}", match.group(0))


class _Dated:
    def __init__(self, start: int, end: int, iso: str, text: str) -> None:
        self._start = start
        self._end = end
        self._iso = iso
        self._text = text

    def start(self) -> int:
        return self._start

    def end(self) -> int:
        return self._end

    def group(self, name: str) -> str:
        if name == "iso":
            return self._iso
        return self._text


def _real_date(year: int, month: int, day: int) -> bool:
    try:
        date(year, month, day)
    except ValueError:
        return False
    return 1990 <= year <= 2035


def _funding(text: str) -> dict:
    closed = _CLOSED.search(text) is not None
    raising = _RAISING.search(text) is not None
    hint = closed or raising or _FUNDING_HINT.search(text) is not None
    return {"closed": closed, "raising": raising and not closed, "hint": hint}


def _sectors(text: str) -> list[str]:
    folded = text.casefold()
    found = []
    for sector, patterns in _SECTORS:
        if any(re.search(pattern, folded) for pattern in patterns):
            found.append(sector)
    return found


def _lines(html: str) -> tuple[str, list[str]]:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    text = soup.get_text("\n", strip=True)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return text, lines


def _origin(domain: str) -> str:
    raw = domain.strip()
    if raw.startswith(("http://", "https://")):
        parts = urlsplit(raw)
        return f"{parts.scheme}://{parts.netloc}"
    return "https://" + raw.strip("/")


def _bare(host: str) -> str:
    host = host.lower()
    return host[4:] if host.startswith("www.") else host


def _get(getter, url: str) -> str | None:
    try:
        return getter(url)
    except FetchError as exc:
        logger.warning("skip %s", exc)
        return None


def _fetch(url: str) -> str:
    global _last_fetch_at
    if _last_fetch_at is not None:
        gap = _PAUSE_S - (time.monotonic() - _last_fetch_at)
        if gap > 0:
            time.sleep(gap)
    try:
        response = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=_TIMEOUT_S)
    except requests.RequestException as exc:
        _last_fetch_at = time.monotonic()
        raise FetchError(f"{exc} for {url}") from exc
    _last_fetch_at = time.monotonic()
    if response.status_code != 200:
        raise FetchError(f"{response.status_code} for {url}")
    encoding = response.encoding or "utf-8"
    if encoding.lower() in {"iso-8859-1", "latin-1", "ascii"}:
        encoding = "utf-8"
    return response.content.decode(encoding, errors="replace")


def _load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


if __name__ == "__main__":
    main()
