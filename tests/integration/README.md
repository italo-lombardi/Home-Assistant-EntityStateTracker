# Integration smoke tests

Live tests against a running Home Assistant instance. Run after deploying
changes to `custom_components/entity_state_tracker/`.

Replace `<container>` with your HA container name and `<ha-config-checkout>`
with the working directory of your HA config throughout.

## Why run against the HA host

HA is reachable at `http://localhost:8123` **on the machine/container running
HA**; a remote host's `localhost` does not reach it. Run the smoke script where
HA runs (e.g. inside the container, as shown below). Set `EST_SMOKE_BASE_URL`
if HA is reachable at a different URL.

## Quick run

```bash
# 1. Deploy the integration to HA's config/custom_components
docker cp custom_components/entity_state_tracker/. \
  <container>:<ha-config-checkout>/config/custom_components/entity_state_tracker/

# 2. Copy the smoke script in
docker cp tests/integration/smoke.py <container>:/tmp/smoke.py

# 3. Run with a long-lived access token (see "Get a token" below)
docker exec -e EST_SMOKE_TOKEN="<long-lived-token>" <container> \
  python3 /tmp/smoke.py

# Fast mode (45 s wait_for timeouts instead of 60 s):
docker exec -e EST_SMOKE_TOKEN="<long-lived-token>" -e EST_SMOKE_FAST=1 <container> \
  python3 /tmp/smoke.py

# Run a subset of edge cases (comma-separated EC numbers):
docker exec -e EST_SMOKE_TOKEN="<long-lived-token>" -e EST_SMOKE_EC="5,6,7" <container> \
  python3 /tmp/smoke.py

# Keep the config entries this run creates (default: delete them at the end):
docker exec -e EST_SMOKE_TOKEN="<long-lived-token>" -e EST_SMOKE_KEEP=1 <container> \
  python3 /tmp/smoke.py
```

