"""Tests for the sensor platform (§3 output and transitions).

Entities are constructed against a fake coordinator whose ``data`` is a
:class:`TrackerData` we build directly, so we assert the exact per-mode entity
set and every attribute shape without spinning up a real coordinator.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime

from custom_components.entity_state_tracker.binary_sensor import (
    _device_info as binary_device_info,
)
from custom_components.entity_state_tracker.const import (
    DOMAIN,
    MODE_ALL,
    MODE_SPECIFIC,
)
from custom_components.entity_state_tracker.models import FrameResult, TrackerData
from custom_components.entity_state_tracker.sensor import (
    BreakdownSensor,
    ComplianceSensor,
    DurationSensor,
    PercentSensor,
    _transition_metrics,
    async_setup_entry,
)
from custom_components.entity_state_tracker.sensor import (
    _device_info as sensor_device_info,
)


def _frame_result(**kw: Any) -> FrameResult:
    """Build a FrameResult with sensible defaults, overridable per test."""
    defaults: dict[str, Any] = {
        "window_seconds": 3600.0,
        "breakdown_seconds": {"heat": 1800.0, "auto": 600.0, "off": 1200.0},
        "breakdown_pct": {"heat": 50.0, "auto": 16.7, "off": 33.3, "unaccounted": 10.0},
        "counts": {"heat": 3, "auto": 1, "off": 2},
        "avg_duration": {"heat": 600.0, "auto": 600.0, "off": 600.0},
        "dominant": "heat",
        "window_start": "2026-08-29T00:00:00-07:00",
        "data_start": "2026-08-29T00:00:00+00:00",
        "window_coverage": 0.9,
        "has_gap": True,
        "percent": 66.7,
        "compliance_percent": 50.0,
        "unaccounted_seconds": 360.0,
    }
    defaults.update(kw)
    return FrameResult(**defaults)


def _fake_coordinator(
    *,
    mode: str,
    enabled_frames: list[str],
    tracked_states: list[str] | None,
    target_states: list[str] | None,
    data: TrackerData | None,
    target_threshold: float | None = None,
    title: str = "Living Room — heat/auto",
    entry_id: str = "est_entry",
    entity_id: str = "climate.living_room",
    language: str = "en",
) -> SimpleNamespace:
    """A duck-typed coordinator carrying only what the sensors read."""
    entry = SimpleNamespace(entry_id=entry_id, title=title)
    return SimpleNamespace(
        mode=mode,
        enabled_frames=enabled_frames,
        tracked_states=tracked_states,
        target_states=target_states,
        target_threshold=target_threshold,
        data=data,
        known_states=set(),
        entry=entry,
        entity_id=entity_id,
        # Minimal hass for frame_label_localized (server language); "en" keeps
        # the English labels the attr assertions expect.
        hass=SimpleNamespace(config=SimpleNamespace(language=language)),
        last_update_success=True,
        # CoordinatorEntity.__init__ registers a listener.
        async_add_listener=lambda cb, context=None: lambda: None,
    )


# --------------------------------------------------------------------------
# async_setup_entry — per-mode entity count formula
# --------------------------------------------------------------------------


async def _collect(coordinator, hass, entry_id) -> list:
    """Run async_setup_entry against a fake coordinator, return added entities."""
    hass.data.setdefault(DOMAIN, {})[entry_id] = coordinator
    entry = SimpleNamespace(entry_id=entry_id)
    added: list = []
    await async_setup_entry(hass, entry, lambda ents: added.extend(ents))
    return added


@pytest.mark.asyncio
async def test_setup_specific_no_target_counts(hass) -> None:
    """SPECIFIC, no target: one DurationSensor + one PercentSensor per frame.

    No compliance sensor without a target set.
    """
    frames = ["today", "yesterday", "24h", "7d"]
    data = TrackerData(frames={f: _frame_result() for f in frames})
    coord = _fake_coordinator(
        mode=MODE_SPECIFIC,
        enabled_frames=frames,
        tracked_states=["heat", "auto"],
        target_states=None,
        data=data,
        entry_id="e1",
    )
    added = await _collect(coord, hass, "e1")
    durations = [e for e in added if isinstance(e, DurationSensor)]
    percents = [e for e in added if isinstance(e, PercentSensor)]
    assert len(durations) == len(frames)
    assert len(percents) == len(frames)
    assert not [e for e in added if isinstance(e, ComplianceSensor)]
    assert len(added) == 2 * len(frames)


@pytest.mark.asyncio
async def test_setup_specific_with_target_counts(hass) -> None:
    """SPECIFIC + target: duration + percent + compliance per frame."""
    frames = ["today", "yesterday", "24h", "7d"]
    data = TrackerData(frames={f: _frame_result() for f in frames})
    coord = _fake_coordinator(
        mode=MODE_SPECIFIC,
        enabled_frames=frames,
        tracked_states=["heat", "auto"],
        target_states=["heat"],
        data=data,
        entry_id="e2",
    )
    added = await _collect(coord, hass, "e2")
    assert len([e for e in added if isinstance(e, DurationSensor)]) == len(frames)
    assert len([e for e in added if isinstance(e, PercentSensor)]) == len(frames)
    assert len([e for e in added if isinstance(e, ComplianceSensor)]) == len(frames)
    assert len(added) == 3 * len(frames)


@pytest.mark.asyncio
async def test_setup_specific_today_disabled_counts(hass) -> None:
    """SPECIFIC with today disabled: the per-frame set covers only enabled frames."""
    frames = ["yesterday", "24h"]
    data = TrackerData(frames={f: _frame_result() for f in frames})
    coord = _fake_coordinator(
        mode=MODE_SPECIFIC,
        enabled_frames=frames,
        tracked_states=["heat"],
        target_states=["heat"],
        data=data,
        entry_id="e3",
    )
    added = await _collect(coord, hass, "e3")
    assert len([e for e in added if isinstance(e, DurationSensor)]) == len(frames)
    assert len([e for e in added if isinstance(e, PercentSensor)]) == len(frames)
    assert len([e for e in added if isinstance(e, ComplianceSensor)]) == len(frames)
    assert len(added) == 3 * len(frames)


@pytest.mark.asyncio
async def test_setup_all_states_counts(hass) -> None:
    """ALL_STATES: exactly one BreakdownSensor per enabled frame."""
    frames = ["today", "yesterday", "24h", "7d"]
    data = TrackerData(frames={f: _frame_result() for f in frames})
    coord = _fake_coordinator(
        mode=MODE_ALL,
        enabled_frames=frames,
        tracked_states=None,
        target_states=None,
        data=data,
        entry_id="e4",
    )
    added = await _collect(coord, hass, "e4")
    breakdowns = [e for e in added if isinstance(e, BreakdownSensor)]
    assert len(breakdowns) == len(frames)
    assert len(added) == len(frames)


@pytest.mark.asyncio
async def test_setup_device_name_falls_back_to_entity_id(hass) -> None:
    """When entry.title is empty, device name uses coordinator.entity_id."""
    frames = ["today"]
    data = TrackerData(frames={f: _frame_result() for f in frames})
    coord = _fake_coordinator(
        mode=MODE_SPECIFIC,
        enabled_frames=frames,
        tracked_states=["heat"],
        target_states=None,
        data=data,
        title="",
        entry_id="e5",
    )
    added = await _collect(coord, hass, "e5")
    duration = next(e for e in added if isinstance(e, DurationSensor))
    assert "climate.living_room" in duration.device_info.name


def test_device_info_name_identical_across_platforms() -> None:
    """sensor + binary_sensor build the SAME device name for one entry (§13, S1).

    Both platforms register {(DOMAIN, entry_id)} as the same device; a differing
    name would flap the device's display name on reload by setup order.
    """
    coord = _fake_coordinator(
        mode=MODE_SPECIFIC,
        enabled_frames=["today"],
        tracked_states=["heat"],
        target_states=None,
        data=None,
        title="Living Room — heat/auto",
    )
    assert sensor_device_info(coord)["name"] == binary_device_info(coord)["name"]


def test_device_info_name_identical_across_platforms_title_fallback() -> None:
    """The unified name falls back to entity_id on both platforms when title is empty."""
    coord = _fake_coordinator(
        mode=MODE_SPECIFIC,
        enabled_frames=["today"],
        tracked_states=["heat"],
        target_states=None,
        data=None,
        title="",
    )
    s_name = sensor_device_info(coord)["name"]
    b_name = binary_device_info(coord)["name"]
    assert s_name == b_name
    assert "climate.living_room" in s_name


# --------------------------------------------------------------------------
# DurationSensor
# --------------------------------------------------------------------------


def _duration_coord(
    *, tracked=("heat", "auto"), target=None, result: FrameResult | None = -1
) -> SimpleNamespace:
    frames_data = None
    if result is not None:
        res = _frame_result() if result == -1 else result
        frames_data = TrackerData(frames={"today": res})
    return _fake_coordinator(
        mode=MODE_SPECIFIC,
        enabled_frames=["today"],
        tracked_states=list(tracked) if tracked is not None else None,
        target_states=list(target) if target else None,
        target_threshold=80.0 if target else None,
        data=frames_data,
    )


def test_duration_native_value_tracked_subset() -> None:
    """native_value sums only the tracked states' seconds (raw float)."""
    coord = _duration_coord(tracked=("heat", "auto"))
    sensor = DurationSensor(coord, "today")
    # heat 1800 + auto 600 = 2400.
    assert sensor.native_value == pytest.approx(2400.0)
    # Raw float now (no minute-floor), so it matches history_stats to the second.
    assert isinstance(sensor.native_value, float)


