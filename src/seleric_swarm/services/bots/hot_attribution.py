"""Direct ClickHouse reads of serve.live_orders for the Agent hot-path refresher.

Used when the remote MCP server does not yet expose live_attribution_* tools.
Same Tier A window as Agent_Core ``seleric_mcp.live.attribution`` — no formula invention.
"""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
_DEFAULT_CUBE_ENV = Path("/opt/seleric/mage-ai/infra/cube/.env")
_STALE_AFTER_S = 300

# Cancelled stay in Gross / order counts (same as funnel purchases). Drop only tests + superseded C2P.
_BASE_FILTER = """
  brand_id = {brand}
  AND toDate(toTimeZone(order_created_at, 'Asia/Kolkata')) = toDate('{day}')
  AND ifNull(is_test, 0) = 0
  AND ifNull(is_superseded_order, 0) = 0
"""

# Realtime Gross Sales from Shopify webhook fields on serve.live_orders only.
# Matches dashboard Gross Sales: product pre-discount ex-GST (+ shipping inside total_price).
# Exchange replacements: dashboard books the charged total as Gross (do NOT strip tax —
# stripping caused ~₹305 undercount vs General Statistics).
# Normal orders: total_price − tax + discounts/1.18.
# live net_revenue stays 0 for payment_pending by design; Gross still uses gross_revenue.
_LIVE_GROSS = (
    "if({alias}is_exchange_replacement = 1, "
    "coalesce({alias}gross_revenue, 0), "
    "greatest(0, coalesce({alias}gross_revenue, 0) - coalesce({alias}total_tax, 0)"
    " + coalesce({alias}total_discounts, 0) / 1.18))"
)

_DIMS = {"lt_channel": "lt_channel", "lt_campaign_id": "lt_campaign_id", "lt_ad_id": "lt_ad_id"}


def _read_cube_env() -> dict[str, str]:
    path = Path(os.environ.get("SELERIC_CUBE_ENV", str(_DEFAULT_CUBE_ENV)))
    env: dict[str, str] = {}
    if not path.is_file():
        return env
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.strip().split("=", 1)
            env[k] = v.strip().strip("'\"")
    return env


def _ch_conn() -> dict[str, str]:
    env = _read_cube_env()
    host = os.environ.get("SELERIC_CH_HOST") or env.get("CUBEJS_DB_HOST", "")
    user = os.environ.get("SELERIC_CH_USER") or env.get("CUBEJS_DB_USER", "")
    password = os.environ.get("SELERIC_CH_PASSWORD") or env.get("CUBEJS_DB_PASS", "")
    port = os.environ.get("SELERIC_CH_PORT") or env.get("CUBEJS_DB_PORT", "8123")
    if not (host and user):
        raise RuntimeError("ClickHouse not configured (set SELERIC_CH_* or Cube env)")
    return {"host": host, "user": user, "password": password, "port": str(port)}


def ch_json_rows(sql: str) -> list[dict[str, Any]]:
    conn = _ch_conn()
    auth = base64.b64encode(f"{conn['user']}:{conn['password']}".encode()).decode()
    url = f"http://{conn['host']}:{conn['port']}/?default_format=JSONEachRow"
    req = urllib.request.Request(url, data=sql.encode(), headers={"Authorization": "Basic " + auth})
    timeout_s = float(os.environ.get("HOT_CH_TIMEOUT_S", "8"))
    try:
        raw = urllib.request.urlopen(req, timeout=timeout_s).read().decode()
    except urllib.error.HTTPError as exc:
        body = exc.read().decode(errors="replace")[:500]
        raise RuntimeError(f"ClickHouse HTTP {exc.code}: {body}") from exc
    except TimeoutError as exc:
        raise RuntimeError(f"ClickHouse timeout after {timeout_s}s ({conn['host']}:{conn['port']})") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"ClickHouse unreachable ({conn['host']}:{conn['port']}): {exc.reason}") from exc
    return [json.loads(line) for line in raw.splitlines() if line.strip()]


