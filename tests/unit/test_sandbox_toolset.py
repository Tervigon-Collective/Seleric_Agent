"""Unit tests for toolsets/sandbox.py — the in-process python sandbox.

Covers the failure paths, not just the happy one: code error / syntax error /
blocked import / no-output return a failed, retryable result (the model's recovery
signal — never ModelRetry, whose exhaustion fails the whole attempt);
timeout and evidence-miss return structured refusals. The NullMcpClient deps
prove the sandbox never fetches (non-negotiable rule 5).

Fake-context pattern mirrors tests/unit/test_analytics_toolset.py.
"""

from __future__ import annotations

import dataclasses
import os
from datetime import UTC, datetime

import pytest

from seleric_swarm.agent.artifacts import EvidenceArtifact
from seleric_swarm.agent.dependencies import ExecutionLimits, NullMcpClient, SelericDeps
from seleric_swarm.conversations.contracts import (
    Artifact,
    ArtifactProvenance,
    ContextBundle,
    Principal,
)
from seleric_swarm.state.artifacts import InMemoryArtifactStore
from seleric_swarm.toolsets import sandbox


class FakeRunContext:
    def __init__(self, deps: SelericDeps) -> None:
        self.deps = deps


def _deps(store: InMemoryArtifactStore, mission_id: str = "mission-sbx") -> SelericDeps:
    return SelericDeps(
        mission_id=mission_id,
        as_of=datetime(2026, 9, 18, tzinfo=UTC),
        principal=Principal(principal_id="p1", workspace_id="ws1", user_id="u1"),
        thread_id="t1",
        run_id="r1",
        trace_id="tr1",
        context=ContextBundle(),
        mcp_client=NullMcpClient(),  # sandbox never fetches — rule 5
        artifact_store=store,
        limits=ExecutionLimits(),
    )


def _put_evidence(
    store: InMemoryArtifactStore, *, metric: str = "net_sales", value: float = 100.0, dimensions: dict[str, str] | None = None
) -> str:
    evidence = EvidenceArtifact(
        metric_id=metric,
        grain="day",
        as_of=datetime(2026, 9, 18, tzinfo=UTC),
        period_start=datetime(2026, 9, 18, tzinfo=UTC),
        period_end=datetime(2026, 9, 18, tzinfo=UTC),
        value=value,
        unit="INR",
        dimensions=dimensions or {},
        source_query={"measure": metric},
    )
    return store.put(
        Artifact(
            workspace_id="ws1",
            artifact_type="evidence",
            payload=evidence.model_dump(mode="json"),
            classification="factual",
            evidence_ids=[f"raw:{metric}"],
            provenance=ArtifactProvenance(query_version="q1"),
            mission_id="mission-sbx",
        )
    ).id


@pytest.mark.asyncio
async def test_happy_path_writes_finding_with_numeric_metrics() -> None:
    store = InMemoryArtifactStore()
    eid = _put_evidence(store, value=100.0)
    e2 = _put_evidence(store, value=50.0)
    ctx = FakeRunContext(_deps(store))
    result = await sandbox.run_python(
        ctx,
        "result = {'total': sum(e['value'] for e in evidence)}",
        [eid, e2],
        purpose="sum values",
    )
    assert result.success is True
    assert result.artifact_ids
    finding = store.get(result.artifact_ids[0]).payload
    assert finding["finding_type"] == "sandbox_computation"
    assert finding["metrics"]["total"] == 150.0
    assert set(finding["evidence_ids"]) == {eid, e2}


@pytest.mark.asyncio
async def test_datetime_strptime_works_inside_sandbox() -> None:
    """Campaign Execution 2026-12-06: datetime.strptime imported ``_strptime`` and the
    sandbox blocked it, so the brief could not cut hourly series and left pages empty."""
    store = InMemoryArtifactStore()
    eid = _put_evidence(store)
    ctx = FakeRunContext(_deps(store))
    code = (
        "from datetime import datetime\n"
        "result = {'day': datetime.strptime('2026-12-06', '%Y-%m-%d').day}\n"
    )
    result = await sandbox.run_python(ctx, code, [eid], purpose="parse a date")
    assert result.success is True, result.summary
    assert store.get(result.artifact_ids[0]).payload["metrics"]["day"] == 6.0