def test_duration_native_value_matches_separator_variant() -> None:
    """Config underscores resolve to recorded spaced keys (the mismatch bug)."""
    res = _frame_result(
        breakdown_seconds={"city centre": 3600.0, "gym": 600.0},
        breakdown_pct={"city centre": 85.7, "gym": 14.3},
        counts={"city centre": 2, "gym": 1},
        avg_duration={"city centre": 1800.0, "gym": 600.0},
    )
    coord = _duration_coord(tracked=("city_centre", "gym"), result=res)
    sensor = DurationSensor(coord, "today")
    # city_centre must match recorded "city centre" (3600) + gym.
    assert sensor.native_value == pytest.approx(4200.0)
    attrs = sensor.extra_state_attributes
    # Slice stays keyed by the CONFIG state (card maps over tracked_states), value
    # pulled from the recorded key.
    assert attrs["breakdown_seconds"]["city_centre"] == pytest.approx(3600.0)
    assert attrs["breakdown_pct"]["city_centre"] == pytest.approx(85.7)
    assert attrs["counts"]["city_centre"] == 2


def test_duration_text_matches_duration_seconds_for_drifted_config() -> None:
    """duration_text and duration_seconds share one path — agree under drift.

    Regression: duration_text summed raw breakdown_seconds.get(s) while
    duration_seconds routed through match_state, so a separator-drifted config
    (config "city_centre", recorded "city centre") got a correct
    duration_seconds but a "0s" duration_text. Both now use _tracked_seconds.
    """
    res = _frame_result(
        breakdown_seconds={"city centre": 3600.0},
        breakdown_pct={"city centre": 100.0},
        counts={"city centre": 1},
        avg_duration={"city centre": 3600.0},
    )
    coord = _duration_coord(tracked=("city_centre",), result=res)
    sensor = DurationSensor(coord, "today")
    attrs = sensor.extra_state_attributes
    assert attrs["duration_seconds"] == pytest.approx(3600.0)
    # duration_text must reflect the SAME 3600s (1h), not "0s".
    assert attrs["duration_text"]["hm"] == "1h 0m"
    assert attrs["duration_text"]["s"] == "3600s"


def test_duration_native_value_dedups_folded_config_keys() -> None:
    """Two config keys folding to ONE recorded key count that key once.

    Regression: _tracked_seconds summed per config state, so a config listing
    both "not home" and "not_home" (which match_state folds to the single
    recorded "not home") double-counted its seconds — making the headline
    duration diverge above the set-based percent. It must count once.
    """
    res = _frame_result(
        breakdown_seconds={"not home": 3600.0},
        breakdown_pct={"not home": 100.0},
        counts={"not home": 1},
        avg_duration={"not home": 3600.0},
    )
    coord = _duration_coord(tracked=("not home", "not_home"), result=res)
    sensor = DurationSensor(coord, "today")
    # 3600, NOT 7200 — the folded duplicate resolves to one recorded key.
    assert sensor.native_value == pytest.approx(3600.0)


