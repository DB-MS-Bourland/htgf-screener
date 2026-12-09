"""Build tests."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from pipeline.build import build, main

_EVIDENCE = [
    {"url": "https://a.de", "retrieved_on": "2026-12-09", "quote": "one"},
    {"url": "https://b.de", "retrieved_on": "2026-12-09", "quote": "two"},
    {"url": "https://c.de", "retrieved_on": "2026-12-09", "quote": "three"},
]


def _candidate(slug: str, name: str, city: str = "Leipzig", **extra) -> dict:
    row = {
        "slug": slug,
        "name": name,
        "city_registered": city,
        "hq_country": "DE",
        "city_verified": True,
        "city_source": "https://a.de/impressum",
        "one_liner_en": "Software for a named workflow.",
        "founded_on": "2025-11-02",
        "founded_on_basis": "register",
        "announced_equity_round": False,
        "raising": False,
        "headcount": 3,
        "sectors": ["vertical-software"],
        "evidence": list(_EVIDENCE),
    }
    row.update(extra)
    return row


def _analyst_yaml(slug: str, *, reviewed: bool = True, profile: str = "mid") -> str:
    if profile == "max":
        levels = (
            "deep_pair",
            "system_of_work",
            "dated",
            "pull",
            "costly_to_leave",
            "clear",
        )
    else:
        levels = ("named", "named_workflow", "loose", "path", "early", "plausible")
    team, wedge, timing, distribution, defensibility, fit = levels
    reviewed_on = "2026-12-10" if reviewed else "null"
    return f"""
slug: {slug}
drafted_by: x
drafted_on: "2026-12-09"
reviewed: {str(reviewed).lower()}
reviewed_on: {reviewed_on}
team:
  level: {team}
  justification: why
  evidence_url: https://a.de
wedge:
  level: {wedge}
  justification: why
  evidence_url: https://a.de
timing_score:
  level: {timing}
  justification: why
  evidence_url: https://a.de
distribution:
  level: {distribution}
  justification: why
  evidence_url: https://a.de
defensibility_score:
  level: {defensibility}
  justification: why
  evidence_url: https://a.de
  wrapper: false
fit:
  level: {fit}
  justification: why
  evidence_url: https://a.de
htgf_fit:
  grade: C
  anchor: mid
  justification: why
timing:
  grade: C
  anchor: mid
  justification: why
defensibility:
  grade: C
  anchor: mid
  justification: why
risk:
  grade: B
  anchor: low
  justification: why
