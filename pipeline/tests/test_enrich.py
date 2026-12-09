"""Enrichment fixtures."""

import json
from pathlib import Path

import pytest

from pipeline.collect import FetchError
from pipeline.enrich import cdx_url, enrich, main, one_liner, parse_impressum

FIXTURES = Path(__file__).parent / "fixtures" / "enrich"


def test_impressum_parses_city_and_legal_form():
    parsed = parse_impressum((FIXTURES / "impressum.html").read_text(encoding="utf-8"))
    assert parsed["city"] == "Leipzig"
    assert parsed["legal_form"] == "GmbH"
    assert parsed["german"] is True
    assert parsed["directors"] == ["Ada Lovelace"]


def test_hq_country_is_de_only_when_the_seat_is_verified(tmp_path: Path):
    german = _pages("acus.example")
    row = _enrich(tmp_path, german, domain="acus.example")[0]
    assert row["city_verified"] is True
    assert row["hq_country"] == "DE"

    foreign_root = tmp_path / "foreign"
    foreign = {
        "https://acme.example/": (FIXTURES / "homepage.html").read_text(encoding="utf-8"),
        "https://acme.example/impressum": (FIXTURES / "impressum-foreign.html").read_text(encoding="utf-8"),
    }
    row = _enrich(foreign_root, foreign, domain="acme.example", slug="acme")[0]
    assert row["city_verified"] is False
    assert row["hq_country"] is None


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
    assert row["hq_country"] is None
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
    assert row["hq_country"] == "DE"
    assert row["city_source"] == "https://acus.example/impressum"
    assert row["legal_form"] == "GmbH"
    assert row["founded_on"] == "2026-03-03"
    assert row["founded_on_basis"] == "artifact"
    assert row["headcount"] == 2
    assert row["one_liner_en"] == "Acus baut Software, die Labornotizen in nachvollziehbare Versuchsberichte für Forschungsteams übersetzt und ablegt."
    assert row["announced_equity_round"] is False
    assert row["funding_hint_url"] is None
    assert row["sectors"] == []
    assert len(row["evidence"]) >= 3
    for item in row["evidence"]:
        assert item["url"].startswith("https://acus.example")
        assert item["retrieved_on"] == "2026-12-09"
        assert item["quote"]


def test_wayback_capture_sets_founded_on(tmp_path: Path):
    archive = cdx_url("acus.example")
    pages = _pages("acus.example")
    pages[archive] = '[["timestamp"],["20260315120000"]]'
    row = _enrich(tmp_path, pages, domain="acus.example")[0]
    assert row["founded_on"] == "2026-03-15"
    assert row["founded_on_basis"] == "artifact"
    assert row["founded_source"] == archive
    assert any(item["url"] == archive and item["quote"] == "2026-03-15" for item in row["evidence"])


def test_early_wayback_capture_is_still_written(tmp_path: Path):
    archive = cdx_url("acus.example")
    pages = _pages("acus.example")
    pages[archive] = '[["timestamp"],["20180601030500"]]'
    row = _enrich(tmp_path, pages, domain="acus.example")[0]
    assert row["founded_on"] == "2018-06-01"
    assert row["founded_on_basis"] == "artifact"
    assert row["founded_source"] == archive


def test_one_liner_keeps_the_full_first_sentence():
    assert one_liner("Labs ship faster. The rest of this description keeps going well past twelve words today.") == "Labs ship faster."
    longer = "alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima mike"
    assert one_liner(longer) == longer
    assert one_liner("Supercalifragilistic") == "Supercalifragilistic"


def test_impressum_directors_count_when_there_is_no_team_page(tmp_path: Path):
    pages = {
        "https://acus.example/": (FIXTURES / "homepage.html").read_text(encoding="utf-8"),
        "https://acus.example/impressum": (FIXTURES / "impressum.html").read_text(encoding="utf-8"),
    }
    row = _enrich(tmp_path, pages, domain="acus.example")[0]
    assert row["headcount"] == 1
    assert row["headcount_evidence_url"] == "https://acus.example/impressum"
    assert any(
        item["url"].endswith("/impressum") and "no team page" in item["quote"] and "Ada Lovelace" in item["quote"]
        for item in row["evidence"]
    )