def _day(day: str | None) -> date:
    if day:
        return date.fromisoformat(day[:10])
    return datetime.now(IST).date()


def _as_of_utc(v: Any) -> str | None:
    """Normalize ClickHouse as_of (UTC, often tz-naive) to ISO with Z for the UI."""
    if v is None:
        return None
    s = str(v).strip()
    if not s:
        return None
    if s.endswith("Z") or (len(s) > 10 and ("+" in s[10:] or s.count("-") > 2 and s[-6] in "+-")):
        try:
            ts = datetime.fromisoformat(s.replace("Z", "+00:00"))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            return ts.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        except ValueError:
            return s
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")
        except ValueError:
            continue
    return s


def query_today(brand_id: str | int, day: str | None = None) -> dict[str, Any]:
    d = _day(day)
    brand = int(brand_id)
    live_gross = _LIVE_GROSS.format(alias="")
    sql = f"""
SELECT
  sum(net_revenue) AS net_sales,
  sum({live_gross}) AS gross,
  count() AS orders,
  countIf(is_new_customer) AS new_customers,
  max(as_of) AS as_of,
  avg(attribution_confidence) AS avg_confidence,
  countIf(data_source = 'live') AS live_rows,
  countIf(data_source = 'gold') AS gold_rows
FROM serve.live_orders
WHERE {_BASE_FILTER.format(brand=brand, day=d.isoformat())}
FORMAT JSONEachRow
"""
    rows = ch_json_rows(sql)
    row = rows[0] if rows else {}
    as_of = _as_of_utc(row.get("as_of"))
    stale = True
    if as_of:
        try:
            ts = datetime.fromisoformat(as_of.replace("Z", "+00:00"))
            stale = (datetime.now(IST) - ts.astimezone(IST)).total_seconds() > _STALE_AFTER_S
        except ValueError:
            stale = True
    live_n = int(row.get("live_rows") or 0)
    gold_n = int(row.get("gold_rows") or 0)
    data_source = "live" if live_n >= gold_n else "gold" if gold_n else "none"
    return {
        "brand_id": str(brand),
        "day": d.isoformat(),
        "net_sales": float(row.get("net_sales") or 0),
        "gross": float(row.get("gross") or 0),
        "orders": int(row.get("orders") or 0),
        "new_customers": int(row.get("new_customers") or 0),
        "as_of": as_of,
        "avg_confidence": float(row["avg_confidence"]) if row.get("avg_confidence") is not None else None,
        "data_source": data_source,
        "live_rows": live_n,
        "gold_rows": gold_n,
        "stale": stale,
        "provisional": True,
        "attribution_engine": "live_tier_a",
        "source": "serve.live_orders",
        "sales_basis": "shopify_webhook_gross",
    }


