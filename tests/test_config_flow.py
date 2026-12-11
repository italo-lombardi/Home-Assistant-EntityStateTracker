"""Tests for the Entity State Tracker config + options flows — 100% line + branch."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import voluptuous as vol
from homeassistant import config_entries, data_entry_flow
from homeassistant.const import CONF_NAME, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry

from custom_components.entity_state_tracker.config_flow import (
    _SEEN_PREFILL_CAP,
    _SEEN_PREFILL_ROWS,
    EntityStateTrackerConfigFlow,
    EntityStateTrackerOptionsFlow,
    _apply_custom_add,
    _async_seen_states,
    _resolve_state,
    _resolve_states,
    _to_label,
    _zone_state_map,
)
from custom_components.entity_state_tracker.const import (
    CONF_ENABLE_COMPLIANCE,
    CONF_ENTITY,
    CONF_FRAMES,
    CONF_MIN_STATE_DURATION,
    CONF_MODE,
    CONF_STATES,
    CONF_TARGET,
    CONF_TARGET_THRESHOLD,
    DOMAIN,
    FRAMES,
    MODE_ALL,
    MODE_SPECIFIC,
)
from custom_components.entity_state_tracker.helpers import is_custom_frame

CF = "custom_components.entity_state_tracker.config_flow"
ENTITY = "climate.living_room"


# ---------------------------------------------------------------------------
# _async_seen_states — recorder prefill (the real function, not patched)
# ---------------------------------------------------------------------------


async def _run_sync(func: Any) -> Any:
    """Await helper: run the sync recorder job inline."""
    return func()


class _State:
    """Minimal state stand-in for recorder history rows."""

    def __init__(self, state: str) -> None:
        self.state = state


async def test_seen_states_current_plus_recorder(hass: HomeAssistant) -> None:
    """Current state (deduped, lowercased) merges with recorder distinct states."""
    hass.states.async_set(ENTITY, "Heat")

    def _fake_changes(*_a: Any, **_k: Any) -> dict[str, list[_State]]:
        return {ENTITY: [_State("heat"), _State("Auto"), _State("off")]}

    with (
        patch("homeassistant.components.recorder.get_instance") as mock_get_instance,
        patch(
            "homeassistant.components.recorder.history.state_changes_during_period",
            side_effect=_fake_changes,
        ),
    ):
        mock_get_instance.return_value.async_add_executor_job = _run_sync
        seen = await _async_seen_states(hass, ENTITY)

    # Real states sorted alphabetically (live folded in), deduped + lowercased.
    # The list ALWAYS ends with "unavailable" then "unknown" (in that order).
    assert seen == ["auto", "heat", "off", "unavailable", "unknown"]


async def test_seen_states_skips_unavailable_current(hass: HomeAssistant) -> None:
    """An unavailable current state is not prefilled (but still offered at tail)."""
    hass.states.async_set(ENTITY, STATE_UNAVAILABLE)

    with (
        patch("homeassistant.components.recorder.get_instance") as mock_get_instance,
        patch(
            "homeassistant.components.recorder.history.state_changes_during_period",
            return_value={ENTITY: [_State("on")]},
        ),
    ):
        mock_get_instance.return_value.async_add_executor_job = _run_sync
        seen = await _async_seen_states(hass, ENTITY)

    assert seen == ["on", "unavailable", "unknown"]


async def test_seen_states_recorder_off_degrades(hass: HomeAssistant) -> None:
    """Recorder absent → current state + the always-offered tail (no crash)."""
    hass.states.async_set(ENTITY, "cool")

    with patch(
        "homeassistant.components.recorder.get_instance",
        side_effect=KeyError("recorder"),
    ):
        seen = await _async_seen_states(hass, ENTITY)

    assert seen == ["cool", "unavailable", "unknown"]


async def test_seen_states_no_current_state(hass: HomeAssistant) -> None:
    """No current state and recorder off → only the always-offered tail."""
    with patch(
        "homeassistant.components.recorder.get_instance",
        side_effect=KeyError("recorder"),
    ):
        seen = await _async_seen_states(hass, "sensor.missing")

    assert seen == ["unavailable", "unknown"]


async def test_seen_states_dedups_unavailable_unknown_from_recorder(
    hass: HomeAssistant,
) -> None:
    """When the recorder already surfaced unavailable/unknown, the tail dedups.

    They are still forced to the END in [..., unavailable, unknown] order, not
    left wherever they first appeared in the recorder scan.
    """
    hass.states.async_set(ENTITY, "on")

    def _fake_changes(*_a: Any, **_k: Any) -> dict[str, list[_State]]:
        return {ENTITY: [_State("unknown"), _State("off"), _State("unavailable")]}

    with (
        patch("homeassistant.components.recorder.get_instance") as mock_get_instance,
        patch(
            "homeassistant.components.recorder.history.state_changes_during_period",
            side_effect=_fake_changes,
        ),
    ):
        mock_get_instance.return_value.async_add_executor_job = _run_sync
        seen = await _async_seen_states(hass, ENTITY)

    # No duplicates; real states sorted; unavailable/unknown forced to the tail.
    assert seen == ["off", "on", "unavailable", "unknown"]


async def test_seen_states_caps_recorder_derived_at_50(hass: HomeAssistant) -> None:
    """A numeric entity with >50 distinct recorder states is capped at the cap.

    The cap applies to the RECORDER-derived set only; the most-recent
    _SEEN_PREFILL_CAP distinct states are kept (recorder history arrives
    oldest-first, so the cap trims the oldest), and unavailable/unknown are added
    on TOP of the cap. So the returned list is cap + 2 long.
    """
    # No current live state, so the whole prefill is recorder-derived.
    distinct = [f"{float(i)}" for i in range(120)]  # 120 distinct numeric states

    def _fake_changes(*_a: Any, **_k: Any) -> dict[str, list[_State]]:
        # Real recorder honours descending=True (newest first) + a row limit (F-32).
        assert _k["descending"] is True and _k["limit"] == _SEEN_PREFILL_ROWS
        return {"sensor.numeric": [_State(s) for s in reversed(distinct)]}

    with (
        patch("homeassistant.components.recorder.get_instance") as mock_get_instance,
        patch(
            "homeassistant.components.recorder.history.state_changes_during_period",
            side_effect=_fake_changes,
        ),
    ):
        mock_get_instance.return_value.async_add_executor_job = _run_sync
        seen = await _async_seen_states(hass, "sensor.numeric")

    # cap recorder states + unavailable + unknown.
    assert len(seen) == _SEEN_PREFILL_CAP + 2
    # Most-recent kept (last cap distinct), THEN sorted alphabetically for display.
    assert seen[:_SEEN_PREFILL_CAP] == sorted(distinct[-_SEEN_PREFILL_CAP:])
    assert seen[-2:] == ["unavailable", "unknown"]


async def test_seen_states_cap_keeps_live_state(hass: HomeAssistant) -> None:
    """A live state survives the cap even with >cap distinct recorder states.

    The live state is pulled out BEFORE the cap so the front-trim can't drop it,
    then folded into the alphabetical display sort (it is NOT forced first). The
    live value here is NOT among the recorder states, so the cap keeps a full
    ``_SEEN_PREFILL_CAP`` recorder states alongside it → cap + live + unavailable
    + unknown.
    """
    hass.states.async_set("sensor.numeric", "live_now")
    distinct = [f"{float(i)}" for i in range(120)]  # 120 distinct numeric states

    def _fake_changes(*_a: Any, **_k: Any) -> dict[str, list[_State]]:
        # Real recorder honours descending=True (newest first) + a row limit (F-32).
        assert _k["descending"] is True and _k["limit"] == _SEEN_PREFILL_ROWS
        return {"sensor.numeric": [_State(s) for s in reversed(distinct)]}

    with (
        patch("homeassistant.components.recorder.get_instance") as mock_get_instance,
        patch(
            "homeassistant.components.recorder.history.state_changes_during_period",
            side_effect=_fake_changes,
        ),
    ):
        mock_get_instance.return_value.async_add_executor_job = _run_sync
        seen = await _async_seen_states(hass, "sensor.numeric")

    # Live state PRESENT despite >cap recorder states (survives the pre-sort cap).
    assert "live_now" in seen
    # live + cap recorder states + unavailable + unknown.
    assert len(seen) == _SEEN_PREFILL_CAP + 3
    # Real states = live folded into the most-recent cap survivors, sorted.
    assert seen[:-2] == sorted(["live_now", *distinct[-_SEEN_PREFILL_CAP:]])
    assert seen[-2:] == ["unavailable", "unknown"]


async def test_seen_states_cap_dedups_live_from_recorder(hass: HomeAssistant) -> None:
    """When the live state is also in the recorder set, it appears once.

    Excluding the live value from the recorder-derived ``distinct`` before the
    cap means the cap keeps ``_SEEN_PREFILL_CAP`` OTHER states, and the live
    state is not duplicated when folded back into the sort.
    """
    # Live "5.0" is also one of the recorder states → must not double-count.
    hass.states.async_set("sensor.numeric", "5.0")
    distinct = [f"{float(i)}" for i in range(120)]

    def _fake_changes(*_a: Any, **_k: Any) -> dict[str, list[_State]]:
        # Real recorder honours descending=True (newest first) + a row limit (F-32).
        assert _k["descending"] is True and _k["limit"] == _SEEN_PREFILL_ROWS
        return {"sensor.numeric": [_State(s) for s in reversed(distinct)]}

    with (
        patch("homeassistant.components.recorder.get_instance") as mock_get_instance,
        patch(
            "homeassistant.components.recorder.history.state_changes_during_period",
            side_effect=_fake_changes,
        ),
    ):
        mock_get_instance.return_value.async_add_executor_job = _run_sync
        seen = await _async_seen_states(hass, "sensor.numeric")

    assert seen.count("5.0") == 1
    assert seen[-2:] == ["unavailable", "unknown"]
    # live + cap recorder states + unavailable + unknown.
    assert len(seen) == _SEEN_PREFILL_CAP + 3


# ---------------------------------------------------------------------------
# Zone-aware state resolution (smart config)
# ---------------------------------------------------------------------------


async def test_seen_states_person_offers_home_not_home(hass: HomeAssistant) -> None:
    """person/device_tracker prefill always offers the home/not_home specials."""
    hass.states.async_set("person.alice", "city centre")
    with patch(
        "homeassistant.components.recorder.get_instance",
        side_effect=KeyError("recorder"),
    ):
        seen = await _async_seen_states(hass, "person.alice")
    # home + not_home offered (not in history), before the unavailable/unknown tail.
    assert "home" in seen
    assert "not_home" in seen
    assert seen[-2:] == [STATE_UNAVAILABLE, "unknown"]


async def test_seen_states_non_person_no_specials(hass: HomeAssistant) -> None:
    """A climate entity gets no home/not_home specials (no zone semantics)."""
    hass.states.async_set("climate.lr", "heat")
    with patch(
        "homeassistant.components.recorder.get_instance",
        side_effect=KeyError("recorder"),
    ):
        seen = await _async_seen_states(hass, "climate.lr")
    assert "not_home" not in seen
    assert "home" not in seen


def test_zone_state_map_friendly_id_and_object(hass: HomeAssistant) -> None:
    """Zone map keys on friendly name, entity_id, and object_id → emitted state."""
    hass.states.async_set(
        "zone.dublin_city_center_usc",
        "zoning",
        {"friendly_name": "Dublin City Center (USC)"},
    )
    hass.states.async_set("zone.home", "zoning", {"friendly_name": "Home"})
    m = _zone_state_map(hass)
    # Keys are canonicalised (normalize_state folds _→space, lowercases). All three
    # references resolve to the zone's friendly name (canonicalised).
    assert m["dublin city center (usc)"] == "dublin city center (usc)"
    assert m["zone.dublin city center usc"] == "dublin city center (usc)"
    # object_id normalised ("dublin_city_center_usc" → "dublin city center usc").
    assert m["dublin city center usc"] == "dublin city center (usc)"
    # zone.home special-cases to the "home" literal, not its friendly name "Home".
    assert m["home"] == "home"
    assert m["zone.home"] == "home"


def test_resolve_state_prefers_seen_over_zone(hass: HomeAssistant) -> None:
    """A real recorded state wins over a zone-name resolution (ground truth)."""
    seen = ["city centre"]
    zone_map = {"city centre": "city centre (zone label)"}
    # The recorded separator variant wins.
    assert _resolve_state("city_centre", seen, zone_map) == "city centre"


def test_resolve_state_falls_to_zone_then_canonical() -> None:
    """Unseen value resolves via zone map; else canonical form."""
    zone_map = {"dublin city center (usc)": "dublin city center (usc)"}
    # Typed with different case/separator, not in seen → zone resolution.
    assert (
        _resolve_state("Dublin_City_Center (USC)", [], zone_map)
        == "dublin city center (usc)"
    )
    # Nothing matches → canonical form of the typed value (Layer 2 covers later).
    assert _resolve_state("Somewhere New", [], {}) == "somewhere new"


def test_resolve_states_zone_gated_on_domain(hass: HomeAssistant) -> None:
    """Zone resolution runs for person/device_tracker only; dedups resolved."""
    hass.states.async_set("zone.office", "zoning", {"friendly_name": "The Office"})
    # person: typed zone name resolves to the zone friendly name.
    assert _resolve_states(hass, "person.bob", ["The_Office"], []) == ["the office"]
    # climate: no zone resolution — canonical form only, zone ignored.
    assert _resolve_states(hass, "climate.x", ["The_Office"], []) == ["the office"]
    # dedup: two inputs resolving to the same real state collapse to one.
    assert _resolve_states(hass, "person.bob", ["The Office", "the_office"], []) == [
        "the office"
    ]


def _patch_seen(states: list[str] | None = None) -> Any:
    """Patch state prefill so flow tests never touch the recorder."""
    return patch(
        f"{CF}._async_seen_states",
        return_value=states if states is not None else ["heat", "auto", "off"],
    )


async def _start_to_mode(
    hass: HomeAssistant, entity: str = ENTITY, name: str | None = None
) -> str:
    """Drive user → mode; return the mode-step flow id.

    ``name`` (when not None) is submitted in the optional step-1 name field.
    """
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is data_entry_flow.FlowResultType.FORM
    assert result["step_id"] == "user"

    user_input: dict[str, Any] = {CONF_ENTITY: entity}
    if name is not None:
        user_input[CONF_NAME] = name
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input
    )
    assert result["type"] is data_entry_flow.FlowResultType.MENU
    assert result["step_id"] == "mode"
    assert set(result["menu_options"]) == {MODE_SPECIFIC, MODE_ALL}
    return result["flow_id"]


def _frames_input(*enabled: str, **extra: Any) -> dict[str, Any]:
    """Frames-step submission: enabled frames True + optional tail overrides."""
    payload: dict[str, Any] = {frame: frame in enabled for frame in FRAMES}
    payload.setdefault(CONF_MIN_STATE_DURATION, 0)
    payload.update(extra)
    return payload


# ---------------------------------------------------------------------------
# Specific-states leg
# ---------------------------------------------------------------------------


async def test_specific_no_compliance_creates_entry(hass: HomeAssistant) -> None:
    """Specific leg without compliance produces a frame-flag-dict entry."""
    flow_id = await _start_to_mode(hass)

    with _patch_seen():
        result = await hass.config_entries.flow.async_configure(
            flow_id, {"next_step_id": MODE_SPECIFIC}
        )
    assert result["step_id"] == "specific"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_STATES: ["Heat", "auto"], CONF_ENABLE_COMPLIANCE: False},
    )
    assert result["step_id"] == "frames"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        _frames_input("today", "24h", **{CONF_MIN_STATE_DURATION: 30}),
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    assert result["title"] == "Living Room (Specific States)"
    data = result["data"]
    assert data[CONF_ENTITY] == ENTITY
    assert data[CONF_MODE] == MODE_SPECIFIC
    assert data[CONF_STATES] == ["heat", "auto"]  # lowercased, deduped
    # Frames stored as a {frame: bool} dict, only today+24h on.
    assert data[CONF_FRAMES]["today"] is True
    assert data[CONF_FRAMES]["24h"] is True
    assert data[CONF_FRAMES]["7d"] is False
    assert set(data[CONF_FRAMES]) == set(FRAMES)
    assert data[CONF_MIN_STATE_DURATION] == 30
    assert CONF_ENABLE_COMPLIANCE not in data  # no compliance configured
    # Transient _-keys stripped.
    assert not any(k.startswith("_") for k in data)
    # No derived unique_id — entries rely on their auto-generated entry_id.
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert entry.unique_id is None


async def test_specific_snaps_typed_state_to_recorded(hass: HomeAssistant) -> None:
    """A typed underscore state is stored as the recorded spaced state."""
    flow_id = await _start_to_mode(hass, entity="person.alex")
    # Recorder has the real spaced state; user types the underscore variant.
    with _patch_seen(["city centre", "gym"]):
        result = await hass.config_entries.flow.async_configure(
            flow_id, {"next_step_id": MODE_SPECIFIC}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_STATES: ["city_centre", "gym"],
                CONF_ENABLE_COMPLIANCE: False,
            },
        )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _frames_input("today")
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    # Stored as the recorded spaced name, NOT the typed underscore form.
    assert result["data"][CONF_STATES] == ["city centre", "gym"]


async def test_specific_resolves_typed_zone_name(hass: HomeAssistant) -> None:
    """A typed zone the entity never visited resolves to the zone's emitted state."""
    hass.states.async_set(
        "zone.dublin_city_center_usc",
        "zoning",
        {"friendly_name": "Dublin City Center (USC)"},
    )
    flow_id = await _start_to_mode(hass, entity="person.alice")
    # Entity has only visited "gym"; user types a zone name not yet in history.
    with _patch_seen(["gym"]):
        result = await hass.config_entries.flow.async_configure(
            flow_id, {"next_step_id": MODE_SPECIFIC}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_STATES: ["Dublin_City_Center (USC)", "gym"],
                CONF_ENABLE_COMPLIANCE: False,
            },
        )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _frames_input("today")
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    # Resolved to the zone's emitted (friendly-name) state, canonicalised.
    assert result["data"][CONF_STATES] == ["dublin city center (usc)", "gym"]