If `python3` is not on `PATH` in your setup, substitute the full path to the
Python interpreter that runs HA (e.g. your HA virtualenv's `bin/python3`).

## Get a token

Create a long-lived access token from the HA UI:

1. Click your user (bottom-left) to open your profile.
2. Go to the **Security** tab.
3. Under **Long-Lived Access Tokens**, click **Create Token**, name it, and
   copy the value — it is shown only once.

Pass it as `EST_SMOKE_TOKEN`.

## EC12 (restart persistence) configuration

EC12 restarts HA in-place to prove the ledger survives a restart, so it needs
to know how to relaunch HA. It is **skipped** unless you point it at your HA
working directory via env vars:

```bash
docker exec \
  -e EST_SMOKE_TOKEN="<long-lived-token>" \
  -e EST_SMOKE_HA_DIR="<ha-config-checkout>" \
  <container> python3 /tmp/smoke.py
```

- `EST_SMOKE_HA_DIR` — HA working directory to `cd` into before relaunch
  (required for EC12; unset → EC12 skips with a notice).
- `EST_SMOKE_PYTHON` — Python interpreter used to relaunch HA (default
  `python3`; set to your HA venv's `bin/python` if needed).
- `EST_SMOKE_HA_CONFIG` — config dir passed to HA's `-c` flag (default
  `./config`, relative to `EST_SMOKE_HA_DIR`).

## How it works — no hardcoded IDs

The test creates its own dedicated tracked entities (via `POST /api/states`,
namespaced `sensor.est_smoke_*_<run>`) and its own config entries (via the REST
config-flow), then discovers each emitted EST entity through the
**entity-registry websocket** by its predictable `unique_id`
(`<entry_id>_<frame>_<metric>` for frame sensors, `<entry_id>__<metric>` for the
binary sensors). No entity_id from the live HA is assumed. Every entry it creates
is deleted at the end unless `EST_SMOKE_KEEP=1`.

## Dependencies

`websocket-client` (present in a standard HA environment) is required for the
entity-registry discovery, the `entity_state_tracker_new_state` event capture
(EC6) and the Lovelace-resource check (EC15). The websocket helpers fail closed:
if it is absent, or a command or subscribe fails, the EC that needs it fails
instead of passing on an empty result.

## What is covered

| EC | Scenario |
|----|----------|
| EC1 | Specific tracker (no compliance) → a DurationSensor per enabled frame; state numeric |
| EC2 | Time in a tracked state → today duration rises; CurrentlyInState = on |
| EC3 | Non-tracked state → CurrentlyInState = off; duration does not accrue |
| EC4 | Compliance enabled → Compliant binary sensor exists; Compliant flips as threshold crosses the computed compliance_percent (read off the duration sensor's `compliance_percent` attribute) |
| EC5 | All-states tracker → a BreakdownSensor per frame; dominant = current state; each enabled frame independently carries populated `breakdown_seconds` (EC5b — the data the card's Frame picker binds to) |
| EC6 | New state at runtime → breakdown gains the key, `entity_state_tracker_new_state` event fires with `{entry_id, entity_id, state}` (event-only — no persistent notification) |
| EC7 | `unavailable` / `unknown` counted as ordinary breakdown rows |
| EC8 | `min_state_duration=5` → sub-5 s "flicker" visits filtered (count stays 0) |
| EC9 | Breakdown attrs are `_unrecorded` — present in live `/api/states`, excluded from recorder history |
| EC11 | Options-flow toggles a frame off → entry reloads; that frame's sensor stops being produced (unavailable) while a kept frame stays live |
| EC12 | Restart persistence: accrue, restart HA, ledger survives (per-state seconds + day_count retained) |
| EC13 | `window_coverage` / `has_gap` fields present + internally consistent (`has_gap ⟺ data_start known AND coverage<1`) |
| EC14 | Dominant hysteresis: a sub-margin near-tie does not flip the dominant state |
| EC15 | Card JS served (200) and registered as a Lovelace resource |
| EC17 | Currently-in-state reflects the LIVE entity state right after a restart with **no** transition (reads HA's state machine, not the stale ledger `last_state`) — needs `EST_SMOKE_HA_DIR` like EC12, else skips |
| EC18 | Diagnostics config-entry dump carries the full block structure (`entry`/`coordinator`/`frames`/`ledger`/`store`) with the coordinator's key fields |
| EC19 | Default entity_ids follow `id == slug(name)` (frame last); a registry rename of a sensor's entity_id leaves its `unique_id` (history anchor) and `device_id` (card discovery key) intact |
| EC20 | Two trackers on the **same** source entity coexist: distinct config entries, non-colliding unique_ids, HA-disambiguated entity_ids, distinct devices |
| EC21 | Compliance across multiple frames → one Compliant binary sensor **per** frame, each with its own `frame` attr honoring `is_on == compliance_percent >= threshold` |
| EC22 | Options flow edits the compliance target **set** and `min_state_duration` → both take effect after reload (target_states attr + diagnostics `min_state_duration`) |
| EC23 | `week` (week-to-date) frame → its `window_start` lands on the most recent local **Monday 00:00** (not "7 days ago"), and duration accrues like any frame |
| EC24 | `last_week` / `last_month` are closed prior-period windows (fixed start+end, not rolling); both stay `percent <= 100` with tracked seconds `<= window` (v0.1.6 ledger-seam over-count regression) |
| EC25 | N folded visits == N counts — a state visited across day-fold seams is counted once, not double-counted (PR #16 proxy) |
| EC26 | Options flow edits the tracked-state **set** → retroactive recompute picks up the newly-tracked state's past time |
| EC27 | Specific `breakdown_seconds` is keyed for **all** tracked states, unvisited ones zero-seeded (never missing keys) |
| EC28 | Case-insensitive state tracking: a title-case HA state (e.g. `"City Centre"`) is attributed under its lowercase breakdown key |
| EC29 | No phantom "other" slice: on a fully-covered specific tracker (gap=0) the card's `other = window − Σ(tracked) − gap` stays <1 s, and `breakdown_seconds` values are numeric floats (regression for the `int()`-truncation residue) |
| EC30 | Humanized `duration_text` (specific total) + `breakdown_text` (per state, both modes): nested `{ms,hm,dh,wd}` dicts, ordered min→max, `hm` matches floored `duration_seconds`, no `unaccounted` key in the per-state text |
| EC31 | `365d` (and `30d`) are true-rolling frames (`now − N days → now`, include now, NOT midnight-snapped): sensor exists, window spans exactly `N*86400s`, `window_start ≈ now − N days`, `percent <= 100` and tracked seconds `<= window` (far-edge whole-day over-count guard) |
| EC32 | Deleting a config entry removes its `.storage/entity_state_tracker.<entry_id>` ledger file and leaves no orphaned registry rows (needs `EST_SMOKE_HA_DIR`) |
| EC33 | Config-flow snap (v0.1.8 smart config, PR #35): a tracked state typed with underscores (`city_centre`) is stored as the recorded spaced form (`city centre`) at save, and its tracked time is attributed (`breakdown_seconds`/`duration_seconds`/`percent` non-zero, not dumped into "other"). The runtime-fold + pre-0.1.8 drift paths are unit-covered (`test_subset_percent_*`, coordinator heal tests). |
| EC34 | Served card JS carries the legend layout fix: the `legend-label` (name truncation) and `legend-value` (always-visible %) classes are present |
| EC35 | Config heal (restart-gated): a legacy drifted stored state (underscore injected into `.storage` to simulate a pre-0.1.8 config) is rewritten to the recorded spaced form after an HA restart (coordinator first-refresh heal). Skips cleanly without `EST_SMOKE_HA_DIR`. |
| EC37 | Per-state `counts` + `avg_duration_seconds` feed the card's visit-weighted transition average (PR #36 / #5): two folded visits → `counts>=2`, `avg_duration_seconds ≈ breakdown_seconds/counts` (the card computes Σ(avg·count)/Σcount from these; card JS itself covered by issue #39 / PR #42). Note: EC36 (title-cased `Unavailable` carry-forward) was removed — a live `Unavailable` dwell is correctly counted; a trailing shutdown `unavailable` row is now booked as the gap (no longer dropped), unit-covered by `test_r4_trailing_shutdown_unavailable_is_the_gap`. |
| EC47 | Named trigger `entity_state_tracker.dominant_changed` is registered and relays its bus event end-to-end: an automation using the (frame-scoped) trigger fires its action with the payload passed through as `trigger.*`, and a mismatched-frame event is filtered out. The coordinator's edge-firing *decision* (hysteresis, A/B/C suppression) is unit-covered — a real dominant flip can't be forced in a short live window (hysteresis is 1% of the frame window). Needs the websocket. |
| EC48 | Named triggers `entity_state_tracker.compliant_on` / `compliant_off` are registered and relay their bus events with the payload (`compliant`/`compliance_percent`/`threshold`) passed through. Threshold-crossing *decision* is unit-covered (shared `frame_compliant` with the compliant binary sensor). Needs the websocket. |

## Notes on semantics that shape the tests

- **percent / compliance_percent are shares of the whole window**, not of tracked
  time: `matched_secs / window_seconds`. A live test cannot move "today" percent
  to 80 % in seconds, so EC4 tests the Compliant flip by moving the *threshold*
  across the computed percent (the real invariant `is_on == percent >= threshold`).
- **Duration sensors display in hours** (`suggested_unit_of_measurement`), so 8 s
  reads as ~0.002; native unit is seconds.
- **The glitch filter lives in the recorder-backed accumulation** (`accumulate_blocks`);
  the "today" frame recomputes from the recorder each tick, so sub-threshold visits
  are filtered there. EC8 settles firmly in one state before asserting to avoid a
  tick landing mid-flick.
- **HA keeps orphaned registry entries** when an integration stops producing an
  entity; EC11 asserts the sensor goes `unavailable`, not that the registry row is
  deleted.
