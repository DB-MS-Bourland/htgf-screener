"""Score tests."""

from datetime import date

import pytest

from pipeline.schema import (
    Analyst,
    DefensibilityComponent,
    DistributionComponent,
    FitComponent,
    Grade,
    TeamComponent,
    TimingComponent,
    WedgeComponent,
)
from pipeline.score import LEVEL_POINTS, recompute

_URL = "https://a.de"


def _grade() -> Grade:
    return Grade("C", "mid", "why")


def _analyst(
    team: str = "none",
    wedge: str = "horizontal",
    timing_score: str = "none",
    distribution: str = "none",
    defensibility_score: str = "none",
    fit: str = "poor",
    wrapper: bool = False,
) -> Analyst:
    return Analyst(
        slug="acme-gmbh",
        drafted_by="x",
        drafted_on=date(2026, 12, 9),
        reviewed=True,
        reviewed_on=date(2026, 12, 10),
        team=TeamComponent(team, "why", _URL),
        wedge=WedgeComponent(wedge, "why", _URL),
        timing_score=TimingComponent(timing_score, "why", _URL),
        distribution=DistributionComponent(distribution, "why", _URL),
        defensibility_score=DefensibilityComponent(
            defensibility_score, "why", _URL, wrapper=wrapper
        ),
        fit=FitComponent(fit, "why", _URL),
        htgf_fit=_grade(),
        timing=_grade(),
        defensibility=_grade(),
        risk=_grade(),
        pos_asset_light=0.2,
        pos_moat=0.6,
        fazit="beobachten",
        fazit_reason="why",
        next_step="why",
    )


def _cases() -> list[tuple[str, str, int]]:
    rows: list[tuple[str, str, int]] = []
    for component, table in LEVEL_POINTS.items():
        for level, points in table.items():
            rows.append((component, level, points))
    return rows


@pytest.mark.parametrize("component,level,points", _cases())
def test_level_maps_to_points(component: str, level: str, points: int):
    analyst = _analyst(**{component: level, "wrapper": False})
    components, _total = recompute(analyst)
    assert components[component] == points


def test_wrapper_caps_early_at_5():
    components, _total = recompute(_analyst(defensibility_score="early", wrapper=True))
    assert components["defensibility_score"] == 5


def test_wrapper_caps_costly_to_leave_at_5():
    components, _total = recompute(
        _analyst(defensibility_score="costly_to_leave", wrapper=True)
    )
    assert components["defensibility_score"] == 5


def test_wrapper_false_leaves_early_at_10():
    components, _total = recompute(_analyst(defensibility_score="early", wrapper=False))
    assert components["defensibility_score"] == 10


def test_maximal_analyst_sums_to_100():
    _components, total = recompute(
        _analyst(
            team="deep_pair",
            wedge="system_of_work",
            timing_score="dated",
            distribution="pull",
            defensibility_score="costly_to_leave",
            fit="clear",
            wrapper=False,
        )
    )
    assert total == 100


def test_minimal_analyst_sums_to_25():
    for wrapper in (False, True):
        components, total = recompute(
            _analyst(defensibility_score="none", wrapper=wrapper)
        )
        assert components["defensibility_score"] == 5
        assert total == 25


def test_recompute_is_deterministic():
    analyst = _analyst(team="shipped", defensibility_score="early", wrapper=True)
    assert recompute(analyst) == recompute(analyst)
