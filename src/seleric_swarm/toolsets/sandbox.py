"""SandboxToolset — run agent-authored python over already-fetched evidence.

Generalises ``AnalyticsToolset``'s six fixed calculators: instead of a frozen
function per aggregation, the model writes arbitrary arithmetic over the same
``EvidenceArtifact``s and gets a ``Finding`` back. Same non-negotiable rules:

- Rule 5: computes on evidence already in the ``ArtifactStore`` (loaded by
  ``evidence_ids``) — it never fetches its own data.
- Rule 4: never calls another tool.
- Rule 6: the output ``Finding`` carries the ``evidence_ids`` it computed over.

Intermediate files the script writes under ``WORKDIR`` persist on disk
(``.data/sandbox/<mission_id>/``) and are listed back so a later tool/LLM call
can reference them — the "short memory" the user asked for.

The script runs in a child process (``sandbox_child.py``): empty environment, WORKDIR as its working
directory, resource limits, an audit hook that refuses process creation, network, native libraries and any
file access outside WORKDIR, and a hard kill at the timeout. The event loop is never blocked while it runs.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import secrets
import shutil
import sys
import time
from pathlib import Path
from typing import Any

from pydantic_ai import RunContext

from seleric_swarm.agent.dependencies import SelericDeps
from seleric_swarm.agent.output import ToolResult
from seleric_swarm.paths import repo_root
from seleric_swarm.toolsets.analytics import (
    _load_evidence,
    _note_repaired_ids,
    _provenance,
    _unwrap_findings_to_evidence_ids,
    _write_finding,
)

_DEFAULT_TIMEOUT_S = 30.0  # light statsmodels/scipy fits need more than a quick arithmetic script
# Inline size of the serialized result/stdout returned to the model. Larger
# output is written in full to WORKDIR and referenced, never silently cut.
_DEFAULT_RESULT_CHARS = 20_000
_DEFAULT_MAX_METRICS = 500

# stdlib modules the sandbox may import; project stats stack added only if installed.
# ``_strptime`` is datetime's private helper — ``datetime.strptime`` / ``strftime`` import it
# lazily, so without it on the allow-list every date parse fails mid-script (Campaign Execution
# brief 2026-12-06: pages filled with "No data available" after the sandbox blocked it).
_ALLOWED_IMPORTS: set[str] = {
    "math", "statistics", "json", "datetime", "_strptime", "itertools",
    "functools", "collections", "decimal", "fractions", "re", "time",
}
for _opt in ("numpy", "pandas", "scipy", "statsmodels"):
    with contextlib.suppress(Exception):  # optional dependency absent — skip
        __import__(_opt)
        _ALLOWED_IMPORTS.add(_opt)

def _timeout_s() -> float:
    try:
        return float(os.environ.get("SELERIC_SANDBOX_TIMEOUT_S", _DEFAULT_TIMEOUT_S))
    except (TypeError, ValueError):
        return _DEFAULT_TIMEOUT_S


def _env_int(name: str, default: int) -> int:
    try:
        return max(1, int(os.environ.get(name, default)))
    except (TypeError, ValueError):
        return default


def _result_chars() -> int:
    return _env_int("SELERIC_SANDBOX_RESULT_CHARS", _DEFAULT_RESULT_CHARS)


def _max_metrics() -> int:
    return _env_int("SELERIC_SANDBOX_MAX_METRICS", _DEFAULT_MAX_METRICS)


def _enabled() -> bool:
    return os.environ.get("SELERIC_SANDBOX_ENABLED", "1").strip().lower() not in {"0", "false", "no"}


WORKDIR_KEEP_S = 30 * 24 * 3600  # a workspace unused for 30 days is removed; every use resets the clock
WORKLOG = "_worklog.jsonl"  # one line per successful script: the workspace's memory of what was done
WORKLOG_KEEP = 200


def workspace_key(deps: Any) -> str:
    """One workspace per conversation thread (a bot's chat keeps one thread; each standing run has its own, so an earlier
    run's results never feed the next as if checked); a mission without a thread gets its own."""
    return f"thread-{deps.thread_id}" if getattr(deps, "thread_id", "") else str(getattr(deps, "mission_id", "") or "")


def _workspace_path(deps: Any) -> Path:
    safe = "".join(c for c in workspace_key(deps) if c.isalnum() or c in "-_") or "mission"
    return repo_root() / ".data" / "sandbox" / safe


def _prune_workdirs(root: Path, keep: Path) -> None:
    """Remove scratch directories untouched for ``WORKDIR_KEEP_S`` (best effort; never the one in use)."""
    cutoff = time.time() - WORKDIR_KEEP_S
    for child in root.iterdir():
        with contextlib.suppress(OSError):
            if child != keep and child.is_dir() and child.stat().st_mtime < cutoff:
                shutil.rmtree(child)


def _workdir(deps: Any) -> Path:
    path = _workspace_path(deps)
    path.mkdir(parents=True, exist_ok=True)
    os.utime(path)  # rewriting a file does not change the directory's mtime: mark the workspace as used
    _prune_workdirs(path.parent, path)
    return path


def _log_work(workdir: Path, deps: Any, *, purpose: str, code: str, result_text: str, files: list[str]) -> None:
    """Append the script to the workspace's log, keeping the newest ``WORKLOG_KEEP`` entries (best effort)."""
    log = workdir / WORKLOG
    entry = json.dumps({"at": time.strftime("%Y-%m-%d %H:%M"), "mission": deps.mission_id, "purpose": purpose,
                        "files": files, "result": result_text[:600], "code": code[:4000]}, ensure_ascii=False, default=str)
    with contextlib.suppress(OSError):
        lines = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
        log.write_text("\n".join([*lines, entry][-WORKLOG_KEEP:]) + "\n", encoding="utf-8")


def workspace_note(deps: Any, *, entries: int = 8, max_files: int = 30) -> str:
    """The prompt block that tells the model what its workspace already holds: files and its latest scripts."""
    if not workspace_key(deps):
        return ""
    path = _workspace_path(deps)
    with contextlib.suppress(OSError):
        files = sorted((p for p in path.iterdir() if p.is_file() and p.name != WORKLOG),
                       key=lambda p: p.stat().st_mtime, reverse=True)
        log = path / WORKLOG
        work = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()[-entries:]] if log.exists() else []
        if not files and not work:
            return ""
        lines = [("Your python workspace (WORKDIR in run_python, kept across this conversation). Build on it rather than "
                  "redoing work; a file is as of the turn that wrote it.")]
        if files:
            lines.append("Files: " + ", ".join(
                f"{p.name} ({p.stat().st_size} B, {time.strftime('%Y-%m-%d %H:%M', time.localtime(p.stat().st_mtime))})"
                for p in files[:max_files]) + (f" and {len(files) - max_files} more" if len(files) > max_files else ""))
        if work:
            lines.append(f"Latest scripts (full code in WORKDIR/{WORKLOG}):")
            lines += [f"- {w.get('at')}: {w.get('purpose') or 'script'}"
                      + (f" -> files {', '.join(w['files'])}" if w.get("files") else "")
                      + f" | {str(w.get('result') or '')[:200]}" for w in work]
        return "\n".join(lines)
    return ""


