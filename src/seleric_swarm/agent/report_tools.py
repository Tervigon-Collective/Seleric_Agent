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
from seleric_swarm.mail.evidence import datasets_for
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
_HEAD = FontFace(emphasis="BOLD", fill_color=(228, 232, 238))
# D-268: blocks computed in code that a run puts into its PDF verbatim; the model writes only the marker line
PDF_INSERTS: ContextVar[dict[str, str]] = ContextVar("pdf_inserts", default={})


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


class _Report(FPDF):
    """A4 report: brand/title header and 'Seleric · title · n/N' footer on every page (the brief layout)."""

    def __init__(self, title: str) -> None:
        super().__init__(format="A4")
        self.report_title = title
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
        self.set_font(self.family, "B", 8)
        self.set_text_color(90, 90, 90)
        self.set_xy(self.l_margin, 8)
        self.cell(0, 5, self.text_of(self.report_title.upper()), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_draw_color(200, 200, 200)
        self.line(self.l_margin, 14, self.w - self.r_margin, 14)
        self.set_text_color(0, 0, 0)
        self.set_y(18)

    def footer(self) -> None:
        self.set_y(-12)
        self.set_font(self.family, "", 7.5)
        self.set_text_color(110, 110, 110)
        self.cell(0, 5, self.text_of(f"Seleric · {self.report_title}"), align="L")
        self.set_x(self.l_margin)
        self.cell(0, 5, f"{self.page_no()}/{{nb}}", align="R")
        self.set_text_color(0, 0, 0)


def _pdf_text(value: str) -> str:
    """Latin-1 text for the core fonts (kept for callers that print without the report font)."""
    for k, v in _LATIN1.items():
        value = (value or "").replace(k, v)
    return value.encode("latin-1", "replace").decode("latin-1")


def _write(pdf: _Report, text: str, height: float = 5.6, align: str = "J") -> None:
    """Write a full-width paragraph. Always reset X — a mid-page cursor made body text stack on the right edge."""
    text = pdf.text_of(text)
    if not text:
        return
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(0, height, text, new_x=XPos.LMARGIN, new_y=YPos.NEXT, wrapmode=WrapMode.WORD, markdown=True,
                   align=align)


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _numeric(cell: str) -> bool:
    """A figure cell (₹1,234 / 12.5% / −₹687 / —) is right-aligned like the briefs' number columns."""
    stripped = cell.replace("*", "").strip()
    return stripped in ("—", "-", "–") or (any(ch.isdigit() for ch in stripped)
                                           and not any(ch.isalpha() for ch in stripped.replace("x", "")))


def _table(pdf: _Report, lines: list[str]) -> None:
    rows = [_cells(ln) for ln in lines if not set(ln.strip()) <= set("|-: ")]
    if not rows:
        return
    ncol = max(len(r) for r in rows)
    rows = [r + [""] * (ncol - len(r)) for r in rows]
    align = ["RIGHT" if i and all(_numeric(r[i]) for r in rows[1:] if r[i]) else "LEFT" for i in range(ncol)]
    size = 8.5 if ncol <= 6 else 7.5 if ncol <= 8 else 6.5
    pdf.set_font(pdf.family, "B", size)  # bold: the widest a word gets (headings)
    # A column is never narrower than its longest word ("₹26,554" or "Orders" must not split); the rest of the page
    # width goes by the longest cell, capped so one long name cannot squeeze the figures.
    floor = [max(pdf.get_string_width(pdf.text_of(w)) for r in rows for w in (r[i].replace("*", "").split() or [""])) + 4
             for i in range(ncol)]
    weight = [min(max(len(r[i].replace("*", "")) for r in rows), 38) + 3 for i in range(ncol)]
    page = pdf.w - pdf.l_margin - pdf.r_margin
    widths = [page * w / sum(weight) for w in weight]
    short = sum(max(f - w, 0) for f, w in zip(floor, widths))
    slack = sum(max(w - f, 0) for f, w in zip(floor, widths))
    if short and slack:  # take the shortfall from columns with room, in proportion to their room
        widths = [f if w < f else w - (w - f) * min(short / slack, 1) for f, w in zip(floor, widths)]
    if sum(widths) > page:  # long unbreakable words (campaign names) overflow: fit the page, the longest may wrap
        widths = [w * page / sum(widths) for w in widths]
    pdf.set_font(pdf.family, "", size)
    pdf.set_x(pdf.l_margin)
    with pdf.table(col_widths=widths, width=sum(widths), text_align=align, borders_layout="HORIZONTAL_LINES", line_height=5.4,
                   headings_style=_HEAD, cell_fill_color=(246, 246, 246), cell_fill_mode="ROWS",
                   markdown=True, padding=(1.2, 1.5)) as table:
        for r in rows:
            row = table.row()
            for c in r:
                row.cell(pdf.text_of(c))
    pdf.ln(3)


def markdown_to_pdf(title: str, body: str) -> bytes:
    """Markdown → A4 report PDF: headings, paragraphs with **bold**, bullets, real pipe tables, ``---`` = new page.
    No fixed sections: the caller's markdown decides the outline."""
    title = (title or "").strip() or "Report"
    pdf = _Report(title)
    pdf.set_margins(15, 15, 15)
    pdf.set_auto_page_break(auto=True, margin=16)
    pdf.add_page()
    pdf.set_font(pdf.family, "B", 17)
    _write(pdf, title, 8)
    pdf.ln(2)
    pdf.set_font(pdf.family, size=10)
    # a quoted block ("> | a | b |") is printed as its content: models quote copied tables
    body = (body or "").replace("\r\n", "\n").replace("\u200b", "").replace("\ufeff", "")
    lines = [ln.lstrip()[1:].lstrip() if ln.lstrip().startswith(">") else ln for ln in body.split("\n")]
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        stripped = line.strip()
        if stripped.startswith("|"):
            j = i
            while j < len(lines) and lines[j].strip().startswith("|"):
                j += 1
            _table(pdf, lines[i:j])
            pdf.set_font(pdf.family, size=10)
            i = j
            continue
        i += 1
        if not stripped:
            pdf.ln(2.5)
        elif set(stripped) <= set("-") and len(stripped) >= 3:
            if pdf.get_y() > 45:  # a section that spilled a line onto a fresh page keeps the next one there
                pdf.add_page()
        elif stripped.startswith("#"):
            level = len(stripped) - len(stripped.lstrip("#"))
            size, gap = {1: (15, 7.5), 2: (13, 7)}.get(level, (11, 6))
            pdf.ln(1.5)
            pdf.set_font(pdf.family, "B", size)
            _write(pdf, stripped.lstrip("#").strip().replace("**", ""), gap)
            pdf.set_font(pdf.family, size=10)
        elif stripped.startswith(("- ", "* ")):
            _write(pdf, f"  •  {stripped[2:].strip()}", align="L")  # justified wraps stretch the bullet indent
        else:
            _write(pdf, stripped)
    out = pdf.output()
    return out if isinstance(out, (bytes, bytearray)) else bytes(out)


def build_report_tools(state: TurnState) -> list[Any]:
    def _store(att: Attachment) -> None:
        state.attachments.append(att)

    async def build_report_pdf(ctx: RunContext[SelericDeps], title: str, body_markdown: str) -> ToolResult:
        """Build a PDF from this run's report text and keep it as an attachment for delivery.

        ``title`` is the document title / file stem. ``body_markdown`` is the full body you want in the PDF
        (follow the operator's format document or schedule task — do not invent a fixed outline). Call after
        figures are computed with run_python / data tools. The email or chat delivery attaches files this run built.
        """
        del ctx  # figures already baked into body_markdown by the model
        name = f"{_slug(title, 'report')}.pdf"
        missing = [k for k in PDF_INSERTS.get() if k not in (body_markdown or "")]
        if missing:
            return ToolResult(success=False, retryable=True, error_code="REPORT_PDF",
                              summary=f"Put a line containing only {missing[0]} where that block belongs; the system "
                                      "inserts the computed block there. Then build again.")
        for marker, block in PDF_INSERTS.get().items():
            body_markdown = body_markdown.replace(marker, block)
        try:
            content = markdown_to_pdf(title, body_markdown)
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