def test_transition_metrics_all_states_identity_under_collision() -> None:
    """All-states counts/avg stay pure identity even when keys fold-collide.

    Regression: _transition_metrics routed every key through match_state (first-
    win), so for all-states with two fold-equal recorded keys ("not_home" +
    "not home") each would re-map onto the other's value. All-states must be
    untouched by the match change — it resolves keys to themselves.
    """
    res = _frame_result(
        breakdown_seconds={"not_home": 3600.0, "not home": 1800.0},
        breakdown_pct={"not_home": 66.7, "not home": 33.3},
        counts={"not_home": 3, "not home": 1},
        avg_duration={"not_home": 1200.0, "not home": 1800.0},
    )
    coord = _fake_coordinator(
        mode=MODE_ALL,
        enabled_frames=["today"],
        tracked_states=None,
        target_states=None,
        data=TrackerData(frames={"today": res}),
    )
    metrics = _transition_metrics(res, coord, None)
    # Each recorded key keeps its OWN count/avg — no first-win cross-mapping.
    assert metrics["counts"]["not_home"] == 3
    assert metrics["counts"]["not home"] == 1
    assert metrics["avg_duration_seconds"]["not_home"] == 1200.0
    assert metrics["avg_duration_seconds"]["not home"] == 1800.0


def test_duration_native_value_all_states_when_tracked_none() -> None:
    """tracked_states None sums every recorded state's seconds."""
    coord = _duration_coord(tracked=None)
    sensor = DurationSensor(coord, "today")
    # 1800 + 600 + 1200 = 3600.
    assert sensor.native_value == 3600


def test_duration_native_value_none_before_data() -> None:
    """No coordinator data → native_value is None."""
    coord = _duration_coord(result=None)
    sensor = DurationSensor(coord, "today")
    assert sensor.native_value is None


def test_duration_native_value_none_when_frame_missing() -> None:
    """Data present but this frame absent → None."""
    coord = _fake_coordinator(
        mode=MODE_SPECIFIC,
        enabled_frames=["today"],
        tracked_states=["heat"],
        target_states=None,
        data=TrackerData(frames={}),
    )
    sensor = DurationSensor(coord, "today")
    assert sensor.native_value is None


# --------------------------------------------------------------------------
# Write behaviour — no suppression layer (§ write-amp).
#
# EST rides stock CoordinatorEntity: every tick calls async_write_ha_state.
# HA writes a recorder States row only when the published (state, FULL attr
# dict) actually changed (core.async_set_internal same_attr compare); an
# identical recompute yields STATE_REPORTED with no row. These tests assert the
# INVARIANT HA keys that decision on — not a mocked write count:
#   * a CLOSED frame recomputed with identical inputs is byte-identical, so an
#     idle tick is a no-op row (STATE_REPORTED). This is the only write-amp HA
#     can eliminate, and it does so with no code from us.
#   * an OPEN frame genuinely advances tick-to-tick, so a row per tick is
#     correct for a live-growing measurement — and the card reads those live
#     values, so suppressing the write would freeze it (the deleted mixin bug).
# --------------------------------------------------------------------------


def test_closed_frame_idle_recompute_is_identical_state() -> None:
    """A closed frame recomputed with the same inputs publishes an identical
    (value, attrs) pair → HA fires STATE_REPORTED, no recorder row."""
    res = _frame_result()  # a fixed, fully-populated frame (no now-relative bits)
    coord = _fake_coordinator(
        mode=MODE_SPECIFIC,
        enabled_frames=["yesterday"],
        tracked_states=["heat", "auto"],
        target_states=None,
        data=TrackerData(frames={"yesterday": res}),
    )
    s1 = DurationSensor(coord, "yesterday")
    s2 = DurationSensor(coord, "yesterday")
    assert s1.native_value == s2.native_value
    assert s1.extra_state_attributes == s2.extra_state_attributes


def test_open_frame_tick_advances_value_and_window() -> None:
    """An open frame's window_seconds (and the tracked-state duration) strictly
    increase as wall-clock advances → a row per tick is correct, not a bug.

    The card reads window_seconds/duration_seconds live, so this growth MUST
    reach the state machine every tick (a suppression layer would freeze it)."""
    early = _frame_result(
        window_seconds=3600.0,
        breakdown_seconds={"heat": 1800.0, "auto": 600.0, "off": 1200.0},
    )
    later = _frame_result(
        window_seconds=3660.0,  # +60s wall-clock
        breakdown_seconds={
            "heat": 1860.0,
            "auto": 600.0,
            "off": 1200.0,
        },  # +60s in heat
    )
    coord_e = _duration_coord(tracked=("heat", "auto"), result=early)
    coord_l = _duration_coord(tracked=("heat", "auto"), result=later)
    s_early = DurationSensor(coord_e, "today")
    s_later = DurationSensor(coord_l, "today")
    assert s_later.native_value > s_early.native_value
    assert (
        s_later.extra_state_attributes["window_seconds"]
        > s_early.extra_state_attributes["window_seconds"]
    )


def test_duration_entity_descriptors() -> None:
    """Duration sensor carries the §3 descriptor contract."""
    coord = _duration_coord()
    sensor = DurationSensor(coord, "today")
    assert sensor.device_class == SensorDeviceClass.DURATION
    assert sensor.native_unit_of_measurement == UnitOfTime.SECONDS
    assert sensor.suggested_unit_of_measurement == UnitOfTime.HOURS
    assert sensor.suggested_display_precision == 2
    assert sensor.state_class == SensorStateClass.MEASUREMENT
    assert sensor.unique_id == "est_entry_today_duration"
    # entity_id is PINNED to id==slug(name), namespaced by the tracker NAME
    # (entry.title "Living Room — heat/auto"), NEVER the entry_id ULID: metric
    # slug ("duration") + frame LABEL slug ("today"). The card discovers by
    # device_id + translation_key, so it finds a custom-named tracker regardless.
    assert (
        sensor.entity_id
        == "sensor.entity_state_tracker_living_room_heat_auto_duration_today"
    )


def test_frame_sensor_entity_id_pinned_frame_label_slug() -> None:
    """A multi-token frame label slugifies into the pinned entity_id."""
    frames = ["24h"]
    data = TrackerData(frames={f: _frame_result() for f in frames})
    coord = _fake_coordinator(
        mode=MODE_SPECIFIC,
        enabled_frames=frames,
        tracked_states=["heat"],
        target_states=None,
        data=data,
        title="Front Door",
    )
    sensor = DurationSensor(coord, "24h")
    assert (
        sensor.entity_id
        == "sensor.entity_state_tracker_front_door_duration_last_24_hours"
    )