def _fix_the_script(message: str) -> ToolResult:
    """A script that failed: a failed, retryable result rather than ModelRetry. Tool retries are capped, and an
    exhausted ModelRetry is an UnexpectedModelBehavior that fails the whole attempt and restarts the mission from
    scratch (live 2026-10-09 MS3-70c7ba2445: a second KeyError in a script cost the run its first 25 s)."""
    return ToolResult(success=False, summary=message, error_code="SANDBOX_SCRIPT_ERROR", retryable=True)


def _significant_digits(x: float) -> int:
    """4800 -> 2, 0.02 -> 1, 4797 -> 4, 26942.7 -> 6: a round number is a constant someone chose, not a copied figure."""
    return len(f"{abs(x):.12g}".split("e")[0].replace(".", "").strip("0"))


def _typed_in_values(code: str, ctx: RunContext[SelericDeps], rows: list[dict[str, Any]] | None = None) -> list[float]:
    """Numeric literals in *code* that equal a value this mission fetched (to the cent).

    A literal is any constant in the parsed script. Round constants (counts, scales, thresholds, budgets: 0.4, 0.02,
    3000, 4800) are left alone by requiring three significant digits, plus a fractional part or a magnitude beyond
    everyday constants, and a match against a fetched value — so a script that re-types the evidence instead of reading
    it is caught. Live 2026-12-03..17: ~100 refusals, 9 in 10 of them round thresholds (0.4 alone 54 times)."""
    import ast

    try:
        tree = ast.parse(code)
    except SyntaxError:
        return []
    literals = {
        float(n.value) for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool)
        and (abs(float(n.value)) >= 1000 or float(n.value) != int(n.value)) and _significant_digits(float(n.value)) >= 3
    }
    if not literals:
        return []
    fetched = [float(r["value"]) for r in rows or [] if isinstance(r.get("value"), (int, float))]  # rows past the evidence cap too
    for a in ctx.deps.artifact_store.list_for_mission(ctx.deps.mission_id):
        if a.artifact_type == "evidence" and isinstance(a.payload, dict):
            v = a.payload.get("value")
            if isinstance(v, (int, float)):
                fetched.append(float(v))
    return sorted(x for x in literals if any(abs(x - f) <= 0.005 * max(1.0, abs(f) / 1000) for f in fetched))


