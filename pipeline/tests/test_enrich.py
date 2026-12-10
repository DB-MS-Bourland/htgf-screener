"""Enrichment fixtures."""

import json
from pathlib import Path

import pytest

from pipeline.collect import USER_AGENT, FetchError
from pipeline.enrich import (
    cdx_url,
    enrich,
    hn_search_url,
    is_round_hit,
    main,
    news_rss_url,
    one_liner,
    parse_hn,
    parse_impressum,
    parse_news_rss,
)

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


def test_round_headline_matches(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    body = (FIXTURES / "round-headline.xml").read_text(encoding="utf-8")
    parsed = parse_news_rss(body)
    assert parsed[0]["title"] == "Northwind announces a pre-seed financing round"
    assert is_round_hit("Northwind", parsed[0]["text"]) is True
    assert is_round_hit("Northwind", "Northwind announces a pre-seed") is True
    assert is_round_hit("Northwind", "Northwind announces financing") is True
    assert is_round_hit("Northwind", "Northwind announces a round") is True
    assert is_round_hit("Northwind", "Northwind announces a seed") is True
    assert is_round_hit("Northwind", parsed[1]["text"]) is False
    before = _round_company(tmp_path, "northwind", "Northwind")
    seen = _install_round_fetch(
        monkeypatch,
        "Northwind",
        hn='{"hits": []}',
        news=body,
    )
    main(["--rounds", "northwind", "--root", str(tmp_path)])
    main(["--rounds", "northwind", "--root", str(tmp_path)])
    assert seen == [hn_search_url("Northwind"), news_rss_url("Northwind")] * 2
    assert (tmp_path / "data" / "candidates.jsonl").read_text(encoding="utf-8") == before
    assert not (tmp_path / "data" / "enriched.jsonl").exists()
    saved = _round_lines(tmp_path)
    assert len(saved) == 1
    assert saved[0]["slug"] == "northwind"
    assert saved[0]["announced_equity_round"] is True
    assert saved[0]["url"] == "https://news.example/northwind-round"
    assert saved[0]["title"] == "Northwind announces a pre-seed financing round"


def test_unrelated_headline_does_not_match(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    body = (FIXTURES / "unrelated-headline.json").read_text(encoding="utf-8")
    parsed = parse_hn(body)
    assert parsed[0]["title"] == "Northwind ships a lab notebook"
    assert is_round_hit("Northwind", parsed[0]["text"]) is False
    _round_company(tmp_path, "northwind", "Northwind")
    seen = _install_round_fetch(
        monkeypatch,
        "Northwind",
        hn=body,
        news='<?xml version="1.0"?><rss version="2.0"><channel></channel></rss>',
    )
    main(["--rounds", "northwind", "--root", str(tmp_path)])
    assert seen == [hn_search_url("Northwind"), news_rss_url("Northwind")]
    assert (tmp_path / "data" / "round_hits.jsonl").is_file()
    assert _round_lines(tmp_path) == []


def test_generic_name_with_no_round_does_not_match(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    body = (FIXTURES / "generic-name.xml").read_text(encoding="utf-8")
    parsed = parse_news_rss(body)
    assert parsed[0]["title"] == "Labs opens a Berlin office"
    assert is_round_hit("Labs", parsed[0]["text"]) is False
    _round_company(tmp_path, "labs", "Labs")
    seen = _install_round_fetch(
        monkeypatch,
        "Labs",
        hn='{"hits": []}',
        news=body,
    )
    main(["--rounds", "labs", "--root", str(tmp_path)])
    assert seen == [hn_search_url("Labs"), news_rss_url("Labs")]
    assert (tmp_path / "data" / "round_hits.jsonl").is_file()
    assert _round_lines(tmp_path) == []


def test_near_miss_name_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    assert is_round_hit("geteddy", "Getteddy raises a seed round") is False
    assert is_round_hit("getteddy", "Geteddy closes a seed investment") is False
    assert is_round_hit("eddy", "Geteddy raises seed funding") is False
    assert is_round_hit("geteddy", "Geteddyx raises a seed round") is False
    assert is_round_hit("geteddy", "Geteddy raises a seed round") is True
    assert is_round_hit("Geteddy", "Geteddy sichert 3 Mio. Kapital") is True
    assert is_round_hit("Geteddy", "Geteddy launches in Berlin") is False
    news = """<?xml version="1.0"?><rss version="2.0"><channel>
      <item>
        <title>Getteddy raises a seed round</title>
        <link>https://news.example/getteddy</link>
        <description>Getteddy raises a seed round.</description>
      </item>
    </channel></rss>"""
    _round_company(tmp_path, "geteddy", "Geteddy")
    seen = _install_round_fetch(monkeypatch, "Geteddy", hn='{"hits": []}', news=news)
    main(["--rounds", "geteddy", "--root", str(tmp_path)])
    assert seen == [hn_search_url("Geteddy"), news_rss_url("Geteddy")]
    assert (tmp_path / "data" / "round_hits.jsonl").is_file()
    assert _round_lines(tmp_path) == []


def test_news_rss_quotes_the_name_and_uses_german_locale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    url = news_rss_url("Geteddy")
    assert url == "https://news.google.com/rss/search?q=%22Geteddy%22&hl=de&gl=DE&ceid=DE:de"
    assert hn_search_url("Quinta Digital") == (
        "https://hn.algolia.com/api/v1/search?query=%22Quinta+Digital%22"
    )
    calls: list[tuple[str, dict | None]] = []

    class Response:
        def __init__(self, body: bytes):
            self.status_code = 200
            self.encoding = "utf-8"
            self.content = body

    def fake_get(request_url, headers=None, timeout=None):
        calls.append((request_url, headers))
        if "algolia" in request_url:
            return Response(b'{"hits":[]}')
        return Response(b'<?xml version="1.0"?><rss version="2.0"><channel></channel></rss>')

    monkeypatch.setattr("pipeline.enrich.requests.get", fake_get)
    monkeypatch.setattr("pipeline.enrich._PAUSE_S", 0)
    monkeypatch.setattr("pipeline.enrich._last_fetch_at", None)
    _round_company(tmp_path, "geteddy", "Geteddy")
    main(["--rounds", "geteddy", "--root", str(tmp_path)])
    assert [call[0] for call in calls] == [hn_search_url("Geteddy"), url]
    headers = calls[1][1]
    assert headers is not None
    assert headers["User-Agent"] == USER_AGENT
    assert headers["User-Agent"].startswith("Mozilla/5.0")
    assert (tmp_path / "data" / "round_hits.jsonl").is_file()
    assert _round_lines(tmp_path) == []


def _install_round_fetch(monkeypatch: pytest.MonkeyPatch, name: str, *, hn: str, news: str) -> list[str]:
    bodies = {hn_search_url(name): hn, news_rss_url(name): news}
    seen: list[str] = []

    def fake(url: str) -> str:
        seen.append(url)
        if url not in bodies:
            raise AssertionError(url)
        return bodies[url]

    def offline(*_args, **_kwargs):
        raise AssertionError("network")

    monkeypatch.setattr("pipeline.enrich._fetch", fake)
    monkeypatch.setattr("pipeline.enrich.requests.get", offline)
    return seen


def _round_company(root: Path, slug: str, name: str) -> str:
    _write_candidates(
        root,
        [{"slug": slug, "name": name, "domain": f"{slug}.example", "announced_equity_round": False}],
    )
    return (root / "data" / "candidates.jsonl").read_text(encoding="utf-8")


def _round_lines(root: Path) -> list[dict]:
    path = root / "data" / "round_hits.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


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