@pytest.mark.asyncio
async def test_code_error_returns_a_retryable_failure() -> None:
    store = InMemoryArtifactStore()
    eid = _put_evidence(store)
    ctx = FakeRunContext(_deps(store))
    res = await sandbox.run_python(ctx, 'result = 1 / 0', [eid])
    assert not res.success and res.retryable
    assert "ZeroDivisionError" in res.summary


@pytest.mark.asyncio
async def test_globals_get_evidence_succeeds() -> None:
    """Live 2026-10-10: ``evidence = globals().get('evidence')`` used to NameError."""
    store = InMemoryArtifactStore()
    eid = _put_evidence(store, value=80.0)
    ctx = FakeRunContext(_deps(store))
    code = (
        "evidence = globals().get('evidence', None)\n"
        "result = {'total': evidence[0]['value']}\n"
    )
    res = await sandbox.run_python(ctx, code, [eid])
    assert res.success is True
    assert store.get(res.artifact_ids[0]).payload["metrics"]["total"] == 80.0


@pytest.mark.asyncio
async def test_globals_locals_vars_see_sandbox_namespace() -> None:
    store = InMemoryArtifactStore()
    eid = _put_evidence(store, value=12.0)
    ctx = FakeRunContext(_deps(store))
    code = (
        "ev = globals()['evidence']\n"
        "assert locals()['WORKDIR']\n"
        "assert vars()['os'] is not None\n"
        "result = ev[0]['value'] * 3\n"
    )
    res = await sandbox.run_python(ctx, code, [eid])
    assert res.success is True
    assert store.get(res.artifact_ids[0]).payload["metrics"]["result"] == 36.0


@pytest.mark.asyncio
async def test_syntax_error_returns_a_retryable_failure() -> None:
    store = InMemoryArtifactStore()
    eid = _put_evidence(store)
    ctx = FakeRunContext(_deps(store))
    res = await sandbox.run_python(ctx, 'result = (', [eid])
    assert not res.success and res.retryable
    assert "syntax" in res.summary.lower()


@pytest.mark.asyncio
async def test_blocked_import_returns_a_retryable_failure() -> None:
    store = InMemoryArtifactStore()
    eid = _put_evidence(store)
    ctx = FakeRunContext(_deps(store))
    res = await sandbox.run_python(ctx, 'import socket', [eid])
    assert not res.success and res.retryable
    assert "socket" in res.summary


@pytest.mark.asyncio
async def test_no_output_returns_a_retryable_failure() -> None:
    store = InMemoryArtifactStore()
    eid = _put_evidence(store)
    ctx = FakeRunContext(_deps(store))
    res = await sandbox.run_python(ctx, 'x = 1 + 1', [eid])
    assert not res.success and res.retryable


@pytest.mark.asyncio
async def test_evidence_miss_refuses() -> None:
    store = InMemoryArtifactStore()
    ctx = FakeRunContext(_deps(store))
    result = await sandbox.run_python(ctx, "result = 1", ["does-not-exist"])
    assert result.success is False
    assert result.error_code == "INSUFFICIENT_EVIDENCE"


@pytest.mark.asyncio
async def test_empty_evidence_ids_refuses() -> None:
    store = InMemoryArtifactStore()
    ctx = FakeRunContext(_deps(store))
    result = await sandbox.run_python(ctx, "result = 1", [])
    assert result.success is False
    assert result.error_code == "INSUFFICIENT_EVIDENCE"