_CHILD = Path(__file__).with_name("sandbox_child.py")
# Variables a numeric library needs to stay small inside the child (its environment is otherwise empty).
_CHILD_ENV = {
    "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1",
    "MKL_NUM_THREADS": "1", "NUMEXPR_NUM_THREADS": "1", "PYTHONDONTWRITEBYTECODE": "1",
}


async def _run_in_child(code: str, evidence: list[dict[str, Any]], workdir: Path) -> dict[str, Any]:
    """Run the script in the sandbox child; returns its outcome dict (``result`` / ``error`` / ``stdout`` / ``defined``),
    or ``{"timeout": True}`` / ``{"crashed": reason}``. The child is killed at the timeout."""
    timeout = _timeout_s()
    nonce = secrets.token_hex(16)
    request = json.dumps({
        "code": code, "evidence": evidence, "workdir": str(workdir), "allowed_imports": sorted(_ALLOWED_IMPORTS),
        "nonce": nonce, "cpu_seconds": int(timeout) + 3,
    }, default=str)
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-I", str(_CHILD), cwd=str(workdir), env=_CHILD_ENV,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(request.encode()), timeout)
    except TimeoutError:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        await proc.wait()
        return {"timeout": True}
    except BaseException:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        raise
    text = out.decode("utf-8", "replace")
    marker = text.rfind(nonce)
    if marker < 0:
        code_ = proc.returncode
        tail = err.decode("utf-8", "replace").strip().splitlines()[-1:] or [""]
        reason = f"signal {-code_}" if code_ is not None and code_ < 0 else f"exit {code_}"
        return {"crashed": f"{reason} {tail[0][:200]}".strip()}
    try:
        decoded: dict[str, Any] = json.loads(text[marker + len(nonce):])
    except ValueError:
        return {"crashed": "unreadable result"}
    return decoded


