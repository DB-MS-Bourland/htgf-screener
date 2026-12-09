"""Hard gates."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from urllib.parse import urlparse

from pipeline.schema import AS_OF, FOUNDED_MIN, RejectReason, Sector


@dataclass
class GateResult:
    reason: RejectReason
    detail: str


def check(record: object) -> GateResult | None:
    evidence = _https_urls(record)
    description = _description(record)
    if len(evidence) < 1 or not description:
        missing = []
        if len(evidence) < 1:
            missing.append("no https evidence url")
        if not description:
            missing.append("no description")
        return GateResult(RejectReason.INSUFFICIENT_PUBLIC_EVIDENCE, "; ".join(missing))

    country = getattr(record, "hq_country", None)
    city_source = getattr(record, "city_source", None)
    source_missing = not isinstance(city_source, str) or not city_source.strip()
    if country != "DE" or (getattr(record, "city_verified", None) is False and source_missing):
        return GateResult(
            RejectReason.HQ_NOT_GERMANY,
            f"hq_country={country!r}, city_verified={getattr(record, 'city_verified', None)!r}",
        )

    founded_on = getattr(record, "founded_on", None)
    founded_basis = getattr(record, "founded_on_basis", None)
    founded = _as_date(founded_on)
    if founded_on is None or founded is None or founded_basis is None:
        return GateResult(RejectReason.FOUNDED_UNKNOWN, "founded_on or founded_on_basis is missing")

    if founded < FOUNDED_MIN or founded > AS_OF:
        return GateResult(
            RejectReason.FOUNDED_TOO_EARLY,
            f"founded_on {founded.isoformat()} is outside {FOUNDED_MIN.isoformat()}..{AS_OF.isoformat()}",
        )

    if getattr(record, "announced_equity_round", None) is True:
        return GateResult(RejectReason.ANNOUNCED_ROUND, "announced equity round")

    headcount = getattr(record, "headcount", None)
    if headcount is None:
        return GateResult(RejectReason.HEADCOUNT_UNKNOWN, "headcount is missing")
    if type(headcount) is int and headcount >= 10:
        return GateResult(RejectReason.HEADCOUNT_OVER_LIMIT, f"headcount {headcount}")

    sectors = getattr(record, "sectors", None)
    if not sectors:
        return GateResult(RejectReason.OUT_OF_SECTOR, "sectors empty")
    for sector in sectors:
        if sector not in Sector:
            return GateResult(RejectReason.OUT_OF_SECTOR, f"sector {sector!r} is outside the enum")
    return None


def dedupe_key(record: object) -> str:
    domain = _domain(record)
    if domain:
        return domain
    name = _collapse(getattr(record, "name", "") or "")
    city = _collapse(getattr(record, "city_registered", "") or "")
    return f"{name} {city}".strip()


def _description(record: object) -> str:
    text = getattr(record, "one_liner_en", None)
    if not isinstance(text, str):
        return ""
    return text.strip()


def _https_urls(record: object) -> list[str]:
    urls: list[str] = []
    for item in getattr(record, "evidence", None) or []:
        url = getattr(item, "url", "")
        if isinstance(url, str) and url.lower().startswith("https://"):
            urls.append(url)
    return urls


def _as_date(value: object) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return date.fromisoformat(value)
        except ValueError:
            return None
    return None


def _domain(record: object) -> str:
    raw = getattr(record, "domain", None)
    if not isinstance(raw, str) or not raw.strip():
        return ""
    text = raw.strip()
    if "://" in text:
        host = urlparse(text).hostname or ""
    else:
        host = text.split("/")[0]
    host = host.lower().strip()
    if host.startswith("www."):
        host = host[4:]
    return host


def _collapse(value: str) -> str:
    return " ".join(value.lower().split())
