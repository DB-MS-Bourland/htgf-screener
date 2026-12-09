"""Score bands and draft."""

from enum import StrEnum

from pipeline.schema import Analyst

LEVEL_POINTS: dict[str, dict[str, int]] = {
    "team": {
        "none": 5,
        "named": 12,
        "shipped": 19,
        "deep_pair": 25,
    },
    "wedge": {
        "horizontal": 5,
        "named_workflow": 12,
        "system_of_work": 20,
    },
    "timing_score": {
        "none": 4,
        "loose": 9,
        "dated": 15,
    },
    "distribution": {
        "none": 3,
        "path": 8,
        "pull": 15,
    },
    "defensibility_score": {
        "none": 5,
        "early": 10,
        "costly_to_leave": 15,
    },
    "fit": {
        "poor": 3,
        "plausible": 7,
        "clear": 10,
    },
}


def recompute(analyst: Analyst) -> tuple[dict[str, int], int]:
    points: dict[str, int] = {}
    for name, table in LEVEL_POINTS.items():
        level = getattr(analyst, name).level
        key = level.value if isinstance(level, StrEnum) else str(level)
        points[name] = table[key]
    if analyst.defensibility_score.wrapper is True:
        points["defensibility_score"] = min(points["defensibility_score"], 5)
    return points, sum(points.values())