async def run_python(
    ctx: RunContext[SelericDeps],
    code: str = "",
    evidence_ids: list[str] | None = None,
    purpose: str = "",
    rows: list[dict[str, Any]] | None = None,
    script: str | None = None,
    query_id: str | None = None,
) -> ToolResult:
    """Run a short python script to aggregate/transform already-fetched evidence.

    Pass the script as ``code`` (preferred). Some models send ``script`` instead —
    that is accepted as an alias. ``query_id`` is treated as a single evidence id when
    ``evidence_ids`` is omitted.

    Use this for computation the fixed analytics tools don't cover (custom
    ratios, rankings, multi-step arithmetic). It never fetches data — pass the
    ``evidence_ids`` returned by ``metrics_query``/``metrics_drilldown`` and read them
    inside the script (omitted: every evidence row this mission fetched). A finding
    id (e.g. a prefetched table's) is read as the evidence rows it cites. Read every
    figure from ``evidence``; a script that types a fetched value in as a literal is
    refused, because its result would no longer follow the data. Sum or roll up rows here, never in the answer's prose:
    a total computed here is recorded and can be cited.

    In scope, the script sees:
      - ``evidence``: list of dicts, one per evidence id (metric_id, value,
        unit, dimensions, period 'current'/'previous', period_start/period_end, grain). Prefer this name
        directly; ``globals()``/``locals()``/``vars()`` also see the sandbox
        namespace (including ``evidence``), not the host process.
      - ``WORKDIR``: str path to a per-mission dir; write intermediate files
        there (they persist for later steps). Use ``open(os.path.join(...))``.
      - stdlib math/statistics/json/collections (+ numpy/pandas/scipy/statsmodels when installed).
    Set a ``result`` variable to the value(s) you computed — it is returned in
    full (very large output is saved to WORKDIR and referenced), and every
    numeric leaf, nested or not, is recorded on the Finding keyed by its path
    (e.g. ``aug.top[0].revenue``). Blocked: network, arbitrary
    imports, eval/exec/open outside WORKDIR.

    Returns a Finding artifact id. On a code error you get the traceback back
    to fix and retry.
    """
    if not code and script:
        code = script
    if not code:
        return ToolResult(
            success=False,
            summary="run_python needs code (or script) with the python to execute",
            error_code="SANDBOX_MISSING_CODE",
            retryable=True,
        )
    if query_id and not evidence_ids:
        evidence_ids = [query_id]

    if not _enabled():
        return ToolResult(
            success=False,
            summary="python sandbox is disabled (SELERIC_SANDBOX_ENABLED=0)",
            error_code="SANDBOX_DISABLED",
        )

    verdict = ctx.deps.budget.consume("python_calls")
    if not verdict.ok:
        return ToolResult(
            success=False,
            summary=f"python sandbox budget exhausted for this mission ({verdict.reason})",
            error_code="EXECUTION_LIMIT_EXCEEDED",
            retryable=False,
        )

    # A script computes over measurements, so a finding or chart passed in is read as
    # the evidence it cites — the result then cites those rows, not the summary. Live
    # 2026-10-07/08: run_python refused the prefetch finding holding the very table a
    # channel reconciliation had to sum; the model summed in prose instead and the
    # unrecorded totals failed grounding until the mission did (4 of 6 failures).
    if not evidence_ids:
        # Omitted ids meant a validation retry, after which the model typed the fetched numbers into the script
        # (live 2026-10-09 MS3-9781c608fc): the script sees the mission's evidence instead.
        evidence_ids = [
            a.id for a in ctx.deps.artifact_store.list_for_mission(ctx.deps.mission_id) if a.artifact_type == "evidence"
        ]
    workdir = _workdir(ctx.deps)
    # Nothing fetched this turn, but the workspace holds earlier files: a script may work on those alone (a follow-up).
    files_only = (not evidence_ids and rows is None and "WORKDIR" in code  # it must read them, not type numbers in
                  and any(p.name != WORKLOG for p in workdir.iterdir()))
    evidence: list[Any] = []
    if not files_only:
        evidence_ids, unwrapped = _unwrap_findings_to_evidence_ids(ctx, list(evidence_ids))
        if unwrapped:
            _note_repaired_ids(
                ctx,
                "derived artifacts read as the evidence they cite: "
                + "; ".join(f"{aid} -> {len(eids)} evidence rows" for aid, eids in sorted(unwrapped.items())),
            )
        evidence, evidence_ids, refusal = _load_evidence(ctx, evidence_ids)
        if refusal is not None:
            return refusal

    try:
        compile(code, "<sandbox>", "exec")  # syntax check only; the child compiles and runs it
    except SyntaxError as exc:
        return _fix_the_script(f"sandbox code has a syntax error: {exc}. Fix it and retry.")
    if typed := _typed_in_values(code, ctx, rows):
        return _fix_the_script(
            "the script types fetched values in as literals ("
            + ", ".join(f"{v:g}" for v in typed[:5])
            + "); read them from `evidence` (each row has metric_id, value, dimensions, period ('current'/'previous'), period_start/period_end) "
            "so the result follows the data"
        )

    before = {p.name: p.stat().st_mtime_ns for p in workdir.iterdir()}
    # `rows` are the complete rows of this turn's results (the stored evidence is capped); the ids only say what the finding cites.
    evidence_dicts = rows if rows is not None else [e.model_dump(mode="json") for e in evidence]
    cut: dict[str, str] = {}  # query id -> how much of it was kept, for the queries whose stored evidence is partial
    for row, evidence_id in zip(evidence_dicts if rows is None else [], evidence_ids, strict=False):  # which query a row came from, for filtering
        artifact = ctx.deps.artifact_store.get(evidence_id)
        if note := (getattr(getattr(artifact, "provenance", None), "source_metadata", None) or {}).get("evidence_truncated"):
            cut[str(getattr(artifact.provenance, "query_version", "") or "?")] = str(note)
        if (query_id := getattr(getattr(artifact, "provenance", None), "query_version", None)):
            row["query_id"] = query_id
        for key, value in (row.get("dimensions") or {}).items():  # row["campaign_name"] works as well as row["dimensions"][...]
            row.setdefault(key, value)

    outcome = await _run_in_child(code, evidence_dicts, workdir)
    if outcome.get("timeout"):
        return ToolResult(
            success=False,
            summary=f"sandbox script exceeded {_timeout_s():.0f}s and was stopped",
            error_code="SANDBOX_TIMEOUT",
            retryable=True,
        )
    if outcome.get("crashed"):
        return _fix_the_script(f"the sandbox process ended without a result ({outcome['crashed']}); use less memory or time and retry.")

    if "error" in outcome:
        sample = ", ".join(sorted(evidence_dicts[0])) if evidence_dicts else ""
        missing = sum(1 for e in evidence_dicts if e.get("value") is None)
        # live 2026-12-03..17: 7 scripts died on None + number; say where the Nones are instead of leaving it to a retry
        none_hint = (f"{missing} of the {len(evidence_dicts)} rows have value None (no figure in the source: missing, not "
                     "zero). Skip them with `e['value'] is not None`, or count them, and say so if they matter.\n"
                     if missing and "NoneType" in str(outcome.get("error")) else "")
        example = json.dumps(evidence_dicts[0], default=str)[:600] if evidence_dicts else ""
        return _fix_the_script(
            f"sandbox code raised {outcome['error']}. "
            f"Fix the script and retry.\n{outcome.get('tb', '')[-800:]}\n{none_hint}"
            f"The only data available is `evidence`: a list of {len(evidence_dicts)} row dicts"
            + (f" with keys {sample}" if sample else "")
            + " (there is no variable per query id; filter on row['query_id']). Set `result`; no `return`. "
            + (f"First row, for the exact key names (a previous-period figure is its own row, not a column): {example}\n" if example else "")
            + f"Defined names: {', '.join(outcome.get('defined') or [])}."
        )

    result = outcome.get("result")
    if (refusal := _empty_current_period(result, evidence_dicts)) is not None:
        return _fix_the_script(refusal)
    new_files = sorted(p.name for p in workdir.iterdir()  # written or rewritten by this script
                       if p.name != WORKLOG and before.get(p.name) != p.stat().st_mtime_ns)

    if result is None and not new_files:
        printed_only = " Printed text is not recorded: assign the value to `result`." if str(outcome.get("stdout") or "").strip() else ""
        return _fix_the_script(
            "sandbox script produced no output — set a `result` variable or write "
            f"a file under WORKDIR, then retry.{printed_only}"
        )

    metrics = _flatten_numbers(result, limit=_max_metrics())

    printed = str(outcome.get("stdout") or "").strip()
    statement_bits = [purpose.strip() or "sandbox computation"]
    spilled: list[str] = []
    if result is not None:
        text, spill = _inline_or_spill(_serialize(result), workdir, "result", "json")
        statement_bits.append(f"result={text}")
        spilled += [spill] if spill else []
    if new_files:
        statement_bits.append(f"files={', '.join(new_files)}")
    if printed:
        text, spill = _inline_or_spill(printed, workdir, "stdout", "txt")
        statement_bits.append(f"stdout={text}")
        spilled += [spill] if spill else []
    statement = " | ".join(statement_bits)
    _log_work(workdir, ctx.deps, purpose=purpose.strip(), code=code, result_text=statement, files=new_files)

    # a Finding must cite evidence (rule 6); a script over earlier files alone returns its result without one
    finding_id = None if files_only else _write_finding(
        ctx,
        finding_type="sandbox_computation",
        statement=statement,
        evidence_ids=list(evidence_ids),
        metrics=metrics,
    )

    warnings = [f"wrote {len(new_files)} file(s) to WORKDIR: {', '.join(new_files)}"] if new_files else []
    if files_only:
        warnings.append("computed from workspace files saved in earlier turns, not from data fetched this turn: say so, "
                        "or fetch the data again before quoting these figures as current")
    if zero_warning := _zero_field_warning(result, evidence_dicts):
        warnings.append(zero_warning)
    warnings += [
        f"the evidence of query {qid} is partial ({note}): totals, averages and ranges in this result cover only those "
        "rows, not the whole window. Do not state them as the period's figures; re-query a coarser grain or a shorter window."
        for qid, note in sorted(cut.items())
    ]
    warnings += [
        f"output exceeded {_result_chars()} chars; full text in {name} under WORKDIR"
        for name in spilled
    ]
    return ToolResult(
        success=True,
        artifact_ids=[finding_id] if finding_id else [],
        summary=statement,
        provenance=_provenance(list(evidence_ids)),
        warnings=warnings,
    )