async def test_specific_empty_states_error(hass: HomeAssistant) -> None:
    """Selecting no states re-shows the specific step with an error."""
    flow_id = await _start_to_mode(hass)
    with _patch_seen():
        result = await hass.config_entries.flow.async_configure(
            flow_id, {"next_step_id": MODE_SPECIFIC}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_STATES: [], CONF_ENABLE_COMPLIANCE: False}
        )
    assert result["step_id"] == "specific"
    assert result["errors"] == {CONF_STATES: "no_states_selected"}


async def test_custom_name_sets_title_only(hass: HomeAssistant) -> None:
    """A custom step-1 name becomes the entry title but is not persisted to data.

    The name never touches entry data or the (absent) unique_id.
    """
    flow_id = await _start_to_mode(hass, name="My Heater")

    with _patch_seen():
        result = await hass.config_entries.flow.async_configure(
            flow_id, {"next_step_id": MODE_SPECIFIC}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_STATES: ["heat", "auto"], CONF_ENABLE_COMPLIANCE: False},
        )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _frames_input("today")
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    # Custom name is the title, overriding the "Living Room" derived fallback.
    assert result["title"] == "My Heater"
    # Name is transient — only the title carries it; never lands in entry.data.
    assert CONF_NAME not in result["data"]
    assert "name" not in result["data"]
    assert not any(k.startswith("_") for k in result["data"])
    # No unique_id is set on the entry regardless of the custom name.
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert entry.unique_id is None