def test_frame_sensor_id_and_name_stay_english_under_non_english_language() -> None:
    """Under a non-English server language, the entity_id slug AND the display
    name placeholder stay ENGLISH — only the frame_label ATTRIBUTE localizes.

    Arms the two invariants this feature rests on against a future refactor that
    might leak a localized label into identity or the name:
      * entity_id tail stays "_last_24_hours" (slug = English frame_label only).
      * translation_placeholders["frame"] stays "Last 24 hours" (name English).
    while extra_state_attributes["frame_label"] DOES localize ("Ultime 24 ore").
    """
    frames = ["24h"]
    data = TrackerData(frames={f: _frame_result() for f in frames})
    coord = _fake_coordinator(
        mode=MODE_SPECIFIC,
        enabled_frames=frames,
        tracked_states=["heat"],
        target_states=None,
        data=data,
        title="Front Door",
        language="it",
    )
    sensor = DurationSensor(coord, "24h")
    assert (
        sensor.entity_id
        == "sensor.entity_state_tracker_front_door_duration_last_24_hours"
    )
    assert sensor._attr_translation_placeholders == {"frame": "Last 24 hours"}
    assert sensor.extra_state_attributes["frame_label"] == "Ultime 24 ore"


def test_breakdown_sensor_entity_id_uses_state_breakdown_metric_slug() -> None:
    """Breakdown sensor pins the "state_breakdown" metric slug (not "breakdown")."""
    coord = _breakdown_coord()
    coord.entry.title = "Front Door"
    sensor = BreakdownSensor(coord, "today")
    assert (
        sensor.entity_id
        == "sensor.entity_state_tracker_front_door_state_breakdown_today"
    )


def test_duration_attributes_without_target() -> None:
    """Attributes include percent/coverage/gap + transition metrics; no compliance."""
    coord = _duration_coord(tracked=("heat", "auto"), target=None)
    sensor = DurationSensor(coord, "today")
    attrs = sensor.extra_state_attributes
    assert attrs["percent"] == 66.7
    # duration_seconds is the RAW tracked seconds (== native_value), independent
    # of HA's native→suggested (seconds→hours) unit conversion on the state, so
    # the card has an unambiguous seconds figure. heat 1800 + auto 600 = 2400.
    assert attrs["duration_seconds"] == pytest.approx(2400.0)
    assert attrs["duration_seconds"] == sensor.native_value
    assert isinstance(attrs["duration_seconds"], float)
    assert attrs["tracked_states"] == ["heat", "auto"]
    # source_entity names the tracked entity so the card can show it (Part A).
    assert attrs["source_entity"] == "climate.living_room"
    # frame is the common-core window key (RECORDED — config-stable).
    assert attrs["frame"] == "today"
    assert attrs["window_coverage"] == 0.9
    assert attrs["has_gap"] is True
    assert attrs["data_start"] == "2026-08-29T00:00:00+00:00"
    # window_start is the frame WINDOW's start (result.window_start), a distinct
    # field from data_start — regression guard for the wiring fix.
    assert attrs["window_start"] == "2026-08-29T00:00:00-07:00"
    assert attrs["window_start"] != attrs["data_start"]
    # window_seconds (frame span) + unaccounted_seconds (no-recorded-state slice)
    # ride along so the card can build the specific-mode pie as three real-seconds
    # slices (in-state / other / no-data), mirroring the breakdown sensor.
    assert attrs["window_seconds"] == 3600.0
    assert attrs["unaccounted_seconds"] == 360.0
    assert "compliance_percent" not in attrs
    # target_threshold rides along only with a target set — absent here.
    assert "target_threshold" not in attrs
    # Transition metrics scoped to tracked states.
    assert set(attrs["counts"]) == {"heat", "auto"}
    assert attrs["counts"]["heat"] == 3
    assert attrs["avg_duration_seconds"]["heat"] == 600.0
    # last_seen was dropped; last_entered/last_exited replace it (asserted in the
    # dedicated exposure test below).
    assert "last_seen" not in attrs


def test_duration_text_humanized_total() -> None:
    """duration_text is the humanized tracked total, ordered s→wd (§3).

    Tracked heat 1800 + auto 600 = 2400s = 40m. Built from RAW tracked seconds so
    it matches HA's own frontend duration formatter (which floors each unit).
    """
    coord = _duration_coord(tracked=("heat", "auto"), target=None)
    sensor = DurationSensor(coord, "today")
    attrs = sensor.extra_state_attributes
    assert attrs["duration_text"] == {
        "s": "2400s",
        "ms": "40m 0s",
        "hm": "0h 40m",
        "dh": "0d 0h",
        "wd": "0w 0d",
    }
    # Order is min→max granularity (s finest) — templates index by key but order
    # is the documented contract.
    assert list(attrs["duration_text"]) == ["s", "ms", "hm", "dh", "wd"]


def test_duration_text_breakdown_per_tracked_state() -> None:
    """breakdown_text mirrors breakdown_seconds — same tracked keys, humanized."""
    coord = _duration_coord(tracked=("heat", "auto"), target=None)
    sensor = DurationSensor(coord, "today")
    attrs = sensor.extra_state_attributes
    assert set(attrs["breakdown_text"]) == {"heat", "auto"}
    # heat 1800s = 30m, auto 600s = 10m.
    assert attrs["breakdown_text"]["heat"]["hm"] == "0h 30m"
    assert attrs["breakdown_text"]["auto"]["ms"] == "10m 0s"


def test_duration_attributes_breakdown_tracked_only() -> None:
    """breakdown_seconds/pct expose the per-state slice, tracked states only."""
    coord = _duration_coord(tracked=("heat", "auto"))
    sensor = DurationSensor(coord, "today")
    attrs = sensor.extra_state_attributes
    # off (1200) is recorded but not tracked → excluded; tracked keys only. Values
    # are the engine's raw floats (NOT int()-floored): flooring each state made the
    # card's `other = window − Σtracked − gap` net the discarded fractions into a
    # phantom "other" slice — see test_specific_breakdown_no_other_residue.
    assert attrs["breakdown_seconds"] == {"heat": 1800, "auto": 600}
    assert all(isinstance(v, (int, float)) for v in attrs["breakdown_seconds"].values())
    assert set(attrs["breakdown_pct"]) == {"heat", "auto"}