_CURRENT_KEY = re.compile(r"(^|_)(curr|cur|current)(_|$)", re.IGNORECASE)


def _current_values(value: Any, out: list[float]) -> list[float]:
    """Numbers stored under a key that names the current period (``curr_spend``, ``current``, ``spend_current``)."""
    if isinstance(value, dict):
        for key, child in value.items():
            if isinstance(child, (int, float)) and not isinstance(child, bool) and _CURRENT_KEY.search(str(key)):
                out.append(float(child))
            else:
                _current_values(child, out)
    elif isinstance(value, (list, tuple)):
        for child in value:
            _current_values(child, out)
    return out


def _empty_current_period(result: Any, evidence: list[dict[str, Any]]) -> str | None:
    """A script whose "current period" figures are all zero although the fetched current-period rows are not: its filter
    matched no row, so every current figure is a fabricated 0 and the comparison (a "campaign went to ₹0") is false.
    Live 2026-10-17 MS3-ac2bc6865d: a filter on ``period_start`` matched nothing and both windows were summed as
    "previous"."""
    current = _current_values(result, [])
    if len(current) < 2 or any(abs(v) > 1e-9 for v in current):
        return None
    if not any(e.get("period") == "current" and isinstance(e.get("value"), (int, float)) and abs(e["value"]) > 1e-9
               for e in evidence):
        return None
    return ("every current-period figure in the result is 0, but the fetched current-period rows are not: the script's "
            "filter matched no row. Each evidence row has `period` ('current' or 'previous'): filter on "
            "e['period'] == 'current' / 'previous' (compare_period rows are separate rows, not columns), then retry.")