async def test_blank_name_falls_back_to_derived_title(hass: HomeAssistant) -> None:
    """A whitespace-only name is treated as unset → derived title fallback.

    All-states mode → the fallback carries the "All States" mode suffix.
    """
    flow_id = await _start_to_mode(hass, name="  ")

    result = await hass.config_entries.flow.async_configure(
        flow_id, {"next_step_id": MODE_ALL}
    )
    assert result["step_id"] == "frames"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _frames_input("today")
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    # Blank name stripped to empty → falls back to prettified entity + mode.
    assert result["title"] == "Living Room (All States)"
    assert CONF_NAME not in result["data"]


async def test_specific_with_compliance_and_threshold(hass: HomeAssistant) -> None:
    """Compliance leg with a threshold writes target + threshold + flag."""
    flow_id = await _start_to_mode(hass)
    with _patch_seen():
        result = await hass.config_entries.flow.async_configure(
            flow_id, {"next_step_id": MODE_SPECIFIC}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_STATES: ["heat", "auto"], CONF_ENABLE_COMPLIANCE: True},
        )
    assert result["step_id"] == "compliance"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_TARGET: ["Heat"], CONF_TARGET_THRESHOLD: 80}
    )
    assert result["step_id"] == "frames"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _frames_input("today")
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    data = result["data"]
    assert data[CONF_ENABLE_COMPLIANCE] is True
    assert data[CONF_TARGET] == ["heat"]  # lowercased
    assert data[CONF_TARGET_THRESHOLD] == 80


