"""Domain health package.

Keep this module free of eager submodule imports. ``python -m
...domain_health.scheduler`` (the business-state cron) imports the package
first; importing ``scheduler`` here would put it in ``sys.modules`` before
runpy executes it and trigger a RuntimeWarning every minute.
"""

from __future__ import annotations

from typing import Any

__all__ = [
    "ALL_DOMAINS",
    "DomainHealthProfiles",
    "DomainStateResolver",
    "DomainStateSnapshot",
    "ResolvedMetric",
    "SnapshotStore",
    "run_once",
]


def __getattr__(name: str) -> Any:
    if name in {"DomainStateSnapshot", "ResolvedMetric"}:
        from seleric_swarm.services.domain_health.models import DomainStateSnapshot, ResolvedMetric

        return {"DomainStateSnapshot": DomainStateSnapshot, "ResolvedMetric": ResolvedMetric}[name]
    if name in {"DomainHealthProfiles", "DomainStateResolver"}:
        from seleric_swarm.services.domain_health.resolver import DomainHealthProfiles, DomainStateResolver

        return {"DomainHealthProfiles": DomainHealthProfiles, "DomainStateResolver": DomainStateResolver}[name]
    if name in {"ALL_DOMAINS", "run_once"}:
        from seleric_swarm.services.domain_health.scheduler import ALL_DOMAINS, run_once

        return {"ALL_DOMAINS": ALL_DOMAINS, "run_once": run_once}[name]
    if name == "SnapshotStore":
        from seleric_swarm.services.domain_health.snapshot_store import SnapshotStore

        return SnapshotStore
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