def query_breakdown(
    brand_id: str | int,
    day: str | None = None,
    dimensions: list[str] | None = None,
) -> dict[str, Any]:
    d = _day(day)
    brand = int(brand_id)
    dims = dimensions or ["lt_channel"]
    bad = [x for x in dims if x not in _DIMS]
    if bad:
        raise ValueError(f"unsupported dimensions {bad}; use {sorted(_DIMS)}")
    select_dims = ", ".join(_DIMS[x] for x in dims)
    extra = ""
    if "lt_campaign_id" in dims:
        extra += ", any(lt_campaign_name) AS lt_campaign_name"
    if "lt_ad_id" in dims:
        extra += ", any(lt_ad_name) AS lt_ad_name"
    live_gross = _LIVE_GROSS.format(alias="")
    sql = f"""
SELECT
  {select_dims}{extra},
  sum(net_revenue) AS net_sales,
  sum({live_gross}) AS gross_sales,
  count() AS orders,
  max(as_of) AS as_of
FROM serve.live_orders
WHERE {_BASE_FILTER.format(brand=brand, day=d.isoformat())}
GROUP BY {select_dims}
ORDER BY gross_sales DESC
LIMIT 500
FORMAT JSONEachRow
"""
    out_rows = []
    for r in ch_json_rows(sql):
        item = {k: r.get(k) for k in dims}
        if "lt_campaign_id" in dims:
            item["lt_campaign_name"] = r.get("lt_campaign_name")
        if "lt_ad_id" in dims:
            item["lt_ad_name"] = r.get("lt_ad_name")
        tier_a_net = float(r.get("net_sales") or 0)
        live_gross_v = float(r.get("gross_sales") or 0)
        # Channel table is Gross-reconcile; campaign attr must stay Tier A net_revenue.
        if dims == ["lt_channel"]:
            item["net_sales"] = live_gross_v if live_gross_v else tier_a_net
        else:
            item["net_sales"] = tier_a_net
        item["gross_sales"] = live_gross_v
        item["tier_a_net"] = tier_a_net
        item["orders"] = int(r.get("orders") or 0)
        item["as_of"] = _as_of_utc(r.get("as_of"))
        out_rows.append(item)
    return {
        "brand_id": str(brand),
        "day": d.isoformat(),
        "dimensions": dims,
        "rows": out_rows,
        "provisional": True,
        "attribution_engine": "live_tier_a",
        "source": "serve.live_orders",
        "sales_basis": "shopify_webhook_gross" if dims == ["lt_channel"] else "tier_a_net_revenue",
    }


def query_bars(brand_id: str | int, days: int = 28, end: str | None = None) -> dict[str, Any]:
    end_d = _day(end)
    start_d = end_d - timedelta(days=max(1, days) - 1)
    brand = int(brand_id)
    sql = f"""
SELECT
  toDate(toTimeZone(order_created_at, 'Asia/Kolkata')) AS day,
  sum(net_revenue) AS net_sales,
  count() AS orders,
  max(as_of) AS as_of
FROM serve.live_orders
WHERE brand_id = {brand}
  AND toDate(toTimeZone(order_created_at, 'Asia/Kolkata')) >= toDate('{start_d.isoformat()}')
  AND toDate(toTimeZone(order_created_at, 'Asia/Kolkata')) <= toDate('{end_d.isoformat()}')
  AND ifNull(is_test, 0) = 0
  AND ifNull(is_superseded_order, 0) = 0
GROUP BY day
ORDER BY day
FORMAT JSONEachRow
"""
    rows = [
        {
            "day": str(r["day"])[:10],
            "net_sales": float(r.get("net_sales") or 0),
            "orders": int(r.get("orders") or 0),
            "as_of": _as_of_utc(r.get("as_of")),
            "provisional": True,
            "source": "live_attribution",
        }
        for r in ch_json_rows(sql)
    ]
    return {
        "brand_id": str(brand),
        "start": start_d.isoformat(),
        "end": end_d.isoformat(),
        "rows": rows,
        "attribution_engine": "live_tier_a",
        "source": "serve.live_orders",
    }