async def test_compliance_target_offers_seen_union(hass: HomeAssistant) -> None:
    """The compliance target selector offers the full seen-states union.

    Tracked states are unioned with the seen-states list (which may add states
    the tracker doesn't cover, plus ``unknown``) so the target can be ANY state,
    not just a subset of the tracked set. Order: tracked first, then seen.
    """
    flow_id = await _start_to_mode(hass)
    # Track only "heat"; seen-states additionally surfaces "off" and "unknown".
    with _patch_seen(["heat", "off", "unknown"]):
        result = await hass.config_entries.flow.async_configure(
            flow_id, {"next_step_id": MODE_SPECIFIC}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_STATES: ["heat"], CONF_ENABLE_COMPLIANCE: True},
        )
    assert result["step_id"] == "compliance"

    schema = result["data_schema"].schema
    target_key = next(k for k in schema if str(k.schema) == CONF_TARGET)
    options = schema[target_key].config["options"]
    # Union of tracked (["heat"]) + seen (["heat", "off", "unknown"]), deduped.
    assert options == [
        {"value": "heat", "label": "Heat"},
        {"value": "off", "label": "Off"},
        {"value": "unknown", "label": "Unknown"},
    ]
    # Prefilled default is the tracked set only.
    assert target_key.default() == ["heat"]


async def test_compliance_non_tracked_target_lands_in_entry(
    hass: HomeAssistant,
) -> None:
    """A NON-tracked state can be chosen as the compliance target.

    Track ``on`` but score compliance on ``off`` — the target is independent of
    the tracked set and must land verbatim in the created entry's data.
    """
    flow_id = await _start_to_mode(hass)
    with _patch_seen(["on", "off", "unknown"]):
        result = await hass.config_entries.flow.async_configure(
            flow_id, {"next_step_id": MODE_SPECIFIC}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_STATES: ["on"], CONF_ENABLE_COMPLIANCE: True},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_TARGET: ["off"]}
        )
    assert result["step_id"] == "frames"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _frames_input("today")
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    data = result["data"]
    assert data[CONF_STATES] == ["on"]  # tracked
    assert data[CONF_ENABLE_COMPLIANCE] is True
    assert data[CONF_TARGET] == ["off"]  # non-tracked target, independent


async def test_compliance_without_threshold(hass: HomeAssistant) -> None:
    """Compliance target with no threshold omits the threshold key."""
    flow_id = await _start_to_mode(hass)
    with _patch_seen():
        result = await hass.config_entries.flow.async_configure(
            flow_id, {"next_step_id": MODE_SPECIFIC}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_STATES: ["heat"], CONF_ENABLE_COMPLIANCE: True},
        )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_TARGET: ["heat"]}
    )
    assert result["step_id"] == "frames"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _frames_input("today")
    )
    data = result["data"]
    assert data[CONF_ENABLE_COMPLIANCE] is True
    assert data[CONF_TARGET] == ["heat"]
    assert CONF_TARGET_THRESHOLD not in data


async def test_compliance_empty_target_error(hass: HomeAssistant) -> None:
    """Empty target re-shows the compliance step with an error."""
    flow_id = await _start_to_mode(hass)
    with _patch_seen():
        result = await hass.config_entries.flow.async_configure(
            flow_id, {"next_step_id": MODE_SPECIFIC}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_STATES: ["heat"], CONF_ENABLE_COMPLIANCE: True},
        )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_TARGET: []}
    )
    assert result["step_id"] == "compliance"
    assert result["errors"] == {CONF_TARGET: "no_target_selected"}


# ---------------------------------------------------------------------------
# All-states leg
# ---------------------------------------------------------------------------


async def test_all_states_leg_creates_entry(hass: HomeAssistant) -> None:
    """All-states leg skips state pick + compliance and goes straight to frames."""
    flow_id = await _start_to_mode(hass)
    result = await hass.config_entries.flow.async_configure(
        flow_id, {"next_step_id": MODE_ALL}
    )
    assert result["step_id"] == "frames"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _frames_input("today", "7d")
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    data = result["data"]
    assert data[CONF_MODE] == MODE_ALL
    assert CONF_STATES not in data
    assert CONF_ENABLE_COMPLIANCE not in data
    assert data[CONF_FRAMES]["7d"] is True
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    # No derived unique_id on an all-states entry either.
    assert entry.unique_id is None


async def test_frames_none_selected_error(hass: HomeAssistant) -> None:
    """Enabling zero frames re-shows the frames step with a base error."""
    flow_id = await _start_to_mode(hass)
    result = await hass.config_entries.flow.async_configure(
        flow_id, {"next_step_id": MODE_ALL}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        _frames_input(),  # all frames False
    )
    assert result["step_id"] == "frames"
    assert result["errors"] == {"base": "no_frames_selected"}


async def test_duplicate_entities_allowed(hass: HomeAssistant) -> None:
    """Two identical trackers on the same entity both create — no abort.

    Same entity + same mode + same states + blank name: the duplicate/unique_id
    guard is gone, so each reaches CREATE_ENTRY and both entries coexist.
    """

    async def _create_one() -> Any:
        flow_id = await _start_to_mode(hass)
        with _patch_seen():
            result = await hass.config_entries.flow.async_configure(
                flow_id, {"next_step_id": MODE_SPECIFIC}
            )
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                {CONF_STATES: ["heat", "auto"], CONF_ENABLE_COMPLIANCE: False},
            )
        return await hass.config_entries.flow.async_configure(
            result["flow_id"], _frames_input("today")
        )

    first = await _create_one()
    second = await _create_one()

    assert first["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    assert second["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    # Both live side by side; neither has a derived unique_id.
    entries = hass.config_entries.async_entries(DOMAIN)
    assert len(entries) == 2
    assert all(e.unique_id is None for e in entries)


# ---------------------------------------------------------------------------
# OptionsFlow
# ---------------------------------------------------------------------------


def _entry(**overrides: Any) -> MockConfigEntry:
    """Build a specific-mode entry with frames stored as a {frame: bool} dict."""
    data: dict[str, Any] = {
        CONF_ENTITY: ENTITY,
        CONF_MODE: MODE_SPECIFIC,
        CONF_STATES: ["heat", "auto"],
        CONF_FRAMES: {frame: frame in ("today", "24h") for frame in FRAMES},
        CONF_MIN_STATE_DURATION: 5,
    }
    data.update(overrides)
    return MockConfigEntry(domain=DOMAIN, data=data, unique_id="opt_test")


def _all_states_entry() -> MockConfigEntry:
    """Build an all-states entry (no states, no compliance)."""
    return MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_ENTITY: "binary_sensor.front_door",
            CONF_MODE: MODE_ALL,
            CONF_FRAMES: {frame: frame == "today" for frame in FRAMES},
            CONF_MIN_STATE_DURATION: 0,
        },
        unique_id="opt_all",
    )


