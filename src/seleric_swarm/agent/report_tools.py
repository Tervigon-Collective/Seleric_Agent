"""Generic PDF / Excel report builders for chat and bots.

No fixed report outline: the caller supplies title + body markdown or query ids. Built files are stored on
``TurnState.attachments`` so bot delivery (or a later chat email) can attach whatever this run produced.
"""

from __future__ import annotations

import re
from typing import Any

from fpdf import FPDF
from fpdf.enums import XPos, YPos, WrapMode
from pydantic_ai import RunContext

from seleric_swarm.agent.dependencies import SelericDeps
from seleric_swarm.agent.mcp_toolset import TurnState
from seleric_swarm.agent.output import ToolResult
from seleric_swarm.mail.evidence import datasets_for
from seleric_swarm.mail.excel import build_workbook
from seleric_swarm.mail.send import Attachment

_SAFE = re.compile(r"[^A-Za-z0-9._-]+")
PDF_MIME = "application/pdf"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _slug(title: str, fallback: str) -> str:
    return (_SAFE.sub("-", (title or "").strip()).strip("-")[:48] or fallback)


def _pdf_text(value: str) -> str:
    """Core PDF fonts are Latin-1; keep rupees and dashes readable without embedding a font."""
    return (value or "").replace("₹", "Rs ").replace("•", "-").replace("→", "->").replace("–", "-").replace("—", "-").encode(
        "latin-1", "replace").decode("latin-1")


def _write(pdf: FPDF, text: str, height: float = 6) -> None:
    """Write a full-width paragraph. Always reset X — a mid-page cursor made body text stack on the right edge."""
    text = _pdf_text(text)
    if not text:
        return
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(0, height, text, new_x=XPos.LMARGIN, new_y=YPos.NEXT, wrapmode=WrapMode.CHAR)


def markdown_to_pdf(title: str, body: str) -> bytes:
    """Minimal markdown → PDF (headings, bullets, paragraphs, pipe tables as monospace lines). No fixed sections."""
    pdf = FPDF(format="A4")
    pdf.set_margins(15, 15, 15)
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    _write(pdf, title.strip() or "Report", 8)
    pdf.ln(4)
    pdf.set_font("Helvetica", size=11)
    for raw in (body or "").replace("\r\n", "\n").split("\n"):
        line = raw.rstrip()
        if not line.strip():
            pdf.ln(3)
            continue
        if set(line.strip()) <= set("|-: "):  # markdown table rule row
            continue
        if line.startswith("### "):
            pdf.set_font("Helvetica", "B", 12)
            _write(pdf, line[4:].strip(), 7)
            pdf.set_font("Helvetica", size=11)
        elif line.startswith("## "):
            pdf.set_font("Helvetica", "B", 13)
            _write(pdf, line[3:].strip(), 7)
            pdf.set_font("Helvetica", size=11)
        elif line.startswith("# "):
            pdf.set_font("Helvetica", "B", 14)
            _write(pdf, line[2:].strip(), 8)
            pdf.set_font("Helvetica", size=11)
        elif line.lstrip().startswith("|"):
            pdf.set_font("Courier", size=8)
            _write(pdf, line.strip(), 5)
            pdf.set_font("Helvetica", size=11)
        elif line.lstrip().startswith(("- ", "* ")):
            _write(pdf, f"  - {line.lstrip()[2:].strip()}")
        else:
            _write(pdf, re.sub(r"\*\*([^*]+)\*\*", r"\1", line))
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
        try:
            content = markdown_to_pdf(title, body_markdown)
        except Exception as exc:
            return ToolResult(success=False, retryable=True, error_code="REPORT_PDF",
                              summary=f"PDF not built: {type(exc).__name__}: {exc}")
        if not content:
            return ToolResult(success=False, retryable=True, error_code="REPORT_PDF", summary="PDF builder returned empty bytes.")
        _store(Attachment(name, content, PDF_MIME))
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
