"""Memo section parse, budget checks, and ``--write``."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import yaml

SECTIONS: tuple[str, ...] = (
    "Masthead",
    "Bewertung",
    "Positionierung",
    "These",
    "Markt und Größe",
    "Wettbewerb",
    "Team",
    "Warum jetzt",
    "Risiken",
    "Offene Fragen",
    "Was den Deal killt",
    "AI-Act",
    "Mögliche Co-Investoren",
    "Fazit",
)

BUDGETS: dict[str, int] = {
    "Masthead": 25,
    "Positionierung": 30,
    "These": 70,
    "Markt und Größe": 100,
    "Team": 80,
    "Warum jetzt": 50,
    "Risiken": 70,
    "Offene Fragen": 40,
    "Was den Deal killt": 40,
    "AI-Act": 50,
    "Mögliche Co-Investoren": 25,
    "Fazit": 40,
}

GRADE_BOXES: tuple[str, ...] = ("HTGF Fit", "Timing", "Defensibility", "Risiko")
GRADE_BUDGET = 12
FAZIT_VALUES = frozenset({"call", "kein_call", "beobachten"})

_HEADING = re.compile(r"^##\s+(.+?)\s*$")
_ANY_HEADING = re.compile(r"^#{2,}\s+")
_URL_LINE = re.compile(r"^(?:\[\d+\]:?|\d+\.)\s+https?://\S+$")
_QUELLEN = re.compile(r"^##\s+(?:Quellen|URLs|Belege)\s*$")
_MARKER = re.compile(r"\[(\d+)\]")
_WORD = re.compile(r"[^\W_]+", re.UNICODE)
_CALLOUT = ":::"


def parse(text: str) -> dict[str, str]:
    prepared = _prepare_text(text)
    sections: dict[str, str] = {}
    name: str | None = None
    buf: list[str] = []
    for line in prepared.splitlines():
        heading = _HEADING.match(line)
        if heading:
            if name is not None:
                sections[name] = "\n".join(buf).strip()
            name = heading.group(1)
            buf = []
            continue
        if name is not None:
            buf.append(line)
    if name is not None:
        sections[name] = "\n".join(buf).strip()
    return sections


def counted_words(text: str) -> int:
    kept = [line for line in _prepare_text(text).splitlines() if not _ANY_HEADING.match(line)]
    return words("\n".join(kept))


def words(text: str) -> int:
    cleaned = _MARKER.sub(" ", text).replace(_CALLOUT, " ")
    return len(_WORD.findall(cleaned))


def validate_memo(path: Path, record: object) -> list[str]:
    text = Path(path).read_text(encoding="utf-8")
    prepared = _prepare_text(text)
    sections = parse(text)
    problems: list[str] = []

    headings = [match.group(1) for match in (_HEADING.match(line) for line in prepared.splitlines()) if match]
    if headings != list(SECTIONS):
        problems.append("missing section or section out of order")

    total = counted_words(text)
    if total > 850:
        problems.append(f"{total} words exceeds 850")

    for name, budget in BUDGETS.items():
        body = sections.get(name)
        if body is None:
            continue
        count = words(body)
        if count > budget:
            problems.append(f"{name} has {count} words, budget {budget}")

    for name in SECTIONS:
        body = sections.get(name)
        if body is not None and _MARKER.search(body) is None:
            problems.append(f"{name} has no marker")

    evidence = getattr(record, "evidence", None) or []
    seen: set[str] = set()
    for body in sections.values():
        for number in _MARKER.findall(body):
            index = int(number)
            if index < 1 or index > len(evidence):
                marker = f"[{number}]"
                if marker not in seen:
                    seen.add(marker)
                    problems.append(f"marker {marker} has no evidence entry")

    boxes = _grade_boxes(sections.get("Bewertung", ""))
    names = [name for name, _body in boxes]
    if len(boxes) < 4 or names != list(GRADE_BOXES):
        problems.append("fewer than four grade boxes")
    else:
        for _name, body in boxes:
            plain = re.sub(r"[*_]+", "", body).strip()
            token = plain.split(None, 1)[0] if plain else ""
            if token not in {"A", "B", "C", "D", "E"}:
                problems.append("grade letter outside A-E")
            count = words(body)
            if count > GRADE_BUDGET:
                problems.append(f"grade box has {count} words, budget {GRADE_BUDGET}")

    if sum(1 for line in prepared.splitlines() if line.strip() == _CALLOUT) % 2:
        problems.append("unpaired :::")

    fazit = _callout_text(sections.get("Fazit", ""))
    if fazit not in FAZIT_VALUES:
        problems.append("fazit not in call, kein_call, beobachten")

    if getattr(record, "city_verified", None) is False:
        questions = sections.get("Offene Fragen", "")
        if not any(_unverified_bullet(line) for line in questions.splitlines()):
            problems.append("Offene Fragen missing unverifiziert")

    return problems


def _prepare_text(text: str) -> str:
    lines = _strip_url_list(text.splitlines())
    if lines:
        lines = lines[1:]
    return "\n".join(lines)


def _strip_url_list(lines: list[str]) -> list[str]:
    end = len(lines)
    while end > 0 and not lines[end - 1].strip():
        end -= 1
    while end > 0 and (_URL_LINE.match(lines[end - 1].strip()) or not lines[end - 1].strip()):
        end -= 1
    if end > 0 and _QUELLEN.match(lines[end - 1].strip()):
        end -= 1
        while end > 0 and not lines[end - 1].strip():
            end -= 1
    return lines[:end]


def _grade_boxes(body: str) -> list[tuple[str, str]]:
    boxes: list[tuple[str, str]] = []
    name: str | None = None
    buf: list[str] = []
    for line in body.splitlines():
        if line.startswith("### "):
            if name is not None:
                boxes.append((name, "\n".join(buf).strip()))
            name = line[4:].strip()
            buf = []
            continue
        if name is not None:
            buf.append(line)
    if name is not None:
        boxes.append((name, "\n".join(buf).strip()))
    return boxes


def _callout_text(body: str) -> str | None:
    lines = body.splitlines()
    for index, line in enumerate(lines):
        if line.strip() != _CALLOUT:
            continue
        inner: list[str] = []
        for follow in lines[index + 1 :]:
            if follow.strip() == _CALLOUT:
                return "\n".join(inner).strip()
            inner.append(follow)
        return None
    return None


def _unverified_bullet(line: str) -> bool:
    stripped = line.strip()
    return stripped.startswith(("-", "*")) and "unverifiziert" in stripped


def write(slug: str, root: Path, *, force: bool = False) -> Path:
    """Write ``data/memos/{slug}.md`` from the enriched row. Existing files stay without ``--force``."""
    if _SLUG.fullmatch(slug) is None:
        raise ValueError(f"{slug}: slug does not match ^[a-z0-9]+(-[a-z0-9]+)*$")
    row = _load_row(root, slug)
    evidence = _evidence(row)
    if len(evidence) < 1:
        raise ValueError(f"{slug}: no evidence URLs")
    text = render(row, evidence, _analyst(root, slug), root)
    path = root / "data" / "memos" / f"{slug}.md"
    if path.is_file() and not force:
        raise FileExistsError(f"{slug}: memo exists")
    record = SimpleNamespace(city_verified=row.get("city_verified"), evidence=evidence)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    problems = validate_memo(path, record)
    if problems:
        path.unlink(missing_ok=True)
        raise ValueError("\n".join(f"{slug}: {problem}" for problem in problems))
    return path


def render(row: dict, evidence: list[dict], analyst: dict | None, root: Path) -> str:
    product = _mark(1)
    city = _mark(_index(evidence, row.get("city_source")))
    founded = _mark(_index(evidence, row.get("founded_source")))
    team = _mark(_index(evidence, row.get("headcount_evidence_url")))
    one_liner = (row.get("one_liner_en") or "unbekannt").strip() or "unbekannt"
    sections = {
        "Masthead": _masthead(row, city),
        "Bewertung": _grades(analyst, city, founded, product),
        "Positionierung": _position(analyst, product),
        "These": _these(row, evidence, product),
        "Markt und Größe": _cited(
            "Preis und Kundenzahl stehen nicht in den Belegen. Bottom-up bleibt offen: Kunden mal Preis ist unbekannt.",
            product,
            BUDGETS["Markt und Größe"],
        ),
        "Wettbewerb": "\n".join(
            [
                "| Name | Fokus | Finanzierung | Abgrenzung |",
                "| --- | --- | --- | --- |",
                f"| unbekannt | unbekannt | unbekannt | keine öffentliche Liste {product} |",
            ]
        ),
        "Team": _team(row, evidence, team),
        "Warum jetzt": _cited(
            f"Erster öffentlicher Nachweis {row.get('founded_on') or 'unbekannt'}, Basis {_basis(row)}. Ein datiertes Käuferereignis fehlt in den Belegen.",
            founded,
            BUDGETS["Warum jetzt"],
        ),
        "Risiken": _cited(
            f"Das Gründungsdatum hat die Basis {_basis(row)}, das Handelsregister fehlt {founded}. Eine Eigenkapitalrunde ist in den Belegen nicht genannt.",
            product,
            BUDGETS["Risiken"],
        ),
        "Offene Fragen": _questions(row, product, city),
        "Was den Deal killt": _cited(
            "Kein öffentlich belegter zahlender Nutzer in den nächsten zwei Quartalen.",
            product,
            BUDGETS["Was den Deal killt"],
        ),
        "AI-Act": ":::\nunbekannt\n:::\n" + _cited("Die öffentlichen Seiten nennen keine Risikoklasse.", product, 40),
        "Mögliche Co-Investoren": _coinvestors(root, product),
        "Fazit": _fazit(analyst, product),
    }
    lines = [one_liner, ""]
    for name in SECTIONS:
        lines.extend([f"## {name}", sections[name], ""])
    lines.append("## Quellen")
    for index, item in enumerate(evidence, start=1):
        lines.append(f"[{index}] {item['url']}")
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write a screening memo for one slug.")
    parser.add_argument("--write", required=True, metavar="SLUG")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--root", type=Path, default=None)
    args = parser.parse_args(argv)
    root = (args.root or Path(__file__).resolve().parents[2]).resolve()
    try:
        path = write(args.write, root, force=args.force)
    except (FileExistsError, FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(path.relative_to(root))
    return 0


def _load_row(root: Path, slug: str) -> dict:
    for relative in ("data/enriched.jsonl", "data/candidates.jsonl"):
        path = root / relative
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if isinstance(row, dict) and row.get("slug") == slug:
                return row
    raise FileNotFoundError(f"{slug}: no enriched row")


def _analyst(root: Path, slug: str) -> dict | None:
    path = root / "data" / "analyst" / f"{slug}.yml"
    if not path.is_file():
        return None
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    return loaded if isinstance(loaded, dict) else None


def _evidence(row: dict) -> list[dict]:
    items = row.get("evidence") or []
    if not isinstance(items, list):
        return []
    return [
        item
        for item in items
        if isinstance(item, dict) and isinstance(item.get("url"), str) and item["url"].startswith(("https://", "http://"))
    ]


def _index(evidence: list[dict], url: object) -> int:
    if isinstance(url, str) and url:
        for index, item in enumerate(evidence, start=1):
            if item.get("url") == url:
                return index
    return 1


def _quote(evidence: list[dict], url: object) -> str:
    index = _index(evidence, url) if isinstance(url, str) and url else 1
    quote = evidence[index - 1].get("quote") if evidence else ""
    return " ".join(str(quote or "").split())


def _mark(index: int) -> str:
    return f"[{index}]"


def _cited(text: str, marker: str, budget: int) -> str:
    tokens = " ".join(text.split()).split()
    tokens = [token for token in tokens if token != marker]
    kept: list[str] = []
    for token in tokens:
        trial = " ".join(kept + [token, marker])
        if words(trial) > budget:
            break
        kept.append(token)
    if not kept:
        return marker
    return " ".join(kept + [marker])


def _masthead(row: dict, marker: str) -> str:
    year = str(row.get("founded_on") or "")[:4] or "Jahr unbekannt"
    city = row.get("city_registered") or "Sitz unbekannt"
    form = row.get("legal_form") or "Rechtsform unbekannt"
    name = row.get("name") or row.get("slug") or "unbekannt"
    return _cited(f"{name}, {city}, {year}, {form}.", marker, BUDGETS["Masthead"])


def _grades(analyst: dict | None, city: str, founded: str, product: str) -> str:
    fallbacks = {
        "HTGF Fit": f"C passender Sektor, Sitz belegt {city}",
        "Timing": f"C Domaindatum ohne Käuferfrist {founded}",
        "Defensibility": f"D kein belegter Wechselaufwand {product}",
        "Risiko": f"C frühe Beleglage, Register offen {product}",
    }
    keys = {
        "HTGF Fit": "htgf_fit",
        "Timing": "timing",
        "Defensibility": "defensibility",
        "Risiko": "risk",
    }
    blocks = []
    for name in GRADE_BOXES:
        fallback = fallbacks[name]
        block = analyst.get(keys[name]) if analyst else None
        line = _grade_line(block, product, fallback)
        blocks.append(f"### {name}\n{line}")
    return "\n".join(blocks)


def _grade_line(block: object, marker: str, fallback: str) -> str:
    if not isinstance(block, dict):
        return fallback
    grade = str(block.get("grade") or "").strip()
    if grade not in {"A", "B", "C", "D", "E"}:
        return fallback
    anchor = str(block.get("anchor") or "").strip()
    justification = str(block.get("justification") or "").strip()
    return _cited(f"{grade} {anchor} {justification}".strip(), marker, GRADE_BUDGET)


def _position(analyst: dict | None, marker: str) -> str:
    if not analyst:
        return _cited(
            "Quadrant nicht gesetzt. Asset-Leicht und Moat bleiben unbekannt.",
            marker,
            BUDGETS["Positionierung"],
        )
    x = analyst.get("pos_asset_light")
    y = analyst.get("pos_moat")
    if not isinstance(x, (int, float)) or isinstance(x, bool) or not isinstance(y, (int, float)) or isinstance(y, bool):
        return _cited(
            "Quadrant nicht gesetzt. Asset-Leicht und Moat bleiben unbekannt.",
            marker,
            BUDGETS["Positionierung"],
        )
    return _cited(
        f"Quadrant bei x {x} für Asset-Leicht und y {y} für Moat.",
        marker,
        BUDGETS["Positionierung"],
    )


def _these(row: dict, evidence: list[dict], marker: str) -> str:
    desc = row.get("description_raw")
    if isinstance(desc, str) and desc.strip():
        return _cited(desc, marker, BUDGETS["These"])
    quote = evidence[0].get("quote") or "Produkt unbekannt"
    return _cited(f"Startseite: {quote}", marker, BUDGETS["These"])


def _basis(row: dict) -> str:
    labels = {"artifact": "Artefakt", "register": "Register", "grant": "Förderung"}
    return labels.get(str(row.get("founded_on_basis") or ""), "unbekannt")


def _address(quote: str) -> bool:
    return re.search(r"\b\d{5}\b", quote) is not None


def _team(row: dict, evidence: list[dict], marker: str) -> str:
    headcount = row.get("headcount")
    count = headcount if isinstance(headcount, int) else "unbekannt"
    directors = [str(name) for name in row.get("managing_directors") or [] if str(name).strip()]
    url = row.get("headcount_evidence_url")
    quote = ""
    quote_marker = marker
    for index, item in enumerate(evidence, start=1):
        if isinstance(url, str) and url and item.get("url") != url:
            continue
        text = " ".join(str(item.get("quote") or "").split())
        if not text or "no team page" in text or _address(text):
            continue
        quote = text
        quote_marker = _mark(index)
        break
    if quote:
        return _cited(f"{quote.rstrip('.')}. Kopfzahl {count}.", quote_marker, BUDGETS["Team"])
    if directors:
        named = " und ".join(directors)
        source = marker
        for index, item in enumerate(evidence, start=1):
            text = str(item.get("quote") or "")
            if any(name.split()[-1] in text for name in directors):
                source = _mark(index)
                break
        return _cited(f"{named} sind öffentlich genannt. Kopfzahl {count}.", source, BUDGETS["Team"])
    return _cited(f"Geschäftsführung unbekannt. Kopfzahl {count}.", marker, BUDGETS["Team"])


def _questions(row: dict, product: str, city: str) -> str:
    lines = [
        f"- Handelsregister unbekannt {product}.",
        f"- Zahlende Nutzer sind nicht belegt {product}.",
    ]
    if row.get("city_verified") is False:
        lines.append(f"- Sitz ist unverifiziert {city}.")
    text = "\n".join(lines)
    if words(text) <= BUDGETS["Offene Fragen"]:
        return text
    return _cited("Handelsregister unbekannt. Zahlende Nutzer sind nicht belegt.", product, BUDGETS["Offene Fragen"])


def _coinvestors(root: Path, marker: str) -> str:
    path = root / "context" / "coinvestors.yaml"
    names: list[str] = []
    if path.is_file():
        raw = path.read_text(encoding="utf-8").strip()
        loaded = yaml.safe_load(raw) if raw else None
        if isinstance(loaded, list):
            for item in loaded:
                if isinstance(item, dict) and item.get("name"):
                    names.append(str(item["name"]))
    if not names:
        return _cited("Die Co-Investoren-Datei nennt keinen Fonds.", marker, BUDGETS["Mögliche Co-Investoren"])
    return _cited("Mögliche Namen: " + ", ".join(names) + ".", marker, BUDGETS["Mögliche Co-Investoren"])


def _fazit(analyst: dict | None, marker: str) -> str:
    flag = "beobachten"
    if analyst and analyst.get("fazit") in FAZIT_VALUES:
        flag = str(analyst["fazit"])
    reason = "Die Belege tragen das Produkt, nicht einen Moat. Nächster Schritt: Registerauszug und einen zahlenden Nutzer zitieren."
    if analyst:
        bits = [analyst.get("fazit_reason"), analyst.get("next_step")]
        custom = " ".join(str(bit).strip() for bit in bits if isinstance(bit, str) and bit.strip())
        if custom:
            reason = custom
    # The flag word counts toward the Fazit budget.
    prose = _cited(reason, marker, BUDGETS["Fazit"] - words(flag))
    return f":::\n{flag}\n:::\n{prose}"


_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


if __name__ == "__main__":
    raise SystemExit(main())
