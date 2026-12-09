"""Memo section parse and budget checks."""

from __future__ import annotations

import re
from pathlib import Path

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
