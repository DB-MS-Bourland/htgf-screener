"""Memo validation tests."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from pipeline.build import build, main
from pipeline.memo import SECTIONS, counted_words, parse, validate_memo


def bodies() -> dict[str, str]:
    grades = "\n".join(
        f"### {name}\n{letter} knapp Beleg [1]"
        for name, letter in (
            ("HTGF Fit", "C"),
            ("Timing", "C"),
            ("Defensibility", "D"),
            ("Risiko", "B"),
        )
    )
    return {
        "Masthead": "Acme Leipzig 2025 Produkt [1]",
        "Bewertung": grades,
        "Positionierung": "Quadrant links unten [1]",
        "These": "Enge These mit Beleg [1]",
        "Markt und Größe": "Zehn mal hundert ergibt tausend [1]",
        "Wettbewerb": "\n".join(
            [
                "| Name | Fokus | Finanzierung | Abgrenzung |",
                "| --- | --- | --- | --- |",
                "| Nord | Fokus | keine | Abgrenzung [1] |",
            ]
        ),
        "Team": "Ada Rolle Register [1]",
        "Warum jetzt": "Pflicht ab Datum [1]",
        "Risiken": "Ein Risiko bleibt [1]",
        "Offene Fragen": "- Eine offene Frage [1]",
        "Was den Deal killt": "Kein Pilot bis Juni [1]",
        "AI-Act": ":::\nlimited\n:::\nEinordnung knapp [1]",
        "Mögliche Co-Investoren": "Aus dem Kontext [1]",
        "Fazit": ":::\nbeobachten\n:::\nEin Satz und Schritt [1]",
    }


def valid_memo(overrides: dict[str, str] | None = None) -> str:
    sections = bodies()
    if overrides:
        sections.update(overrides)
    lines = ["Software for a named workflow.", ""]
    for name in SECTIONS:
        lines.extend([f"## {name}", sections[name], ""])
    lines.extend(["[1] https://a.de", "[2] https://b.de", "[3] https://c.de"])
    return "\n".join(lines) + "\n"


def _record(*, city_verified: bool = True, evidence_count: int = 3) -> SimpleNamespace:
    return SimpleNamespace(
        city_verified=city_verified,
        evidence=[{"url": f"https://e{i}.de"} for i in range(evidence_count)],
    )


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "memo.md"
    path.write_text(text, encoding="utf-8")
    return path


def test_valid_memo_returns_empty(tmp_path: Path):
    text = valid_memo()
    assert list(parse(text)) == list(SECTIONS)
    assert all("https://" not in body for body in parse(text).values())
    longer = text.replace("Software for a named workflow.", " ".join(["english"] * 40), 1)
    assert counted_words(longer) == counted_words(text)
    with_urls = text + "".join(f"[{i}] https://a.de/{'x' * 40}\n" for i in range(1, 20))
    assert counted_words(with_urls) == counted_words(text)
    assert validate_memo(_write(tmp_path, text), _record()) == []


def test_851_words_is_a_problem(tmp_path: Path):
    gap = 851 - counted_words(valid_memo())
    assert gap > 0
    text = valid_memo({"Wettbewerb": bodies()["Wettbewerb"] + " " + " ".join(["wort"] * gap)})
    assert counted_words(text) == 851
    problems = validate_memo(_write(tmp_path, text), _record())
    assert "851 words exceeds 850" in problems


def test_section_over_budget_is_a_problem(tmp_path: Path):
    text = valid_memo({"These": " ".join(["wort"] * 71) + " [1]"})
    problems = validate_memo(_write(tmp_path, text), _record())
    assert "These has 71 words, budget 70" in problems
    assert not any("exceeds 850" in problem for problem in problems)


def test_dropped_marker_is_a_problem(tmp_path: Path):
    text = valid_memo({"These": "Enge These ohne Beleg"})
    problems = validate_memo(_write(tmp_path, text), _record())
    assert "These has no marker" in problems


def test_marker_without_evidence_is_a_problem(tmp_path: Path):
    text = valid_memo({"These": "Enge These mit Beleg [4]"})
    problems = validate_memo(_write(tmp_path, text), _record())
    assert "marker [4] has no evidence entry" in problems


def test_unpaired_callout_is_a_problem(tmp_path: Path):
    text = valid_memo({"Masthead": "Acme Leipzig 2025 Produkt [1]\n:::"})
    problems = validate_memo(_write(tmp_path, text), _record())
    assert "unpaired :::" in problems


def test_unverified_city_without_bullet_is_a_problem(tmp_path: Path):
    problems = validate_memo(_write(tmp_path, valid_memo()), _record(city_verified=False))
    assert "Offene Fragen missing unverifiziert" in problems


def test_write_renders_a_valid_memo(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    from pipeline.memo import main, write

    slug = "acme-gmbh"
    data = tmp_path / "data"
    data.mkdir()
    row = {
        "slug": slug,
        "name": "Acme GmbH",
        "legal_form": "GmbH",
        "city_registered": "Leipzig",
        "city_verified": False,
        "city_source": "https://a.de/impressum",
        "founded_on": "2025-11-02",
        "founded_on_basis": "artifact",
        "founded_source": "https://b.de/found",
        "headcount": 3,
        "headcount_evidence_url": "https://c.de/team",
        "one_liner_en": "Software for a named workflow.",
        "description_raw": "Acme baut Software für einen benannten Ablauf.",
        "managing_directors": ["Ada"],
        "evidence": [
            {"url": "https://a.de", "quote": "Produkt"},
            {"url": "https://a.de/impressum", "quote": "Leipzig"},
            {"url": "https://b.de/found", "quote": "2025-11-02"},
            {"url": "https://c.de/team", "quote": "Ada, Gründerin"},
        ],
    }
    (data / "enriched.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    path = write(slug, tmp_path)
    assert path == data / "memos" / f"{slug}.md"
    assert validate_memo(path, _record(city_verified=False, evidence_count=4)) == []
    assert main(["--write", slug, "--root", str(tmp_path)]) == 1
    assert "memo exists" in capsys.readouterr().err
    assert main(["--write", slug, "--root", str(tmp_path), "--force"]) == 0


def test_sample_mismatch_and_allow_missing(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    slug = "acme-gmbh"
    data = tmp_path / "data"
    (data / "analyst").mkdir(parents=True)
    (data / "memos").mkdir(parents=True)
    row = {
        "slug": slug,
        "name": "Acme GmbH",
        "city_registered": "Leipzig",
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
        "evidence": [
            {"url": "https://a.de", "quote": "one"},
            {"url": "https://b.de", "quote": "two"},
            {"url": "https://c.de", "quote": "three"},
        ],
    }
    (data / "candidates.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    (data / "analyst" / f"{slug}.yml").write_text(
        f"""
