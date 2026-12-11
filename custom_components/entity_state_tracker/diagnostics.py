"""Diagnostics support for Entity State Tracker (§11).

Dumps the config entry, a per-frame summary of the coordinator's last computed
output, aggregate ledger stats (day span + per-state second/count totals), and
the store's disk-read counter. For a ``person``/``device_tracker`` source the
state names are zone names, so state names, the current state and since-when,
per-state seconds/counts and the entry title are redacted (F-19): together they
are a location history. Other sources dump in full.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import CONF_STATES, CONF_TARGET, DOMAIN
from .coordinator import EntityStateTrackerCoordinator
from .models import TrackerLedger
from .sensor import _ZONE_STATE_DOMAINS

# Every key whose value holds a state (zone) name, a per-state figure, or when
# the current state began. Applied only to zone-state sources. ``states`` also
# hides the frames' state count; ponytail: harmless loss, keys are matched
# anywhere by async_redact_data.
TO_REDACT_LOCATION = {
    "title",
    CONF_STATES,
    CONF_TARGET,
    "tracked_states",
    "target_states",
    "dominant",
    "breakdown_seconds",
    "last_state",
    "last_changed_ts",
    "last_dominant",
    "last_dominant_window",
    "per_state_seconds",
    "per_state_count",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator: EntityStateTrackerCoordinator | None = hass.data.get(DOMAIN, {}).get(
        entry.entry_id
    )
    if not isinstance(coordinator, EntityStateTrackerCoordinator):
        return {"error": "coordinator not loaded"}

    return async_redact_data(
        {
            "entry": {
                "title": entry.title,
                "data": dict(entry.data),
                "options": dict(entry.options),
            },
            "coordinator": {
                "entity_id": coordinator.entity_id,
                "mode": coordinator.mode,
                "tracked_states": coordinator.tracked_states,
                "target_states": coordinator.target_states,
                "target_threshold": coordinator.target_threshold,
                "min_state_duration": coordinator.min_state_duration,
                "enabled_frames": coordinator.enabled_frames,
                "last_update_success": coordinator.last_update_success,
            },
            "frames": _frame_summary(coordinator),
            "ledger": _ledger_stats(coordinator),
            "store": {"disk_read_count": coordinator.store.disk_read_count},
        },
        TO_REDACT_LOCATION
        if coordinator.entity_id.split(".")[0] in _ZONE_STATE_DOMAINS
        else set(),
    )


def _frame_summary(coordinator: EntityStateTrackerCoordinator) -> dict[str, Any]:
    """Summarize each computed frame (percent/dominant/gap/coverage)."""
    data = coordinator.data
    if data is None:
        return {}
    return {
        frame_key: {
            "window_seconds": result.window_seconds,
            "percent": result.percent,
            "compliance_percent": result.compliance_percent,
            "dominant": result.dominant,
            "window_coverage": result.window_coverage,
            "has_gap": result.has_gap,
            "data_start": result.data_start,
            "states": len(result.breakdown_seconds),
            # Per-state seconds (not just the count) so a dump captures the exact
            # per-state attribution at that tick — the ground truth needed to pin
            # a transient/seam anomaly (e.g. a one-tick cumulative dip) that the
            # aggregate count cannot reveal. Observability only; no behaviour
            # change. unaccounted_seconds rounds out the window.
            "breakdown_seconds": dict(result.breakdown_seconds),
            "unaccounted_seconds": result.unaccounted_seconds,
        }
        for frame_key, result in data.frames.items()
    }


def _ledger_stats(coordinator: EntityStateTrackerCoordinator) -> dict[str, Any]:
    """Aggregate day span and per-state totals from the in-memory ledger."""
    ledger = getattr(coordinator, "_ledger", None)
    if not isinstance(ledger, TrackerLedger):
        return {"loaded": False}

    days = sorted(ledger.daily)
    per_state_secs: dict[str, float] = {}
    per_state_count: dict[str, int] = {}
    for day_bucket in ledger.daily.values():
        for state, row in day_bucket.items():
            per_state_secs[state] = per_state_secs.get(state, 0.0) + float(
                row.get("secs", 0.0)
            )
            per_state_count[state] = per_state_count.get(state, 0) + int(
                row.get("count", 0)
            )

    return {
        "loaded": True,
        "day_count": len(days),
        "oldest_day": days[0] if days else None,
        "newest_day": days[-1] if days else None,
        "last_state": ledger.last_state,
        "last_changed_ts": ledger.last_changed_ts,
        "last_updated_day": ledger.last_updated_day,
        "last_dominant": dict(ledger.last_dominant),
        "last_dominant_window": dict(ledger.last_dominant_window),
        "per_state_seconds": per_state_secs,
        "per_state_count": per_state_count,
    }