def query_funnel_today(brand_id: str | int, day: str | None = None) -> dict[str, Any]:
    """Today's live web funnel from serve.live_funnel_hourly (sessions ← live.funnel_sessions / atomic).

    Returns day totals + hourly sessions for Campaign Execution overlay. Source refreshes ~30s.
    Revenue is Shopify webhook Gross for the same order set as funnel purchases (tests /
    exchanges / superseded out) — not live_funnel_hourly.net_revenue_excl_tax (0 for COD pending).
    """
    d = _day(day)
    brand = int(brand_id)
    live_gross = _LIVE_GROSS.format(alias="")
    sql = f"""
SELECT
  sum(sessions) AS sessions,
  sum(pdp_sessions) AS pdp_sessions,
  sum(atc_sessions) AS atc_sessions,
  sum(checkout_sessions) AS checkout_sessions,
  sum(converted_sessions) AS converted_sessions,
  sum(purchases) AS purchases,
  sum(sessionless_purchases) AS sessionless_purchases,
  max(as_of) AS as_of,
  any(data_source) AS data_source
FROM serve.live_funnel_hourly
WHERE brand_id = {brand}
  AND report_date = toDate('{d.isoformat()}')
FORMAT JSONEachRow
"""
    rows = ch_json_rows(sql)
    row = rows[0] if rows else {}
    # Same keep-set as serve.live_funnel_hourly purchase rows; money = dashboard Gross.
    gross_sql = f"""
SELECT
  sum({live_gross}) AS revenue,
  max(as_of) AS as_of
FROM serve.live_orders
WHERE brand_id = {brand}
  AND toDate(toTimeZone(order_created_at, 'Asia/Kolkata')) = toDate('{d.isoformat()}')
  AND ifNull(is_test, 0) = 0
  AND ifNull(is_superseded_order, 0) = 0
  AND ifNull(is_exchange_replacement, 0) = 0
  AND order_status IN ('active', 'partially_refunded', 'payment_pending', 'refunded', 'cancelled', 'voided')
FORMAT JSONEachRow
"""
    try:
        gross_row = (ch_json_rows(gross_sql) or [{}])[0]
        revenue = float(gross_row.get("revenue") or 0)
        gross_as_of = _as_of_utc(gross_row.get("as_of"))
    except Exception:
        revenue = 0.0
        gross_as_of = None
    hourly_sql = f"""
SELECT
  report_hour,
  sum(sessions) AS sessions,
  sum(atc_sessions) AS atc_sessions,
  sum(checkout_sessions) AS checkout_sessions,
  sum(converted_sessions) AS converted_sessions,
  sum(purchases) AS purchases
FROM serve.live_funnel_hourly
WHERE brand_id = {brand}
  AND report_date = toDate('{d.isoformat()}')
GROUP BY report_hour
ORDER BY report_hour
FORMAT JSONEachRow
"""
    hourly = [
        {
            "hour": int(r.get("report_hour") or 0),
            "sessions": float(r.get("sessions") or 0),
            "atc_sessions": float(r.get("atc_sessions") or 0),
            "checkout_sessions": float(r.get("checkout_sessions") or 0),
            "converted_sessions": float(r.get("converted_sessions") or 0),
            "purchases": float(r.get("purchases") or 0),
        }
        for r in ch_json_rows(hourly_sql)
    ]
    sessions = float(row.get("sessions") or 0)
    atc = float(row.get("atc_sessions") or 0)
    checkout = float(row.get("checkout_sessions") or 0)
    converted = float(row.get("converted_sessions") or 0)
    purchases = float(row.get("purchases") or 0)
    return {
        "brand_id": str(brand),
        "day": d.isoformat(),
        "sessions": sessions,
        "pdp_sessions": float(row.get("pdp_sessions") or 0),
        "atc_sessions": atc,
        "checkout_sessions": checkout,
        "converted_sessions": converted,
        "purchases": purchases,
        "sessionless_purchases": float(row.get("sessionless_purchases") or 0),
        "revenue": revenue,
        "atc_rate": (atc / sessions) if sessions > 0 else None,
        "checkout_rate": (checkout / sessions) if sessions > 0 else None,
        "conversion_rate": (converted / sessions) if sessions > 0 else None,
        "purchase_cvr": (purchases / sessions) if sessions > 0 else None,
        "hourly": hourly,
        "as_of": gross_as_of or _as_of_utc(row.get("as_of")),
        "data_source": row.get("data_source") or "live",
        "source": "serve.live_funnel_hourly",
        "sales_basis": "shopify_webhook_gross",
        "provisional": True,
    }