def test_specific_breakdown_no_other_residue() -> None:
    """Regression: published per-state seconds keep enough precision that the
    card's phantom "other" slice nets to zero on a fully-covered window.

    Reproduces the 7-day binary_sensor.home_safety_status "other 2s <0.1%" bug:
    the engine's float breakdown sums EXACTLY to the window (gap = 0), but the old
    int()-floor at the publish boundary dropped each state's sub-second fraction,
    so the card's other = window − Σ(floored tracked) − gap surfaced those
    fractions (~2s). Emitting raw floats collapses other to 0.
    """
    tracked = ("off", "on", "unavailable", "unknown")
    # Real recorder floats: off=6.849d, on=3.304h, unavailable=19.2min; sum == 7d.
    bd = {"off": 591752.7, "on": 11893.9, "unavailable": 1153.4, "unknown": 0.0}
    assert sum(bd.values()) == 604800.0  # engine invariant: window fully covered
    res = _frame_result(
        window_seconds=604800.0,
        breakdown_seconds=bd,
        breakdown_pct={"off": 97.9, "on": 1.9, "unavailable": 0.2, "unknown": 0.0},
        counts={"off": 12, "on": 2, "unavailable": 10},
        avg_duration={"off": 1.0, "on": 1.0, "unavailable": 1.0},
        unaccounted_seconds=max(0.0, 604800.0 - sum(bd.values())),  # = 0.0
        has_gap=False,
    )
    coord = _duration_coord(tracked=tracked, result=res)
    attrs = DurationSensor(coord, "today").extra_state_attributes

    # Replay the card's _specificSlices arithmetic (card.js:1420-1444).
    ws = float(attrs["window_seconds"])
    gap = max(0.0, float(attrs["unaccounted_seconds"]))
    in_secs = sum(float(attrs["breakdown_seconds"][s]) for s in tracked)
    other = max(0.0, ws - in_secs - gap)

    # Pre-fix (int()-floored breakdown) this was 2.0; it MUST be 0.
    assert other == 0.0, f"phantom 'other' residue: {other}s"


def test_duration_attributes_with_target_adds_compliance() -> None:
    """A target set surfaces compliance_percent."""
    coord = _duration_coord(tracked=("heat", "auto"), target=("heat",))
    sensor = DurationSensor(coord, "today")
    attrs = sensor.extra_state_attributes
    assert attrs["compliance_percent"] == 50.0
    assert attrs["target_states"] == ["heat"]
    # target_threshold rides along beside compliance_percent when a target is set.
    assert attrs["target_threshold"] == 80.0


def test_duration_attributes_all_states_transition_keys_when_tracked_none() -> None:
    """tracked_states None → transition metrics span every counted state."""
    coord = _duration_coord(tracked=None)
    sensor = DurationSensor(coord, "today")
    attrs = sensor.extra_state_attributes
    assert set(attrs["counts"]) == {"heat", "auto", "off"}


def test_duration_attributes_previous_state() -> None:
    """previous_state is threaded from coordinator.data."""
    data = TrackerData(frames={"today": _frame_result()}, previous_state="off")
    coord = _fake_coordinator(
        mode=MODE_SPECIFIC,
        enabled_frames=["today"],
        tracked_states=["heat"],
        target_states=None,
        data=data,
    )
    sensor = DurationSensor(coord, "today")
    assert sensor.extra_state_attributes["previous_state"] == "off"


def test_duration_attributes_none_before_data() -> None:
    """No data → extra_state_attributes is None."""
    coord = _duration_coord(result=None)
    sensor = DurationSensor(coord, "today")
    assert sensor.extra_state_attributes is None


def test_last_entered_exited_exposed_on_both_sensors() -> None:
    """Both sensors expose last_entered/last_exited as flat {state: iso} dicts.

    They are tracker-global (frame-independent) → sourced whole from
    coordinator.data, identical on the duration and breakdown sensors (§3).
    """
    entered = {"heat": "2026-08-31T10:00:00+00:00", "off": "2026-08-31T09:00:00+00:00"}
    exited = {"off": "2026-08-31T10:00:00+00:00"}
    dur_data = TrackerData(
        frames={"today": _frame_result()},
        last_entered=entered,
        last_exited=exited,
    )
    dur_coord = _fake_coordinator(
        mode=MODE_SPECIFIC,
        enabled_frames=["today"],
        tracked_states=["heat"],
        target_states=None,
        data=dur_data,
    )
    dur_attrs = DurationSensor(dur_coord, "today").extra_state_attributes
    assert dur_attrs["last_entered"] == entered
    assert dur_attrs["last_exited"] == exited

    brk_data = TrackerData(
        frames={"today": _frame_result()},
        last_entered=entered,
        last_exited=exited,
    )
    brk_coord = _fake_coordinator(
        mode=MODE_ALL,
        enabled_frames=["today"],
        tracked_states=None,
        target_states=None,
        data=brk_data,
    )
    brk_attrs = BreakdownSensor(brk_coord, "today").extra_state_attributes
    assert brk_attrs["last_entered"] == entered
    assert brk_attrs["last_exited"] == exited
    # Both keys are stripped from the recorder (they churn) on both sensors.
    assert {"last_entered", "last_exited"} <= DurationSensor._unrecorded_attributes
    assert {"last_entered", "last_exited"} <= BreakdownSensor._unrecorded_attributes


def test_last_entered_exited_default_empty_when_no_data() -> None:
    """A TrackerData carrying no stamps yet exposes empty dicts, not None/error."""
    coord = _duration_coord(tracked=("heat",))
    attrs = DurationSensor(coord, "today").extra_state_attributes
    assert attrs["last_entered"] == {}
    assert attrs["last_exited"] == {}


def test_duration_unrecorded_attributes_covers_volatile_keys() -> None:
    """DurationSensor strips its churny attributes from the recorder (§3)."""
    unrecorded = DurationSensor._unrecorded_attributes
    # The volatile keys must all be excluded from recorded state_attributes.
    assert {
        "counts",
        "avg_duration_seconds",
        "previous_state",
        "last_entered",
        "last_exited",
        "percent",
        "compliance_percent",
        "duration_seconds",
        "duration_text",
        "breakdown_seconds",
        "breakdown_pct",
        "breakdown_text",
        "window_start",
        "data_start",
        "window_coverage",
        "has_gap",
        "window_seconds",
        "unaccounted_seconds",
    } <= unrecorded
    # Config attributes stay recorded — they don't churn.
    assert "tracked_states" not in unrecorded
    assert "target_states" not in unrecorded
    # source_entity is config-stable → RECORDED (not stripped from recorder).
    assert "source_entity" not in unrecorded
    # last_seen was dropped entirely — replaced by last_entered/last_exited.
    assert "last_seen" not in unrecorded


