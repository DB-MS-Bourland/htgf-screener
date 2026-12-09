"""Gate tests."""

from dataclasses import replace
from datetime import date

from pipeline.gates import check, dedupe_key
from pipeline.schema import (
    Bundesland,
    Evidence,
    FoundedBasis,
    Grade,
    LegalStatus,
    Record,
    RejectReason,
    ScoreComponents,
    Sector,
)

_URL = "https://a.de"
_ON = date(2026, 12, 9)


def _grade() -> Grade:
    return Grade("C", "mid", "why")


def clean() -> Record:
    return Record(
        slug="acme-gmbh",
        name="Acme GmbH",
        aliases=["Acme"],
        legal_form="GmbH",
        legal_status=LegalStatus.REGISTERED,
        city_registered="Leipzig",
        city_verified=True,
        city_source=_URL,
        bundesland=Bundesland.SN,
        hq_country="DE",
        founded_on=date(2025, 6, 9),
        founded_on_basis=FoundedBasis.REGISTER,
        founded_source=_URL,
        register="Amtsgericht Leipzig",
        headcount=3,
        headcount_evidence_url=_URL,
        raising=False,
        announced_equity_round=False,
        sectors=[Sector.VERTICAL_SOFTWARE],
        one_liner_en="Software for a named workflow.",
        logo_path="assets/acme-gmbh/logo.png",
        logo_source="initials",
        photo_path="",
        photo_source="",
        photo_checked=False,
        score=0,
        score_components=ScoreComponents(5, 5, 4, 3, 5, 3),
        htgf_fit=_grade(),
        timing=_grade(),
        defensibility=_grade(),
        risk=_grade(),
        pos_asset_light=0.2,
        pos_moat=0.6,
        fazit="beobachten",
        evidence=[
            Evidence(_URL, _ON, "one"),
            Evidence("https://b.de", _ON, "two"),
            Evidence("https://c.de", _ON, "three"),
        ],
        memo="memos/acme-gmbh.md",
    )


def test_insufficient_public_evidence_fires_alone():
    result = check(replace(clean(), evidence=[]))
    assert result is not None
    assert result.reason == RejectReason.INSUFFICIENT_PUBLIC_EVIDENCE


def test_hq_not_germany_fires_alone():
    result = check(replace(clean(), hq_country="AT"))
    assert result is not None
    assert result.reason == RejectReason.HQ_NOT_GERMANY


def test_missing_country_is_hq_unknown_and_a_foreign_code_is_not_germany():
    missing = check(replace(clean(), hq_country=None))
    assert missing is not None
    assert missing.reason == RejectReason.HQ_UNKNOWN
    foreign = check(replace(clean(), hq_country="AT"))
    assert foreign is not None
    assert foreign.reason == RejectReason.HQ_NOT_GERMANY


def test_founded_unknown_fires_alone():
    result = check(replace(clean(), founded_on=None))
    assert result is not None
    assert result.reason == RejectReason.FOUNDED_UNKNOWN


def test_founded_too_early_fires_alone():
    result = check(replace(clean(), founded_on=date(2024, 12, 8)))
    assert result is not None
    assert result.reason == RejectReason.FOUNDED_TOO_EARLY


def test_announced_round_fires_alone():
    result = check(replace(clean(), announced_equity_round=True))
    assert result is not None
    assert result.reason == RejectReason.ANNOUNCED_ROUND


def test_headcount_unknown_fires_alone():
    result = check(replace(clean(), headcount=None))
    assert result is not None
    assert result.reason == RejectReason.HEADCOUNT_UNKNOWN


def test_headcount_over_limit_fires_alone():
    result = check(replace(clean(), headcount=10))
    assert result is not None
    assert result.reason == RejectReason.HEADCOUNT_OVER_LIMIT


def test_out_of_sector_fires_alone():
    result = check(replace(clean(), sectors=[]))
    assert result is not None
    assert result.reason == RejectReason.OUT_OF_SECTOR


def test_window_start_passes():
    assert check(replace(clean(), founded_on=date(2024, 12, 9))) is None


def test_day_before_window_fails():
    result = check(replace(clean(), founded_on=date(2024, 12, 8)))
    assert result is not None
    assert result.reason == RejectReason.FOUNDED_TOO_EARLY


def test_as_of_passes():
    assert check(replace(clean(), founded_on=date(2026, 12, 9))) is None


def test_day_after_as_of_fails():
    result = check(replace(clean(), founded_on=date(2026, 12, 10)))
    assert result is not None
    assert result.reason == RejectReason.FOUNDED_TOO_EARLY


def test_headcount_9_passes():
    assert check(replace(clean(), headcount=9)) is None


def test_headcount_10_fails():
    result = check(replace(clean(), headcount=10))
    assert result is not None
    assert result.reason == RejectReason.HEADCOUNT_OVER_LIMIT


def test_raising_without_announced_round_passes():
    assert check(replace(clean(), raising=True, announced_equity_round=False)) is None


def test_hq_wins_over_announced_round():
    result = check(replace(clean(), hq_country="FR", announced_equity_round=True))
    assert result is not None
    assert result.reason == RejectReason.HQ_NOT_GERMANY


def test_founded_too_early_wins_over_headcount():
    result = check(replace(clean(), founded_on=date(2024, 12, 8), headcount=12))
    assert result is not None
    assert result.reason == RejectReason.FOUNDED_TOO_EARLY


def test_clean_record_returns_none():
    assert check(clean()) is None


def test_dedupe_key_stable_across_casing_and_whitespace():
    left = clean()
    right = clean()
    left.name = "  Acme   GmbH "
    left.city_registered = " Leipzig "
    right.name = "acme gmbh"
    right.city_registered = "leipzig"
    assert dedupe_key(left) == dedupe_key(right)
    assert dedupe_key(left) == "acme gmbh leipzig"
