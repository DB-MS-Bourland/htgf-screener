"""Build the committed set."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

from pipeline.gates import check, dedupe_key
from pipeline.memo import validate_memo
from pipeline.schema import (
    Analyst,
    DefensibilityComponent,
    DistributionComponent,
    Evidence,
    Fazit,
    FitComponent,
    Grade,
    Record,
    RejectReason,
    TeamComponent,
    TimingComponent,
    WedgeComponent,
    validate_analyst,
)
from pipeline.score import recompute


def default_root() -> Path:
    return Path(__file__).resolve().parents[2]


def build(
    root: Path,
    *,
    check_only: bool = False,
    allow_missing_samples: bool = False,
    source: str = "data/candidates.jsonl",
) -> int:
    data = root / "data"
    rows = _load_jsonl(_input_path(root, source))
    screened: list[dict] = []
    rejections: list[dict] = []
    seen: dict[str, str] = {}
    errors: list[str] = []

    for row in rows:
        slug = str(row.get("slug") or "")
        record = _record(row)
        key = dedupe_key(record)
        if key in seen:
            rejections.append(_rejection(row, "duplicate", f"duplicate of {seen[key]}"))
            continue
        seen[key] = slug
        failure = check(record)
        if failure is not None:
            rejections.append(_rejection(row, str(failure.reason), failure.detail))
            continue
        screened_row, error = _score_passer(
            root,
            row,
            record,
            allow_missing_samples=allow_missing_samples,
        )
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


def funnel(root: Path, source: str = "data/candidates.jsonl") -> int:
    """Count candidates through dedupe and every gate. Writes nothing."""
    rows = _load_jsonl(_input_path(root, source))
    _total, unique, groups, passers = _classify(rows)
    counts = {reason: len(slugs) for reason, slugs in groups.items()}
    _print_funnel(len(rows), unique, counts, len(passers))
    return 0


def funnel_rows(root: Path, source: str = "data/candidates.jsonl") -> int:
    """Same pass as funnel, printing slugs under each reason. Writes nothing."""
    rows = _load_jsonl(_input_path(root, source))
    _total, _unique, groups, _passers = _classify(rows)
    _print_funnel_rows(groups)
    return 0


def _classify(rows: list[dict]) -> tuple[int, int, dict[str, list[str]], list[str]]:
    groups = {reason.value: [] for reason in RejectReason}
    passers: list[str] = []
    seen: dict[str, str] = {}
    for row in rows:
        slug = str(row.get("slug") or "")
        record = _record(row)
        key = dedupe_key(record)
        if key in seen:
            groups[RejectReason.DUPLICATE.value].append(slug)
            continue
        seen[key] = slug
        failure = check(record)
        if failure is not None:
            groups[str(failure.reason)].append(slug)
            continue
        passers.append(slug)
    return len(rows), len(seen), groups, passers


def _print_funnel(total: int, unique: int, counts: dict[str, int], passers: int) -> None:
    lines: list[tuple[str, int]] = [("total rows", total), ("unique keys", unique)]
    lines.extend((reason.value, counts[reason.value]) for reason in RejectReason)
    lines.append(("passers", passers))
    width = max(len(label) for label, _count in lines)
    for label, count in lines:
        print(f"{label:<{width}}  {count}")


def _print_funnel_rows(groups: dict[str, list[str]]) -> None:
    for reason in RejectReason:
        _print_slug_group(reason.value, groups[reason.value])
    headcount = groups[RejectReason.HEADCOUNT_UNKNOWN.value] + groups[RejectReason.HEADCOUNT_OVER_LIMIT.value]
    _print_slug_group("headcount only", headcount)


def _print_slug_group(label: str, slugs: list[str]) -> None:
    print(label)
    for slug in slugs:
        print(f"  {slug}")
    print()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--funnel", action="store_true")
    parser.add_argument("--funnel-rows", action="store_true")
    parser.add_argument("--input", default="data/candidates.jsonl")
    parser.add_argument("--root", type=Path, default=None)
    parser.add_argument("--allow-missing-samples", action="store_true")
    args = parser.parse_args(argv)
    root = args.root or default_root()
    if args.funnel or args.funnel_rows:
        code = 0
        if args.funnel:
            code = funnel(root, args.input)
        if args.funnel_rows:
            code = funnel_rows(root, args.input)
        sys.exit(code)
    sys.exit(
        build(
            root,
            check_only=args.check,
            allow_missing_samples=args.allow_missing_samples,
            source=args.input,
        )
    )


def _input_path(root: Path, source: str) -> Path:
    path = Path(source)
    if path.is_absolute():
        return path
    return root / path


def _score_passer(
    root: Path,
    row: dict,
    record: Record,
    *,
    allow_missing_samples: bool,
) -> tuple[dict | None, str | None]:
    data = root / "data"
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
    problems = validate_memo(memo_path, record)
    sample_path = root / "samples" / f"{slug}.md"
    if not sample_path.is_file():
        if not allow_missing_samples:
            problems.append("missing sample")
    elif sample_path.read_bytes() != memo_path.read_bytes():
        problems.append("sample mismatch")
    if problems:
        return None, "\n".join(f"{slug}: {problem}" for problem in problems)
    scored = dict(row)
    scored["score"] = total
    scored["score_components"] = points
    scored["htgf_fit"] = _dump_grade(analyst.htgf_fit)
    scored["timing"] = _dump_grade(analyst.timing)
    scored["defensibility"] = _dump_grade(analyst.defensibility)
    scored["risk"] = _dump_grade(analyst.risk)
    scored["pos_asset_light"] = analyst.pos_asset_light
    scored["pos_moat"] = analyst.pos_moat
    scored["fazit"] = analyst.fazit.value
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
        fazit=Fazit(raw["fazit"]),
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


def _record(row: dict) -> Record:
    evidence = []
    for item in row.get("evidence") or []:
        if not isinstance(item, dict):
            continue
        evidence.append(
            Evidence(
                url=item.get("url") or "",
                retrieved_on=item.get("retrieved_on"),
                quote=item.get("quote") or "",
            )
        )
    return Record(
        slug=row.get("slug"),
        name=row.get("name"),
        aliases=row.get("aliases"),
        legal_form=row.get("legal_form"),
        legal_status=row.get("legal_status"),
        city_registered=row.get("city_registered"),
        city_verified=row.get("city_verified"),
        city_source=row.get("city_source"),
        bundesland=row.get("bundesland"),
        hq_country=row.get("hq_country"),
        founded_on=row.get("founded_on"),
        founded_on_basis=row.get("founded_on_basis"),
        founded_source=row.get("founded_source"),
        register=row.get("register"),
        headcount=row.get("headcount"),
        headcount_evidence_url=row.get("headcount_evidence_url"),
        raising=row.get("raising"),
        announced_equity_round=row.get("announced_equity_round"),
        sectors=row.get("sectors"),
        one_liner_en=row.get("one_liner_en"),
        logo_path=row.get("logo_path"),
        logo_source=row.get("logo_source"),
        photo_path=row.get("photo_path"),
        photo_source=row.get("photo_source"),
        photo_checked=row.get("photo_checked"),
        score=row.get("score"),
        score_components=row.get("score_components"),
        htgf_fit=row.get("htgf_fit"),
        timing=row.get("timing"),
        defensibility=row.get("defensibility"),
        risk=row.get("risk"),
        pos_asset_light=row.get("pos_asset_light"),
        pos_moat=row.get("pos_moat"),
        fazit=row.get("fazit"),
        evidence=evidence,
        memo=row.get("memo"),
        domain=row.get("domain"),
    )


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