def test_every_emitted_attribute_is_stable_or_unrecorded() -> None:
    """P-16: a NEW churny attribute must be added to _unrecorded_attributes.

    Derived from what the sensors actually emit (fullest config: compliance
    on), so an attribute added to extra_state_attributes but not stripped from
    the recorder fails here; a hardcoded subset check could not see it.
    """
    stable = {
        "source_entity",
        "frame",
        "tracked_states",
        "target_states",
        "target_threshold",
    }
    for cls, coord in (
        (DurationSensor, _duration_coord(tracked=("heat",), target=("heat",))),
        (BreakdownSensor, _breakdown_coord()),
    ):
        emitted = set(cls(coord, "today").extra_state_attributes)
        assert emitted - stable <= cls._unrecorded_attributes, cls.__name__


# --------------------------------------------------------------------------
# BreakdownSensor (all-states)
# --------------------------------------------------------------------------


def _breakdown_coord(
    result: FrameResult | None = -1, entity_id: str = "climate.living_room"
) -> SimpleNamespace:
    frames_data = None
    if result is not None:
        res = _frame_result() if result == -1 else result
        frames_data = TrackerData(frames={"today": res}, previous_state="idle")
    return _fake_coordinator(
        mode=MODE_ALL,
        enabled_frames=["today"],
        tracked_states=None,
        target_states=None,
        data=frames_data,
        entity_id=entity_id,
    )


def test_breakdown_native_value_is_dominant() -> None:
    """State is the dominant (max-duration) state."""
    coord = _breakdown_coord()
    sensor = BreakdownSensor(coord, "today")
    assert sensor.native_value == "heat"


def test_breakdown_native_value_none_before_data() -> None:
    """No data → state None."""
    coord = _breakdown_coord(result=None)
    sensor = BreakdownSensor(coord, "today")
    assert sensor.native_value is None


def test_breakdown_unrecorded_attributes_exact_set() -> None:
    """_unrecorded_attributes is the EXACT churny-key set (§3)."""
    assert BreakdownSensor._unrecorded_attributes == frozenset(
        {
            "frame_label",
            "breakdown_seconds",
            "breakdown_pct",
            "breakdown_text",
            "breakdown_labels",
            "counts",
            "avg_duration_seconds",
            "previous_state",
            "last_entered",
            "last_exited",
            "window_seconds",
            "data_start",
            "window_coverage",
            "has_gap",
            "unaccounted_seconds",
        }
    )


def test_breakdown_attributes_sorted_by_seconds_desc() -> None:
    """breakdown_seconds keys are sorted by seconds descending."""
    coord = _breakdown_coord()
    sensor = BreakdownSensor(coord, "today")
    attrs = sensor.extra_state_attributes
    # source_entity names the tracked entity so the card can show it (Part A).
    assert attrs["source_entity"] == "climate.living_room"
    # frame is the common-core window key (RECORDED — config-stable).
    assert attrs["frame"] == "today"
    # heat 1800 > off 1200 > auto 600.
    assert list(attrs["breakdown_seconds"]) == ["heat", "off", "auto"]
    assert attrs["breakdown_seconds"]["heat"] == 1800
    # Raw engine floats (no int() truncation) — flooring per-state seconds while
    # window/gap stay float manufactured a phantom "other" slice in the card.
    assert all(isinstance(v, (int, float)) for v in attrs["breakdown_seconds"].values())
    # breakdown_pct shares that per-state ordering, then the additive
    # "unaccounted" key trails last (it has no breakdown_seconds entry).
    assert list(attrs["breakdown_pct"]) == ["heat", "off", "auto", "unaccounted"]
    assert list(attrs["counts"]) == ["heat", "off", "auto"]
    assert list(attrs["avg_duration_seconds"]) == ["heat", "off", "auto"]


def test_breakdown_text_per_state_humanized() -> None:
    """breakdown_text mirrors breakdown_seconds in all-states mode — same desc
    order + keys, each value the humanized ms→wd dict (§3)."""
    coord = _breakdown_coord()
    sensor = BreakdownSensor(coord, "today")
    attrs = sensor.extra_state_attributes
    # Same desc order as breakdown_seconds: heat 1800 > off 1200 > auto 600.
    assert list(attrs["breakdown_text"]) == ["heat", "off", "auto"]
    assert attrs["breakdown_text"]["heat"]["hm"] == "0h 30m"  # 1800s
    assert attrs["breakdown_text"]["off"]["ms"] == "20m 0s"  # 1200s
    assert attrs["breakdown_text"]["auto"]["ms"] == "10m 0s"  # 600s
    # "unaccounted" is a pct-only sentinel — must NOT appear in breakdown_text.
    assert "unaccounted" not in attrs["breakdown_text"]


def test_breakdown_attributes_carry_window_metrics_and_previous_state() -> None:
    """Window metrics + previous_state are surfaced in attributes."""
    coord = _breakdown_coord()
    sensor = BreakdownSensor(coord, "today")
    attrs = sensor.extra_state_attributes
    assert attrs["window_seconds"] == 3600.0
    assert attrs["data_start"] == "2026-08-29T00:00:00+00:00"
    assert attrs["window_coverage"] == 0.9
    assert attrs["has_gap"] is True
    assert attrs["previous_state"] == "idle"


def test_breakdown_surfaces_unaccounted_seconds() -> None:
    """unaccounted_seconds rides along as a breakdown attribute (Fix 3b)."""
    coord = _breakdown_coord()
    sensor = BreakdownSensor(coord, "today")
    attrs = sensor.extra_state_attributes
    assert attrs["unaccounted_seconds"] == 360.0


def test_breakdown_pct_carries_unaccounted_key_but_others_stay_pure() -> None:
    """breakdown_pct gains an "unaccounted" key; the per-state dicts do not.

    The additive key lets a template loop breakdown_pct to ~100, while
    breakdown_seconds/counts/avg_duration_seconds stay pure per-state (it is not a real
    state, so it has no seconds/count/avg).
    """
    coord = _breakdown_coord()
    sensor = BreakdownSensor(coord, "today")
    attrs = sensor.extra_state_attributes
    assert "unaccounted" in attrs["breakdown_pct"]
    assert attrs["breakdown_pct"]["unaccounted"] == 10.0
    assert "unaccounted" not in attrs["breakdown_seconds"]
    assert "unaccounted" not in attrs["counts"]
    assert "unaccounted" not in attrs["avg_duration_seconds"]