async def test_options_no_compliance_edit(hass: HomeAssistant) -> None:
    """Without compliance, options edits only frames + tail (no target field)."""
    entry = _entry()
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["step_id"] == "init"
    keys = {str(k.schema) for k in result["data_schema"].schema}
    assert CONF_TARGET not in keys
    assert CONF_MIN_STATE_DURATION in keys
    # notify_on_new_state was removed as an option (forced on) — never in the schema.
    assert "notify_on_new_state" not in keys

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        _frames_input(
            "today",
            "7d",
            **{CONF_MIN_STATE_DURATION: 30, CONF_STATES: ["heat", "auto"]},
        ),
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    opts = result["data"]
    assert opts[CONF_FRAMES]["7d"] is True
    assert opts[CONF_FRAMES]["24h"] is False
    assert opts[CONF_MIN_STATE_DURATION] == 30
    assert CONF_TARGET not in opts


async def test_options_all_states_no_compliance_fields(hass: HomeAssistant) -> None:
    """An all-states entry never exposes compliance fields and saves cleanly."""
    entry = _all_states_entry()
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    keys = {str(k.schema) for k in result["data_schema"].schema}
    assert CONF_TARGET not in keys
    assert CONF_TARGET_THRESHOLD not in keys

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _frames_input("today")
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_FRAMES]["today"] is True
    assert CONF_TARGET not in result["data"]


async def test_options_no_frames_error(hass: HomeAssistant) -> None:
    """Options submit with no frames re-shows init with a base error."""
    entry = _entry()
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        _frames_input(**{CONF_STATES: ["heat"]}),  # all frames False; states OK
    )
    assert result["step_id"] == "init"
    assert result["errors"] == {"base": "no_frames_selected"}


async def test_options_compliance_fields_and_edit(hass: HomeAssistant) -> None:
    """With compliance enabled, target + threshold appear and are editable.

    The saved target (``off``) is not in the tracked set (``heat``/``auto``) yet
    must be a selectable option: the selector offers the union of tracked states
    and the currently-saved target, so a non-tracked target stays re-selectable.
    """
    entry = _entry(
        **{
            CONF_ENABLE_COMPLIANCE: True,
            CONF_TARGET: ["off"],
            CONF_TARGET_THRESHOLD: 80,
        }
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    schema = result["data_schema"].schema
    keys = {str(k.schema) for k in schema}
    assert CONF_TARGET in keys
    assert CONF_TARGET_THRESHOLD in keys
    # Selector offers tracked (heat, auto) unioned with the saved target (off).
    target_key = next(k for k in schema if str(k.schema) == CONF_TARGET)
    assert schema[target_key].config["options"] == [
        {"value": "heat", "label": "Heat"},
        {"value": "auto", "label": "Auto"},
        {"value": "off", "label": "Off"},
    ]

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        _frames_input(
            "today",
            **{
                CONF_TARGET: ["Auto"],
                CONF_TARGET_THRESHOLD: 90,
                CONF_STATES: ["heat", "auto"],
            },
        ),
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_TARGET] == ["auto"]  # lowercased
    assert result["data"][CONF_TARGET_THRESHOLD] == 90


async def test_options_compliance_no_threshold_default(hass: HomeAssistant) -> None:
    """Compliance entry without a stored threshold still renders + saves."""
    entry = _entry(**{CONF_ENABLE_COMPLIANCE: True, CONF_TARGET: ["heat"]})
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    keys = {str(k.schema) for k in result["data_schema"].schema}
    assert CONF_TARGET_THRESHOLD in keys

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        _frames_input("today", **{CONF_TARGET: ["heat"], CONF_STATES: ["heat"]}),
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_TARGET] == ["heat"]
    assert result["data"][CONF_TARGET_THRESHOLD] is None


async def test_options_clear_stored_threshold(hass: HomeAssistant) -> None:
    """F-08: a threshold stored at create time (entry.data) can be cleared in
    options — the saved None overrides data in the {**data, **options} merge,
    and the field is a suggestion, not a default voluptuous re-injects."""
    entry = _entry(
        **{
            CONF_ENABLE_COMPLIANCE: True,
            CONF_TARGET: ["heat"],
            CONF_TARGET_THRESHOLD: 80,
        }
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    key = next(
        k
        for k in result["data_schema"].schema
        if str(k.schema) == CONF_TARGET_THRESHOLD
    )
    assert key.description == {"suggested_value": 80}
    assert key.default is vol.UNDEFINED
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        _frames_input("today", **{CONF_TARGET: ["heat"], CONF_STATES: ["heat"]}),
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    merged = {**entry.data, **entry.options}
    assert merged[CONF_TARGET_THRESHOLD] is None


async def test_states_resolving_to_nothing_are_rejected(hass: HomeAssistant) -> None:
    """F-30: '___' survives strip() but resolves to no state — reject it in the
    options flow instead of saving an empty tracked set."""
    entry = _entry(**{CONF_ENABLE_COMPLIANCE: True, CONF_TARGET: ["heat"]})
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        _frames_input("today", **{CONF_TARGET: ["___"], CONF_STATES: ["___"]}),
    )
    assert result["step_id"] == "init"
    assert result["errors"] == {
        CONF_STATES: "no_states_selected",
        CONF_TARGET: "no_target_selected",
    }


async def test_options_error_rerender_keeps_user_edits(hass: HomeAssistant) -> None:
    """P-10: after a validation error the form is re-shown with what the user
    typed (suggested values), not the stored values."""
    entry = _entry(**{CONF_ENABLE_COMPLIANCE: True, CONF_TARGET: ["heat"]})
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        _frames_input("today", **{CONF_TARGET: [], CONF_STATES: ["heat", "cool"]}),
    )
    assert result["errors"] == {CONF_TARGET: "no_target_selected"}
    key = next(k for k in result["data_schema"].schema if str(k.schema) == CONF_STATES)
    assert key.description["suggested_value"] == ["heat", "cool"]


