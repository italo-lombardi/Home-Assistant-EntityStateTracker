"""Engine against the REAL recorder (not FakeState rows).

``FakeState`` fixtures hand ``accumulate_blocks`` a leading row whose
``last_changed`` is the visit's true (older) start. The real recorder never does
that: the synthetic include-start-time row it returns has ``last_changed`` ==
the query start. This module pins the engine against that real shape (P-01).
"""

from __future__ import annotations

import datetime as dt

from homeassistant.components.recorder import Recorder
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant.components.recorder.common import async_wait_recording_done

from custom_components.entity_state_tracker.engine import (
    accumulate_blocks,
    carry_forward_states,
    query_recorder,
)

ENTITY = "sensor.held"


async def test_held_visit_counts_once_across_day_windows(
    recorder_mock: Recorder, hass: HomeAssistant
) -> None:
    """P-01: a state held across several windows is ONE entry, on its start window.

    The recorder's include-start-time row has last_changed == window start, so
    the engine must treat a leading row at exactly window_start as a
    continuation (count 0). With ``<`` it counted +1 per window.
    """
    base = (dt_util.utcnow() + dt.timedelta(hours=2)).replace(
        minute=0, second=0, microsecond=0
    )
    minute = dt.timedelta(minutes=1)
    hass.states.async_set(ENTITY, "on", timestamp=(base + minute).timestamp())
    hass.states.async_set(ENTITY, "off", timestamp=(base + 25 * minute).timestamp())
    await async_wait_recording_done(hass)

    now = base + dt.timedelta(days=1)
    windows = [(base + i * 10 * minute, base + (i + 1) * 10 * minute) for i in range(3)]
    per_window = []
    for start, end in windows:
        rows = await query_recorder(hass, ENTITY, start, end)
        assert rows, "recorder returned no rows"
        per_window.append(
            (rows[0], accumulate_blocks(carry_forward_states(rows), start, end, 0, now))
        )

    # Window 2 and 3 open with the synthetic start row: the real recorder stamps
    # it with the window start. If HA ever changes this the test must say so.
    assert per_window[1][0].last_changed == windows[1][0]
    assert per_window[2][0].last_changed == windows[2][0]

    w1, w2, w3 = (blocks for _, blocks in per_window)
    assert w1["on"] == {"secs": 540.0, "count": 1}  # real entry at +1 min
    assert w2["on"] == {"secs": 600.0, "count": 0}  # continuation
    assert w3["on"] == {"secs": 300.0, "count": 0}  # continuation until off at +25
    assert w3["off"] == {"secs": 300.0, "count": 1}  # genuine entry
    assert sum(b.get("on", {}).get("count", 0) for b in (w1, w2, w3)) == 1
