"""Enrichment fixtures."""

import json
from pathlib import Path

import pytest

from pipeline.collect import FetchError
from pipeline.enrich import enrich, parse_impressum

FIXTURES = Path(__file__).parent / "fixtures" / "enrich"


def test_impressum_parses_city_and_legal_form():
    parsed = parse_impressum((FIXTURES / "impressum.html").read_text(encoding="utf-8"))
    assert parsed["city"] == "Leipzig"
    assert parsed["legal_form"] == "GmbH"
    assert parsed["german"] is True
    assert parsed["directors"] == ["Ada Lovelace"]


def test_foreign_address_is_not_a_verified_german_seat(tmp_path: Path):
    _write_candidates(
        tmp_path,
        [{"slug": "acme", "name": "Acme Ltd", "domain": "acme.example"}],
    )
    pages = {
        "https://acme.example/": (FIXTURES / "homepage.html").read_text(encoding="utf-8"),
        "https://acme.example/impressum": (FIXTURES / "impressum-foreign.html").read_text(encoding="utf-8"),
        "https://acme.example/team": (FIXTURES / "team.html").read_text(encoding="utf-8"),
    }
    row = _enrich(tmp_path, pages)[0]
    assert row["city_registered"] == "London"
    assert row["city_verified"] is False
    assert row["legal_form"] == "Ltd"
    assert row["city_source"] == "https://acme.example/impressum"


def test_evidence_reaches_three_entries(tmp_path: Path):
    _write_candidates(
        tmp_path,
        [{"slug": "acus", "name": "Acus Laboratories GmbH", "domain": "acus.example"}],
    )
    pages = {
        "https://acus.example/": (FIXTURES / "homepage.html").read_text(encoding="utf-8"),
        "https://acus.example/impressum": (FIXTURES / "impressum.html").read_text(encoding="utf-8"),
        "https://acus.example/team": (FIXTURES / "team.html").read_text(encoding="utf-8"),
    }
    row = _enrich(tmp_path, pages)[0]
    assert row["city_registered"] == "Leipzig"
    assert row["city_verified"] is True
    assert row["city_source"] == "https://acus.example/impressum"
    assert row["legal_form"] == "GmbH"
    assert row["founded_on"] == "2026-03-03"
    assert row["founded_on_basis"] == "artifact"
    assert row["headcount"] == 2
    assert row["one_liner_en"] == "Acus baut Software, die Labornotizen in nachvollziehbare Versuchsberichte für Forschungsteams übersetzt und"
    assert len(row["one_liner_en"].split()) == 12
    assert row["announced_equity_round"] is False
    assert row["funding_hint_url"] is None
    assert row["sectors"] == []
    assert len(row["evidence"]) >= 3
    for item in row["evidence"]:
        assert item["url"].startswith("https://acus.example")
        assert item["retrieved_on"] == "2026-12-09"
        assert item["quote"]


def test_row_without_a_domain_is_skipped_and_counted(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    _write_candidates(
        tmp_path,
        [
            {"slug": "no-domain", "name": "No Domain", "domain": None},
            {"slug": "acus", "name": "Acus Laboratories GmbH", "domain": "acus.example"},
        ],
    )
    pages = {
        "https://acus.example/": (FIXTURES / "homepage.html").read_text(encoding="utf-8"),
        "https://acus.example/impressum": (FIXTURES / "impressum.html").read_text(encoding="utf-8"),
        "https://acus.example/team": (FIXTURES / "team.html").read_text(encoding="utf-8"),
    }

    def getter(url: str) -> str:
        if url in pages:
            return pages[url]
        raise FetchError(f"404 for {url}")

    written, skipped = enrich(tmp_path, limit=25, fetch=getter, today="2026-12-09")
    assert written == 1
    assert skipped == 1
    output = capsys.readouterr().out
    assert "enriched 1" in output
    assert "skipped 1" in output
    saved = [
        json.loads(line)
        for line in (tmp_path / "data" / "enriched.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert [row["slug"] for row in saved] == ["acus"]


def _write_candidates(root: Path, rows: list[dict]) -> None:
    data = root / "data"
    data.mkdir(parents=True)
    data.joinpath("candidates.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in rows),
        encoding="utf-8",
    )


def _enrich(root: Path, pages: dict[str, str]) -> list[dict]:
    def getter(url: str) -> str:
        if url in pages:
            return pages[url]
        raise FetchError(f"404 for {url}")

    enrich(root, limit=25, fetch=getter, today="2026-12-09")
    return [
        json.loads(line)
        for line in (root / "data" / "enriched.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