@pytest.mark.asyncio
async def test_timeout_returns_refusal(monkeypatch) -> None:
    store = InMemoryArtifactStore()
    eid = _put_evidence(store)
    ctx = FakeRunContext(_deps(store))
    monkeypatch.setenv("SELERIC_SANDBOX_TIMEOUT_S", "0.3")
    # Sleep past the 0.3s budget; the abandoned daemon thread just sleeps out
    # (no CPU burn) and dies at process exit — the accepted in-process ceiling.
    result = await sandbox.run_python(ctx, "import time\ntime.sleep(3)\nresult = 1", [eid])
    assert result.success is False
    assert result.error_code == "SANDBOX_TIMEOUT"
    assert result.retryable is True


@pytest.mark.asyncio
async def test_disabled_by_env(monkeypatch) -> None:
    store = InMemoryArtifactStore()
    eid = _put_evidence(store)
    ctx = FakeRunContext(_deps(store))
    monkeypatch.setenv("SELERIC_SANDBOX_ENABLED", "0")
    result = await sandbox.run_python(ctx, "result = 1", [eid])
    assert result.success is False
    assert result.error_code == "SANDBOX_DISABLED"


@pytest.mark.asyncio
async def test_result_is_not_truncated_and_nested_numbers_are_recorded(tmp_path, monkeypatch) -> None:
    """Live failure: a two-period ranking came back cut at 400 chars, so the
    second period vanished and the answer said "no data" for it."""
    store = InMemoryArtifactStore()
    eid = _put_evidence(store)
    ctx = FakeRunContext(_deps(store, mission_id="mission-full"))
    monkeypatch.setattr(sandbox, "repo_root", lambda: tmp_path)
    code = (
        "result = {p: [{'name': 'item-%d-with-a-long-descriptive-label' % i, 'revenue': 1000 + i}"
        " for i in range(15)] for p in ('first', 'second')}"
    )
    result = await sandbox.run_python(ctx, code, [eid])
    assert result.success is True
    assert "item-14-with-a-long-descriptive-label" in result.summary
    assert '"second"' in result.summary
    metrics = store.get(result.artifact_ids[0]).payload["metrics"]
    assert metrics["second[14].revenue"] == 1014.0
    assert metrics["first[0].revenue"] == 1000.0


@pytest.mark.asyncio
async def test_oversized_result_spills_to_workdir(tmp_path, monkeypatch) -> None:
    store = InMemoryArtifactStore()
    eid = _put_evidence(store)
    ctx = FakeRunContext(_deps(store, mission_id="mission-spill"))
    monkeypatch.setattr(sandbox, "repo_root", lambda: tmp_path)
    monkeypatch.setenv("SELERIC_SANDBOX_RESULT_CHARS", "50")
    result = await sandbox.run_python(ctx, "result = list(range(500))", [eid])
    assert result.success is True
    spill = tmp_path / ".data" / "sandbox" / "thread-t1" / "result_1.json"  # the conversation's workspace
    assert spill.exists()
    assert "499" in spill.read_text(encoding="utf-8")
    assert "result_1.json" in result.summary
    assert any("result_1.json" in w for w in result.warnings)


@pytest.mark.asyncio
async def test_scalar_result_is_recorded_as_metric() -> None:
    store = InMemoryArtifactStore()
    eid = _put_evidence(store, value=7.0)
    ctx = FakeRunContext(_deps(store))
    result = await sandbox.run_python(ctx, "result = evidence[0]['value'] * 2", [eid])
    assert store.get(result.artifact_ids[0]).payload["metrics"] == {"result": 14.0}


@pytest.mark.asyncio
async def test_writes_files_to_workdir(tmp_path, monkeypatch) -> None:
    store = InMemoryArtifactStore()
    eid = _put_evidence(store)
    ctx = FakeRunContext(_deps(store, mission_id="mission-files"))
    monkeypatch.setattr(sandbox, "repo_root", lambda: tmp_path)
    result = await sandbox.run_python(
        ctx,
        "import os\n"
        "open(os.path.join(WORKDIR, 'out.txt'), 'w').write('hi')\n"
        "result = 'wrote'",
        [eid],
    )
    assert result.success is True
    assert (tmp_path / ".data" / "sandbox" / "thread-t1" / "out.txt").read_text() == "hi"
    assert "out.txt" in result.summary  # filenames are listed in the finding statement
    assert any("1 file" in w for w in result.warnings)


