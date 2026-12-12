"""Per-brand SQLite store for the Agent hot path (Today dashboard).

One file per brand_id under HOT_SQLITE_DIR (default ``.data/hot``). The refresher
writes; ``GET /v1/bots/hot`` reads only that brand's file — never opens another.
"""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA_VERSION = 3
DEFAULT_DIR = ".data/hot"
STALE_AFTER_S = 300  # 5 min: mark snapshot stale for UI banner
BOT_PACK_STALE_S = 900  # 15 min: CE bot plan pack freshness
RETENTION_DAYS = 45

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta_snapshot (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  refreshed_at TEXT NOT NULL,
  sources_ok INTEGER NOT NULL DEFAULT 1,
  errors_json TEXT NOT NULL DEFAULT '{}',
  stale INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS sales_day (
  day TEXT PRIMARY KEY,
  net_sales REAL NOT NULL DEFAULT 0,
  gross REAL NOT NULL DEFAULT 0,
  orders INTEGER NOT NULL DEFAULT 0,
  new_customers INTEGER NOT NULL DEFAULT 0,
  as_of TEXT,
  data_source TEXT,
  avg_confidence REAL,
  source TEXT NOT NULL DEFAULT 'live_attribution',
  provisional INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS attr_by_channel (
  day TEXT NOT NULL,
  lt_channel TEXT NOT NULL,
  net_sales REAL NOT NULL DEFAULT 0,
  orders INTEGER NOT NULL DEFAULT 0,
  as_of TEXT,
  PRIMARY KEY (day, lt_channel)
);

CREATE TABLE IF NOT EXISTS attr_by_campaign (
  day TEXT NOT NULL,
  lt_campaign_id TEXT NOT NULL,
  lt_campaign_name TEXT,
  net_sales REAL NOT NULL DEFAULT 0,
  orders INTEGER NOT NULL DEFAULT 0,
  as_of TEXT,
  PRIMARY KEY (day, lt_campaign_id)
);

CREATE TABLE IF NOT EXISTS meta_spend_day (
  day TEXT PRIMARY KEY,
  spend REAL NOT NULL DEFAULT 0,
  impressions REAL NOT NULL DEFAULT 0,
  clicks REAL NOT NULL DEFAULT 0,
  as_of TEXT,
  source TEXT NOT NULL DEFAULT 'meta_live',
  provisional INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS meta_campaign_live (
  campaign_id TEXT PRIMARY KEY,
  name TEXT,
  status TEXT,
  spend REAL NOT NULL DEFAULT 0,
  as_of TEXT
);

CREATE TABLE IF NOT EXISTS campaign_grade (
  level TEXT NOT NULL,
  entity_id TEXT NOT NULL,
  name TEXT,
  campaign TEXT,
  spend REAL NOT NULL DEFAULT 0,
  sales_br REAL NOT NULL DEFAULT 0,
  profit REAL NOT NULL DEFAULT 0,
  per_rupee REAL NOT NULL DEFAULT 0,
  band TEXT,
  reason TEXT,
  window_days INTEGER,
  PRIMARY KEY (level, entity_id)
);

CREATE TABLE IF NOT EXISTS rates (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  margin REAL,
  return_rate REAL,
  source TEXT,
  as_of TEXT
);

CREATE TABLE IF NOT EXISTS forecast (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  day TEXT,
  p50 REAL,
  p10 REAL,
  p90 REAL,
  return_rate REAL,
  estimated_returns REAL,
  sales_before_returns REAL,
  margin REAL,
  engine TEXT,
  model_id TEXT,
  source TEXT,
  computed_at TEXT,
  payload_json TEXT
);

CREATE TABLE IF NOT EXISTS context (
  key TEXT PRIMARY KEY,
  value_json TEXT NOT NULL,
  as_of TEXT
);

-- Working pack for Campaign Execution (and other bots). Main agent does not read this.
CREATE TABLE IF NOT EXISTS bot_pack (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  plan_day TEXT NOT NULL,
  refreshed_at TEXT NOT NULL,
  fetch_json TEXT NOT NULL,
  source TEXT NOT NULL DEFAULT 'metrics_query'
);

CREATE TABLE IF NOT EXISTS bot_daily (
  day TEXT PRIMARY KEY,
  payload_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS bot_hourly (
  day TEXT NOT NULL,
  hour INTEGER NOT NULL,
  total_sales REAL NOT NULL DEFAULT 0,
  payment_orders REAL NOT NULL DEFAULT 0,
  PRIMARY KEY (day, hour)
);

CREATE TABLE IF NOT EXISTS bot_sessions_h (
  day TEXT NOT NULL,
  hour INTEGER NOT NULL,
  sessions REAL NOT NULL DEFAULT 0,
  PRIMARY KEY (day, hour)
);

CREATE TABLE IF NOT EXISTS bot_spend_h (
  day TEXT NOT NULL,
  hour INTEGER NOT NULL,
  ad_spend REAL NOT NULL DEFAULT 0,
  PRIMARY KEY (day, hour)
);

CREATE TABLE IF NOT EXISTS bot_campaigns (
  day TEXT NOT NULL,
  name TEXT NOT NULL,
  channel TEXT,
  profit REAL NOT NULL DEFAULT 0,
  spend REAL NOT NULL DEFAULT 0,
  orders REAL NOT NULL DEFAULT 0,
  sales_br REAL NOT NULL DEFAULT 0,
  PRIMARY KEY (day, name, channel)
);

CREATE TABLE IF NOT EXISTS bot_settled (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  payload_json TEXT NOT NULL,
  as_of TEXT
);
"""

_SCHEMA_V2 = """
CREATE TABLE IF NOT EXISTS bot_pack (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  plan_day TEXT NOT NULL,
  refreshed_at TEXT NOT NULL,
  fetch_json TEXT NOT NULL,
  source TEXT NOT NULL DEFAULT 'metrics_query'
);
CREATE TABLE IF NOT EXISTS bot_daily (
  day TEXT PRIMARY KEY,
  payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bot_hourly (
  day TEXT NOT NULL,
  hour INTEGER NOT NULL,
  total_sales REAL NOT NULL DEFAULT 0,
  payment_orders REAL NOT NULL DEFAULT 0,
  PRIMARY KEY (day, hour)
);
CREATE TABLE IF NOT EXISTS bot_sessions_h (
  day TEXT NOT NULL,
  hour INTEGER NOT NULL,
  sessions REAL NOT NULL DEFAULT 0,
  PRIMARY KEY (day, hour)
);
CREATE TABLE IF NOT EXISTS bot_spend_h (
  day TEXT NOT NULL,
  hour INTEGER NOT NULL,
  ad_spend REAL NOT NULL DEFAULT 0,
  PRIMARY KEY (day, hour)
);
CREATE TABLE IF NOT EXISTS bot_campaigns (
  day TEXT NOT NULL,
  name TEXT NOT NULL,
  channel TEXT,
  profit REAL NOT NULL DEFAULT 0,
  spend REAL NOT NULL DEFAULT 0,
  orders REAL NOT NULL DEFAULT 0,
  sales_br REAL NOT NULL DEFAULT 0,
  PRIMARY KEY (day, name, channel)
);
CREATE TABLE IF NOT EXISTS bot_settled (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  payload_json TEXT NOT NULL,
  as_of TEXT
);
"""

_SCHEMA_V3 = """
CREATE TABLE IF NOT EXISTS shopify_orders (
  day TEXT NOT NULL,
  order_name TEXT NOT NULL,
  total_sales REAL NOT NULL DEFAULT 0,
  platform TEXT,
  channel TEXT,
  campaign_name TEXT,
  source TEXT NOT NULL DEFAULT 'cube_commerce',
  as_of TEXT,
  PRIMARY KEY (day, order_name)
);
CREATE TABLE IF NOT EXISTS cube_campaign_day (
  day TEXT NOT NULL,
  campaign_name TEXT NOT NULL,
  channel TEXT NOT NULL DEFAULT 'meta',
  net_sales REAL NOT NULL DEFAULT 0,
  ad_spend REAL NOT NULL DEFAULT 0,
  orders REAL NOT NULL DEFAULT 0,
  as_of TEXT,
  source TEXT NOT NULL DEFAULT 'cube_ad_pnl',
  PRIMARY KEY (day, campaign_name, channel)
);
"""

_SCHEMA_V4 = """
CREATE TABLE IF NOT EXISTS google_spend_day (
  day TEXT PRIMARY KEY,
  spend REAL NOT NULL DEFAULT 0,
  impressions REAL NOT NULL DEFAULT 0,
  clicks REAL NOT NULL DEFAULT 0,
  campaigns INTEGER NOT NULL DEFAULT 0,
  as_of TEXT,
  source TEXT NOT NULL DEFAULT 'serve.google_ads_hourly',
  provisional INTEGER NOT NULL DEFAULT 1
);
"""


def hot_dir() -> Path:
    raw = (os.getenv("HOT_SQLITE_DIR") or DEFAULT_DIR).strip()
    path = Path(raw)
    path.mkdir(parents=True, exist_ok=True)
    return path


def brand_path(brand_id: str | int) -> Path:
    bid = str(brand_id).strip()
    if not bid.isdigit():
        raise ValueError(f"brand_id must be numeric, got {brand_id!r}")
    # Isolation: path is only the brand id — no traversal
    return hot_dir() / f"{bid}.sqlite"


def _connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), timeout=5.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=3000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _migrate(conn: sqlite3.Connection) -> None:
    ver = int(conn.execute("PRAGMA user_version").fetchone()[0] or 0)
    if ver < 1:
        conn.executescript(_SCHEMA)
        conn.execute("PRAGMA user_version = 1")
        ver = 1
    if ver < 2:
        conn.executescript(_SCHEMA_V2)
        conn.execute("PRAGMA user_version = 2")
        ver = 2
    if ver < 3:
        conn.executescript(_SCHEMA_V3)
        conn.execute("PRAGMA user_version = 3")
        ver = 3
    if ver < 4:
        conn.executescript(_SCHEMA_V4)
        conn.execute("PRAGMA user_version = 4")


@contextmanager
def open_brand(brand_id: str | int, *, write: bool = False) -> Iterator[sqlite3.Connection]:
    """Open only this brand's SQLite file. Creates schema on first write."""
    path = brand_path(brand_id)
    if not write and not path.is_file():
        raise FileNotFoundError(f"no hot store for brand {brand_id}")
    conn = _connect(path)
    try:
        if write:
            _migrate(conn)
        yield conn
    finally:
        conn.close()


def _iso(v: Any) -> str | None:
    """UTC ISO-8601 with Z. ClickHouse DateTime64 often arrives as a naive 'YYYY-mm-dd HH:MM:SS' string (UTC)."""
    if v is None:
        return None
    if isinstance(v, datetime):
        if v.tzinfo is None:
            v = v.replace(tzinfo=timezone.utc)
        return v.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    if isinstance(v, date):
        return v.isoformat()
    s = str(v).strip()
    if not s:
        return None
    if s.endswith("Z") or "+" in s[10:] or s.count("-") > 2 and s.rfind("-") > 10:
        try:
            ts = datetime.fromisoformat(s.replace("Z", "+00:00"))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            return ts.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        except ValueError:
            return s
    # Naive CH timestamp → UTC
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")
        except ValueError:
            continue
    return s


def set_snapshot(conn: sqlite3.Connection, *, sources_ok: bool, errors: dict[str, Any] | None = None,
                 refreshed_at: datetime | None = None) -> None:
    now = refreshed_at or datetime.now(timezone.utc)
    conn.execute(
        """INSERT INTO meta_snapshot(id, refreshed_at, sources_ok, errors_json, stale)
           VALUES (1, ?, ?, ?, 0)
           ON CONFLICT(id) DO UPDATE SET
             refreshed_at=excluded.refreshed_at,
             sources_ok=excluded.sources_ok,
             errors_json=excluded.errors_json,
             stale=excluded.stale""",
        (_iso(now), 1 if sources_ok else 0, json.dumps(errors or {})),
    )


def mark_stale_if_needed(conn: sqlite3.Connection, *, max_age_s: float = STALE_AFTER_S) -> bool:
    row = conn.execute("SELECT refreshed_at, stale FROM meta_snapshot WHERE id = 1").fetchone()
    if not row:
        return True
    try:
        ts = datetime.fromisoformat(str(row["refreshed_at"]).replace("Z", "+00:00"))
    except ValueError:
        try:
            conn.execute("UPDATE meta_snapshot SET stale = 1 WHERE id = 1")
        except sqlite3.OperationalError:
            pass
        return True
    age = (datetime.now(timezone.utc) - ts.astimezone(timezone.utc)).total_seconds()
    stale = age > max_age_s
    if bool(row["stale"]) != stale:
        try:
            conn.execute("UPDATE meta_snapshot SET stale = ? WHERE id = 1", (1 if stale else 0,))
        except sqlite3.OperationalError:
            pass  # read-only mount / permission — still report stale to the caller
    return stale


def upsert_sales_day(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    conn.execute(
        """INSERT INTO sales_day(day, net_sales, gross, orders, new_customers, as_of, data_source,
                                 avg_confidence, source, provisional)
           VALUES (:day, :net_sales, :gross, :orders, :new_customers, :as_of, :data_source,
                   :avg_confidence, :source, :provisional)
           ON CONFLICT(day) DO UPDATE SET
             net_sales=excluded.net_sales, gross=excluded.gross, orders=excluded.orders,
             new_customers=excluded.new_customers, as_of=excluded.as_of,
             data_source=excluded.data_source, avg_confidence=excluded.avg_confidence,
             source=excluded.source, provisional=excluded.provisional""",
        {
            "day": str(row["day"]),
            "net_sales": float(row.get("net_sales") or 0),
            "gross": float(row.get("gross") or 0),
            "orders": int(row.get("orders") or 0),
            "new_customers": int(row.get("new_customers") or 0),
            "as_of": _iso(row.get("as_of")),
            "data_source": row.get("data_source"),
            "avg_confidence": row.get("avg_confidence"),
            "source": row.get("source") or "live_attribution",
            "provisional": 1 if row.get("provisional", True) else 0,
        },
    )


def replace_attr_channels(conn: sqlite3.Connection, day: str, rows: list[dict[str, Any]]) -> None:
    conn.execute("DELETE FROM attr_by_channel WHERE day = ?", (day,))
    conn.executemany(
        """INSERT INTO attr_by_channel(day, lt_channel, net_sales, orders, as_of)
           VALUES (?, ?, ?, ?, ?)""",
        [(day, str(r.get("lt_channel") or ""), float(r.get("net_sales") or 0),
          int(r.get("orders") or 0), _iso(r.get("as_of"))) for r in rows],
    )


def replace_attr_campaigns(conn: sqlite3.Connection, day: str, rows: list[dict[str, Any]]) -> None:
    """Persist campaign breakdown including null-campaign (unattributed-to-campaign) rows as ``__none__``."""
    conn.execute("DELETE FROM attr_by_campaign WHERE day = ?", (day,))
    packed: list[tuple[Any, ...]] = []
    for r in rows:
        cid = r.get("lt_campaign_id")
        name = r.get("lt_campaign_name")
        # Keep Tier A null-campaign bucket — it is the realtime unattributed-to-campaign total.
        if cid is None or str(cid).strip() == "":
            cid, name = "__none__", name or "(no campaign)"
        packed.append((
            day, str(cid), name,
            float(r.get("net_sales") or 0), int(r.get("orders") or 0), _iso(r.get("as_of")),
        ))
    conn.executemany(
        """INSERT INTO attr_by_campaign(day, lt_campaign_id, lt_campaign_name, net_sales, orders, as_of)
           VALUES (?, ?, ?, ?, ?, ?)""",
        packed,
    )


def upsert_meta_spend(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    conn.execute(
        """INSERT INTO meta_spend_day(day, spend, impressions, clicks, as_of, source, provisional)
           VALUES (:day, :spend, :impressions, :clicks, :as_of, :source, :provisional)
           ON CONFLICT(day) DO UPDATE SET
             spend=excluded.spend, impressions=excluded.impressions, clicks=excluded.clicks,
             as_of=excluded.as_of, source=excluded.source, provisional=excluded.provisional""",
        {
            "day": str(row["day"]),
            "spend": float(row.get("spend") or 0),
            "impressions": float(row.get("impressions") or 0),
            "clicks": float(row.get("clicks") or 0),
            "as_of": _iso(row.get("as_of")),
            "source": row.get("source") or "meta_live",
            "provisional": 1 if row.get("provisional", True) else 0,
        },
    )


def upsert_google_spend(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    conn.execute(
        """INSERT INTO google_spend_day(day, spend, impressions, clicks, campaigns, as_of, source, provisional)
           VALUES (:day, :spend, :impressions, :clicks, :campaigns, :as_of, :source, :provisional)
           ON CONFLICT(day) DO UPDATE SET
             spend=excluded.spend, impressions=excluded.impressions, clicks=excluded.clicks,
             campaigns=excluded.campaigns, as_of=excluded.as_of, source=excluded.source,
             provisional=excluded.provisional""",
        {
            "day": str(row["day"]),
            "spend": float(row.get("spend") or 0),
            "impressions": float(row.get("impressions") or 0),
            "clicks": float(row.get("clicks") or 0),
            "campaigns": int(row.get("campaigns") or 0),
            "as_of": _iso(row.get("as_of")),
            "source": row.get("source") or "serve.google_ads_hourly",
            "provisional": 1 if row.get("provisional", True) else 0,
        },
    )


def replace_shopify_orders(conn: sqlite3.Connection, day: str, rows: list[dict[str, Any]], *,
                           source: str = "cube_commerce", as_of: str | None = None) -> None:
    """Today's Shopify/commerce orders (Cube near-live or webhook ingest)."""
    conn.execute("DELETE FROM shopify_orders WHERE day = ?", (day,))
    now = as_of or _iso(datetime.now(timezone.utc))
    conn.executemany(
        """INSERT INTO shopify_orders(day, order_name, total_sales, platform, channel, campaign_name, source, as_of)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        [(day, str(r.get("order_name") or ""), float(r.get("total_sales") or 0),
          r.get("platform"), r.get("channel"), r.get("campaign_name"),
          str(r.get("source") or source), _iso(r.get("as_of") or now))
         for r in rows if r.get("order_name")],
    )


def upsert_shopify_order(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    """Single webhook order upsert (Shopify → Agent hot path)."""
    day = str(row["day"])
    name = str(row["order_name"])
    conn.execute(
        """INSERT INTO shopify_orders(day, order_name, total_sales, platform, channel, campaign_name, source, as_of)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(day, order_name) DO UPDATE SET
             total_sales=excluded.total_sales, platform=excluded.platform, channel=excluded.channel,
             campaign_name=excluded.campaign_name, source=excluded.source, as_of=excluded.as_of""",
        (day, name, float(row.get("total_sales") or 0), row.get("platform"), row.get("channel"),
         row.get("campaign_name"), str(row.get("source") or "shopify_webhook"),
         _iso(row.get("as_of") or datetime.now(timezone.utc))),
    )


def replace_cube_campaigns(conn: sqlite3.Connection, day: str, rows: list[dict[str, Any]], *,
                           as_of: str | None = None) -> None:
    conn.execute("DELETE FROM cube_campaign_day WHERE day = ?", (day,))
    now = as_of or _iso(datetime.now(timezone.utc))
    conn.executemany(
        """INSERT INTO cube_campaign_day(day, campaign_name, channel, net_sales, ad_spend, orders, as_of, source)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        [(day, str(r.get("campaign_name") or ""), str(r.get("channel") or "meta"),
          float(r.get("net_sales") or r.get("campaign_net_sales") or 0),
          float(r.get("ad_spend") or r.get("campaign_ad_spend") or 0),
          float(r.get("orders") or r.get("campaign_orders") or 0),
          _iso(r.get("as_of") or now), str(r.get("source") or "cube_ad_pnl"))
         for r in rows if r.get("campaign_name")],
    )


def replace_meta_campaigns(conn: sqlite3.Connection, rows: list[dict[str, Any]]) -> None:
    conn.execute("DELETE FROM meta_campaign_live")
    conn.executemany(
        """INSERT INTO meta_campaign_live(campaign_id, name, status, spend, as_of)
           VALUES (?, ?, ?, ?, ?)""",
        [(str(r["campaign_id"]), r.get("name"), r.get("status"),
          float(r.get("spend") or 0), _iso(r.get("as_of"))) for r in rows if r.get("campaign_id")],
    )


def replace_campaign_grades(conn: sqlite3.Connection, level: str, rows: list[dict[str, Any]],
                            window_days: int) -> None:
    conn.execute("DELETE FROM campaign_grade WHERE level = ?", (level,))
    conn.executemany(
        """INSERT INTO campaign_grade(level, entity_id, name, campaign, spend, sales_br, profit,
                                      per_rupee, band, reason, window_days)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [(level, str(r["id"]), r.get("name"), r.get("campaign"),
          float(r.get("spend") or 0), float(r.get("sales_br") or 0), float(r.get("profit") or 0),
          float(r.get("per_rupee") or 0), r.get("band"), r.get("reason"), window_days)
         for r in rows],
    )


def upsert_rates(conn: sqlite3.Connection, *, margin: float | None, return_rate: float | None,
                 source: str | None, as_of: Any = None) -> None:
    conn.execute(
        """INSERT INTO rates(id, margin, return_rate, source, as_of)
           VALUES (1, ?, ?, ?, ?)
           ON CONFLICT(id) DO UPDATE SET
             margin=excluded.margin, return_rate=excluded.return_rate,
             source=excluded.source, as_of=excluded.as_of""",
        (margin, return_rate, source, _iso(as_of)),
    )


def upsert_forecast(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    conn.execute(
        """INSERT INTO forecast(id, day, p50, p10, p90, return_rate, estimated_returns,
                                sales_before_returns, margin, engine, model_id, source,
                                computed_at, payload_json)
           VALUES (1, :day, :p50, :p10, :p90, :return_rate, :estimated_returns,
                   :sales_before_returns, :margin, :engine, :model_id, :source,
                   :computed_at, :payload_json)
           ON CONFLICT(id) DO UPDATE SET
             day=excluded.day, p50=excluded.p50, p10=excluded.p10, p90=excluded.p90,
             return_rate=excluded.return_rate, estimated_returns=excluded.estimated_returns,
             sales_before_returns=excluded.sales_before_returns, margin=excluded.margin,
             engine=excluded.engine, model_id=excluded.model_id, source=excluded.source,
             computed_at=excluded.computed_at, payload_json=excluded.payload_json""",
        {
            "day": str(row.get("day") or ""),
            "p50": row.get("p50"),
            "p10": row.get("p10"),
            "p90": row.get("p90"),
            "return_rate": row.get("return_rate"),
            "estimated_returns": row.get("estimated_returns"),
            "sales_before_returns": row.get("sales_before_returns"),
            "margin": row.get("margin"),
            "engine": row.get("engine"),
            "model_id": row.get("model_id"),
            "source": row.get("source") or row.get("forecast_source"),
            "computed_at": _iso(row.get("computed_at")),
            "payload_json": json.dumps(row.get("payload") or {}, default=str),
        },
    )


def upsert_context(conn: sqlite3.Connection, key: str, value: Any, as_of: Any = None) -> None:
    conn.execute(
        """INSERT INTO context(key, value_json, as_of) VALUES (?, ?, ?)
           ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, as_of=excluded.as_of""",
        (key, json.dumps(value, default=str), _iso(as_of)),
    )


def retain(conn: sqlite3.Connection, *, keep_days: int = RETENTION_DAYS, today: date | None = None) -> None:
    cutoff = ((today or date.today()) - timedelta(days=keep_days)).isoformat()
    for table in ("sales_day", "attr_by_channel", "attr_by_campaign", "meta_spend_day"):
        conn.execute(f"DELETE FROM {table} WHERE day < ?", (cutoff,))


def _row(r: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(r) if r else None


def read_hot(brand_id: str | int, *, today: date | None = None, bar_days: int = 28) -> dict[str, Any]:
    """Assemble the Today hot payload from this brand's SQLite only."""
    day = (today or date.today()).isoformat()
    with open_brand(brand_id, write=False) as conn:
        stale = mark_stale_if_needed(conn)
        snap = _row(conn.execute("SELECT * FROM meta_snapshot WHERE id = 1").fetchone())
        sales = _row(conn.execute("SELECT * FROM sales_day WHERE day = ?", (day,)).fetchone())
        spend = _row(conn.execute("SELECT * FROM meta_spend_day WHERE day = ?", (day,)).fetchone())
        try:
            google_spend = _row(conn.execute("SELECT * FROM google_spend_day WHERE day = ?", (day,)).fetchone())
        except sqlite3.OperationalError:
            google_spend = None
        rates = _row(conn.execute("SELECT * FROM rates WHERE id = 1").fetchone())
        forecast = _row(conn.execute("SELECT * FROM forecast WHERE id = 1").fetchone())
        channels = [dict(r) for r in conn.execute(
            "SELECT * FROM attr_by_channel WHERE day = ? ORDER BY net_sales DESC", (day,))]
        campaigns_attr = [dict(r) for r in conn.execute(
            "SELECT * FROM attr_by_campaign WHERE day = ? ORDER BY net_sales DESC", (day,))]
        meta_campaigns = [dict(r) for r in conn.execute(
            "SELECT * FROM meta_campaign_live ORDER BY spend DESC")]
        grades = [dict(r) for r in conn.execute(
            "SELECT * FROM campaign_grade WHERE level = 'campaign' ORDER BY per_rupee DESC")]
        start = (date.fromisoformat(day) - timedelta(days=bar_days - 1)).isoformat()
        bars = [dict(r) for r in conn.execute(
            "SELECT day, net_sales, orders, provisional, source, as_of FROM sales_day "
            "WHERE day >= ? AND day <= ? ORDER BY day", (start, day))]
        ctx_avg = _row(conn.execute("SELECT * FROM context WHERE key = 'avg_28d'").fetchone())
        ctx_funnel = _row(conn.execute("SELECT * FROM context WHERE key = 'funnel_day'").fetchone())
        try:
            pack_row = conn.execute(
                "SELECT plan_day, refreshed_at, source FROM bot_pack WHERE id = 1"
            ).fetchone()
        except sqlite3.OperationalError:
            pack_row = None

    net = float((sales or {}).get("net_sales") or 0)
    meta_spend_v = float((spend or {}).get("spend") or 0)
    google_spend_v = float((google_spend or {}).get("spend") or 0)
    ad_spend = meta_spend_v + google_spend_v
    margin = (rates or {}).get("margin")
    contribution = (float(margin) * net) if margin is not None else None
    ads_share = (ad_spend / net) if net > 0 else None
    errors = {}
    if snap and snap.get("errors_json"):
        try:
            errors = json.loads(snap["errors_json"])
        except json.JSONDecodeError:
            errors = {"raw": snap["errors_json"]}

    avg_28d = None
    if ctx_avg and ctx_avg.get("value_json"):
        try:
            avg_28d = json.loads(ctx_avg["value_json"])
        except json.JSONDecodeError:
            avg_28d = None

    funnel = None
    if ctx_funnel and ctx_funnel.get("value_json"):
        try:
            funnel = json.loads(ctx_funnel["value_json"])
        except json.JSONDecodeError:
            funnel = None

    provisional = bool((sales or {}).get("provisional", 1)) or bool((spend or {}).get("provisional", 1))
    return {
        "brand_id": str(brand_id),
        "day": day,
        "refreshed_at": (snap or {}).get("refreshed_at"),
        "stale": stale or not snap or not snap.get("sources_ok"),
        "sources_ok": bool((snap or {}).get("sources_ok")),
        "errors": errors,
        "attribution_engine": "live_tier_a",
        "provisional": provisional,
        "funnel": funnel,
        "sales": {
            "net_sales": net,
            "gross": float((sales or {}).get("gross") or 0),
            "orders": int((sales or {}).get("orders") or 0),
            "new_customers": int((sales or {}).get("new_customers") or 0),
            "as_of": (sales or {}).get("as_of"),
            "data_source": (sales or {}).get("data_source"),
            "avg_confidence": (sales or {}).get("avg_confidence"),
            "source": (sales or {}).get("source") or "live_attribution",
            "provisional": bool((sales or {}).get("provisional", 1)),
        } if sales else None,
        "bars": bars,
        "avg_28d": avg_28d,
        "contribution_before_ads": contribution,
        "ad_spend": {
            "spend": meta_spend_v,
            "impressions": float((spend or {}).get("impressions") or 0),
            "clicks": float((spend or {}).get("clicks") or 0),
            "as_of": (spend or {}).get("as_of"),
            "source": (spend or {}).get("source") or "meta_live",
            "provisional": bool((spend or {}).get("provisional", 1)),
            "platform": "meta",
        } if spend else None,
        "google_ad_spend": {
            "spend": google_spend_v,
            "impressions": float((google_spend or {}).get("impressions") or 0),
            "clicks": float((google_spend or {}).get("clicks") or 0),
            "campaigns": int((google_spend or {}).get("campaigns") or 0),
            "as_of": (google_spend or {}).get("as_of"),
            "source": (google_spend or {}).get("source") or "serve.google_ads_hourly",
            "provisional": bool((google_spend or {}).get("provisional", 1)),
            "platform": "google",
        } if google_spend else None,
        "total_ad_spend": ad_spend,
        "ads_share_of_sales": ads_share,
        "channels": channels,
        "attr_campaigns": campaigns_attr,
        "meta_campaigns": meta_campaigns,
        "campaign_grades": {
            "level": "campaign",
            "entities": [
                {
                    "id": g["entity_id"],
                    "name": g["name"],
                    "campaign": g["campaign"],
                    "spend": g["spend"],
                    "sales_br": g["sales_br"],
                    "profit": g["profit"],
                    "per_rupee": g["per_rupee"],
                    "band": g["band"],
                    "reason": g["reason"],
                }
                for g in grades
            ],
            "window_days": grades[0]["window_days"] if grades else None,
            "counts": {
                "good": sum(1 for g in grades if g["band"] == "good"),
                "average": sum(1 for g in grades if g["band"] == "average"),
                "bad": sum(1 for g in grades if g["band"] == "bad"),
            },
        },
        "rates": {
            "margin": (rates or {}).get("margin"),
            "return_rate": (rates or {}).get("return_rate"),
            "source": (rates or {}).get("source"),
            "as_of": (rates or {}).get("as_of"),
        } if rates else None,
        "forecast": {
            "day": (forecast or {}).get("day"),
            "p50": (forecast or {}).get("p50"),
            "p10": (forecast or {}).get("p10"),
            "p90": (forecast or {}).get("p90"),
            "return_rate": (forecast or {}).get("return_rate"),
            "estimated_returns": (forecast or {}).get("estimated_returns"),
            "sales_before_returns": (forecast or {}).get("sales_before_returns"),
            "margin": (forecast or {}).get("margin"),
            "engine": (forecast or {}).get("engine"),
            "model_id": (forecast or {}).get("model_id"),
            "source": (forecast or {}).get("source"),
            "computed_at": (forecast or {}).get("computed_at"),
        } if forecast and forecast.get("p50") is not None else None,
        "bot_pack": dict(pack_row) if pack_row else None,
    }


# ----- Campaign Execution / bot working pack (not used by the main agent) -----

def encode_plan_fetch(data: dict[str, Any]) -> dict[str, Any]:
    """JSON-safe form of ``plan.fetch`` output (tuple keys → ``day|hour``)."""
    out: dict[str, Any] = {
        "daily": data.get("daily") or {},
        "hourly": {f"{d}|{h}": list(v) for (d, h), v in (data.get("hourly") or {}).items()},
        "sessions_h": {f"{d}|{h}": v for (d, h), v in (data.get("sessions_h") or {}).items()},
        "spend_h": {str(h): v for h, v in (data.get("spend_h") or {}).items()},
        "campaigns": data.get("campaigns") or [],
        "sku": [list(x) for x in (data.get("sku") or [])],
        "settled": data.get("settled") or {},
        "sales_platform": data.get("sales_platform"),
    }
    if data.get("live_funnel"):
        out["live_funnel"] = data["live_funnel"]
    return out


def decode_plan_fetch(raw: dict[str, Any]) -> dict[str, Any]:
    def _pair(k: str) -> tuple[str, int]:
        d, h = k.split("|", 1)
        return d, int(h)

    hourly = raw.get("hourly") or {}
    sessions = raw.get("sessions_h") or {}
    spend = raw.get("spend_h") or {}
    out: dict[str, Any] = {
        "daily": raw.get("daily") or {},
        "hourly": {_pair(k): (float(v[0]), float(v[1])) for k, v in hourly.items()},
        "sessions_h": {_pair(k): float(v) for k, v in sessions.items()},
        "spend_h": {int(k): float(v) for k, v in spend.items()},
        "campaigns": raw.get("campaigns") or [],
        "sku": [tuple(x) for x in (raw.get("sku") or [])],
        "settled": raw.get("settled") or {},
        "sales_platform": raw.get("sales_platform"),
    }
    if raw.get("live_funnel"):
        out["live_funnel"] = raw["live_funnel"]
    return out


def patch_live_funnel_into_bot_pack(
    conn: sqlite3.Connection,
    day: str,
    funnel: dict[str, Any],
) -> bool:
    """Overlay today's live funnel sessions onto an existing bot pack (between full MCP refreshes).

    Returns True if a bot_pack row was updated. Keeps Cube history for prior days.
    """
    row = conn.execute("SELECT plan_day, fetch_json, source FROM bot_pack WHERE id = 1").fetchone()
    if not row or not row["fetch_json"]:
        return False
    try:
        raw = json.loads(row["fetch_json"])
    except json.JSONDecodeError:
        return False

    sessions = float(funnel.get("sessions") or 0)
    sessions_h = dict(raw.get("sessions_h") or {})
    for h in funnel.get("hourly") or []:
        sessions_h[f"{day}|{int(h.get('hour') or 0)}"] = float(h.get("sessions") or 0)
    raw["sessions_h"] = sessions_h

    daily = dict(raw.get("daily") or {})
    day_row = dict(daily.get(day) or {})
    if sessions > 0:
        day_row["sessions"] = sessions
        if funnel.get("atc_rate") is not None:
            day_row["add_to_cart_rate"] = float(funnel["atc_rate"])
        if funnel.get("checkout_rate") is not None:
            day_row["checkout_rate"] = float(funnel["checkout_rate"])
        if funnel.get("conversion_rate") is not None:
            day_row["conversion_rate"] = float(funnel["conversion_rate"])
        day_row["add_to_cart_events"] = float(funnel.get("atc_sessions") or 0)
        daily[day] = day_row
        raw["daily"] = daily

    raw["live_funnel"] = {
        "sessions": sessions,
        "atc_sessions": float(funnel.get("atc_sessions") or 0),
        "checkout_sessions": float(funnel.get("checkout_sessions") or 0),
        "converted_sessions": float(funnel.get("converted_sessions") or 0),
        "purchases": float(funnel.get("purchases") or 0),
        "atc_rate": funnel.get("atc_rate"),
        "checkout_rate": funnel.get("checkout_rate"),
        "conversion_rate": funnel.get("conversion_rate"),
        "as_of": funnel.get("as_of"),
        "source": funnel.get("source") or "serve.live_funnel_hourly",
    }

    now = datetime.now(timezone.utc)
    src = str(row["source"] or "metrics_query")
    if "live_funnel" not in src:
        src = f"{src}+live_funnel"
    conn.execute(
        """UPDATE bot_pack SET fetch_json = ?, refreshed_at = ?, source = ?
           WHERE id = 1""",
        (json.dumps(raw), _iso(now), src),
    )
    conn.execute("DELETE FROM bot_sessions_h WHERE day = ?", (day,))
    conn.executemany(
        "INSERT INTO bot_sessions_h(day, hour, sessions) VALUES (?, ?, ?)",
        [(day, int(h.get("hour") or 0), float(h.get("sessions") or 0)) for h in (funnel.get("hourly") or [])],
    )
    if day_row:
        conn.execute(
            """INSERT INTO bot_daily(day, payload_json) VALUES (?, ?)
               ON CONFLICT(day) DO UPDATE SET payload_json=excluded.payload_json""",
            (day, json.dumps(day_row)),
        )
    return True


def save_bot_pack(conn: sqlite3.Connection, plan_day: str, data: dict[str, Any], *,
                  source: str = "metrics_query", refreshed_at: datetime | None = None) -> None:
    """Persist CE plan.fetch payload + normalized tables for inspection."""
    now = refreshed_at or datetime.now(timezone.utc)
    encoded = encode_plan_fetch(data)
    conn.execute(
        """INSERT INTO bot_pack(id, plan_day, refreshed_at, fetch_json, source)
           VALUES (1, ?, ?, ?, ?)
           ON CONFLICT(id) DO UPDATE SET
             plan_day=excluded.plan_day, refreshed_at=excluded.refreshed_at,
             fetch_json=excluded.fetch_json, source=excluded.source""",
        (plan_day, _iso(now), json.dumps(encoded), source),
    )
    conn.execute("DELETE FROM bot_daily")
    conn.executemany(
        "INSERT INTO bot_daily(day, payload_json) VALUES (?, ?)",
        [(d, json.dumps(row)) for d, row in (data.get("daily") or {}).items()],
    )
    conn.execute("DELETE FROM bot_hourly")
    conn.executemany(
        "INSERT INTO bot_hourly(day, hour, total_sales, payment_orders) VALUES (?, ?, ?, ?)",
        [(d, h, float(v[0]), float(v[1])) for (d, h), v in (data.get("hourly") or {}).items()],
    )
    conn.execute("DELETE FROM bot_sessions_h")
    conn.executemany(
        "INSERT INTO bot_sessions_h(day, hour, sessions) VALUES (?, ?, ?)",
        [(d, h, float(v)) for (d, h), v in (data.get("sessions_h") or {}).items()],
    )
    conn.execute("DELETE FROM bot_spend_h")
    conn.executemany(
        "INSERT INTO bot_spend_h(day, hour, ad_spend) VALUES (?, ?, ?)",
        [(plan_day, int(h), float(v)) for h, v in (data.get("spend_h") or {}).items()],
    )
    conn.execute("DELETE FROM bot_campaigns")
    conn.executemany(
        """INSERT INTO bot_campaigns(day, name, channel, profit, spend, orders, sales_br)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        [(c.get("day"), c.get("name") or "", c.get("channel") or "",
          float(c.get("profit") or 0), float(c.get("spend") or 0),
          float(c.get("orders") or 0), float(c.get("sales_br") or 0))
         for c in (data.get("campaigns") or [])],
    )
    conn.execute(
        """INSERT INTO bot_settled(id, payload_json, as_of) VALUES (1, ?, ?)
           ON CONFLICT(id) DO UPDATE SET payload_json=excluded.payload_json, as_of=excluded.as_of""",
        (json.dumps(data.get("settled") or {}), _iso(now)),
    )


def load_bot_pack(brand_id: str | int, plan_day: str | date | None = None, *,
                  max_age_s: float = BOT_PACK_STALE_S) -> dict[str, Any] | None:
    """Return decoded ``plan.fetch`` data if the bot pack is fresh enough for ``plan_day``."""
    day = plan_day.isoformat() if isinstance(plan_day, date) else (plan_day or "")
    try:
        with open_brand(brand_id, write=False) as conn:
            row = conn.execute("SELECT plan_day, refreshed_at, fetch_json FROM bot_pack WHERE id = 1").fetchone()
    except FileNotFoundError:
        return None
    if not row:
        return None
    if day and str(row["plan_day"]) != str(day):
        return None
    try:
        ts = datetime.fromisoformat(str(row["refreshed_at"]).replace("Z", "+00:00"))
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - ts.astimezone(timezone.utc)).total_seconds()
        if age > max_age_s:
            return None
    except ValueError:
        return None
    try:
        return decode_plan_fetch(json.loads(row["fetch_json"]))
    except (json.JSONDecodeError, TypeError, ValueError):
        return None


def bot_pack_meta(brand_id: str | int) -> dict[str, Any] | None:
    try:
        with open_brand(brand_id, write=False) as conn:
            row = conn.execute(
                "SELECT plan_day, refreshed_at, source FROM bot_pack WHERE id = 1"
            ).fetchone()
    except FileNotFoundError:
        return None
    return dict(row) if row else None
