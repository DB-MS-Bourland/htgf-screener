"""Collector helper and Startupdetector fixtures."""

import json
import logging
from pathlib import Path

import pytest

from urllib.parse import urlsplit

from pipeline.collect import FetchError, require_citable, run, slugify
from pipeline.collect import accelerator, alumni, dehub, linkedin_google, sprind, startupdetector, university
from pipeline.collect.startupdetector import parse_profile

FIXTURES = Path(__file__).parent / "fixtures" / "startupdetector"
NOW = "2026-12-09T12:00:00+00:00"
PROFILES = {
    "https://www.startupdetector.de/startup/mueller-gmbh/": "mueller.html",
    "https://www.startupdetector.de/startup/mueller-tools/": "mueller-tools.html",
    "https://www.startupdetector.de/startup/nordlicht/": "nordlicht.html",
}


def _text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def _fetch():
    def getter(url: str) -> str:
        if url == startupdetector.LISTING_URL:
            return _text("listing-empty.html")
        if url == startupdetector.SITEMAP_INDEX:
            return _text("sitemap-index.xml")
        if url == startupdetector.STARTUP_SITEMAP:
            return _text("startup-sitemap.xml")
        if url.endswith("/broken/"):
            raise FetchError(f"500 for {url}")
        name = PROFILES.get(url)
        if name is None:
            raise FetchError(f"404 for {url}")
        return _text(name)

    return getter


def test_slug_normalises_umlauts_and_gmbh_suffix():
    assert slugify("Müller GmbH") == "mueller"
    assert slugify("Söhne GmbH & Co. KG") == "soehne"
    assert slugify("Größe UG (haftungsbeschränkt)") == "groesse"


def test_sparse_row_leaves_unfilled_fields_none():
    row = parse_profile(_text("mueller.html"), "https://www.startupdetector.de/startup/mueller-gmbh/", NOW)
    assert row is not None
    assert row["slug"] == "mueller"
    assert row["name"] == "Müller GmbH"
    assert row["domain"] == "mueller.example"
    assert row["source_channel"] == "startupdetector"
    assert row["description_raw"] == "Baut Werkzeuge für Werkstätten."
    filled = {
        "slug",
        "name",
        "domain",
        "source_channel",
        "source_url",
        "description_raw",
        "fetched_at",
    }
    for field, value in row.items():
        if field not in filled:
            assert value is None


def test_domain_strips_scheme_and_www_and_is_null_without_one():
    linked = parse_profile(
        _text("domain-www.html"),
        "https://www.startupdetector.de/startup/example/",
        NOW,
    )
    assert linked is not None
    assert linked["domain"] == "example.com"
    unlinked = parse_profile(
        _text("domain-none.html"),
        "https://www.startupdetector.de/startup/ohne-seite/",
        NOW,
    )
    assert unlinked is not None
    assert unlinked["domain"] is None


def test_fetch_error_is_logged_and_skipped(caplog: pytest.LogCaptureFixture):
    with caplog.at_level(logging.WARNING):
        rows = startupdetector.collect(50, fetch=_fetch(), now=NOW)
    assert [row["slug"] for row in rows] == ["mueller", "mueller-tools", "nordlicht"]
    assert any("broken" in message for message in caplog.messages)


