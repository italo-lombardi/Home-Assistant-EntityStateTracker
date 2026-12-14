"""100% line+branch coverage for :mod:`coordinator`.

The coordinator is the convergence point (§8, §9). These tests drive it
against a mocked recorder (``coordinator.query_recorder`` patched per-test) and
a real ``EntityStateTrackerStore`` on ``hass``'s tmp storage, exercising:

* first-refresh + backfill (replace-not-add, ``last_updated_day`` advances only
  post-flush — R8 crash-across-a-day),
* the live state-change fold (midnight split, count-once-on-start-day, meta),
* new-state announcement in all-states mode (INFO log + ``EVENT_NEW_STATE`` +
  optional persistent notification),
* the 5-minute poll assembling :class:`TrackerData`,
* recorder-off fallback + the once-only Repair issue,
* flush on stop / shutdown, prune, carry-forward, debounce coalescing.

Event-capture pattern: a fresh per-test list, ``async_block_till_done``
before every assert, and a filtered ``any(...)`` match (never ``events[-1]``).
Time is driven by patching ``coordinator.dt_util.utcnow`` (the coordinator's
sole clock) — not the wall clock — so local-day math stays deterministic.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from collections.abc import Callable
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Event, HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry, async_capture_events

from custom_components.entity_state_tracker import coordinator as coord_mod
from custom_components.entity_state_tracker.const import (
    CONF_ENTITY,
    CONF_FRAMES,
    CONF_MODE,
    CONF_STATES,
    DOMAIN,
    EVENT_NEW_STATE,
    MODE_SPECIFIC,
)
from custom_components.entity_state_tracker.coordinator import (
    _RECORDER_OFF_ISSUE,
    _SEEN_CAP,
    EntityStateTrackerCoordinator,
    _parse_day,
    _parse_ts,
)
from custom_components.entity_state_tracker.models import TrackerData

UTC = dt.UTC


class _FakeState:
    """Minimal recorder-row stand-in (``state`` + ``last_changed`` only)."""

    def __init__(self, state: str, last_changed: dt.datetime) -> None:
        self.state = state
        self.last_changed = last_changed


def _utc(*args: int) -> dt.datetime:
    return dt.datetime(*args, tzinfo=UTC)


def _state_event(entity_id: str, new: str, changed: dt.datetime) -> Event:
    """Build a state_changed Event carrying a real State as ``new_state``."""
    return Event(
        "state_changed",
        {
            "entity_id": entity_id,
            "new_state": State(entity_id, new, last_changed=changed),
            "old_state": None,
        },
    )


@pytest.fixture
def patch_recorder():
    """Patch ``coordinator.query_recorder``; yields a setter for its return.

    Default: an empty recorder result (recorder on, no rows). Pass ``None`` to
    simulate a disabled recorder (§9), or set ``.mock.side_effect`` directly.
    """
    with patch.object(
        coord_mod, "query_recorder", new_callable=AsyncMock
    ) as mock_query:
        mock_query.return_value = []

        def _set(value: Any) -> None:
            mock_query.return_value = value

        _set.mock = mock_query  # type: ignore[attr-defined]
        yield _set


async def _make_coordinator(
    hass: HomeAssistant, entry: MockConfigEntry
) -> EntityStateTrackerCoordinator:
    """Add the entry to hass and build a coordinator (no first refresh yet)."""
    entry.add_to_hass(hass)
    return EntityStateTrackerCoordinator(hass, entry)


def _unsub_live(coord: EntityStateTrackerCoordinator) -> None:
    """Drop the at-start live subscription wired during first-refresh.

    ``async_at_started`` fires immediately in tests, so ``_prime`` leaves a live
    ``async_track_state_change_event`` listener. Seeding tests that call
    ``hass.states.async_set`` would otherwise fold live and start a real
    debouncer timer; cancelling the listener isolates the seed under test.
    """
    if coord._unsub_state is not None:
        coord._unsub_state()
        coord._unsub_state = None


async def _first_refresh(
    hass: HomeAssistant, coord: EntityStateTrackerCoordinator
) -> None:
    """Run first-refresh with the entry moved to SETUP_IN_PROGRESS.

    ``DataUpdateCoordinator.async_config_entry_first_refresh`` guards on the
    entry being mid-setup; the coordinator is normally built inside
    ``async_setup_entry``, so replicate that state here.
    """
    coord.config_entry.mock_state(hass, ConfigEntryState.SETUP_IN_PROGRESS)
    await coord.async_config_entry_first_refresh()
    await hass.async_block_till_done()


async def _prime(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    now: dt.datetime,
    patch_recorder: Callable[[Any], None],
) -> EntityStateTrackerCoordinator:
    """First-refresh a coordinator with an empty recorder at ``now``."""
    patch_recorder([])
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        c = await _make_coordinator(hass, entry)
        await _first_refresh(hass, c)
    return c


# --------------------------------------------------------------------------- #
# Construction / config parsing
# --------------------------------------------------------------------------- #


async def test_init_parses_specific_config(
    hass: HomeAssistant, specific_config_entry: MockConfigEntry
) -> None:
    """__init__ reads entity/mode/states/frames from data (no options)."""
    c = await _make_coordinator(hass, specific_config_entry)
    assert c.entity_id == "climate.living_room"
    assert c.mode == "specific_states"
    assert c.tracked_states == ["heat", "auto"]
    assert c.target_states is None
    assert c.enabled_frames == ["today", "yesterday", "24h", "7d"]


async def test_init_enabled_frames_includes_custom_sorted(
    hass: HomeAssistant,
) -> None:
    """Custom rolling frames (#61) join enabled_frames after predefined, by
    duration — and are not dropped by the FRAMES-only iteration."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_ENTITY: "climate.living_room",
            CONF_MODE: MODE_SPECIFIC,
            CONF_STATES: ["heat"],
            # predefined today/7d + two customs added out of duration order.
            CONF_FRAMES: {"today": True, "7d": True, "2d": True, "6h": True},
            "min_state_duration": 0,
        },
        unique_id="custom_frames",
    )
    c = await _make_coordinator(hass, entry)
    # Predefined in canonical order first, then customs sorted by duration
    # (6h = 21600s < 2d = 172800s).
    assert c.enabled_frames == ["today", "7d", "6h", "2d"]


async def test_init_merges_options_over_data(
    hass: HomeAssistant, all_states_config_entry: MockConfigEntry
) -> None:
    """Options override data (min_state_duration)."""
    all_states_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        all_states_config_entry,
        options={"min_state_duration": 30},
    )
    c = EntityStateTrackerCoordinator(hass, all_states_config_entry)
    assert c.min_state_duration == 30


async def test_init_target_states_from_compliance(
    hass: HomeAssistant, compliance_config_entry: MockConfigEntry
) -> None:
    """Compliance config populates target_states + threshold."""
    c = await _make_coordinator(hass, compliance_config_entry)
    assert c.target_states == ["heat"]
    assert c.target_threshold == 80


async def test_init_time_zone_fallback(
    hass: HomeAssistant, specific_config_entry: MockConfigEntry
) -> None:
    """A missing zone name falls back to DEFAULT_TIME_ZONE (or branch)."""
    c = await _make_coordinator(hass, specific_config_entry)
    with patch.object(coord_mod.dt_util, "get_time_zone", return_value=None):
        assert c.tz is coord_mod.dt_util.DEFAULT_TIME_ZONE


async def test_tz_follows_runtime_time_zone_change(
    hass: HomeAssistant, specific_config_entry: MockConfigEntry
) -> None:
    """F-39: a timezone change in HA settings applies without a reload."""
    await hass.config.async_set_time_zone("UTC")
    c = await _make_coordinator(hass, specific_config_entry)
    assert c.tz == coord_mod.dt_util.get_time_zone("UTC")
    await hass.config.async_set_time_zone("Europe/Rome")
    assert c.tz == coord_mod.dt_util.get_time_zone("Europe/Rome")


# --------------------------------------------------------------------------- #
# first_refresh + backfill (R8)
# --------------------------------------------------------------------------- #


