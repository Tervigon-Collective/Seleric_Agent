"""Where a finished bot run goes besides the Bots page (D-244 B7, B19, B20): the Notification Center feed and email.

B20 rule, evaluated once per run: a scheduled (cron) run always reports (daily summary); any automatic run that ends
``action_needed`` reports; ``unverified`` reports only when the bot's previous automatic run was unverified too
(two in a row); chat and manual runs never do — the person who asked is already looking at the answer.

A run that reports gets one ``delivery`` activity row (``tool = notification_center``); the Notification Center reads
those rows, so the rule lives here only. Email goes to the bot's own recipient list (B19). The operator chose those
recipients when configuring the bot, which is the approval for these summaries (D-257: a schedule may name its own
recipients, chosen the same way); the send itself goes through the
existing MailService (one sender wins, status recorded).
"""

from __future__ import annotations

import logging
from typing import Any

from seleric_swarm.mail.draft import AdHoc, EmailTable, render_ad_hoc
from seleric_swarm.mail.recipients import Clarify, resolve
from seleric_swarm.mail.send import Attachment, Draft, SendStatus
from seleric_swarm.mail.session import get_mail_runtime

_log = logging.getLogger("seleric.bots.delivery")

NEVER = ("chat", "manual")
OUTCOME_WORDS = {"action_needed": "action needed", "no_action": "no action", "cleared": "cleared", "unverified": "could not check"}


def why_notify(trigger_kind: str, outcome: str | None, previous_outcome: str | None) -> str | None:
    """Why this run is reported, or None when it stays on the Bots page only."""
    if trigger_kind in NEVER:
        return None
    if outcome == "action_needed":
        return "action needed"
    if outcome == "unverified" and previous_outcome == "unverified":
        return "could not check, twice in a row"
    if trigger_kind == "cron":
        return "scheduled summary"
    return None


def _body(answer: str) -> str:
    """The answer without its machine-readable OUTCOME line (the subject carries the verdict)."""
    lines = answer.strip().splitlines()
    while lines and lines[-1].strip().strip("*").strip().upper().startswith("OUTCOME:"):
        lines.pop()
    return "\n".join(lines).strip()


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def tables(body: str) -> tuple[str, dict[str, list[EmailTable]]]:
    """Markdown pipe tables in the answer → email tables (the mail renderer only knows its own), each left as a
    [[table:id]] placeholder where it stood."""
    chunks, found = [], {}
    for chunk in body.split("\n\n"):
        lines = [ln for ln in chunk.strip().splitlines() if ln.strip()]
        if len(lines) < 2 or not all(ln.lstrip().startswith("|") for ln in lines):
            chunks.append(chunk)
            continue
        rows = [_cells(ln) for ln in lines if not set(ln) <= set("|-: ")]
        key = f"answer{len(found) + 1}"
        found[key] = [EmailTable(title="Checks", subtitle="", headers=rows[0], rows=rows[1:], align=["l"] * len(rows[0]))]
        chunks.append(f"[[table:{key}]]")
    return "\n\n".join(chunks), found


def subject(bot: dict[str, Any], outcome: str | None, why: str) -> str:
    verdict = OUTCOME_WORDS.get(outcome or "", "finished")
    return f"[Seleric bot] {bot['name']}: {verdict}" + (f" — {why[:120]}" if why else "")


def recipients(bot: dict[str, Any], trigger: dict[str, Any] | None) -> list[str]:
    """The schedule's own recipients when it has them, else the bot's."""
    own = ((trigger or {}).get("config") or {}).get("email") if (trigger or {}).get("kind") == "cron" else None
    return list(own or (bot.get("notify") or {}).get("email") or [])


def schedule_requires_pdf(trigger: dict[str, Any] | None) -> bool:
    """True when the schedule's task tells the bot to attach a PDF via ``build_report_pdf``."""
    return "build_report_pdf" in str(((trigger or {}).get("config") or {}).get("task") or "").lower()


def _attachments(files: list[Attachment] | None) -> tuple[Attachment, ...]:
    """Only real files with bytes (agent-built PDF/xlsx); never invent an attachment from the answer alone."""
    return tuple(a for a in (files or []) if isinstance(a, Attachment) and a.name and a.content)


def _has_pdf(files: tuple[Attachment, ...]) -> bool:
    return any(a.name.lower().endswith(".pdf") for a in files)


