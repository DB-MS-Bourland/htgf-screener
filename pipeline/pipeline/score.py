"""Score bands and draft.

`python -m pipeline.score --draft <slug>` reads one enriched row and asks
the model named by DRAFT_MODEL (default openai-gpt-54-mini) for an analyst file.
The request contains only the one-liner, the sectors, and the evidence
quotes, one per line as [1], [2], [3]. The model returns an evidence_ref
index, which this module maps back to the quote URL.
OPENAI_API_KEY is read from the environment; `.env` at the repo
root is loaded for a local key and is not committed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path

import yaml
from dotenv import load_dotenv

from pipeline.schema import (
    Analyst,
    DefensibilityComponent,
    DefensibilityLevel,
    DistributionComponent,
    DistributionLevel,
    FitComponent,
    FitLevel,
    Grade,
    TeamComponent,
    TeamLevel,
    TimingComponent,
    TimingLevel,
    WedgeComponent,
    WedgeLevel,
    Fazit,
    validate_analyst,
)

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

_REPO = Path(__file__).resolve().parents[2]
load_dotenv(_REPO / ".env")

_DEFAULT_MODEL = "openai-gpt-54-mini"
_COMPONENTS = (
    ("team", TeamComponent, TeamLevel),
    ("wedge", WedgeComponent, WedgeLevel),
    ("timing_score", TimingComponent, TimingLevel),
    ("distribution", DistributionComponent, DistributionLevel),
    ("fit", FitComponent, FitLevel),
)
_GRADES = ("htgf_fit", "timing", "defensibility", "risk")
_BODY_KEYS = frozenset(
    {
        "team",
        "wedge",
        "timing_score",
        "distribution",
        "defensibility_score",
        "fit",
        *_GRADES,
        "pos_asset_light",
        "pos_moat",
        "fazit",
        "fazit_reason",
        "next_step",
    }
)


def recompute(analyst: Analyst) -> tuple[dict[str, int], int]:
    points: dict[str, int] = {}
    for name, table in LEVEL_POINTS.items():
        level = getattr(analyst, name).level
        key = level.value if hasattr(level, "value") else str(level)
        points[name] = table[key]
    if analyst.defensibility_score.wrapper is True:
        points["defensibility_score"] = min(points["defensibility_score"], 5)
    return points, sum(points.values())


def draft_model() -> str:
    return os.environ.get("DRAFT_MODEL") or _DEFAULT_MODEL


def draft(
    slug: str,
    *,
    root: Path | None = None,
    force: bool = False,
    complete=None,
    today: date | None = None,
) -> Path:
    """Write data/analyst/<slug>.yml. Refuses to replace an existing file unless force."""
    root = root or _REPO
    destination = root / "data" / "analyst" / f"{slug}.yml"
    if destination.exists() and not force:
        raise FileExistsError(f"{destination} exists; pass --force to overwrite")
    row = _enriched_row(root, slug)
    payload = prompt_payload(row)
    model = draft_model()
    when = today or date.today()
    prompt = _scoring_prompt(payload)
    caller = complete or _complete_openai

    def attempt(text: str) -> dict:
        raw = caller(text, model)
        return analyst_document(slug, raw, payload, model, when)

    try:
        document = attempt(prompt)
    except ValueError as exc:
        document = attempt(f"{prompt}\n{exc}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        yaml.safe_dump(document, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    return destination


def prompt_payload(row: dict) -> dict:
    """Company fields for the draft. URLs stay here so indexes can be mapped."""
    quotes = []
    for item in row.get("evidence") or []:
        if not isinstance(item, dict):
            continue
        quotes.append({"quote": item.get("quote") or "", "url": item.get("url") or ""})
    return {
        "one_liner": row.get("one_liner_en"),
        "sectors": list(row.get("sectors") or []),
        "evidence_quotes": quotes,
    }


def _scoring_prompt(payload: dict) -> str:
    lines = [
        f"[{index}] {_one_line(item.get('quote') or '')}"
        for index, item in enumerate(payload["evidence_quotes"], start=1)
    ]
    return "\n".join(
        [
            "Score this startup for a pre-seed screening.",
            "Use only the one_liner, the sectors, and the evidence list.",
            "Every component and every grade has evidence_ref, an integer, not a URL.",
            "pos_asset_light and pos_moat are decimals between 0.0 and 1.0, for example 0.6.",
            "For timing_score: if no quote supports a clock, use ref 1 with level none "
            'and the justification "kein spezifischer Takt".',
            "Return one JSON object matching the schema.",
            f"one_liner: {payload.get('one_liner')}",
            f"sectors: {json.dumps(list(payload.get('sectors') or []), ensure_ascii=False)}",
            "evidence:",
            *lines,
        ]
    )


def _one_line(quote: str) -> str:
    return " ".join(quote.split())


def analyst_document(
    slug: str,
    raw: str,
    payload: dict,
    model: str,
    today: date,
) -> dict:
    body = _parse_json_object(raw)
    quotes = [item for item in payload["evidence_quotes"] if isinstance(item, dict)]
    unknown = set(body) - _BODY_KEYS
    if unknown:
        raise ValueError(f"unexpected fields: {sorted(unknown)}")
    missing = _BODY_KEYS - set(body)
    if missing:
        raise ValueError(f"missing fields: {sorted(missing)}")
    components = {
        name: _component(body[name], name, enum_cls, quotes)
        for name, _cls, enum_cls in _COMPONENTS
    }
    defensibility = _component(
        body["defensibility_score"],
        "defensibility_score",
        DefensibilityLevel,
        quotes,
        wrapper=True,
    )
    grades = {name: _grade(body[name], name, quotes) for name in _GRADES}
    analyst = Analyst(
        slug=slug,
        drafted_by=model,
        drafted_on=today,
        reviewed=False,
        reviewed_on=None,
        team=components["team"],
        wedge=components["wedge"],
        timing_score=components["timing_score"],
        distribution=components["distribution"],
        defensibility_score=defensibility,
        fit=components["fit"],
        htgf_fit=grades["htgf_fit"][0],
        timing=grades["timing"][0],
        defensibility=grades["defensibility"][0],
        risk=grades["risk"][0],
        pos_asset_light=body["pos_asset_light"],
        pos_moat=body["pos_moat"],
        fazit=_fazit(body["fazit"]),
        fazit_reason=_text(body["fazit_reason"], "fazit_reason"),
        next_step=_text(body["next_step"], "next_step"),
    )
    validate_analyst(replace(analyst, reviewed=True, reviewed_on=today))
    document = {
        "slug": slug,
        "drafted_by": model,
        "drafted_on": today.isoformat(),
        "reviewed": False,
        "reviewed_on": None,
    }
    for name, _cls, _enum in _COMPONENTS:
        document[name] = _dump_component(getattr(analyst, name))
    document["defensibility_score"] = _dump_component(analyst.defensibility_score, wrapper=True)
    for name in _GRADES:
        grade, evidence_url = grades[name]
        document[name] = {
            "grade": grade.grade,
            "anchor": grade.anchor,
            "justification": grade.justification,
            "evidence_url": evidence_url,
        }
    document["pos_asset_light"] = analyst.pos_asset_light
    document["pos_moat"] = analyst.pos_moat
    document["fazit"] = analyst.fazit.value
    document["fazit_reason"] = analyst.fazit_reason
    document["next_step"] = analyst.next_step
    return document


def _parse_json_object(raw: str) -> dict:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("model response is empty")
    try:
        body = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("model response is not JSON") from exc
    if not isinstance(body, dict):
        raise ValueError("model response is not a JSON object")
    return body


def _component(body: object, name: str, enum_cls, quotes: list[dict], *, wrapper: bool = False):
    if not isinstance(body, dict):
        raise ValueError(f"{name} is not an object")
    keys = {"level", "justification", "evidence_ref"} | ({"wrapper"} if wrapper else set())
    unknown = set(body) - keys
    if unknown or keys - set(body):
        raise ValueError(f"{name} does not match the analyst schema")
    level = body["level"]
    if level not in enum_cls:
        raise ValueError(f"{name} level outside the enum")
    evidence_url = _evidence_url(body["evidence_ref"], name, quotes)
    cls = {
        "team": TeamComponent,
        "wedge": WedgeComponent,
        "timing_score": TimingComponent,
        "distribution": DistributionComponent,
        "fit": FitComponent,
        "defensibility_score": DefensibilityComponent,
    }[name]
    justification = _text(body["justification"], name)
    if wrapper:
        if not isinstance(body["wrapper"], bool):
            raise ValueError("wrapper is not a boolean")
        return cls(enum_cls(level), justification, evidence_url, wrapper=body["wrapper"])
    return cls(enum_cls(level), justification, evidence_url)


def _grade(body: object, name: str, quotes: list[dict]) -> tuple[Grade, str]:
    if not isinstance(body, dict):
        raise ValueError(f"{name} is not an object")
    keys = {"grade", "anchor", "justification", "evidence_ref"}
    if set(body) != keys:
        raise ValueError(f"{name} does not match the analyst schema")
    return (
        Grade(body["grade"], _text(body["anchor"], f"{name} anchor"), _text(body["justification"], name)),
        _evidence_url(body["evidence_ref"], name, quotes),
    )


def _evidence_url(ref: object, name: str, quotes: list[dict]) -> str:
    if isinstance(ref, bool) or not isinstance(ref, int) or ref < 1 or ref > len(quotes):
        raise ValueError(f"{name} evidence_ref is out of range")
    url = quotes[ref - 1].get("url")
    if not isinstance(url, str) or not url.lower().startswith("https://"):
        raise ValueError(f"{name} evidence_url is not one of the supplied quotes")
    return url


def _text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"empty {name}")
    return value.strip()


def _fazit(value: object) -> Fazit:
    try:
        return Fazit(value)
    except ValueError as exc:
        raise ValueError("fazit outside the enum") from exc


def _dump_component(component, *, wrapper: bool = False) -> dict:
    body = {
        "level": component.level.value,
        "justification": component.justification,
        "evidence_url": component.evidence_url,
    }
    if wrapper:
        body["wrapper"] = component.wrapper
    return body


def _enriched_row(root: Path, slug: str) -> dict:
    path = root / "data" / "enriched.jsonl"
    if not path.is_file():
        raise FileNotFoundError(path)
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("slug") == slug:
            return row
    raise LookupError(f"no enriched row for {slug}")


def _complete_openai(prompt: str, model: str) -> str:
    from openai import OpenAI

    response = OpenAI(
        base_url=os.environ.get("OPENAI_BASE_URL", "https://api.venice.ai/api/v1"),
    ).chat.completions.create(
        model=model,
        temperature=0,
        response_format={
            "type": "json_schema",
            "json_schema": {
                "name": "analyst_draft",
                "strict": True,
                "schema": _response_schema(),
            },
        },
        messages=[
            {
                "role": "system",
                "content": (
                    "Score this startup for a pre-seed screening. "
                    "Use only the one_liner, the sectors, and the numbered evidence list in the user message. "
                    "Every component and every grade has evidence_ref, an integer, not a URL. "
                    "pos_asset_light and pos_moat are decimals between 0.0 and 1.0, for example 0.6. "
                    "For timing_score: if no quote supports a clock, use ref 1 with level none "
                    'and the justification "kein spezifischer Takt". '
                    "Return one JSON object matching the schema."
                ),
            },
            {"role": "user", "content": prompt},
        ],
    )
    content = response.choices[0].message.content
    if not isinstance(content, str):
        raise ValueError("model response is empty")
    return content


def _response_schema() -> dict:
    component = {
        "type": "object",
        "additionalProperties": False,
        "required": ["level", "justification", "evidence_ref"],
        "properties": {
            "level": {"type": "string"},
            "justification": {"type": "string"},
            "evidence_ref": {"type": "integer"},
        },
    }
    defensibility = {
        "type": "object",
        "additionalProperties": False,
        "required": ["level", "justification", "evidence_ref", "wrapper"],
        "properties": {
            "level": {"type": "string", "enum": list(DefensibilityLevel)},
            "justification": {"type": "string"},
            "evidence_ref": {"type": "integer"},
            "wrapper": {"type": "boolean"},
        },
    }
    grade = {
        "type": "object",
        "additionalProperties": False,
        "required": ["grade", "anchor", "justification", "evidence_ref"],
        "properties": {
            "grade": {"type": "string", "enum": ["A", "B", "C", "D", "E"]},
            "anchor": {"type": "string"},
            "justification": {"type": "string"},
            "evidence_ref": {"type": "integer"},
        },
    }
    properties = {
        "team": {**component, "properties": {**component["properties"], "level": {"type": "string", "enum": list(TeamLevel)}}},
        "wedge": {**component, "properties": {**component["properties"], "level": {"type": "string", "enum": list(WedgeLevel)}}},
        "timing_score": {**component, "properties": {**component["properties"], "level": {"type": "string", "enum": list(TimingLevel)}}},
        "distribution": {**component, "properties": {**component["properties"], "level": {"type": "string", "enum": list(DistributionLevel)}}},
        "defensibility_score": defensibility,
        "fit": {**component, "properties": {**component["properties"], "level": {"type": "string", "enum": list(FitLevel)}}},
    }
    for name in _GRADES:
        properties[name] = grade
    properties.update(
        {
            "pos_asset_light": {"type": "number"},
            "pos_moat": {"type": "number"},
            "fazit": {"type": "string", "enum": [item.value for item in Fazit]},
            "fazit_reason": {"type": "string"},
            "next_step": {"type": "string"},
        }
    )
    return {
        "type": "object",
        "additionalProperties": False,
        "required": list(properties),
        "properties": properties,
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--draft", required=True, metavar="SLUG")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--root", type=Path, default=None)
    args = parser.parse_args(argv)
    draft(args.draft, root=args.root, force=args.force)


if __name__ == "__main__":
    try:
        main()
    except (FileExistsError, FileNotFoundError, LookupError, ValueError) as exc:
        print(exc, file=sys.stderr)
        sys.exit(1)