def test_sector_keywords_match_the_homepage_description(tmp_path: Path):
    homepage = """
    <html><head>
      <meta name="description" content="Spatial AR for an LLM agent using RAG, quantum analog chips, legal work, fintech payments, and energy climate models." />
    </head><body><p>Robot software is mentioned only outside the description, in this paragraph about the lab.</p></body></html>
    """
    pages = {
        "https://acus.example/": homepage,
        "https://acus.example/impressum": (FIXTURES / "impressum.html").read_text(encoding="utf-8"),
    }
    row = _enrich(tmp_path, pages, domain="acus.example")[0]
    assert row["sectors"] == [
        "applied-llm",
        "infrastructure-ml",
        "computer-vision",
        "climate-software",
        "fintech-ai",
        "legal-ai",
    ]
    assert "robotics-software" not in row["sectors"]


def test_short_evidence_gains_cdx_and_sitemap_urls(tmp_path: Path):
    pages = {"https://thin.example/": (FIXTURES / "homepage.html").read_text(encoding="utf-8")}
    row = _enrich(tmp_path, pages, domain="thin.example", slug="thin")[0]
    urls = [item["url"] for item in row["evidence"]]
    assert cdx_url("thin.example") in urls
    assert "https://thin.example/sitemap.xml" in urls
    assert len(row["evidence"]) >= 3


def test_source_filter_keeps_named_channels(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _write_candidates(
        tmp_path,
        [
            {"slug": "sprind-co", "name": "Sprind", "domain": "sprind.example", "source_channel": "sprind"},
            {"slug": "hub", "name": "Hub", "domain": "hub.example", "source_channel": "dehub"},
            {"slug": "no-domain", "name": "No Domain", "domain": None, "source_channel": "accelerator"},
            {"slug": "accel", "name": "Accel", "domain": "accel.example", "source_channel": "accelerator"},
        ],
    )
    pages = {}
    for domain in ("hub.example", "accel.example"):
        pages.update(_pages(domain))

    def getter(url: str) -> str:
        if "sprind.example" in url:
            raise AssertionError(url)
        if url in pages:
            return pages[url]
        raise FetchError(f"404 for {url}")

    written, skipped = enrich(
        tmp_path,
        limit=10,
        fetch=getter,
        today="2026-12-09",
        sources=["accelerator", "dehub"],
    )
    assert written == 2
    assert skipped == 1
    saved = [
        json.loads(line)
        for line in (tmp_path / "data" / "enriched.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert [row["slug"] for row in saved] == ["hub", "accel"]

    (tmp_path / "data" / "candidates.jsonl").write_text(
        "".join(
            json.dumps(row) + "\n"
            for row in (
                {"slug": "sprind-co", "name": "Sprind", "domain": "sprind.example", "source_channel": "sprind"},
                {"slug": "no-domain", "name": "No Domain", "domain": None, "source_channel": "accelerator"},
                {"slug": "manual", "name": "Manual", "domain": None, "source_channel": "linkedin_manual"},
            )
        ),
        encoding="utf-8",
    )

    def refuse(url: str) -> str:
        raise AssertionError(url)

    monkeypatch.setattr("pipeline.enrich._fetch", refuse)
    main(["--source", "linkedin_manual", "--source", "accelerator", "--root", str(tmp_path), "--limit", "10"])
    output = (tmp_path / "data" / "enriched.jsonl").read_text(encoding="utf-8")
    assert output == ""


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


def _pages(domain: str) -> dict[str, str]:
    return {
        f"https://{domain}/": (FIXTURES / "homepage.html").read_text(encoding="utf-8"),
        f"https://{domain}/impressum": (FIXTURES / "impressum.html").read_text(encoding="utf-8"),
        f"https://{domain}/team": (FIXTURES / "team.html").read_text(encoding="utf-8"),
    }


def _enrich(root: Path, pages: dict[str, str], *, domain: str = "acus.example", slug: str = "acus") -> list[dict]:
    if not (root / "data" / "candidates.jsonl").exists():
        _write_candidates(root, [{"slug": slug, "name": slug, "domain": domain}])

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