def query_order_list(brand_id: str | int, day: str | None = None, *, limit: int = 200) -> dict[str, Any]:
    """Today's orders from Shopify webhook live_orders + Tier A attrs (includes exchanges / pending)."""
    d = _day(day)
    brand = int(brand_id)
    lim = max(1, min(int(limit), 500))
    live_gross = _LIVE_GROSS.format(alias="")
    sql = f"""
SELECT
  order_name,
  {live_gross} AS total_sales,
  net_revenue,
  lt_platform AS platform,
  lt_channel AS channel,
  ifNull(lt_campaign_name, '') AS campaign_name,
  as_of
FROM serve.live_orders
WHERE {_BASE_FILTER.format(brand=brand, day=d.isoformat())}
ORDER BY total_sales DESC
LIMIT {lim}
FORMAT JSONEachRow
"""
    out = [
        {
            "order_name": r.get("order_name"),
            "total_sales": float(r.get("total_sales") or 0),
            "net_revenue": float(r.get("net_revenue") or 0),
            "platform": r.get("platform") or None,
            "channel": r.get("channel") or None,
            "campaign_name": (r.get("campaign_name") or None) or None,
            "source": "live_orders",
            "as_of": _as_of_utc(r.get("as_of")),
        }
        for r in ch_json_rows(sql)
        if r.get("order_name")
    ]
    return {
        "brand_id": str(brand),
        "day": d.isoformat(),
        "rows": out,
        "source": "serve.live_orders",
        "sales_basis": "shopify_webhook_gross",
        "attribution_engine": "live_tier_a",
    }


def query_google_spend(brand_id: str | int, day: str | None = None) -> dict[str, Any]:
    """Today's Google Ads spend from serve.google_ads_hourly (near-live gold sync)."""
    d = _day(day)
    brand = int(brand_id)
    sql = f"""
SELECT
  sum(google_spend) AS spend,
  sum(google_impressions) AS impressions,
  sum(google_clicks) AS clicks,
  max(data_as_of) AS as_of,
  uniqExact(campaign_id) AS campaigns
FROM serve.google_ads_hourly
WHERE brand_id = {brand}
  AND report_date = toDate('{d.isoformat()}')
FORMAT JSONEachRow
"""
    rows = ch_json_rows(sql)
    row = rows[0] if rows else {}
    return {
        "brand_id": str(brand),
        "day": d.isoformat(),
        "spend": float(row.get("spend") or 0),
        "impressions": float(row.get("impressions") or 0),
        "clicks": float(row.get("clicks") or 0),
        "campaigns": int(row.get("campaigns") or 0),
        "as_of": _as_of_utc(row.get("as_of")),
        "source": "serve.google_ads_hourly",
        "provisional": True,
        "platform": "google",
    }


# --- Sliding / custom windows (Live data time range) ---------------------------------

_WINDOWS_M = {"5m": 5, "30m": 30, "1h": 60, "3h": 180, "6h": 360, "12h": 720}


def parse_window(
    window: str | None = None,
    since: str | None = None,
    until: str | None = None,
) -> tuple[datetime, datetime] | None:
    """Return UTC [since, until) for a preset or custom range; None means full IST today (hot store)."""
    now = datetime.now(timezone.utc)
    if since:
        lo = datetime.fromisoformat(since.replace("Z", "+00:00"))
        if lo.tzinfo is None:
            lo = lo.replace(tzinfo=IST).astimezone(timezone.utc)
        else:
            lo = lo.astimezone(timezone.utc)
        hi = datetime.fromisoformat(until.replace("Z", "+00:00")) if until else now
        if hi.tzinfo is None:
            hi = hi.replace(tzinfo=IST).astimezone(timezone.utc)
        else:
            hi = hi.astimezone(timezone.utc)
        if hi <= lo:
            raise ValueError("until must be after since")
        return lo, hi
    key = (window or "today").strip().lower()
    if key in ("", "today"):
        return None
    mins = _WINDOWS_M.get(key)
    if mins is None:
        raise ValueError(f"unknown window {window!r}; use {sorted(_WINDOWS_M)} or today")
    return now - timedelta(minutes=mins), now