def _zero_field_warning(result: Any, evidence: list[dict[str, Any]]) -> str | None:
    """A result field that is 0 in every row while the fetched rows hold non-zero values for several measures: the script
    probably read a measure as a column. Evidence has one row per value (told apart by ``metric_id``), so a lookup of a
    measure that is not a key of the row quietly gives 0. A warning, not a refusal: the zeros may be real."""
    rows = [result] if isinstance(result, dict) else result if isinstance(result, list) else []
    columns: dict[str, list[float]] = {}
    for row in rows:
        for key, v in (row.items() if isinstance(row, dict) else ()):
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                columns.setdefault(str(key), []).append(float(v))
    zero = [k for k, vals in columns.items() if len(vals) >= 2 and all(abs(x) < 1e-9 for x in vals)]
    live = sorted({str(e["metric_id"]) for e in evidence
                   if e.get("metric_id") and isinstance(e.get("value"), (int, float)) and abs(e["value"]) > 1e-9})
    if not zero or len(live) < 2:
        return None
    return (f"result field(s) {', '.join(zero)} are 0 in every row, but the fetched rows have non-zero values for "
            f"{', '.join(live)}. Evidence has one row per value, told apart by e['metric_id']: a measure is not a key of the "
            "row, so read each from its own rows (e['metric_id'] == '<id>') and join them on the shared dimensions. "
            "If zero is the real answer, say so; otherwise fix the script and retry.")


def _serialize(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return str(value)


def _inline_or_spill(text: str, workdir: Path, stem: str, ext: str) -> tuple[str, str | None]:
    """Return ``text`` inline when it fits; otherwise write it in full under
    WORKDIR and return a head plus the file name, so nothing is lost."""
    cap = _result_chars()
    if len(text) <= cap:
        return text, None
    n = sum(1 for _ in workdir.glob(f"{stem}_*.{ext}")) + 1
    name = f"{stem}_{n}.{ext}"
    (workdir / name).write_text(text, encoding="utf-8")
    return f"{text[:cap]}… [truncated; full output in WORKDIR/{name}]", name


def _flatten_numbers(value: Any, *, limit: int, prefix: str = "") -> dict[str, float]:
    """Every numeric leaf of ``value`` keyed by its path (``a.b[0].c``)."""
    out: dict[str, float] = {}

    def walk(v: Any, path: str) -> None:
        if len(out) >= limit or isinstance(v, bool):
            return
        if isinstance(v, (int, float)):
            out[path or "result"] = float(v)
        elif isinstance(v, dict):
            for k, child in v.items():
                walk(child, f"{path}.{k}" if path else str(k))
        elif isinstance(v, (list, tuple)):
            for i, child in enumerate(v):
                walk(child, f"{path}[{i}]")

    walk(value, prefix)
    return out
