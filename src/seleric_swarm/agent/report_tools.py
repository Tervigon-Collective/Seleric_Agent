"""Generic PDF / Excel report builders for chat and bots.

No fixed report outline: the caller supplies title + body markdown or query ids. Built files are stored on
``TurnState.attachments`` so bot delivery (or a later chat email) can attach whatever this run produced.
"""

from __future__ import annotations

import logging
import os
import re
from contextvars import ContextVar
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
from typing import Any

from fpdf import FPDF, FontFace
from fpdf.enums import XPos, YPos, WrapMode
from pydantic_ai import RunContext

from seleric_swarm.agent.dependencies import SelericDeps
from seleric_swarm.agent.mcp_toolset import TurnState
from seleric_swarm.agent.output import ToolResult
from seleric_swarm.mail.evidence import charts_for, datasets_for
from seleric_swarm.mail.excel import build_workbook
from seleric_swarm.mail.send import Attachment

_SAFE = re.compile(r"[^A-Za-z0-9._-]+")
log = logging.getLogger(__name__)


def save_local_copy(name: str, content: bytes) -> None:
    """D-272: keep a timestamped copy of each built PDF in REPORT_PDF_SAVE_DIR for analysis (unset or blank = off).
    The emailed attachment is the deliverable; a failed copy is logged, never fails the report."""
    folder = os.getenv("REPORT_PDF_SAVE_DIR", "").strip()
    if not folder:
        return
    try:
        path = Path(folder) / f"{datetime.now(ZoneInfo("Asia/Kolkata")):%Y%m%d-%H%M%S}-{name}"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    except OSError:
        log.warning("report PDF local copy failed: %s", name, exc_info=True)
PDF_MIME = "application/pdf"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
# D-268: blocks computed in code that a run puts into its PDF verbatim; the model writes only the marker line
PDF_INSERTS: ContextVar[dict[str, str]] = ContextVar("pdf_inserts", default={})


def _insert(lines: list[str], inserts: dict[str, str]) -> list[str]:
    """Each marker's block replaces the first line that is exactly the marker; a marker mentioned inside a sentence is
    dropped from it (2026-12-07: a basis line naming [[IMPACT]] printed the impact table twice)."""
    out, done = [], set()
    for line in lines:
        key = line.strip()
        if key in inserts:
            if key not in done:
                out.append(inserts[key])
                done.add(key)
            continue
        for marker in inserts:
            line = line.replace(marker, "")
        out.append(line)
    return out


def _slug(title: str, fallback: str) -> str:
    return (_SAFE.sub("-", (title or "").strip()).strip("-")[:90] or fallback)


def _font_dir() -> Path | None:
    """DejaVu ships inside matplotlib (already in the image); without it the PDF falls back to Latin-1 Helvetica."""
    try:
        import matplotlib
    except ImportError:
        return None
    path = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
    return path if (path / "DejaVuSans.ttf").is_file() else None


_LATIN1 = {"₹": "Rs ", "•": "-", "→": "->", "–": "-", "—": "-", "−": "-", "·": "-"}

# Look (D-273): slate band, blue accents; meaning colours: yellow marker = action, red = critical, green = on track.
INK, MUTED, RULE = (30, 41, 59), (100, 116, 139), (226, 232, 240)
BAND, BAND_SUB, ACCENT = (15, 23, 42), (147, 197, 253), (37, 99, 235)
HEAD_FILL, ZEBRA, TILE_FILL, TILE_LINE, INFO_FILL = (51, 65, 85), (248, 250, 252), (239, 246, 255), (191, 219, 254), (239, 246, 255)
MARKER, ACTION_FILL, ACTION_BAR = (254, 240, 138), (254, 252, 232), (234, 179, 8)
CRIT, CRIT_FILL, CRIT_BAR = (185, 28, 28), (254, 242, 242), (220, 38, 38)
GOOD = (21, 128, 61)
# inline emphasis the writer may use; each toggles a style ("b" bold, "act" yellow marker, "crit" red, "good" green)
MARKS = {"**": "b", "==": "act", "!!": "crit", "++": "good"}
# the brief's fixed status / decision words get a coloured chip when they fill a table cell: (text, fill)
CHIPS = {"implemented": (GOOD, (220, 252, 231)), "scale": (GOOD, (220, 252, 231)),
         "partly implemented": ((180, 83, 9), (254, 243, 199)), "overtaken": ((180, 83, 9), (254, 243, 199)),
         "hold": ((71, 85, 105), (241, 245, 249)), "hold kept": ((71, 85, 105), (241, 245, 249)),
         "watch": ((29, 78, 216), (219, 234, 254)), "cannot verify": ((82, 82, 91), (244, 244, 245)),
         "not implemented": (CRIT, (254, 226, 226)), "reduce": (CRIT, (254, 226, 226)),
         "pause": (CRIT, (254, 226, 226))}


