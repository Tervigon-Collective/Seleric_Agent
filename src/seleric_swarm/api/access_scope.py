"""What a signed-in person may see, taken from the Dashboard access profile.

The company role name is not a permission. View on a Dashboard page is. The
same page-to-module map the Dashboard analyst uses decides which numbers the
Agent may answer. Ads delivery has no page of its own: view on an attribution
page is the permission for it.
"""

from __future__ import annotations

from typing import Any

from seleric_swarm.conversations.contracts import Principal, PrincipalAuthMethod

# Dashboard route key -> analyst module. Same map as
# Dashboard Node-Backend integrations/analyst/moduleRegistry.js.
_MODULE_ROUTES: dict[str, tuple[str, ...]] = {
    "webanalytics": ("analytics.funnel",),
    "commerce": ("analytics.reports", "analytics.historical"),
    "attribution": (
        "attribution.summary",
        "attribution.meta",
        "attribution.google",
        "attribution.amazon",
        "attribution.organic",
    ),
    "finance": ("application.pnl",),
    "product": ("application.product-spend",),
}

# Catalogue views each module may query (catalogue/modules.yaml extra_views).
# Paid media's finance view is left out: a person with ads access must not
# receive the P&L view unless P&L itself is allowed.
_MODULE_VIEWS: dict[str, tuple[str, ...]] = {
    "webanalytics": (
        "web_sessions", "web_funnel", "web_events", "web_event_detail", "funnel_orders",
        "pdp_visits", "pdp_section_reach", "pdp_interaction_log", "listing_card_events",
    ),
    "commerce": ("commerce", "returns", "payments"),
    "product": ("product_profit", "product_ads"),
    "attribution": ("attribution", "attribution_paths", "commerce"),
    "finance": ("finance", "product_profit"),
    "paidmedia": (
        "paid_media", "paid_media_hourly", "paid_media_breakdowns", "paid_media_changes",
    ),
}

# Screens that show the marketing workspace (sales, products, funnel, ads).
SCREEN_MODULES = frozenset({"commerce", "webanalytics", "product", "attribution", "paidmedia"})
# Changing ads (approve, bot writes) needs the ads permission, not just a sales page.
ADS_MODULES = frozenset({"attribution", "paidmedia"})

_QUERY_TOOLS = frozenset({
    "metrics_query", "metrics_drilldown", "insights_explain", "build_dataset_query",
})


def _matrix(user: dict[str, Any]) -> dict[str, Any]:
    access = user.get("platform_access")
    if not isinstance(access, dict):
        return {}
    perms = access.get("permissions")
    return perms if isinstance(perms, dict) else {}


def _allows(entry: Any, action: str) -> bool:
    return isinstance(entry, dict) and bool(entry.get("view")) and (
        action == "view" or bool(entry.get(action))
    )


def _full_access(user: dict[str, Any]) -> bool:
    platform = str(user.get("platform_role") or "USER").upper()
    return platform == "SUPER_ADMIN" or bool(user.get("is_platform_admin"))


def modules_for(user: dict[str, Any]) -> set[str]:
    """Modules this person may ask the Agent about."""
    if _full_access(user):
        return set(_MODULE_VIEWS)
    perms = _matrix(user)
    allowed = {
        module
        for module, keys in _MODULE_ROUTES.items()
        if any(_allows(perms.get(key), "view") for key in keys)
    }
    if "attribution" in allowed:
        allowed.add("paidmedia")
    return allowed


def manages_access(user: dict[str, Any]) -> bool:
    """Model keys and diagnostics. User-management edit, not the Owner name."""
    if _full_access(user):
        return True
    entry = _matrix(user).get("application.user-management")
    return _allows(entry, "edit") or _allows(entry, "manage_users") or _allows(entry, "manage_access")


def views_for(modules: set[str]) -> frozenset[str]:
    out: set[str] = set()
    for module in modules:
        out.update(_MODULE_VIEWS.get(module, ()))
    return frozenset(out)


def answer_views(principal: Principal) -> frozenset[str] | None:
    """Catalogue views a Dashboard session may query. None means no session scope (bots, API key)."""
    if principal.auth_method is not PrincipalAuthMethod.DASHBOARD:
        return None
    return views_for(set(principal.scopes))


def scope_note(views: frozenset[str]) -> str:
    if not views:
        return (
            "This person has no data permission. Do not look up or invent any business number. "
            "Say they don't have permission to see that."
        )
    return (
        "Answer only from the metrics listed above. If a question needs a metric that is not listed, "
        "say you don't have permission to see that. Do not guess the number."
    )


def blocked_query(views: frozenset[str] | None, tool: str, args: dict[str, Any], catalogue: Any) -> str | None:
    """Refuse a data tool that asks for a metric outside this person's views."""
    if views is None or tool not in _QUERY_TOOLS:
        return None
    if not views:
        return "You don't have permission to see that."
    ids: list[str] = []
    for key in ("measures", "metrics", "metric_ids", "metric_id", "metric"):
        value = args.get(key)
        if isinstance(value, str) and value.strip():
            ids.append(value.strip())
        elif isinstance(value, list):
            ids.extend(str(item).strip() for item in value if str(item).strip())
    if not ids:
        return None
    known = {m.id: m.view for m in getattr(catalogue, "metrics", ())}
    if any(known.get(metric_id, "") not in views for metric_id in ids):
        return "You don't have permission to see that."
    return None
