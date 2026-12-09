"""Schema validation."""

from dataclasses import replace
from datetime import date

import pytest

from pipeline.schema import (
    Analyst,
    Bundesland,
    DefensibilityComponent,
    DistributionComponent,
    Evidence,
    FitComponent,
    FoundedBasis,
    Grade,
    LegalStatus,
    Record,
    ScoreComponents,
    Sector,
    TeamComponent,
    TimingComponent,
    WedgeComponent,
    validate_analyst,
    validate_record,
)

_URL = "https://a.de"
_ON = date(2026, 12, 9)


def _grade(letter: str = "C", anchor: str = "mid") -> Grade:
    return Grade(letter, anchor, "why")


def valid_analyst() -> Analyst:
    return Analyst(
        slug="acme-gmbh",
        drafted_by="x",
        drafted_on=_ON,
        reviewed=True,
        reviewed_on=date(2026, 12, 10),
        team=TeamComponent("named", "why", _URL),
        wedge=WedgeComponent("named_workflow", "why", _URL),
        timing_score=TimingComponent("loose", "why", _URL),
        distribution=DistributionComponent("path", "why", _URL),
        defensibility_score=DefensibilityComponent("none", "why", _URL, wrapper=True),
        fit=FitComponent("plausible", "why", _URL),
        htgf_fit=_grade(),
        timing=_grade(),
        defensibility=_grade("D", "thin"),
        risk=_grade("B", "low"),
        pos_asset_light=0.2,
        pos_moat=0.6,
        fazit="beobachten",
        fazit_reason="why",
        next_step="why",
    )


def valid_record() -> Record:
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
        score_components=ScoreComponents(12, 12, 9, 8, 5, 7),
        htgf_fit=_grade(),
        timing=_grade(),
        defensibility=_grade("D", "thin"),
        risk=_grade("B", "low"),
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


def test_valid_analyst_passes():
    validate_analyst(valid_analyst())


def test_reviewed_false_raises():
    with pytest.raises(ValueError):
        validate_analyst(replace(valid_analyst(), reviewed=False))


def test_reviewed_on_none_raises():
    with pytest.raises(ValueError):
        validate_analyst(replace(valid_analyst(), reviewed_on=None))


def test_grade_letter_f_raises():
    with pytest.raises(ValueError):
        validate_analyst(replace(valid_analyst(), htgf_fit=Grade("F", "mid", "why")))


def test_pos_asset_light_above_one_raises():
    with pytest.raises(ValueError):
        validate_analyst(replace(valid_analyst(), pos_asset_light=1.4))


def test_http_evidence_url_raises():
    with pytest.raises(ValueError):
        validate_analyst(
            replace(valid_analyst(), team=TeamComponent("named", "why", "http://a.de"))
        )


def test_empty_justification_raises():
    with pytest.raises(ValueError):
        validate_analyst(
            replace(valid_analyst(), team=TeamComponent("named", "", _URL))
        )


def test_fazit_maybe_raises():
    with pytest.raises(ValueError):
        validate_analyst(replace(valid_analyst(), fazit="maybe"))


def test_bundesland_xx_raises():
    with pytest.raises(ValueError):
        validate_record(replace(valid_record(), bundesland="XX"))


def test_two_evidence_urls_raise():
    record = valid_record()
    with pytest.raises(ValueError):
        validate_record(replace(record, evidence=record.evidence[:2]))


def test_headcount_10_raises():
    with pytest.raises(ValueError):
        validate_record(replace(valid_record(), headcount=10))


def test_founded_on_before_window_raises():
    with pytest.raises(ValueError):
        validate_record(replace(valid_record(), founded_on="2025-06-08"))


def test_wedge_component_rejected_as_team():
    with pytest.raises(TypeError):
        validate_analyst(
            replace(
                valid_analyst(),
                team=WedgeComponent("named_workflow", "why", _URL),
            )
        )