slug: {slug}
drafted_by: x
drafted_on: "2026-12-09"
reviewed: true
reviewed_on: "2026-12-10"
team:
  level: named
  justification: why
  evidence_url: https://a.de
wedge:
  level: named_workflow
  justification: why
  evidence_url: https://a.de
timing_score:
  level: loose
  justification: why
  evidence_url: https://a.de
distribution:
  level: path
  justification: why
  evidence_url: https://a.de
defensibility_score:
  level: early
  justification: why
  evidence_url: https://a.de
  wrapper: false
fit:
  level: plausible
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
""",
        encoding="utf-8",
    )
    memo = valid_memo().encode("utf-8")
    memo_path = data / "memos" / f"{slug}.md"
    memo_path.write_bytes(memo)
    sample = tmp_path / "samples" / f"{slug}.md"
    sample.parent.mkdir()
    sample.write_bytes(memo + b"\n")

    assert build(tmp_path, allow_missing_samples=True) != 0
    assert "sample mismatch" in capsys.readouterr().err

    sample.unlink()
    assert build(tmp_path) != 0
    assert "missing sample" in capsys.readouterr().err
    assert build(tmp_path, allow_missing_samples=True) == 0
    with pytest.raises(SystemExit) as caught:
        main(["--root", str(tmp_path), "--check", "--allow-missing-samples"])
    assert caught.value.code == 0
