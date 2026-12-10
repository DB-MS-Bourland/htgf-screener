#!/usr/bin/env python3
"""Render a screening memo to an A4 PDF.

Reads ``data/memos/{slug}.md`` when it exists, otherwise ``samples/{slug}.md``.
The memo shape matches ``pipeline/pipeline/memo.py``: an English one-liner, ``##``
sections, four ``###`` grade boxes under Bewertung, ``:::`` callouts, and a
trailing URL list that does not count toward the word budget.

Usage::

    python3 scripts/md2pdf.py anita brandpatrol foresaight innogpt scmotif
"""

from __future__ import annotations

import argparse
import html
import re
import sys
import xml.etree.ElementTree as etree
from pathlib import Path

import markdown
from markdown.blockprocessors import BlockProcessor
from markdown.extensions import Extension

_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_H2 = re.compile(r"^##\s+(.+?)\s*$")
_URL_LINE = re.compile(r"^(?:\[(\d+)\]:?|(\d+)\.)\s+(https?://\S+)$")
_QUELLEN = re.compile(r"^##\s+(Quellen|URLs|Belege)\s*$")
_GRADE_MARK = "HTGFGRADETABLE"
_ONE_LINER_MARK = "HTGFONELINER"
_GRADE_LETTERS = frozenset({"A", "B", "C", "D", "E"})
_CALLOUT_FENCE = ":::"

_STYLESHEET = """
@page {
  size: A4;
  margin: 18mm;
}
html, body {
  font-family: "Liberation Serif", "Noto Serif", "Times New Roman", Times, serif;
  font-size: 10.5pt;
  line-height: 1.4;
  color: #1a1a1a;
}
h2 {
  font-family: "Liberation Serif", "Noto Serif", "Times New Roman", Times, serif;
  font-size: 12.5pt;
  font-weight: 700;
  line-height: 1.25;
  margin: 13pt 0 4pt;
  page-break-after: avoid;
}
h3 {
  font-family: "Liberation Serif", "Noto Serif", "Times New Roman", Times, serif;
  font-size: 11pt;
  margin: 8pt 0 2pt;
  page-break-after: avoid;
}
p { margin: 0 0 6pt; }
ul, ol { margin: 0 0 6pt; padding-left: 16pt; }
li { margin: 0 0 2pt; }
a { color: #1a1a1a; }
.one-liner {
  font-style: italic;
  margin: 0 0 10pt;
}
table {
  width: 100%;
  border-collapse: collapse;
  margin: 6pt 0 8pt;
  page-break-inside: avoid;
}
th, td {
  border: 0.4pt solid #c4c0b8;
  padding: 3pt 5pt;
  vertical-align: top;
  text-align: left;
}
table.grades {
  table-layout: fixed;
  border-collapse: separate;
  border-spacing: 4pt 0;
  margin: 6pt 0 10pt;
}
table.grades th,
table.grades td {
  width: 25%;
  border: 0.4pt solid #d5d1c9;
}
table.grades th {
  background: #f3f1eb;
  border-bottom: 0.8pt solid #1a1a1a;
  font-size: 8.5pt;
  font-weight: 700;
  padding: 3pt 6pt 4pt;
}
table.grades td {
  background: #faf9f6;
  border-top: 2.4pt solid #1a1a1a;
  padding: 6pt 6pt 8pt;
}
.grade-letter {
  display: block;
  font-size: 16pt;
  font-weight: 700;
  line-height: 1;
  margin: 0 0 3pt;
}
.grade-text {
  display: block;
  font-size: 10.5pt;
  line-height: 1.35;
}
.grade-text p { margin: 0; }
.callout {
  border-left: 2.5pt solid #1a1a1a;
  background: #f4f2ec;
  padding: 5pt 8pt 5pt 10pt;
  margin: 6pt 0 8pt;
  page-break-inside: avoid;
}
.callout p { margin: 0; }
.callout-call { border-left-color: #1b4d2e; background: #eef6f0; }
.callout-kein_call { border-left-color: #6b1d1d; background: #f8eeee; }
.callout-beobachten { border-left-color: #6a5420; background: #f8f4e8; }
img {
  max-width: 90px;
  max-height: 90px;
  width: auto;
  height: auto;
  object-fit: contain;
}
.urls {
  margin-top: 16pt;
  padding-top: 8pt;
  border-top: 0.4pt solid #c4c0b8;
  font-size: 8pt;
  line-height: 1.35;
}
.urls h2,
.urls ol,
.urls li,
.urls a {
  font-size: 8pt;
  font-weight: 400;
}
.urls h2 { margin: 0 0 4pt; }
.urls ol { margin: 0; padding-left: 14pt; }
.urls a {
  text-decoration: none;
  word-break: break-all;
}
"""


class CalloutProcessor(BlockProcessor):
    """Map a ``:::`` fence to ``<div class="callout">``."""

    def test(self, parent, block):
        return block.startswith(_CALLOUT_FENCE)

    def run(self, parent, blocks):
        first = blocks.pop(0)
        taken = _extract_callout(first, blocks)
        if taken is None:
            blocks.insert(0, first)
            return False
        label, inner, trailing = taken
        div = etree.SubElement(parent, "div")
        div.set("class", _callout_classes(label, inner))
        text = inner.strip() or label
        if text:
            self.parser.parseChunk(div, text)
        for block in reversed(trailing):
            blocks.insert(0, block)
        return True


