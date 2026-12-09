"""Field validation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
import re

FOUNDED_MIN = date(2024, 12, 9)
AS_OF = date(2026, 12, 9)
_SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_GRADE_LETTERS = frozenset("ABCDE")


class Sector(StrEnum):
    APPLIED_LLM = "applied-llm"
    VERTICAL_SOFTWARE = "vertical-software"
    INFRASTRUCTURE_ML = "infrastructure-ml"
    COMPUTER_VISION = "computer-vision"
    SPEECH = "speech"
    ROBOTICS_SOFTWARE = "robotics-software"
    DEVELOPER_TOOLS = "developer-tools"
    SECURITY = "security"
    INDUSTRIAL_AI = "industrial-ai"
    CLIMATE_SOFTWARE = "climate-software"
    FINTECH_AI = "fintech-ai"
    LEGAL_AI = "legal-ai"
    HEALTH_SOFTWARE = "health-software"


class Bundesland(StrEnum):
    BB = "BB"
    BE = "BE"
    BW = "BW"
    BY = "BY"
    HB = "HB"
    HE = "HE"
    HH = "HH"
    MV = "MV"
    NI = "NI"
    NW = "NW"
    RP = "RP"
    SH = "SH"
    SL = "SL"
    SN = "SN"
    ST = "ST"
    TH = "TH"


class LegalStatus(StrEnum):
    REGISTERED = "registered"
    PRE_REGISTRATION = "pre_registration"


class FoundedBasis(StrEnum):
    REGISTER = "register"
    GRANT = "grant"
    ARTIFACT = "artifact"


class RejectReason(StrEnum):
    DUPLICATE = "duplicate"
    INSUFFICIENT_PUBLIC_EVIDENCE = "insufficient_public_evidence"
    HQ_NOT_GERMANY = "hq_not_germany"
    HQ_UNKNOWN = "hq_unknown"
    FOUNDED_UNKNOWN = "founded_unknown"
    FOUNDED_TOO_EARLY = "founded_too_early"
    ANNOUNCED_ROUND = "announced_round"
    HEADCOUNT_UNKNOWN = "headcount_unknown"
    HEADCOUNT_OVER_LIMIT = "headcount_over_limit"
    OUT_OF_SECTOR = "out_of_sector"


class Fazit(StrEnum):
    CALL = "call"
    KEIN_CALL = "kein_call"
    BEOBACHTEN = "beobachten"


class TeamLevel(StrEnum):
    NONE = "none"
    NAMED = "named"
    SHIPPED = "shipped"
    DEEP_PAIR = "deep_pair"


class WedgeLevel(StrEnum):
    HORIZONTAL = "horizontal"
    NAMED_WORKFLOW = "named_workflow"
    SYSTEM_OF_WORK = "system_of_work"


class TimingLevel(StrEnum):
    NONE = "none"
    LOOSE = "loose"
    DATED = "dated"


class DistributionLevel(StrEnum):
    NONE = "none"
    PATH = "path"
    PULL = "pull"


class DefensibilityLevel(StrEnum):
    NONE = "none"
    EARLY = "early"
    COSTLY_TO_LEAVE = "costly_to_leave"


class FitLevel(StrEnum):
    POOR = "poor"
    PLAUSIBLE = "plausible"
    CLEAR = "clear"


@dataclass
class Grade:
    grade: str
    anchor: str
    justification: str


@dataclass
class TeamComponent:
    level: TeamLevel
    justification: str
    evidence_url: str


@dataclass
class WedgeComponent:
    level: WedgeLevel
    justification: str
    evidence_url: str


@dataclass
class TimingComponent:
    level: TimingLevel
    justification: str
    evidence_url: str


@dataclass
class DistributionComponent:
    level: DistributionLevel
    justification: str
    evidence_url: str


@dataclass
class DefensibilityComponent:
    level: DefensibilityLevel
    justification: str
    evidence_url: str
    wrapper: bool


@dataclass
class FitComponent:
    level: FitLevel
    justification: str
    evidence_url: str


@dataclass
class Analyst:
    slug: str
    drafted_by: str
    drafted_on: date
    reviewed: bool
    reviewed_on: date | None
    team: TeamComponent
    wedge: WedgeComponent
    timing_score: TimingComponent
    distribution: DistributionComponent
    defensibility_score: DefensibilityComponent
    fit: FitComponent
    htgf_fit: Grade
    timing: Grade
    defensibility: Grade
    risk: Grade
    pos_asset_light: float
    pos_moat: float
    fazit: Fazit
    fazit_reason: str
    next_step: str


@dataclass
class Evidence:
    url: str
    retrieved_on: date
    quote: str


@dataclass
class ScoreComponents:
    team: int
    wedge: int
    timing_score: int
    distribution: int
    defensibility_score: int
    fit: int


@dataclass
class Record:
    slug: str
    name: str
    aliases: list[str]
    legal_form: str
    legal_status: LegalStatus
    city_registered: str
    city_verified: bool
    city_source: str
    bundesland: Bundesland
    hq_country: str
    founded_on: date
    founded_on_basis: FoundedBasis
    founded_source: str
    register: str
    headcount: int
    headcount_evidence_url: str
    raising: bool
    announced_equity_round: bool
    sectors: list[Sector]
    one_liner_en: str
    logo_path: str
    logo_source: str
    photo_path: str
    photo_source: str
    photo_checked: bool
    score: int
    score_components: ScoreComponents
    htgf_fit: Grade
    timing: Grade
    defensibility: Grade
    risk: Grade
    pos_asset_light: float
    pos_moat: float
    fazit: Fazit
    evidence: list[Evidence]
    memo: str
    domain: str | None = None


def validate_analyst(analyst: Analyst) -> None:
    if not isinstance(analyst.slug, str) or not analyst.slug.strip():
        raise ValueError("missing slug")
    if analyst.reviewed is not True:
        raise ValueError("reviewed false")
    if analyst.reviewed_on is None or (
        isinstance(analyst.reviewed_on, str) and not analyst.reviewed_on.strip()
    ):
        raise ValueError("missing reviewed_on")
    for name, component_cls, level_enum in (
        ("team", TeamComponent, TeamLevel),
        ("wedge", WedgeComponent, WedgeLevel),
        ("timing_score", TimingComponent, TimingLevel),
        ("distribution", DistributionComponent, DistributionLevel),
        ("defensibility_score", DefensibilityComponent, DefensibilityLevel),
        ("fit", FitComponent, FitLevel),
    ):
        component = getattr(analyst, name)
        if type(component) is not component_cls:
            raise TypeError(f"{name} must be {component_cls.__name__}")
        if not isinstance(component.justification, str) or not component.justification.strip():
            raise ValueError("empty justification")
        if not _is_https(component.evidence_url):
            raise ValueError("non-https evidence_url")
        _require_level(component.level, level_enum)
    for grade in (analyst.htgf_fit, analyst.timing, analyst.defensibility, analyst.risk):
        _validate_grade(grade)
    for name in ("pos_asset_light", "pos_moat"):
        _validate_pos(getattr(analyst, name), name)
    if analyst.fazit not in Fazit:
        raise ValueError("fazit outside the enum")


def validate_record(record: Record) -> None:
    if record.bundesland not in Bundesland:
        raise ValueError("bundesland outside the enum")
    if not isinstance(record.sectors, list):
        raise ValueError("sector outside the enum")
    for sector in record.sectors:
        if sector not in Sector:
            raise ValueError("sector outside the enum")
    https_urls = [
        item.url
        for item in record.evidence
        if _is_https(getattr(item, "url", ""))
    ]
    if len(https_urls) < 3:
        raise ValueError("fewer than three https evidence URLs")
    if not isinstance(record.slug, str) or _SLUG.fullmatch(record.slug) is None:
        raise ValueError("slug does not match ^[a-z0-9]+(-[a-z0-9]+)*$")
    if type(record.headcount) is not int or record.headcount > 9:
        raise ValueError("headcount above 9")
    founded = _as_date(record.founded_on)
    if founded < FOUNDED_MIN or founded > AS_OF:
        raise ValueError(f"founded_on outside {FOUNDED_MIN.isoformat()}..{AS_OF.isoformat()}")


def _validate_grade(grade: Grade) -> None:
    if not isinstance(grade.grade, str) or grade.grade not in _GRADE_LETTERS:
        raise ValueError("grade letter outside A-E")
    if not isinstance(grade.anchor, str) or not grade.anchor.strip():
        raise ValueError("empty anchor")
    if not isinstance(grade.justification, str) or not grade.justification.strip():
        raise ValueError("empty justification")


def _validate_pos(value: float, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
        raise ValueError(f"{name} outside 0..1")


def _require_level(level: object, enum_cls: type[StrEnum]) -> None:
    if level not in enum_cls:
        raise ValueError(f"level outside {enum_cls.__name__}")


def _is_https(url: object) -> bool:
    return isinstance(url, str) and url.lower().startswith("https://")


def _as_date(value: object) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        return date.fromisoformat(value)
    raise ValueError(f"founded_on outside {FOUNDED_MIN.isoformat()}..{AS_OF.isoformat()}")