def test_duplicate_domains_collapse(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    count = run(startupdetector, 50, root=tmp_path, fetch=_fetch(), now=NOW)
    lines = [
        json.loads(line)
        for line in (tmp_path / "data" / "candidates.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert count == 2
    assert [row["slug"] for row in lines] == ["mueller", "nordlicht"]
    assert [row["domain"] for row in lines] == ["mueller.example", "nordlicht.example"]
    assert capsys.readouterr().out.strip() == "startupdetector 2"


def test_sprind_extracts_name_and_domain_and_stops_on_a_repeated_page(monkeypatch):
    page1 = "https://example.test/projekte"
    page2 = "https://example.test/projekte?page=2"
    monkeypatch.setattr(sprind, "LISTINGS", (page1,))
    calls: list[str] = []

    def getter(url: str) -> str:
        calls.append(url)
        if url == page1:
            return (FIXTURES.parent / "sprind" / "page1.html").read_text(encoding="utf-8")
        if url == page2:
            return (FIXTURES.parent / "sprind" / "page2.html").read_text(encoding="utf-8")
        raise FetchError(f"500 for {url}")

    rows = sprind.collect(100, fetch=getter, now=NOW)
    assert calls == [page1, page2]
    assert [(row["name"], row["domain"]) for row in rows] == [
        ("CPTx", "cptx.bio"),
        ("Verbund Alpha", None),
        ("Beta Works", "beta.example"),
    ]
    assert rows[1]["description_raw"] == "Ein Konsortium ohne eigene Seite."
    assert {row["source_channel"] for row in rows} == {"sprind"}
    assert rows[1]["city_registered"] is None


def test_university_extracts_domain_keeps_missing_link_and_skips_a_dead_target(
    monkeypatch, caplog: pytest.LogCaptureFixture
):
    one = "https://example.test/one"
    dead = "https://example.test/dead"
    two = "https://example.test/two"
    monkeypatch.setattr(
        university,
        "TARGETS",
        {"one": one, "dead": dead, "two": two},
    )
    calls: list[str] = []

    def getter(url: str) -> str:
        calls.append(url)
        if url == one:
            return (FIXTURES.parent / "university" / "one.html").read_text(encoding="utf-8")
        if url == two:
            return (FIXTURES.parent / "university" / "two.html").read_text(encoding="utf-8")
        raise FetchError(f"500 for {url}")

    with caplog.at_level(logging.WARNING):
        rows = university.collect(150, fetch=getter, now=NOW)
    assert calls == [one, dead, two]
    assert [(row["name"], row["domain"]) for row in rows] == [
        ("Acus Laboratories GmbH", "acuslabs.com"),
        ("NexWafe GmbH", None),
        ("Beta Works GmbH", "beta.example"),
    ]
    assert rows[1]["description_raw"] == "Produktion von Siliziumwafern."
    assert rows[1]["source_channel"] == "university"
    assert rows[1]["city_registered"] is None
    assert any("dead" in message for message in caplog.messages)


def test_university_limit_is_per_target_and_second_pages_wait(monkeypatch):
    first = "https://example.test/a"
    second = "https://example.test/a?page=2"
    other = "https://example.test/b"
    monkeypatch.setattr(university, "TARGETS", {"a": first, "b": other})
    pages = {
        first: (
            '<a href="https://alpha.example">Alpha GmbH</a>'
            '<a class="next" href="?page=2">next</a>'
        ),
        second: '<a href="https://alpha-two.example">Alpha Two GmbH</a>',
        other: '<a href="https://beta.example">Beta GmbH</a>',
    }
    calls: list[str] = []

    def getter(url: str) -> str:
        calls.append(url)
        return pages[url]

    rows = university.collect(1, fetch=getter, now=NOW)
    assert calls == [first, other]
    assert [row["name"] for row in rows] == ["Alpha GmbH", "Beta GmbH"]

    calls.clear()
    rows = university.collect(2, fetch=getter, now=NOW)
    assert calls == [first, other, second]
    assert [row["name"] for row in rows] == ["Alpha GmbH", "Beta GmbH", "Alpha Two GmbH"]

    monkeypatch.setattr(university, "MAX_ROWS", 1)
    calls.clear()
    assert [row["name"] for row in university.collect(5, fetch=getter, now=NOW)] == ["Alpha GmbH"]


def test_university_sitemap_skips_news_and_press_pages(monkeypatch):
    sitemap = "https://ellis.eu/sitemap.xml"
    news = "https://ellis.eu/news/launch"
    press = "https://ellis.eu/press/note"
    page = "https://ellis.eu/research/sites/unit-berlin"
    other = "https://example.test/b"
    monkeypatch.setattr(university, "TARGETS", {"ellis": sitemap, "b": other})
    xml = (
        '<?xml version="1.0"?><urlset>'
        f"<url><loc>{news}</loc></url>"
        f"<url><loc>{page}</loc></url>"
        f"<url><loc>{press}</loc></url>"
        "</urlset>"
    )
    calls: list[str] = []

    def getter(url: str) -> str:
        calls.append(url)
        if url == sitemap:
            return xml
        if url == other:
            return '<a href="https://beta.example">Beta GmbH</a>'
        if url == page:
            return '<a href="https://www.unit-berlin.example/">Unit Berlin GmbH</a>'
        raise AssertionError(url)

    rows = university.collect(10, fetch=getter, now=NOW)
    assert calls == [sitemap, other, page]
    assert [(row["name"], row["domain"]) for row in rows] == [
        ("Beta GmbH", "beta.example"),
        ("Unit Berlin GmbH", "unit-berlin.example"),
    ]


def test_accelerator_extracts_domain_keeps_missing_link_and_skips_a_dead_target(
    monkeypatch, caplog: pytest.LogCaptureFixture
):
    one = "https://example.test/one"
    dead = "https://example.test/dead"
    two = "https://example.test/two"
    monkeypatch.setattr(accelerator, "TARGETS", {"one": one, "dead": dead, "two": two})
    calls: list[str] = []

    def getter(url: str, data=None) -> str:
        calls.append(url)
        if url == one:
            return (FIXTURES.parent / "accelerator" / "one.html").read_text(encoding="utf-8")
        if url == two:
            return (FIXTURES.parent / "accelerator" / "two.html").read_text(encoding="utf-8")
        raise FetchError(f"500 for {url}")

    with caplog.at_level(logging.WARNING):
        rows = accelerator.collect(12, fetch=getter, now=NOW)
    assert calls == [one, dead, two]
    assert [(row["name"], row["domain"], row["description_raw"]) for row in rows] == [
        ("Acus Laboratories GmbH", "acuslabs.com", "Spin-off software."),
        ("NexWafe GmbH", None, "Produktion von Siliziumwafern."),
        ("Beta Works GmbH", "beta.example", "A second cohort company."),
    ]
    assert rows[1]["source_channel"] == "accelerator"
    assert rows[1]["city_registered"] is None
    assert any("dead" in message for message in caplog.messages)


def test_accelerator_uses_the_sitemap_when_the_listing_has_no_companies(monkeypatch):
    root = "https://example.test/startups"
    sitemap = "https://example.test/sitemap.xml"
    company = "https://example.test/portfolio/stromdao"
    monkeypatch.setattr(accelerator, "TARGETS", {"spinlab": root})
    xml = (
        '<?xml version="1.0"?><urlset>'
        "<url><loc>https://example.test/blog/news</loc></url>"
        f"<url><loc>{company}</loc></url>"
        "</urlset>"
    )
    calls: list[str] = []

    def getter(url: str, data=None) -> str:
        calls.append(url)
        if url == root:
            return "<html><body><h1>Our startup portfolio</h1></body></html>"
        if url == sitemap:
            return xml
        if url == company:
            return (
                "<h1>STROMDAO</h1>"
                "<p>STROMDAO builds a network for energy market transactions.</p>"
                '<a href="https://stromdao.de/">Click here to visit the website</a>'
            )
        raise AssertionError(url)

    rows = accelerator.collect(12, fetch=getter, now=NOW)
    assert calls == [root, sitemap, company]
    assert [(row["name"], row["domain"]) for row in rows] == [("STROMDAO", "stromdao.de")]
    assert rows[0]["description_raw"].startswith("STROMDAO builds")


def test_source_url_is_a_page_and_never_an_endpoint(monkeypatch):
    portfolio = "https://www.joinef.com/portfolio/"
    monkeypatch.setattr(accelerator, "TARGETS", {"entrepreneur-first-berlin": portfolio})
    html = """
    <div class="tile tile--company">
      <div data-companyslug="alcemy"></div>
      <h4 class="tile__name">Alcemy</h4>
      <a class="locationtag">Berlin</a>
      <div class="tile__description">Cement.</div>
    </div>
    <div class="tile tile--company">
      <div data-companyslug="missing"></div>
      <h4 class="tile__name">Missing Co</h4>
      <a class="locationtag">Berlin</a>
    </div>
    """
    calls: list[str] = []

    def getter(url: str, data=None) -> str:
        calls.append(url)
        if url == portfolio:
            return html
        if url == "https://www.joinef.com/companies/alcemy/":
            return "<h1>Alcemy</h1>"
        raise FetchError(f"404 for {url}")

    rows = accelerator.collect(5, fetch=getter, now=NOW)
    assert [row["source_url"] for row in rows] == [
        "https://www.joinef.com/companies/alcemy/",
        accelerator.EF_BERLIN,
    ]
    assert rows[0]["domain"] is None
    require_citable(rows)
    assert "admin-ajax.php" not in calls
    saved = Path(__file__).resolve().parents[2] / "data" / "candidates.jsonl"
    for line in saved.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        url = json.loads(line).get("source_url") or ""
        assert not urlsplit(url).path.lower().endswith(".php")


def test_linkedin_google_keeps_profiles_strips_suffix_and_falls_through(monkeypatch):
    page = (FIXTURES.parent / "linkedin_google" / "results.html").read_text(encoding="utf-8")
    parsed = linkedin_google.parse_results(page, NOW)
    assert [(row["name"], row["source_url"], row["description_raw"], row["domain"]) for row in parsed] == [
        ("Ada Lovelace", "https://www.linkedin.com/in/ada-lovelace", "Builds models in Berlin.", None),
        ("Founding role", "https://de.linkedin.com/jobs/view/123", "Berlin role.", None),
    ]
    assert all(row["source_channel"] == "linkedin_google" for row in parsed)

    calls: list[str] = []
    rss = """
    <rss><channel>
      <item><title>Ada Lovelace | LinkedIn</title><link>https://www.linkedin.com/in/ada-lovelace</link><description>Builds models in Berlin.</description></item>
      <item><title>Other | LinkedIn</title><link>https://example.com/not-linkedin</link><description>A normal web page.</description></item>
      <item><title>Ada Lovelace | LinkedIn</title><link>https://www.linkedin.com/in/ada-lovelace?trk=public_profile</link><description>Duplicate profile.</description></item>
      <item><title>Founding role | LinkedIn</title><link>https://de.linkedin.com/jobs/view/123</link><description>Berlin role.</description></item>
    </channel></rss>
    """

    def getter(url: str) -> str:
        calls.append(url)
        if "mojeek.com" in url:
            return "<html><body>No results.</body></html>"
        if "bing.com" in url and "format=rss" in url:
            return rss
        raise AssertionError(url)

    rows = linkedin_google.collect(100, fetch=getter, now=NOW)
    assert calls[0].startswith("https://www.mojeek.com/search?q=")
    assert any("bing.com/search?q=" in url and "format=rss" in url for url in calls)
    assert [row["name"] for row in rows] == ["Ada Lovelace", "Founding role"]
    assert len({row["source_url"] for row in rows}) == len(rows)


def test_linkedin_manual_line_validates():
    line = (FIXTURES.parent / "linkedin_google" / "manual.jsonl").read_text(encoding="utf-8").strip()
    row = json.loads(line)
    assert linkedin_google.validate_manual(row) == []
    assert row["source_channel"] == "linkedin_manual"
    assert row["slug_candidate"] is True
    assert row["domain"] is None


def test_dehub_extracts_companies_skips_a_marketing_hub_and_a_dead_hub(
    monkeypatch, caplog: pytest.LogCaptureFixture
):
    one = "https://example.test/one"
    dead = "https://example.test/dead"
    marketing = "https://example.test/marketing"
    monkeypatch.setattr(dehub, "TARGETS", {"one": one, "dead": dead, "marketing": marketing})
    calls: list[str] = []

    def getter(url: str) -> str:
        calls.append(url)
        if url == one:
            return (FIXTURES.parent / "dehub" / "one.html").read_text(encoding="utf-8")
        if url == marketing:
            return (FIXTURES.parent / "dehub" / "marketing.html").read_text(encoding="utf-8")
        raise FetchError(f"500 for {url}")

    with caplog.at_level(logging.WARNING):
        rows = dehub.collect(10, fetch=getter, now=NOW)
    assert calls == [one, dead, marketing]
    assert [(row["name"], row["domain"], row["description_raw"]) for row in rows] == [
        ("Acus Laboratories GmbH", "acuslabs.com", "Spin-off software for labs."),
        ("NexWafe GmbH", None, "Produktion von Siliziumwafern."),
    ]
    assert rows[1]["source_channel"] == "dehub"
    assert rows[1]["source_url"] == one
    assert rows[1]["city_registered"] is None
    assert any("dead" in message for message in caplog.messages)


def test_dehub_limit_is_per_target_and_profiles_wait(monkeypatch):
    listing = "https://example.test/startups"
    profile = "https://example.test/startups/percol"
    other = "https://example.test/other"
    monkeypatch.setattr(dehub, "TARGETS", {"seed": listing, "other": other})
    pages = {
        listing: f'<a href="{profile}"></a>',
        profile: (
            "<h1>Percol</h1>"
            "<p>Automatisiert Prozesse, ohne dass Daten die EU verlassen.</p>"
            '<a href="https://www.percol.de/de">Zur Percol Website</a>'
        ),
        other: (
            '<a href="https://beta.example"><span class="card-title">Beta Works GmbH</span>'
            '<span class="card-text">A second hub company.</span></a>'
            '<a href="https://gamma.example"><span class="card-title">Gamma GmbH</span></a>'
        ),
    }
    calls: list[str] = []

    def getter(url: str) -> str:
        calls.append(url)
        return pages[url]

    rows = dehub.collect(1, fetch=getter, now=NOW)
    assert calls == [listing, other, profile]
    assert [(row["name"], row["domain"], row["source_url"]) for row in rows] == [
        ("Beta Works GmbH", "beta.example", other),
        ("Percol", "percol.de", profile),
    ]
    assert rows[1]["description_raw"] == "Automatisiert Prozesse, ohne dass Daten die EU verlassen."


def test_portfolio_alumni_extracts_name_and_domain_and_skips_a_dead_page(
    monkeypatch, caplog: pytest.LogCaptureFixture
):
    portfolio = (FIXTURES.parent / "alumni" / "portfolio.html").read_text(encoding="utf-8")
    acus = (FIXTURES.parent / "alumni" / "acus.html").read_text(encoding="utf-8")
    nexwafe = (FIXTURES.parent / "alumni" / "nexwafe.html").read_text(encoding="utf-8")
    calls: list[str] = []

    def getter(url: str, data=None) -> str:
        calls.append(url)
        if data is not None:
            return json.dumps({"html": "", "count": 0})
        if url == alumni.PORTFOLIO:
            return portfolio
        if url.endswith("/acus/"):
            return acus
        if url.endswith("/nexwafe/"):
            return nexwafe
        raise AssertionError(url)

    rows = alumni.collect(100, fetch=getter, now=NOW)
    assert calls[0] == alumni.PORTFOLIO
    assert [(row["name"], row["domain"], row["source_channel"]) for row in rows] == [
        ("Acus Laboratories GmbH", "acuslabs.com", "portfolio_alumni"),
        ("NexWafe GmbH", None, "portfolio_alumni"),
    ]
    assert rows[0]["source_url"] == "https://www.htgf.de/portfolio/htgffamily/acus/"
    assert rows[0]["city_registered"] is None
    assert not any(call.endswith(".php") for call in calls)

    def dead(url: str, data=None) -> str:
        raise FetchError(f"500 for {url}")

    with caplog.at_level(logging.WARNING):
        assert alumni.collect(100, fetch=dead, now=NOW) == []
    assert any("500" in message for message in caplog.messages)
