"""Render the numbered chapters (and requirements/) into one self-contained index.html.

Run:  uv run --with markdown python documentation/build_html.py
"""

import datetime
import html
import re
from pathlib import Path

import markdown

HERE = Path(__file__).parent
TITLE = "Seleric Agent — AI Business Analyst"
SUBTITLE = "Product, requirements, high-level and low-level design, data flow, workflows, API, data model and operations"
MERMAID = re.compile(r"^```mermaid\n(.*?)^```", re.S | re.M)
HEADING = re.compile(r"<h([123])>(.*?)</h\1>", re.S)


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", html.unescape(re.sub(r"<[^>]+>", "", text)).lower()).strip("-")


def chapter(md_text: str, seen: set[str], nav: list[str]) -> str:
    diagrams: list[str] = []

    def stash(m: re.Match) -> str:
        diagrams.append(m.group(1))
        return f"\n<p>MERMAID{len(diagrams) - 1}</p>\n"

    body = markdown.markdown(MERMAID.sub(stash, md_text), extensions=["tables", "fenced_code"])
    for i, src in enumerate(diagrams):
        body = body.replace(f"<p>MERMAID{i}</p>", f'<div class="diagram"><pre class="mermaid">{src}</pre></div>')

    def anchor(m: re.Match) -> str:
        level, inner = m.group(1), m.group(2)
        hid = base = slug(inner)
        n = 1
        while hid in seen:
            n += 1
            hid = f"{base}-{n}"
        seen.add(hid)
        if level in "12":
            label = html.escape(html.unescape(re.sub(r"<[^>]+>", "", inner)))
            nav.append(f'<a class="l{level}" href="#{hid}">{label}</a>')
        return f'<h{level} id="{hid}">{inner}<a class="anchor" href="#{hid}">#</a></h{level}>'

    return "<section>" + HEADING.sub(anchor, body) + "</section>"


def main() -> None:
    files = sorted(HERE.glob("[0-9][0-9]_*.md"))
    seen: set[str] = set()
    nav: list[str] = []
    body = "\n".join(chapter(f.read_text(), seen, nav) for f in files)
    out = (HERE / "template.html").read_text().format(
        title=TITLE, subtitle=SUBTITLE, date=datetime.date.today().isoformat(), nav="".join(nav), body=body
    )
    (HERE / "index.html").write_text(out)
    print(f"index.html: {len(files)} chapters, {len(nav)} nav links, {len(out):,} bytes")


if __name__ == "__main__":
    main()