class CalloutExtension(Extension):
    """Python-Markdown extension: ``:::`` blocks become styled callout divs."""

    def extendMarkdown(self, md):
        md.parser.blockprocessors.register(CalloutProcessor(md.parser), "callout", 75)


def _extract_callout(first: str, blocks: list[str]) -> tuple[str, str, list[str]] | None:
    lines = first.split("\n")
    opener = lines[0].strip()
    if not opener.startswith(_CALLOUT_FENCE):
        return None
    label = opener[len(_CALLOUT_FENCE) :].strip()

    def after_fence(line_list: list[str], fence_index: int) -> list[str]:
        tail = "\n".join(line_list[fence_index + 1 :]).strip("\n")
        return [tail] if tail else []

    for index in range(1, len(lines)):
        if lines[index].strip() == _CALLOUT_FENCE:
            inner = "\n".join(lines[1:index]).strip("\n")
            return label, inner, after_fence(lines, index)

    inner_lines = lines[1:]
    saved: list[str] = []
    while blocks:
        nxt = blocks.pop(0)
        saved.append(nxt)
        nxt_lines = nxt.split("\n")
        for index, line in enumerate(nxt_lines):
            if line.strip() == _CALLOUT_FENCE:
                before = nxt_lines[:index]
                if inner_lines and before:
                    inner_lines.append("")
                inner_lines.extend(before)
                inner = "\n".join(inner_lines).strip("\n")
                return label, inner, after_fence(nxt_lines, index)
        if inner_lines:
            inner_lines.append("")
        inner_lines.extend(nxt_lines)
    blocks[0:0] = saved
    return None


def _callout_classes(label: str, inner: str) -> str:
    classes = ["callout"]
    token = label
    if not token and re.fullmatch(r"[A-Za-z0-9_-]+", inner.strip()):
        token = inner.strip()
    safe = re.sub(r"[^A-Za-z0-9_-]", "", token)
    if safe:
        classes.append(f"callout-{safe}")
    return " ".join(classes)


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def find_memo(root: Path, slug: str) -> Path | None:
    memo = root / "data" / "memos" / f"{slug}.md"
    if memo.is_file():
        return memo
    sample = root / "samples" / f"{slug}.md"
    if sample.is_file():
        return sample
    return None


def split_url_list(text: str) -> tuple[str, str | None, list[tuple[str, str]]]:
    """Drop the trailing URL list the way ``memo.py`` drops it from the word count."""
    lines = text.splitlines()
    end = len(lines)
    while end > 0 and not lines[end - 1].strip():
        end -= 1
    urls: list[tuple[str, str]] = []
    while end > 0 and (_URL_LINE.match(lines[end - 1].strip()) or not lines[end - 1].strip()):
        stripped = lines[end - 1].strip()
        if stripped:
            match = _URL_LINE.match(stripped)
            if match is None:
                break
            number = match.group(1) or match.group(2)
            urls.append((number, match.group(3)))
        end -= 1
    urls.reverse()
    heading: str | None = None
    if urls and end > 0:
        found = _QUELLEN.match(lines[end - 1].strip())
        if found:
            heading = found.group(1)
            end -= 1
            while end > 0 and not lines[end - 1].strip():
                end -= 1
    body = "\n".join(lines[:end]).strip("\n")
    return body, heading, urls


def grade_boxes(body: str) -> list[tuple[str, str]]:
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


def _inline_markdown(text: str) -> str:
    if not text.strip():
        return ""
    rendered = markdown.markdown(text, output_format="html").strip()
    if rendered.startswith("<p>") and rendered.endswith("</p>") and rendered.count("<p>") == 1:
        return rendered[3:-4].strip()
    return rendered


def _format_grade_cell(content: str) -> str:
    stripped = content.strip()
    plain = re.sub(r"[*_]+", "", stripped).strip()
    token = plain.split(None, 1)[0] if plain else ""
    if token not in _GRADE_LETTERS:
        return _inline_markdown(stripped)
    match = re.match(r"^(?:[*_]+)?[A-E](?:[*_]+)?\s*(.*)$", stripped, re.DOTALL)
    rest = match.group(1).strip() if match else ""
    letter = f'<span class="grade-letter">{html.escape(token)}</span>'
    text = _inline_markdown(rest)
    if not text:
        return letter
    return letter + f'<span class="grade-text">{text}</span>'


def render_grade_table(boxes: list[tuple[str, str]]) -> str:
    heads = "".join(f"<th>{html.escape(name)}</th>" for name, _body in boxes)
    cells = "".join(f"<td>{_format_grade_cell(body)}</td>" for _name, body in boxes)
    return (
        '<table class="grades"><thead><tr>'
        + heads
        + "</tr></thead><tbody><tr>"
        + cells
        + "</tr></tbody></table>"
    )