@pytest.mark.asyncio
async def test_workspace_and_its_log_carry_over_to_the_next_turn(tmp_path, monkeypatch) -> None:
    """Owner 2026-12-17: scratch files and what was done with them last the whole conversation, not one turn."""
    monkeypatch.setattr(sandbox, "repo_root", lambda: tmp_path)
    store = InMemoryArtifactStore()
    eid = _put_evidence(store, value=7.0)
    first = await sandbox.run_python(
        FakeRunContext(_deps(store, mission_id="turn-1")),
        "import os\nopen(os.path.join(WORKDIR, 'base.json'), 'w').write(str(evidence[0]['value']))\nresult = 'saved'",
        [eid], purpose="save the base",
    )
    assert first.success is True
    later = _deps(InMemoryArtifactStore(), mission_id="turn-2")  # next message: new mission, nothing fetched yet
    note = sandbox.workspace_note(later)
    assert "base.json" in note and "save the base" in note
    res = await sandbox.run_python(
        FakeRunContext(later), "import os\nresult = float(open(os.path.join(WORKDIR, 'base.json')).read()) * 2",
    )
    assert res.success is True and "14.0" in res.summary
    assert res.artifact_ids == []  # no fetched evidence: no Finding, and the model is told the figures are not current
    assert any("earlier turns" in w for w in res.warnings)


@pytest.mark.asyncio
async def test_nothing_fetched_and_empty_workspace_is_still_refused(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(sandbox, "repo_root", lambda: tmp_path)
    res = await sandbox.run_python(FakeRunContext(_deps(InMemoryArtifactStore())), "result = 1")
    assert res.success is False and res.error_code == "INSUFFICIENT_EVIDENCE"


def test_the_workspace_follows_the_thread() -> None:
    deps = _deps(InMemoryArtifactStore())
    run = dataclasses.replace(deps, principal=Principal(principal_id="p", workspace_id="ws1", user_id="bot:b7"),
                              thread_id="bot-b7-run9")  # a standing bot run's own thread stays isolated
    assert sandbox.workspace_key(run) == "thread-bot-b7-run9"
    assert sandbox.workspace_key(deps) == "thread-t1"


@pytest.mark.asyncio
async def test_a_files_only_script_must_read_the_workspace(tmp_path, monkeypatch) -> None:
    """With nothing fetched, a script that does not read WORKDIR would only be typed-in numbers made quotable."""
    monkeypatch.setattr(sandbox, "repo_root", lambda: tmp_path)
    deps = _deps(InMemoryArtifactStore())
    (tmp_path / ".data" / "sandbox" / "thread-t1").mkdir(parents=True)
    (tmp_path / ".data" / "sandbox" / "thread-t1" / "saved.csv").write_text("a\n1\n")
    res = await sandbox.run_python(FakeRunContext(deps), "result = 42177")
    assert res.success is False and res.error_code == "INSUFFICIENT_EVIDENCE"


@pytest.mark.asyncio
async def test_dimensions_are_keys_of_the_row() -> None:
    store = InMemoryArtifactStore()
    eid = _put_evidence(store, value=100.0, dimensions={"campaign_name": "alpha"})
    ctx = FakeRunContext(_deps(store))
    res = await sandbox.run_python(ctx, "result = {e['campaign_name']: e['dimensions']['campaign_name'] for e in evidence}", [eid])
    assert res.success is True
    assert '"alpha": "alpha"' in res.summary


@pytest.mark.asyncio
async def test_printing_without_a_result_says_what_to_do() -> None:
    store = InMemoryArtifactStore()
    eid = _put_evidence(store)
    ctx = FakeRunContext(_deps(store))
    res = await sandbox.run_python(ctx, "print(sum(e['value'] for e in evidence))", [eid])
    assert not res.success and res.retryable
    assert "assign the value to `result`" in res.summary


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "code",
    [
        "result = os.path.os.popen('id').read()",
        "result = os.path.os.system('id')",
        "result = open('/etc/hostname').read()",
        "open('/tmp/sandbox_escape_probe', 'w').write('x')\nresult = 1",
        (
            "b = [c for c in ().__class__.__base__.__subclasses__() if c.__name__ == '_wrap_close'][0]\n"
            "result = b.__init__.__globals__['sys'].modules['builtins'].__import__('_posixsubprocess')"
        ),
        (
            "b = [c for c in ().__class__.__base__.__subclasses__() if c.__name__ == '_wrap_close'][0]\n"
            "result = b.__init__.__globals__['sys'].modules['builtins'].__import__('socket')"
        ),
    ],
)
async def test_escape_attempts_are_refused(code: str) -> None:
    store = InMemoryArtifactStore()
    eid = _put_evidence(store)
    res = await sandbox.run_python(FakeRunContext(_deps(store)), code, [eid])
    assert not res.success and res.retryable
    assert not os.path.exists("/tmp/sandbox_escape_probe")


