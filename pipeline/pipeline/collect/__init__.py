"""Source collectors."""

from __future__ import annotations

import argparse
import json
import logging
import time
from pathlib import Path
from urllib.parse import urlsplit

import requests

logger = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36"
)
_PAUSE_S = 3.0
_TIMEOUT_S = 20
_last_fetch_at: float | None = None

_UMLAUT = str.maketrans(
    {
        "ä": "ae",
        "ö": "oe",
        "ü": "ue",
        "ß": "ss",
        "Ä": "ae",
        "Ö": "oe",
        "Ü": "ue",
    }
)
_LEGAL = (
    ("gmbh", "co", "kg"),
    ("gmbh", "co", "kgaa"),
    ("ug", "haftungsbeschraenkt"),
    ("co", "kg"),
    ("gmbh",),
    ("mbh",),
    ("ug",),
    ("ag",),
    ("se",),
    ("kgaa",),
    ("kg",),
    ("ohg",),
    ("gbr",),
    ("inc",),
    ("ltd",),
    ("limited",),
    ("co",),
)

RECORD_FIELDS = (
    "slug",
    "name",
    "aliases",
    "legal_form",
    "legal_status",
    "city_registered",
    "city_verified",
    "city_source",
    "bundesland",
    "hq_country",
    "founded_on",
    "founded_on_basis",
    "founded_source",
    "register",
    "headcount",
    "headcount_evidence_url",
    "raising",
    "announced_equity_round",
    "sectors",
    "one_liner_en",
    "logo_path",
    "logo_source",
    "photo_path",
    "photo_source",
    "photo_checked",
    "score",
    "score_components",
    "htgf_fit",
    "timing",
    "defensibility",
    "risk",
    "pos_asset_light",
    "pos_moat",
    "fazit",
    "evidence",
    "memo",
    "domain",
)


class FetchError(Exception):
    """A page was not retrieved with status 200."""


def fetch(url: str, *, pause: float = _PAUSE_S, data: dict | None = None) -> str:
    global _last_fetch_at
    error: FetchError | None = None
    for _attempt in range(2):
        if _last_fetch_at is not None and pause > 0:
            gap = pause - (time.monotonic() - _last_fetch_at)
            if gap > 0:
                time.sleep(gap)
        try:
            request = requests.post if data is not None else requests.get
            kwargs: dict = {"headers": {"User-Agent": USER_AGENT}, "timeout": _TIMEOUT_S}
            if data is not None:
                kwargs["data"] = data
            response = request(url, **kwargs)
            if response.status_code == 200:
                _last_fetch_at = time.monotonic()
                return response.text
            error = FetchError(f"{response.status_code} for {url}")
        except requests.RequestException as exc:
            error = FetchError(f"{exc} for {url}")
        _last_fetch_at = time.monotonic()
    assert error is not None
    raise error


def slugify(name: str) -> str:
    text = name.translate(_UMLAUT).lower().replace("&", " ")
    tokens = [token for token in "".join(ch if ch.isalnum() else " " for ch in text).split() if token]
    suffixes = sorted(_LEGAL, key=len, reverse=True)
    changed = True
    while changed and tokens:
        changed = False
        for suffix in suffixes:
            if len(tokens) > len(suffix) and tuple(tokens[-len(suffix) :]) == suffix:
                tokens = tokens[: -len(suffix)]
                changed = True
                break
    return "-".join(tokens) or "unknown"


def new_row(**filled: object) -> dict:
    row = {field: None for field in RECORD_FIELDS}
    row.update(filled)
    return row


def dedupe_domains(rows: list[dict]) -> list[dict]:
    kept: list[dict] = []
    seen: set[str] = set()
    for row in rows:
        domain = row.get("domain")
        if isinstance(domain, str) and domain:
            if domain in seen:
                continue
            seen.add(domain)
        kept.append(row)
    return kept


def require_citable(rows: list[dict]) -> None:
    """source_url is the page a row was parsed from, never an endpoint."""
    for row in rows:
        url = row.get("source_url") or ""
        if urlsplit(url).path.lower().endswith(".php"):
            raise ValueError(f"source_url must be a page, not an endpoint: {url}")


def run(source_module, limit: int, *, root: Path | None = None, fetch=None, now: str | None = None) -> int:
    kwargs: dict = {}
    if fetch is not None:
        kwargs["fetch"] = fetch
    if now is not None:
        kwargs["now"] = now
    rows = dedupe_domains(list(source_module.collect(limit, **kwargs)))
    require_citable(rows)
    base = root if root is not None else Path(__file__).resolve().parents[3]
    path = base / "data" / "candidates.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    channel = getattr(source_module, "SOURCE", source_module.__name__.rsplit(".", 1)[-1])
    print(f"{channel} {len(rows)}")
    return len(rows)


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True)
    parser.add_argument("--limit", type=int, default=50)
    args = parser.parse_args(argv)
    from pipeline.collect import accelerator, alumni, dehub, linkedin_google, sprind, startupdetector, university

    sources = {
        "startupdetector": startupdetector,
        "sprind": sprind,
        "university": university,
        "accelerator": accelerator,
        "linkedin_google": linkedin_google,
        "dehub": dehub,
        "alumni": alumni,
    }
    module = sources.get(args.source)
    if module is None:
        raise SystemExit(f"unknown source {args.source}")
    run(module, args.limit)