async def test_first_refresh_backfills_closed_days(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """Backfill recomputes closed days and advances last_updated_day (R8)."""
    now = _utc(2026, 6, 10, 12, 0)
    # Recorder returns a full-day "heat" block for each closed day queried
    # (the include_start_time_state row stamped at the window start).
    patch_recorder.mock.side_effect = lambda *a, **k: [  # type: ignore[attr-defined]
        _FakeState("heat", a[2])
    ]
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        c = await _make_coordinator(hass, specific_config_entry)
        await _first_refresh(hass, c)

    ledger = c._ledger
    assert ledger is not None
    # last_updated_day advanced to the last closed day (yesterday) after flush.
    assert ledger.last_updated_day == "2026-06-09"
    assert ledger.daily
    # Closed days, plus today's install-time head (F-05), which does NOT move
    # the watermark.
    assert all(day <= "2026-06-10" for day in ledger.daily)
    assert "2026-06-10" in ledger.daily
    await c.async_shutdown()


_CLIMATE = "climate.living_room"


def _today_head_recorder(patch_recorder: Callable[[Any], None], rows: list[Any]):
    """Recorder: ``rows`` for the install-day window, nothing for closed days."""
    midnight = _utc(2026, 6, 10, 0, 0)
    patch_recorder.mock.side_effect = lambda _h, _e, start, _end: (  # type: ignore[attr-defined]
        rows if start == midnight else []
    )


async def test_first_setup_backfills_today_head_without_the_watermark(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """F-05: first-ever setup bakes [midnight, now) into today's bucket so the
    install day is complete once it closes; the watermark stays on yesterday."""
    await hass.config.async_set_time_zone("UTC")
    now = _utc(2026, 6, 10, 12, 0)
    _today_head_recorder(
        patch_recorder,
        [
            _FakeState("heat", _utc(2026, 6, 10, 0, 0)),
            _FakeState("off", _utc(2026, 6, 10, 9, 0)),
        ],
    )
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        c = await _make_coordinator(hass, specific_config_entry)
        await _first_refresh(hass, c)
    led = c._ledger
    assert led.daily["2026-06-10"] == {
        "heat": {"secs": 9 * 3600.0, "count": 0},  # held in from before midnight
        "off": {"secs": 3 * 3600.0, "count": 1},
    }
    assert led.last_updated_day == "2026-06-09"
    assert c._head_end == now
    # The open visit is re-anchored on what the recorder had in force at head end.
    assert led.last_state == "off"
    assert led.last_changed_ts == now.isoformat()
    await c.async_shutdown()


async def test_install_day_head_and_live_folds_never_overlap(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """The seed anchors where the head stopped; the first live fold continues the
    head's last visit (no second count) and adds only [anchor, t)."""
    await hass.config.async_set_time_zone("UTC")
    now = _utc(2026, 6, 10, 12, 0)
    _today_head_recorder(
        patch_recorder,
        [
            _FakeState("heat", _utc(2026, 6, 10, 0, 0)),
            _FakeState("off", _utc(2026, 6, 10, 9, 0)),
        ],
    )
    hass.states.async_set(
        _CLIMATE, "off", timestamp=_utc(2026, 6, 10, 9, 0).timestamp()
    )
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        c = await _make_coordinator(hass, specific_config_entry)
        await _first_refresh(hass, c)
    assert c._ledger.last_state == "off"
    assert c._ledger.last_changed_ts == now.isoformat()
    c._handle_state_change(_state_event(_CLIMATE, "heat", _utc(2026, 6, 10, 13, 0)))
    bucket = c._ledger.daily["2026-06-10"]
    # 9h→12h from the head + 12h→13h live = 4h, ONE entry into 'off'.
    assert bucket["off"] == {"secs": 4 * 3600.0, "count": 1}
    assert bucket["heat"]["secs"] == 9 * 3600.0
    await c.async_shutdown()


async def test_seed_anchors_at_head_end_not_at_the_later_subscribe_time(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """Time passes between the head query and the at-start seed; the anchor must
    be the head's end, or [head_end, seed) belongs to nobody."""
    await hass.config.async_set_time_zone("UTC")
    ticks = iter(_utc(2026, 6, 10, 12, m) for m in range(59))
    _today_head_recorder(patch_recorder, [_FakeState("heat", _utc(2026, 6, 10, 0, 0))])
    hass.states.async_set(
        _CLIMATE, "heat", timestamp=_utc(2026, 6, 10, 1, 0).timestamp()
    )
    with patch.object(coord_mod.dt_util, "utcnow", side_effect=lambda: next(ticks)):
        c = await _make_coordinator(hass, specific_config_entry)
        await _first_refresh(hass, c)
    assert c._head_end is not None
    assert c._ledger.last_changed_ts == c._head_end.isoformat()
    await c.async_shutdown()


async def _backfill_with_recorder(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
    *,
    last_state: str | None,
    watermark: str | None,
    rows: list[Any],
) -> tuple[EntityStateTrackerCoordinator, list[dt.datetime]]:
    await hass.config.async_set_time_zone("UTC")
    now = _utc(2026, 6, 10, 12, 0)
    c = await _ledger_coordinator(hass, entry)
    c._ledger.last_state = last_state
    c._ledger.last_changed_ts = (
        _utc(2026, 6, 10, 9, 0).isoformat() if last_state else None
    )
    c._ledger.last_updated_day = watermark
    queried: list[dt.datetime] = []

    def _capture(_h, _e, start, _end):
        queried.append(start)
        return rows if start == _utc(2026, 6, 10, 0, 0) else []

    patch_recorder.mock.side_effect = _capture  # type: ignore[attr-defined]
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        await c._async_backfill()
    return c, queried


async def test_head_not_backfilled_when_a_live_visit_is_already_folding(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """A watermark AND a restored open visit: live folds own today — no head."""
    c, queried = await _backfill_with_recorder(
        hass,
        specific_config_entry,
        patch_recorder,
        last_state="heat",
        watermark="2026-06-09",
        rows=[],
    )
    assert _utc(2026, 6, 10, 0, 0) not in queried
    assert c._head_end is None
    await c.async_shutdown()


async def test_min_state_duration_rebuild_bakes_todays_head(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """A rebuild's daily.clear() wiped today's bucket too; visits that closed
    earlier today must be baked back, and the open visit re-anchored at the head's
    end (no overlap with the live fold that follows)."""
    rows = [
        _FakeState("heat", _utc(2026, 6, 10, 0, 0)),
        _FakeState("off", _utc(2026, 6, 10, 9, 0)),
    ]
    c, _ = await _backfill_with_recorder(
        hass,
        specific_config_entry,
        patch_recorder,
        last_state="off",
        watermark=None,  # reset by the rebuild
        rows=rows,
    )
    led = c._ledger
    assert led.daily["2026-06-10"]["heat"] == {"secs": 9 * 3600.0, "count": 0}
    assert led.daily["2026-06-10"]["off"] == {"secs": 3 * 3600.0, "count": 1}
    assert led.last_updated_day == "2026-06-09"
    assert led.last_state == "off"
    assert led.last_changed_ts == _utc(2026, 6, 10, 12, 0).isoformat()  # not 09:00
    await c.async_shutdown()


async def test_setup_retry_before_the_head_still_bakes_it(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """A ConfigEntryNotReady retry leaves a watermark but no seeded open visit
    (``last_state`` None): the head is still owed, and replace-not-add makes a
    second bake harmless."""
    rows = [_FakeState("heat", _utc(2026, 6, 10, 0, 0))]
    c, queried = await _backfill_with_recorder(
        hass,
        specific_config_entry,
        patch_recorder,
        last_state=None,
        watermark="2026-06-08",
        rows=rows,
    )
    assert _utc(2026, 6, 10, 0, 0) in queried
    assert c._ledger.daily["2026-06-10"]["heat"]["secs"] == 12 * 3600.0
    await c.async_shutdown()


async def test_state_changed_between_head_and_subscribe_is_folded_to_the_old_state(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """Slow boot: the head ends in 'heat' at 12:00, the entity went 'off' at 12:30,
    and the at-start subscribe happens at 13:00. [12:00, 12:30) belongs to 'heat'
    (the state in force), not to the new state."""
    await hass.config.async_set_time_zone("UTC")
    rows = [_FakeState("heat", _utc(2026, 6, 10, 0, 0))]
    patch_recorder.mock.side_effect = lambda _h, _e, start, _end: (  # type: ignore[attr-defined]
        rows if start == _utc(2026, 6, 10, 0, 0) else []
    )
    hass.states.async_set(
        _CLIMATE, "off", timestamp=_utc(2026, 6, 10, 12, 30).timestamp()
    )
    with patch.object(
        coord_mod.dt_util, "utcnow", return_value=_utc(2026, 6, 10, 12, 0)
    ):
        c = await _make_coordinator(hass, specific_config_entry)
        c._unsub_state = None
        await c._async_load_and_backfill()
    assert c._ledger.last_state == "heat"  # from the head, not the live state
    await c._async_subscribe_at_start(hass)
    assert c._ledger.last_state == "off"
    assert c._ledger.last_changed_ts == _utc(2026, 6, 10, 12, 30).isoformat()
    assert c._ledger.daily["2026-06-10"]["heat"] == {
        "secs": 12.5 * 3600.0,
        "count": 0,  # held in from before midnight; the fold continues the head
    }
    await c.async_shutdown()


async def test_head_skipped_when_recorder_goes_away(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """Recorder unavailable for the head query → no bucket, no anchor override."""
    await hass.config.async_set_time_zone("UTC")
    now = _utc(2026, 6, 10, 12, 0)
    midnight = _utc(2026, 6, 10, 0, 0)
    patch_recorder.mock.side_effect = lambda _h, _e, start, _end: (  # type: ignore[attr-defined]
        None if start == midnight else []
    )
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        c = await _make_coordinator(hass, specific_config_entry)
        await _first_refresh(hass, c)
    assert c._head_end is None
    assert "2026-06-10" not in c._ledger.daily
    await c.async_shutdown()


async def test_backfill_resumes_from_last_updated_day(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """A ledger with last_updated_day resumes from the following day."""
    now = _utc(2026, 6, 10, 12, 0)
    specific_config_entry.add_to_hass(hass)
    c = EntityStateTrackerCoordinator(hass, specific_config_entry)
    await c.store.get_or_create_tracker(
        c._entry_id, c.entity_id, c.mode, c.tracked_states, c.target_states
    )
    await c.store.set_meta(c._entry_id, last_updated_day="2026-06-08")

    queried_starts: list[dt.datetime] = []

    def _capture(_hass, _eid, start, _end):
        queried_starts.append(start)
        return []

    patch_recorder.mock.side_effect = _capture  # type: ignore[attr-defined]
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        await _first_refresh(hass, c)
    backfilled = [d.astimezone(c.tz).date().isoformat() for d in queried_starts]
    # Only 06-09 is a closed day strictly after 06-08 and before today (06-10).
    assert "2026-06-09" in backfilled
    assert "2026-06-08" not in backfilled
    await c.async_shutdown()


async def test_backfill_replace_not_add_on_crash_restart(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """R8: re-running an already-backfilled day (stale marker, e.g. a crash
    before the write landed) counts its bucket EXACTLY ONCE, because the day
    is replaced wholesale, not added to. The day and its marker are now one
    write (F-25), so the marker can never be persisted without the day."""
    now = _utc(2026, 6, 10, 12, 0)
    specific_config_entry.add_to_hass(hass)
    c = EntityStateTrackerCoordinator(hass, specific_config_entry)
    await c.store.get_or_create_tracker(
        c._entry_id, c.entity_id, c.mode, c.tracked_states, c.target_states
    )
    await c.store.set_meta(c._entry_id, last_updated_day="2026-06-08")
    c._ledger = (await c.store.load()).trackers[c._entry_id]

    # A genuine entry 1h into the day (a row AT the window start would be the
    # recorder's start row = a continuation, count 0).
    patch_recorder.mock.side_effect = lambda *a, **k: [  # type: ignore[attr-defined]
        _FakeState("heat", a[2] + dt.timedelta(hours=1))
    ]

    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        await c._async_backfill()
    ledger = (await c.store.load()).trackers[c._entry_id]
    assert ledger.last_updated_day == "2026-06-09"  # marker rode in the day's write
    ledger.last_updated_day = "2026-06-08"  # stale marker → 06-09 re-runs

    ledger = (await c.store.load()).trackers[c._entry_id]
    first_secs = ledger.daily["2026-06-09"]["heat"]["secs"]
    assert ledger.daily["2026-06-09"]["heat"]["count"] == 1

    # Restart: fresh coordinator, SAME store file. Backfill re-runs 06-09.
    c2 = EntityStateTrackerCoordinator(hass, specific_config_entry)
    c2._ledger = ledger
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        await c2._async_backfill()

    ledger = (await c2.store.load()).trackers[c._entry_id]
    # Replaced, not doubled: exactly one count, identical secs.
    assert ledger.daily["2026-06-09"]["heat"]["count"] == 1
    assert ledger.daily["2026-06-09"]["heat"]["secs"] == first_secs
    assert ledger.last_updated_day == "2026-06-09"


async def test_backfill_one_save_per_day(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """F-25: a backfilled day and its marker are ONE write, not two."""
    now = _utc(2026, 6, 10, 12, 0)
    c = await _make_coordinator(hass, specific_config_entry)
    await c.store.get_or_create_tracker(
        c._entry_id, c.entity_id, c.mode, c.tracked_states, c.target_states
    )
    await c.store.set_meta(
        c._entry_id, last_updated_day="2026-06-07", last_state="heat"
    )
    c._ledger = (await c.store.load()).trackers[c._entry_id]
    patch_recorder.mock.side_effect = lambda *a, **k: [  # type: ignore[attr-defined]
        _FakeState("heat", a[2])
    ]
    with (
        patch.object(c.store._store, "async_save", AsyncMock()) as save,
        patch.object(coord_mod.dt_util, "utcnow", return_value=now),
    ):
        await c._async_backfill()
    assert save.await_count == 2  # 06-08 and 06-09, one write each


async def test_first_refresh_recorder_error_is_not_ready(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """F-12: a recorder failure during setup backfill raises ConfigEntryNotReady
    (HA retries setup) instead of failing the entry permanently."""
    from homeassistant.exceptions import ConfigEntryNotReady
    from sqlalchemy.exc import OperationalError

    patch_recorder.mock.side_effect = OperationalError("q", {}, Exception("locked"))  # type: ignore[attr-defined]
    c = await _make_coordinator(hass, specific_config_entry)
    with pytest.raises(ConfigEntryNotReady):
        await _first_refresh(hass, c)


async def test_stop_flush_saves_even_when_not_dirty(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """F-38: HA's Store swallows write errors, so a failed earlier write leaves
    _dirty False. The HA-stop flush is forced so that change is retried."""
    patch_recorder([])
    c = await _make_coordinator(hass, specific_config_entry)
    await _first_refresh(hass, c)
    c._dirty = False
    with patch.object(c.store, "save", AsyncMock()) as save:
        await c._async_flush_on_stop(Event(EVENT_HOMEASSISTANT_STOP))
    save.assert_awaited_once()
    await c.async_shutdown()


async def test_backfill_seeds_from_prune_cutoff_when_no_marker(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """With no ``last_updated_day`` the backfill starts at the prune cutoff."""
    now = _utc(2026, 6, 10, 12, 0)
    specific_config_entry.add_to_hass(hass)
    c = EntityStateTrackerCoordinator(hass, specific_config_entry)
    await c.store.get_or_create_tracker(
        c._entry_id, c.entity_id, c.mode, c.tracked_states, c.target_states
    )
    c._ledger = (await c.store.load()).trackers[c._entry_id]
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        await c._async_backfill()
    # 7d frame → cutoff ~9 days back → several closed days queried+folded.
    assert patch_recorder.mock.await_count >= 7  # type: ignore[attr-defined]
    assert c._ledger.last_updated_day == "2026-06-09"


async def test_backfill_stops_when_recorder_off(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """Recorder off during backfill → no days folded, no marker advance (§9)."""
    now = _utc(2026, 6, 10, 12, 0)
    patch_recorder(None)
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        c = await _make_coordinator(hass, specific_config_entry)
        await _first_refresh(hass, c)
    assert c._ledger is not None
    assert c._ledger.last_updated_day is None
    assert c._ledger.daily == {}
    await c.async_shutdown()


async def test_backfill_ledger_none_is_noop(
    hass: HomeAssistant, specific_config_entry: MockConfigEntry
) -> None:
    """Backfill with no ledger loaded returns immediately (defensive branch)."""
    c = await _make_coordinator(hass, specific_config_entry)
    assert c._ledger is None
    await c._async_backfill()  # must not raise


async def test_backfill_carry_forward_across_gap(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """A closed day whose only recorder row is the start-of-window carry-forward
    attributes the whole day to that state (§4, R4)."""
    now = _utc(2026, 6, 10, 12, 0)
    specific_config_entry.add_to_hass(hass)
    c = EntityStateTrackerCoordinator(hass, specific_config_entry)
    await c.store.get_or_create_tracker(
        c._entry_id, c.entity_id, c.mode, c.tracked_states, c.target_states
    )
    await c.store.set_meta(c._entry_id, last_updated_day="2026-06-08")
    c._ledger = (await c.store.load()).trackers[c._entry_id]

    # One carried "heat" row stamped at the day-start window bound (exactly the
    # real recorder's include-start-time row); no further transitions across
    # 06-09 → the whole day is heat, but it is a CONTINUATION (count 0): the
    # visit began on an earlier day and was counted there (P-01).
    def _one_row(_hass, _eid, start, _end):
        return [_FakeState("heat", start)]

    patch_recorder.mock.side_effect = _one_row  # type: ignore[attr-defined]
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        await c._async_backfill()

    ledger = (await c.store.load()).trackers[c._entry_id]
    assert ledger.daily["2026-06-09"]["heat"]["secs"] == pytest.approx(86400.0)
    assert ledger.daily["2026-06-09"]["heat"]["count"] == 0


async def test_backfill_and_head_book_trailing_shutdown_marker_as_gap(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """R4 change: a closed day (backfill) or today's head whose recorder slice
    ends on HA's clean-shutdown 'unavailable' row books the rest of the slice as
    'unavailable', exactly like the next day's slice and the live value — the old
    trailing-row drop credited it to 'heat' (closed day != next day's slice)."""
    now = _utc(2026, 6, 10, 12, 0)
    specific_config_entry.add_to_hass(hass)
    c = EntityStateTrackerCoordinator(hass, specific_config_entry)
    await c.store.get_or_create_tracker(
        c._entry_id, c.entity_id, c.mode, c.tracked_states, c.target_states
    )
    await c.store.set_meta(c._entry_id, last_updated_day="2026-06-08")
    c._ledger = (await c.store.load()).trackers[c._entry_id]

    def _marker(_hass, _eid, start, _end):
        return [
            _FakeState("heat", start),
            _FakeState("unavailable", start + dt.timedelta(hours=2)),
        ]

    patch_recorder.mock.side_effect = _marker  # type: ignore[attr-defined]
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        await c._async_backfill()
        await c._async_backfill_today_head()

    ledger = (await c.store.load()).trackers[c._entry_id]
    closed = ledger.daily["2026-06-09"]
    assert closed["heat"]["secs"] == pytest.approx(2 * 3600.0)
    assert closed["unavailable"]["secs"] == pytest.approx(22 * 3600.0)
    head = ledger.daily[now.astimezone(c.tz).date().isoformat()]
    assert head["heat"]["secs"] == pytest.approx(2 * 3600.0)
    assert "unavailable" in head


# --------------------------------------------------------------------------- #
# H1 — min_state_duration change re-backfills closed-day buckets
# --------------------------------------------------------------------------- #


async def test_h1_min_duration_change_clears_and_rebuilds_ledger(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """An options edit that CHANGES min_state_duration resets the ledger's
    closed-day buckets and re-backfills them with the new glitch threshold (H1).

    The stored ledger was built under threshold 5.0 (a stale old-threshold
    bucket); config now carries 0. On first-refresh the coordinator detects
    built != current, clears ``daily`` + resets ``last_updated_day`` to None, and
    backfill rebuilds closed days from the recorder — so the stale bucket does
    NOT persist and ``built_min_state_duration`` is stamped to the new value.
    """
    now = _utc(2026, 6, 10, 12, 0)
    specific_config_entry.add_to_hass(hass)
    c = EntityStateTrackerCoordinator(hass, specific_config_entry)
    assert c.min_state_duration == 0  # config threshold
    # Seed a ledger built under the OLD threshold (5.0) with a stale bucket whose
    # secs were computed under that threshold.
    ledger = await c.store.get_or_create_tracker(
        c._entry_id, c.entity_id, c.mode, c.tracked_states, c.target_states
    )
    ledger.daily["2026-06-05"] = {"heat": {"secs": 111.0, "count": 7}}
    await c.store.set_meta(
        c._entry_id, last_updated_day="2026-06-09", built_min_state_duration=5.0
    )
    c._ledger = (await c.store.load()).trackers[c._entry_id]

    # Recorder rebuilds each closed day as a full-day "heat" block under the new
    # threshold; the day-start carry-forward row stamps the window start.
    patch_recorder.mock.side_effect = lambda *a, **k: [  # type: ignore[attr-defined]
        _FakeState("heat", a[2])
    ]
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        await _first_refresh(hass, c)

    rebuilt = (await c.store.load()).trackers[c._entry_id]
    # The stale old-threshold bucket is gone (secs 111.0 / count 7 do not persist).
    assert rebuilt.daily.get("2026-06-05", {}).get("heat", {}).get("secs") != 111.0
    # Rebuilt closed days carry the recorder's full-day block under the new value.
    assert rebuilt.daily["2026-06-09"]["heat"]["secs"] == pytest.approx(86400.0)
    # The threshold the ledger was built with is stamped to the new (config) value.
    assert rebuilt.built_min_state_duration == 0
    await c.async_shutdown()


async def test_h1_unchanged_min_duration_keeps_ledger(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """An unchanged min_state_duration does NOT reset the ledger (H1 no-op path).

    built == current (both 0), so the closed-day buckets are preserved and
    ``last_updated_day`` is not rewound — backfill resumes normally.
    """
    now = _utc(2026, 6, 10, 12, 0)
    specific_config_entry.add_to_hass(hass)
    c = EntityStateTrackerCoordinator(hass, specific_config_entry)
    ledger = await c.store.get_or_create_tracker(
        c._entry_id, c.entity_id, c.mode, c.tracked_states, c.target_states
    )
    # A pre-existing closed-day bucket built under the SAME threshold (0).
    ledger.daily["2026-06-05"] = {"heat": {"secs": 4242.0, "count": 3}}
    await c.store.set_meta(
        c._entry_id, last_updated_day="2026-06-09", built_min_state_duration=0.0
    )
    c._ledger = (await c.store.load()).trackers[c._entry_id]

    patch_recorder.mock.side_effect = lambda *a, **k: []  # type: ignore[attr-defined]
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        await _first_refresh(hass, c)

    kept = (await c.store.load()).trackers[c._entry_id]
    # The bucket survives untouched; no rewind of the marker triggered a rebuild.
    assert kept.daily["2026-06-05"] == {"heat": {"secs": 4242.0, "count": 3}}
    assert kept.built_min_state_duration == 0
    await c.async_shutdown()


async def test_h1_legacy_ledger_no_built_field_not_wiped(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """A legacy ledger (built_min_state_duration is None) is NOT wiped on upgrade.

    The field-introducing upgrade seeds the current value without clearing
    existing history — only a genuine subsequent change triggers a rebuild.
    """
    now = _utc(2026, 6, 10, 12, 0)
    specific_config_entry.add_to_hass(hass)
    c = EntityStateTrackerCoordinator(hass, specific_config_entry)
    ledger = await c.store.get_or_create_tracker(
        c._entry_id, c.entity_id, c.mode, c.tracked_states, c.target_states
    )
    ledger.daily["2026-06-05"] = {"heat": {"secs": 999.0, "count": 2}}
    await c.store.set_meta(c._entry_id, last_updated_day="2026-06-09")
    c._ledger = (await c.store.load()).trackers[c._entry_id]
    assert c._ledger.built_min_state_duration is None  # legacy

    patch_recorder.mock.side_effect = lambda *a, **k: []  # type: ignore[attr-defined]
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        await _first_refresh(hass, c)

    kept = (await c.store.load()).trackers[c._entry_id]
    assert kept.daily["2026-06-05"] == {"heat": {"secs": 999.0, "count": 2}}
    assert kept.built_min_state_duration == 0  # seeded to current, no wipe
    await c.async_shutdown()


# --------------------------------------------------------------------------- #
# L4 — overflow warning is per-(entry, frame), warned once per coordinator
# --------------------------------------------------------------------------- #


async def test_l4_warn_overflow_logs_once_per_frame(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """_warn_overflow logs once per frame label for THIS coordinator, then dedups.

    A FrameResult whose breakdown exceeds the window by more than the tolerance
    warns once; a second call on the same frame label is suppressed. A different
    frame label warns independently. Diagnostic only — never raised."""
    c = await _make_coordinator(hass, specific_config_entry)
    from custom_components.entity_state_tracker.models import FrameResult

    over = FrameResult(window_seconds=100.0, breakdown_seconds={"on": 500.0})
    other = FrameResult(window_seconds=100.0, breakdown_seconds={"on": 400.0})
    with caplog.at_level(logging.WARNING):
        c._warn_overflow("24h", over)
        c._warn_overflow("24h", over)  # dedup: same (entry, frame)
        c._warn_overflow("7d", other)  # independent frame label
    warnings = [r for r in caplog.records if "exceeds window" in r.getMessage()]
    assert len(warnings) == 2
    assert {"24h", "7d"} == set(c._warned_overflow)


async def test_l4_warn_overflow_no_warn_within_tolerance(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A breakdown within OVERFLOW_TOLERANCE_SECS of the window does not warn."""
    c = await _make_coordinator(hass, specific_config_entry)
    from custom_components.entity_state_tracker.models import FrameResult

    # 100.5 exceeds 100.0 by 0.5s < 1.0s tolerance → no warning, no dedup entry.
    ok = FrameResult(window_seconds=100.0, breakdown_seconds={"on": 100.5})
    with caplog.at_level(logging.WARNING):
        c._warn_overflow("24h", ok)
    assert not [r for r in caplog.records if "exceeds window" in r.getMessage()]
    assert "24h" not in c._warned_overflow


async def test_l4_overflow_warns_independently_per_coordinator(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    all_states_config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Two coordinators (distinct entry_ids) warn INDEPENDENTLY for the same frame.

    The pre-fix module-global guard suppressed tracker B's real overflow if
    tracker A warned that frame label first. With the per-coordinator guard both
    warn (L4)."""
    from custom_components.entity_state_tracker.models import FrameResult

    ca = await _make_coordinator(hass, specific_config_entry)
    cb = await _make_coordinator(hass, all_states_config_entry)
    over = FrameResult(window_seconds=100.0, breakdown_seconds={"on": 500.0})
    with caplog.at_level(logging.WARNING):
        ca._warn_overflow("24h", over)
        cb._warn_overflow("24h", over)  # same label, DIFFERENT coordinator
    warnings = [r for r in caplog.records if "exceeds window" in r.getMessage()]
    # BOTH warned — no cross-instance suppression.
    assert len(warnings) == 2
    assert "24h" in ca._warned_overflow
    assert "24h" in cb._warned_overflow


async def test_one_frame_failure_does_not_blank_other_frames(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """A compute_frame failure for ONE frame is isolated (S-hardening).

    The frames dict is shared entry-wide: before the per-frame try/except an
    exception propagated out of _async_update_data, flipping
    last_update_success=False and stranding EVERY sensor. Now the bad frame is
    skipped (or keeps its prior value) and the rest still populate.
    """
    now = _utc(2026, 6, 10, 12, 0)
    patch_recorder([_FakeState("heat", _utc(2026, 6, 10, 0, 0))])
    c = await _make_coordinator(hass, specific_config_entry)
    real_compute = coord_mod.compute_frame

    def _boom(frame_key, *a, **k):
        if frame_key == "24h":
            raise ValueError("synthetic frame failure")
        return real_compute(frame_key, *a, **k)

    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        await _first_refresh(hass, c)
        c._ledger.last_state = "heat"
        c._ledger.last_changed_ts = _utc(2026, 6, 10, 6, 0).isoformat()
        prior_24h = c.data.frames["24h"]
        prior_today = c.data.frames["today"]
        with patch.object(coord_mod, "compute_frame", side_effect=_boom):
            data = await c._async_update_data()  # must NOT raise

    # No frame is lost: the failing frame keeps its PRIOR value (object
    # identity proves it was carried forward, not recomputed) while every OTHER
    # frame recomputed FRESH (new object, not a carried-forward prior).
    assert set(data.frames) == set(c.enabled_frames)
    assert data.frames["24h"] is prior_24h
    assert data.frames["today"] is not prior_today  # recomputed, not stale
    # The failed frame must NOT reach _warn_overflow (no result to check).
    assert "24h" not in c._warned_overflow
    await c.async_shutdown()


async def test_dominant_hysteresis_survives_restart(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """R10 across a restart: the persisted ``last_dominant`` re-seeds the
    hysteresis incumbent on the first post-restart tick, so a near-tie that
    ``_pick_dominant`` had pinned does not silently flip to the raw leader.

    Before the fix, the fresh coordinator had ``self.data is None`` → no prior →
    ``_pick_dominant`` returned the raw max-seconds leader, flipping the dominant
    inside the hysteresis band with no edge event (invisible + permanent).
    """
    now = _utc(2026, 6, 10, 12, 0)
    all_states_config_entry.add_to_hass(hass)

    # Register the ledger in the shared store and give the 7d frame a NEAR-TIE:
    # off leads on by 2000s, but the 7d window is 604800s so the R10 margin is
    # 1% = 6048s. The raw leader is "off"; hysteresis must keep the incumbent.
    c0 = EntityStateTrackerCoordinator(hass, all_states_config_entry)
    await c0.store.get_or_create_tracker(
        c0._entry_id, c0.entity_id, c0.mode, c0.tracked_states, c0.target_states
    )
    data = await c0.store.load()
    ledger = data.trackers[c0._entry_id]
    ledger.daily = {
        "2026-06-05": {
            "on": {"secs": 300000.0, "count": 1},
            "off": {"secs": 302000.0, "count": 1},
        }
    }
    ledger.last_updated_day = "2026-06-09"
    ledger.last_state = "off"
    # Anchor the open visit at NOW so it seeds a zero-width block — the near-tie
    # lives entirely in the closed 06-05 ledger bucket, with no open-visit carry
    # to perturb the 7d totals (keeps this test about the re-seed, not the carry).
    ledger.last_changed_ts = now.isoformat()
    ledger.last_dominant = {"7d": "on"}  # persisted incumbent
    await c0.store.save(data)

    # Restart: a fresh coordinator over the SAME store, no in-memory self.data.
    patch_recorder([])
    c = EntityStateTrackerCoordinator(hass, all_states_config_entry)
    c._ledger = (await c.store.load()).trackers[c._entry_id]
    assert c.data is None  # first tick — the restart boundary
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        result = await c._async_update_data()

    # Incumbent held across the restart: dominant stayed "on" despite "off" being
    # the raw leader, because last_dominant re-seeded prior_dominant.
    assert result.frames["7d"].dominant == "on"
    # And it is now re-persisted as the incumbent for the next tick.
    assert c._ledger.last_dominant["7d"] == "on"
    await c.async_shutdown()


async def test_dominant_no_persisted_incumbent_takes_raw_leader(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """Control for :func:`test_dominant_hysteresis_survives_restart`: with NO
    persisted ``last_dominant`` (fresh install), the first tick legitimately
    takes the raw max-seconds leader — proving the test above isolates the
    re-seed, not a blanket pin."""
    now = _utc(2026, 6, 10, 12, 0)
    all_states_config_entry.add_to_hass(hass)
    c0 = EntityStateTrackerCoordinator(hass, all_states_config_entry)
    await c0.store.get_or_create_tracker(
        c0._entry_id, c0.entity_id, c0.mode, c0.tracked_states, c0.target_states
    )
    data = await c0.store.load()
    ledger = data.trackers[c0._entry_id]
    ledger.daily = {
        "2026-06-05": {
            "on": {"secs": 300000.0, "count": 1},
            "off": {"secs": 302000.0, "count": 1},
        }
    }
    ledger.last_updated_day = "2026-06-09"
    ledger.last_state = "off"
    ledger.last_changed_ts = now.isoformat()
    # last_dominant intentionally empty.
    await c0.store.save(data)

    patch_recorder([])
    c = EntityStateTrackerCoordinator(hass, all_states_config_entry)
    c._ledger = (await c.store.load()).trackers[c._entry_id]
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        result = await c._async_update_data()

    assert result.frames["7d"].dominant == "off"  # raw leader, no incumbent
    assert c._ledger.last_dominant["7d"] == "off"  # now seeded for next tick
    await c.async_shutdown()


async def test_dominant_none_clears_persisted_incumbent(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """When a frame's dominant goes None (empty window after an incumbent existed),
    the persisted ``last_dominant`` entry is DELETED, not left stale.

    A stale incumbent would otherwise re-seed hysteresis on the next restart with
    a state the frame no longer holds. Covers coordinator.py's dominant→None clear
    branch (``elif frame_key in ledger.last_dominant: del ...``).
    """
    now = _utc(2026, 6, 10, 12, 0)
    all_states_config_entry.add_to_hass(hass)
    c0 = EntityStateTrackerCoordinator(hass, all_states_config_entry)
    await c0.store.get_or_create_tracker(
        c0._entry_id, c0.entity_id, c0.mode, c0.tracked_states, c0.target_states
    )
    data = await c0.store.load()
    ledger = data.trackers[c0._entry_id]
    # No daily buckets and no open visit → every frame's breakdown is empty →
    # dominant is None. Pre-seed a stale incumbent that must be cleared.
    ledger.daily = {}
    ledger.last_state = None
    ledger.last_dominant = {"7d": "on", "today": "off"}
    await c0.store.save(data)

    patch_recorder([])
    c = EntityStateTrackerCoordinator(hass, all_states_config_entry)
    c._ledger = (await c.store.load()).trackers[c._entry_id]
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        result = await c._async_update_data()

    # Dominant is None for every frame (empty breakdown) → incumbents cleared.
    assert result.frames["7d"].dominant is None
    assert "7d" not in c._ledger.last_dominant
    assert "today" not in c._ledger.last_dominant
    # The clear was persisted (the end-of-tick flush writes it, resetting _dirty).
    persisted = (await c.store.load()).trackers[c._entry_id]
    assert "7d" not in persisted.last_dominant
    assert "today" not in persisted.last_dominant
    await c.async_shutdown()


async def test_disabled_frame_dominant_is_pruned(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """A persisted dominant for a frame no longer in ``enabled_frames`` is pruned
    on the next tick, so a frame toggled off (then back on) can't resurrect a
    stale pre-disable incumbent. Covers the disabled-frame prune branch."""
    now = _utc(2026, 6, 10, 12, 0)
    all_states_config_entry.add_to_hass(hass)
    c0 = EntityStateTrackerCoordinator(hass, all_states_config_entry)
    await c0.store.get_or_create_tracker(
        c0._entry_id, c0.entity_id, c0.mode, c0.tracked_states, c0.target_states
    )
    data = await c0.store.load()
    ledger = data.trackers[c0._entry_id]
    # "year" is not in the default enabled frames → its incumbent must be pruned.
    ledger.last_dominant = {"year": "on"}
    await c0.store.save(data)
    assert "year" not in c0.enabled_frames

    patch_recorder([])
    c = EntityStateTrackerCoordinator(hass, all_states_config_entry)
    c._ledger = (await c.store.load()).trackers[c._entry_id]
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        await c._async_update_data()

    assert "year" not in c._ledger.last_dominant  # pruned
    persisted = (await c.store.load()).trackers[c._entry_id]
    assert "year" not in persisted.last_dominant  # prune persisted
    await c.async_shutdown()


async def test_frame_failure_with_no_prior_is_skipped(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """A frame that fails on the FIRST tick (no prior) is dropped, not fatal."""
    now = _utc(2026, 6, 10, 12, 0)
    patch_recorder([_FakeState("heat", _utc(2026, 6, 10, 0, 0))])
    c = await _make_coordinator(hass, specific_config_entry)
    real_compute = coord_mod.compute_frame

    def _boom(frame_key, *a, **k):
        if frame_key == "24h":
            raise ValueError("synthetic frame failure")
        return real_compute(frame_key, *a, **k)

    # c.data is None on the very first _async_update_data, so prior is empty and
    # the failing frame has nothing to carry forward — it is simply omitted.
    with (
        patch.object(coord_mod.dt_util, "utcnow", return_value=now),
        patch.object(coord_mod, "compute_frame", side_effect=_boom),
    ):
        data = await c._async_update_data()  # must NOT raise

    assert "24h" not in data.frames
    assert set(data.frames) == set(c.enabled_frames) - {"24h"}
    await c.async_shutdown()


async def test_frame_fail_issue_names_the_frame_by_localized_label(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """G-03: the Repair text shows the frame in the server language, while the
    issue id keeps the stable frame key."""
    from homeassistant.helpers import issue_registry as ir

    from custom_components.entity_state_tracker.const import DOMAIN
    from custom_components.entity_state_tracker.helpers import (
        frame_label_localized,
    )

    hass.config.language = "de"
    patch_recorder([_FakeState("heat", _utc(2026, 6, 10, 0, 0))])
    c = await _make_coordinator(hass, specific_config_entry)
    c._raise_frame_fail_issue("24h", 10)
    issue = ir.async_get(hass).async_get_issue(
        DOMAIN, f"frame_fail_{specific_config_entry.entry_id}_24h"
    )
    assert issue is not None
    label = frame_label_localized("24h", "de")
    assert label != "24h"
    assert issue.translation_placeholders["frame"] == label
    await c.async_shutdown()


async def test_persistent_frame_failure_raises_and_clears_repair_issue(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """A frame failing FRAME_FAIL_ESCALATE ticks raises a Repair issue; a later
    success clears it. Isolation keeps the tracker alive throughout."""
    from homeassistant.helpers import issue_registry as ir

    from custom_components.entity_state_tracker.const import DOMAIN

    now = _utc(2026, 6, 10, 12, 0)
    patch_recorder([_FakeState("heat", _utc(2026, 6, 10, 0, 0))])
    c = await _make_coordinator(hass, specific_config_entry)
    real_compute = coord_mod.compute_frame
    fail = {"on": True}

    def _boom(frame_key, *a, **k):
        if frame_key == "24h" and fail["on"]:
            raise ValueError("synthetic frame failure")
        return real_compute(frame_key, *a, **k)

    issue_id = f"frame_fail_{specific_config_entry.entry_id}_24h"
    reg = ir.async_get(hass)
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        await _first_refresh(hass, c)
        with patch.object(coord_mod, "compute_frame", side_effect=_boom):
            # Below threshold: no issue yet.
            for _ in range(coord_mod.FRAME_FAIL_ESCALATE - 1):
                await c._async_update_data()
            chk_none = reg.async_get_issue(DOMAIN, issue_id)
            assert chk_none is None, "issue raised too early"
            # Crossing the threshold raises it.
            await c._async_update_data()
            assert reg.async_get_issue(DOMAIN, issue_id) is not None
        # Frame recovers → issue cleared + streak reset.
        fail["on"] = False
        await c._async_update_data()

    assert reg.async_get_issue(DOMAIN, issue_id) is None
    assert "24h" not in c._frame_fail_streak
    await c.async_shutdown()


async def test_frame_fail_issue_cleared_when_frame_dropped(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """A frame removed from enabled_frames while its Repair issue is active gets
    the issue cleared — the loop never revisits it, so the post-loop sweep must.
    """
    from homeassistant.helpers import issue_registry as ir

    from custom_components.entity_state_tracker.const import DOMAIN

    now = _utc(2026, 6, 10, 12, 0)
    patch_recorder([_FakeState("heat", _utc(2026, 6, 10, 0, 0))])
    c = await _make_coordinator(hass, specific_config_entry)
    real_compute = coord_mod.compute_frame

    def _boom(frame_key, *a, **k):
        if frame_key == "24h":
            raise ValueError("synthetic frame failure")
        return real_compute(frame_key, *a, **k)

    issue_id = f"frame_fail_{specific_config_entry.entry_id}_24h"
    reg = ir.async_get(hass)
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        await _first_refresh(hass, c)
        with patch.object(coord_mod, "compute_frame", side_effect=_boom):
            for _ in range(coord_mod.FRAME_FAIL_ESCALATE):
                await c._async_update_data()
            assert reg.async_get_issue(DOMAIN, issue_id) is not None
            # Drop the frame (as an options edit narrowing enabled_frames would),
            # then tick — the sweep must clear the now-orphaned issue + streak.
            c.enabled_frames = [f for f in c.enabled_frames if f != "24h"]
            await c._async_update_data()

    assert reg.async_get_issue(DOMAIN, issue_id) is None
    assert "24h" not in c._frame_fail_streak
    await c.async_shutdown()


async def test_unload_clears_frame_fail_issues(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """clear_all_frame_fail_issues drops every outstanding issue on teardown."""
    from homeassistant.helpers import issue_registry as ir

    from custom_components.entity_state_tracker.const import DOMAIN

    now = _utc(2026, 6, 10, 12, 0)
    patch_recorder([_FakeState("heat", _utc(2026, 6, 10, 0, 0))])
    c = await _make_coordinator(hass, specific_config_entry)

    def _boom(frame_key, *a, **k):
        raise ValueError("synthetic frame failure")

    issue_id = f"frame_fail_{specific_config_entry.entry_id}_24h"
    reg = ir.async_get(hass)
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        await _first_refresh(hass, c)
        with patch.object(coord_mod, "compute_frame", side_effect=_boom):
            for _ in range(coord_mod.FRAME_FAIL_ESCALATE):
                await c._async_update_data()
        assert reg.async_get_issue(DOMAIN, issue_id) is not None

    c.clear_all_frame_fail_issues()
    assert reg.async_get_issue(DOMAIN, issue_id) is None
    assert not c._frame_fail_streak
    await c.async_shutdown()


# --------------------------------------------------------------------------- #
# Live state-change fold
# --------------------------------------------------------------------------- #


async def test_live_fold_updates_meta_and_buckets(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """A transition folds the prior state's elapsed time and updates meta."""
    now = _utc(2026, 6, 10, 12, 0)
    c = await _prime(hass, all_states_config_entry, now, patch_recorder)
    ledger = c._ledger
    assert ledger is not None
    ledger.last_state = "on"
    ledger.last_changed_ts = _utc(2026, 6, 10, 11, 0).isoformat()

    event = _state_event("binary_sensor.front_door", "off", _utc(2026, 6, 10, 12, 0))
    with patch.object(c._debouncer, "async_call", new_callable=AsyncMock):
        c._handle_state_change(event)
        await hass.async_block_till_done()

    day = ledger.daily["2026-06-10"]
    assert day["on"]["secs"] == pytest.approx(3600.0)
    assert day["on"]["count"] == 1
    assert ledger.last_state == "off"
    assert c._previous_state == "on"
    assert c._dirty is True
    await c.async_shutdown()


async def test_live_fold_splits_across_midnight_counts_once(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """A visit spanning local midnight folds both days but counts once (§4)."""
    # The test hass runs in US/Pacific (UTC-7 in June); local midnight is 07:00Z.
    now = _utc(2026, 6, 10, 8, 0)
    c = await _prime(hass, all_states_config_entry, now, patch_recorder)
    ledger = c._ledger
    assert ledger is not None
    # Visit "on" from 06:30Z (23:30 06-09 PDT) to 07:30Z (00:30 06-10 PDT) —
    # straddling the 07:00Z local midnight, 1800 s each side.
    # No backfill seam (last_updated_day None): the fold owns both days, so it
    # writes each half. (When backfill HAS baked the start day, the fold skips it
    # — see test_live_fold_skips_already_backfilled_days.)
    ledger.last_updated_day = None
    ledger.last_state = "on"
    ledger.last_changed_ts = _utc(2026, 6, 10, 6, 30).isoformat()

    # The fold is synchronous inside _handle_state_change; assert immediately so
    # a background poll (real-clock) can't prune the June buckets first.
    event = _state_event("binary_sensor.front_door", "off", _utc(2026, 6, 10, 7, 30))
    with patch.object(c._debouncer, "async_call", new_callable=AsyncMock):
        c._handle_state_change(event)

    assert ledger.daily["2026-06-09"]["on"]["count"] == 1  # start day only
    assert ledger.daily["2026-06-10"]["on"]["count"] == 0  # continuation
    assert ledger.daily["2026-06-09"]["on"]["secs"] == pytest.approx(1800.0)
    assert ledger.daily["2026-06-10"]["on"]["secs"] == pytest.approx(1800.0)
    await hass.async_block_till_done()
    await c.async_shutdown()


async def test_live_fold_skips_already_backfilled_days(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """Restart mid-straddle: the pre-restart day is backfilled, so the fold must
    NOT re-add its seconds (the bucket-seam over-count L4 warned about).

    ``last_changed_ts`` still points at the visit's real pre-restart start, but
    ``last_updated_day`` shows the backfill already baked 2026-06-09 wholesale.
    The fold owns only 2026-06-10 forward: 06-09 keeps its backfilled value
    untouched, 06-10 gets the post-midnight seconds with no new count.
    """
    now = _utc(2026, 6, 10, 8, 0)
    c = await _prime(hass, all_states_config_entry, now, patch_recorder)
    ledger = c._ledger
    assert ledger is not None
    # Backfill already owns 06-09 (recorder value: on = 3600 s pre-midnight, 1 visit).
    ledger.last_updated_day = "2026-06-09"
    ledger.daily["2026-06-09"] = {"on": {"secs": 3600.0, "count": 1}}
    # Same visit as the straddle test: 06:30Z→07:30Z, 1800 s each side of 07:00Z.
    ledger.last_state = "on"
    ledger.last_changed_ts = _utc(2026, 6, 10, 6, 30).isoformat()

    event = _state_event("binary_sensor.front_door", "off", _utc(2026, 6, 10, 7, 30))
    with patch.object(c._debouncer, "async_call", new_callable=AsyncMock):
        c._handle_state_change(event)

    # 06-09 untouched (no double count of the pre-midnight seconds).
    assert ledger.daily["2026-06-09"]["on"]["secs"] == pytest.approx(3600.0)
    assert ledger.daily["2026-06-09"]["on"]["count"] == 1
    # 06-10 gets only the post-midnight tail, as a continuation (count 0).
    assert ledger.daily["2026-06-10"]["on"]["secs"] == pytest.approx(1800.0)
    assert ledger.daily["2026-06-10"]["on"]["count"] == 0
    await hass.async_block_till_done()
    await c.async_shutdown()


async def test_cumulative_frame_monotonic_across_midnight_straddle(
    hass: HomeAssistant,
    patch_recorder: Callable[[Any], None],
) -> None:
    """A visit held across local midnight with NO transition must not shed its
    pre-midnight tail from the closed-day frames (the beta4 ~0.7h midnight dip).

    Before midnight the open day is computed from the recorder today-slice
    (tail included via _overlay_open_visit); the instant the day closes, a
    cumulative/closed frame switches to the ledger bucket for that day — which
    _fold_visit has NOT written yet (the visit is still open, folded only on its
    next transition). So month/yesterday collapse. This asserts the invariant:
    the just-closed day's tracked seconds survive the midnight tick.
    """
    from custom_components.entity_state_tracker.const import (
        CONF_ENABLE_COMPLIANCE,
        CONF_ENTITY,
        CONF_FRAMES,
        CONF_MIN_STATE_DURATION,
        CONF_MODE,
        CONF_STATES,
        FRAMES,
        MODE_SPECIFIC,
    )

    # Enable the calendar frames that sum closed days (default fixture enables
    # only today/yesterday/24h/7d — none expose the closed-day seam on their own).
    flags = {f: f in ("today", "yesterday", "month") for f in FRAMES}
    entry = MockConfigEntry(
        version=1,
        domain=DOMAIN,
        title="Living Room — heat/auto",
        entry_id="est_midnight_straddle",
        data={
            CONF_ENTITY: "climate.living_room",
            CONF_MODE: MODE_SPECIFIC,
            CONF_STATES: ["heat", "auto"],
            CONF_ENABLE_COMPLIANCE: False,
            CONF_FRAMES: flags,
            CONF_MIN_STATE_DURATION: 0,
        },
    )

    # US/Pacific test tz: local midnight 06-10 = 07:00Z. Visit 'heat' opened
    # 06-09 13:00 PDT (20:00Z) and is HELD with no transition. Tick once before
    # midnight, once just after, with the recorder returning only that held row.
    open_start = _utc(2026, 6, 9, 20, 0)
    pre = _utc(2026, 6, 10, 6, 50)  # 23:50 PDT 06-09 — day still open
    post = _utc(2026, 6, 10, 7, 10)  # 00:10 PDT 06-10 — 06-09 just closed
    patch_recorder.mock.side_effect = lambda *a, **k: [_FakeState("heat", open_start)]

    def _tracked(data: TrackerData, frame: str) -> float:
        bs = data.frames[frame].breakdown_seconds
        return sum(bs.get(k, 0.0) for k in ("heat", "auto"))

    with patch.object(coord_mod.dt_util, "utcnow", return_value=pre):
        c = await _make_coordinator(hass, entry)
        await _first_refresh(hass, c)
        c._ledger.last_state = "heat"
        c._ledger.last_changed_ts = open_start.isoformat()
        data_pre = await c._async_update_data()
    month_pre = _tracked(data_pre, "month")

    with patch.object(coord_mod.dt_util, "utcnow", return_value=post):
        data_post = await c._async_update_data()
    month_post = _tracked(data_post, "month")
    yesterday_post = _tracked(data_post, "yesterday")

    await c.async_shutdown()

    # Invariant: the cumulative month frame is monotonic non-decreasing across the
    # midnight tick — the just-closed day's tracked time must not vanish. (modulo
    # <=1s seam rounding.) FAILS on 1318cfa: month collapses from the pre value to
    # ~the post-midnight slice only.
    assert month_post >= month_pre - 1.0, (
        f"month dropped across midnight: {month_pre:.0f}s -> {month_post:.0f}s"
    )
    # And the closed day lands in 'yesterday' rather than evaporating: the held
    # visit covered all of 06-09's open portion, so yesterday must be > 0.
    assert yesterday_post > 0.0, (
        f"yesterday collapsed to {yesterday_post:.0f}s after the day closed"
    )


def _midnight_straddle_entry(entry_id: str) -> MockConfigEntry:
    """A today+yesterday+month specific tracker for the straddle guard tests."""
    from custom_components.entity_state_tracker.const import (
        CONF_ENABLE_COMPLIANCE,
        CONF_ENTITY,
        CONF_FRAMES,
        CONF_MIN_STATE_DURATION,
        CONF_MODE,
        CONF_STATES,
        FRAMES,
        MODE_SPECIFIC,
    )

    flags = {f: f in ("today", "yesterday", "month") for f in FRAMES}
    return MockConfigEntry(
        version=1,
        domain=DOMAIN,
        title="Living Room — heat/auto",
        entry_id=entry_id,
        data={
            CONF_ENTITY: "climate.living_room",
            CONF_MODE: MODE_SPECIFIC,
            CONF_STATES: ["heat", "auto"],
            CONF_ENABLE_COMPLIANCE: False,
            CONF_FRAMES: flags,
            CONF_MIN_STATE_DURATION: 0,
        },
    )


async def test_straddle_carry_forward_when_same_state_recurred_earlier_that_day(
    hass: HomeAssistant,
    patch_recorder: Callable[[Any], None],
) -> None:
    """Open-visit carry must fire for a day ABOVE the fold watermark even when
    that day's bucket already holds the SAME state from an EARLIER closed visit.

    Regression for the midnight-dip, same-state-recurs variant: the old guard
    skipped the carry whenever the state NAME was already present for the day
    (``open_key in ledger_daily[day]``). But an earlier CLOSED visit of the same
    state leaves the name present while THIS still-open visit is unfolded, so the
    open tail was dropped and the cumulative frame dipped at the seam. The guard
    is now the fold watermark (``day > last_updated_day`` is owned by the live/
    carry path, matching ``_fold_visit``), so a same-state-recurs day above the
    watermark still gets the open tail.

    Consistent ledger: backfill last advanced the watermark to 06-08 (the open
    visit predates the last backfill). 06-09 is ABOVE the watermark, so the ledger
    does NOT own it — the only 06-09 ``heat`` seconds present are from an earlier
    CLOSED heat visit that live-folded that day (08:00-12:00 PDT = 14400s). The
    entity is then held ``heat`` open from 20:00 PDT 06-09 across midnight; that
    tail (20:00-24:00 PDT = 14400s) is unfolded and must be carried for 06-09.
    """
    open_start = _utc(2026, 6, 10, 3, 0)  # 20:00 PDT 06-09
    post = _utc(2026, 6, 10, 7, 10)  # 00:10 PDT 06-10 — 06-09 closed
    # Recorder off so first_refresh's backfill does NOT advance the watermark past
    # 06-08 (we pin a consistent pre-open-visit ledger by hand below).
    patch_recorder.mock.side_effect = lambda *a, **k: None

    entry = _midnight_straddle_entry("est_straddle_recurs")
    with patch.object(coord_mod.dt_util, "utcnow", return_value=post):
        c = await _make_coordinator(hass, entry)
        await _first_refresh(hass, c)
        # Watermark frozen at 06-08: 06-09 is above it (carry path owns 06-09).
        c._ledger.last_updated_day = "2026-06-08"
        # Earlier CLOSED heat visit already live-folded into 06-09 (08:00-12:00).
        c._ledger.daily["2026-06-09"] = {"heat": {"secs": 14400.0, "count": 1}}
        # Entity now held heat OPEN since 20:00 PDT 06-09 (unfolded tail).
        c._ledger.last_state = "heat"
        c._ledger.last_changed_ts = open_start.isoformat()
        data = await c._async_update_data()

    month_heat = data.frames["month"].breakdown_seconds.get("heat", 0.0)
    await c.async_shutdown()
    # 06-09: 14400 (earlier folded visit) + 14400 (open tail carried) = 28800s,
    # plus today's open slice (00:00-00:10 PDT = ~600s). The open tail must NOT be
    # dropped just because 'heat' was already present for 06-09.
    assert month_heat > 28000.0, (
        f"open tail dropped on same-state-recurs day: {month_heat:.0f}s"
    )
    assert month_heat < 30000.0, f"heat over-counted (double carry?): {month_heat:.0f}s"


async def test_straddle_no_double_count_when_state_already_folded(
    hass: HomeAssistant,
    patch_recorder: Callable[[Any], None],
) -> None:
    """When the open state is ALREADY folded for a closed day, the carry-forward
    must SKIP it (no double-count).

    06-09 already holds a 'heat' bucket (the visit's 06-09 portion was folded,
    e.g. by a prior backfill), and 'heat' is still the open state. The guard must
    not add the tail again for 06-09.
    """
    open_start = _utc(2026, 6, 9, 20, 0)
    post = _utc(2026, 6, 10, 7, 10)
    patch_recorder.mock.side_effect = lambda *a, **k: [_FakeState("heat", open_start)]

    entry = _midnight_straddle_entry("est_straddle_double")
    with patch.object(coord_mod.dt_util, "utcnow", return_value=post):
        c = await _make_coordinator(hass, entry)
        await _first_refresh(hass, c)
        # 'heat' ALREADY folded for 06-09 (whole open portion = 39600s).
        c._ledger.daily["2026-06-09"] = {"heat": {"secs": 39600.0, "count": 1}}
        c._ledger.last_state = "heat"
        c._ledger.last_changed_ts = open_start.isoformat()
        data = await c._async_update_data()

    month_heat = data.frames["month"].breakdown_seconds.get("heat", 0.0)
    await c.async_shutdown()
    # 06-09 heat (39600 from ledger) + 06-10 today slice (~600s), NOT 39600 twice.
    assert month_heat < 41000.0, (
        f"heat double-counted across the seam: {month_heat:.0f}s"
    )
    assert month_heat > 39000.0, f"heat under-counted: {month_heat:.0f}s"


async def test_live_fold_no_prior_state_is_noop_fold(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """First-ever transition (no prior state) records meta, folds nothing."""
    now = _utc(2026, 6, 10, 12, 0)
    c = await _prime(hass, all_states_config_entry, now, patch_recorder)
    ledger = c._ledger
    assert ledger is not None
    assert ledger.last_state is None

    event = _state_event("binary_sensor.front_door", "on", _utc(2026, 6, 10, 12, 0))
    with patch.object(c._debouncer, "async_call", new_callable=AsyncMock):
        c._handle_state_change(event)

    assert ledger.last_state == "on"
    assert c._previous_state is None
    # No fold happened: no day bucket gained an "on" row.
    assert all("on" not in day for day in ledger.daily.values())
    await hass.async_block_till_done()
    await c.async_shutdown()


async def test_transition_stamps_last_entered_and_exited(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """A transition A→B stamps last_exited[A] and last_entered[B] at now (§3)."""
    now = _utc(2026, 6, 10, 12, 0)
    c = await _prime(hass, all_states_config_entry, now, patch_recorder)
    ledger = c._ledger
    assert ledger is not None
    ledger.last_state = "on"
    ledger.last_changed_ts = _utc(2026, 6, 10, 11, 0).isoformat()
    # Invariant: the current state is always in _seen (seeded from the ledger at
    # setup via _ledger_seen_states, which includes last_state). Mirror that here
    # since the test sets last_state directly — the stamp is gated on _seen so the
    # unique-state-per-transition cap also bounds last_entered/last_exited.
    c._seen.add("on")

    changed = _utc(2026, 6, 10, 12, 0)
    event = _state_event("binary_sensor.front_door", "off", changed)
    with patch.object(c._debouncer, "async_call", new_callable=AsyncMock):
        c._handle_state_change(event)

    # Exit of the state we left + entry of the state we moved to, both at now.
    assert ledger.last_exited["on"] == changed.isoformat()
    assert ledger.last_entered["off"] == changed.isoformat()
    # The state we entered has no exit yet; the one we left keeps its entry unset
    # (it was seeded before these fields existed in this test).
    assert "off" not in ledger.last_exited
    await hass.async_block_till_done()
    await c.async_shutdown()


async def test_stamps_bounded_by_seen_cap(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """last_entered/last_exited never grow past _SEEN_CAP distinct states.

    Regression guard: a unique-state-per-transition entity used to grow these
    persisted dicts without bound, defeating the _SEEN_CAP that protects _seen.
    Drive more than _SEEN_CAP distinct states and assert both dicts stay capped.
    """
    now = _utc(2026, 6, 10, 12, 0)
    c = await _prime(hass, all_states_config_entry, now, patch_recorder)
    ledger = c._ledger
    assert ledger is not None

    with patch.object(c._debouncer, "async_call", new_callable=AsyncMock):
        for i in range(_SEEN_CAP + 25):
            changed = now + dt.timedelta(seconds=i)
            event = _state_event("binary_sensor.front_door", f"s{i}", changed)
            c._handle_state_change(event)

    assert len(c._seen) <= _SEEN_CAP
    assert len(ledger.last_entered) <= _SEEN_CAP
    assert len(ledger.last_exited) <= _SEEN_CAP
    await hass.async_block_till_done()
    await c.async_shutdown()


async def test_first_transition_stamps_entry_only(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """First-ever transition (no prior state) stamps last_entered, not exited."""
    now = _utc(2026, 6, 10, 12, 0)
    c = await _prime(hass, all_states_config_entry, now, patch_recorder)
    ledger = c._ledger
    assert ledger is not None
    assert ledger.last_state is None

    changed = _utc(2026, 6, 10, 12, 0)
    event = _state_event("binary_sensor.front_door", "on", changed)
    with patch.object(c._debouncer, "async_call", new_callable=AsyncMock):
        c._handle_state_change(event)

    assert ledger.last_entered["on"] == changed.isoformat()
    # No prior state → nothing exited.
    assert ledger.last_exited == {}
    await hass.async_block_till_done()
    await c.async_shutdown()


async def test_live_fold_ignores_none_new_state(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """An event with new_state=None (entity removed) is ignored."""
    now = _utc(2026, 6, 10, 12, 0)
    c = await _prime(hass, all_states_config_entry, now, patch_recorder)
    event = Event(
        "state_changed",
        {"entity_id": "binary_sensor.front_door", "new_state": None},
    )
    c._handle_state_change(event)
    await hass.async_block_till_done()
    assert c._ledger is not None
    assert c._ledger.last_state is None
    assert c._dirty is False
    await c.async_shutdown()


async def test_live_fold_naive_last_changed_gets_utc(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """A naive ``new_state.last_changed`` is coerced to UTC before the fold."""
    now = _utc(2026, 6, 10, 12, 0)
    c = await _prime(hass, all_states_config_entry, now, patch_recorder)
    ledger = c._ledger
    assert ledger is not None
    ledger.last_state = "on"
    ledger.last_changed_ts = _utc(2026, 6, 10, 11, 0).isoformat()

    # Naive datetime (no tzinfo) exercises the tz-coercion branch — intentional.
    naive = dt.datetime(2026, 6, 10, 12, 0)  # noqa: DTZ001
    event = Event(
        "state_changed",
        {
            "entity_id": "binary_sensor.front_door",
            "new_state": State("binary_sensor.front_door", "off", last_changed=naive),
        },
    )
    with patch.object(c._debouncer, "async_call", new_callable=AsyncMock):
        c._handle_state_change(event)
        await hass.async_block_till_done()
    assert ledger.daily["2026-06-10"]["on"]["secs"] == pytest.approx(3600.0)
    await c.async_shutdown()


# --------------------------------------------------------------------------- #
# Live-fold glitch filter parity with accumulate_blocks (C2)
# --------------------------------------------------------------------------- #


async def test_live_fold_glitch_matches_backfill(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """C2: a sub-``min_state_duration`` live visit does not inflate the ledger —
    it merges into the preceding state, byte-for-byte matching what a recorder
    backfill (``accumulate_blocks``) would have produced from the same rows."""
    now = _utc(2026, 6, 10, 12, 0)
    c = await _prime(hass, all_states_config_entry, now, patch_recorder)
    c.min_state_duration = 60.0  # 60 s glitch threshold
    ledger = c._ledger
    assert ledger is not None

    # Row timeline (all inside 2026-06-10, same local day):
    #   on   @ 10:00:00  (held 60 min → survives)
    #   off  @ 11:00:00  (held 30 s   → GLITCH, < 60 s)
    #   on   @ 11:00:30  (held 30 min → survives, coalesces back into "on")
    #   off  @ 11:30:30  (final open)
    t_on1 = _utc(2026, 6, 10, 10, 0, 0)
    t_off_glitch = _utc(2026, 6, 10, 11, 0, 0)
    t_on2 = _utc(2026, 6, 10, 11, 0, 30)
    t_off_final = _utc(2026, 6, 10, 11, 30, 30)

    ledger.last_state = "on"
    ledger.last_changed_ts = t_on1.isoformat()
    with patch.object(c._debouncer, "async_call", new_callable=AsyncMock):
        for new, changed in (
            ("off", t_off_glitch),
            ("on", t_on2),
            ("off", t_off_final),
        ):
            c._handle_state_change(
                _state_event("binary_sensor.front_door", new, changed)
            )
    await hass.async_block_till_done()

    # What a backfill would write for the same rows over the same window.
    rows = [
        _FakeState("on", t_on1),
        _FakeState("off", t_off_glitch),
        _FakeState("on", t_on2),
        _FakeState("off", t_off_final),
    ]
    # Window opens an hour BEFORE the first row so `on @ 10:00` is a genuine
    # entry (a first row at window_start would be a continuation, count 0).
    window_start = t_on1 - dt.timedelta(hours=1)
    expected = coord_mod.accumulate_blocks(rows, window_start, t_off_final, 60.0, now)

    live = ledger.daily["2026-06-10"]
    # The glitch "off" never earns its own secs/count; "on" absorbs it.
    assert "off" not in live or live.get("off", {}).get("count", 0) == 0
    assert live["on"]["count"] == expected["on"]["count"] == 1
    assert live["on"]["secs"] == pytest.approx(expected["on"]["secs"])
    await c.async_shutdown()


async def test_live_fold_leading_glitch_dropped(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """C2: a glitch with no preceding surviving visit is unattributable — dropped
    from both secs and count (matches ``accumulate_blocks``' leading-glitch rule)."""
    now = _utc(2026, 6, 10, 12, 0)
    c = await _prime(hass, all_states_config_entry, now, patch_recorder)
    c.min_state_duration = 60.0
    ledger = c._ledger
    assert ledger is not None
    # First-ever visit "on" held only 10 s → leading glitch, no predecessor.
    ledger.last_state = "on"
    ledger.last_changed_ts = _utc(2026, 6, 10, 11, 0, 0).isoformat()
    with patch.object(c._debouncer, "async_call", new_callable=AsyncMock):
        c._handle_state_change(
            _state_event(
                "binary_sensor.front_door", "off", _utc(2026, 6, 10, 11, 0, 10)
            )
        )
    await hass.async_block_till_done()
    # Nothing folded: the leading glitch dropped, no "on" secs recorded.
    assert all("on" not in day for day in ledger.daily.values())
    await c.async_shutdown()


async def test_live_fold_min_zero_no_regression(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """C2 regression: with min_state_duration == 0 every visit survives and is
    counted — a short visit still gets its own secs+count (unchanged behaviour)."""
    now = _utc(2026, 6, 10, 12, 0)
    c = await _prime(hass, all_states_config_entry, now, patch_recorder)
    assert c.min_state_duration == 0
    ledger = c._ledger
    assert ledger is not None
    ledger.last_state = "on"
    ledger.last_changed_ts = _utc(2026, 6, 10, 11, 0, 0).isoformat()
    with patch.object(c._debouncer, "async_call", new_callable=AsyncMock):
        # 5-second visit — would be a glitch if a threshold applied.
        c._handle_state_change(
            _state_event("binary_sensor.front_door", "off", _utc(2026, 6, 10, 11, 0, 5))
        )
    await hass.async_block_till_done()
    assert ledger.daily["2026-06-10"]["on"]["secs"] == pytest.approx(5.0)
    assert ledger.daily["2026-06-10"]["on"]["count"] == 1
    await c.async_shutdown()


async def test_fold_visit_empty_interval_is_noop(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """A zero/reversed interval yields no segments and folds nothing (guard)."""
    now = _utc(2026, 6, 10, 12, 0)
    c = await _prime(hass, all_states_config_entry, now, patch_recorder)
    ledger = c._ledger
    assert ledger is not None
    ts = _utc(2026, 6, 10, 11, 0)
    before = {d: dict(rows) for d, rows in ledger.daily.items()}
    c._fold_visit(ledger, "on", ts, ts)  # end == start → no segments
    # Nothing folded: the buckets are byte-for-byte unchanged, no "on" row.
    assert ledger.daily == before
    assert all("on" not in rows for rows in ledger.daily.values())
    assert c._last_fold is None
    await c.async_shutdown()


# --------------------------------------------------------------------------- #
# New-state announcement (all_states)
# --------------------------------------------------------------------------- #


async def test_new_state_fires_event_and_logs(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """First-seen state in all_states mode fires EVENT_NEW_STATE with an exact
    payload and logs at INFO (fresh list, block, filtered any())."""
    now = _utc(2026, 6, 10, 12, 0)
    c = await _prime(hass, all_states_config_entry, now, patch_recorder)

    events: list[Event] = []
    hass.bus.async_listen(EVENT_NEW_STATE, events.append)

    event = _state_event("binary_sensor.front_door", "on", _utc(2026, 6, 10, 12, 0))
    with (
        patch.object(c._debouncer, "async_call", new_callable=AsyncMock),
        caplog.at_level(logging.INFO),
    ):
        c._handle_state_change(event)
        await hass.async_block_till_done()

    assert any(
        e.data
        == {
            "entry_id": c._entry_id,
            "entity_id": "binary_sensor.front_door",
            "state": "on",
        }
        for e in events
    )
    assert "new state" in caplog.text
    await c.async_shutdown()


async def test_new_state_not_fired_when_already_seen(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """A state already in the ledger does not re-announce."""
    now = _utc(2026, 6, 10, 12, 0)
    c = await _prime(hass, all_states_config_entry, now, patch_recorder)
    assert c._ledger is not None
    c._ledger.daily = {"2026-06-09": {"on": {"secs": 10.0, "count": 1}}}
    c._seen.add("on")  # the durable seen-set already carries this state

    events: list[Event] = []
    hass.bus.async_listen(EVENT_NEW_STATE, events.append)

    event = _state_event("binary_sensor.front_door", "on", _utc(2026, 6, 10, 12, 0))
    with patch.object(c._debouncer, "async_call", new_callable=AsyncMock):
        c._handle_state_change(event)
        await hass.async_block_till_done()

    assert not any(e.data["state"] == "on" for e in events)
    await c.async_shutdown()


async def test_seen_states_seeded_from_existing_ledger(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """C3: a restart that loads a ledger with existing daily buckets seeds the
    durable seen-set from that history, so those states never re-announce."""
    now = _utc(2026, 6, 10, 12, 0)
    all_states_config_entry.add_to_hass(hass)
    c = EntityStateTrackerCoordinator(hass, all_states_config_entry)
    # Pre-populate the store as if a prior session had recorded these states.
    await c.store.get_or_create_tracker(
        c._entry_id, c.entity_id, c.mode, c.tracked_states, c.target_states
    )
    await c.store.replace_day(
        c._entry_id, "2026-06-09", {"on": {"secs": 100.0, "count": 1}}
    )
    patch_recorder([])
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        await _first_refresh(hass, c)
    # The seed reads the loaded ledger's daily buckets (exercises the loop).
    assert "on" in c._seen
    await c.async_shutdown()


async def test_new_state_not_reannounced_after_prune(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """C3: a state seen once, then aged out of every retained daily bucket by a
    prune, must NOT re-announce when it recurs — the durable seen-set survives
    prune even though ``ledger.daily`` does not."""
    now = _utc(2026, 6, 10, 12, 0)
    c = await _prime(hass, all_states_config_entry, now, patch_recorder)
    ledger = c._ledger
    assert ledger is not None

    events: list[Event] = []
    hass.bus.async_listen(EVENT_NEW_STATE, events.append)

    # 1) First occurrence of "cool" (arriving as the new state) announces and
    #    lands in the durable seen-set.
    with patch.object(c._debouncer, "async_call", new_callable=AsyncMock):
        c._handle_state_change(
            _state_event("binary_sensor.front_door", "cool", _utc(2026, 6, 10, 11, 0))
        )
        await hass.async_block_till_done()
    assert any(e.data["state"] == "cool" for e in events)
    assert "cool" in c._seen

    # 2) Prune wipes ALL daily buckets AND drops "cool" from last_state, so the
    #    old ledger-derived membership would no longer contain "cool".
    ledger.daily.clear()
    ledger.last_state = "off"
    ledger.last_changed_ts = _utc(2026, 6, 10, 11, 45).isoformat()
    assert "cool" not in c._ledger_seen_states(ledger)  # ledger forgot it
    assert "cool" in c._seen  # but the durable set did not

    # 3) "cool" recurs as a new state — must NOT re-announce.
    events.clear()
    with patch.object(c._debouncer, "async_call", new_callable=AsyncMock):
        c._handle_state_change(
            _state_event("binary_sensor.front_door", "cool", _utc(2026, 6, 10, 11, 50))
        )
        await hass.async_block_till_done()
    assert not any(e.data["state"] == "cool" for e in events)
    await c.async_shutdown()


async def test_new_state_specific_mode_no_event(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """Specific-states mode never announces new states."""
    now = _utc(2026, 6, 10, 12, 0)
    c = await _prime(hass, specific_config_entry, now, patch_recorder)

    events: list[Event] = []
    hass.bus.async_listen(EVENT_NEW_STATE, events.append)

    event = _state_event("climate.living_room", "cool", _utc(2026, 6, 10, 12, 0))
    with patch.object(c._debouncer, "async_call", new_callable=AsyncMock):
        c._handle_state_change(event)
        await hass.async_block_till_done()

    assert not any(e.data.get("state") == "cool" for e in events)
    await c.async_shutdown()


async def test_new_state_fires_event_no_notification(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """New-state announcement fires the event but raises NO persistent notification."""
    now = _utc(2026, 6, 10, 12, 0)
    c = await _prime(hass, all_states_config_entry, now, patch_recorder)

    fired: list[Any] = []
    hass.bus.async_listen(coord_mod.EVENT_NEW_STATE, lambda e: fired.append(e))

    event = _state_event("binary_sensor.front_door", "on", _utc(2026, 6, 10, 12, 0))
    with (
        patch(
            "homeassistant.components.persistent_notification.async_create"
        ) as mock_notify,
        patch.object(c._debouncer, "async_call", new_callable=AsyncMock),
    ):
        c._handle_state_change(event)
        await hass.async_block_till_done()

    assert not mock_notify.called  # event-only: no HA notification
    assert any(e.data.get("state") == "on" for e in fired)  # event did fire
    await c.async_shutdown()


async def test_seen_set_capped_stops_announcing(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """Past the _seen cap, a new state neither grows _seen nor announces (S4)."""
    now = _utc(2026, 6, 10, 12, 0)
    c = await _prime(hass, all_states_config_entry, now, patch_recorder)
    # Fill _seen to the cap so the next distinct state trips the guard.
    c._seen = {f"s{i}" for i in range(coord_mod._SEEN_CAP)}

    event = _state_event(
        "binary_sensor.front_door", "brand_new", _utc(2026, 6, 10, 12, 0)
    )
    with (
        patch(
            "homeassistant.components.persistent_notification.async_create"
        ) as mock_notify,
        patch.object(c._debouncer, "async_schedule_call"),
    ):
        c._handle_state_change(event)
        await hass.async_block_till_done()

    assert not mock_notify.called  # capped → no announcement
    assert "brand_new" not in c._seen  # not tracked
    assert len(c._seen) == coord_mod._SEEN_CAP  # bounded, no growth
    assert c._seen_cap_hit is True  # one-time warning latch set
    # A second over-cap state does not re-log (latch already set) or grow.
    with patch.object(c._debouncer, "async_schedule_call"):
        c._handle_state_change(
            _state_event(
                "binary_sensor.front_door", "another_new", _utc(2026, 6, 10, 12, 1)
            )
        )
    assert len(c._seen) == coord_mod._SEEN_CAP
    await c.async_shutdown()


# --------------------------------------------------------------------------- #
# Poll — _async_update_data
# --------------------------------------------------------------------------- #


async def test_update_data_assembles_tracker_data(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """_async_update_data returns TrackerData with a FrameResult per frame."""
    now = _utc(2026, 6, 10, 12, 0)
    patch_recorder([_FakeState("heat", _utc(2026, 6, 10, 0, 0))])
    c = await _make_coordinator(hass, specific_config_entry)
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        await _first_refresh(hass, c)
        c._ledger.last_state = "heat"
        c._ledger.last_changed_ts = _utc(2026, 6, 10, 6, 0).isoformat()
        data = await c._async_update_data()

    assert isinstance(data, TrackerData)
    assert set(data.frames) == set(c.enabled_frames)
    assert data.last_state == "heat"
    await c.async_shutdown()


async def test_update_data_queries_recorder_once_per_tick(
    hass: HomeAssistant,
    patch_recorder: Callable[[Any], None],
) -> None:
    """One shared today-slice query per tick regardless of frame count (P2).

    The query spans the earliest open-frame start — the deepest rolling frame's
    recorder floor (window start clamped to retention) or today-midnight — and
    every open frame accumulates its sub-window from that one list; closed
    frames read the ledger only. So an 11-frame tracker makes ONE recorder
    call, not eleven, and its start reaches back to the rolling floor (F-21).
    """
    from custom_components.entity_state_tracker.const import (
        CONF_ENTITY as _CE,
    )
    from custom_components.entity_state_tracker.const import (
        CONF_FRAMES as _CF,
    )
    from custom_components.entity_state_tracker.const import (
        CONF_MIN_STATE_DURATION as _CM,
    )
    from custom_components.entity_state_tracker.const import (
        CONF_MODE as _CMO,
    )
    from custom_components.entity_state_tracker.const import (
        FRAMES as _FR,
    )
    from custom_components.entity_state_tracker.const import (
        MODE_ALL as _MA,
    )

    entry = MockConfigEntry(
        version=1,
        domain=DOMAIN,
        title="All frames",
        data={
            _CE: "binary_sensor.front_door",
            _CMO: _MA,
            _CF: {frame: True for frame in _FR},  # every frame enabled
            _CM: 0,
        },
        entry_id="est_all_frames_entry",
        unique_id=f"{DOMAIN}_binary_sensor.front_door_{_MA}",
    )
    now = _utc(2026, 6, 10, 12, 0)
    patch_recorder([_FakeState("on", _utc(2026, 6, 10, 0, 0))])
    c = await _make_coordinator(hass, entry)
    retention = now - dt.timedelta(days=10)  # HA default keep_days
    with (
        patch.object(coord_mod.dt_util, "utcnow", return_value=now),
        patch.object(c, "_recorder_retention_start", return_value=retention),
    ):
        await _first_refresh(hass, c)
        assert len(c.enabled_frames) == 11  # all frames on (incl. 365d)
        patch_recorder.mock.reset_mock()  # type: ignore[attr-defined]
        await c._async_update_data()
    # ≤2 per the contract; the shared-slice design makes it exactly 1.
    assert patch_recorder.mock.await_count <= 2  # type: ignore[attr-defined]
    assert patch_recorder.mock.await_count == 1  # type: ignore[attr-defined]
    # 365d/30d floors clamp to retention, snapped UP to the next local midnight
    # (F-02: the ledger owns the whole retention-start day) — still earlier than
    # today-midnight and 24h/7d, so it is the single query's start (F-21).
    _hass, _eid, start_utc, end_utc = patch_recorder.mock.await_args.args  # type: ignore[attr-defined]
    assert (start_utc, end_utc) == (coord_mod.next_local_midnight(retention, c.tz), now)
    await c.async_shutdown()


async def test_update_data_survives_disk_write_failure(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """A failed persist does not discard the computed frames (S9).

    In-memory is truth (§8); a disk hiccup must not flap the sensors — the tick
    still returns a valid TrackerData rather than propagating the error.
    """
    now = _utc(2026, 6, 10, 12, 0)
    patch_recorder([_FakeState("heat", _utc(2026, 6, 10, 0, 0))])
    c = await _make_coordinator(hass, specific_config_entry)
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        await _first_refresh(hass, c)
        c._ledger.last_state = "heat"
        c._ledger.last_changed_ts = _utc(2026, 6, 10, 6, 0).isoformat()
        c._dirty = True  # force the flush to hit store.save
        with patch.object(
            c.store, "save", new_callable=AsyncMock, side_effect=OSError("disk full")
        ):
            data = await c._async_update_data()  # must NOT raise
    assert isinstance(data, TrackerData)
    assert set(data.frames) == set(c.enabled_frames)
    assert data.last_state == "heat"  # ledger intact in memory
    await c.async_shutdown()


async def test_update_data_single_disk_write_on_prune(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """Prune mutates in-memory; the single flush is the only disk write (P4).

    A stale bucket used to be dropped by store.prune_days' own save AND then
    re-saved by the flush — two writes per roll-over tick. Now prune is
    in-memory and one flush persists.
    """
    now = _utc(2026, 6, 10, 12, 0)
    patch_recorder([_FakeState("heat", _utc(2026, 6, 10, 0, 0))])
    c = await _make_coordinator(hass, specific_config_entry)
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        await _first_refresh(hass, c)
        # A bucket far in the past that prune_cutoff will drop.
        c._ledger.daily["2020-01-01"] = {"heat": {"secs": 60.0, "count": 1}}
        c._ledger.last_state = "heat"
        c._ledger.last_changed_ts = _utc(2026, 6, 10, 6, 0).isoformat()
        c._dirty = True
        with patch.object(c.store, "save", new_callable=AsyncMock) as mock_save:
            await c._async_update_data()
    assert "2020-01-01" not in c._ledger.daily  # pruned in-memory
    assert mock_save.await_count == 1  # exactly one disk write, not two
    await c.async_shutdown()


async def test_update_data_uses_prior_dominant(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """A second refresh feeds the prior dominant back into compute_frame."""
    now = _utc(2026, 6, 10, 12, 0)
    patch_recorder([_FakeState("on", _utc(2026, 6, 10, 0, 0))])
    c = await _make_coordinator(hass, all_states_config_entry)
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        await _first_refresh(hass, c)
        first = c.data.frames["today"].dominant
        assert first == "on"
        data2 = await c._async_update_data()
    assert data2.frames["today"].dominant == "on"
    await c.async_shutdown()


async def test_update_data_lazy_creates_ledger(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """_async_update_data recreates the ledger if called with none loaded."""
    now = _utc(2026, 6, 10, 12, 0)
    patch_recorder([])
    c = await _make_coordinator(hass, specific_config_entry)
    assert c._ledger is None
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        data = await c._async_update_data()
    assert c._ledger is not None
    assert isinstance(data, TrackerData)


# --------------------------------------------------------------------------- #
# Recorder-off fallback + Repair issue
# --------------------------------------------------------------------------- #


async def test_recorder_off_fallback_and_issue_once(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """Recorder off → live-only fallback + Repair issue raised exactly once."""
    now = _utc(2026, 6, 10, 12, 0)
    patch_recorder(None)
    c = await _make_coordinator(hass, specific_config_entry)
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        await _first_refresh(hass, c)
        c._ledger.last_state = "heat"
        c._ledger.last_changed_ts = _utc(2026, 6, 10, 6, 0).isoformat()
        # First live-only tick raises the issue.
        await c._async_update_data()
        reg = ir.async_get(hass)
        assert reg.async_get_issue(DOMAIN, _RECORDER_OFF_ISSUE) is not None
        assert hass.data[DOMAIN][_RECORDER_OFF_ISSUE] is True
        # Second tick must NOT re-raise (guard flag).
        with patch.object(ir, "async_create_issue") as mock_create:
            data = await c._async_update_data()
        mock_create.assert_not_called()
    # Today frame carries the "heat" slice from live meta.
    assert data.frames["today"].breakdown_seconds.get("heat", 0) > 0
    await c.async_shutdown()


async def test_recorder_off_issue_guard_short_circuits(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
) -> None:
    """A pre-set flag short-circuits _raise_recorder_off_issue (branch guard)."""
    c = await _make_coordinator(hass, specific_config_entry)
    hass.data.setdefault(DOMAIN, {})[_RECORDER_OFF_ISSUE] = True
    with patch.object(ir, "async_create_issue") as mock_create:
        c._raise_recorder_off_issue()
    assert not mock_create.called


async def test_recorder_recovery_clears_issue(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """C1: recorder off → issue raised; recorder back → issue deleted + flag
    cleared; a subsequent healthy tick does not re-raise."""
    now = _utc(2026, 6, 10, 12, 0)
    patch_recorder(None)
    c = await _make_coordinator(hass, specific_config_entry)
    reg = ir.async_get(hass)
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        await _first_refresh(hass, c)
        c._ledger.last_state = "heat"
        c._ledger.last_changed_ts = _utc(2026, 6, 10, 6, 0).isoformat()
        # Recorder off: issue raised, flag set.
        await c._async_update_data()
        assert reg.async_get_issue(DOMAIN, _RECORDER_OFF_ISSUE) is not None
        assert hass.data[DOMAIN][_RECORDER_OFF_ISSUE] is True

        # Recorder comes back: the next healthy tick deletes the issue + clears
        # the flag so recovery is reflected in Repairs.
        patch_recorder([_FakeState("heat", _utc(2026, 6, 10, 0, 0))])
        await c._async_update_data()
        assert reg.async_get_issue(DOMAIN, _RECORDER_OFF_ISSUE) is None
        assert hass.data[DOMAIN][_RECORDER_OFF_ISSUE] is False

        # A further healthy tick must not attempt a redundant delete (guard).
        with patch.object(ir, "async_delete_issue") as mock_delete:
            await c._async_update_data()
        mock_delete.assert_not_called()
    await c.async_shutdown()


async def test_live_today_blocks_from_ledger_meta(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
) -> None:
    """Recorder-off fallback derives today's open block from ledger meta."""
    c = await _make_coordinator(hass, specific_config_entry)
    await c.store.get_or_create_tracker(
        c._entry_id, c.entity_id, c.mode, c.tracked_states, c.target_states
    )
    c._ledger = (await c.store.load()).trackers[c._entry_id]
    c._ledger.last_state = "heat"
    c._ledger.last_changed_ts = _utc(2026, 6, 10, 11, 0).isoformat()
    now = _utc(2026, 6, 10, 12, 0)
    start = _utc(2026, 6, 10, 0, 0)
    blocks = c._live_today_blocks(c._ledger, start, now, now)
    # 11:00 → 12:00 = 3600 s of heat.
    assert blocks == {"heat": {"secs": pytest.approx(3600.0), "count": 1}}


async def test_live_today_blocks_falls_back_to_live_state(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
) -> None:
    """With no ledger meta, the fallback reads hass.states for the open block."""
    c = await _make_coordinator(hass, specific_config_entry)
    await c.store.get_or_create_tracker(
        c._entry_id, c.entity_id, c.mode, c.tracked_states, c.target_states
    )
    c._ledger = (await c.store.load()).trackers[c._entry_id]  # last_state None
    hass.states.async_set("climate.living_room", "heat")
    # The live state's last_changed is the real clock; frame the window around it
    # so its slice lands inside (the fallback reads hass.states, not the ledger).
    live = hass.states.get("climate.living_room")
    now = live.last_changed + dt.timedelta(hours=1)
    start = live.last_changed - dt.timedelta(hours=1)
    blocks = c._live_today_blocks(c._ledger, start, now, now)
    assert "heat" in blocks
    assert blocks["heat"]["secs"] > 0


async def test_live_today_blocks_empty_when_no_state(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
) -> None:
    """Fallback yields {} when there is neither ledger meta nor a live state."""
    c = await _make_coordinator(hass, specific_config_entry)
    await c.store.get_or_create_tracker(
        c._entry_id, c.entity_id, c.mode, c.tracked_states, c.target_states
    )
    c._ledger = (await c.store.load()).trackers[c._entry_id]
    now = _utc(2026, 6, 10, 12, 0)
    start = _utc(2026, 6, 10, 0, 0)
    assert c._live_today_blocks(c._ledger, start, now, now) == {}


async def test_live_today_blocks_zero_seconds(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
) -> None:
    """A visit whose start is at/after the window end yields {} (secs<=0)."""
    c = await _make_coordinator(hass, specific_config_entry)
    await c.store.get_or_create_tracker(
        c._entry_id, c.entity_id, c.mode, c.tracked_states, c.target_states
    )
    c._ledger = (await c.store.load()).trackers[c._entry_id]
    c._ledger.last_state = "heat"
    now = _utc(2026, 6, 10, 12, 0)
    c._ledger.last_changed_ts = now.isoformat()  # block_start == end → 0 s
    assert c._live_today_blocks(c._ledger, _utc(2026, 6, 10, 0, 0), now, now) == {}


# --------------------------------------------------------------------------- #
# Fix 1 — overlay the live open visit (recorder-commit lag)
# --------------------------------------------------------------------------- #


async def _ledger_coordinator(
    hass: HomeAssistant, entry: MockConfigEntry
) -> EntityStateTrackerCoordinator:
    """A coordinator with a freshly-created, held ledger (no first refresh)."""
    c = await _make_coordinator(hass, entry)
    await c.store.get_or_create_tracker(
        c._entry_id, c.entity_id, c.mode, c.tracked_states, c.target_states
    )
    c._ledger = (await c.store.load()).trackers[c._entry_id]
    return c


async def test_overlay_recorder_lag_injects_open_visit(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
) -> None:
    """Recorder trails at the PRIOR state; overlay injects the ledger open visit.

    The current state gets its own block (~5 s), the prior state's tail is
    trimmed back to the visit start, Σsecs equals the covered window, and the
    injected state is counted exactly once (its single trailing block).
    """
    c = await _ledger_coordinator(hass, all_states_config_entry)
    start = _utc(2026, 6, 10, 0, 0)
    now = _utc(2026, 6, 10, 12, 0, 5)
    # Recorder committed only the prior visit ("off" since midnight); it wrongly
    # extends to now because the "on" row (entered 5 s ago) is not yet committed.
    states = [_FakeState("off", start)]
    c._ledger.last_state = "on"
    c._ledger.last_changed_ts = _utc(2026, 6, 10, 12, 0).isoformat()

    overlaid = c._overlay_open_visit(states, c._ledger, start, now)
    blocks = coord_mod.accumulate_blocks(overlaid, start, now, 0.0, now)

    assert blocks["on"]["secs"] == pytest.approx(5.0)
    assert blocks["on"]["count"] == 1  # counted once, not doubled
    assert blocks["off"]["secs"] == pytest.approx((now - start).total_seconds() - 5.0)
    total = sum(b["secs"] for b in blocks.values())
    assert total == pytest.approx((now - start).total_seconds())


async def test_overlay_trusts_recorder_over_stale_restored_anchor(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
) -> None:
    """Prod 0.3.1 boot blip: before the STARTED replay, the restored anchor ('on'
    since 06:00) is stale while the recorder already holds the shutdown marker.
    Painting 'on' over it credited the restart gap to 'on' for a tick (+80 s),
    then the replay corrected it (-78 s). A real recorder row after the open
    visit start means the ledger is the stale side: trust the recorder."""
    c = await _ledger_coordinator(hass, all_states_config_entry)
    start = _utc(2026, 6, 10, 0, 0)
    now = _utc(2026, 6, 10, 9, 49)
    states = [
        _FakeState("on", start),
        _FakeState("unavailable", _utc(2026, 6, 10, 9, 47)),
    ]
    c._ledger.last_state = "on"
    c._ledger.last_changed_ts = _utc(2026, 6, 10, 6, 0).isoformat()
    assert c._overlay_open_visit(states, c._ledger, start, now) is states


async def test_overlay_commit_lag_after_quick_unavailable_keeps_it(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
) -> None:
    """Prod 0.3.1 one-tick dip: 'on' -> 'unavailable' -> 'unknown' within the
    recorder's commit lag. The trailing 'unavailable' row was dropped as a
    shutdown marker, so 'on' was credited until 'unknown' (+10 s), then dipped
    once the recorder caught up. It now stays its own block."""
    c = await _ledger_coordinator(hass, all_states_config_entry)
    start = _utc(2026, 6, 10, 0, 0)
    t1 = _utc(2026, 6, 10, 10, 52, 20)
    t2 = _utc(2026, 6, 10, 10, 52, 31)
    now = _utc(2026, 6, 10, 10, 52, 32)
    states = [_FakeState("on", start), _FakeState("unavailable", t1)]
    c._ledger.last_state = "unknown"
    c._ledger.last_changed_ts = t2.isoformat()
    windowed = await _windowed(c, states, start, now)
    blocks = coord_mod.accumulate_blocks(windowed, start, now, 0.0, now)
    assert blocks["on"]["secs"] == pytest.approx((t1 - start).total_seconds())
    assert blocks["unavailable"]["secs"] == pytest.approx(11.0)
    assert blocks["unknown"]["secs"] == pytest.approx(1.0)


async def _windowed(c, states, start, now):  # type: ignore[no-untyped-def]
    """Run the real per-tick normalisation (_window_states) on fixed rows."""
    with patch.object(
        coord_mod, "query_recorder", AsyncMock(return_value=list(states))
    ):
        return await c._window_states(c._ledger, start, now)


async def test_overlay_no_double_count_when_recorder_caught_up(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
) -> None:
    """Trailing recorder row already == ledger open visit → overlay no-ops."""
    c = await _ledger_coordinator(hass, all_states_config_entry)
    start = _utc(2026, 6, 10, 0, 0)
    now = _utc(2026, 6, 10, 12, 0, 5)
    open_ts = _utc(2026, 6, 10, 12, 0)
    states = [_FakeState("off", start), _FakeState("on", open_ts)]
    c._ledger.last_state = "on"
    c._ledger.last_changed_ts = open_ts.isoformat()

    overlaid = c._overlay_open_visit(states, c._ledger, start, now)
    assert overlaid is states  # untouched, no synthetic row appended
    blocks = coord_mod.accumulate_blocks(overlaid, start, now, 0.0, now)
    assert blocks["on"]["count"] == 1


async def test_overlay_straddle_midnight_open_visit_not_recounted(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
) -> None:
    """open_ts < today_midnight → today slice is a leading continuation (count 0).

    The visit began yesterday; the ledger owns its count on its start day, so
    the today slice must contribute secs but no count.
    """
    c = await _ledger_coordinator(hass, all_states_config_entry)
    start = _utc(2026, 6, 10, 0, 0)
    now = _utc(2026, 6, 10, 12, 0)
    open_ts = _utc(2026, 6, 9, 22, 0)  # yesterday
    states = [_FakeState("off", start)]  # recorder in-force row at midnight
    c._ledger.last_state = "on"
    c._ledger.last_changed_ts = open_ts.isoformat()

    overlaid = c._overlay_open_visit(states, c._ledger, start, now)
    blocks = coord_mod.accumulate_blocks(overlaid, start, now, 0.0, now)
    # Whole window is the open "on" visit; count 0 (continuation from yesterday).
    assert blocks["on"]["secs"] == pytest.approx((now - start).total_seconds())
    assert blocks["on"]["count"] == 0
    assert "off" not in blocks  # its stale tail was trimmed at the window start


async def test_overlay_glitch_open_visit_dropped_consistently(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
) -> None:
    """A sub-min_state_duration open visit folds into the predecessor, no new bucket."""
    c = await _ledger_coordinator(hass, all_states_config_entry)
    c.min_state_duration = 30.0
    start = _utc(2026, 6, 10, 0, 0)
    now = _utc(2026, 6, 10, 12, 0, 5)  # open visit is 5 s < 30 s
    states = [_FakeState("off", start)]
    c._ledger.last_state = "on"
    c._ledger.last_changed_ts = _utc(2026, 6, 10, 12, 0).isoformat()

    overlaid = c._overlay_open_visit(states, c._ledger, start, now)
    blocks = coord_mod.accumulate_blocks(
        overlaid, start, now, c.min_state_duration, now
    )
    # The 5 s "on" glitch merged into "off"; no spurious "on" bucket.
    assert "on" not in blocks
    assert blocks["off"]["secs"] == pytest.approx((now - start).total_seconds())


async def test_overlay_no_op_when_last_state_none(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
) -> None:
    """No ledger open visit → states pass through unchanged."""
    c = await _ledger_coordinator(hass, all_states_config_entry)
    start = _utc(2026, 6, 10, 0, 0)
    now = _utc(2026, 6, 10, 12, 0)
    states = [_FakeState("off", start)]
    # last_state None (fresh ledger).
    assert c._overlay_open_visit(states, c._ledger, start, now) is states


async def test_overlay_no_op_when_open_ts_in_future(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
) -> None:
    """open_ts >= now (clock skew) → overlay no-ops rather than inject a bad row."""
    c = await _ledger_coordinator(hass, all_states_config_entry)
    start = _utc(2026, 6, 10, 0, 0)
    now = _utc(2026, 6, 10, 12, 0)
    states = [_FakeState("off", start)]
    c._ledger.last_state = "on"
    c._ledger.last_changed_ts = now.isoformat()  # not strictly before now
    assert c._overlay_open_visit(states, c._ledger, start, now) is states


async def test_overlay_open_secs_grow_across_ticks(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
) -> None:
    """Recorder stale across two ticks → the open visit's secs grow by ≈Δ, count stays."""
    c = await _ledger_coordinator(hass, all_states_config_entry)
    start = _utc(2026, 6, 10, 0, 0)
    open_ts = _utc(2026, 6, 10, 11, 0)
    states = [_FakeState("off", start)]
    c._ledger.last_state = "on"
    c._ledger.last_changed_ts = open_ts.isoformat()

    now1 = _utc(2026, 6, 10, 11, 30)
    b1 = coord_mod.accumulate_blocks(
        c._overlay_open_visit(states, c._ledger, start, now1), start, now1, 0.0, now1
    )
    now2 = _utc(2026, 6, 10, 12, 0)
    b2 = coord_mod.accumulate_blocks(
        c._overlay_open_visit(states, c._ledger, start, now2), start, now2, 0.0, now2
    )
    assert b2["on"]["secs"] - b1["on"]["secs"] == pytest.approx(1800.0)
    assert b1["on"]["count"] == 1
    assert b2["on"]["count"] == 1


async def test_overlay_dst_fall_back_straddle_real_elapsed(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
) -> None:
    """An open visit across a DST fall-back reads real elapsed seconds, not calendar.

    US/Pacific falls back at 2026-11-01 09:00 UTC (02:00 local → 01:00 local). A
    visit from 08:30 UTC to 09:30 UTC is 3600 real seconds regardless of the
    wall-clock repeat.
    """
    c = await _ledger_coordinator(hass, all_states_config_entry)
    await hass.config.async_set_time_zone("US/Pacific")
    open_ts = _utc(2026, 11, 1, 8, 30)
    now = _utc(2026, 11, 1, 9, 30)
    # Window start = local midnight of the open day (well before open_ts).
    start = _utc(2026, 11, 1, 7, 0)
    states = [_FakeState("off", start)]
    c._ledger.last_state = "on"
    c._ledger.last_changed_ts = open_ts.isoformat()

    overlaid = c._overlay_open_visit(states, c._ledger, start, now)
    blocks = coord_mod.accumulate_blocks(overlaid, start, now, 0.0, now)
    assert blocks["on"]["secs"] == pytest.approx(3600.0)


# --------------------------------------------------------------------------- #
# Flush / shutdown / stop
# --------------------------------------------------------------------------- #


async def test_flush_on_stop_persists(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """EVENT_HOMEASSISTANT_STOP flushes the dirty ledger to disk (§8)."""
    now = _utc(2026, 6, 10, 12, 0)
    c = await _prime(hass, all_states_config_entry, now, patch_recorder)
    c._dirty = True
    with patch.object(c.store, "save", new_callable=AsyncMock) as mock_save:
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
        await hass.async_block_till_done()
    assert mock_save.called
    assert c._dirty is False
    await c.async_shutdown()


async def test_flush_noop_when_clean(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """A clean (non-dirty) ledger does not hit disk on flush."""
    now = _utc(2026, 6, 10, 12, 0)
    c = await _prime(hass, all_states_config_entry, now, patch_recorder)
    c._dirty = False
    with patch.object(c.store, "save", new_callable=AsyncMock) as mock_save:
        await c._async_flush()
    assert not mock_save.called
    await c.async_shutdown()


async def test_shutdown_flushes_and_cancels(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """async_shutdown cancels the live sub, shuts the debouncer, and flushes."""
    now = _utc(2026, 6, 10, 12, 0)
    c = await _prime(hass, all_states_config_entry, now, patch_recorder)
    assert c._unsub_state is not None
    c._dirty = True
    with patch.object(c.store, "save", new_callable=AsyncMock) as mock_save:
        await c.async_shutdown()
    assert mock_save.called
    assert c._unsub_state is None


async def test_shutdown_without_subscription(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
) -> None:
    """async_shutdown is safe when the subscription was never wired."""
    c = await _make_coordinator(hass, all_states_config_entry)
    assert c._unsub_state is None
    await c.async_shutdown()  # must not raise


# --------------------------------------------------------------------------- #
# Subscribe-at-start
# --------------------------------------------------------------------------- #


async def test_subscribe_at_start_wires_listener(
    hass: HomeAssistant,
    specific_config_entry: MockConfigEntry,
) -> None:
    """The at-start callback installs the state-change subscription + canceller."""
    c = await _make_coordinator(hass, specific_config_entry)
    with patch.object(
        coord_mod, "async_track_state_change_event", return_value=lambda: None
    ) as track:
        await c._async_subscribe_at_start(hass)
    track.assert_called_once()
    assert c._unsub_state is not None
    await c.async_shutdown()


# --------------------------------------------------------------------------- #
# Fresh-install open-visit seeding (H1) — first transition must not drop the
# time held from HA-start until that transition.
# --------------------------------------------------------------------------- #


async def test_seed_open_visit_on_fresh_ledger(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """A fresh ledger seeds last_state from HA's live state at subscribe time.

    Without the seed, ``ledger.last_state`` stays None and the first transition
    reads a null anchor → the initial block is dropped (H1).
    """
    now = _utc(2026, 6, 10, 12, 0)
    c = await _prime(hass, all_states_config_entry, now, patch_recorder)
    _unsub_live(c)  # drop the at-start listener so async_set won't fold live
    assert c._ledger.last_state is None  # fresh install: nothing seeded yet

    hass.states.async_set("binary_sensor.front_door", "off")
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        c._seed_open_visit()

    assert c._ledger.last_state == "off"
    assert c._ledger.last_changed_ts == now.isoformat()
    assert c._dirty is True
    await c.async_shutdown()


async def test_seed_open_visit_first_transition_folds_initial_block(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """After seeding, the first transition folds the initial block (not dropped)."""
    now = _utc(2026, 6, 10, 12, 0)
    c = await _prime(hass, all_states_config_entry, now, patch_recorder)
    _unsub_live(c)

    hass.states.async_set("binary_sensor.front_door", "off")
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        c._seed_open_visit()

    # Transition to "on" 30 min later: the seeded "off" visit must fold, not drop.
    with patch.object(c._debouncer, "async_schedule_call"):
        c._handle_state_change(
            _state_event("binary_sensor.front_door", "on", _utc(2026, 6, 10, 12, 30))
        )
    day = c._ledger.daily["2026-06-10"]
    assert day["off"]["secs"] == 1800.0  # 30 min from now → transition, folded
    assert day["off"]["count"] == 1
    await c.async_shutdown()


async def test_attribute_only_event_is_not_a_transition(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """F-04: a same-state (attribute-only) event leaves everything untouched.

    HA fires state_changed for attribute updates; folding them set
    previous_state / last_exited to the CURRENT state, rewound the anchor and
    scheduled a recorder query + ledger save per update.
    """
    now = _utc(2026, 6, 10, 12, 0)
    c = await _prime(hass, all_states_config_entry, now, patch_recorder)
    _unsub_live(c)
    c._ledger.last_state = "off"
    c._ledger.last_changed_ts = now.isoformat()
    c._previous_state = "on"
    c._dirty = False

    attr_only = Event(
        "state_changed",
        {
            "entity_id": "binary_sensor.front_door",
            "new_state": State(
                "binary_sensor.front_door",
                "off",
                {"battery": 50},
                last_changed=now,
            ),
            "old_state": State(
                "binary_sensor.front_door", "off", {"battery": 51}, last_changed=now
            ),
        },
    )
    with patch.object(c._debouncer, "async_schedule_call") as schedule:
        c._handle_state_change(attr_only)

    assert c._previous_state == "on"
    assert c._ledger.last_exited == {}
    assert c._ledger.last_changed_ts == now.isoformat()
    assert c._ledger.daily == {}
    assert c._dirty is False
    schedule.assert_not_called()

    # A real transition (old != new) is still folded.
    real = Event(
        "state_changed",
        {
            "entity_id": "binary_sensor.front_door",
            "new_state": State(
                "binary_sensor.front_door", "on", last_changed=_utc(2026, 6, 10, 12, 30)
            ),
            "old_state": State("binary_sensor.front_door", "off", last_changed=now),
        },
    )
    with patch.object(c._debouncer, "async_schedule_call") as schedule:
        c._handle_state_change(real)
    assert c._previous_state == "off"
    assert c._ledger.daily["2026-06-10"]["off"]["secs"] == 1800.0
    schedule.assert_called_once()
    await c.async_shutdown()


async def test_seed_open_visit_skips_when_ledger_restored(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """A restored ledger (last_state set) is never clobbered by the seed."""
    now = _utc(2026, 6, 10, 12, 0)
    c = await _prime(hass, all_states_config_entry, now, patch_recorder)
    _unsub_live(c)
    c._ledger.last_state = "heat"
    c._ledger.last_changed_ts = _utc(2026, 6, 10, 6, 0).isoformat()
    c._dirty = False

    hass.states.async_set("binary_sensor.front_door", "off")
    c._seed_open_visit()

    assert c._ledger.last_state == "heat"  # untouched
    assert c._ledger.last_changed_ts == _utc(2026, 6, 10, 6, 0).isoformat()
    assert c._dirty is False
    await c.async_shutdown()


async def test_seed_open_visit_skips_when_no_live_state(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """No live state (entity absent) → nothing to anchor, ledger stays fresh."""
    now = _utc(2026, 6, 10, 12, 0)
    c = await _prime(hass, all_states_config_entry, now, patch_recorder)
    assert hass.states.get("binary_sensor.front_door") is None

    c._seed_open_visit()

    assert c._ledger.last_state is None
    assert c._dirty is False
    await c.async_shutdown()


# --------------------------------------------------------------------------- #
# Subscribe-time reconcile of a restored anchor with the live state (F-03)
# --------------------------------------------------------------------------- #

_DOOR = "binary_sensor.front_door"


async def _restored(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
    state: str,
    ts: dt.datetime | None,
) -> EntityStateTrackerCoordinator:
    """A primed coordinator whose ledger was RESTORED as ``state`` since ``ts``."""
    await hass.config.async_set_time_zone("UTC")
    c = await _prime(hass, entry, _utc(2026, 6, 10, 12, 0), patch_recorder)
    _unsub_live(c)
    c._ledger.last_state = state
    c._ledger.last_changed_ts = ts.isoformat() if ts else None
    c._seen.add(state)  # a restored anchor's state is in the durable seen-set
    c._dirty = False
    return c


async def test_reconcile_restored_heat_live_off_folds_and_reanchors(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """F-03: restored 'heat' since 06:00, live is 'off' since 10:00 → the gap is
    credited to 'heat' and the anchor moves to the live state."""
    c = await _restored(
        hass, all_states_config_entry, patch_recorder, "heat", _utc(2026, 6, 10, 6, 0)
    )
    events = async_capture_events(hass, EVENT_NEW_STATE)
    hass.states.async_set(_DOOR, "off", timestamp=_utc(2026, 6, 10, 10, 0).timestamp())

    c._reconcile_live_state()

    led = c._ledger
    assert led.last_state == "off"
    assert led.last_changed_ts == _utc(2026, 6, 10, 10, 0).isoformat()
    assert led.daily["2026-06-10"]["heat"] == {"secs": 4 * 3600.0, "count": 1}
    assert led.last_exited["heat"] == _utc(2026, 6, 10, 10, 0).isoformat()
    assert led.last_entered["off"] == _utc(2026, 6, 10, 10, 0).isoformat()
    assert c._previous_state == "heat"
    assert c._dirty is True
    # Seen first at subscribe: same first-seen path as an event.
    await hass.async_block_till_done()
    assert [e.data["state"] for e in events] == ["off"]
    await c.async_shutdown()


async def test_reconcile_matching_state_leaves_anchor_untouched(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """Same state (case-insensitive) → no fold, anchor and stamps unchanged."""
    ts = _utc(2026, 6, 10, 6, 0)
    c = await _restored(hass, all_states_config_entry, patch_recorder, "heat", ts)
    daily_before = {d: dict(b) for d, b in c._ledger.daily.items()}
    hass.states.async_set(_DOOR, "HEAT", timestamp=_utc(2026, 6, 10, 10, 0).timestamp())

    c._reconcile_live_state()

    assert c._ledger.last_state == "heat"
    assert c._ledger.last_changed_ts == ts.isoformat()
    assert c._ledger.daily == daily_before
    assert c._dirty is False
    await c.async_shutdown()


async def test_reconcile_without_live_state_is_a_noop(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """hass.states.get() is None (entity absent at start) → today's behaviour."""
    ts = _utc(2026, 6, 10, 6, 0)
    c = await _restored(hass, all_states_config_entry, patch_recorder, "heat", ts)
    assert hass.states.get(_DOOR) is None

    c._reconcile_live_state()

    assert c._ledger.last_state == "heat"
    assert c._ledger.last_changed_ts == ts.isoformat()
    assert c._dirty is False
    await c.async_shutdown()


async def test_reconcile_unavailable_is_a_state_like_any_other(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """Live 'unavailable' at start goes through the same transition path."""
    c = await _restored(
        hass, all_states_config_entry, patch_recorder, "heat", _utc(2026, 6, 10, 6, 0)
    )
    hass.states.async_set(
        _DOOR, "unavailable", timestamp=_utc(2026, 6, 10, 9, 0).timestamp()
    )

    c._reconcile_live_state()

    assert c._ledger.last_state == "unavailable"
    assert "unavailable" in c._seen
    assert c._ledger.daily["2026-06-10"]["heat"]["secs"] == 3 * 3600.0
    await c.async_shutdown()


async def test_reconcile_never_folds_backwards(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """Live last_changed OLDER than the anchor: clamp to the anchor — nothing is
    folded and the anchor does not move back. A missing anchor adopts the live
    state's own last_changed."""
    anchor = _utc(2026, 6, 10, 11, 0)
    c = await _restored(hass, all_states_config_entry, patch_recorder, "heat", anchor)
    hass.states.async_set(_DOOR, "off", timestamp=_utc(2026, 6, 10, 8, 0).timestamp())
    c._reconcile_live_state()
    assert c._ledger.last_state == "off"
    assert c._ledger.last_changed_ts == anchor.isoformat()
    assert "heat" not in c._ledger.daily.get("2026-06-10", {})
    await c.async_shutdown()


async def test_reconcile_without_anchor_adopts_live_last_changed(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    c = await _restored(hass, all_states_config_entry, patch_recorder, "heat", None)
    hass.states.async_set(_DOOR, "off", timestamp=_utc(2026, 6, 10, 8, 0).timestamp())
    c._reconcile_live_state()
    assert c._ledger.last_changed_ts == _utc(2026, 6, 10, 8, 0).isoformat()
    assert "2026-06-10" not in c._ledger.daily
    await c.async_shutdown()


async def test_fresh_tracker_refreshes_once_the_open_visit_is_seeded(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """EC52: the first refresh runs BEFORE the at-start seed. With the recorder
    not committed yet it sees an empty window (dominant None); without a refresh
    after the seed the breakdown sensor stays unknown until the next 60 s poll.
    Before F-04 an attribute-only update happened to trigger that refresh."""
    from pytest_homeassistant.common import async_fire_time_changed

    patch_recorder([])  # the recorder has not committed the entity's first row
    hass.states.async_set(_DOOR, "alpha", {"friendly_name": "x"})
    c = await _make_coordinator(hass, all_states_config_entry)
    await _first_refresh(hass, c)
    assert c.data.frames["today"].dominant is None  # computed pre-seed

    async_fire_time_changed(hass, dt_util.utcnow() + dt.timedelta(seconds=2))
    await hass.async_block_till_done()

    assert c.data.frames["today"].dominant == "alpha"
    await c.async_shutdown()


async def test_subscribe_at_start_reconciles_before_subscribing(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """The at-start callback reconciles, THEN subscribes, with nothing between."""
    c = await _restored(
        hass, all_states_config_entry, patch_recorder, "heat", _utc(2026, 6, 10, 6, 0)
    )
    hass.states.async_set(_DOOR, "off", timestamp=_utc(2026, 6, 10, 10, 0).timestamp())
    order: list[str] = []
    real = c._reconcile_live_state

    def _spy() -> None:
        order.append("reconcile")
        real()

    def _track(*_a: Any, **_k: Any):
        order.append("subscribe")
        return lambda: None

    with (
        patch.object(c, "_reconcile_live_state", _spy),
        patch.object(coord_mod, "async_track_state_change_event", _track),
    ):
        await c._async_subscribe_at_start(hass)

    assert order == ["reconcile", "subscribe"]
    assert c._ledger.last_state == "off"
    await c.async_shutdown()


async def test_reconcile_end_to_end_today_shows_the_real_visit(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """The EC35 shape: restored 'heat' anchor, recorder knows heat→off at 10:00.
    Without the reconcile the overlay paints 'heat' over the 'off' rows and
    today reads 6h heat / 0 off."""
    now = _utc(2026, 6, 10, 12, 0)
    c = await _restored(
        hass, all_states_config_entry, patch_recorder, "heat", _utc(2026, 6, 10, 6, 0)
    )
    patch_recorder(
        [
            _FakeState("heat", _utc(2026, 6, 10, 6, 0)),
            _FakeState("off", _utc(2026, 6, 10, 10, 0)),
        ]
    )
    hass.states.async_set(_DOOR, "off", timestamp=_utc(2026, 6, 10, 10, 0).timestamp())
    with patch.object(coord_mod, "async_track_state_change_event"):
        await c._async_subscribe_at_start(hass)
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        data = await c._async_update_data()
    today = data.frames["today"].breakdown_seconds
    assert today["heat"] == pytest.approx(4 * 3600.0)
    assert today["off"] == pytest.approx(2 * 3600.0)
    await c.async_shutdown()


# --------------------------------------------------------------------------- #
# Restart replay: rebuild [anchor, now) from the recorder (prod dropout bug)
# --------------------------------------------------------------------------- #


async def _replayed(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
    anchor_state: str,
    anchor: dt.datetime,
    rows: list[Any],
    now: dt.datetime,
    live: tuple[str, dt.datetime] | None,
    backfilled_through: str | None = None,
) -> EntityStateTrackerCoordinator:
    """Restore an anchor, set the live state, then run the at-start step at ``now``.

    ``backfilled_through`` overrides the ledger's backfill marker (the priming
    refresh sets it to the day before today): the fold owns only later days.
    """
    c = await _restored(hass, entry, patch_recorder, anchor_state, anchor)
    if backfilled_through is not None:
        c._ledger.last_updated_day = backfilled_through
    patch_recorder(rows)
    if live is None:
        hass.states.async_remove(_DOOR)
    else:
        hass.states.async_set(_DOOR, live[0], timestamp=live[1].timestamp())
    with (
        patch.object(coord_mod.dt_util, "utcnow", return_value=now),
        patch.object(coord_mod, "async_track_state_change_event"),
    ):
        await c._async_subscribe_at_start(hass)
    return c


async def test_replay_same_state_with_unavailable_gap_is_not_overcounted(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """Anchor 'heat', source goes unavailable during boot and comes back as
    'heat'. The live state equals the anchor, so the old reconcile was a no-op
    and the gap was booked to 'heat' (overcount, non-monotonic once the recorder
    caught up). The recorder rows are replayed: heat, unavailable (a counted
    visit), then a new heat visit anchored at the return."""
    now = _utc(2026, 6, 10, 12, 0)
    c = await _replayed(
        hass,
        all_states_config_entry,
        patch_recorder,
        "heat",
        _utc(2026, 6, 10, 6, 0),
        [
            _FakeState("heat", _utc(2026, 6, 10, 6, 0)),  # synthetic start row
            _FakeState("unavailable", _utc(2026, 6, 10, 10, 0)),
            _FakeState("heat", _utc(2026, 6, 10, 10, 30)),
        ],
        now,
        ("heat", _utc(2026, 6, 10, 10, 30)),
    )
    led = c._ledger
    assert led.daily["2026-06-10"]["heat"] == {"secs": 4 * 3600.0, "count": 1}
    assert led.daily["2026-06-10"]["unavailable"] == {"secs": 1800.0, "count": 1}
    assert led.last_state == "heat"
    assert led.last_changed_ts == _utc(2026, 6, 10, 10, 30).isoformat()
    assert "unavailable" in c._seen
    # The replay reads FROM the anchor on (never the head baked before it).
    assert patch_recorder.mock.call_args.args[2] == _utc(2026, 6, 10, 6, 0)
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        data = await c._async_update_data()
    today = data.frames["today"].breakdown_seconds
    assert today["heat"] == pytest.approx(4 * 3600.0 + 1.5 * 3600.0)
    assert today["unavailable"] == pytest.approx(1800.0)
    await c.async_shutdown()


async def test_replay_different_state_folds_every_recorded_change(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """heat → unavailable → off while down: each stretch is credited to its own
    state, and the live reconcile that follows has nothing left to do."""
    c = await _replayed(
        hass,
        all_states_config_entry,
        patch_recorder,
        "heat",
        _utc(2026, 6, 10, 6, 0),
        [
            _FakeState("heat", _utc(2026, 6, 10, 6, 0)),
            _FakeState("unavailable", _utc(2026, 6, 10, 8, 0)),
            _FakeState("off", _utc(2026, 6, 10, 10, 0)),
        ],
        _utc(2026, 6, 10, 12, 0),
        ("off", _utc(2026, 6, 10, 10, 0)),
    )
    day = c._ledger.daily["2026-06-10"]
    assert day["heat"] == {"secs": 2 * 3600.0, "count": 1}
    assert day["unavailable"] == {"secs": 2 * 3600.0, "count": 1}
    assert "off" not in day  # the open visit is not folded yet
    assert c._ledger.last_state == "off"
    assert c._ledger.last_changed_ts == _utc(2026, 6, 10, 10, 0).isoformat()
    await c.async_shutdown()


_MIDNIGHT_ROWS = [
    _FakeState("heat", _utc(2026, 6, 9, 22, 0)),
    _FakeState("unavailable", _utc(2026, 6, 9, 23, 0)),
    _FakeState("heat", _utc(2026, 6, 10, 1, 0)),
]


async def test_replay_gap_across_midnight_splits_days_and_counts_once(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """An unavailable stretch spanning local midnight lands on both days, counted
    on the day it began (days the backfill has not rebuilt yet)."""
    c = await _replayed(
        hass,
        all_states_config_entry,
        patch_recorder,
        "heat",
        _utc(2026, 6, 9, 22, 0),
        _MIDNIGHT_ROWS,
        _utc(2026, 6, 10, 3, 0),
        ("heat", _utc(2026, 6, 10, 1, 0)),
        backfilled_through="2026-06-08",
    )
    daily = c._ledger.daily
    assert daily["2026-06-09"]["heat"] == {"secs": 3600.0, "count": 1}
    assert daily["2026-06-09"]["unavailable"] == {"secs": 3600.0, "count": 1}
    assert daily["2026-06-10"]["unavailable"] == {"secs": 3600.0, "count": 0}
    assert c._ledger.last_changed_ts == _utc(2026, 6, 10, 1, 0).isoformat()
    await c.async_shutdown()


async def test_replay_leaves_backfilled_days_alone(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """The same rows after the load-time backfill rebuilt yesterday: only today's
    slice is folded (a continuation, no second count) — yesterday is not added
    twice."""
    c = await _replayed(
        hass,
        all_states_config_entry,
        patch_recorder,
        "heat",
        _utc(2026, 6, 9, 22, 0),
        _MIDNIGHT_ROWS,
        _utc(2026, 6, 10, 3, 0),
        ("heat", _utc(2026, 6, 10, 1, 0)),
        backfilled_through="2026-06-09",
    )
    assert "2026-06-09" not in c._ledger.daily
    assert c._ledger.daily["2026-06-10"]["unavailable"] == {"secs": 3600.0, "count": 0}
    await c.async_shutdown()


async def test_replay_recorder_lagging_is_caught_up_from_the_live_state(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """The recorder has not committed the return to 'heat' yet: its last row is
    still 'unavailable' while the entity is live again. That row is a real gap
    (not the shutdown marker), and the live state completes it."""
    c = await _replayed(
        hass,
        all_states_config_entry,
        patch_recorder,
        "heat",
        _utc(2026, 6, 10, 6, 0),
        [
            _FakeState("heat", _utc(2026, 6, 10, 6, 0)),
            _FakeState("unavailable", _utc(2026, 6, 10, 10, 0)),
        ],
        _utc(2026, 6, 10, 12, 0),
        ("heat", _utc(2026, 6, 10, 10, 30)),
    )
    day = c._ledger.daily["2026-06-10"]
    assert day["heat"] == {"secs": 4 * 3600.0, "count": 1}
    assert day["unavailable"] == {"secs": 1800.0, "count": 1}
    assert c._ledger.last_state == "heat"
    assert c._ledger.last_changed_ts == _utc(2026, 6, 10, 10, 30).isoformat()
    await c.async_shutdown()


async def test_replay_trailing_shutdown_marker_with_absent_entity_books_gap(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """Prod 0.3.1 latent edge: the clean-shutdown 'unavailable' row, with the
    entity not back yet at STARTED, used to be dropped (R4), so the next live
    state folded the whole gap into the stale anchor while every recorder-built
    slice booked it as 'unavailable' (closed day != today slice). It is now
    replayed like any row: 'heat' until the marker, then an open 'unavailable'."""
    c = await _replayed(
        hass,
        all_states_config_entry,
        patch_recorder,
        "heat",
        _utc(2026, 6, 10, 6, 0),
        [
            _FakeState("heat", _utc(2026, 6, 10, 6, 0)),
            _FakeState("unavailable", _utc(2026, 6, 10, 10, 0)),
        ],
        _utc(2026, 6, 10, 12, 0),
        None,
    )
    assert c._ledger.last_state == "unavailable"
    assert c._ledger.last_changed_ts == _utc(2026, 6, 10, 10, 0).isoformat()
    assert c._ledger.daily["2026-06-10"]["heat"]["secs"] == pytest.approx(4 * 3600.0)
    await c.async_shutdown()


async def test_subscribe_waits_for_started_so_boot_rows_are_replayed(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """Prod beta3: the recorder writes nothing until HA has STARTED, so a replay
    at START saw none of the boot rows; the source was back 'on' (== the stale
    anchor), the reconcile was a no-op and the boot 'unavailable' was booked to
    'on'. Subscribe + replay now wait for STARTED and a recorder commit."""
    from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
    from homeassistant.core import CoreState

    hass.set_state(CoreState.starting)
    c = await _make_coordinator(hass, all_states_config_entry)
    await _first_refresh(hass, c)
    assert c._unsub_state is None  # not wired at START
    c._ledger.last_state = "on"
    c._ledger.last_changed_ts = _utc(2026, 6, 10, 6, 0).isoformat()
    c._ledger.last_updated_day = "2026-06-08"  # the fold owns 06-09 on (local tz)
    patch_recorder(
        [
            _FakeState("on", _utc(2026, 6, 10, 6, 0)),
            _FakeState("unavailable", _utc(2026, 6, 10, 10, 0)),
            _FakeState("on", _utc(2026, 6, 10, 10, 30)),
        ]
    )
    hass.states.async_set(_DOOR, "on", timestamp=_utc(2026, 6, 10, 10, 30).timestamp())
    # The boot rows become queryable only once the recorder has committed.
    rows = patch_recorder.mock.return_value
    patch_recorder([])
    recorder = MagicMock(
        async_block_till_done=AsyncMock(
            side_effect=lambda: setattr(patch_recorder.mock, "return_value", rows)
        )
    )
    with (
        patch("homeassistant.components.recorder.get_instance", return_value=recorder),
        patch.object(
            coord_mod.dt_util, "utcnow", return_value=_utc(2026, 6, 10, 12, 0)
        ),
        patch.object(c._debouncer, "async_schedule_call"),
    ):
        hass.set_state(CoreState.running)
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
        await hass.async_block_till_done()
    recorder.async_block_till_done.assert_awaited_once()
    led = c._ledger
    assert led.daily["2026-06-10"]["unavailable"] == {"secs": 1800.0, "count": 1}
    on_secs = sum(day.get("on", {}).get("secs", 0.0) for day in led.daily.values())
    assert on_secs == 4 * 3600.0  # the outage is NOT booked to 'on'
    assert led.last_changed_ts == _utc(2026, 6, 10, 10, 30).isoformat()
    assert c._unsub_state is not None
    await c.async_shutdown()


async def test_recorder_commit_wait_is_bounded(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """A recorder that does not commit (live migration) is not waited on past
    the bound; no recorder at all is no wait."""
    c = await _prime(
        hass, all_states_config_entry, _utc(2026, 6, 10, 12, 0), patch_recorder
    )
    never = asyncio.get_running_loop().create_future()  # never committed
    stuck = MagicMock(async_block_till_done=lambda: never)
    with (
        patch("homeassistant.components.recorder.get_instance", return_value=stuck),
        patch.object(coord_mod, "_RECORDER_COMMIT_WAIT", 0.01),
    ):
        await c._async_recorder_commit()  # bounded: returns, logged at debug
    with patch("homeassistant.components.recorder.get_instance", side_effect=KeyError):
        await c._async_recorder_commit()
    await c.async_shutdown()


async def test_replay_skips_same_state_rows_and_recorder_off(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """A same-state row (boot re-records 'heat') is not a transition, and a
    disabled recorder (None) is a no-op."""
    now = _utc(2026, 6, 10, 12, 0)
    c = await _replayed(
        hass,
        all_states_config_entry,
        patch_recorder,
        "heat",
        _utc(2026, 6, 10, 6, 0),
        [
            _FakeState("heat", _utc(2026, 6, 10, 6, 0)),
            _FakeState("heat", _utc(2026, 6, 10, 9, 0)),
        ],
        now,
        ("heat", _utc(2026, 6, 10, 9, 0)),
    )
    assert "2026-06-10" not in c._ledger.daily
    assert c._ledger.last_changed_ts == _utc(2026, 6, 10, 6, 0).isoformat()
    patch_recorder(None)
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        await c._async_replay_recorder_gap()
    assert c._ledger.last_changed_ts == _utc(2026, 6, 10, 6, 0).isoformat()
    await c.async_shutdown()


async def test_replay_trusts_the_ledger_anchor_over_the_recorders_start_row(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """The synthetic start-time row sits AT the anchor and is the open visit
    itself: even if it names another state (a head re-anchored the visit) it is
    not a transition."""
    c = await _replayed(
        hass,
        all_states_config_entry,
        patch_recorder,
        "heat",
        _utc(2026, 6, 10, 6, 0),
        [_FakeState("off", _utc(2026, 6, 10, 6, 0))],
        _utc(2026, 6, 10, 12, 0),
        None,  # entity absent: nothing else could re-anchor the visit
    )
    assert c._ledger.last_state == "heat"
    assert "2026-06-10" not in c._ledger.daily
    await c.async_shutdown()


async def test_load_replays_the_gap_before_the_first_refresh(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """The replay also runs at setup, so the FIRST refresh already reads the
    recorded gap instead of painting the stale anchor over it."""
    c = await _restored(
        hass, all_states_config_entry, patch_recorder, "heat", _utc(2026, 6, 10, 6, 0)
    )
    patch_recorder(
        [
            _FakeState("heat", _utc(2026, 6, 10, 6, 0)),
            _FakeState("unavailable", _utc(2026, 6, 10, 10, 0)),
            _FakeState("heat", _utc(2026, 6, 10, 10, 30)),
        ]
    )
    with patch.object(
        coord_mod.dt_util, "utcnow", return_value=_utc(2026, 6, 10, 12, 0)
    ):
        await c._async_load_and_backfill()
        data = await c._async_update_data()
    assert c._ledger.daily["2026-06-10"]["unavailable"] == {"secs": 1800.0, "count": 1}
    assert data.frames["today"].breakdown_seconds["unavailable"] == pytest.approx(
        1800.0
    )
    await c.async_shutdown()


async def test_subscribe_at_start_survives_a_failing_replay_query(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """A recorder error at start must not skip the subscription: the live
    reconcile still runs and the listener is wired."""
    c = await _restored(
        hass, all_states_config_entry, patch_recorder, "heat", _utc(2026, 6, 10, 6, 0)
    )
    patch_recorder.mock.side_effect = HomeAssistantError("db locked")
    hass.states.async_set(_DOOR, "off", timestamp=_utc(2026, 6, 10, 10, 0).timestamp())
    with (
        patch.object(
            coord_mod.dt_util, "utcnow", return_value=_utc(2026, 6, 10, 12, 0)
        ),
        patch.object(
            coord_mod, "async_track_state_change_event", return_value=lambda: None
        ) as track,
    ):
        await c._async_subscribe_at_start(hass)
    track.assert_called_once()
    assert c._ledger.last_state == "off"  # the live reconcile still ran
    await c.async_shutdown()


async def test_subscribe_at_start_after_unload_does_not_subscribe(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """Unloaded while the replay query was in flight: no listener is wired onto
    a coordinator that no longer owns the ledger."""
    c = await _restored(
        hass, all_states_config_entry, patch_recorder, "heat", _utc(2026, 6, 10, 6, 0)
    )

    async def _unload_during_query(*_a: Any, **_k: Any) -> list[Any]:
        c._shutdown_requested = True
        return []

    patch_recorder.mock.side_effect = _unload_during_query
    with (
        patch.object(
            coord_mod.dt_util, "utcnow", return_value=_utc(2026, 6, 10, 12, 0)
        ),
        patch.object(coord_mod, "async_track_state_change_event") as track,
    ):
        await c._async_subscribe_at_start(hass)
    track.assert_not_called()
    assert c._unsub_state is None
    await c.async_shutdown()


# --------------------------------------------------------------------------- #
# Debounce coalescing
# --------------------------------------------------------------------------- #


async def test_state_change_schedules_debounced_refresh(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """A live transition schedules the debouncer's coalesced refresh.

    ``async_schedule_call`` is the callback-safe (sync) Debouncer entry point;
    a @callback must not spawn an untracked task per transition (H3).
    """
    now = _utc(2026, 6, 10, 12, 0)
    c = await _prime(hass, all_states_config_entry, now, patch_recorder)
    with patch.object(c._debouncer, "async_schedule_call") as mock_schedule:
        event = _state_event("binary_sensor.front_door", "on", _utc(2026, 6, 10, 12, 0))
        c._handle_state_change(event)
        await hass.async_block_till_done()
    mock_schedule.assert_called_once()
    await c.async_shutdown()


# --------------------------------------------------------------------------- #
# Module-level helpers
# --------------------------------------------------------------------------- #


def test_parse_ts_variants() -> None:
    """_parse_ts returns UTC datetimes and None on bad input."""
    assert _parse_ts(None) is None
    assert _parse_ts("") is None
    assert _parse_ts("not-a-date") is None
    assert _parse_ts("2026-06-10T12:00:00+00:00") == _utc(2026, 6, 10, 12, 0)


def test_parse_day_variants() -> None:
    """_parse_day returns dates and None on bad input."""
    assert _parse_day(None) is None
    assert _parse_day("") is None
    assert _parse_day("nope") is None
    assert _parse_day("2026-06-10") == dt.date(2026, 6, 10)


# --------------------------------------------------------------------------- #
# Rolling-frame recorder+ledger seam (the 24h/7d partial-oldest-day over-count
# fix). Recorder retention is injected by patching recorder.get_instance.
# --------------------------------------------------------------------------- #


class _FakeRecorder:
    """Minimal recorder instance stand-in — only ``keep_days`` is read."""

    def __init__(self, keep_days: int) -> None:
        self.keep_days = keep_days


def _patch_retention(keep_days: int | None):
    """Patch recorder.get_instance so _recorder_retention_start reads keep_days.

    ``keep_days=None`` simulates the recorder being absent (get_instance raises
    KeyError, as HA core does when no recorder is set up).
    """
    import homeassistant.components.recorder as rec_mod

    if keep_days is None:
        return patch.object(rec_mod, "get_instance", side_effect=KeyError("recorder"))
    return patch.object(rec_mod, "get_instance", return_value=_FakeRecorder(keep_days))


async def test_rolling_ample_retention_recorder_covers_window(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """keep_days=10 ≥ 7d: recorder covers the whole rolling window; the ledger
    contributes NOTHING to 24h/7d (recorder_floor == window_start).

    A whole-day ledger bucket sitting on the 7d window_start's local day must
    NOT be summed into the 7d frame — the recorder owns that partial day. This
    is the exact over-count the fix closes.
    """
    now = _utc(2026, 6, 10, 15, 0)
    # Recorder returns one continuous "on" row covering the widest query span,
    # started before the span so accumulate reads it as a full continuation.
    patch_recorder([_FakeState("on", _utc(2026, 5, 1, 0, 0))])
    c = await _make_coordinator(hass, all_states_config_entry)
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        await _first_refresh(hass, c)
        c._ledger.last_state = "on"
        c._ledger.last_changed_ts = _utc(2026, 5, 1, 0, 0).isoformat()
        # A whole-day bucket on the 7d window_start's local day (2026-06-03) —
        # the trap. With ample retention it must be excluded from 7d.
        c._ledger.daily = {"2026-06-03": {"on": {"secs": 86400.0, "count": 1}}}
        with _patch_retention(10):
            data = await c._async_update_data()
    for key in ("24h", "7d"):
        fr = data.frames[key]
        # Σ never exceeds the window (the invariant the bug violated).
        assert sum(fr.breakdown_seconds.values()) <= fr.window_seconds + 1.0
        # Recorder covers the whole window continuously → ~100% "on", and the
        # 2026-06-03 whole-day bucket did NOT inflate it.
        assert fr.breakdown_seconds["on"] == pytest.approx(fr.window_seconds, abs=2.0)
        assert fr.unaccounted_seconds == pytest.approx(0.0, abs=2.0)
    await c.async_shutdown()


async def test_rolling_short_retention_ledger_fills_head(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """keep_days=5 < 7d: the head the recorder purged falls to the ledger as
    WHOLE days, and no stretch of the window is owned by neither source (F-02).

    Recorder retention starts 06-05 15:00 (mid-day). The floor snaps UP to the
    next local midnight (06-06 00:00): the recorder owns [06-06 00:00, now) and
    the ledger owns every whole day below 06-06 — including 06-05, whose
    [00:00, 15:00) head the recorder no longer has. Only the window's own
    far-edge partial day (06-03) is dropped, and the recorder-owned seam day
    (06-06) is never double-counted.
    """
    await hass.config.async_set_time_zone("UTC")
    now = _utc(2026, 6, 10, 15, 0)
    # Recorder returns "on" continuously across whatever it's asked for.
    patch_recorder([_FakeState("on", _utc(2026, 6, 5, 0, 0))])
    c = await _make_coordinator(hass, all_states_config_entry)
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        await _first_refresh(hass, c)
        c._ledger.last_state = "on"
        c._ledger.last_changed_ts = _utc(2026, 6, 5, 0, 0).isoformat()
        c._ledger.daily = {
            "2026-06-03": {"off": {"secs": 3600.0, "count": 1}},  # far-edge — dropped
            "2026-06-04": {"off": {"secs": 3600.0, "count": 1}},  # whole — summed
            "2026-06-05": {"off": {"secs": 7200.0, "count": 1}},  # head — summed
            "2026-06-06": {"off": {"secs": 99999.0, "count": 9}},  # seam — recorder's
        }
        with _patch_retention(5):
            data = await c._async_update_data()
    fr = data.frames["7d"]
    assert fr.breakdown_seconds.get("off", 0.0) == pytest.approx(3600.0 + 7200.0)
    # Recorder slice: 06-06 00:00 → 06-10 15:00 = 4.625 d, all "on".
    assert fr.breakdown_seconds.get("on", 0.0) == pytest.approx(4.625 * 86400.0)
    assert sum(fr.breakdown_seconds.values()) <= fr.window_seconds + 1.0
    assert fr.unaccounted_seconds >= 0.0
    await c.async_shutdown()


async def test_rolling_floor_snap_rules(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """F-02 snap: only when retention-limited AND the floor day is not the
    window's own far-edge day; never past ``now``."""
    await hass.config.async_set_time_zone("UTC")
    now = _utc(2026, 6, 10, 15, 0)
    patch_recorder([_FakeState("on", _utc(2026, 6, 3, 0, 0))])
    c = await _make_coordinator(hass, all_states_config_entry)
    with _patch_retention(7):  # retention covers the window → untouched
        assert c._rolling_floors(["7d"], now)["7d"] == now - dt.timedelta(days=7)
    with _patch_retention(6):  # retention-limited, floor day 06-04 > start day
        assert c._rolling_floors(["7d"], now)["7d"] == _utc(2026, 6, 5, 0, 0)
    with _patch_retention(1):  # 25h window: floor day == far-edge day → no snap
        assert c._rolling_floors(["25h"], now)["25h"] == now - dt.timedelta(days=1)
    # Retention start already ON a midnight → that midnight is the floor.
    with _patch_retention(5):
        at_midnight = _utc(2026, 6, 10, 0, 0)
        assert c._rolling_floors(["7d"], at_midnight)["7d"] == _utc(2026, 6, 5, 0, 0)
    await c.async_shutdown()


async def test_rolling_floor_snap_not_past_now_on_dst_long_day(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """A 25h fall-back day can put the next local midnight AFTER now; the floor
    then stays at retention_start rather than snapping into the future."""
    await hass.config.async_set_time_zone("America/Los_Angeles")
    patch_recorder([])
    c = await _make_coordinator(hass, all_states_config_entry)
    # 2026-11-01 is 25h in Los Angeles: 00:00 PDT = 07:00Z, next 00:00 PST = 08:00Z.
    now = _utc(2026, 11, 2, 7, 30)  # 23:30 PST on 11-01
    with _patch_retention(1):
        assert c._rolling_floors(["7d"], now)["7d"] == now - dt.timedelta(days=1)
    await c.async_shutdown()


async def test_rolling_retention_unavailable_falls_back_safely(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """No keep_days (recorder absent): retention_start = now → rolling frames
    degrade to the ledger-only whole-day path (safe), logged once."""
    now = _utc(2026, 6, 10, 15, 0)
    patch_recorder([_FakeState("on", _utc(2026, 6, 10, 0, 0))])
    c = await _make_coordinator(hass, all_states_config_entry)
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        await _first_refresh(hass, c)
        c._ledger.last_state = "on"
        c._ledger.last_changed_ts = _utc(2026, 6, 10, 6, 0).isoformat()
        with _patch_retention(None):
            data = await c._async_update_data()
            assert c._retention_warned is True
            # Second tick must not re-warn (once-per-coordinator guard).
            data2 = await c._async_update_data()
    for d in (data, data2):
        fr = d.frames["7d"]
        assert sum(fr.breakdown_seconds.values()) <= fr.window_seconds + 1.0
    await c.async_shutdown()


async def test_rolling_floors_empty_when_no_rolling_frames(
    hass: HomeAssistant,
) -> None:
    """A tracker with no rolling frames enabled → _rolling_floors returns {}."""
    from custom_components.entity_state_tracker.const import (
        CONF_ENTITY,
        CONF_FRAMES,
        CONF_MIN_STATE_DURATION,
        CONF_MODE,
        FRAMES,
        MODE_ALL,
    )

    entry = MockConfigEntry(
        version=1,
        domain=DOMAIN,
        title="Calendar only",
        data={
            CONF_ENTITY: "binary_sensor.front_door",
            CONF_MODE: MODE_ALL,
            # Only calendar frames — no 24h/7d.
            CONF_FRAMES: {f: f in ("today", "month") for f in FRAMES},
            CONF_MIN_STATE_DURATION: 0,
        },
        entry_id="est_calendar_only",
        unique_id=f"{DOMAIN}_binary_sensor.front_door_{MODE_ALL}_cal",
    )
    c = await _make_coordinator(hass, entry)
    assert c._rolling_floors([], _utc(2026, 6, 10, 12, 0)) == {}


async def test_rolling_regression_calendar_frames_unchanged(
    hass: HomeAssistant,
    patch_recorder: Callable[[Any], None],
) -> None:
    """Calendar frames (today/yesterday/30d/month/year) are byte-identical
    whether or not the recorder retention patch is applied — the fix touches
    ONLY 24h/7d."""
    from custom_components.entity_state_tracker.const import (
        CONF_ENTITY,
        CONF_FRAMES,
        CONF_MIN_STATE_DURATION,
        CONF_MODE,
        FRAMES,
        MODE_ALL,
    )

    entry = MockConfigEntry(
        version=1,
        domain=DOMAIN,
        title="All frames regression",
        data={
            CONF_ENTITY: "binary_sensor.front_door",
            CONF_MODE: MODE_ALL,
            CONF_FRAMES: {f: True for f in FRAMES},
            CONF_MIN_STATE_DURATION: 0,
        },
        entry_id="est_regression_all",
        unique_id=f"{DOMAIN}_binary_sensor.front_door_{MODE_ALL}_reg",
    )
    now = _utc(2026, 6, 10, 15, 0)
    patch_recorder([_FakeState("on", _utc(2026, 6, 1, 0, 0))])
    c = await _make_coordinator(hass, entry)
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        await _first_refresh(hass, c)
        c._ledger.last_state = "on"
        c._ledger.last_changed_ts = _utc(2026, 6, 1, 0, 0).isoformat()
        c._ledger.daily = {
            "2026-06-08": {"on": {"secs": 86400.0, "count": 1}},
            "2026-06-09": {"on": {"secs": 86400.0, "count": 1}},
        }
        with _patch_retention(30):
            data = await c._async_update_data()
    calendar = ("today", "yesterday", "30d", "last_week", "month", "last_month", "year")
    for key in calendar:
        fr = data.frames[key]
        assert sum(fr.breakdown_seconds.values()) <= fr.window_seconds + 1.0
    await c.async_shutdown()


# --------------------------------------------------------------------------- #
# Layer 3: config-state heal (separator/case drift → real recorded names)
# --------------------------------------------------------------------------- #


def _specific_entry_with(
    states: list[str],
    target: list[str] | None = None,
    entity: str = "person.alex",
) -> MockConfigEntry:
    """Build a specific-mode entry with the given (possibly drifted) states."""
    from custom_components.entity_state_tracker.const import (
        CONF_ENABLE_COMPLIANCE as _CEC,
    )
    from custom_components.entity_state_tracker.const import CONF_ENTITY as _CE
    from custom_components.entity_state_tracker.const import CONF_FRAMES as _CF
    from custom_components.entity_state_tracker.const import (
        CONF_MIN_STATE_DURATION as _CMD,
    )
    from custom_components.entity_state_tracker.const import CONF_MODE as _CMO
    from custom_components.entity_state_tracker.const import CONF_STATES as _CS
    from custom_components.entity_state_tracker.const import CONF_TARGET as _CT
    from custom_components.entity_state_tracker.const import (
        FRAMES as _FR,
    )
    from custom_components.entity_state_tracker.const import (
        MODE_SPECIFIC as _MS,
    )

    data: dict[str, Any] = {
        _CE: entity,
        _CMO: _MS,
        _CS: states,
        _CEC: target is not None,
        _CF: {f: f in ("today",) for f in _FR},
        _CMD: 0,
    }
    if target is not None:
        data[_CT] = target
        from custom_components.entity_state_tracker.const import (
            CONF_TARGET_THRESHOLD as _CTT,
        )

        data[_CTT] = 80
    return MockConfigEntry(
        version=1,
        domain=DOMAIN,
        title="Alex",
        data=data,
        entry_id="est_heal_entry",
    )


async def test_heal_rewrites_drifted_tracked_states(hass: HomeAssistant) -> None:
    """Stored underscore states snap to the recorded spaced names on first-refresh."""
    from custom_components.entity_state_tracker.const import CONF_STATES as _CS

    entry = _specific_entry_with(["city_centre", "gym"])
    c = await _make_coordinator(hass, entry)
    # Simulate the ledger carrying the REAL recorded state names.
    c._seen = {"city centre", "gym"}
    c._heal_config_states()
    # In-memory config healed THIS boot.
    assert c.tracked_states == ["city centre", "gym"]
    # Entry rewritten permanently.
    assert entry.data[_CS] == ["city centre", "gym"]


async def test_heal_rewrites_target_states_too(hass: HomeAssistant) -> None:
    """The compliance target has the same drift class and is healed too."""
    from custom_components.entity_state_tracker.const import CONF_TARGET as _CT

    entry = _specific_entry_with(["city_centre"], target=["train_station"])
    c = await _make_coordinator(hass, entry)
    c._seen = {"city centre", "train station"}
    c._heal_config_states()
    assert c.target_states == ["train station"]
    assert entry.data[_CT] == ["train station"]


async def test_heal_noop_when_already_correct(hass: HomeAssistant) -> None:
    """A clean config is not rewritten (no reload loop)."""
    entry = _specific_entry_with(["city centre", "gym"])
    c = await _make_coordinator(hass, entry)
    c._seen = {"city centre", "gym"}
    with patch.object(hass.config_entries, "async_update_entry") as upd:
        c._heal_config_states()
    upd.assert_not_called()


async def test_heal_leaves_unmatched_state_untouched(hass: HomeAssistant) -> None:
    """A stored state with no recorded match is kept as-is (Layer 2 covers it)."""
    from custom_components.entity_state_tracker.const import CONF_STATES as _CS

    entry = _specific_entry_with(["never_seen_zone", "gym"])
    c = await _make_coordinator(hass, entry)
    c._seen = {"gym"}  # never_seen_zone absent from history
    c._heal_config_states()
    assert c.tracked_states == ["never_seen_zone", "gym"]
    # Nothing changed → entry not rewritten.
    assert entry.data[_CS] == ["never_seen_zone", "gym"]


async def test_heal_skips_a_builtin_state_of_its_own(hass: HomeAssistant) -> None:
    """G-09: ``not_home`` is a state a person reports without having done so yet;
    a zone "Not home" already recorded is a DIFFERENT state, so the heal must not
    rewrite the config onto it (a later real ``not_home`` would never count)."""
    entry = _specific_entry_with(["not_home", "city_centre"])
    c = await _make_coordinator(hass, entry)
    c._seen = {"home", "not home", "city centre"}
    c._heal_config_states()
    assert c.tracked_states == ["not_home", "city centre"]


async def test_heal_skips_a_target_another_config_value_names(
    hass: HomeAssistant,
) -> None:
    """G-09: two config values fold equal (``on_hold`` and ``on hold``) and only
    ``on hold`` is recorded so far; ``on_hold`` must not be merged onto it."""
    from custom_components.entity_state_tracker.const import CONF_STATES as _CS

    entry = _specific_entry_with(["on_hold", "on hold"], entity="sensor.job")
    c = await _make_coordinator(hass, entry)
    c._seen = {"on hold"}
    with patch.object(hass.config_entries, "async_update_entry") as upd:
        c._heal_config_states()
    upd.assert_not_called()
    assert c.tracked_states == ["on_hold", "on hold"]
    assert entry.data[_CS] == ["on_hold", "on hold"]


async def test_frames_resolve_against_known_states_not_the_window(
    hass: HomeAssistant,
    patch_recorder: Callable[[Any], None],
) -> None:
    """G-08 end to end: today's window holds only the zone "not home", while the
    tracker knows ``not_home`` as a distinct state; today's percent must not
    count the zone's time as ``not_home``."""
    now = _utc(2026, 6, 10, 12, 0)
    entry = _specific_entry_with(["not_home"])
    patch_recorder.mock.side_effect = lambda *a, **k: [  # type: ignore[attr-defined]
        _FakeState("not home", a[2])
    ]
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        c = await _make_coordinator(hass, entry)
        await _first_refresh(hass, c)
        assert c.tracked_states == ["not_home"]  # G-09: not healed onto the zone
        assert c.data.frames["today"].percent == pytest.approx(100.0)  # drift-only
        # Known through the ledger only (e.g. past the _seen cap), not _seen.
        c._ledger.daily["2026-06-01"] = {"not_home": {"secs": 60.0, "count": 1}}
        await c.async_refresh()
    assert "not_home" not in c._seen
    assert "not_home" in c.known_states
    assert c.data.frames["today"].percent == 0.0
    await c.async_shutdown()


async def test_heal_noop_when_no_recorded_states(hass: HomeAssistant) -> None:
    """Empty seen-set → heal is a no-op (nothing to snap against)."""
    entry = _specific_entry_with(["city_centre"])
    c = await _make_coordinator(hass, entry)
    c._seen = set()
    with patch.object(hass.config_entries, "async_update_entry") as upd:
        c._heal_config_states()
    upd.assert_not_called()
    assert c.tracked_states == ["city_centre"]


async def test_heal_fires_on_fresh_install_via_first_refresh(
    hass: HomeAssistant,
    patch_recorder: Callable[[Any], None],
) -> None:
    """End-to-end: a FRESH install heals on the first refresh, not only boot 2.

    Regression for the seed-order bug — _seen was frozen before backfill, so on a
    fresh install (empty ledger) the heal snapped against an empty set and no-oped.
    The fix unions the backfill-discovered states into _seen before the heal. Here
    the ledger starts empty and the recorder returns the SPACED state for each
    backfilled day; the stored underscore config must heal to the spaced name on
    THIS first refresh.
    """
    from custom_components.entity_state_tracker.const import CONF_STATES as _CS

    now = _utc(2026, 6, 10, 12, 0)
    entry = _specific_entry_with(["city_centre"])
    # Recorder reports the real SPACED state for every backfilled closed day.
    patch_recorder.mock.side_effect = lambda *a, **k: [  # type: ignore[attr-defined]
        _FakeState("city centre", a[2])
    ]
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        c = await _make_coordinator(hass, entry)
        await _first_refresh(hass, c)
    # Healed in-memory this boot AND persisted to the entry — no second boot needed.
    assert c.tracked_states == ["city centre"]
    assert entry.data[_CS] == ["city centre"]
    await c.async_shutdown()


async def test_custom_frame_uses_recorder_seam_branch(
    hass: HomeAssistant,
    patch_recorder: Callable[[Any], None],
) -> None:
    """A custom rolling frame (#61) is routed through the recorder-seam branch,
    like 24h/7d — NOT the calendar-``else`` path.

    Regression guard for the coordinator's two seam sites (coordinator.py ~829
    rolling-floor list + ~850 ``is_rolling_frame`` ledger_upper branch).
    Reverting either to the old hardcoded ``_ROLLING_FRAMES`` tuple drops a
    custom key from the rolling set, so the frame is computed via the calendar
    ``else`` path — which passes ``ledger_upper_local_day=None`` to
    compute_frame. The seam branch instead passes the floor's local day (a real
    ISO date). We spy the kwarg the COORDINATOR actually passes for the custom
    key: non-None ⇒ seam branch. This observes the coordinator's own routing
    (not the predicate in isolation), so the hardcoded-tuple revert fails it.
    """
    now = _utc(2026, 6, 10, 12, 0)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_ENTITY: "climate.living_room",
            CONF_MODE: MODE_SPECIFIC,
            CONF_STATES: ["heat"],
            CONF_FRAMES: {"today": True, "6h": True},
            "min_state_duration": 0,
        },
        unique_id="seam_custom",
    )
    patch_recorder([_FakeState("heat", _utc(2026, 6, 10, 0, 0))])
    real_compute = coord_mod.compute_frame
    seen: dict[str, Any] = {}

    def _spy(frame_key, *a, **k):
        seen[frame_key] = k.get("ledger_upper_local_day")
        return real_compute(frame_key, *a, **k)

    with (
        patch.object(coord_mod.dt_util, "utcnow", return_value=now),
        patch.object(coord_mod, "compute_frame", side_effect=_spy),
    ):
        c = await _make_coordinator(hass, entry)
        await _first_refresh(hass, c)

    assert "6h" in seen, "custom frame was not computed at all"
    # Seam branch sets ledger_upper_local_day to the floor's local day; the
    # calendar ``else`` path (what the hardcoded-tuple revert forces) leaves it
    # None. A real ISO date here proves the custom key took the seam branch.
    assert seen["6h"] is not None, (
        f"custom frame '6h' took the calendar else-path "
        f"(ledger_upper_local_day={seen['6h']!r}); expected the recorder-seam branch"
    )
    await c.async_shutdown()


# --------------------------------------------------------------------------- #
# Edge emission through the REAL tick (P-03 / P-04 / F-20) + hysteresis window
# scoping (F-22) + persistence (F-49) + flush race (F-50)
# --------------------------------------------------------------------------- #


def _local_midnight_utc(hass: HomeAssistant, y: int, m: int, d: int) -> dt.datetime:
    tz = dt_util.get_time_zone(hass.config.time_zone)
    return dt.datetime(y, m, d, tzinfo=tz).astimezone(dt.UTC)


async def _edge_coord(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
    frames: list[str],
    prime_at: dt.datetime,
) -> tuple[EntityStateTrackerCoordinator, list[Event]]:
    """A primed all-states coordinator limited to ``frames`` + a dominant-edge log."""
    c = await _prime(hass, entry, prime_at, patch_recorder)
    _unsub_live(c)
    c.enabled_frames = frames
    c._ledger.last_state = None  # no open visit: rows come from the fake recorder
    c._ledger.last_changed_ts = None
    seen: list[Event] = []
    hass.bus.async_listen(coord_mod.EVENT_DOMINANT_CHANGED, seen.append)
    return c, seen


async def _tick(
    hass: HomeAssistant,
    c: EntityStateTrackerCoordinator,
    patch_recorder: Callable[[Any], None],
    rows: list[_FakeState],
    now: dt.datetime,
) -> None:
    """Run one REAL ``_async_update_data`` at ``now`` and commit it as ``c.data``."""
    patch_recorder(rows)
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        c.data = await c._async_update_data()
    await hass.async_block_till_done()


async def test_failed_tick_fires_nothing_then_fires_once(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """P-04: edges are fired only after the whole tick succeeds.

    ``today`` flips on -> off in tick 2, but ``7d`` (computed after it) raises an
    error the per-frame isolation does not catch. Before the fix ``today``'s edge
    was already on the bus when the tick failed, and — ``self.data`` keeping the
    old frames — it re-fired on every retry. Now the failed tick fires nothing and
    the first successful tick fires the edge exactly once.
    """
    m = _local_midnight_utc(hass, 2026, 6, 10)
    hour = dt.timedelta(hours=1)
    c, seen = await _edge_coord(
        hass, all_states_config_entry, patch_recorder, ["today", "7d"], m + hour
    )
    rows = [_FakeState("on", m - hour), _FakeState("off", m + 2 * hour)]
    await _tick(hass, c, patch_recorder, rows, m + 3 * hour)  # baseline: on leads
    assert seen == []

    real = coord_mod.compute_frame

    def _boom_on_7d(frame_key, *a, **k):
        if frame_key == "7d":
            raise TypeError("not a data anomaly")
        return real(frame_key, *a, **k)

    with patch.object(coord_mod, "compute_frame", side_effect=_boom_on_7d):
        for _ in range(2):  # persistent failure: retried every tick
            with pytest.raises(TypeError):
                await _tick(hass, c, patch_recorder, rows, m + 5 * hour)
    await hass.async_block_till_done()
    assert seen == []  # nothing fired by a failed tick, however often retried

    await _tick(hass, c, patch_recorder, rows, m + 5 * hour)  # recovers
    assert [e.data["dominant"] for e in seen] == ["off"]
    await _tick(hass, c, patch_recorder, rows, m + 6 * hour)  # steady: no repeat
    assert len(seen) == 1
    await c.async_shutdown()


async def test_edges_fire_even_when_the_flush_fails(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """P-04: a failing disk must not silence automations (edges are independent
    of the flush; the in-memory ledger/frames are truth)."""
    m = _local_midnight_utc(hass, 2026, 6, 10)
    hour = dt.timedelta(hours=1)
    c, seen = await _edge_coord(
        hass, all_states_config_entry, patch_recorder, ["today"], m + hour
    )
    rows = [_FakeState("on", m - hour), _FakeState("off", m + 2 * hour)]
    await _tick(hass, c, patch_recorder, rows, m + 3 * hour)
    with patch.object(c, "_async_flush", side_effect=OSError("disk full")):
        await _tick(hass, c, patch_recorder, rows, m + 5 * hour)
    assert [e.data["dominant"] for e in seen] == ["off"]
    await c.async_shutdown()


async def test_midnight_blip_multi_tick_fires_no_phantom_edge(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """P-03: the reset tick is unsettled; its blip-skewed result must not become
    the baseline the next (settled) tick compares against.

    ``today`` resets at local midnight M. An entity held ``on`` blips ``off`` at
    M+5s..M+41s. Tick 1 (M+40s) sees ``off`` leading a 40 s-old window; tick 2
    (M+100s, a normal 60 s poll later) sees ``on`` leading. Before the fix tick 1
    was stored as prior and tick 2 fired a phantom ``off -> on``.
    """
    m = _local_midnight_utc(hass, 2026, 6, 10)
    c, seen = await _edge_coord(
        hass,
        all_states_config_entry,
        patch_recorder,
        ["today"],
        m - dt.timedelta(hours=1),
    )
    s = dt.timedelta(seconds=1)
    rows = [
        _FakeState("on", m - dt.timedelta(hours=1)),
        _FakeState("off", m + 5 * s),
        _FakeState("on", m + 41 * s),
    ]
    for age in (40, 100, 160):
        await _tick(hass, c, patch_recorder, rows, m + age * s)
    assert seen == [], [e.data for e in seen]
    assert c.data.frames["today"].dominant == "on"
    await c.async_shutdown()


async def test_settled_ticks_still_fire_a_genuine_dominant_edge(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """F-20: a real tick DOES fire a real edge once both ticks are settled.

    Pins the other side of the Invariant-D gate: a coordinator that never fires
    (or forces ``window_settled`` False) passes every "no phantom" test.
    """
    m = _local_midnight_utc(hass, 2026, 6, 10)
    hour = dt.timedelta(hours=1)
    c, seen = await _edge_coord(
        hass, all_states_config_entry, patch_recorder, ["today"], m + hour
    )
    rows = [
        _FakeState("on", m - hour),
        _FakeState("off", m + 2 * hour),
    ]
    await _tick(hass, c, patch_recorder, rows, m + 3 * hour)  # on 2h vs off 1h
    assert c.data.frames["today"].dominant == "on"
    assert seen == []  # baseline tick: no prior edge
    await _tick(hass, c, patch_recorder, rows, m + 5 * hour)  # on 2h vs off 3h
    assert c.data.frames["today"].dominant == "off"
    assert [e.data["frame"] for e in seen] == ["today"]
    assert seen[0].data["dominant"] == "off"
    assert seen[0].data["previous_dominant"] == "on"
    await c.async_shutdown()


async def test_baseline_tick_exactly_at_settle_age_counts_as_settled(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """F-20: age == DOMINANT_SETTLE is settled (``>=``, not ``>``).

    The tick at exactly DOMINANT_SETTLE after the reset must become the baseline,
    so a genuine flip on the next tick fires. With ``>`` it is unsettled, no
    baseline is stored, and the flip is silently swallowed.
    """
    m = _local_midnight_utc(hass, 2026, 6, 10)
    s = dt.timedelta(seconds=1)
    settle = coord_mod.DOMINANT_SETTLE
    c, seen = await _edge_coord(
        hass, all_states_config_entry, patch_recorder, ["today"], m - 3600 * s
    )
    rows = [
        _FakeState("on", m - 3600 * s),
        _FakeState("off", m + 10 * s),
        _FakeState("on", m + settle + 30 * s),
    ]
    # Tick 1 at EXACTLY settle age: off (50 s) leads on (10 s).
    await _tick(hass, c, patch_recorder, rows, m + settle)
    assert c.data.frames["today"].dominant == "off"
    # Tick 2 later: on (580 s) overtakes off (80 s).
    await _tick(hass, c, patch_recorder, rows, m + settle + 600 * s)
    assert c.data.frames["today"].dominant == "on"
    assert [e.data["dominant"] for e in seen] == ["on"]
    await c.async_shutdown()


async def _yesterday_tick(
    hass: HomeAssistant,
    c: EntityStateTrackerCoordinator,
    patch_recorder: Callable[[Any], None],
    day: str,
    buckets: dict[str, dict[str, float]],
    now: dt.datetime,
) -> TrackerData:
    """One real tick of ``yesterday`` with ``day``'s closed ledger bucket set."""
    c._ledger.daily = {day: {k: {"secs": v, "count": 1} for k, v in buckets.items()}}
    c._ledger.last_updated_day = day
    patch_recorder([])
    with patch.object(coord_mod.dt_util, "utcnow", return_value=now):
        return await c._async_update_data()


async def test_hysteresis_does_not_carry_across_a_calendar_roll(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """F-22: `yesterday` rolls to a DISJOINT day; the previous day's dominant is
    not an incumbent. A near-tie (on leads by 0.7% < the 1% margin) must report
    the TRUE leader, exactly like a freshly reloaded instance would."""
    n10 = _local_midnight_utc(hass, 2026, 6, 10) + dt.timedelta(hours=12)
    n11 = n10 + dt.timedelta(days=1)
    c, _ = await _edge_coord(
        hass, all_states_config_entry, patch_recorder, ["yesterday"], n10
    )
    r1 = await _yesterday_tick(
        hass, c, patch_recorder, "2026-06-09", {"off": 60000.0, "on": 26400.0}, n10
    )
    assert r1.frames["yesterday"].dominant == "off"
    c.data = r1
    # Next day: near-tie, on ahead by 600 s of 86400 (0.69%).
    r2 = await _yesterday_tick(
        hass, c, patch_recorder, "2026-06-10", {"on": 43500.0, "off": 42900.0}, n11
    )
    assert r2.frames["yesterday"].dominant == "on"
    await c.async_shutdown()


async def test_hysteresis_still_carries_within_the_same_calendar_window(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """F-22 anti-over-reach: inside ONE window the incumbent is still defended
    (near-tie keeps the incumbent) — only a roll resets it."""
    n10 = _local_midnight_utc(hass, 2026, 6, 10) + dt.timedelta(hours=12)
    c, _ = await _edge_coord(
        hass, all_states_config_entry, patch_recorder, ["yesterday"], n10
    )
    r1 = await _yesterday_tick(
        hass, c, patch_recorder, "2026-06-09", {"off": 43200.0, "on": 43200.0}, n10
    )
    c.data = r1
    incumbent = r1.frames["yesterday"].dominant
    other = "on" if incumbent == "off" else "off"
    r2 = await _yesterday_tick(
        hass,
        c,
        patch_recorder,
        "2026-06-09",
        {incumbent: 42900.0, other: 43500.0},  # challenger leads by 0.69% < 1%
        n10 + dt.timedelta(minutes=1),
    )
    assert r2.frames["yesterday"].dominant == incumbent
    await c.async_shutdown()


async def test_restart_reseeds_incumbent_only_for_the_same_calendar_window(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """F-22 persistence: ``last_dominant_window`` scopes the restart re-seed.

    Same window recorded -> incumbent defended; different window, or a legacy
    store with no window at all -> stale, the raw leader wins (once).
    """
    n11 = _local_midnight_utc(hass, 2026, 6, 11) + dt.timedelta(hours=12)
    ws = "2026-06-10T00:00:00" + dt_util.as_local(n11).isoformat()[-6:]
    near_tie = {"on": 43500.0, "off": 42900.0}  # on leads by 0.69% < 1%
    outcomes = {}
    for label, windows in (
        ("same", {"yesterday": ws}),
        ("other", {"yesterday": "2026-06-09T00:00:00" + ws[-6:]}),
        ("legacy", {}),
    ):
        c, _ = await _edge_coord(
            hass, all_states_config_entry, patch_recorder, ["yesterday"], n11
        )
        c.data = None  # restart boundary: no in-memory prior
        c._ledger.last_dominant = {"yesterday": "off"}
        c._ledger.last_dominant_window = dict(windows)
        r = await _yesterday_tick(hass, c, patch_recorder, "2026-06-10", near_tie, n11)
        outcomes[label] = r.frames["yesterday"].dominant
        assert r.frames["yesterday"].window_start == ws
        await c.async_shutdown()
    assert outcomes == {"same": "off", "other": "on", "legacy": "on"}


async def test_dominant_and_its_window_are_persisted_through_a_fresh_store(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """F-49: a CHANGED dominant (and its window) must be marked dirty and reach
    disk — read through a brand-new store instance, not the cached one."""
    from custom_components.entity_state_tracker.storage import EntityStateTrackerStore

    n10 = _local_midnight_utc(hass, 2026, 6, 10) + dt.timedelta(hours=12)
    c, _ = await _edge_coord(
        hass, all_states_config_entry, patch_recorder, ["yesterday", "7d"], n10
    )
    await c._async_flush()  # settle priming writes
    assert c._dirty is False
    c._ledger.last_dominant = {}
    c._ledger.last_dominant_window = {}
    r = await _yesterday_tick(
        hass, c, patch_recorder, "2026-06-09", {"off": 60000.0, "on": 26400.0}, n10
    )
    fresh = EntityStateTrackerStore(hass, c._entry_id)
    on_disk = (await fresh.load()).trackers[c._entry_id]
    assert on_disk.last_dominant["yesterday"] == "off"
    assert (
        on_disk.last_dominant_window["yesterday"] == r.frames["yesterday"].window_start
    )
    assert "7d" not in on_disk.last_dominant_window  # rolling: no window recorded
    await c.async_shutdown()


async def test_legacy_store_without_dominant_window_loads_clean() -> None:
    """F-22: a store written before ``last_dominant_window`` loads with {}."""
    from custom_components.entity_state_tracker.models import TrackerLedger

    legacy = TrackerLedger.from_dict(
        {"entity_id": "e.x", "mode": "all_states", "last_dominant": {"today": "on"}}
    )
    assert legacy.last_dominant == {"today": "on"}
    assert legacy.last_dominant_window == {}
    assert TrackerLedger.from_dict(legacy.to_dict()).last_dominant_window == {}


async def test_flush_clears_dirty_before_the_save_so_a_fold_during_it_survives(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """F-50 (F2): ``_dirty`` is cleared BEFORE awaiting the save. A fold that
    lands while the save is in flight re-dirties the ledger for the next flush;
    clearing after the await would silently drop it."""
    c, _ = await _edge_coord(
        hass,
        all_states_config_entry,
        patch_recorder,
        ["today"],
        _utc(2026, 6, 10, 12, 0),
    )
    c._ledger.last_state = "off"
    c._ledger.last_changed_ts = _utc(2026, 6, 10, 12, 0).isoformat()
    c._dirty = True

    async def _save_with_a_fold_in_flight(_data: Any) -> None:
        with patch.object(c._debouncer, "async_schedule_call"):
            c._handle_state_change(
                _state_event("binary_sensor.front_door", "on", _utc(2026, 6, 10, 12, 5))
            )

    with patch.object(c.store, "save", side_effect=_save_with_a_fold_in_flight):
        await c._async_flush()
    assert c._dirty is True  # the in-flight fold is still owed a write
    await c.async_shutdown()


async def test_tick_resuming_after_shutdown_does_not_flush(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """F-37: a tick suspended on the recorder when the entry unloads must not
    fire edges, prune or flush its stale ledger over the reloaded one."""
    now = _utc(2026, 6, 10, 12)
    c = await _prime(hass, all_states_config_entry, now, patch_recorder)
    _unsub_live(c)
    before = c.data

    async def _query_then_unload(*_args: Any) -> list:
        c._shutdown_requested = True  # unload landed mid-query
        return []

    patch_recorder.mock.side_effect = _query_then_unload
    c._dirty = True
    with (
        patch.object(c, "_async_flush", new=AsyncMock()) as flush,
        patch.object(c, "_prune_ledger") as prune,
        patch.object(coord_mod.dt_util, "utcnow", return_value=now),
    ):
        result = await c._async_update_data()

    assert result is before
    flush.assert_not_awaited()
    prune.assert_not_called()  # edges fire after prune, so none fired either
    await c.async_shutdown()


async def test_fold_visit_caps_distinct_states_per_day(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """F-13: past LEDGER_DAY_STATE_CAP a NEW state's time is not stored for the
    day; a state already in the day keeps accruing."""
    from custom_components.entity_state_tracker.const import LEDGER_DAY_STATE_CAP

    now = _utc(2026, 6, 10, 12, 0)
    c = await _prime(hass, all_states_config_entry, now, patch_recorder)
    ledger = c._ledger
    assert ledger is not None
    ledger.daily["2026-06-10"] = {
        f"s{i}": {"secs": 1.0, "count": 1} for i in range(LEDGER_DAY_STATE_CAP)
    }
    t0, t1 = _utc(2026, 6, 10, 11, 0), _utc(2026, 6, 10, 11, 1)
    c._fold_visit(ledger, "overflow", t0, t1)
    assert "overflow" not in ledger.daily["2026-06-10"]
    c._fold_visit(ledger, "s0", t0, t1)
    assert ledger.daily["2026-06-10"]["s0"]["secs"] == 61.0
    # A glitch after a capped-out visit must not create its predecessor's key.
    c.min_state_duration = 30
    c._fold_visit(ledger, "overflow2", t0, t1)
    c._fold_visit(ledger, "blip", t1, _utc(2026, 6, 10, 11, 1, 5))
    assert len(ledger.daily["2026-06-10"]) == LEDGER_DAY_STATE_CAP
    await c.async_shutdown()


async def test_tick_recorder_error_keeps_last_values(
    hass: HomeAssistant,
    all_states_config_entry: MockConfigEntry,
    patch_recorder: Callable[[Any], None],
) -> None:
    """Prod 0.3.1: one tracker went unavailable for a whole tick at 04:13, a
    minute after the recorder's nightly purge. A recorder error on the tick query
    now keeps the last good values instead of stranding every entity, for up to
    RECORDER_FAIL_TOLERANCE polls; a persistent failure, or one with no prior
    data, still raises."""
    from sqlalchemy.exc import OperationalError

    c = await _make_coordinator(hass, all_states_config_entry)
    await _first_refresh(hass, c)
    prior = c.data
    assert prior is not None
    err = OperationalError("x", {}, Exception("locked"))
    patch_recorder.mock.side_effect = err  # type: ignore[attr-defined]
    for _ in range(coord_mod.RECORDER_FAIL_TOLERANCE):
        assert await c._async_update_data() is prior
    with pytest.raises(OperationalError):  # persistent → surfaces (unavailable)
        await c._async_update_data()
    patch_recorder.mock.side_effect = None  # type: ignore[attr-defined]
    await c._async_update_data()  # a success resets the streak
    assert c._recorder_fail_streak == 0
    patch_recorder.mock.side_effect = err  # type: ignore[attr-defined]
    c.data = None  # type: ignore[assignment]
    with pytest.raises(OperationalError):  # no prior data → raise at once
        await c._async_update_data()
    await c.async_shutdown()