def _ch_ts(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _order_window_filter(brand: int, since: datetime, until: datetime) -> str:
    return f"""
  brand_id = {brand}
  AND order_created_at >= toDateTime64('{_ch_ts(since)}', 3, 'UTC')
  AND order_created_at < toDateTime64('{_ch_ts(until)}', 3, 'UTC')
  AND ifNull(is_test, 0) = 0
  AND ifNull(is_superseded_order, 0) = 0
  AND cancelled_at IS NULL
"""


def query_today_window(brand_id: str | int, since: datetime, until: datetime) -> dict[str, Any]:
    brand = int(brand_id)
    live_gross = _LIVE_GROSS.format(alias="")
    sql = f"""
SELECT
  sum(net_revenue) AS net_sales,
  sum({live_gross}) AS gross,
  count() AS orders,
  countIf(is_new_customer) AS new_customers,
  max(as_of) AS as_of
FROM serve.live_orders
WHERE {_order_window_filter(brand, since, until)}
FORMAT JSONEachRow
"""
    row = (ch_json_rows(sql) or [{}])[0]
    return {
        "brand_id": str(brand),
        "net_sales": float(row.get("net_sales") or 0),
        "gross": float(row.get("gross") or 0),
        "orders": int(row.get("orders") or 0),
        "new_customers": int(row.get("new_customers") or 0),
        "as_of": _as_of_utc(row.get("as_of")),
        "source": "serve.live_orders",
        "sales_basis": "shopify_webhook_gross",
        "attribution_engine": "live_tier_a",
        "provisional": True,
    }


def query_breakdown_window(
    brand_id: str | int,
    since: datetime,
    until: datetime,
    dimensions: list[str] | None = None,
) -> dict[str, Any]:
    brand = int(brand_id)
    dims = dimensions or ["lt_channel"]
    bad = [x for x in dims if x not in _DIMS]
    if bad:
        raise ValueError(f"unsupported dimensions {bad}; use {sorted(_DIMS)}")
    select_dims = ", ".join(_DIMS[x] for x in dims)
    extra = ""
    if "lt_campaign_id" in dims:
        extra += ", any(lt_campaign_name) AS lt_campaign_name"
    live_gross = _LIVE_GROSS.format(alias="")
    sql = f"""
SELECT
  {select_dims}{extra},
  sum(net_revenue) AS net_sales,
  sum({live_gross}) AS gross_sales,
  count() AS orders,
  max(as_of) AS as_of
FROM serve.live_orders
WHERE {_order_window_filter(brand, since, until)}
GROUP BY {select_dims}
ORDER BY gross_sales DESC
LIMIT 500
FORMAT JSONEachRow
"""
    out_rows = []
    for r in ch_json_rows(sql):
        item = {k: r.get(k) for k in dims}
        if "lt_campaign_id" in dims:
            item["lt_campaign_name"] = r.get("lt_campaign_name")
        tier_a_net = float(r.get("net_sales") or 0)
        live_gross_v = float(r.get("gross_sales") or 0)
        item["net_sales"] = live_gross_v if dims == ["lt_channel"] and live_gross_v else tier_a_net
        item["gross_sales"] = live_gross_v
        item["orders"] = int(r.get("orders") or 0)
        item["as_of"] = _as_of_utc(r.get("as_of"))
        out_rows.append(item)
    return {"brand_id": str(brand), "dimensions": dims, "rows": out_rows, "source": "serve.live_orders"}


def query_order_list_window(
    brand_id: str | int, since: datetime, until: datetime, *, limit: int = 200,
) -> dict[str, Any]:
    brand = int(brand_id)
    lim = max(1, min(int(limit), 500))
    live_gross = _LIVE_GROSS.format(alias="")
    sql = f"""
SELECT
  order_name,
  {live_gross} AS total_sales,
  lt_platform AS platform,
  lt_channel AS channel,
  ifNull(lt_campaign_name, '') AS campaign_name,
  order_created_at,
  as_of
FROM serve.live_orders
WHERE {_order_window_filter(brand, since, until)}
ORDER BY order_created_at DESC
LIMIT {lim}
FORMAT JSONEachRow
"""
    rows = [
        {
            "order_name": r.get("order_name"),
            "total_sales": float(r.get("total_sales") or 0),
            "platform": r.get("platform") or None,
            "channel": r.get("channel") or None,
            "campaign_name": (r.get("campaign_name") or None) or None,
            "source": "live_orders",
            "as_of": _as_of_utc(r.get("as_of")),
            "order_created_at": _as_of_utc(r.get("order_created_at")),
        }
        for r in ch_json_rows(sql)
        if r.get("order_name")
    ]
    return {"brand_id": str(brand), "rows": rows, "source": "serve.live_orders"}


def query_funnel_window(brand_id: str | int, since: datetime, until: datetime) -> dict[str, Any]:
    """Funnel for a window.

    Sessions/ATC/checkout: hour grain (overlapping hours). Purchases + Gross: exact order window
    so they never disagree (was: hour purchases + exact gross → Purchases 1 / Gross ₹0).
    """
    brand = int(brand_id)
    lo, hi = _ch_ts(since), _ch_ts(until)
    sql = f"""
SELECT
  sum(sessions) AS sessions,
  sum(pdp_sessions) AS pdp_sessions,
  sum(atc_sessions) AS atc_sessions,
  sum(checkout_sessions) AS checkout_sessions,
  sum(converted_sessions) AS converted_sessions,
  max(as_of) AS as_of,
  any(data_source) AS data_source
FROM serve.live_funnel_hourly
WHERE brand_id = {brand}
  AND {_hour_overlap(lo, hi)}
FORMAT JSONEachRow
"""
    row = (ch_json_rows(sql) or [{}])[0]
    live_gross = _LIVE_GROSS.format(alias="")
    # Same keep-set as day funnel purchases; money = dashboard Gross.
    orders_sql = f"""
SELECT
  count() AS purchases,
  sum({live_gross}) AS revenue,
  max(as_of) AS as_of
FROM serve.live_orders
WHERE {_order_window_filter(brand, since, until)}
  AND ifNull(is_exchange_replacement, 0) = 0
  AND order_status IN ('active', 'partially_refunded', 'payment_pending', 'refunded', 'cancelled', 'voided')
FORMAT JSONEachRow
"""
    try:
        o_row = (ch_json_rows(orders_sql) or [{}])[0]
        purchases = float(o_row.get("purchases") or 0)
        revenue = float(o_row.get("revenue") or 0)
        orders_as_of = _as_of_utc(o_row.get("as_of"))
    except Exception:
        purchases, revenue, orders_as_of = 0.0, 0.0, None
    sessions = float(row.get("sessions") or 0)
    atc = float(row.get("atc_sessions") or 0)
    checkout = float(row.get("checkout_sessions") or 0)
    converted = float(row.get("converted_sessions") or 0)
    return {
        "brand_id": str(brand),
        "sessions": sessions,
        "pdp_sessions": float(row.get("pdp_sessions") or 0),
        "atc_sessions": atc,
        "checkout_sessions": checkout,
        "converted_sessions": converted,
        "purchases": purchases,
        "sessionless_purchases": 0.0,
        "revenue": revenue,
        "atc_rate": (atc / sessions) if sessions > 0 else None,
        "checkout_rate": (checkout / sessions) if sessions > 0 else None,
        "conversion_rate": (converted / sessions) if sessions > 0 else None,
        "purchase_cvr": (purchases / sessions) if sessions > 0 else None,
        "hourly": [],
        "as_of": orders_as_of or _as_of_utc(row.get("as_of")),
        "data_source": row.get("data_source") or "live",
        "source": "serve.live_funnel_hourly+live_orders",
        "sales_basis": "shopify_webhook_gross",
        "provisional": True,
        "grain": "hour_sessions_exact_orders",
    }


def _hour_overlap(lo: str, hi: str) -> str:
    """Hours whose [ts, ts+1h) overlaps [lo, hi). Handles IST-offset report_hour_ts on Meta/Google."""
    return (
        f"report_hour_ts < toDateTime64('{hi}', 3, 'UTC') "
        f"AND addHours(report_hour_ts, 1) > toDateTime64('{lo}', 3, 'UTC')"
    )


def query_google_spend_window(brand_id: str | int, since: datetime, until: datetime) -> dict[str, Any]:
    """Google spend for overlapping hours. shortcut: hour grain via report_hour_ts."""
    brand = int(brand_id)
    lo, hi = _ch_ts(since), _ch_ts(until)
    sql = f"""
SELECT
  sum(google_spend) AS spend,
  uniqExact(campaign_id) AS campaigns,
  max(data_as_of) AS as_of
FROM serve.google_ads_hourly
WHERE brand_id = {brand}
  AND {_hour_overlap(lo, hi)}
FORMAT JSONEachRow
"""
    row = (ch_json_rows(sql) or [{}])[0]
    return {
        "brand_id": str(brand),
        "spend": float(row.get("spend") or 0),
        "campaigns": int(row.get("campaigns") or 0),
        "as_of": _as_of_utc(row.get("as_of")),
        "source": "serve.google_ads_hourly",
        "provisional": True,
        "grain": "hour",
        "platform": "google",
    }


def query_meta_spend_window(brand_id: str | int, since: datetime, until: datetime) -> dict[str, Any]:
    """Meta spend from meta_ads_hourly for overlapping hours. shortcut: hour grain (serve.live_ad_hourly not deployed)."""
    brand = int(brand_id)
    lo, hi = _ch_ts(since), _ch_ts(until)
    sql = f"""
SELECT
  sum(meta_spend) AS spend,
  uniqExact(campaign_id) AS campaigns,
  max(data_as_of) AS as_of
FROM serve.meta_ads_hourly
WHERE brand_id = {brand}
  AND {_hour_overlap(lo, hi)}
FORMAT JSONEachRow
"""
    row = (ch_json_rows(sql) or [{}])[0]
    return {
        "brand_id": str(brand),
        "spend": float(row.get("spend") or 0),
        "campaigns": int(row.get("campaigns") or 0),
        "as_of": _as_of_utc(row.get("as_of")),
        "source": "serve.meta_ads_hourly",
        "provisional": True,
        "grain": "hour",
        "platform": "meta",
    }


def query_meta_campaign_spend_window(
    brand_id: str | int, since: datetime, until: datetime, *, limit: int = 200,
) -> dict[str, Any]:
    """Per-campaign Meta spend for overlapping hours (campaign reconcile Meta column)."""
    brand = int(brand_id)
    lo, hi = _ch_ts(since), _ch_ts(until)
    lim = max(1, min(int(limit), 500))
    sql = f"""
SELECT
  campaign_id,
  any(campaign_name) AS campaign_name,
  sum(meta_spend) AS spend
FROM serve.meta_ads_hourly
WHERE brand_id = {brand}
  AND {_hour_overlap(lo, hi)}
  AND ifNull(campaign_id, '') != ''
GROUP BY campaign_id
ORDER BY spend DESC
LIMIT {lim}
FORMAT JSONEachRow
"""
    rows = [
        {
            "campaign_id": str(r.get("campaign_id") or ""),
            "name": str(r.get("campaign_name") or r.get("campaign_id") or ""),
            "spend": float(r.get("spend") or 0),
        }
        for r in ch_json_rows(sql)
        if r.get("campaign_id")
    ]
    return {"brand_id": str(brand), "rows": rows, "source": "serve.meta_ads_hourly", "grain": "hour"}