async def test_options_error_rerender_keeps_cleared_threshold(
    hass: HomeAssistant,
) -> None:
    """F-08 on the error path: a cleared threshold is an absent key, so the
    re-render must suggest None, not resurrect the stored 80."""
    entry = _entry(
        **{
            CONF_ENABLE_COMPLIANCE: True,
            CONF_TARGET: ["heat"],
            CONF_TARGET_THRESHOLD: 80,
        }
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        _frames_input("today", **{CONF_TARGET: [], CONF_STATES: ["heat"]}),
    )
    assert result["errors"] == {CONF_TARGET: "no_target_selected"}
    key = next(
        k
        for k in result["data_schema"].schema
        if str(k.schema) == CONF_TARGET_THRESHOLD
    )
    assert key.description == {"suggested_value": None}


async def test_options_compliance_empty_target_error(hass: HomeAssistant) -> None:
    """Empty target in options re-shows init with an error."""
    entry = _entry(**{CONF_ENABLE_COMPLIANCE: True, CONF_TARGET: ["heat"]})
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        _frames_input("today", **{CONF_TARGET: [], CONF_STATES: ["heat"]}),
    )
    assert result["step_id"] == "init"
    assert result["errors"] == {CONF_TARGET: "no_target_selected"}


async def test_options_no_frames_and_no_target_both_error(
    hass: HomeAssistant,
) -> None:
    """No frames AND no target report both errors together."""
    entry = _entry(**{CONF_ENABLE_COMPLIANCE: True, CONF_TARGET: ["heat"]})
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        _frames_input(
            **{CONF_TARGET: [], CONF_STATES: ["heat"]}
        ),  # no frames, no target
    )
    assert result["step_id"] == "init"
    assert result["errors"]["base"] == "no_frames_selected"
    assert result["errors"][CONF_TARGET] == "no_target_selected"


async def test_options_states_field_present(hass: HomeAssistant) -> None:
    """Specific-mode options expose the tracked-states field, prefilled + editable."""
    entry = _entry()
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    schema = result["data_schema"].schema
    states_key = next(k for k in schema if str(k.schema) == CONF_STATES)
    # Offers the current tracked set as default + options (custom_value adds more).
    assert states_key.default() == ["heat", "auto"]
    assert schema[states_key].config["options"] == [
        {"value": "heat", "label": "Heat"},
        {"value": "auto", "label": "Auto"},
    ]


async def test_options_edit_tracked_states(hass: HomeAssistant) -> None:
    """Editing tracked states round-trips lowercased + deduped into options."""
    entry = _entry()
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        _frames_input("today", **{CONF_STATES: ["Heat", "cool", "cool"]}),
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_STATES] == ["heat", "cool"]


async def test_options_empty_states_error(hass: HomeAssistant) -> None:
    """Clearing every tracked state re-shows init with a states error."""
    entry = _entry()
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _frames_input("today", **{CONF_STATES: []})
    )
    assert result["step_id"] == "init"
    assert result["errors"] == {CONF_STATES: "no_states_selected"}


async def test_options_all_states_no_states_field(hass: HomeAssistant) -> None:
    """An all-states entry never exposes the tracked-states field."""
    entry = _all_states_entry()
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    keys = {str(k.schema) for k in result["data_schema"].schema}
    assert CONF_STATES not in keys


async def test_get_options_flow_returns_handler() -> None:
    """The static accessor returns an options-flow instance."""
    handler = EntityStateTrackerConfigFlow.async_get_options_flow(_entry())
    assert isinstance(handler, EntityStateTrackerOptionsFlow)


def test_to_label_uses_real_zone_name_not_recased_key() -> None:
    """A key matching a live zone shows the zone's real friendly name."""
    from custom_components.entity_state_tracker.helpers import zone_label_map

    zones = zone_label_map(["Zone One (Suffix)"])
    # The stored key is lowercased; title-casing it would yield "(suffix)".
    assert _to_label("zone one (suffix)", zones) == "Zone One (Suffix)"
    # No zone map (or no match) → the original title-case behaviour.
    assert _to_label("not_home") == "Not Home"
    assert _to_label("cleaning", zones) == "Cleaning"


# ---------------------------------------------------------------------------
# Custom rolling frames (#61) — gated looping sub-step
# ---------------------------------------------------------------------------


def _cf(
    magnitude: int = 0, unit: str = "h", add_another: bool = False
) -> dict[str, Any]:
    """One iteration of the custom_frame loop step."""
    return {
        "custom_magnitude": magnitude,
        "custom_unit": unit,
        "add_another": add_another,
    }


async def _to_custom_loop(hass: HomeAssistant, *predefined: str):
    """Create-flow: reach the frames step (all-states) then enter the custom
    loop by ticking add_custom_frames. Returns the flow result at custom_frame."""
    flow_id = await _start_to_mode(hass)
    result = await hass.config_entries.flow.async_configure(
        flow_id, {"next_step_id": MODE_ALL}
    )
    assert result["step_id"] == "frames"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        _frames_input(*predefined, add_custom_frames=True),
    )
    assert result["step_id"] == "custom_frame", result
    return result


async def test_frames_no_custom_toggle_creates_directly(hass: HomeAssistant) -> None:
    """add_custom_frames OFF → the frames step creates the entry, no loop."""
    flow_id = await _start_to_mode(hass)
    result = await hass.config_entries.flow.async_configure(
        flow_id, {"next_step_id": MODE_ALL}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _frames_input("today")
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_FRAMES]["today"] is True


async def test_custom_loop_add_one(hass: HomeAssistant) -> None:
    """Enter the loop, add 12h, finish (add_another off)."""
    result = await _to_custom_loop(hass, "today")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _cf(12, "h", add_another=False)
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    frames = result["data"][CONF_FRAMES]
    assert frames["today"] is True
    assert frames["12h"] is True


async def test_custom_loop_add_multiple(hass: HomeAssistant) -> None:
    """add_another chains several custom frames in one session, then an empty
    submit ends the loop."""
    result = await _to_custom_loop(hass, "today")
    # 12h, add another
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _cf(12, "h", add_another=True)
    )
    assert result["step_id"] == "custom_frame"
    # 3d, add another
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _cf(3, "d", add_another=True)
    )
    assert result["step_id"] == "custom_frame"
    # empty submit ends the loop (even though add_another defaults off)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], _cf(0))
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    frames = result["data"][CONF_FRAMES]
    assert frames["12h"] is True
    assert frames["3d"] is True


async def test_custom_loop_empty_first_submit_aborts(hass: HomeAssistant) -> None:
    """Toggling the loop on but submitting empty on the first screen adds no
    custom frame — the predefined frames still create the entry."""
    result = await _to_custom_loop(hass, "today")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], _cf(0))
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    frames = result["data"][CONF_FRAMES]
    assert frames["today"] is True
    assert not any(is_custom_frame(k) and v for k, v in frames.items())


