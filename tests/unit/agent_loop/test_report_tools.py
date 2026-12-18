"""Generic PDF/Excel report tools and delivery attachment wiring."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from seleric_swarm.agent.mcp_toolset import TurnState
from seleric_swarm.agent.report_tools import build_report_tools, markdown_to_pdf
from seleric_swarm.mail.excel import Column, Dataset, build_workbook
from seleric_swarm.mail.recipients import Contact, ContactBook
from seleric_swarm.mail.send import Attachment, MailService, SendReceipt
from seleric_swarm.mail.session import MailRuntime, disable_mail, set_mail_runtime
from seleric_swarm.services.bots import delivery


def test_markdown_to_pdf_is_non_empty_and_handles_rupees() -> None:
    pdf = markdown_to_pdf("Brief", "## What happened\n\nSpend was **₹12,000**.\n\n| Check | Now |\n|---|---|\n| Orders | 11 |\n")
    assert pdf[:4] == b"%PDF" and len(pdf) > 200


def test_markdown_to_pdf_keeps_body_under_headings_not_right_margin(tmp_path) -> None:
    """Regression: leftover multi_cell chunks used to stack as a thin column on the right edge."""
    import subprocess
    from pathlib import Path

    body = (
        "30 November 2026 | Decision: hold budgets. Spend is on pace for a Monday. Dog Jacket is converting.\n\n"
        "## Where today sits\n\n"
        "Spend through 16:00 IST was Rs 21,400, within the usual Monday same-hour range of Rs 16,178-Rs 30,605. "
        "Live Meta delivery is normal.\n\n"
        "## Seven-day trend\n\n"
        "Week of 23-29 Nov vs 16-22 Nov: spend fell 19.9% and orders fell 5.1%.\n"
    )
    path = Path(tmp_path) / "brief.pdf"
    path.write_bytes(markdown_to_pdf("Tilting Heads - Hourly Meta execution brief", body))
    text = subprocess.check_output(["pdftotext", "-layout", str(path), "-"], text=True)
    # Body must sit under the heading, not as orphan fragments on the far right.
    assert "Where today sits" in text and "delivery is normal" in text
    assert "Seven-day trend" in text and "spend fell 19.9%" in text
    # Broken layout left ~40 spaces then a mid-word fragment (e.g. "convertin").
    import re
    body_text = "\n".join(ln for ln in text.splitlines() if not ln.startswith("Seleric ·"))  # footer page number sits right
    assert not re.search(r" {20,}\S{3,}$", body_text, re.M)


def test_markdown_to_pdf_tables_rupees_and_page_breaks(tmp_path) -> None:
    import subprocess
    from pathlib import Path

    body = ("Gross sales were **₹1,28,853**.\n\n| Campaign | Spend | Gross sales |\n|---|---:|---:|\n"
            "| Seasonal PMax | ₹8,672 | ₹31,200 |\n| Stairs · 25 Nov | ₹1,878 | — |\n\n---\n\n## Funnel\n\nSessions held.\n")
    path = Path(tmp_path) / "brief.pdf"
    path.write_bytes(markdown_to_pdf("Tilting Heads · Daily brief", body))
    text = subprocess.check_output(["pdftotext", "-layout", str(path), "-"], text=True)
    pages = text.split("\f")
    assert "₹1,28,853" in pages[0] and "Seasonal PMax" in pages[0] and "₹31,200" in pages[0]
    assert "|" not in pages[0].replace("Seleric ·", "")  # a real table, not pipe text
    assert "Funnel" in pages[1] and "Page 2 of 2" in pages[1]


@pytest.mark.asyncio
async def test_build_report_pdf_stores_attachment_on_turn_state() -> None:
    state = TurnState()
    tool = next(t for t in build_report_tools(state) if t.__name__ == "build_report_pdf")
    out = await tool(SimpleNamespace(deps=SimpleNamespace()), title="Daily brief", body_markdown="# Hello\n\nAll calm.")
    assert out.success and len(state.attachments) == 1
    att = state.attachments[0]
    assert att.name.endswith(".pdf") and att.content[:4] == b"%PDF"


@pytest.mark.asyncio
async def test_build_report_pdf_saves_a_local_copy_only_when_the_env_names_a_folder(tmp_path, monkeypatch) -> None:
    state = TurnState()
    tool = next(t for t in build_report_tools(state) if t.__name__ == "build_report_pdf")
    monkeypatch.delenv("REPORT_PDF_SAVE_DIR", raising=False)
    await tool(SimpleNamespace(deps=SimpleNamespace()), title="Brief", body_markdown="# A")
    monkeypatch.setenv("REPORT_PDF_SAVE_DIR", str(tmp_path / "pdfs"))
    out = await tool(SimpleNamespace(deps=SimpleNamespace()), title="Brief", body_markdown="# A")
    saved = list((tmp_path / "pdfs").iterdir())
    assert out.success and len(saved) == 1 and saved[0].name.endswith("-Brief.pdf") and saved[0].read_bytes()[:4] == b"%PDF"
    monkeypatch.setenv("REPORT_PDF_SAVE_DIR", "/proc/no-such-dir")  # unwritable: the report still succeeds
    assert (await tool(SimpleNamespace(deps=SimpleNamespace()), title="Brief", body_markdown="# A")).success


@pytest.mark.asyncio
async def test_build_report_xlsx_refuses_missing_query_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    state = TurnState()
    tool = next(t for t in build_report_tools(state) if t.__name__ == "build_report_xlsx")

    def fake_datasets(deps, query_ids, *, by_query=None):
        return [], list(query_ids)

    monkeypatch.setattr("seleric_swarm.agent.report_tools.datasets_for", fake_datasets)
    out = await tool(SimpleNamespace(deps=SimpleNamespace()), title="Data", query_ids=["q_missing"])
    assert not out.success and state.attachments == [] and "q_missing" in out.summary


@pytest.mark.asyncio
async def test_build_report_xlsx_stores_workbook(monkeypatch: pytest.MonkeyPatch) -> None:
    state = TurnState()
    tool = next(t for t in build_report_tools(state) if t.__name__ == "build_report_xlsx")
    ds = Dataset(name="Spend", columns=[Column("spend", "Spend", "number")], rows=[{"spend": 100}])

    def fake_datasets(deps, query_ids, *, by_query=None):
        return [ds], []

    monkeypatch.setattr("seleric_swarm.agent.report_tools.datasets_for", fake_datasets)
    out = await tool(SimpleNamespace(deps=SimpleNamespace()), title="Spend pack", query_ids=["q1"])
    assert out.success and state.attachments[0].name.endswith(".xlsx")
    assert state.attachments[0].content[:2] == b"PK"  # zip/xlsx


def test_delivery_attaches_files_when_present_and_html_only_when_not() -> None:
    class _Fake:
        def __init__(self) -> None:
            self.sent = []

        async def send(self, draft):
            self.sent.append(draft)
            return SendReceipt("m1")

    fake = _Fake()
    book = ContactBook(contacts=[Contact(name="Asha", email="asha@example.com")])
    set_mail_runtime(MailRuntime(MailService(fake), "bots@example.com", book))
    bot = {"bot_id": "bot_1", "name": "Marketing", "notify": {"email": ["Asha"]}}
    run = {"run_id": "run_a", "trigger_kind": "cron", "reason": "schedule due"}
    answer = "All calm.\n\nOUTCOME: no_action — pacing normal"
    try:
        rows = asyncio.run(delivery.deliver(bot, run, "no_action", "pacing normal", answer, None))
        assert fake.sent[0].attachments == ()
        pdf = Attachment("brief.pdf", markdown_to_pdf("T", "Body"), "application/pdf")
        rows2 = asyncio.run(delivery.deliver(bot, run, "no_action", "pacing normal", answer, None, attachments=[pdf]))
    finally:
        disable_mail()
    assert rows[1]["outcome"] == "completed" and "with" not in rows[1]["summary"]
    assert rows2[1]["outcome"] == "completed" and "brief.pdf" in rows2[1]["summary"]
    assert fake.sent[1].attachments[0].name == "brief.pdf"
    assert build_workbook([Dataset(name="X", columns=[Column("a", "A")], rows=[{"a": 1}])])[:2] == b"PK"


def test_failed_run_is_not_emailed() -> None:
    bot = {"bot_id": "bot_1", "name": "Marketing", "notify": {"email": ["Asha"]}}
    run = {"run_id": "run_f", "trigger_kind": "cron", "reason": "schedule due"}
    rows = asyncio.run(delivery.deliver(bot, run, None, "", "The agent could not complete this question.", None, status="failed"))
    assert [r["tool"] for r in rows] == ["notification_center", "email"] and rows[1]["outcome"] == "skipped"


def test_markdown_to_pdf_table_never_splits_a_word(tmp_path) -> None:
    import subprocess
    from pathlib import Path

    head = "| Latest Friday snapshot, not hour-aligned | Gross sales | Ad spend | Spend ratio | Orders | Average order | Sales excl. returns | Contribution after ads |"
    body = head + "\n|---|---|---|---|---|---|---|---|\n| Around 14:11 IST | ₹46,516 | ₹26,554 | 57.1% | 19 | ₹2,448 | ₹44,132 | −₹674 |\n"
    path = Path(tmp_path) / "t.pdf"
    path.write_bytes(markdown_to_pdf("T", body))
    text = subprocess.check_output(["pdftotext", "-layout", str(path), "-"], text=True)
    assert "₹26,554" in text and "Orders" in text and "Orde" not in text.replace("Orders", "")


def test_markdown_to_pdf_quoted_table_renders_as_table() -> None:
    plain = "| Campaign | Spend |\n|---|---:|\n| CrabDash | ₹126 |"
    quoted = "\n".join("> " + ln for ln in plain.split("\n"))
    # same document but the timestamp: the quote marks are gone and the table is a table
    assert len(markdown_to_pdf("T", quoted)) == len(markdown_to_pdf("T", plain))
    assert len(markdown_to_pdf("T", quoted)) != len(markdown_to_pdf("T", "x" + plain))


def test_build_report_pdf_inserts_computed_block_at_marker() -> None:
    from seleric_swarm.agent.report_tools import PDF_INSERTS

    state = TurnState()
    build_pdf = build_report_tools(state)[0]
    token = PDF_INSERTS.set({"[[IMPACT]]": "| Campaign | Spend |\n|---|---:|\n| CrabDash | ₹163 |"})
    try:
        refused = asyncio.run(build_pdf(None, "T", "## Impact\nno marker here"))
        assert not refused.success and "[[IMPACT]]" in refused.summary and not state.attachments
        done = asyncio.run(build_pdf(None, "T", "## Impact\n[[IMPACT]]\nText after."))
        assert done.success and len(state.attachments) == 1
    finally:
        PDF_INSERTS.reset(token)
    plain = markdown_to_pdf("T", "## Impact\n| Campaign | Spend |\n|---|---:|\n| CrabDash | ₹163 |\nText after.")
    assert len(state.attachments[0].content) == len(plain)  # the block, rendered as a real table


def test_markdown_to_pdf_wide_table_with_long_names_fits_the_page() -> None:
    head = ("| Campaign | Live change | Hours (IST) | Spend | vs before | vs yday | Clicks · CTR · CPC | Orders (usual) | "
            "Order value | Spend/sales |\n|---|---|---|---:|---:|---:|---|---:|---:|---:|")
    row = ("| TH-487-COMFYCLIMBSTAIRS-25NOV-WITH-A-VERY-LONG-SUFFIX | no change in budget or status | 15:00–15:44 (first 44 "
           "min; baselines pro-rated) | ₹87 | -39% | — | 6 · 4.11% · ₹14 | 0 (0.4) | ₹0 | — |")
    assert markdown_to_pdf("T", head + "\n" + row)


def test_markdown_to_pdf_meaning_markers_are_styled_not_printed(tmp_path) -> None:
    import subprocess
    from pathlib import Path

    from seleric_swarm.agent.report_tools import _runs

    assert _runs("a ==act== !!x!! ++ok++ **b**") == [("a ", frozenset()), ("act", {"act"}), (" ", frozenset()),
                                                     ("x", {"crit"}), (" ", frozenset()), ("ok", {"good"}),
                                                     (" ", frozenset()), ("b", {"b"})]
    assert _runs("C++ stays") == [("C++ stays", frozenset())]  # an unpaired marker prints as typed
    body = ("==Hold increases.== Spend over limit by !!₹590!!.\n\n| Gross sales | Spend ratio |\n|---:|---:|\n"
            "| ₹48,544 | !!41.2%!! |\n\n| Campaign | Status | Next |\n|---|---|---|\n| CrabDash | Overtaken | ==Verify== |\n")
    path = Path(tmp_path) / "m.pdf"
    path.write_bytes(markdown_to_pdf("Brand · Brief · Saturday", body))
    text = subprocess.check_output(["pdftotext", "-layout", str(path), "-"], text=True)
    assert "Hold increases." in text and "₹590" in text and "41.2%" in text and "Verify" in text
    assert "==" not in text and "!!" not in text


def test_marker_inside_a_sentence_does_not_insert_twice() -> None:
    from seleric_swarm.agent.report_tools import _insert

    out = _insert(["Basis: impact from the [[IMPACT]] marker.", "[[IMPACT]]", "[[IMPACT]]", "[[PLAN_DEMAND]]"],
                  {"[[IMPACT]]": "TABLE", "[[PLAN_DEMAND]]": "DEMAND"})
    assert out == ["Basis: impact from the  marker.", "TABLE", "DEMAND"]


def test_markdown_to_pdf_draws_charts_where_placed_and_the_rest_after(tmp_path) -> None:
    import re
    import subprocess
    import zlib
    from pathlib import Path

    from seleric_swarm.mail.chart import chart_png
    from seleric_swarm.mail.excel import Column as Col
    from seleric_swarm.mail.excel import Dataset as Ds

    rows = [{"period_start": f"2026-10-2{d}", "gross_sales": 1000.0 * d} for d in range(1, 8)]
    png = chart_png(Ds("Gross sales", [Col("period_start", "Date", "date"), Col("gross_sales", "Gross sales", "currency")], rows))
    assert png
    plain = markdown_to_pdf("Brief", "## Trend\n\nSales rose.\n\n[[chart:q1]]\n\nEnd.")
    drawn = markdown_to_pdf("Brief", "## Trend\n\nSales rose.\n\n[[chart:q1]]\n\nEnd.", {"q1": [png], "q2": [png]})
    assert b"/Subtype /Image" in drawn and b"/Subtype /Image" not in plain
    pages = [zlib.decompress(m) for m in re.findall(rb"stream\r?\n(.*?)endstream", drawn, re.DOTALL) if m[:2] == b"x\x9c"]
    assert sum(page.count(b" Do") for page in pages) == 2  # q1 where placed, q2 after the body
    path = Path(tmp_path) / "brief.pdf"
    path.write_bytes(drawn)
    text = subprocess.check_output(["pdftotext", str(path), "-"], text=True)
    assert "[[chart" not in text and "Sales rose." in text and "End." in text
