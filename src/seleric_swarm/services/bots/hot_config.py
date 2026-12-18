"""Load config/hot_path.yaml for the Agent hot-path refresher."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

_DEFAULT = Path(__file__).resolve().parents[4] / "config" / "hot_path.yaml"


def _find_config() -> Path:
    env = __import__("os").environ.get("HOT_PATH_CONFIG", "").strip()
    if env:
        return Path(env)
    # repo root config/ when running from installed package or src layout
    for cand in (
        _DEFAULT,
        Path.cwd() / "config" / "hot_path.yaml",
        Path(__file__).resolve().parents[3] / "config" / "hot_path.yaml",
    ):
        if cand.is_file():
            return cand
    return _DEFAULT


@lru_cache(maxsize=1)
def load() -> dict[str, Any]:
    path = _find_config()
    if not path.is_file():
        return {
            "refresh_interval_s": 60,
            "stale_after_s": 300,
            "bar_days": 28,
            "retention_days": 45,
            "bot_pack_interval_s": 300,
            "bot_plan": {"campaign_days": 10, "settled_days": [31, 60], "sales_platform": "shopify"},
            "today": {"daily_goal_net_sales": 300_000, "avg_days": 28},
            "meter": {"days": 14, "bad_below": -0.5, "good_at": 0.0, "min_spend": 1000.0},
            "brands": [{"brand_id": "20", "meta_account_id": "act_1685189008684458", "enabled": True}],
        }
    with path.open(encoding="utf-8") as f:
        doc = yaml.safe_load(f) or {}
    return doc if isinstance(doc, dict) else {}


def enabled_brands() -> list[dict[str, Any]]:
    return [b for b in (load().get("brands") or []) if b.get("enabled", True) and b.get("brand_id")]