@pytest.mark.asyncio
async def test_script_sees_no_environment_secrets(monkeypatch) -> None:
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "super-secret")
    store = InMemoryArtifactStore()
    eid = _put_evidence(store)
    res = await sandbox.run_python(FakeRunContext(_deps(store)), "import os\nresult = sorted(os.path.os.environ)", [eid])
    assert res.success is True
    assert "AZURE_OPENAI_API_KEY" not in res.summary


@pytest.mark.asyncio
async def test_runaway_script_is_killed_not_abandoned(monkeypatch) -> None:
    monkeypatch.setenv("SELERIC_SANDBOX_TIMEOUT_S", "1")
    store = InMemoryArtifactStore()
    eid = _put_evidence(store)
    res = await sandbox.run_python(FakeRunContext(_deps(store)), "while True:\n    pass", [eid])
    assert res.error_code == "SANDBOX_TIMEOUT"


@pytest.mark.asyncio
async def test_numpy_and_pandas_results_are_plain_numbers() -> None:
    store = InMemoryArtifactStore()
    eid = _put_evidence(store)
    code = "import numpy as np\nimport pandas as pd\nresult = {'n': np.int64(5), 'rows': pd.DataFrame({'a': [1, 2]}).to_dict(orient='records')}"
    res = await sandbox.run_python(FakeRunContext(_deps(store)), code, [eid])
    assert res.success is True
    assert store.get(res.artifact_ids[0]).payload["metrics"]["n"] == 5.0


def _put_period_evidence(store: InMemoryArtifactStore, *, campaign: str, value: float, period: str) -> str:
    evidence = EvidenceArtifact(
        metric_id="ad_spend", grain="none", as_of=datetime(2026, 9, 18, tzinfo=UTC),
        period_start=datetime(2026, 9, 17, tzinfo=UTC), period_end=datetime(2026, 9, 18, tzinfo=UTC),
        value=value, unit="INR", dimensions={"campaign_name": campaign}, source_query={"measure": "ad_spend"}, period=period,
    )
    return store.put(Artifact(
        workspace_id="ws1", artifact_type="evidence", payload=evidence.model_dump(mode="json"), classification="factual",
        evidence_ids=["raw:ad_spend"], provenance=ArtifactProvenance(query_version="q1"), mission_id="mission-sbx",
    )).id


@pytest.mark.asyncio
async def test_a_script_can_split_compare_windows_on_period() -> None:
    store = InMemoryArtifactStore()
    ids = [_put_period_evidence(store, campaign="PMax", value=7064.0, period="current"),
           _put_period_evidence(store, campaign="PMax", value=9463.0, period="previous")]
    code = (
        "cur = sum(e['value'] for e in evidence if e['period'] == 'current')\n"
        "prev = sum(e['value'] for e in evidence if e['period'] == 'previous')\n"
        "result = {'curr_spend': cur, 'prev_spend': prev}"
    )
    res = await sandbox.run_python(FakeRunContext(_deps(store)), code, ids)
    assert res.success is True
    metrics = store.get(res.artifact_ids[0]).payload["metrics"]
    assert metrics["curr_spend"] == 7064.0 and metrics["prev_spend"] == 9463.0