pos_asset_light: 0.2
pos_moat: 0.6
fazit: beobachten
fazit_reason: why
next_step: why
"""


def _prepare(root: Path, rows: list[dict], *, analyst: bool = True, memo: bool = True, reviewed: bool = True, profiles: dict[str, str] | None = None) -> None:
    data = root / "data"
    (data / "analyst").mkdir(parents=True)
    (data / "memos").mkdir(parents=True)
    text = "".join(json.dumps(row) + "\n" for row in rows)
    (data / "candidates.jsonl").write_text(text, encoding="utf-8")
    profiles = profiles or {}
    for row in rows:
        slug = row["slug"]
        if analyst:
            (data / "analyst" / f"{slug}.yml").write_text(
                _analyst_yaml(slug, reviewed=reviewed, profile=profiles.get(slug, "mid")),
                encoding="utf-8",
            )
        if memo:
            payload = _memo_bytes()
            (data / "memos" / f"{slug}.md").write_bytes(payload)
            samples = root / "samples"
            samples.mkdir(exist_ok=True)
            (samples / f"{slug}.md").write_bytes(payload)


def _memo_bytes() -> bytes:
    name = "htgf_memo_fixture"
    module = sys.modules.get(name)
    if module is None:
        path = Path(__file__).with_name("test_memo.py")
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        assert spec is not None and spec.loader is not None
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return module.valid_memo().encode("utf-8")


def _slug_groups(text: str) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = {}
    label = ""
    for line in text.splitlines():
        if not line.strip():
            continue
        if line.startswith("  "):
            groups.setdefault(label, []).append(line.strip())
        else:
            label = line.strip()
            groups.setdefault(label, [])
    return groups


def _screened(root: Path) -> list[dict]:
    return json.loads((root / "data" / "screened.json").read_text(encoding="utf-8"))


def _rejections(root: Path) -> list[dict]:
    text = (root / "data" / "rejections.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def test_clean_candidate_is_screened(tmp_path: Path):
    _prepare(tmp_path, [_candidate("acme-gmbh", "Acme GmbH")])
    assert build(tmp_path) == 0
    rows = _screened(tmp_path)
    assert [row["slug"] for row in rows] == ["acme-gmbh"]
    assert _rejections(tmp_path) == []


def test_duplicate_pair_rejects_the_second(tmp_path: Path):
    _prepare(
        tmp_path,
        [
            _candidate("acme-gmbh", "Acme GmbH", "Leipzig"),
            _candidate("acme-two", "  ACME   GmbH ", "leipzig"),
        ],
    )
    assert build(tmp_path) == 0
    assert [row["slug"] for row in _screened(tmp_path)] == ["acme-gmbh"]
    rejected = _rejections(tmp_path)
    assert len(rejected) == 1
    assert rejected[0]["slug"] == "acme-two"
    assert rejected[0]["reason"] == "duplicate"


def test_gate_failure_is_a_rejection(tmp_path: Path):
    _prepare(tmp_path, [_candidate("foreign-gmbh", "Foreign GmbH", hq_country="AT")], analyst=False, memo=False)
    assert build(tmp_path) == 0
    assert _screened(tmp_path) == []
    rejected = _rejections(tmp_path)
    assert len(rejected) == 1
    assert rejected[0]["reason"] == "hq_not_germany"


def test_passer_without_analyst_exits_nonzero(tmp_path: Path):
    _prepare(tmp_path, [_candidate("acme-gmbh", "Acme GmbH")], analyst=False)
    assert build(tmp_path) != 0
    assert not (tmp_path / "data" / "screened.json").exists()


def test_unreviewed_analyst_exits_nonzero(tmp_path: Path):
    _prepare(tmp_path, [_candidate("acme-gmbh", "Acme GmbH")], reviewed=False)
    assert build(tmp_path) != 0
    assert not (tmp_path / "data" / "screened.json").exists()


def test_screened_sorted_by_score_then_slug(tmp_path: Path):
    _prepare(
        tmp_path,
        [
            _candidate("m-gmbh", "M GmbH", "Munich"),
            _candidate("z-gmbh", "Z GmbH", "Dresden"),
            _candidate("a-gmbh", "A GmbH", "Hamburg"),
        ],
        profiles={"a-gmbh": "max", "m-gmbh": "max", "z-gmbh": "mid"},
    )
    assert build(tmp_path) == 0
    assert [row["slug"] for row in _screened(tmp_path)] == ["a-gmbh", "m-gmbh", "z-gmbh"]


def test_sparse_row_rejects_unknown_fields_without_raising(tmp_path: Path):
    enough = {
        "hq_country": "DE",
        "city_verified": True,
        "city_source": "https://a.de/impressum",
        "one_liner_en": "A product.",
        "evidence": [{"url": "https://a.de", "quote": "one"}],
    }
    _prepare(
        tmp_path,
        [
            {"slug": "no-date", "name": "No Date", **enough},
            {
                "slug": "no-headcount",
                "name": "No Headcount",
                "founded_on": "2025-11-02",
                "founded_on_basis": "register",
                **enough,
            },
        ],
        analyst=False,
        memo=False,
    )
    assert build(tmp_path) == 0
    assert _screened(tmp_path) == []
    assert [row["reason"] for row in _rejections(tmp_path)] == [
        "founded_unknown",
        "headcount_unknown",
    ]


def test_funnel_counts_every_gate_and_writes_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    _prepare(
        tmp_path,
        [
            _candidate("acme-gmbh", "Acme GmbH"),
            _candidate("acme-two", "  ACME   GmbH ", "leipzig"),
            _candidate("foreign-gmbh", "Foreign GmbH", hq_country="AT"),
        ],
        analyst=False,
        memo=False,
    )
    with pytest.raises(SystemExit) as caught:
        main(["--funnel", "--root", str(tmp_path)])
    assert caught.value.code == 0
    assert not (tmp_path / "data" / "screened.json").exists()
    assert not (tmp_path / "data" / "rejections.jsonl").exists()
    table = capsys.readouterr().out
    assert "total rows" in table
    assert "unique keys" in table
    lines = {line.split()[0]: int(line.split()[-1]) for line in table.splitlines() if line.strip()}
    assert lines["total"] == 3
    assert lines["unique"] == 2
    assert lines["duplicate"] == 1
    assert lines["hq_not_germany"] == 1
    assert lines["passers"] == 1
    assert lines["founded_too_early"] == 0


def test_funnel_and_funnel_rows_print_together(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    _prepare(
        tmp_path,
        [_candidate("foreign-gmbh", "Foreign GmbH", hq_country="AT")],
        analyst=False,
        memo=False,
    )
    with pytest.raises(SystemExit) as caught:
        main(["--funnel", "--funnel-rows", "--root", str(tmp_path)])
    assert caught.value.code == 0
    output = capsys.readouterr().out
    assert "total rows" in output
    assert _slug_groups(output)["hq_not_germany"] == ["foreign-gmbh"]


def test_funnel_rows_groups_slugs_and_writes_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    _prepare(
        tmp_path,
        [
            _candidate("acme-gmbh", "Acme GmbH"),
            _candidate("acme-two", "  ACME   GmbH ", "leipzig"),
            _candidate("foreign-gmbh", "Foreign GmbH", hq_country="AT", headcount=None),
            _candidate("no-headcount", "No Headcount GmbH", headcount=None),
            _candidate("large-team", "Large Team GmbH", headcount=12),
        ],
        analyst=False,
        memo=False,
    )
    with pytest.raises(SystemExit) as caught:
        main(["--funnel-rows", "--root", str(tmp_path)])
    assert caught.value.code == 0
    assert not (tmp_path / "data" / "screened.json").exists()
    assert not (tmp_path / "data" / "rejections.jsonl").exists()
    groups = _slug_groups(capsys.readouterr().out)
    assert groups["duplicate"] == ["acme-two"]
    assert groups["hq_not_germany"] == ["foreign-gmbh"]
    assert "foreign-gmbh" not in groups["headcount only"]
    assert groups["headcount_unknown"] == ["no-headcount"]
    assert groups["headcount_over_limit"] == ["large-team"]
    assert groups["headcount only"] == ["no-headcount", "large-team"]
    assert "acme-gmbh" not in groups["headcount only"]


def test_input_flag_reads_enriched_for_build_and_funnel(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    _prepare(
        tmp_path,
        [_candidate("from-candidates", "From Candidates GmbH")],
        analyst=False,
        memo=False,
    )
    enriched = _candidate("from-enriched", "From Enriched GmbH", hq_country="AT")
    (tmp_path / "data" / "enriched.jsonl").write_text(json.dumps(enriched) + "\n", encoding="utf-8")
    with pytest.raises(SystemExit) as caught:
        main(["--funnel", "--input", "data/enriched.jsonl", "--root", str(tmp_path)])
    assert caught.value.code == 0
    lines = {
        line.split()[0]: int(line.split()[-1])
        for line in capsys.readouterr().out.splitlines()
        if line.strip()
    }
    assert lines["total"] == 1
    assert lines["hq_not_germany"] == 1
    assert lines["passers"] == 0
    with pytest.raises(SystemExit) as caught:
        main(["--input", "data/enriched.jsonl", "--root", str(tmp_path)])
    assert caught.value.code == 0
    assert [row["slug"] for row in _rejections(tmp_path)] == ["from-enriched"]
    assert _screened(tmp_path) == []


def test_check_writes_nothing(tmp_path: Path):
    _prepare(tmp_path, [_candidate("acme-gmbh", "Acme GmbH")])
    with pytest.raises(SystemExit) as caught:
        main(["--check", "--root", str(tmp_path)])
    assert caught.value.code == 0
    assert not (tmp_path / "data" / "screened.json").exists()
    assert not (tmp_path / "data" / "rejections.jsonl").exists()