async def test_custom_loop_empty_first_no_predefined_errors(
    hass: HomeAssistant,
) -> None:
    """Loop on, no predefined, empty submit → no_frames_selected (nothing on)."""
    result = await _to_custom_loop(hass)  # no predefined
    result = await hass.config_entries.flow.async_configure(result["flow_id"], _cf(0))
    assert result["step_id"] == "custom_frame"
    assert result["errors"] == {"base": "no_frames_selected"}


async def test_custom_loop_out_of_range_reshows(hass: HomeAssistant) -> None:
    """An out-of-range magnitude re-shows the loop step with the error."""
    result = await _to_custom_loop(hass, "today")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        _cf(366, "d"),  # > 365-day ceiling
    )
    assert result["step_id"] == "custom_frame"
    assert result["errors"] == {"custom_magnitude": "invalid_custom_frame"}


async def test_custom_loop_collision_folds_into_predefined(
    hass: HomeAssistant,
) -> None:
    """Entering a predefined duration (24h) in the loop enables that predefined
    frame, no duplicate custom key."""
    result = await _to_custom_loop(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        _cf(24, "h"),  # == predefined 24h
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    frames = result["data"][CONF_FRAMES]
    assert frames["24h"] is True
    assert set(frames) == set(FRAMES)  # no stray custom key


# --- options flow: same gate → loop ---


async def _options_to_custom_loop(hass: HomeAssistant, entry: MockConfigEntry):
    """Options-flow: reach init, tick add_custom_frames, land on custom_frame."""
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        _frames_input(
            "today", add_custom_frames=True, **{CONF_STATES: ["heat", "auto"]}
        ),
    )
    assert result["step_id"] == "custom_frame", result
    return result


async def test_options_custom_loop_accumulates(hass: HomeAssistant) -> None:
    """Options loop: adding a 2nd custom keeps the pre-existing 1st."""
    entry = _entry(**{CONF_FRAMES: {**{f: f == "today" for f in FRAMES}, "12h": True}})
    entry.add_to_hass(hass)
    result = await _options_to_custom_loop(hass, entry)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _cf(3, "d")
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    frames = result["data"][CONF_FRAMES]
    assert frames["12h"] is True  # carried forward
    assert frames["3d"] is True


async def test_options_remove_custom_on_frames_step(hass: HomeAssistant) -> None:
    """Remove stays on the frames/init step (independent of the add loop)."""
    entry = _entry(**{CONF_FRAMES: {**{f: f == "today" for f in FRAMES}, "12h": True}})
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        _frames_input(
            "today",
            remove_custom_frames=["12h"],
            **{CONF_STATES: ["heat", "auto"]},
        ),
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    assert "12h" not in result["data"][CONF_FRAMES]


async def test_options_drifted_custom_key_survives_and_is_removable(
    hass: HomeAssistant,
) -> None:
    """An out-of-bounds stored custom key stays visible + removable (uses
    `k not in FRAMES`, not is_custom_frame). Revert to is_custom_frame fails this."""
    entry = _entry(**{CONF_FRAMES: {**{f: f == "today" for f in FRAMES}, "500w": True}})
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    schema_keys = {str(k.schema) for k in result["data_schema"].schema}
    assert "remove_custom_frames" in schema_keys
    # No-op save carries it forward.
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        _frames_input("today", **{CONF_STATES: ["heat", "auto"]}),
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_FRAMES]["500w"] is True
    # And is removable.
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        _frames_input(
            "today", remove_custom_frames=["500w"], **{CONF_STATES: ["heat", "auto"]}
        ),
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    assert "500w" not in result["data"][CONF_FRAMES]


async def test_options_custom_loop_out_of_range_reshows(hass: HomeAssistant) -> None:
    """Options loop: out-of-range magnitude re-shows with the error."""
    entry = _entry()
    entry.add_to_hass(hass)
    result = await _options_to_custom_loop(hass, entry)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        _cf(400, "w"),  # ≫ 365-day ceiling
    )
    assert result["step_id"] == "custom_frame"
    assert result["errors"] == {"custom_magnitude": "invalid_custom_frame"}


async def test_options_custom_loop_add_another_chains(hass: HomeAssistant) -> None:
    """Options loop: add_another re-shows the step, then finish."""
    entry = _entry()
    entry.add_to_hass(hass)
    result = await _options_to_custom_loop(hass, entry)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _cf(12, "h", add_another=True)
    )
    assert result["step_id"] == "custom_frame"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _cf(3, "d", add_another=False)
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    frames = result["data"][CONF_FRAMES]
    assert frames["12h"] is True and frames["3d"] is True


async def test_options_custom_loop_empty_no_frames_errors(hass: HomeAssistant) -> None:
    """Options loop: all predefined off + empty submit → no_frames_selected."""
    entry = _entry(**{CONF_FRAMES: {f: False for f in FRAMES}})
    entry.add_to_hass(hass)
    # init: nothing predefined on, tick add_custom_frames
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        _frames_input(add_custom_frames=True, **{CONF_STATES: ["heat", "auto"]}),
    )
    assert result["step_id"] == "custom_frame"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _cf(0)
    )
    assert result["step_id"] == "custom_frame"
    assert result["errors"] == {"base": "no_frames_selected"}


async def test_custom_loop_empty_with_add_another_still_ends(
    hass: HomeAssistant,
) -> None:
    """Empty amount ends the loop even when add_another is TICKED (empty always
    wins — no infinite loop). Pins the terminator: a mutant making empty a
    no-op fall-through (loops forever on empty+add_another) passes every other
    test but FAILS this one."""
    result = await _to_custom_loop(hass, "today")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _cf(0, add_another=True)
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_FRAMES]["today"] is True


async def test_custom_loop_invalid_after_valid_add_keeps_prior(
    hass: HomeAssistant,
) -> None:
    """An out-of-range submit AFTER a valid add re-shows the error but KEEPS the
    earlier frame (error path returns before mutating flags)."""
    result = await _to_custom_loop(hass, "today")
    # Add 12h, loop.
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _cf(12, "h", add_another=True)
    )
    assert result["step_id"] == "custom_frame"
    # Over-cap submit → error re-show; 12h must survive.
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _cf(366, "d", add_another=True)
    )
    assert result["step_id"] == "custom_frame"
    assert result["errors"] == {"custom_magnitude": "invalid_custom_frame"}
    # Finish (empty) — the 12h added before the error is still there.
    result = await hass.config_entries.flow.async_configure(result["flow_id"], _cf(0))
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_FRAMES]["12h"] is True