@pytest.mark.asyncio
async def test_all_zero_current_figures_over_non_zero_current_rows_is_refused() -> None:
    """Live 2026-10-17 MS3-ac2bc6865d: the filter matched nothing, so every 'current' became 0 and both windows were summed
    as 'previous' — the answer then claimed the campaigns had paused."""
    store = InMemoryArtifactStore()
    ids = [_put_period_evidence(store, campaign=c, value=v, period=p)
           for c, v, p in (("PMax", 7064.0, "current"), ("PMax", 9463.0, "previous"),
                           ("WILD", 5029.0, "current"), ("WILD", 6770.0, "previous"))]
    code = (
        "cur = [e for e in evidence if e['period_start'] == '2026-10-16']\n"  # matches no row: period_start is a datetime string
        "result = [{'campaign': c, 'curr_spend': sum(e['value'] for e in cur if e['campaign_name'] == c),\n"
        "           'prev_spend': sum(e['value'] for e in evidence if e['campaign_name'] == c)} for c in ('PMax', 'WILD')]"
    )
    res = await sandbox.run_python(FakeRunContext(_deps(store)), code, ids)
    assert res.success is False and res.error_code == "SANDBOX_SCRIPT_ERROR" and res.retryable is True
    assert "period" in res.summary


@pytest.mark.asyncio
async def test_a_genuinely_zero_current_period_is_not_refused() -> None:
    store = InMemoryArtifactStore()
    ids = [_put_period_evidence(store, campaign="PMax", value=0.0, period="current"),
           _put_period_evidence(store, campaign="PMax", value=9463.0, period="previous")]
    code = (
        "prev = sum(e['value'] for e in evidence if e['period'] == 'previous')\n"
        "result = [{'campaign': 'PMax', 'curr_spend': 0, 'prev_spend': prev}, {'campaign': 'X', 'curr_spend': 0}]"
    )
    res = await sandbox.run_python(FakeRunContext(_deps(store)), code, ids)
    assert res.success is True


@pytest.mark.asyncio
async def test_a_field_that_is_zero_in_every_row_over_non_zero_measures_is_warned() -> None:
    """Evidence is one row per value: reading a measure as a column of the row gives a silent 0."""
    store = InMemoryArtifactStore()
    ids = [_put_evidence(store, metric=m, value=v, dimensions={"k": k})
           for k in ("a", "b") for m, v in (("count_m", 1.0), ("amount_m", 250.0))]
    code = ("result = [{'k': k, 'n': sum(e['value'] for e in evidence if e['k'] == k and e['metric_id'] == 'count_m'),\n"
            "            'amount': sum(e.get('amount_m', 0) for e in evidence if e['k'] == k)} for k in ('a', 'b')]")
    res = await sandbox.run_python(FakeRunContext(_deps(store)), code, ids)
    assert res.success is True
    assert any("amount" in w and "metric_id" in w for w in res.warnings)


@pytest.mark.asyncio
async def test_a_correct_script_or_a_single_measure_gets_no_zero_warning() -> None:
    store = InMemoryArtifactStore()
    ids = [_put_evidence(store, metric=m, value=v, dimensions={"k": k})
           for k in ("a", "b") for m, v in (("count_m", 1.0), ("amount_m", 250.0))]
    ok = ("result = [{'k': k, 'amount': sum(e['value'] for e in evidence if e['k'] == k and e['metric_id'] == 'amount_m')}"
          " for k in ('a', 'b')]")
    assert not (await sandbox.run_python(FakeRunContext(_deps(store)), ok, ids)).warnings
    only = [_put_evidence(store, metric="count_m", value=1.0, dimensions={"k": k}) for k in ("a", "b")]
    zeros = "result = [{'k': 'a', 'refunds': 0}, {'k': 'b', 'refunds': 0}]"
    assert not (await sandbox.run_python(FakeRunContext(_deps(store)), zeros, only)).warnings