def replace_grade_boxes(text: str) -> tuple[str, str | None]:
    lines = text.splitlines()
    start = None
    for index, line in enumerate(lines):
        found = _H2.match(line)
        if found and found.group(1) == "Bewertung":
            start = index
            break
    if start is None:
        return text, None
    end = next((j for j in range(start + 1, len(lines)) if _H2.match(lines[j])), len(lines))
    section = lines[start + 1 : end]
    boxes = grade_boxes("\n".join(section))
    if not boxes:
        return text, None
    preamble: list[str] = []
    for line in section:
        if line.startswith("### "):
            break
        preamble.append(line)
    table = render_grade_table(boxes)
    rebuilt = lines[: start + 1] + preamble + ["", _GRADE_MARK, ""] + lines[end:]
    return "\n".join(rebuilt).strip("\n"), table


def replace_one_liner(text: str) -> tuple[str, str | None]:
    lines = text.splitlines()
    if not lines:
        return text, None
    first = lines[0]
    if not first.strip() or first.startswith("#"):
        return text, None
    rest = "\n".join(lines[1:]).lstrip("\n")
    return f"{_ONE_LINER_MARK}\n\n{rest}", first.strip()


def render_urls(urls: list[tuple[str, str]], heading: str | None) -> str:
    if not urls:
        return ""
    items = []
    for number, url in urls:
        safe = html.escape(url, quote=True)
        items.append(f'<li value="{number}"><a href="{safe}">{safe}</a></li>')
    head = f"<h2>{html.escape(heading)}</h2>" if heading else ""
    return f'<section class="urls">{head}<ol>{"".join(items)}</ol></section>'


def _resolve_image(src: str, memo_dir: Path, root: Path) -> Path | None:
    if src.startswith(("http://", "https://", "data:", "file:")):
        return None
    raw = Path(src)
    candidates = [raw] if raw.is_absolute() else [memo_dir / raw, root / raw, root / "data" / raw]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def rewrite_images(fragment: str, memo_dir: Path, root: Path) -> str:
    def repl(match: re.Match[str]) -> str:
        tag = match.group(0)
        src_match = re.search(r'\bsrc="([^"]*)"', tag)
        if src_match is None:
            return tag
        resolved = _resolve_image(src_match.group(1), memo_dir, root)
        if resolved is None:
            return tag
        return tag[: src_match.start(1)] + resolved.as_uri() + tag[src_match.end(1) :]

    return re.sub(r"<img\b[^>]*>", repl, fragment)


def memo_fragment(text: str, memo_dir: Path, root: Path) -> str:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    body, url_heading, urls = split_url_list(normalized)
    body, one_liner = replace_one_liner(body)
    body, table = replace_grade_boxes(body)
    fragment = markdown.markdown(
        body,
        extensions=[CalloutExtension(), "tables"],
        output_format="html",
    )
    if one_liner is not None:
        paragraph = f"<p>{_ONE_LINER_MARK}</p>"
        replacement = f'<p class="one-liner">{html.escape(one_liner)}</p>'
        fragment = fragment.replace(paragraph, replacement, 1)
    if table is not None:
        fragment = fragment.replace(f"<p>{_GRADE_MARK}</p>", table, 1)
    fragment += render_urls(urls, url_heading)
    return rewrite_images(fragment, memo_dir, root)


def document(fragment: str, title: str) -> str:
    return (
        "<!DOCTYPE html>\n"
        '<html lang="de">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        f"<title>{html.escape(title)}</title>\n"
        f"<style>{_STYLESHEET}</style>\n"
        "</head>\n"
        f"<body>\n{fragment}\n</body>\n"
        "</html>\n"
    )


def html_to_pdf(page: str, base_url: Path) -> bytes:
    from weasyprint import HTML

    pdf = HTML(string=page, base_url=str(base_url)).write_pdf()
    if not isinstance(pdf, bytes):
        raise RuntimeError("WeasyPrint did not return PDF bytes")
    return pdf


def render_memo(text: str, memo_dir: Path, root: Path, title: str) -> bytes:
    page = document(memo_fragment(text, memo_dir, root), title)
    return html_to_pdf(page, memo_dir)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render screening memos to A4 PDF.")
    parser.add_argument("slugs", nargs="+", help="memo slugs to render")
    parser.add_argument("--root", type=Path, default=None, help="repository root")
    args = parser.parse_args(argv)
    root = (args.root or repo_root()).resolve()
    out_dir = root / "data" / "pdf"
    failed = False
    for slug in args.slugs:
        if _SLUG.fullmatch(slug) is None:
            print(f"invalid slug: {slug}", file=sys.stderr)
            failed = True
            continue
        path = find_memo(root, slug)
        if path is None:
            print(
                f"absent: {slug} (no data/memos/{slug}.md or samples/{slug}.md)",
                file=sys.stderr,
            )
            failed = True
            continue
        try:
            pdf = render_memo(path.read_text(encoding="utf-8"), path.parent, root, slug)
        except Exception as exc:
            print(f"{slug}: {exc}", file=sys.stderr)
            failed = True
            continue
        dest = out_dir / f"{slug}.pdf"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(pdf)
        print(dest.relative_to(root))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
