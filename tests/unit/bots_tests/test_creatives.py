"""D-267: uploaded files reach Meta only through a signed, expiring link made at approval."""

import pytest

from seleric_swarm.services.bots import creatives
from seleric_swarm.services.live_monitor import actions

KEY = "attachment_0d8fbb374b94459da107efcc56e77023"


@pytest.fixture(autouse=True)
def _secret(monkeypatch):
    monkeypatch.setenv("CREATIVE_LINK_SECRET", "s" * 40)
    monkeypatch.setenv("CREATIVE_PUBLIC_BASE_URL", "https://agent.example")


def _parts(url):
    exp, sig, key = url.removeprefix("https://agent.example/public/creatives/").split("/")
    return key, int(exp), sig


def test_signed_link_round_trip_and_expiry():
    key, exp, sig = _parts(creatives.signed_url(KEY, now=1_000))
    assert key == KEY and exp == 1_000 + creatives.LINK_TTL_S
    assert creatives.verify(key, exp, sig, now=1_001)
    assert not creatives.verify(key, exp, sig, now=exp + 1)  # expired
    assert not creatives.verify(key, exp + 60, sig, now=1_001)  # stretched expiry
    assert not creatives.verify("creative_000000", exp, sig, now=1_001)  # another file
    assert not creatives.verify(key, exp, "0" * 64, now=1_001)


def test_no_secret_no_links(monkeypatch):
    monkeypatch.setenv("CREATIVE_LINK_SECRET", "short")
    with pytest.raises(creatives.CreativeError):
        creatives.signed_url(KEY)
    assert not creatives.verify(KEY, 9_999_999_999, "x")


@pytest.mark.parametrize("key", ["../etc/passwd", "creative_", "thread_abc123", "creative_abc/def"])
def test_only_creative_keys(key):
    with pytest.raises(creatives.CreativeError):
        creatives.signed_url(key)


def test_describe_lists_only_images_and_videos():
    line = creatives.describe([{"key": "creative_aaaaaa", "filename": "a.mp4", "content_type": "video/mp4"},
                               {"key": "attachment_bbbbbb", "filename": "b.pdf", "content_type": "application/pdf"}])
    assert "creative_aaaaaa" in line and "attachment_bbbbbb" not in line
    assert creatives.describe([{"key": "x", "filename": "b.pdf", "content_type": "application/pdf"}]) == ""


class _Conn:
    def __init__(self, row):
        self.row = row

    def execute(self, *_a, **_k):
        return self

    def mappings(self):
        return self

    def first(self):
        return self.row


def test_upload_must_match_file_kind():
    conn = _Conn({"filename": "a.mp4", "content_type": "video/mp4", "size_bytes": 1})
    assert creatives.check_call(conn, "meta_assets_upload_video", {"creative": "creative_aaaaaa"}, bot_id="b", thread_id=None)
    with pytest.raises(creatives.CreativeError):
        creatives.check_call(conn, "meta_assets_upload_image", {"creative": "creative_aaaaaa"}, bot_id="b", thread_id=None)
    with pytest.raises(creatives.CreativeError):  # not a file of this chat
        creatives.check_call(_Conn(None), "meta_assets_upload_image", {"creative": "creative_aaaaaa"}, bot_id="b", thread_id=None)


class _Mcp:
    def __init__(self, live):
        self.live, self.calls = live, []

    async def call(self, tool, args):
        self.calls.append((tool, args))
        return {"entity": self.live.get(next(v for k, v in args.items() if k.endswith("_id") and k != "account_id"))}


async def test_read_back_needs_every_created_entity_live_and_active():
    calls = [{"tool": "meta_campaigns_create", "arguments": {"account_id": "act_1"}},
             {"tool": "meta_ads_create", "arguments": {"account_id": "act_1"}},
             {"tool": "meta_campaigns_set_status", "arguments": {"status": "ACTIVE", "account_id": "act_1"}}]
    results = [{"entity": {"type": "campaign", "id": "c1"}}, {"entity": {"type": "ad", "id": "a1"}},
               {"entity": {"type": "campaign", "id": "c1"}}]
    ok = _Mcp({"c1": {"id": "c1", "status": "ACTIVE"}, "a1": {"id": "a1", "status": "PAUSED"}})
    assert await actions._read_back(ok, calls, results)
    paused = _Mcp({"c1": {"id": "c1", "status": "PAUSED"}, "a1": {"id": "a1", "status": "PAUSED"}})
    assert not await actions._read_back(paused, calls, results)
    missing = _Mcp({"c1": {"id": "c1", "status": "ACTIVE"}})
    assert not await actions._read_back(missing, calls, results)


async def test_read_back_compares_a_budget_change():
    calls = [{"tool": "meta_campaigns_update_budget", "arguments": {"campaign_id": "c1", "daily_budget": 90000, "account_id": "act_1"}}]
    results = [{"entity": {"type": "campaign", "id": "c1"}}]
    assert await actions._read_back(_Mcp({"c1": {"id": "c1", "daily_budget": "90000"}}), calls, results)
    assert not await actions._read_back(_Mcp({"c1": {"id": "c1", "daily_budget": "100000"}}), calls, results)