@pytest.mark.asyncio
async def test_scipy_and_statsmodels_are_allowed() -> None:
    """Numbers wizard: project stats stack is importable inside the sandbox when installed."""
    pytest.importorskip("scipy")
    pytest.importorskip("statsmodels")
    store = InMemoryArtifactStore()
    eid = _put_evidence(store, value=10.0)
    code = (
        "import numpy as np\n"
        "from scipy import stats\n"
        "import statsmodels.api as sm\n"
        "x = np.array([1.0, 2.0, 3.0, 4.0])\n"
        "y = np.array([2.0, 4.0, 5.5, 8.1])\n"
        "slope = float(stats.linregress(x, y).slope)\n"
        "model = sm.OLS(y, sm.add_constant(x)).fit()\n"
        "result = {'slope': slope, 'ols_slope': float(model.params[1]), 'n': len(evidence)}\n"
    )
    res = await sandbox.run_python(FakeRunContext(_deps(store)), code, [eid])
    assert res.success is True
    metrics = store.get(res.artifact_ids[0]).payload["metrics"]
    assert metrics["n"] == 1.0 and metrics["slope"] > 0 and metrics["ols_slope"] > 0


@pytest.mark.asyncio
async def test_disallowed_import_still_refused_with_stats_stack() -> None:
    store = InMemoryArtifactStore()
    eid = _put_evidence(store)
    res = await sandbox.run_python(FakeRunContext(_deps(store)), "import urllib.request", [eid])
    assert not res.success and res.retryable and "urllib" in res.summary


@pytest.mark.asyncio
async def test_round_constants_are_not_mistaken_for_typed_in_figures() -> None:
    """Live 2026-12-03..17: 0.4 (a 40% cap), 3000 and 4800 (budgets) were refused ~90 times because some fetched value
    sat within half a paisa of them. A round constant is a choice, not a copied figure; a specific one still is."""
    store = InMemoryArtifactStore()
    ids = [_put_evidence(store, value=v) for v in (0.4, 3000.0, 4800.0, 26942.7)]
    ok = await sandbox.run_python(FakeRunContext(_deps(store)),
                                  "cap, floor, top = 0.4, 3000, 4800\nresult = sum(e['value'] for e in evidence) * cap + floor + top", ids)
    assert ok.success is True
    typed = await sandbox.run_python(FakeRunContext(_deps(store)), "result = 26942.7 * 2", ids)
    assert typed.success is False and "26942.7" in typed.summary


@pytest.mark.asyncio
async def test_timezone_data_can_be_read() -> None:
    pytest.importorskip("pandas")
    if not os.path.isdir("/usr/share/zoneinfo"):
        pytest.skip("no system tz database")
    store = InMemoryArtifactStore()
    eid = _put_evidence(store)
    res = await sandbox.run_python(FakeRunContext(_deps(store)),
                                   "import pandas as pd\nresult = str(pd.Timestamp('2026-12-01 10:00', tz='UTC').tz_convert('Asia/Kolkata'))", [eid])
    assert res.success is True, res.summary
    assert "15:30" in res.summary


@pytest.mark.asyncio
async def test_a_none_value_error_says_where_the_nones_are() -> None:
    store = InMemoryArtifactStore()
    eid = _put_evidence(store)
    rows = [{"metric_id": "net_sales", "value": 5.0, "period": "current"}, {"metric_id": "net_sales", "value": None, "period": "current"}]
    res = await sandbox.run_python(FakeRunContext(_deps(store)), "result = sum(e['value'] for e in evidence)", [eid], rows=rows)
    assert res.success is False and "1 of the 2 rows have value None" in res.summary
