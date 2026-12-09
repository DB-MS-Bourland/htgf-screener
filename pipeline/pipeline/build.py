"""Build the committed set."""

from __future__ import annotations

import argparse
import json
import sys
from enum import StrEnum
from pathlib import Path

import yaml

from pipeline.gates import check, dedupe_key
from pipeline.schema import (
    Analyst,
    DefensibilityComponent,
    DistributionComponent,
    FitComponent,
    Grade,
    TeamComponent,
    TimingComponent,
    WedgeComponent,
    validate_analyst,
)
from pipeline.score import recompute


def default_root() -> Path:
    return Path(__file__).resolve().parents[2]


def build(root: Path, *, check_only: bool = False) -> int:
    data = root / "data"
    rows = _load_jsonl(data / "candidates.jsonl")
    screened: list[dict] = []
    rejections: list[dict] = []
    seen: dict[str, str] = {}
    errors: list[str] = []

    for row in rows:
        slug = str(row.get("slug") or "")
        key = dedupe_key(_namespace(row))
        if key in seen:
            rejections.append(_rejection(row, "duplicate", f"duplicate of {seen[key]}"))
            continue
        seen[key] = slug
        failure = check(_namespace(row))
        if failure is not None:
            rejections.append(_rejection(row, str(failure.reason), failure.detail))
            continue
        screened_row, error = _score_passer(data, row)
        if error:
            errors.append(error)
            continue
        screened.append(screened_row)

    if errors:
        for message in errors:
            print(message, file=sys.stderr)
        return 1

    screened.sort(key=lambda row: (-row["score"], row["slug"]))
    if check_only:
        return 0
    (data / "screened.json").write_text(json.dumps(screened, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rejections)
    (data / "rejections.jsonl").write_text(text, encoding="utf-8")
    return 0


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--root", type=Path, default=None)
    args = parser.parse_args(argv)
    sys.exit(build(args.root or default_root(), check_only=args.check))


def _score_passer(data: Path, row: dict) -> tuple[dict | None, str | None]:
    slug = str(row.get("slug") or "")
    one_liner = row.get("one_liner_en")
    if not isinstance(one_liner, str) or not one_liner.strip():
        return None, f"{slug}: missing one_liner_en"
    if _https_count(row) < 3:
        return None, f"{slug}: fewer than three https evidence URLs"
    analyst_path = data / "analyst" / f"{slug}.yml"
    if not analyst_path.is_file():
        return None, f"{slug}: no analyst file"
    memo_path = data / "memos" / f"{slug}.md"
    if not memo_path.is_file():
        return None, f"{slug}: missing memo"
    try:
        analyst = _load_analyst(yaml.safe_load(analyst_path.read_text(encoding="utf-8")))
        validate_analyst(analyst)
    except (ValueError, KeyError, TypeError) as exc:
        return None, f"{slug}: {exc}"
    points, total = recompute(analyst)
    scored = dict(row)
    scored["score"] = total
    scored["score_components"] = points
    scored["htgf_fit"] = _dump_grade(analyst.htgf_fit)
    scored["timing"] = _dump_grade(analyst.timing)
    scored["defensibility"] = _dump_grade(analyst.defensibility)
    scored["risk"] = _dump_grade(analyst.risk)
    scored["pos_asset_light"] = analyst.pos_asset_light
    scored["pos_moat"] = analyst.pos_moat
    fazit = analyst.fazit
    scored["fazit"] = fazit.value if isinstance(fazit, StrEnum) else str(fazit)
    scored["memo"] = f"memos/{slug}.md"
    return scored, None


def _load_analyst(raw: dict) -> Analyst:
    def component(cls, body: dict, **extra):
        return cls(body["level"], body["justification"], body["evidence_url"], **extra)

    def grade(body: dict) -> Grade:
        return Grade(body["grade"], body["anchor"], body["justification"])

    defensibility = raw["defensibility_score"]
    return Analyst(
        slug=raw["slug"],
        drafted_by=raw["drafted_by"],
        drafted_on=raw["drafted_on"],
        reviewed=raw["reviewed"],
        reviewed_on=raw.get("reviewed_on"),
        team=component(TeamComponent, raw["team"]),
        wedge=component(WedgeComponent, raw["wedge"]),
        timing_score=component(TimingComponent, raw["timing_score"]),
        distribution=component(DistributionComponent, raw["distribution"]),
        defensibility_score=component(DefensibilityComponent, defensibility, wrapper=defensibility["wrapper"]),
        fit=component(FitComponent, raw["fit"]),
        htgf_fit=grade(raw["htgf_fit"]),
        timing=grade(raw["timing"]),
        defensibility=grade(raw["defensibility"]),
        risk=grade(raw["risk"]),
        pos_asset_light=raw["pos_asset_light"],
        pos_moat=raw["pos_moat"],
        fazit=raw["fazit"],
        fazit_reason=raw["fazit_reason"],
        next_step=raw["next_step"],
    )


def _dump_grade(grade: Grade) -> dict[str, str]:
    return {"grade": grade.grade, "anchor": grade.anchor, "justification": grade.justification}


def _load_jsonl(path: Path) -> list[dict]:
    rows: list[dict] = []
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    for line in text.splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def _namespace(row: dict):
    class Row:
        pass

    obj = Row()
    for key, value in row.items():
        if key == "evidence":
            value = [_item(item) for item in value or []]
        setattr(obj, key, value)
    if not hasattr(obj, "evidence"):
        obj.evidence = []
    return obj


def _item(body: dict):
    class Item:
        pass

    item = Item()
    for key, value in body.items():
        setattr(item, key, value)
    return item


def _https_count(row: dict) -> int:
    count = 0
    for item in row.get("evidence") or []:
        url = item.get("url") if isinstance(item, dict) else ""
        if isinstance(url, str) and url.lower().startswith("https://"):
            count += 1
    return count


def _rejection(row: dict, reason: str, detail: str) -> dict:
    url = ""
    for item in row.get("evidence") or []:
        candidate = item.get("url") if isinstance(item, dict) else ""
        if isinstance(candidate, str) and candidate.lower().startswith("https://"):
            url = candidate
            break
    return {
        "slug": row.get("slug") or "",
        "name": row.get("name") or "",
        "reason": reason,
        "detail": detail,
        "evidence_url": url,
    }


if __name__ == "__main__":
    main()