def test_breakdown_special_states_are_ordinary_rows() -> None:
    """unavailable/unknown/none appear as ordinary breakdown rows (§3)."""
    result = _frame_result(
        breakdown_seconds={"unavailable": 900.0, "unknown": 300.0, "none": 100.0},
        breakdown_pct={"unavailable": 69.2, "unknown": 23.1, "none": 7.7},
        counts={"unavailable": 2, "unknown": 1, "none": 1},
        avg_duration={"unavailable": 450.0, "unknown": 300.0, "none": 100.0},
        dominant="unavailable",
    )
    coord = _breakdown_coord(result=result)
    sensor = BreakdownSensor(coord, "today")
    attrs = sensor.extra_state_attributes
    assert list(attrs["breakdown_seconds"]) == ["unavailable", "unknown", "none"]
    assert sensor.native_value == "unavailable"


def test_breakdown_attributes_none_before_data() -> None:
    """No data → attributes None."""
    coord = _breakdown_coord(result=None)
    sensor = BreakdownSensor(coord, "today")
    assert sensor.extra_state_attributes is None


def test_breakdown_previous_state_none_passthrough() -> None:
    """A data object whose previous_state is None surfaces None in attributes."""
    result = _frame_result()
    coord = _fake_coordinator(
        mode=MODE_ALL,
        enabled_frames=["today"],
        tracked_states=None,
        target_states=None,
        data=TrackerData(frames={"today": result}, previous_state=None),
    )
    sensor = BreakdownSensor(coord, "today")
    assert sensor.extra_state_attributes["previous_state"] is None


# --------------------------------------------------------------------------
# PercentSensor / ComplianceSensor (specific-mode, standalone % entities §3)
# --------------------------------------------------------------------------


def test_percent_sensor_descriptors() -> None:
    """Percent sensor carries the §3 HA-correct % measurement contract."""
    coord = _duration_coord(tracked=("heat", "auto"))
    sensor = PercentSensor(coord, "today")
    assert sensor.native_unit_of_measurement == PERCENTAGE
    assert sensor.state_class == SensorStateClass.MEASUREMENT
    # No SensorDeviceClass.PERCENTAGE exists — device_class is deliberately None
    # (no borrowed BATTERY/HUMIDITY class).
    assert sensor.device_class is None
    assert sensor.suggested_display_precision == 1
    assert sensor.entity_category == EntityCategory.DIAGNOSTIC
    # DIAGNOSTIC, NOT disabled-by-default (§3 decision): a disabled MEASUREMENT
    # sensor accrues no Statistics until manually enabled.
    assert sensor.entity_registry_enabled_default is True


def test_compliance_sensor_descriptors() -> None:
    """Compliance sensor shares the percent descriptor contract."""
    coord = _duration_coord(tracked=("heat", "auto"), target=("heat",))
    sensor = ComplianceSensor(coord, "today")
    assert sensor.native_unit_of_measurement == PERCENTAGE
    assert sensor.state_class == SensorStateClass.MEASUREMENT
    assert sensor.device_class is None
    assert sensor.suggested_display_precision == 1
    assert sensor.entity_category == EntityCategory.DIAGNOSTIC
    assert sensor.entity_registry_enabled_default is True


def test_percent_native_value_equals_frame_percent() -> None:
    """native_value is the frame's percent (0–100), rounded 1 dp."""
    coord = _duration_coord(tracked=("heat", "auto"))
    sensor = PercentSensor(coord, "today")
    assert sensor.native_value == 66.7


def test_compliance_native_value_equals_frame_compliance() -> None:
    """native_value is the frame's compliance_percent (0–100), rounded 1 dp."""
    coord = _duration_coord(tracked=("heat", "auto"), target=("heat",))
    sensor = ComplianceSensor(coord, "today")
    assert sensor.native_value == 50.0


def test_percent_native_value_rounds_to_one_dp() -> None:
    """A drifting ratio is rounded to 1 dp so idle ticks hash-dedup (§3)."""
    result = _frame_result(percent=66.6666, compliance_percent=33.3333)
    coord = _fake_coordinator(
        mode=MODE_SPECIFIC,
        enabled_frames=["today"],
        tracked_states=["heat"],
        target_states=["heat"],
        target_threshold=80.0,
        data=TrackerData(frames={"today": result}),
    )
    assert PercentSensor(coord, "today").native_value == 66.7
    assert ComplianceSensor(coord, "today").native_value == 33.3


def test_percent_native_value_none_before_data() -> None:
    """No coordinator data → native_value is None."""
    coord = _duration_coord(result=None)
    assert PercentSensor(coord, "today").native_value is None


def test_compliance_native_value_none_before_data() -> None:
    """No coordinator data → native_value is None."""
    coord = _duration_coord(target=("heat",), result=None)
    assert ComplianceSensor(coord, "today").native_value is None


def test_percent_native_value_none_when_result_percent_none() -> None:
    """A frame whose percent is None (never expected in specific mode) → None."""
    result = _frame_result(percent=None, compliance_percent=None)
    coord = _fake_coordinator(
        mode=MODE_SPECIFIC,
        enabled_frames=["today"],
        tracked_states=["heat"],
        target_states=["heat"],
        target_threshold=80.0,
        data=TrackerData(frames={"today": result}),
    )
    assert PercentSensor(coord, "today").native_value is None
    assert ComplianceSensor(coord, "today").native_value is None


def test_percent_and_compliance_unique_ids() -> None:
    """unique_id uses the 'percent'/'compliance' metric slug, distinct from duration."""
    coord = _duration_coord(tracked=("heat",), target=("heat",))
    pct = PercentSensor(coord, "today")
    comp = ComplianceSensor(coord, "today")
    dur = DurationSensor(coord, "today")
    assert pct.unique_id == "est_entry_today_percent"
    assert comp.unique_id == "est_entry_today_compliance"
    # No collision with the duration sensor's unique_id.
    assert len({pct.unique_id, comp.unique_id, dur.unique_id}) == 3