async def test_equivalent_durations_kept_distinct_by_design(
    hass: HomeAssistant,
) -> None:
    """A custom duration folds into a predefined frame ONLY on exact-key (string)
    match — NOT on equal seconds. A typed "24h" IS the built-in and folds; a
    deliberately-typed "1440m" (also 86400s) is KEPT as a distinct custom frame
    because choosing minutes is intent to respect. Likewise two custom frames of
    equal duration in different units (60m / 1h) coexist. This pins the product
    decision so no future change collapses them to seconds — a mutant that folds
    by seconds would FAIL here."""
    result = await _to_custom_loop(hass)
    # 1440m == 24h in seconds, but typed as minutes → stays custom, does NOT fold.
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _cf(1440, "m", add_another=True)
    )
    # 60m and 1h are both 3600s — kept as two distinct custom frames.
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _cf(60, "m", add_another=True)
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _cf(1, "h", add_another=False)
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    frames = result["data"][CONF_FRAMES]
    assert frames["1440m"] is True  # NOT folded into 24h
    assert "24h" not in frames or frames["24h"] is False  # 24h built-in untouched
    assert frames["60m"] is True and frames["1h"] is True  # both kept, distinct


async def test_typed_predefined_duration_folds(hass: HomeAssistant) -> None:
    """The flip side: a custom entry whose key STRING exactly equals a predefined
    frame (24h) folds into that built-in — no duplicate custom key."""
    result = await _to_custom_loop(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _cf(24, "h", add_another=False)
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    frames = result["data"][CONF_FRAMES]
    assert frames["24h"] is True
    assert set(frames) == set(FRAMES)  # folded into built-in, no stray custom key


async def test_custom_loop_fold_shows_explicit_notice(
    hass: HomeAssistant,
) -> None:
    """Typing a duration that folds into a built-in shows an explicit notice —
    even when that built-in was ALREADY enabled (24h is on by default). Guards
    the UX bug where the fold read as 'Custom frames added so far (0): —' as if
    nothing happened. The notice names the matched built-in frame."""
    # Default create flow leaves the default frames on — 24h is ON by default.
    flow_id = await _start_to_mode(hass)
    result = await hass.config_entries.flow.async_configure(
        flow_id, {"next_step_id": MODE_ALL}
    )
    # Keep defaults (incl 24h on), enter the custom loop.
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        _frames_input("today", "yesterday", "24h", "7d", add_custom_frames=True),
    )
    assert result["step_id"] == "custom_frame"
    # Type 24h → folds into the already-on built-in; add_another to re-show.
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _cf(24, "h", add_another=True)
    )
    assert result["step_id"] == "custom_frame"
    ph = result["description_placeholders"]
    # The notice must acknowledge the fold by name (NOT a misleading "0 added").
    assert "Last 24 hours" in ph["notice"], ph
    assert "built-in" in ph["notice"], ph
    # The tally counts only genuine CUSTOM frames — a folded built-in is NOT one,
    # so it must NOT appear in the count/summary (that would contradict the
    # notice by calling a built-in a custom frame).
    assert ph["count"] == "0", ph
    assert ph["summary"] == "—", ph
    # Finish.
    result = await hass.config_entries.flow.async_configure(result["flow_id"], _cf(0))
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_FRAMES]["24h"] is True


async def test_custom_loop_add_shows_notice_and_tally(
    hass: HomeAssistant,
) -> None:
    """A real custom add shows an 'Added …' notice + appears in the running
    tally (count + summary)."""
    result = await _to_custom_loop(hass)  # no predefined on
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _cf(12, "h", add_another=True)
    )
    assert result["step_id"] == "custom_frame"
    ph = result["description_placeholders"]
    assert "Added" in ph["notice"] and "Last 12 hours" in ph["notice"], ph
    assert ph["count"] == "1" and "Last 12 hours" in ph["summary"], ph
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _cf(12, "h", add_another=False)
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_FRAMES]["12h"] is True


async def test_custom_loop_repeat_shows_exists_notice(
    hass: HomeAssistant,
) -> None:
    """F-33: re-typing an already-added custom frame says so ("already one of
    your frames") instead of a misleading "Added …"; tally stays at 1."""
    result = await _to_custom_loop(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _cf(12, "h", add_another=True)
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _cf(12, "h", add_another=True)
    )
    ph = result["description_placeholders"]
    assert "already one of your frames" in ph["notice"], ph
    assert "Added" not in ph["notice"], ph
    assert ph["count"] == "1", ph


async def test_options_custom_loop_empty_finalizes_after_add(
    hass: HomeAssistant,
) -> None:
    """Options loop: after adding via add_another, an EMPTY submit ends the loop
    and finalizes (not re-show). Also re-adding the same key is idempotent in the
    running list."""
    entry = _entry()
    entry.add_to_hass(hass)
    result = await _options_to_custom_loop(hass, entry)
    # Add 12h, keep looping.
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _cf(12, "h", add_another=True)
    )
    assert result["step_id"] == "custom_frame"
    # Re-type 12h (already added) — idempotent, still looping.
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _cf(12, "h", add_another=True)
    )
    assert result["step_id"] == "custom_frame"
    ph = result["description_placeholders"]
    assert ph["count"] == "1", ph  # 12h counted once, not twice
    # Empty submit → finalize.
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _cf(0)
    )
    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_FRAMES]["12h"] is True


async def test_custom_loop_first_entry_no_notice(hass: HomeAssistant) -> None:
    """The first loop screen (before any submit) shows an EMPTY notice — no
    stale/blank-interp message."""
    result = await _to_custom_loop(hass, "today")
    ph = result["description_placeholders"]
    assert ph["notice"] == "", ph
    assert ph["count"] == "0" and ph["summary"] == "—", ph


async def test_options_custom_loop_notice_text(hass: HomeAssistant) -> None:
    """Options flow surfaces the same per-submit notice as create (not just the
    tally) — defense-in-depth parity assertion."""
    entry = _entry()
    entry.add_to_hass(hass)
    result = await _options_to_custom_loop(hass, entry)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _cf(12, "h", add_another=True)
    )
    assert result["step_id"] == "custom_frame"
    ph = result["description_placeholders"]
    assert "Added" in ph["notice"] and "Last 12 hours" in ph["notice"], ph
    # And a fold in options shows the built-in notice, not counted as custom.
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _cf(24, "h", add_another=True)
    )
    ph = result["description_placeholders"]
    assert "matches a built-in frame" in ph["notice"], ph
    assert ph["count"] == "1", ph  # only the 12h custom counted, not the 24h fold


def test_apply_custom_add_rejects_fractional_magnitude() -> None:
    """P-09: 0.5 / 1.5 is an error, not floored (0.5 → 0 would end the loop)."""
    for raw in (0.5, 1.5):
        flags: dict[str, bool] = {}
        assert _apply_custom_add(
            flags, {"custom_magnitude": raw, "custom_unit": "h"}
        ) == (
            "error",
            "invalid_custom_frame",
        )
        assert flags == {}


def test_min_state_duration_selector_unit_is_the_si_symbol() -> None:
    """F-63: "s" is locale-neutral; a hardcoded English "seconds" was not."""
    from custom_components.entity_state_tracker import config_flow as cf

    assert cf._min_duration_selector().config["unit_of_measurement"] == "s"