class _Report(FPDF):
    """A4 report. Page 1 opens with a title band (title 'Brand · Report · Date' splits into its three lines); later
    pages carry a slim running header; footer 'Seleric · … Page n of N'."""

    def __init__(self, title: str) -> None:
        super().__init__(format="A4")
        self.report_title = title
        parts = [p.strip() for p in title.split("·")]
        self.brand, self.name, self.when = (parts[0], parts[1], " · ".join(parts[2:])) if len(parts) >= 3 else (
            "", title, "")
        fonts = _font_dir()
        self.unicode = fonts is not None
        if fonts is not None:
            self.add_font("Body", "", str(fonts / "DejaVuSans.ttf"))
            self.add_font("Body", "B", str(fonts / "DejaVuSans-Bold.ttf"))
            self.add_font("Body", "I", str(fonts / "DejaVuSans-Oblique.ttf"))
            self.add_font("Body", "BI", str(fonts / "DejaVuSans-BoldOblique.ttf"))
        self.family = "Body" if self.unicode else "Helvetica"

    def text_of(self, value: str) -> str:
        value = value or ""
        if self.unicode:
            return value
        for k, v in _LATIN1.items():
            value = value.replace(k, v)
        return value.encode("latin-1", "replace").decode("latin-1")

    def header(self) -> None:
        if self.page_no() == 1:
            self.set_fill_color(*BAND)
            self.rect(0, 0, self.w, 34, "F")
            self.set_fill_color(*ACCENT)
            self.rect(0, 34, self.w, 1.2, "F")
            self.set_xy(self.l_margin, 9)
            self.set_font(self.family, "B", 8)
            self.set_text_color(*BAND_SUB)
            self.cell(0, 4, self.text_of(self.brand.upper()), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            self.set_font(self.family, "B", 17)
            self.set_text_color(255, 255, 255)
            self.cell(0, 9, self.text_of(self.name), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            self.set_font(self.family, "", 9.5)
            self.set_text_color(*BAND_SUB)
            self.cell(0, 5, self.text_of(" · ".join(p for p in (self.when, "Prepared by Seleric") if p)))
            self.set_y(42)
        else:
            self.set_xy(self.l_margin, 9)
            self.set_font(self.family, "B", 7.5)
            self.set_text_color(*MUTED)
            self.cell(self.epw * 0.7, 4, self.text_of(" · ".join(p for p in (self.brand.upper(), self.name) if p)))
            self.cell(0, 4, self.text_of(self.when), align="R")
            self.set_fill_color(*ACCENT)
            self.rect(self.l_margin, 14.5, 12, 0.8, "F")
            self.set_draw_color(*RULE)
            self.line(self.l_margin + 12, 14.9, self.w - self.r_margin, 14.9)
            self.set_y(20)
        self.set_text_color(*INK)

    def footer(self) -> None:
        self.set_y(-12)
        self.set_font(self.family, "", 7.5)
        self.set_text_color(*MUTED)
        self.cell(0, 5, self.text_of(f"Seleric · {self.report_title}"), align="L")
        self.set_x(self.l_margin)
        self.cell(0, 5, f"Page {self.page_no()} of {{nb}}", align="R")
        self.set_text_color(*INK)


def _pdf_text(value: str) -> str:
    """Latin-1 text for the core fonts (kept for callers that print without the report font)."""
    for k, v in _LATIN1.items():
        value = (value or "").replace(k, v)
    return value.encode("latin-1", "replace").decode("latin-1")


def _runs(text: str) -> list[tuple[str, frozenset[str]]]:
    """Text → (piece, styles) runs. A marker that appears an odd number of times is printed as typed."""
    usable = [m for m in MARKS if text.count(m) and text.count(m) % 2 == 0]
    out, state, buf, i = [], set(), "", 0
    while i < len(text):
        mark = next((m for m in usable if text.startswith(m, i)), None)
        if mark is None:
            buf += text[i]
            i += 1
            continue
        if buf:
            out.append((buf, frozenset(state)))
        buf, i = "", i + len(mark)
        state ^= {MARKS[mark]}
    if buf:
        out.append((buf, frozenset(state)))
    return out


def _plain(text: str) -> str:
    for m in MARKS:
        text = text.replace(m, "")
    return text


def _flow(pdf: _Report, text: str, x0: float, width: float, height: float = 5.1, size: float = 9.5,
          colour: tuple[int, int, int] = INK, dry: bool = False) -> int:
    """Left-aligned paragraph with inline styles (bold, yellow marker, red, green), wrapped at spaces. Returns the
    number of lines; ``dry`` only counts them. shortcut: a single word wider than the line overflows it."""
    words: list[list[tuple[str, frozenset[str]]]] = [[]]
    gaps: list[frozenset[str]] = []  # style of the space after each word (a marked phrase keeps its spaces marked)
    for piece, style in _runs(pdf.text_of(text)):
        for k, part in enumerate(piece.split(" ")):
            if k:
                gaps.append(style)
                words.append([])
            if part:
                words[-1].append((part, style))
    pairs = [(w, gaps[i] if i < len(gaps) else frozenset()) for i, w in enumerate(words) if w]

    def font(style: frozenset[str]) -> None:
        pdf.set_font(pdf.family, "B" if style & {"b", "act", "crit", "good"} else "", size)

    def wide(word: list[tuple[str, frozenset[str]]]) -> float:
        total = 0.0
        for part, style in word:
            font(style)
            total += pdf.get_string_width(part)
        return total

    pdf.set_font(pdf.family, "", size)
    space = pdf.get_string_width(" ")
    if not dry and pdf.get_y() + height > pdf.page_break_trigger:  # cell() would break the page behind our back
        pdf.add_page()
    x, y, lines = x0, pdf.get_y(), 1
    margin, pdf.c_margin = pdf.c_margin, 0  # words sit edge to edge; cell padding would shift each one
    for n, (word, gap) in enumerate(pairs):
        if x > x0 and x + wide(word) > x0 + width:
            x, y, lines = x0, y + height, lines + 1
            if not dry and y + height > pdf.page_break_trigger:
                pdf.add_page()
                y = pdf.get_y()
        for part, style in word:
            font(style)
            w = pdf.get_string_width(part)
            if not dry:
                pdf.set_text_color(*(CRIT if "crit" in style else GOOD if "good" in style else colour))
                pdf.set_fill_color(*MARKER)
                pdf.set_xy(x, y)
                pdf.cell(w, height, part, fill="act" in style)
            x += w
        nxt = pairs[n + 1][0][0][1] if n + 1 < len(pairs) else frozenset()
        if not dry and "act" in gap and "act" in nxt and x + space <= x0 + width:
            pdf.set_xy(x, y)
            pdf.cell(space, height, "", fill=True)
        x += space
    pdf.c_margin = margin
    if not dry:
        pdf.set_text_color(*INK)
        pdf.set_xy(pdf.l_margin, y + height)
    return lines


def _write(pdf: _Report, text: str, height: float = 5.1, size: float = 9.5,
           colour: tuple[int, int, int] = INK) -> None:
    if text:
        _flow(pdf, text, pdf.l_margin, pdf.epw, height, size, colour)


def _heading(pdf: _Report, text: str, level: int) -> None:
    text = pdf.text_of(_plain(text))
    if level >= 3:
        pdf.ln(2)
        pdf.set_font(pdf.family, "B", 9)
        pdf.set_text_color(*ACCENT)
        pdf.multi_cell(0, 6, text.upper(), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(0.5)
    else:
        if pdf.get_y() > pdf.page_break_trigger - 40:  # never strand a heading at the foot of a page
            pdf.add_page()
        pdf.ln(2)
        y = pdf.get_y()
        pdf.set_fill_color(*ACCENT)
        pdf.rect(pdf.l_margin, y + 1, 1.6, 6.2, "F")
        pdf.set_xy(pdf.l_margin + 4, y)
        pdf.set_font(pdf.family, "B", 15 if level == 1 else 13.5)
        pdf.set_text_color(*INK)
        pdf.multi_cell(0, 8, text, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(0.5)
    pdf.set_text_color(*INK)


def _callout(pdf: _Report, text: str, fill: tuple[int, int, int], bar: tuple[int, int, int]) -> None:
    """A tinted box with a coloured left bar: the page's decision line (yellow action, red critical, blue info)."""
    pad = 6
    height = _flow(pdf, text, 0, pdf.epw - pad - 4, dry=True) * 5.1 + 6
    pdf.ln(1)
    if pdf.get_y() + height > pdf.page_break_trigger:
        pdf.add_page()
    y = pdf.get_y()
    pdf.set_fill_color(*fill)
    pdf.rect(pdf.l_margin, y, pdf.epw, height, "F")
    pdf.set_fill_color(*bar)
    pdf.rect(pdf.l_margin, y, 1.4, height, "F")
    pdf.set_y(y + 3)
    _flow(pdf, text, pdf.l_margin + pad, pdf.epw - pad - 4)
    pdf.set_y(y + height + 2)


def _bullet(pdf: _Report, text: str) -> None:
    y = pdf.get_y()
    if y + 5.1 > pdf.page_break_trigger:
        pdf.add_page()
        y = pdf.get_y()
    pdf.set_fill_color(*ACCENT)
    pdf.ellipse(pdf.l_margin + 1.2, y + 1.9, 1.5, 1.5, "F")
    _flow(pdf, text, pdf.l_margin + 5, pdf.epw - 5)
    pdf.ln(0.6)


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _numeric(cell: str) -> bool:
    """A figure cell (₹1,234 / 12.5% / −₹687 / —) is right-aligned like the briefs' number columns."""
    stripped = _plain(cell).strip()
    return stripped in ("—", "-", "–") or (any(ch.isdigit() for ch in stripped)
                                           and not any(ch.isalpha() for ch in stripped.replace("x", "")))


def _whole(cell: str) -> str | None:
    """The style of a cell wrapped whole in one marker ('!!57.1%!!' → 'crit'), else None."""
    c = cell.strip()
    return next((MARKS[m] for m in MARKS if len(c) > 4 and c.startswith(m) and c.endswith(m)
                 and c.count(m) == 2 and MARKS[m] != "b"), None)


def _tiles(pdf: _Report, head: list[str], values: list[str]) -> None:
    """A one-row figures table (the KPI line) as cards; a marked value colours its card."""
    n, gap = len(head), 2.5
    w = (pdf.epw - gap * (n - 1)) / n
    if pdf.get_y() + 24 > pdf.page_break_trigger:
        pdf.add_page()
    y = pdf.get_y() + 1
    for i, (label, value) in enumerate(zip(head, values)):
        kind = _whole(value)
        x = pdf.l_margin + i * (w + gap)
        pdf.set_fill_color(*({"crit": CRIT_FILL, "act": ACTION_FILL}.get(kind, TILE_FILL)))
        pdf.set_draw_color(*TILE_LINE)
        pdf.set_line_width(0.25)
        pdf.rect(x, y, w, 19, "DF")
        pdf.set_fill_color(*({"crit": CRIT_BAR, "act": ACTION_BAR, "good": GOOD}.get(kind, ACCENT)))
        pdf.rect(x, y, w, 0.9, "F")
        pdf.set_xy(x + 2, y + 3)
        pdf.set_font(pdf.family, "", 6.6)
        pdf.set_text_color(*MUTED)
        pdf.multi_cell(w - 4, 3, pdf.text_of(_plain(label)), new_x=XPos.LEFT, new_y=YPos.NEXT, align="L")
        pdf.set_xy(x + 2, y + 11)
        pdf.set_font(pdf.family, "B", 12 if n <= 6 else 11)
        pdf.set_text_color(*({"crit": CRIT, "good": GOOD}.get(kind, INK)))
        pdf.cell(w - 4, 6, pdf.text_of(_plain(value)))
    pdf.set_text_color(*INK)
    pdf.set_y(y + 23)


def _table(pdf: _Report, lines: list[str]) -> None:
    rows = [_cells(ln) for ln in lines if not set(ln.strip()) <= set("|-: ")]
    if not rows:
        return
    ncol = max(len(r) for r in rows)
    rows = [r + [""] * (ncol - len(r)) for r in rows]
    if len(rows) == 2 and 2 <= ncol <= 7 and all(c and _numeric(c) for c in rows[1]):
        _tiles(pdf, rows[0], rows[1])
        return
    align = ["RIGHT" if i and all(_numeric(r[i]) for r in rows[1:] if r[i]) else "LEFT" for i in range(ncol)]
    size = 8.2 if ncol <= 6 else 7.4 if ncol <= 8 else 6.5
    pdf.set_font(pdf.family, "B", size)  # bold: the widest a word gets (headings)
    # A column is never narrower than its longest word ("₹26,554" or "Orders" must not split); the rest of the page
    # width goes by the longest cell, capped so one long name cannot squeeze the figures.
    floor = [max(pdf.get_string_width(pdf.text_of(w)) for r in rows for w in (_plain(r[i]).split() or [""])) + 4
             for i in range(ncol)]
    weight = [min(max(len(_plain(r[i])) for r in rows), 38) + 3 for i in range(ncol)]
    page = pdf.epw
    widths = [page * w / sum(weight) for w in weight]
    short = sum(max(f - w, 0) for f, w in zip(floor, widths))
    slack = sum(max(w - f, 0) for f, w in zip(floor, widths))
    if short and slack:  # take the shortfall from columns with room, in proportion to their room
        widths = [f if w < f else w - (w - f) * min(short / slack, 1) for f, w in zip(floor, widths)]
    while sum(widths) > page + 0.1:  # still too wide: the widest text column gives way (names wrap, figures never)
        k = max([c for c in range(ncol) if align[c] == "LEFT"] or range(ncol), key=lambda c: widths[c])
        widths[k] -= min(sum(widths) - page, widths[k] * 0.5)
    pdf.set_fill_color(255, 255, 255)  # rows without zebra fill would take the last colour set
    pdf.set_font(pdf.family, "", size)
    pdf.set_text_color(*INK)
    pdf.set_draw_color(*RULE)
    pdf.set_line_width(0.2)
    pdf.set_x(pdf.l_margin)
    head = FontFace(emphasis="BOLD", color=(255, 255, 255), fill_color=HEAD_FILL)
    with pdf.table(col_widths=widths, width=sum(widths), text_align=align, borders_layout="HORIZONTAL_LINES",
                   line_height=5.2, headings_style=head, cell_fill_color=ZEBRA, cell_fill_mode="ROWS",
                   markdown=True, padding=(1.4, 1.8)) as table:
        for ri, r in enumerate(rows):
            row = table.row()
            for ci, c in enumerate(r):
                kind, chip = _whole(c), CHIPS.get(_plain(c).strip().casefold()) if ri else None
                text = pdf.text_of(_plain(c) if kind else c.replace("==", "").replace("!!", "").replace("++", ""))
                if chip:
                    row.cell(text, style=FontFace(emphasis="BOLD", color=chip[0], fill_color=chip[1]))
                elif ri and kind:
                    row.cell(text, style=FontFace(emphasis="BOLD", color={"crit": CRIT, "good": GOOD}.get(kind, INK),
                                                  fill_color=MARKER if kind == "act" else None))
                elif ri and ci == 0:
                    row.cell(text, style=FontFace(emphasis="BOLD"))
                else:
                    row.cell(text)
    pdf.ln(3)


CHART_LINE = re.compile(r"^\[\[chart:\s*([^\]\s]+)\s*\]\]$")  # the session email's placement line too


def _chart(pdf: _Report, png: bytes) -> None:
    from io import BytesIO

    pdf.image(BytesIO(png), w=pdf.epw)
    pdf.ln(3)


def markdown_to_pdf(title: str, body: str, charts: dict[str, list[bytes]] | None = None) -> bytes:
    """Markdown → A4 report PDF: headings, paragraphs, bullets, real pipe tables, ``---`` = new page. Inline
    ==action== (yellow marker), !!critical!! (red), ++on track++ (green), **bold**. A paragraph opening with ==, !!
    or ** is the page's call-out box; the first paragraph under a heading is its basis note (small, grey).
    No fixed sections: the caller's markdown decides the outline. ``charts`` (query id -> PNGs): a line ``[[chart:<id>]]``
    places that id's charts; charts no line places follow the body."""
    left = dict(charts or {})
    title = (title or "").strip() or "Report"
    pdf = _Report(title)
    pdf.set_margins(16, 16, 16)
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.add_page()
    # a quoted block ("> | a | b |") is printed as its content: models quote copied tables
    body = (body or "").replace("\r\n", "\n").replace("​", "").replace("﻿", "")
    lines = [ln.lstrip()[1:].lstrip() if ln.lstrip().startswith(">") else ln for ln in body.split("\n")]
    i, note = 0, False
    while i < len(lines):
        stripped = lines[i].strip()
        if stripped.startswith("|"):
            j = i
            while j < len(lines) and lines[j].strip().startswith("|"):
                j += 1
            _table(pdf, lines[i:j])
            i, note = j, False
            continue
        i += 1
        if (m := CHART_LINE.match(stripped)) and m.group(1) in left:
            for png in left.pop(m.group(1)):
                _chart(pdf, png)
            note = False
        elif not stripped:
            pdf.ln(1.5)
        elif set(stripped) <= set("-") and len(stripped) >= 3:
            if pdf.get_y() > 50:  # a section that spilled a line onto a fresh page keeps the next one there
                pdf.add_page()
        elif stripped.startswith("#"):
            level = len(stripped) - len(stripped.lstrip("#"))
            _heading(pdf, stripped.lstrip("#").strip(), level)
            note = level <= 2
        elif stripped.startswith(("- ", "* ")):
            _bullet(pdf, stripped[2:].strip())
            note = False
        elif note or stripped.startswith("**How to read"):
            _write(pdf, stripped, 4.3, 8, MUTED)
            pdf.ln(1.5)
            note = False
        elif stripped.startswith("!!"):
            _callout(pdf, stripped, CRIT_FILL, CRIT_BAR)
        elif stripped.startswith("=="):
            _callout(pdf, stripped, ACTION_FILL, ACTION_BAR)
        elif stripped.startswith("**"):
            _callout(pdf, stripped, INFO_FILL, ACCENT)
        else:
            _write(pdf, stripped)
            pdf.ln(0.8)
    for pngs in left.values():
        for png in pngs:
            _chart(pdf, png)
    out = pdf.output()
    return out if isinstance(out, (bytes, bytearray)) else bytes(out)


def build_report_tools(state: TurnState) -> list[Any]:
    def _store(att: Attachment) -> None:
        state.attachments.append(att)

    async def build_report_pdf(ctx: RunContext[SelericDeps], title: str, body_markdown: str,
                               charts: list[str] | None = None) -> ToolResult:
        """Build a PDF from this run's report text and keep it as an attachment for delivery.

        ``title`` is the document title / file stem. ``body_markdown`` is the full body you want in the PDF
        (follow the operator's format document or schedule task — do not invent a fixed outline). Call after
        figures are computed with run_python / data tools. The email or chat delivery attaches files this run built.
        Colour by meaning, sparingly: ==action to take== (yellow marker), !!critical figure or action!! (red),
        ++on track++ (green); a whole table cell may be wrapped too. A paragraph opening with == or !! is boxed.
        ``charts``: query ids of fetched time series (one row per date) to draw as trend charts; put a line
        ``[[chart:<query_id>]]`` where each belongs (one with no such line goes after the body).
        """
        pngs: dict[str, list[bytes]] = {}
        if charts:
            found, missing = charts_for(ctx.deps, charts, by_query=state.by_query)
            flat = [q for q in charts if q in found and not found[q]]
            if missing or flat:
                return ToolResult(success=False, retryable=True, error_code="REPORT_PDF",
                                  summary=f"Cannot chart query id(s) {missing + flat}: "
                                          + ("no stored rows. " if missing else "")
                                          + ("not a single time series (a chart needs one row per date, no breakdown). " if flat else "")
                                          + f"Chartable: {[q for q in charts if found.get(q)]}. Build again with just those, "
                                          "or show that data as a table. Nothing was built.")
            pngs = {q: [a.content for _, a in pairs] for q, pairs in found.items()}
        name = f"{_slug(title, 'report')}.pdf"
        inserts = PDF_INSERTS.get()
        lines = (body_markdown or "").splitlines()
        missing = [k for k in inserts if not any(line.strip() == k for line in lines)]
        if missing:
            return ToolResult(success=False, retryable=True, error_code="REPORT_PDF",
                              summary=f"Put a line containing only {missing[0]} where that block belongs; the system "
                                      "inserts the computed block there. Then build again.")
        body_markdown = "\n".join(_insert(lines, inserts))
        try:
            content = markdown_to_pdf(title, body_markdown, pngs)
        except Exception as exc:
            return ToolResult(success=False, retryable=True, error_code="REPORT_PDF",
                              summary=f"PDF not built: {type(exc).__name__}: {exc}")
        if not content:
            return ToolResult(success=False, retryable=True, error_code="REPORT_PDF", summary="PDF builder returned empty bytes.")
        _store(Attachment(name, content, PDF_MIME))
        save_local_copy(name, content)
        return ToolResult(success=True, summary=f"PDF ready ({name}, {len(content)} bytes). Delivery will attach it.")

    async def build_report_xlsx(ctx: RunContext[SelericDeps], title: str, query_ids: list[str]) -> ToolResult:
        """Build an Excel workbook from fetched query results and keep it as an attachment for delivery.

        ``query_ids`` must be results already fetched this turn (same ids run_python uses). Empty or missing ids
        refuse rather than invent sheets. Call after the data tools; delivery attaches files this run built.
        """
        if not query_ids:
            return ToolResult(success=False, retryable=True, error_code="REPORT_XLSX",
                              summary="No query_ids given: fetch data first, then pass those query ids.")
        datasets, missing = datasets_for(ctx.deps, query_ids, by_query=state.by_query)
        if missing:
            return ToolResult(success=False, retryable=True, error_code="REPORT_XLSX",
                              summary=(f"No stored rows for query id(s) {missing}. Fetched with rows: "
                                       f"{[q for q in query_ids if q not in missing]}. Nothing attached."))
        name = f"{_slug(title, 'seleric-data')}.xlsx"
        content = build_workbook(datasets)
        _store(Attachment(name, content, XLSX_MIME))
        return ToolResult(success=True,
                          summary=f"Excel ready ({name}, {len(content)} bytes, {len(datasets)} sheet(s)). Delivery will attach it.")

    return [build_report_pdf, build_report_xlsx]