def test_percent_and_compliance_entity_ids_pinned() -> None:
    """Pinned entity_ids carry the percent/compliance metric name slug."""
    coord = _duration_coord(tracked=("heat",), target=("heat",))
    assert PercentSensor(coord, "today").entity_id == (
        "sensor.entity_state_tracker_living_room_heat_auto"
        "_in_a_tracked_state_percent_today"
    )
    assert (
        ComplianceSensor(coord, "today").entity_id
        == "sensor.entity_state_tracker_living_room_heat_auto_compliance_today"
    )


def test_percent_and_compliance_carry_no_extra_attributes() -> None:
    """The % sensors publish their STATE only — no volatile attribute churn (§3)."""
    coord = _duration_coord(tracked=("heat",), target=("heat",))
    assert PercentSensor(coord, "today").extra_state_attributes is None
    assert ComplianceSensor(coord, "today").extra_state_attributes is None


@pytest.mark.asyncio
async def test_percent_absent_in_all_states_mode(hass) -> None:
    """ALL_STATES emits neither PercentSensor nor ComplianceSensor (§3)."""
    frames = ["today", "yesterday"]
    data = TrackerData(frames={f: _frame_result() for f in frames})
    coord = _fake_coordinator(
        mode=MODE_ALL,
        enabled_frames=frames,
        tracked_states=None,
        target_states=None,
        data=data,
        entry_id="e_all",
    )
    added = await _collect(coord, hass, "e_all")
    assert not [e for e in added if isinstance(e, (PercentSensor, ComplianceSensor))]


@pytest.mark.asyncio
async def test_disabling_frame_drops_its_percent_and_compliance(hass) -> None:
    """Disabling a frame removes its percent + compliance sensors (per-frame scope)."""
    frames = ["today"]  # yesterday/24h/7d disabled
    data = TrackerData(frames={f: _frame_result() for f in frames})
    coord = _fake_coordinator(
        mode=MODE_SPECIFIC,
        enabled_frames=frames,
        tracked_states=["heat"],
        target_states=["heat"],
        data=data,
        entry_id="e_drop",
    )
    added = await _collect(coord, hass, "e_drop")
    pct_frames = {e._frame for e in added if isinstance(e, PercentSensor)}
    comp_frames = {e._frame for e in added if isinstance(e, ComplianceSensor)}
    assert pct_frames == {"today"}
    assert comp_frames == {"today"}
    # No sensor for a disabled frame.
    assert "yesterday" not in pct_frames
    assert "yesterday" not in comp_frames


def _stub_hass_with_zone(friendly: str) -> SimpleNamespace:
    """Minimal hass whose states.async_all('zone') yields one zone."""
    zone = SimpleNamespace(entity_id="zone.z", attributes={"friendly_name": friendly})
    return SimpleNamespace(states=SimpleNamespace(async_all=lambda _dom: [zone]))


def test_breakdown_labels_resolve_real_zone_name() -> None:
    """breakdown_labels maps a lowercased key to the LIVE zone friendly name."""
    # person source → zone resolution applies; a zone named "Heat" resolves the
    # "heat" breakdown key to the zone's real friendly name (from hass, not
    # toLabel re-casing).
    coord = _breakdown_coord(entity_id="person.alice")
    sensor = BreakdownSensor(coord, "today")
    sensor.hass = _stub_hass_with_zone("Heat")
    attrs = sensor.extra_state_attributes
    assert attrs["breakdown_labels"]["heat"] == "Heat"


def test_breakdown_labels_absent_when_no_zone_match() -> None:
    """No breakdown key names a live zone → attr omitted entirely."""
    coord = _breakdown_coord(entity_id="person.alice")
    sensor = BreakdownSensor(coord, "today")
    sensor.hass = _stub_hass_with_zone("Somewhere Else")
    attrs = sensor.extra_state_attributes
    assert "breakdown_labels" not in attrs


def test_breakdown_labels_not_applied_to_non_tracker_domain() -> None:
    """A climate state that collides with a zone name is NOT rewritten.

    Only person/device_tracker report a zone name as state. A climate "heat"
    that happens to match a zone literally named "Heat" must stay a climate
    state — the zone gate prevents the mislabel.
    """
    coord = _breakdown_coord(entity_id="climate.living_room")
    sensor = BreakdownSensor(coord, "today")
    sensor.hass = _stub_hass_with_zone("Heat")
    attrs = sensor.extra_state_attributes
    assert "breakdown_labels" not in attrs


def test_breakdown_frame_label_attr_localizes_under_non_english() -> None:
    """Consumer-layer check: a BreakdownSensor under a non-English server
    language exposes a LOCALIZED frame_label attribute, while its entity_id slug
    stays English/stable. Pins both the attr localization and the id-invariance
    under a non-en language (the helper-layer tests cover frame_label_localized;
    this proves the sensor actually threads hass.config.language through)."""
    res = _frame_result()
    data = TrackerData(frames={"today": res, "12h": res}, previous_state="idle")
    coord = _fake_coordinator(
        mode=MODE_ALL,
        enabled_frames=["today", "12h"],
        tracked_states=None,
        target_states=None,
        data=data,
        language="it",
    )
    today = BreakdownSensor(coord, "today")
    custom = BreakdownSensor(coord, "12h")
    # frame_label attribute is Italian…
    assert today.extra_state_attributes["frame_label"] == "Oggi"
    assert custom.extra_state_attributes["frame_label"] == "Ultime 12 ore"
    # …but the entity_id slug stays English (locale-invariant id).
    assert today.entity_id.endswith("_today")
    assert custom.entity_id.endswith("_last_12_hours")


def test_specific_slice_resolves_against_known_states_not_the_window() -> None:
    """G-08: duration, the breakdown slice and counts resolve ``not_home`` against
    every known state, so a window holding only the zone "not home" reports 0
    for it instead of the zone's time; a separator drift still lands."""
    res = _frame_result(
        breakdown_seconds={"not home": 1800.0, "city centre": 600.0},
        breakdown_pct={"not home": 50.0, "city centre": 16.7, "unaccounted": 33.3},
        counts={"not home": 2, "city centre": 1},
        avg_duration={"not home": 900.0, "city centre": 600.0},
    )
    coord = _duration_coord(tracked=("not_home", "city_centre"), result=res)
    coord.known_states = {"not_home", "not home", "city centre"}
    sensor = DurationSensor(coord, "today")
    assert sensor.native_value == 600.0
    attrs = sensor.extra_state_attributes
    assert attrs["breakdown_seconds"] == {"not_home": 0.0, "city_centre": 600.0}
    assert attrs["counts"] == {"not_home": 0, "city_centre": 1}