async def email(bot: dict[str, Any], run: dict[str, Any], outcome: str | None, why: str, answer: str,
                trigger: dict[str, Any] | None = None,
                attachments: list[Attachment] | None = None) -> dict[str, Any] | None:
    """Send the run to its recipients; the activity row describing what happened (None: nobody to send to)."""
    refs = recipients(bot, trigger)
    if not refs:
        return None
    mail = get_mail_runtime()
    if mail is None:
        return {"tool": "email", "outcome": "failed", "summary": "Email is not set up on this server; nothing sent."}
    to: list[str] = []
    for ref in refs:
        found = resolve(ref, mail.contacts)
        if isinstance(found, Clarify):  # a contact removed since the bot was saved: skip it, say so
            _log.warning("bots_email_recipient_unresolved bot=%s", bot["bot_id"])
            continue
        to += [a for a in found.addresses if a not in to]
    if not to:
        return {"tool": "email", "outcome": "failed", "summary": "None of the bot's email recipients resolve any more."}
    files = _attachments(attachments)
    # Briefs that must attach a PDF must not go out body-only (2026-12-06 hourly: attachments=[]).
    if schedule_requires_pdf(trigger) and not _has_pdf(files):
        return {
            "tool": "email",
            "target": ", ".join(to),
            "outcome": "failed",
            "summary": "PDF was required but not built; email not sent.",
            "detail": {"attachments": []},
        }
    footer = f"Started by: {run['trigger_kind']} — {run['reason'][:300]}\n\nSent by the Seleric bot \"{bot['name']}\" (read-only)."
    body, found = tables(f"{_body(answer) or why}\n\n{footer}")
    title = ((trigger or {}).get("config") or {}).get("title")  # a schedule's report is named by its schedule
    rendered = render_ad_hoc(AdHoc(subject=f"[Seleric bot] {bot['name']}: {title}" if title else subject(bot, outcome, why),
                                   body=body, tables=found))
    draft = Draft(sender=mail.sender, to=tuple(to), subject=rendered.subject, html=rendered.html, text=rendered.text,
                  attachments=files)
    try:
        rec = mail.service.create(draft, meta={"bot_id": bot["bot_id"], "bot_run_id": run["run_id"]}, run_id=run["run_id"])
        mail.service.approve(rec.id, rec.version)
        rec = await mail.service.send(rec.id)
    except Exception as exc:
        return {"tool": "email", "target": ", ".join(to), "outcome": "failed", "summary": f"Email not sent: {type(exc).__name__}"}
    sent = rec.status is SendStatus.SUBMITTED
    names = ", ".join(a.name for a in files)
    summary = (f"Emailed {len(to)} recipient(s)" + (f" with {names}" if names else "")
               if sent else f"Email {rec.status.value}: {rec.error[:200]}")
    return {"tool": "email", "target": ", ".join(to), "outcome": "completed" if sent else "failed",
            "summary": summary,
            "detail": {"email_id": rec.id, "attachments": [{"name": a.name, "size_bytes": len(a.content)} for a in files]}}


async def deliver(bot: dict[str, Any], run: dict[str, Any], outcome: str | None, why: str, answer: str,
                  previous_outcome: str | None, trigger: dict[str, Any] | None = None,
                  attachments: list[Attachment] | None = None, status: str | None = None) -> list[dict[str, Any]]:
    """Activity rows (kind ``delivery``) for this run: none when the B20 rule keeps it on the Bots page."""
    reason = why_notify(run["trigger_kind"], outcome, previous_outcome)
    # quiet schedule: email when this run changed something on Meta, or newly needs a person — not every hour of
    # the same "still paused, a person must decide" (2026-12-11: nine identical evening emails)
    if ((trigger or {}).get("config") or {}).get("quiet") and not (
            run.get("changed") or (outcome == "action_needed" and previous_outcome != "action_needed")):
        reason = None
    if reason is None:
        return []
    rows = [{"tool": "notification_center", "outcome": "completed", "decision": outcome,
             "summary": f"{subject(bot, outcome, why)} ({reason})", "detail": {"reason": reason}}]
    if status == "failed":  # 2026-12-05/06 outage: 27 "could not complete" emails went to recipients (owner: stop)
        return rows + [{"tool": "email", "outcome": "skipped", "summary": "Run failed; not emailed (Bots page only)."}]
    sent = await email(bot, run, outcome, why, answer, trigger, attachments=attachments)
    return rows + ([sent] if sent else [])
