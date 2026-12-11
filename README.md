# Entity State Tracker for Home Assistant

<a href="https://github.com/italo-lombardi/Home-Assistant-EntityStateTracker/releases"><img src="https://img.shields.io/github/v/release/italo-lombardi/Home-Assistant-EntityStateTracker?label=release" alt="Release"></a>
<a href="https://github.com/italo-lombardi/Home-Assistant-EntityStateTracker"><img src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fanalytics.home-assistant.io%2Fcustom_integrations.json&query=%24.entity_state_tracker.total&label=installs&color=41BDF5" alt="Marketplace Installs"></a>
<a href="https://www.home-assistant.io/"><img src="https://img.shields.io/badge/Home%20Assistant-2026.8%2B-blue.svg" alt="Home Assistant"></a>
<a href="https://github.com/italo-lombardi/Home-Assistant-EntityStateTracker/blob/main/LICENSE"><img src="https://img.shields.io/github/license/italo-lombardi/Home-Assistant-EntityStateTracker?logo=gnu&logoColor=white" alt="License"></a>
<img src="https://img.shields.io/badge/coverage-100%25-brightgreen" alt="Test Coverage">
[![Buy Me A Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-ffdd00?style=flat&logo=buy-me-a-coffee&logoColor=black)](https://buymeacoffee.com/italolombardi)
[![PayPal](https://img.shields.io/badge/PayPal-00457C?style=flat&logo=paypal&logoColor=white)](https://paypal.me/ItaloLombardi)

[![Add to HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=italo-lombardi&repository=Home-Assistant-EntityStateTracker&category=integration)
[![Add to Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=entity_state_tracker)

**Track how long any entity spends in each of its states — across many time frames at once — and keep those numbers even after the recorder purges its history.**

Point Entity State Tracker at one entity, pick a mode, and it produces duration, percentage and compliance sensors (or a per-state breakdown sensor) for `today`, `yesterday`, `24h`, `week`, `last_week`, `7d`, `30d`, `month`, `last_month`, `year`, `365d` and any custom rolling frames you add — all from a single config-flow pick, with transition metrics as attributes. It keeps its own persisted daily-bucket ledger, so a `30d`, `month`, or `year` window stays correct **past the recorder's ~10-day retention** instead of silently going incomplete. A custom Lovelace card renders it as bars, a pie/donut, or a dense multi-frame table.

---

## Features

- **Two modes, one config flow** — **specific-states** (pick the states you care about → duration + % + optional compliance score) or **all-states** (auto-discovers every state the entity visits → per-state breakdown). Choose from a menu; no YAML.
- **Many frames from one pick** — `today`, `yesterday`, `24h`, `week`, `last_week`, `7d`, `30d`, `month`, `last_month`, `year`, `365d`. Toggle each on or off; the [Frames](#frames) table below notes which are calendar-aligned vs rolling.
- **Custom rolling frames** — define your own rolling windows (e.g. `Last 12 hours`, `Last 3 days`) when the built-ins don't fit: pick an amount and unit (minutes/hours/days/weeks), 1 minute to 365 days. Add as many as you like; each gets its own sensors. See [custom rolling frames](#step-custom-rolling-frames-optional).
- **Survives recorder purge** — a self-managed daily-bucket ledger (via HA `Store`) accumulates closed days, so long windows keep working past the recorder's default ~10-day retention. Data-since-date and gap flags mean a partial window is never silently wrong.
- **Compliance** (specific mode) — declare a *target* set of desired states (`heat` **or** `auto`), and the percentage becomes a compliance score with an optional threshold that spawns a `compliant` binary sensor.
- **Transitions** — per-state entry count, average visit duration, last entered/exited times, and previous state, as attributes on each frame sensor — riding the same event stream, near-zero extra machinery.
- **Auto-discovered breakdown** — all-states mode emits one breakdown sensor per frame whose attributes hold `breakdown_seconds`, `breakdown_pct`, `counts`, and `avg_duration_seconds` per state. A brand-new state at runtime just becomes a new key — no restart, no config change — and fires an `entity_state_tracker_new_state` event.
- **DST-correct** — every percentage uses the real elapsed seconds of the window as its denominator, so a 23-hour or 25-hour DST day still reads 100%.
- **Recorder-friendly** — the churny per-state breakdown dicts and the live percent/coverage attributes are marked unrecorded, so each stored history row is just the sensor state plus a few static config attributes. Open-frame duration sensors still record a small row whenever their value changes (it grows each poll while a tracked state is held), but the rows stay tiny; see [Reducing recorder usage](#reducing-recorder-usage-optional) for the numbers. The ledger — not HA's recorder — is the long-run history store.
- **Custom Lovelace card** — bars, pie/donut, or table view; deterministic per-state colours; auto-installed as a Lovelace resource.
- **Survives HA restarts** — closed days persist in `.storage`; the open window is recomputed fresh from the recorder on start, with backfill for days missed while HA was down.

---

## Why Entity State Tracker (vs `history_stats`)

The only real equivalent for state-duration in Home Assistant is the native `history_stats` sensor — that is the baseline this integration is built to beat, and its block-accumulation algorithm is what we reuse rather than reinvent. Here is what Entity State Tracker adds:

| Gap | `history_stats` | Entity State Tracker |
|---|---|---|
| Frames per config | 1 window per YAML sensor | many frames from one config-flow pick |
| Value types | 1 (time **or** ratio **or** count) | duration + % + compliance + transition metrics together |
| Setup | hand-written YAML | config-flow UI |
| Required / target state | none | compliance % vs a declared target set |
| Windows > retention | silently incomplete past `purge_keep_days` (~10 d) | own persisted ledger survives purge |
| Auto-discover states | must pre-declare each | all-states mode discovers every state |

**No other custom integration fills this niche.** The closest HACS projects are downtime-only, single-cycle, or most-recent-state-only; none emit a *bundle* of multi-window duration / percent / breakdown sensors, and the all-states auto-discovered breakdown is a genuine gap that nothing built-in or on HACS covers (History and Logbook are timeline-only, with no numbers).

---

## Installation

Requires **Home Assistant 2026.8** or newer.

### Marketplace (Recommended)

HACS is built into Home Assistant as the **Marketplace** from 2026.11 onward — nothing extra to install.

1. In Home Assistant, go to **Settings → Marketplace** (or use the [Add to HACS](https://my.home-assistant.io/redirect/hacs_repository/?owner=italo-lombardi&repository=Home-Assistant-EntityStateTracker&category=integration) badge above).
2. Search for **Entity State Tracker** and open it.
3. Click **Download**, then restart Home Assistant.

> On Home Assistant **before 2026.11**, use HACS: if the integration isn't listed, add this repository as a custom repository (category **Integration**), then download it.

### Manual

1. Download the [latest release](https://github.com/italo-lombardi/Home-Assistant-EntityStateTracker/releases).
2. Copy the `custom_components/entity_state_tracker/` folder into your `config/custom_components/` directory.
3. Restart Home Assistant.

---

## Configuration

This integration uses a config flow accessible from **Settings > Devices & Services > Add Integration > Entity State Tracker**. One entity per config entry — to aggregate across entities, point the tracker at a Home Assistant group helper (a group is an entity too).

### Step 1: Choose the entity

Select the single entity to track. Any entity works — a climate, a light, a lock, a person, a sensor. You can also give the tracker an optional friendly name here.

![Step 1: Choose the entity](assets/00_choose_entity.png)

### Step 2: Choose the mode

A menu forks into one of two legs:

| Mode | What it does |
|------|--------------|
| **Specific states** | You pick the states to track. Produces duration + percentage sensors per frame, and — optionally — a compliance score against a target set. |
| **All states** | No state pick. Auto-discovers every state the entity visits and produces one per-state breakdown sensor per frame. |

![Step 2: Choose the mode](assets/01_choose_mode.png)

### Step 2a: Specific-states leg

| Field | Description |
|-------|-------------|
| States to track | Multi-select, prefilled with the states already seen for this entity (current state + distinct recorder states, plus `unavailable` and `unknown`), case-normalised. Free entry allowed for states not yet seen. |
| Enable compliance | When on, adds a compliance step so the percentage becomes a *score* against a desired-state set. |

![Step 2a: Specific-states leg](assets/02_specific_states.png)

### Step 2a-i: Compliance (only when enabled)

| Field | Default | Description |
|-------|---------|-------------|
| Target states | — | The desired-state **set** — compliance counts time in *any* of these (`heat` **or** `auto`). Independent of the tracked states: you can score compliance on a state you don't otherwise track. |
| Target threshold (%) | *(optional)* | 0–100. When set, a `compliant` binary sensor turns on while today's compliance is at or above this threshold. |

![Step 2a-i: Compliance](assets/03_compliance.png)

### Step 2b: All-states leg

No state pick and no compliance — every state is discovered automatically.

### Shared tail (both legs)

| Field | Default | Description |
|-------|---------|-------------|
| Frames | `today`, `yesterday`, `24h`, `7d` on | Toggle each built-in frame on or off. `week` and `last_week` are off by default to keep the default set lean; `30d`, `month`, `last_month`, `year`, and `365d` are off by default because they exceed recorder retention and fill in over time via the ledger. |
| Add custom rolling time frames | off | When on, submitting opens a short add screen (below) where you define your own rolling windows in addition to the built-ins. |
| Remove custom frames | — | Shown only when the tracker already has custom frames; tick any to delete. |
| Minimum state duration (seconds) | `0` (disabled) | Glitch filter. Contiguous visits shorter than this merge into the preceding block, so momentary flaps don't count as real visits or inflate transition counts. |

![Shared tail: frames and glitch filter](assets/04_frames.png)

### Step: custom rolling frames (optional)

When **Add custom rolling time frames** is on, a repeating screen lets you add your own rolling windows — e.g. a **Last 12 hours** frame when the built-in `Last 24 hours` is too long. Enter an amount, pick a unit (minutes / hours / days / weeks), and tick **Add another** to chain more in one session. Leave the amount at `0` and submit to finish.

| Field | Description |
|-------|-------------|
| Amount | Whole number ≥ 1. Minimum effective window is 1 minute (one poll interval); maximum is 365 days. |
| Unit | Minutes, Hours, Days, or Weeks (translated). |
| Add another | Keep the loop open to add one more; leave off (or submit an empty amount) to finish. |

A custom frame always ends *now* and looks back by its duration (rolling, like `24h`/`7d`). Each gets its own sensors and sorts after the built-ins by length. Entering an amount+unit that exactly matches a built-in (e.g. `24` hours) just enables that built-in instead of creating a duplicate; a different unit for the same duration (e.g. `1440` minutes) is kept as the custom frame you asked for. After each submit the screen shows a short notice acknowledging what happened — *"Added 'Last 12 hours'."* for a new custom frame, or *"'Last 24 hours' matches a built-in frame — enabled it."* when the amount folded into a built-in — plus a running tally of the custom frames added so far this session.

<!-- ![Add custom frames toggle](assets/04a_add_custom_toggle.png) — TODO: capture the Shared-tail screen with the "Add custom rolling time frames" toggle on -->
<!-- ![Custom frame add screen](assets/04b_custom_frame.png) — TODO: capture the repeating amount + unit + "Add another" screen -->

### Options Flow

All settings can be edited after creation via **Settings > Devices & Services > Entity State Tracker > Configure**. Editing is **within-mode only** — changing the mode means creating a new tracker (a different mode produces a different output shape that would break existing consumers). Frame and target changes reload the entry automatically. Changing the glitch filter re-backfills the ledger so history reflects the new threshold. What each change does: [Behavior reference §14](BEHAVIOR_REFERENCE.md#14-configuration-and-options-lifecycle).

<!-- ![Options Flow](assets/05_options.png) — TODO: capture 05_options.png -->

---

## Sensors created

All entities attach to a per-tracker device (`Entity State Tracker — <label>`). The exact set depends on the mode. Every attribute, and whether it is recorded: [Behavior reference §3](BEHAVIOR_REFERENCE.md#3-the-sensors-and-binary-sensors). How entity ids are built: [§13](BEHAVIOR_REFERENCE.md#13-entity-naming-and-id-stability).

### Specific-states mode

Per **enabled frame**, one **duration sensor**:

| Aspect | Value |
|--------|-------|
| State | Seconds spent in the tracked states during the frame (`device_class: duration`, unit seconds, suggested display in hours, 2 dp) |
| `state_class` | `measurement` |
| Key attributes | `source_entity`, `frame`, `percent`, `compliance_percent` and `target_threshold` (when a target is set), `tracked_states`, `target_states`, `window_start`, `data_start`, `window_coverage`, `has_gap`, plus transition metrics (`counts`, `avg_duration_seconds`, `previous_state`, `last_entered`, `last_exited`), `duration_seconds`, `window_seconds`, `unaccounted_seconds`, and the humanized `duration_text` / `breakdown_text` (see [Humanized durations](#humanized-durations)) |

Per enabled frame, the **percent** — and, when a target set is configured, the **compliance percent** — also get their own standalone `%` sensors, so `numeric_state` triggers, history graphs, and long-term Statistics can bind to them directly (they also ride along as attributes on the duration sensor):

| Entity | Type | Notes |
|--------|------|-------|
| `sensor..._in_a_tracked_state_percent_<frame>` | Sensor | "In a Tracked State % (`<frame>`)". Share of the frame spent in the tracked states, `%`, `state_class: measurement`, diagnostic. One per enabled frame. |
| `sensor..._compliance_<frame>` | Sensor | "Compliance (`<frame>`)". Share of the frame spent in the **target** set, `%`, `state_class: measurement`, diagnostic. One per enabled frame, **only when a target set is configured**. |

For pass/fail automation, a **`compliant` binary sensor is created per enabled frame** when a threshold is set:

| Entity | Type | Notes |
|--------|------|-------|
| `binary_sensor..._compliant_<frame>` | Binary Sensor | `on` while **that frame's** compliance ≥ the target threshold (only when a threshold is set). One per enabled frame — e.g. `..._compliant_today`, `..._compliant_this_month` — each scoring its own window. |
| `binary_sensor..._in_a_tracked_state` | Binary Sensor | `on` while the entity is currently in one of the tracked states. Exposes `source_entity`, `tracked_states`, and `current_state` (the live matched state). |

Each `compliant` binary sensor also exposes `source_entity`, `compliance_percent`, `tracked_states`, `target_states`, `target_threshold`, `frame`, `data_start`, `window_coverage`, and `has_gap` as attributes, so you can see *why* it is on or off at a glance.

> **Frame note:** there is **one `compliant` sensor per enabled frame**, each scoring its own window against the same threshold — so a tracker with a threshold and `today`/`month` enabled exposes both "Compliant (Today)" (live-day compliance) and "Compliant (This month)" simultaneously. Pick the frame-suffixed entity for the window you care about; the window is also shown in each sensor's `frame` attribute.

![Specific-states sensors](assets/06_specific_sensors.png)

### All-states mode

**One breakdown sensor per enabled frame** — not one sensor per state (that would leave a permanent registry orphan for every junk state the entity ever emitted). So four enabled frames means four sensors, and everything else lives in attributes:

| Entity | State | Attributes |
|--------|-------|------------|
| `sensor..._state_breakdown_<frame>` | The dominant (max-duration) state name for that frame | `source_entity`, `frame`, `breakdown_seconds` `{state: float}`, `breakdown_pct` `{state: float}`, `breakdown_text` `{state: {ms,hm,dh,wd}}` (see [Humanized durations](#humanized-durations)), `counts` `{state: int}`, `avg_duration_seconds` `{state: int}`, `previous_state`, `window_seconds`, `unaccounted_seconds`, `data_start`, `window_coverage`, `has_gap` |

- **Every state literal gets its own row** — `unavailable`, `unknown`, and `none` are counted as ordinary state names against a single wall-clock denominator, so the rows sum to ~100% of the covered window.
- **A new state seen at runtime becomes a new key**, accumulating from first-seen. No entity is created, no restart is needed. One INFO log line is written and an `entity_state_tracker_new_state` event always fires — automations can react to it with no extra configuration.
- The breakdown attributes are marked unrecorded (they change roughly every minute), so they never bloat the recorder — the ledger is the history store, and the card reads it live.

![All-states breakdown sensor + attributes](assets/07_allstates_sensor.png)

### Humanized durations

The duration sensor's **state** is seconds (`device_class: duration`), so Home Assistant converts it for display — a template reading the raw state gets a number, not the pretty string the UI shows:

```jinja
{{ states('sensor.entity_state_tracker_front_door_duration_this_week') }}
{# → "18.55"  (hours, after HA's unit conversion — not "18h 33m") #}
```

To get that human-readable form in a template, card, or notification, read the **`duration_text`** attribute. It is a dict of fixed representations, ordered from finest to coarsest granularity — total seconds, then minutes/seconds, hours/minutes, days/hours, weeks/days — each **truncated** (never rounded up) so it matches Home Assistant's own frontend duration formatter:

```yaml
duration_text:
  s: "66816s"
  ms: "1113m 36s"
  hm: "18h 33m"
  dh: "0d 18h"
  wd: "0w 0d"
```

> **Pick the representation that matches your duration's magnitude.** `s` is the whole duration in seconds (handy for math); the rest are two-unit pairs, and each pair only carries signal at its own scale — above its range the big unit reads `0` (for this 18-hour value, `wd` is `"0w 0d"` and `dh` is `"0d 18h"`, while `hm`/`ms` are the useful ones). Use `wd` for multi-week spans (a `year` frame), `dh` for multi-day, `hm` for intra-day, `ms` for short visits, `s` for exact seconds. The set is a menu, not five views you'd show at once.

Pick whichever representation fits (dot or bracket access both work):

```jinja
{{ state_attr('sensor.entity_state_tracker_front_door_duration_this_week', 'duration_text').hm }}
{# → "18h 33m" #}

{{ state_attr('sensor.entity_state_tracker_front_door_duration_this_week', 'duration_text')['wd'] }}
{# → "0w 0d" #}
```

The same shape is exposed **per state** as **`breakdown_text`** — in specific-states mode for each tracked state, and in all-states mode for every observed state (same keys and ordering as `breakdown_seconds`):

```jinja
{{ state_attr('sensor.entity_state_tracker_..._state_breakdown_this_week', 'breakdown_text').on.hm }}
{# → "18h 33m" — time the entity spent "on" this week #}

{# bracket form when the state name has spaces or symbols #}
{{ state_attr('sensor.entity_state_tracker_..._state_breakdown_this_week', 'breakdown_text')['not_home']['dh'] }}
```

The `w`/`d`/`h`/`m`/`s` suffixes are locale-neutral unit symbols (like `%` or `kWh`). Both attributes are computed live and excluded from the recorder — the ledger remains the single history store.

### Frames

Every duration/breakdown sensor exists per **enabled frame** (details: [Behavior reference §1](BEHAVIOR_REFERENCE.md#1-what-a-tracker-does); partial windows: [§7](BEHAVIOR_REFERENCE.md#7-coverage-and-fill-in)):

| Frame | Kind | Window |
|-------|------|--------|
| `today` | calendar | local midnight → now |
| `yesterday` | calendar | previous local midnight → local midnight |
| `24h` | rolling | now − 24h → now |
| `week` | calendar | local Monday 00:00 → now (week-to-date) |
| `last_week` | calendar | previous full Monday–Sunday week (closed) |
| `7d` | rolling | now − 7d → now |
| `30d` | rolling | now − 30d → now |
| `month` | calendar | 1st of the local month → now |
| `last_month` | calendar | previous full calendar month (closed) |
| `year` | calendar | Jan 1 local → now (year-to-date) |
| `365d` | rolling | now − 365d → now (the rolling sibling of `year`) |
| *custom* (`12h`, `3d`, `90m`, `2w`, …) | rolling | now − N → now, user-defined (1 minute – 365 days) |

All rolling frames (`24h`/`7d`/`30d`/`365d` **and any custom frame**) are true-rolling: `now − N → now`, **including the current moment**, consistent with each other. The recent portion is read from the **recorder's** real intra-day timeline (not a whole-day ledger bucket) so the partial window-start day isn't over-counted; the ledger fills only whole days older than the recorder covers. `30d` and `365d` (and any custom frame longer than recorder retention) reach past the recorder's retention, so their deep history comes from the ledger's whole-day buckets — the single partial day at the far edge of the window is dropped from the ledger sum (bounded under, never over), the mirror of the closed-frame seam guard. If you set recorder `purge_keep_days` very low, the oldest purged day of any rolling frame falls back to whole-day ledger granularity for that one day — bounded and unavoidable, since daily-sum buckets carry no intra-day timeline.

**Custom frames** are defined at config time (see [Step: custom rolling frames](#step-custom-rolling-frames-optional)). A custom frame is keyed by what you typed (`12h`, `1440m`) and labelled to match (`Last 12 hours`, `Last 1440 minutes`); its sensors sort after the built-ins by duration. Typing an amount+unit that *exactly matches* a built-in key (e.g. `24h`) enables that built-in rather than duplicating it; a different unit for the same duration (`1440m` = 24h) is kept as the distinct frame you asked for, because the unit you chose is the one you see.

### Reducing recorder usage (optional)

An **open-frame** duration sensor (`today`, `week`, `month`, `year`, `24h`, `7d`, `30d`, `365d`, custom frames) recomputes every poll, and its value grows while a tracked state is held, even with no state change. Home Assistant records a row whenever the value changes, so each such sensor records **up to one small row per poll**: at most 1,440 a day at the default 1-minute poll, about 175 a day measured on a typical entity. **Closed** frames (`yesterday`, `last_week`, `last_month`) are static and record only a handful of rows per day. The rows are tiny (the churny breakdown/percent/window attributes are unrecorded — only the state and a few static config attributes are stored). The recorder purges rows older than `purge_keep_days`, so this is a steady-state footprint, not yearly growth: about 250–400 KB per tracker at the default 10-day retention, scaling with `purge_keep_days`.

This is inseparable from the live card refresh: in Home Assistant a sensor's recorder row and its UI update are the same `state_changed` event, so a continuously-updating window sensor inherently writes per tick. The integration keeps its **own** daily-totals ledger as the real long-run history store — Home Assistant's recorder is not needed for the numbers to stay correct.

So if you don't need Home Assistant's **native** history graph / statistics for these sensors, you can exclude them from the recorder to drop that row cost entirely:

```yaml
# configuration.yaml
recorder:
  exclude:
    entity_globs:
      - sensor.entity_state_tracker_*
```

Notes:

- **Renamed entities:** the glob matches the **default** entity IDs. If you've renamed any of these sensors' `entity_id`, the glob won't catch them — adjust the pattern or list them explicitly, or they'll keep recording.
- **Compliance binary sensors** (`binary_sensor.entity_state_tracker_*`) are deliberately *not* in the glob: they only record on an actual state/threshold change (no per-tick window value), so they behave like closed frames — a few rows/day, not part of the per-tick cost. Add `binary_sensor.entity_state_tracker_*` too only if you also want zero HA history for them.
- **Trade-off:** excluding removes the HA history graph, logbook, and both short- and long-term statistics for the excluded sensors. The card and live-state templates keep working (they read the current state); only templates or dashboards that query these sensors' *recorded history or statistics* are affected. The ledger continues to back every frame, so your durations stay accurate. Opt in only if you're comfortable the ledger (not HA's recorder) is your history source for these entities.

---

## The Card

The integration ships a custom Lovelace card, auto-registered as a Lovelace resource when the integration loads. It offers three `chart:` view types:

- **Bars** (default) — a row per enabled frame: a bar split into one segment per state (all-states mode: every state; specific mode: each tracked state, then the rest as "other" and any gap as "No data"), with a `6.2 h · 26%` label. Hover or tap a segment for its time, share and visits. When a target is set, a compliance chip (`✓ Compliant · 82.0%` or `✗ Not compliant · 41.0%`) that opens the frame's Compliant sensor. A transition line under each bar: `on — 12 visits · avg 5 min per visit`.
- **Pie / donut** — one donut per selected frame. All-states mode: one slice per state. Specific mode: one slice per tracked state, plus "other" for the rest of the window and "No data" for any gap. With `compliance_pie` on (and a target set), a compliance gauge sits beside each pie, green when the target is met, red when not. Each state gets a deterministic colour (hashed from the state name), so slices keep their colour as new states appear.
- **Table** — a frame-total row per enabled frame (Frame · Duration · %, plus a Compliance column when a target is set). Turn on **Show per-state breakdown** to add a per-state table (ordered by share, biggest first) under each frame; states are capped at 5 per frame by default (the rest fold into a "… N more" row) — toggle that cap off to list every state.

**Group members (optional).** If the tracked entity is a *domain-group helper* (a switch/binary_sensor/… group that exposes an `entity_id` member list), the card can list the group's members with their current live state below the chart, under any chart type. Turn it on with the **Show group members** checkbox in the card editor — the checkbox only appears when the tracked entity is actually a group. It shows live states only (not tracked history), each member links to its more-info dialog, and member/tracked states are shown with Home Assistant's own device-class labels (a moisture sensor reads `Clear (off)`, not raw `off`).

<!-- TODO: capture card screenshots (multi-frame picker UI, post-#22)
![Card: bars](assets/08_card_bars.png)
![Card: pie / donut](assets/09_card_pie.png)
![Card: table](assets/10_card_table.png)
-->

Incomplete frames (where data is younger than the window) render hatched and labelled "since &lt;date&gt;".

**YAML-mode resources.** When Lovelace resources are managed in YAML they are read-only, so the integration can't register the card and only logs the URL. Add it yourself:

```yaml
# configuration.yaml
lovelace:
  resources:
    - url: /entity_state_tracker/entity-state-tracker-card.js
      type: module
```

Add the card from the dashboard's **visual editor** and pick your tracker from the **Tracker** dropdown — it lists every Entity State Tracker by name. The card then discovers all of that tracker's frames and metrics itself, by device, so **you can freely rename any of the tracker's sensor entity IDs without breaking the card**.

```yaml
type: custom:entity-state-tracker-card
tracker_id: 01JABCXYZ...        # the tracker's config-entry id (visual editor fills this in)
chart: bars                     # bars | pie | table
frames: [today, month]          # optional — any chart; which frames to show. Omit/empty = all frames
show_states: false              # table only — add a per-state table under each frame total
limit_states: true              # table only — cap per-state rows at 5 (only when show_states)
show_group_members: false       # group-tracked entities only — list the group's members + live state
compliance_pie: false           # pie only, needs a target — add a compliance gauge beside each pie
title: My tracker               # optional — header title (default: the tracker's device name)
```

The `tracker_id` is the tracker's config-entry id. You normally never type it by hand — the visual editor sets it for you. To find it manually, open the tracker under **Settings → Devices & Services → Entity State Tracker**; the id is the last path segment of the config-entry URL.

---

## Named automation triggers

> The named triggers use Home Assistant's class-based trigger platform. The integration's minimum, **Home Assistant 2026.8**, already includes it.

The integration ships **UI-discoverable automation triggers** — pick them in the
automation editor's trigger list (each with its own icon) instead of typing a
raw event string. All are scopeable to a single tracker, and the per-frame ones
to a single time frame; leave the scope blank to fire for any tracker/frame.

![Named triggers in the automation editor's Add trigger → By type dialog](assets/11_automation_triggers.png)

| Trigger | Fires when | Mode | Payload (trigger variables) |
|---|---|---|---|
| **New state seen** | an all-states tracker observes a never-before-seen state | all-states | `entry_id`, `entity_id`, `state` |
| **Dominant state changed** | a frame's most-held state flips (after the hysteresis margin) | all-states | `entry_id`, `entity_id`, `frame`, `dominant`, `previous_dominant`, `dominant_pct` |
| **Compliant turned on** | a frame's compliance rises to meet the threshold | specific + target | `entry_id`, `entity_id`, `frame`, `compliant`, `compliance_percent`, `threshold` |
| **Compliant turned off** | a frame's compliance falls below the threshold | specific + target | `entry_id`, `entity_id`, `frame`, `compliant`, `compliance_percent`, `threshold` |

The payload is exposed to the automation as `{{ trigger.<field> }}`. Ready-to-adapt
automations for all four triggers are at the top of **[AUTOMATION_EXAMPLES.md](AUTOMATION_EXAMPLES.md)**.
The `entity_state_tracker_new_state` bus event still fires as before — the **New
state seen** trigger is just a friendlier way to subscribe to it. Exactly when each
event fires, and when it is suppressed: [Behavior reference §2](BEHAVIOR_REFERENCE.md#2-the-four-events),
[§6](BEHAVIOR_REFERENCE.md#6-edge-emission--invariants-a-b-c-d) and
[§11](BEHAVIOR_REFERENCE.md#11-triggers-diagnostics-and-logbook).

---

## How it behaves

**[BEHAVIOR_REFERENCE.md](BEHAVIOR_REFERENCE.md)** is the single source of truth for runtime behavior. If the README and the reference disagree, the reference wins. Sections:

| Topic | Section |
|---|---|
| Modes, frames, custom frames | [§1 What a tracker does](BEHAVIOR_REFERENCE.md#1-what-a-tracker-does) |
| Events and their payloads | [§2 The four events](BEHAVIOR_REFERENCE.md#2-the-four-events) |
| Entities and attributes, recorded or not | [§3 The sensors and binary sensors](BEHAVIOR_REFERENCE.md#3-the-sensors-and-binary-sensors) |
| How the numbers are computed | [§4 How time-in-state is computed](BEHAVIOR_REFERENCE.md#4-how-time-in-state-is-computed) |
| Dominant state across a restart | [§5 Dominant hysteresis across a restart](BEHAVIOR_REFERENCE.md#5-dominant-hysteresis-across-a-restart) |
| When an event fires, and when it is suppressed | [§6 Edge emission](BEHAVIOR_REFERENCE.md#6-edge-emission--invariants-a-b-c-d) |
| Partial windows ("since <date>") | [§7 Coverage and fill-in](BEHAVIOR_REFERENCE.md#7-coverage-and-fill-in) |
| Storage, restart, disk writes | [§8 Persistence, restart, and write cadence](BEHAVIOR_REFERENCE.md#8-persistence-restart-and-write-cadence) |
| Failures | [§9 When something goes wrong](BEHAVIOR_REFERENCE.md#9-when-something-goes-wrong) |
| Repair issues | [§10 Repair issues](BEHAVIOR_REFERENCE.md#10-repair-issues) |
| Triggers, diagnostics, logbook | [§11 Triggers, diagnostics and logbook](BEHAVIOR_REFERENCE.md#11-triggers-diagnostics-and-logbook) |
| Languages | [§12 Localization](BEHAVIOR_REFERENCE.md#12-localization) |
| Entity names and ids | [§13 Entity naming and id stability](BEHAVIOR_REFERENCE.md#13-entity-naming-and-id-stability) |
| What each option change does | [§14 Configuration and options lifecycle](BEHAVIOR_REFERENCE.md#14-configuration-and-options-lifecycle) |

## Automation examples

See **[AUTOMATION_EXAMPLES.md](AUTOMATION_EXAMPLES.md)** for ready-to-adapt YAML covering every feature: the four **named automation triggers** (at the top), `numeric_state` triggers on the today percent / compliance `%` sensors, reacting to the `compliant` and `in_a_tracked_state` binary sensors, catching new states via the `entity_state_tracker_new_state` event, reading `breakdown_pct` / `counts` / `avg_duration_seconds` off a breakdown sensor, and guarding on `has_gap` / `window_coverage` — plus Telegram/TTS channels and cooldown patterns.

---

## FAQ

**Q: How is this different from the built-in `history_stats` sensor?**
A: `history_stats` gives you one window, one value type, per hand-written YAML sensor, and it silently goes incomplete once your window exceeds recorder retention. Entity State Tracker bundles many frames, duration + percent + compliance + transitions, from a single UI pick, and keeps a persisted ledger so long windows stay correct. See the [Why](#why-entity-state-tracker-vs-history_stats) table.

**Q: Does it need the Recorder?**
A: It uses the recorder to compute recent windows (within retention) and to backfill after a restart, so the recorder is expected. If the recorder is disabled, the integration falls back to live-only accumulation (no backfill), raises a Repair issue, and keeps working for the frames it can.

**Q: My `30d` / `month` / `year` sensor shows less than a full window. Why?**
A: Those frames start off, and when you enable one it only has data from that point forward (plus whatever the recorder still holds, up to ~10 days). The ledger fills the rest in over time. Until it does, the sensor reports a partial window and flags it via `data_start` / `has_gap` / a "since &lt;date&gt;" label — it is never silently wrong.

**Q: What happens to my numbers across a daylight-saving change?**
A: They stay correct. Every percentage divides by the real elapsed seconds of the window, not a fixed 86,400, so a 23-hour or 25-hour DST day still reads 100% for a continuously-in-state entity.

**Q: A new state appeared on my all-states tracker. Do I need to restart?**
A: No. A previously-unseen state just becomes a new key in the breakdown attributes, accumulating from the moment it was first seen. An `entity_state_tracker_new_state` event fires so you can react to it.

**Q: What happens after a Home Assistant restart?**
A: Closed days persist in `.storage` and survive the restart. The open window is recomputed fresh from the recorder, and days missed while HA was down are backfilled from recorder history where available.

**Q: Why doesn't editing a tracker let me switch its mode?**
A: Specific-states and all-states produce different sets of entities. Switching mode in place would change the output shape and break any card, automation, or dashboard consuming it. Create a new tracker instead — the ledger survives structurally.

**Q: I deleted a tracker — is its storage file also removed?**
A: Yes. When you delete a config entry via **Settings → Devices & Services**, `async_remove_entry` runs automatically and removes the corresponding `.storage/entity_state_tracker.<entry_id>` ledger file. Files orphaned by deletions on v0.1.6 or earlier are cleaned up automatically on the first HA start after upgrading to v0.1.7.

---

## Contributing

Contributions are welcome! Please:

1. Fork the repository.
2. Create a feature branch (`git checkout -b feature/my-feature`).
3. Commit your changes with clear commit messages.
4. Open a Pull Request against `main`.

**Behavior changes update [BEHAVIOR_REFERENCE.md](BEHAVIOR_REFERENCE.md) in the same PR.** A PR that changes anything a user can observe at runtime (an event or its payload, an entity, an attribute or whether it is recorded, a frame's numbers, a Repair issue, what an option does, entity naming, persistence) edits the matching section in the same PR. The reference describes current behavior only; history goes in `CHANGELOG.md`. `tests/test_docs_contract.py` checks the reference's tables and every documentation YAML example against the code, and must stay green.

### Running Tests

```bash
python -m pytest tests/ -v
```

The test suite enforces 100% line **and** branch coverage.

---

## Sibling Integrations

Other Home Assistant integrations by the same author:

| Integration | Description |
|-------------|-------------|
| [Entity Availability](https://github.com/italo-lombardi/Home-Assistant-EntityAvailability) | Monitor entity availability — offline detection, uptime %, MTBF/MTTR, battery and signal health, with a custom card |
| [Entity Guard](https://github.com/italo-lombardi/Home-Assistant-EntityGuard) | Enforces entity state via declarative rules — replaces hand-written auto-off, auto-lock, and kill-switch automations |
| [Entity Distance](https://github.com/italo-lombardi/Home-Assistant-EntityDistance) | Tracks distance between 2–5 HA entities (persons, devices, zones) — direction, speed, ETA, proximity, group sensors |
| [Fuel Compare](https://github.com/italo-lombardi/Home-Assistant-FuelCompare) | Tracks live fuel prices from 36 providers across 30 countries |
| [WashWise](https://github.com/italo-lombardi/Home-Assistant-WashWise) | Decide whether to wash your car, bike, or solar panels — or skip garden irrigation — based on the weather forecast |
| [DashSnap](https://github.com/italo-lombardi/DashSnap) | Record or screenshot any web page via headless Chromium — HA dashboards, Grafana, public pages |
| [DashSnap Integration](https://github.com/italo-lombardi/DashSnap-Integration) | Trigger DashSnap recordings and screenshots from HA automations and scripts — exposes `dashsnap.record_ha` and `dashsnap.record` services |

---

## Disclaimer

This is an unofficial integration and is not affiliated with, endorsed by, or supported by the Home Assistant project or the Open Home Foundation.

---

## License

This project is licensed under the GNU General Public License v3.0. See the [LICENSE](LICENSE) file for details.
