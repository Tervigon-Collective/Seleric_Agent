"""Bot run requeue on transient LLM failures."""

from __future__ import annotations

from seleric_swarm.services.bots import store
from seleric_swarm.services.bots.worker import llm_transient_failure


def test_overloaded_answer_is_transient():
    assert llm_transient_failure(
        status="failed",
        error_code=None,
        error=None,
        answer="The agent could not complete this question. Please retry.",
    )


def test_llm_unavailable_code_is_transient():
    assert llm_transient_failure(
        status="failed",
        error_code="LLM_UNAVAILABLE",
        error=None,
        answer="The language model is temporarily overloaded. Please retry in a moment.",
    )


def test_rate_limited_code_is_transient():
    assert llm_transient_failure(status="failed", error_code="LLM_RATE_LIMITED", error=None, answer="")


def test_completed_run_is_not_requeued():
    assert not llm_transient_failure(status="completed", error_code=None, error=None, answer="ok")


def test_policy_failure_is_not_requeued():
    assert not llm_transient_failure(
        status="failed",
        error_code="CANCELLED",
        error=None,
        answer="This question was cancelled.",
    )


def test_max_requeues_constant():
    assert store.BOT_LLM_MAX_REQUEUES == 2
