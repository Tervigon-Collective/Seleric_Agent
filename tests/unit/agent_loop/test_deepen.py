"""A deep turn: high effort and a full-length answer cap, and one more pass on what the draft leaves open."""
from __future__ import annotations

import pytest
from pydantic_ai.messages import TextPart, UserPromptPart

from seleric_swarm.agent import model as m
from seleric_swarm.agent.loop import DEEPEN_NOTICE, KEEP, TurnPolicy
from seleric_swarm.services.bots import worker

from .test_auto_chart import CALL, DEFS, SERIES, Gateway, _deps, _model  # the same harness

DRAFT = [TextPart("Net sales were ₹42,177 on 12 Oct, up from ₹34,377 the day before; 8 Oct was ₹31,001.")]
DEEPER = [TextPart("Net sales were ₹42,177 on 12 Oct, up from ₹34,377 the day before, the highest of the week; 8 Oct was ₹31,001.")]


async def _run(model, policy):
    from seleric_swarm.agent.loop import run_turn
    from seleric_swarm.state.artifacts import InMemoryArtifactStore

    store = InMemoryArtifactStore()
    return await run_turn(deps=_deps(store), model=model, gateway=Gateway(SERIES), tool_defs=DEFS, system_prompt="sys",
                          question="net sales last 5 days?", history=[], policy=policy)


def _asked_to_deepen(messages) -> bool:
    return any(isinstance(p, UserPromptPart) and p.content == DEEPEN_NOTICE for msg in messages for p in msg.parts)


@pytest.mark.asyncio
async def test_a_deep_turn_rewrites_what_the_draft_left_open():
    result = await _run(_model(CALL, DRAFT, DEEPER), TurnPolicy(deep=True))
    assert result.answer.startswith(DEEPER[0].content) and result.stats.get("deepened")


@pytest.mark.asyncio
async def test_keep_leaves_the_draft():
    result = await _run(_model(CALL, DRAFT, [TextPart(KEEP)]), TurnPolicy(deep=True))
    assert result.answer.startswith(DRAFT[0].content) and not result.stats.get("deepened")


@pytest.mark.asyncio
async def test_a_quick_turn_gets_no_extra_pass():
    seen: list = []

    def fn(messages, info):
        from pydantic_ai.messages import ModelResponse

        seen.append(_asked_to_deepen(messages))
        return ModelResponse(parts=CALL if len(seen) == 1 else DRAFT)

    from pydantic_ai.models.function import FunctionModel

    result = await _run(FunctionModel(fn), None)
    assert result.answer.startswith(DRAFT[0].content) and not any(seen)


def test_deep_turn_raises_the_answer_cap_and_effort():
    from pydantic_ai.models.test import TestModel

    token = m._EFFORT.set({})  # this test's own scope; reset below so the deep flag does not leak into later tests
    wrapped = m.EffortModel(TestModel())
    base = {"max_tokens": m.LOOP_MAX_TOKENS + 4000, "openai_reasoning_effort": "low"}
    assert wrapped._with_effort(base) == base  # a quick turn is left as configured
    m.set_loop_effort("high")
    m.mark_deep_turn()
    out = wrapped._with_effort(base)
    assert out["openai_reasoning_effort"] == "high"
    assert out["max_tokens"] == m.LOOP_DEEP_MAX_TOKENS + m.THINKING_BUDGET["high"]
    m._EFFORT.reset(token)


def test_a_bots_standing_run_starts_deep_and_its_chat_does_not():
    bot = {"limits": {"max_tool_calls": 40}}
    assert worker.policy(bot, deep=True).deep and not worker.policy(bot).deep
