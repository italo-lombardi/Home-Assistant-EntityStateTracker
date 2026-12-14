# Entity State Tracker — Behavior Reference

How a tracker turns one entity's state history into time-in-state across its
time frames — and exactly when each of the four automation events fires, with
what payload. This is the runtime truth behind the events in the trigger picker
and the numbers shown on the card. For ready-made automations that consume these
events see [`AUTOMATION_EXAMPLES.md`](AUTOMATION_EXAMPLES.md).

This document is the single source of truth for runtime behavior. If the README
and this reference disagree, this reference wins and the README gets fixed. It
is version-free: it describes current behavior only (history lives in
`CHANGELOG.md`). `tests/test_docs_contract.py` checks its tables and every
documentation YAML example against the code.

Code that owns each part, all under `custom_components/entity_state_tracker/`:

| Module | Owns |
|---|---|
| `coordinator.py` | poll loop, edge emission, ledger folds, restart/backfill, frame-failure and recorder-off handling |
| `engine.py` | frame bounds, block accumulation, per-frame math, dominant/compliance/coverage, prune cutoff |
| `sensor.py`, `binary_sensor.py` | what each entity exposes, and which attributes are recorded |
| `trigger.py`, `triggers.yaml` | the named triggers and their scope fields |
| `__init__.py` | entry setup/unload/removal, reload on options change, orphan-entity disable, card install, orphan-storage purge |
| `config_flow.py` | the config and options flows |
| `helpers.py`, `frame_labels_i18n.py` | entity ids, unique ids, frame labels and their localization, state matching |
| `storage.py`, `models.py` | the persisted ledger |
| `diagnostics.py` | the diagnostics download |
| `const.py` | event names, frame set, thresholds (see the [Appendix](#appendix-constants)) |

---

## 1. What a tracker does

A tracker watches **one** entity and measures how its state is distributed over
time. Each tracker runs in one of two mutually exclusive **modes**, chosen when
the tracker is created and fixed thereafter:

- **Specific-states** (`specific_states`) — you name the states you care about.
  Per frame the tracker reports how long (and what share of the window) the
  entity spent in those states, and — if you also set a compliance target — how
  that share compares to a threshold. This is the "how long was the light on
  today" shape.
- **All-states** (`all_states`) — you name nothing. Per frame the tracker breaks
  the window down across **every** state the entity visited and reports the
  **dominant** state (the one with the most time). This is the "what was this
  room mostly used for" shape.

**Frames.** Every frame is one window of time, and both modes compute the same
metrics once per enabled frame. The eleven built-in frames split into two kinds
(their canonical order, which is also the display order, is the table below):

- **Calendar frames** snap to a **local** boundary — midnight, Monday, the 1st,
  Jan 1 — and **reset to a disjoint window** when that boundary passes.
  - **Open** (end at *now*): `today` (since local midnight), `week` (since local
    Monday 00:00 — week-**to-date**, not a rolling 7 days), `month` (since the
    1st), `year` (since Jan 1).
  - **Closed** (end at an earlier local midnight, not *now*): `yesterday`,
    `last_week` (the previous full Monday-anchored week), `last_month` (the
    previous full calendar month).
- **Rolling frames** are `now − delta → now` and slide their start a tick each
  poll; they never reset to a disjoint window and always include the current
  moment: `24h`, `7d`, `30d`, `365d`. (`365d` is the rolling sibling of the
  calendar `year`.)

Two pairs look alike but are not: `week` is week-**to-date** (Monday 00:00 →
now), distinct from the rolling `7d`; and calendar `year` (Jan 1 → now) is
distinct from rolling `365d`.

The built-in frames in canonical order. "Label" is the English label; it is
also the source of the frame token in default entity ids (§13). Other languages
are in §12.

| Frame | Kind | On by default | Label |
|---|---|---|---|
| `today` | calendar | yes | Today |
| `yesterday` | calendar | yes | Yesterday |
| `24h` | rolling | yes | Last 24 hours |
| `week` | calendar | no | This week |
| `last_week` | calendar | no | Last week |
| `7d` | rolling | yes | Last 7 days |
| `30d` | rolling | no | Last 30 days |
| `month` | calendar | no | This month |
| `last_month` | calendar | no | Last month |
| `year` | calendar | no | This year |
| `365d` | rolling | no | Last 365 days |

**Custom rolling frames.** Beyond the eleven built-ins you can define your own
rolling frames of any length. Each is keyed `<N><unit>` (`12h`, `3d`, `90m`,
`2w`) — an integer amount and a unit of minutes/hours/days/weeks — and behaves
exactly like a built-in rolling frame: `now − delta → now`, absolute-time (so
DST-free), sharing the recorder-seam and ledger machinery. The amount is floored
at 1 minute (one poll interval, so no sub-poll window) and capped at 365 days
(the deepest built-in; it stays under the ledger prune ceiling, so a custom
window's start never lands at the prune floor). A custom frame's key IS its
identity — the key drives its `unique_id` and default `entity_id` — and it is
never rewritten after entry. Enabled custom frames sort **after** all built-ins,
by duration. The generated English label (`Last 12 hours`, `Last 1 hour`)
follows the built-in rolling-frame style. Config screens, the card and the
`frame_label` attribute show it in the server language; entity names and ids
keep the English form (§12).

**Fold rule (how a custom relates to a built-in).** A custom entry folds into a
built-in frame **only when its key string exactly matches a built-in key** —
typing `24h` enables the built-in `24h` frame rather than creating a duplicate
sensor for a window the built-in already owns. Folding is **by key, not by
seconds**: `1440m` and `168h` resolve to the same durations as `24h` and `7d`
but are kept as their own custom frames, because choosing minutes (or hours) is
a deliberate preference the tracker honors and preserves in the label and
entity_id. For the same reason, two custom frames of equal duration in different
units (`60m` and `1h`) are kept **distinct** — the tracker never collapses
equal-duration customs. Only the literal built-in key strings fold.

**Which frames are on.** Enabled frames are built in canonical order — the
built-in frames whose flag is set (so built-in display order is always the order
above), followed by any enabled custom frames sorted by duration. The default
selection is `today`, `yesterday`, `24h`, `7d`; no custom frames exist until you
add them. The remaining built-ins (`week`, `last_week`, `30d`, `month`,
`last_month`, `year`, `365d`) are off by default because they reach past the HA
recorder's retention and **fill in over time** from the ledger's whole-day
buckets (`365d` is the deepest; a long custom frame fills in the same way).
Turning one on does not retroactively invent history it never recorded; it
begins accumulating whole days from that point and surfaces a coverage gap until
the
window is filled (see §7).

Every event says which tracker it came from, in an `entry_id` field — a unique
ID Home Assistant gives each config entry that never changes, even if the
tracker is renamed. The per-frame events additionally carry a `frame` field. An
automation can match on either to react to just one tracker or one window. In
the editor, the named trigger's dropdowns fill them in for you. Exception: the
frame dropdown lists only the eleven built-in frames, so a custom frame is
scoped by typing its key (e.g. `12h`) into that field, or in YAML (§11).

**One poll can fire more than one event.** Each enabled frame is evaluated
independently every tick, so a single poll can fire a `dominant_changed` on
`today` and another on `7d`, plus a compliance edge, all at once.

---

## 2. The four events

The integration fires four bus events, each surfaced as a UI-pickable named
automation trigger. A trigger is a thin relay: it subscribes to its one bus
event, filters by the optional scope you set, and forwards the payload
**verbatim** to the automation. So every payload field below appears at the
trigger's top level.

| Event type | Trigger | Trigger name | Fires when | Payload fields |
|---|---|---|---|---|
| `entity_state_tracker_new_state` | `entity_state_tracker.new_state` | New state seen | An all-states tracker sees a state name it has not seen this session. | `entry_id`, `entity_id`, `state` |
| `entity_state_tracker_dominant_changed` | `entity_state_tracker.dominant_changed` | Dominant state changed | A frame's dominant state flips from one real state to another (all-states mode). | `entry_id`, `entity_id`, `frame`, `dominant`, `previous_dominant`, `dominant_pct` |
| `entity_state_tracker_compliant_on` | `entity_state_tracker.compliant_on` | Compliant turned on | A frame's compliance verdict crosses from not-compliant to compliant. | `entry_id`, `entity_id`, `frame`, `compliant`, `compliance_percent`, `threshold` |
| `entity_state_tracker_compliant_off` | `entity_state_tracker.compliant_off` | Compliant turned off | A frame's compliance verdict crosses from compliant to not-compliant. | `entry_id`, `entity_id`, `frame`, `compliant`, `compliance_percent`, `threshold` |

`compliant` is `true` on `compliant_on` and `false` on `compliant_off`.
`dominant_pct` is the dominant state's share of the window, taken from the
frame's `breakdown_pct`. `new_state` carries no `frame` — it is entity-level, not
per-frame — so its trigger exposes only the tracker scope, not a frame scope.

> **The three per-frame edges fire only for OPEN and ROLLING frames.** Closed
> calendar frames (`yesterday`, `last_week`, `last_month`) never emit
> `dominant_changed`/`compliant_on`/`compliant_off` (see §6 — their verdict is a
> fixed historical fact, so the roll is not a real change). Scoping a per-frame
> trigger to one of them produces an automation that **never fires**, and — unlike
> an invalid tracker scope — the `frame` value is not validated, so you get no
> error, just silence. The editor's frame dropdown still offers these three.

**Scoping.** Every trigger accepts an optional `config_entry_id` to limit it to
one tracker; the three per-frame triggers additionally accept a `frame` to limit
them to one window. Both blank means fire for **any** entry and **any** frame —
so a blank-scope consumer fans out across every tracker and every enabled frame:
the events it receives per poll scale as *(number of trackers × enabled frames
per tracker)*. (A real deployment does exactly this — one catch-all automation
relaying all events; keep that in mind before attaching heavy actions.) The
`config_entry_id` scope option is the same identifier the payload reports as
`entry_id` — two names for one ID. A `config_entry_id` that does not resolve to
one of this integration's entries is **rejected at validation time** (a hard
error), not silently dead; the `frame` scope, by contrast, is an unvalidated
free string (hence the closed-frame trap above).

> **Named triggers expose the payload at the top level.** Consumed as a named
> trigger, the fields are `trigger.dominant`, `trigger.frame`, `trigger.state`,
> etc. — not `trigger.event.data.*`. Same data, flatter path.

The exact conditions behind `dominant_changed` and the compliance edges — and
the guard that suppresses phantom calendar-frame edges — are §6.

---

## 3. The sensors and binary sensors

All entities for one tracker live under **one** service device (HA device
registry, manufacturer "Entity State Tracker", an entry-type SERVICE device
named after the tracker). Every entity gates its **availability** on the
coordinator's last update succeeding. Before the coordinator's first data
arrives the sensors return `None` for their state and attributes; the
Currently-in-state binary sensor already reads the source's live state, and
Compliant is `None` with its per-frame data attributes `None`. The card discovers
entities by device and translation key, not by entity-id string, so you may
rename them freely — history survives via the registry. Default names and
entity ids are in §13.

**Which entities exist depends on the mode and which options are set.**

| Entity | Translation key | Platform | Mode | Created | One per |
|---|---|---|---|---|---|
| Duration | `duration` | sensor | specific | always | enabled frame |
| Percent | `percent` | sensor | specific | always | enabled frame |
| Compliance | `compliance` | sensor | specific | target states set | enabled frame |
| Breakdown | `breakdown` | sensor | all | always | enabled frame |
| Currently-in-state | `currently_in_state` | binary_sensor | specific | tracked set configured | tracker |
| Compliant | `compliant` | binary_sensor | specific | compliance threshold set | enabled frame |

### Specific-states mode — per enabled frame

- **Duration sensor** (always). State = seconds spent in the tracked states,
  as a `duration` device class (native unit seconds, displayed in hours to two
  decimals, which matches a plain `history_stats` sensor). When no explicit
  tracked set is configured it sums every state; otherwise each configured state
  is resolved to the one real recorded state name it denotes and summed once
  (so a config value and a recorded value that differ only in case or separators
  are counted once, never doubled). Rounded to millisecond precision to tame the
  float-sum tail.
- **Percent sensor** (always). State = the tracked-state share of the window,
  0–100, one decimal, unit `%`, marked a diagnostic entity.
- **Compliance sensor** (only when a compliance target is configured). State =
  the target-set share of the window, 0–100, one decimal, same `%`/diagnostic
  shape. Percent and compliance are promoted to their own entities (rather than
  living as attributes of the duration sensor) so numeric-state triggers,
  history graphs, and long-term Statistics — none of which can bind to an
  attribute — can target them. They are marked diagnostic rather than
  disabled-by-default so they accrue Statistics without the user enabling them
  by hand.

### All-states mode — per enabled frame

- **Breakdown sensor**. State = the frame's **dominant** state (the
  max-duration state, with hysteresis applied — see §4 (R10); persisted across
  restart in §5). Never `None` once data
  exists, and never the synthetic value `"unaccounted"`. There is no single
  percent, compliance, or duration sensor in all-states mode.

### Binary sensors

- **Currently-in-state** (specific mode, only when a tracked set is configured;
  one per tracker, frame-agnostic). `is_on` reads the **source entity's live
  state** straight from Home Assistant — not the ledger's last recorded state,
  which can lag on boot — and matches it to the tracked set exactly as the
  frame sensors do (state-name matching, §4), so a live `City Centre` matches a
  configured `city_centre`.
  It subscribes to the source's state changes and repaints on every edge, and
  publishes once at add time, so it is correct the instant the tracker loads
  (even across a restart with no transition) without waiting for the next
  one-minute tick. `False` when the live state is missing. Note that its
  **availability** still follows the coordinator (like every entity), but its
  **on/off value** is read live from the source entity and repainted on each
  source edge and once at add time — the value does not wait on the coordinator
  tick.

- **Compliant** (only when a compliance threshold is set; **one per enabled
  frame**). `is_on` is a **bare threshold compare** of the frame's compliance
  percent against the threshold — `None` (unknown) when the threshold is
  cleared, there is no data, the frame is absent, or the compliance percent is
  `None`. It has **no hysteresis** by design, so it can flap tick-to-tick if the
  percentage oscillates around the bar. That is intentional: the binary sensor
  and the `compliant_on`/`compliant_off` triggers read the **same** verdict
  function, so the sensor's on/off value and the trigger's compliant/
  not-compliant verdict are always computed identically for a given window. (The
  trigger additionally applies the edge guards of §6, so it may legitimately not
  *fire* on a verdict flip the sensor *shows* — that is edge suppression, not a
  verdict disagreement.)

Both binary sensors ride the coordinator: a recompute that yields a
byte-identical state writes no recorder row (HA reports it without recording),
and a changed value writes one.

### Attributes

One row per attribute. **Recorded** says whether HA's recorder stores it in
history (`no` = listed in the entity's `_unrecorded_attributes`). Every
attribute is live either way, so templates can read it. The Percent and
Compliance `%` sensors carry no attributes.

| Entity | Attribute | Recorded | Notes |
|---|---|---|---|
| `duration` | `source_entity` | yes | the tracked entity |
| `duration` | `frame` | yes | frame key |
| `duration` | `frame_label` | no | frame label in the server language (§12) |
| `duration` | `percent` | no | tracked-state share of the window, 0–100 |
| `duration` | `duration_seconds` | no | the raw seconds behind the hours-unit state |
| `duration` | `duration_text` | no | `duration_seconds` humanized (below), so the two can never diverge |
| `duration` | `tracked_states` | yes | configured tracked set |
| `duration` | `target_states` | yes | configured target set |
| `duration` | `window_start` | no | local ISO start of the window |
| `duration` | `data_start` | no | oldest data in the window, when it has a gap (§7) |
| `duration` | `window_coverage` | no | covered fraction, 0–1 (§7) |
| `duration` | `has_gap` | no | window reaches past the data held (§7) |
| `duration` | `window_seconds` | no | real length of the window |
| `duration` | `unaccounted_seconds` | no | window time attributed to no state (§4) |
| `duration` | `breakdown_seconds` | no | only with a tracked set: sliced to the tracked states, keyed by the configured state, valued from the real recorded key |
| `duration` | `breakdown_pct` | no | same keys as `breakdown_seconds` |
| `duration` | `breakdown_text` | no | same keys, humanized |
| `duration` | `breakdown_labels` | no | only when a tracked key names a live zone and the source is a `person` or `device_tracker`: key → zone's current friendly name, resolved on every read |
| `duration` | `compliance_percent` | no | only with target states: target-set share, 0–100 |
| `duration` | `target_threshold` | yes | only with target states |
| `duration` | `counts` | no | entries per state in the window |
| `duration` | `avg_duration_seconds` | no | average visit per state |
| `duration` | `previous_state` | no | state before the current one |
| `duration` | `last_entered` | no | `{state: iso}`, tracker-global (identical on every frame) |
| `duration` | `last_exited` | no | `{state: iso}`, tracker-global |
| `breakdown` | `source_entity` | yes | the tracked entity |
| `breakdown` | `frame` | yes | frame key |
| `breakdown` | `frame_label` | no | frame label in the server language (§12) |
| `breakdown` | `breakdown_seconds` | no | every real recorded state (identity, never folded, because the fold is many-to-one), sorted by seconds descending |
| `breakdown` | `breakdown_pct` | no | same keys plus an appended `"unaccounted"` key so the values sum to exactly 100.00 (§4) |
| `breakdown` | `breakdown_text` | no | same keys as `breakdown_seconds`, humanized |
| `breakdown` | `breakdown_labels` | no | live-zone friendly names, as on `duration` |
| `breakdown` | `counts` | no | entries per state |
| `breakdown` | `avg_duration_seconds` | no | average visit per state |
| `breakdown` | `previous_state` | no | state before the current one |
| `breakdown` | `last_entered` | no | `{state: iso}`, tracker-global |
| `breakdown` | `last_exited` | no | `{state: iso}`, tracker-global |
| `breakdown` | `window_seconds` | no | real length of the window |
| `breakdown` | `data_start` | no | §7 |
| `breakdown` | `window_coverage` | no | §7 |
| `breakdown` | `has_gap` | no | §7 |
| `breakdown` | `unaccounted_seconds` | no | §4 |
| `currently_in_state` | `source_entity` | yes | the tracked entity |
| `currently_in_state` | `tracked_states` | yes | configured tracked set |
| `currently_in_state` | `current_state` | no | the source entity's live state |
| `compliant` | `source_entity` | yes | the tracked entity |
| `compliant` | `compliance_percent` | no | this frame's target-set share |
| `compliant` | `tracked_states` | yes | configured tracked set |
| `compliant` | `target_states` | yes | configured target set |
| `compliant` | `target_threshold` | yes | the pass bar |
| `compliant` | `frame` | yes | frame key |
| `compliant` | `frame_label` | no | frame label in the server language (§12) |
| `compliant` | `data_start` | no | §7 |
| `compliant` | `window_coverage` | no | §7 |
| `compliant` | `has_gap` | no | §7 |

Templating off a compliant sensor therefore reads e.g.
`state_attr('binary_sensor.entity_state_tracker_<tracker>_compliant_today', 'compliance_percent')`
live, even though that value is not recorded for history.

**Why most attributes are not recorded.** They change nearly every tick, and
the ledger, not HA long-term statistics, is this integration's history store;
recording them would defeat recorder deduplication and write hundreds of
thousands of attribute rows per entity per year. `percent` and
`compliance_percent` stay live-queryable (as attributes and in templates), just
not recorded — which is why they are also promoted to their own recordable
sensors. Config-stable attributes stay recorded. `frame_label` is constant
within a language, so it is stripped too.

**`duration_text` and the humanized form.** The sensor *state* is a raw number,
so a template reading it gets hours after unit conversion, never a human string.
`duration_text` exposes the human form server-side as a fixed dict ordered
finest to coarsest — e.g. `{"s": "66816s", "ms": "1113m 36s", "hm": "18h 33m",
"dh": "0d 18h", "wd": "0w 0d"}`. Every value **truncates** (never rounds up), so
the text never overstates elapsed time; negative input is clamped to zero.

---

## 4. How time-in-state is computed

A frame's numbers are rebuilt from scratch every tick. Nothing about the
computed output is persisted — only the ledger of whole-day buckets (§8) is.

**One boundary source.** Every window — for the sensors, for the ledger fold,
for the prune cutoff — becomes a `(start_utc, end_utc)` pair through the single
helper that resolves a frame key to its bounds. `now` is normalized into the
configured timezone first, so every calendar boundary lands on a real **local**
midnight / 1st / Jan 1 regardless of `now`'s own zone, and the result is
converted to UTC. This single source closes the UTC-vs-local seam that would
otherwise let the fold and the read disagree on where a day begins. An unknown
frame key raises an error rather than silently yielding a zero window.

**Timezone changes.** The zone is read live from Home Assistant's configuration
on every use, so changing it in Settings takes effect without a reload: day
boundaries move to the new zone from that moment on. Whole days already in the
ledger keep the local-day keys they were recorded under and are not re-bucketed,
so a change applies to new days only; a window that spans the change can show a
day boundary shifted by the offset difference until those days age out.

**Real seconds, always — DST-safe.** Every duration is a wall-clock delta
between two instants, never a hard-coded 86400 or a count of days. The percent
denominator is the real `(end − start)` seconds of the window. So a 23-hour
spring-forward `today` has a window of 82800 seconds and a 25-hour fall-back
`today` has 90000 — and a state held continuously still reads ~100% across
either. When a calendar frame rewinds to a prior local midnight it subtracts the
days from a local midnight and then re-snaps to local midnight, so the start
always lands on the first instant of its local day even across a transition. In
the few zones whose clocks skip 00:00 itself (for example `Atlantic/Azores` and
`America/Santiago`) that first instant reads 01:00 on the transition day; it is
still a whole day, and only frame kind — never the start's wall-clock time —
decides whether a frame's start day is a partial one. A visit that straddles a
DST change is split at local midnights and attributes the real elapsed seconds to
each day — 23 hours for the short day, not 24.

**The ledger seam — no double-count.** A frame's window is assembled from two
non-overlapping sources: the **ledger** owns closed **whole local days**, and the
**recorder** owns the recent/open portion. The seam is the local day the ledger
fills up to. For open calendar frames the window ends at *now*, so the seam is
today: the ledger owns every closed day and the recorder recomputes the open
day. `yesterday` also closes at today's local midnight (its end is today 00:00),
so its seam is today too. Only `last_week` and `last_month` close on an
**earlier** local midnight — so for those the ledger owns only days below that
earlier midnight and never days after the window closed. That earlier-midnight
seam is what eliminated the historical `last_week` over-100% over-count. (The
rolling frames, including `30d`, are a separate case with their own seam — see
the next paragraph.)

**Rolling frames start mid-day — the far-edge guard.** A rolling frame (`24h`,
`7d`, `30d`, `365d`, or any custom frame) runs `now − delta → now`, so its
window ends at *now* and its **oldest day is partial** (its start is some
time-of-day, not the day's first instant). The recorder is anchored at the later of the window
start and the recorder's own retention start — and, when retention is what limits
it, that start is **snapped up to the next local midnight** so the recorder owns
whole local days only. The ledger is told to fill only whole days strictly
**below** that floor's local day, which therefore includes the day retention
started in. In the common case (the recorder keeps more
than the window spans) the recorder covers the whole rolling window at real
seconds, partial oldest day included, and the ledger adds nothing — so the seam
is simply the recorder floor's local day, with the single partial oldest day
owned by the recorder. When the window is longer than the recorder keeps (always
for `365d`; for `30d` only if retention is shorter than 30 days), the purged head
falls to the ledger as whole days (the retention-start day among them, so no
stretch of the window is left owned by neither source), and the window's own
single partial oldest day is **dropped** from the ledger rather than summed as a
whole 86400 bucket — a one-directional guard that can only under-count the far
edge, never over-count it (the mirror of the `last_week` seam fix). Snapping
means a window longer than retention (`30d`, `365d`, a long custom frame) reads
up to about one day higher than before: that day was previously missing. If the
recorder is present but exposes no retention setting (`keep_days`), it is treated
as holding nothing: rolling frames read from the ledger's whole days only, and
today's head (local midnight to now) is not covered until the recorder reports a
retention.

**Block accumulation and the glitch filter (R6).** The recorder result is
queried so its first row is the state in force at the window start, and
consecutive same-state rows merge into one contiguous block. If a minimum
state-duration is configured (**default 0, which disables the filter**), any
block shorter than it is treated as a **glitch**: a glitch with a predecessor
has its seconds merged into the **preceding** surviving block and is dropped from
both the seconds and the entry count; a leading glitch with no predecessor is
dropped outright as unattributable; and if the block after an absorbed glitch
shares the predecessor's state, it coalesces into one visit rather than two. The
leading block at the window start is a *continuation* of a visit that began
earlier (see below) and is **never** a glitch — its in-window slice is clamped to
the window, so its length says nothing about the visit; only blocks that begin
inside the window are judged. With the default of 0, nothing is a glitch and
every block survives.

**Counting a straddling visit once.** The entry **count** for each state is the
number of qualifying entries into it within the window — **except** the block
in force at the window start, whichever row of the recorder list it is (one
shared recorder query feeds several sub-windows — the today slice and each
rolling frame — so for a later-starting window it is not the first row). A row
that began **before** the window start is that block; so is the recorder's
include-start-time row (the state in force when the queried window opens), which
is stamped with the window start itself, so "at" matters for it — while a real
transition stamped exactly at a later sub-window's start is a genuine entry. That
in-force block is a continuation of a visit that began earlier; it contributes
seconds but a count of zero, so a visit held across several windows (a backfilled
day, the today slice,
a rolling window start) is counted once — on the window it began in — and not
again at the seam. A visit that began before the tracker had any history (fresh
install, state already held) is a continuation in every window and is never
counted; counts heal forward only.

**An HA-down gap (R4).** While HA is down the recorder holds no new rows, so the
last recorded state runs on across the gap (matching `history_stats`). When HA
wrote an `unavailable` row on a clean shutdown, that row is the last recorded
state, so the gap reads `unavailable` — whether the row is still the last one
the recorder returns or the entity has since reported again. Every path (the
live value, the ledger, backfilled days) books it the same way, so a value never
over-credits the old state and then dips once the entity is back. With no
shutdown row (a crash), the state before the gap carries across it.

**The open-visit midnight carry.** An entity held in one state across local
midnight has recorded no transition yet, so the just-closed day's tail sits in
neither the recorder slice (which starts at today's midnight) nor the ledger (the
fold only writes on the *next* transition). Without correction a cumulative
frame would briefly dip at midnight. At **read time only**, the open visit's real
per-day seconds are attributed to each spanned closed day inside the window and
below the seam — unless that day is already **owned** by the ledger, which
requires **both** that the ledger's watermark covers the day **and** that the
day's bucket is non-empty. Both conditions are needed: the watermark alone can
advance over a day the recorder returned nothing for (HA down all day), and a
non-empty check alone can be fooled by an earlier closed visit of the same state.
This carry is never written to the ledger and is idempotent per tick, so the
eventual real fold cannot double-count it.

**Unaccounted time.** `unaccounted_seconds` is the window time attributed to no
state — a pre-data gap and/or the lag of a just-discovered open state. It is kept
**out** of the per-state breakdown, counts, and averages, so per-state numbers
stay pure and the dominant can never be `"unaccounted"`. In all-states mode
`breakdown_pct` carries the extra `"unaccounted"` key and is balanced to sum to
**exactly 100.00**: a genuine gap takes `100 − Σreals`; when the window is
fully covered — or the gap is so small that the real slices' independent rounds
already overshoot 100 (a 1–5 s commit lag can sum to 100.01) — the tiny rounding
drift is folded into the largest real slice instead. A genuine **over-count**
(the real slices exceed the window by more than 1 s — a seam bug) is *not*
balanced: the slices keep their own rounds and may sum above 100, so the overflow
stays visible next to the coordinator's warning instead of being folded away. A
state that holds real time but rounds to 0.0% is floored to a 0.01% sentinel so a
tiny-but-present state never renders as exactly zero.

**Coverage (R7).** When a window reaches further back than the oldest data held,
the frame reports a `data_start` (so the card can say "since &lt;date&gt;"), a
`window_coverage` fraction below 1.0, and `has_gap` true. A fully covered window
reports no `data_start`, coverage 1.0, and no gap. With an **empty ledger** (a
brand-new entity, or one whose ledger was just cleared) the data held is only what
the recorder slice supplies, so the oldest data is taken to start at the ledger
seam: a `week` frame reports a gap with coverage below 1.0 instead of claiming
a full window, and `today` (which the recorder covers entirely) stays fully
covered. A rolling frame reports a gap only when its window reaches past the
recorder's retention: with retention at least as long as the window (e.g. `7d`
under the default `keep_days` of 10) the recorder covers it all.

**Dominant and its hysteresis (R10).** The dominant is the max-seconds state,
but it only flips **away** from the previous dominant when the new leader beats
it by more than **1.0% of the window**. Near-ties therefore keep the incumbent
and don't flap tick to tick. The 1.0% gate applies only while the previous
dominant is still present in the window; if it has aged out entirely (zero
seconds this window), the new leader takes over immediately with no gate. The
dominant is picked only from real states (never
the unaccounted remainder). An open frame seeds the live state at 0 s so it
renders at once, so on a brand-new or just-reset open window that seeded state
can be the dominant while holding 0 s; only a window with no state at all, or a
closed frame with no data, reports `None`. This hysteresis lives in the frame math, so by the
time an edge reaches the trigger emitter it is already debounced — no second
debounce is applied there.

**State-name matching.** A configured state resolves to the one real state it
denotes: its exact (case-insensitive) recorded name first; else the single known
state that folds to the same name (`_` versus space and case, so a configured
`city_centre` finds the recorded `city centre`); else, when two or more do,
nothing. It resolves against **every state the tracker knows** (the durable
seen-set plus every stored day), not just the states present in one frame's
window, so every frame, the duration, breakdown and count attributes, and the
in-a-tracked-state binary sensor all read the same real state. The setup heal
that rewrites a drifted config onto its recorded spelling skips a target another
configured state already names, and never rewrites `home`/`not_home` on a person
or device tracker (states it can report before it ever has).

**Compliance.** The tracked-state share and the target-set share each resolve
every configured state to the one real recorded key it denotes (state-name
matching above), sum exactly on those keys, round, and clamp to 0–100. The 100 cap guards against sub-second
seam/rounding noise rendering as a nonsensical "137% compliance"; it is not a
substitute for the overflow diagnostic, which still surfaces a real over-count
via `unaccounted_seconds` and a coordinator warning.

**Prune cutoff (R9).** The ledger keeps buckets back to the earliest enabled
frame's start (resolved through the same single boundary helper) minus a 2-day
margin; that is what keeps an always-on `year` frame's Jan 1 bucket. The cutoff
is also never older than **400 days** back. That is a ceiling on retention, not
a floor, and it never binds today: the deepest frame (`365d`, `year` on Dec 31,
or a 365-day custom frame) plus the margin reaches about 367 days back. Days
older than the cutoff are dropped.

---

## 5. Dominant hysteresis across a restart

The dominant's hysteresis incumbent is persisted per frame so it survives a
restart. On the first tick after a restart there is no in-memory prior, so the
incumbent is re-seeded from the ledger. Without that re-seed the first tick would
pick the raw max-seconds leader, silently flipping a near-tie that hysteresis had
pinned — and because there is no prior, that flip would fire **no edge** (see
Invariant A below), so it would be an invisible, permanent flip.

For a **calendar** frame the incumbent only carries *within the same window*.
When `yesterday` (or a new day/week/month) rolls to a disjoint period, the
previous period's dominant is not an incumbent to defend — carrying it made a
near-tie report the old period's loser as the new period's dominant, and made the
result depend on whether the instance had been reloaded. The new window starts
without an incumbent and takes its true leader. The window an incumbent belongs
to is persisted with it, so a restart across a roll re-seeds nothing stale; a
stored calendar dominant with no recorded window (a store written before this
was tracked) is treated as stale once. Rolling frames slide continuously and
always carry their incumbent.

After each
successful frame compute the reported dominant is written back; a `None` dominant
(a window with no data) deletes any stale stored value so a later boot cannot
resurrect it, and a stored dominant for a frame that is no longer enabled is
dropped.

---

## 6. Edge emission — Invariants A, B, C, D

Once per enabled frame per tick, after that frame is computed, the coordinator
decides whether to fire `dominant_changed` and/or a compliance edge. The edges
are only *collected* while the frames compute; they are fired together once the
whole tick has computed and pruned. That is independent of the disk write (a
failing flush does not silence an automation) and never happens for a tick that
fails midway — otherwise a persistently failing later frame would re-fire an
earlier frame's edge on every retry. The coordinator compares this tick's result
against the previous tick's result for the same frame, and runs four guards — labelled A/B/C/D below for reference, but executed in the
order A, D, B, C (the A and D gates run first and can short-circuit before B/C).

**Invariant A — no prior, no edge.** If there is no previous result for the
frame, return without firing. The previous result is absent on the very first
refresh after the entry loads. Every options save reloads the entry (§14), so
after a save **every** frame starts with no prior, not just a newly enabled one.
This prevents a spurious startup edge and an edge the moment a new frame comes
online. The cost: a genuine flip that lands on the first tick after a load or an
options save fires nothing. (This is the guard
that, together with the restart re-seed in §5, makes a cross-restart near-tie
flip not happen at all rather than fire.)

**Invariant D — the calendar-frame guard.** For a **calendar**
frame only, suppress the edge when **either**:

- **(a) the window has not yet aged past the settle period** (`window_settled`
  is false), **or**
- **(b) the previous and current results describe different windows** (the
  frame's `window_start` moved).

The settle period is **60 seconds** — equal to the one-minute poll interval — and
`window_settled` is computed per frame as "(now − this frame's start) ≥ 60s",
from aware-UTC bounds, so it is relative to each frame's own reset and holds even
where local midnight is not 00:00 UTC. Rolling frames **never enter this guard** —
their start slides every tick but never resets to a disjoint window, so their
dominant is continuous and real flips always fire.

**The baseline is the last *settled* result.** Edges compare against the last
result computed after the settle period, not simply the previous tick's. A result
from inside the settle period is a first sample, so it is never kept as the
baseline — otherwise the next (settled) tick would compare against it and fire
exactly the phantom (a) exists to prevent: the reset tick captures a transient
loser, and a later tick in the *same* window overtakes it. The baseline is
in-memory only (lost on restart, like any prior — Invariant A).

The two conditions cover two distinct phantom modes, and neither subsumes the
other:

- **(a) Fresh-window noise** on open calendar frames (`today`, `week`, `month`,
  `year`). When a frame rolls its lower bound at a local boundary, the first
  poll or two see a window only seconds wide, so whatever state the entity
  happens to sit in at the boundary trivially "dominates" a near-empty window.
  That is the first sample, not a real dominant — hysteresis can't damp it (its
  margin is a percent of a tiny window), and which state leads is decided by
  sub-second refresh-vs-transition timing. If the reset tick captures a transient
  loser and the true leader overtakes a *later* tick in the **same** window,
  condition (b) alone would miss it (same `window_start`), so the settle age is
  needed to blanket the whole fresh period.
- **(b) Disjoint-window roll** on closed calendar frames (`yesterday`,
  `last_week`, `last_month`) and the reset tick of open frames. A freshly-rolled
  closed window is a complete, old period (old enough to pass condition (a)), but
  the previous result describes the *previous* period and the current result the
  *new* one — two unrelated windows. Comparing their dominants — e.g. `yesterday`
  rolling from a day whose dominant was `off` to one whose dominant was `on` —
  would fire a phantom for an entity that never changed state. The moved
  `window_start` catches this at every calendar roll.

**Consequence:** closed calendar frames (`yesterday`, `last_week`, `last_month`)
**never** emit `dominant_changed` or compliance edges. Their dominant and
compliance are fixed historical facts; the daily/weekly/monthly roll is not a
real state change. **Tradeoff** (mode (a) only): a genuine flip within the first
couple of minutes of a fresh open-frame window is delayed — the first settled tick
only establishes the baseline, so the flip fires from the next tick on if it still
holds, or
is dropped if it was a startup transient. This is the correct bias: a window's
dominant is not meaningful seconds after it opens.

**Invariant B — dominant real → real (all-states only).** `dominant_changed`
fires only when all hold: the tracker is in all-states mode; both the previous
and current dominant are real states (not `None`, which means the window holds
no state at all);
and they differ. Firing into or out of `None` is not a meaningful flip. It is
gated to all-states mode because the dominant is only surfaced as an entity (the
breakdown sensor) in that mode; in specific mode the user has no dominant entity.
No extra hysteresis is applied — it already lives upstream in the frame math.

**Invariant C — compliance known → known.** A compliance edge fires only when the
previous and current verdicts are both known (not `None`) and differ; it then
fires `compliant_on` if now compliant, else `compliant_off`. An "unknown" verdict
is deliberately not an edge. The verdict comes from the same single function the
compliant binary sensor uses — the shared function guarantees the same verdict
**value**; the trigger additionally applies the A/C/D edge guards, so it may
legitimately *not* fire on a verdict flip the sensor shows (a fresh or closed
calendar window), which is edge suppression, not a verdict disagreement. Because
that function is a bare threshold compare with no hysteresis, compliance edges
can flap tick to tick if the percentage oscillates around the bar. That flap is
accepted on purpose, to keep the trigger's and the sensor's verdict identical.

Because B and C both run after the A/D guards, one tick on one frame can fire
both a `dominant_changed` and a `compliant_on`/`compliant_off`.

**`new_state`** is separate from the per-frame emitter. It fires from the live
transition path, only in all-states mode, and only the first time a state name is
seen this session. The "seen" set is seeded from the ledger at startup so an
already-recorded state never re-announces, but it is **per-session, not
persisted** — so a restart may re-announce a long-dormant state. A notification
automation built off `new_state` will therefore re-fire for a state it already
announced before the restart; dedupe in the automation if that is unwanted. The set is
capped at 10,000 distinct states; past the cap, new-state tracking and
announcing stop and a single warning is logged. A state first seen while
Home Assistant was down is announced during startup, possibly before your
automations are listening, so that one event can be missed. The event fires the bus event
only — it deliberately raises no persistent notification; build one in an
automation off the event if you want it.

---

## 7. Coverage and fill-in

A frame that reaches past the data the tracker holds reports a partial window:
`has_gap` true, a `window_coverage` fraction below 1.0, and a `data_start`
marking the oldest data. This is normal and expected for a newly enabled long
frame (`30d`, `month`, `year`, `365d`) — it has no history before you turned it
on and fills in as whole days accrue. The coverage fields let the card render
"since &lt;date&gt;" rather than pretend to a full window.

---

## 8. Persistence, restart, and write cadence

Source of truth: `storage.py` (the ledger document and its mutators) and the
load/fold/flush wiring in `coordinator.py`.

**What is persisted.** One JSON document per config entry, under storage key
`entity_state_tracker.{entry_id}` at storage version 1. Its heart is the
**daily ledger**: `local_day_iso → state → {"secs", "count"}`, where `secs` is
real elapsed wall-clock seconds in that state that local day and `count` is the
number of entries into it (a midnight-spanning visit counted once, on the day it
began). State keys are stored lowercased. Alongside the ledger it persists the
tracked/target config, the last state and its timestamp, the last fully-built
day, the per-state `last_entered` / `last_exited` stamps, the per-frame
`last_dominant` incumbents (§5) (plus, for calendar frames, the window each
belongs to), and the minimum state-duration the closed
buckets were last built with. The document also carries `entity_id`, `mode`, the
tracked states and the target states as **write-once snapshots**: they record
what the tracker was first created with, are never updated afterwards and are
never read back. The live configuration (the config entry, §14) is the only
source of truth for them, so after an options change they can differ from it.

**What is not persisted.** The entire computed output — every `FrameResult`, all
breakdowns, percents, and dominants — is rebuilt every tick from ledger plus
recorder and never stored. Per-session-only state (lost on restart) includes the
"seen" set behind `new_state` (so a long-dormant state may be re-announced after
a restart) and the transient previous-state / failure-streak / overflow-warning
flags.

**Poll cadence.** The coordinator polls on a **one-minute** interval. Each
refresh re-resolves every enabled frame's bounds, runs a single recorder query
covering the union of today's midnight and all rolling floors, computes every
frame from that shared result, prunes and flushes once, and then fires any
edges (§6). A refresh
runs on every poll **and** after each source-state transition (debounced 0.5 s,
so a burst of transitions coalesces into one refresh).

**Open vs closed days, and the write path.** Backfill writes closed days
**wholesale**: on setup it recomputes each closed day from the last fully-built
day forward (or, on a first run, from the prune cutoff) up to today, and replaces
each day's bucket outright. A day's bucket and the last-built marker are written
in **one** save, so the marker can never be persisted without its day, and a crash
mid-backfill re-runs the same days rather than double-counting them — each bucket
equals ground truth exactly once. A day with no recorded activity writes no
bucket but still advances the marker. Backfill also bakes **today's head**, local midnight up to
that moment, into today's bucket, so the install day is complete once it closes
(`yesterday`, `week` and `month` would otherwise miss everything before the
install). It runs whenever nothing live has been folded into today yet: the
first-ever setup, a setup retried before the open visit was ever anchored, and
the rebuild after a `min_state_duration` change (which clears every bucket,
today's included). That write does **not** move the marker. The open visit is
re-anchored on what the recorder says was in force at the head's end — that
state, anchored at that instant — so the head and the live folds that follow
never overlap, and — within the same run — the first live fold continues the
head's last visit instead of counting a second entry. If the entity has changed
state since (a slow boot), the catch-up in the next paragraph credits the gap to
the state that was in force. Known best-effort limits of the head (accepted;
visit counts are best-effort and heal forward):

- the "already counted" link to the head's last visit is not persisted, so if
  Home Assistant restarts after the head is baked but before that state's next
  transition, the fold after the restart counts that visit's entry again — at
  most one extra visit on the install or rebuild day;
- with a `min_state_duration` set, an open last visit that is still shorter
  than the threshold when the head is baked is merged into the previous state
  without a count, and its live continuation then coalesces with it, so that
  visit is never counted and its seconds are split between the two states;
- the recorder commits a few seconds late, so a transition in the last seconds
  before the head is baked can be missing from it: those seconds stay booked to
  the previous state;
- if a setup retry or a crash interrupts a `min_state_duration` rebuild after
  the marker has advanced (the restored open visit is already anchored), the
  retry bakes no head, so today's stretch before that restart is missing from
  today's bucket and under-counts once the day closes, until a later backfill.

A plain reload, with a marker and an anchor already in place, bakes no head. If the store cannot be read or the recorder
query fails during setup (database locked or migrating at boot), setup raises
"not ready" and Home Assistant retries it with backoff; backfill resumes from the
marker. During live
running, each transition folds the previous state's elapsed seconds into the
correct day bucket(s), split at local midnights and counted once on the start
day. Only a change of the **state value** is a transition: an attribute-only
update (same state, new attributes — e.g. GPS or temperature churn) is ignored,
so it never touches the previous-state / last-exited stamps, the ledger anchor,
or the write cadence. A fold drops any segment on a day the backfill already
owns, so a mid-visit restart cannot add pre-midnight seconds twice. Live folds do
write the **open** current day's bucket, but no frame reads the open day from the
ledger: it is recomputed fresh from the recorder every tick. An open visit's
pre-boundary tail is carried into closed days at read time only (§4), so the
eventual real fold can't double-count it.

**Catching up at start.** The restored open visit (the stored `last_state` and
its anchor) can be stale: the entity may have left that state and come back while
Home Assistant was down or booting (`on` → `unavailable` → `on`), and comparing
only the state at start would see no change and book the whole span to the stale
state. So the span from the anchor to now is **rebuilt from the recorder**, at
setup (before the first refresh) and again once Home Assistant has started: every real
state change the recorder holds after the anchor goes through the same path as a
live transition — the elapsed time is credited to the state
it was spent in, split at local midnights and counted once on the day each visit
began, the `min_state_duration` glitch rule applies, a state first seen is
recorded as seen and, in all-states mode, announced — and the anchor lands on the
last recorded change. Rows are read from the anchor on, so the head baked up to
the head's end is never re-read, and days the backfill already rebuilt are never
added twice. A trailing `unavailable` row (HA's shutdown marker) is replayed
like any row, so the gap is `unavailable` in the ledger exactly as in the recorder
slices (§4), even while the entity is still absent. A recorder that is off, or
whose query fails at start, leaves this step out.

The live subscription is wired once Home Assistant has **started**
(`async_at_started`: the started event, or at once if it is already running), and
only sees changes from then on. Not earlier: the recorder commits no state rows
until Home Assistant has started, so a replay at the start event would miss everything the
entity did while booting (an `unavailable` blip that ended back on the anchored
state would be booked to that state). Before the replay the tracker waits for the
recorder to commit what it has queued, at most 30 s (a recorder busy migrating is
not waited on longer; the live state then completes the span as below). Until that
replay has finished (seconds after start), a refresh trusts the recorder over the
stale anchor whenever the recorder holds a change after it, so the boot gap is not
credited to the anchored state for a tick. In the same
synchronous step as the subscription (nothing can land between them) the visit is
reconciled with the entity's current state.
If they match, nothing is touched. If they differ, the time from the anchor up to
the live state's own `last_changed` is credited to the anchored state and the
anchor moves to the live state — through the same transition path. This is what
covers a recorder that has not committed the latest change yet (it commits every
few seconds): the live state completes the span. An entity that is absent at
start keeps the anchor the replay left (after a clean shutdown,
`unavailable`). What is still invisible: changes the recorder never
held (it is off, the entity is excluded from it, or it purged them — with no
recorder rows, every change between the start event and the subscription is lost
and only the final state is reconciled; the same holds for a recorder still
migrating after the 30 s wait) and changes made between the last recorded row
and the live state's `last_changed` other than the one the live state shows — that
span is credited to the anchored state.

The first refresh of a setup runs *before* this step, so right after it a refresh
is scheduled (debounced, §8 cadence): a brand-new tracker whose entity the
recorder has not yet committed would otherwise show an empty window, with no
dominant state, until the next poll.

**Flush discipline.** The held ledger is the same object the store caches and
mutates, so live folds mutate in memory and only an explicit flush writes to
disk. The flush is a no-op unless the ledger is dirty (except the save on HA
stop, which is forced — see Resilience below), and it clears the dirty
flag before awaiting the save so a fold during the save re-dirties for the next
flush. It runs once per refresh (each poll and each debounced post-transition
refresh), on HA stop, and on shutdown. A failed disk write is logged by Home
Assistant and does not fail the tick — the in-memory frames are kept, not
discarded.

**Pruning.** Pruning runs in memory each tick (buckets older than the §4 cutoff),
and the single per-tick flush persists it — avoiding a second stacked disk write.

**Minimum-state-duration change.** The glitch threshold the closed buckets were
built with is persisted. On setup, if it differs from the configured value the
closed buckets are stale, so the daily ledger is cleared and the last-built
marker reset, forcing a full re-backfill with the new threshold; days older than
the recorder's retention cannot be rebuilt and refill over time. A fresh or
legacy ledger with the field unset is seeded without wiping, so introducing the
field never discards existing history.

**Fresh-install seed.** On a brand-new ledger the open visit is seeded by
anchoring the last state from HA's current state and its timestamp at the
instant today's head was baked (≈ setup time; **now** when no head was baked),
not the state's older last-changed, to avoid double-counting recorder-covered time,
so the first live transition does not drop the time held from start to that
transition. It only seeds when unset — it never clobbers a restored ledger.

**Resilience.** The loader is defensive at every level: malformed day buckets,
rows, and tracker entries are dropped rather than raised, and a document with
the wrong shape resets to empty rather than crashing. A **corrupt** (undecodable)
file is handled by Home Assistant itself: it is moved aside as
`entity_state_tracker.<entry_id>.corrupt.<timestamp>`, a Repair issue points at
it, and the tracker starts empty. That file — and any `.bak` copy you keep next
to the ledger — is never deleted by the integration's orphan clean-up. An
**unreadable** store (e.g. a permissions error) is not reset — setup retries, so
the real ledger is never overwritten. Write failures are logged by Home Assistant
and do not raise; the in-memory ledger stays authoritative and the next save,
plus one forced save when Home Assistant stops, retries the write. The fields added over the
integration's life (`last_entered`, `last_exited`, `last_dominant`, the built
threshold) default empty on an older store written before they existed —
explicitly without a storage-version bump.

---

## 9. When something goes wrong

Three runtime degradations surface to the user instead of failing silently.

**A single frame's compute error is isolated.** Each enabled frame is computed
independently; if one frame's compute raises a data anomaly
(`ValueError` / `ArithmeticError` / `LookupError`), that one frame **keeps its
previous tick's value** (the sensor freezes on its last-good number rather than
going unavailable), and a warning is logged. Because the frames dict is shared
entry-wide, this isolation is what stops one bad frame from flipping the whole
tracker's `last_update_success` to false and stranding **every** sensor. A
persistent failure must still surface: after **10 consecutive failing
refreshes** (scheduled polls or the debounced refreshes that follow a source
transition, §8) a `frame_compute_failed` Repair issue is raised (§10). The count
is per refresh, not per minute, so on a busy entity 10 failures can come in well
under 10 minutes.

**A recorder error on the poll keeps the last values.** If the poll's recorder
query fails (a database locked by the nightly purge, a busy disk), the tracker
keeps its previous values, logs one warning, and retries on the next poll — for
up to 3 consecutive failed polls. A 4th consecutive failure raises, so every
entity goes `unavailable` (as below) until a poll succeeds: a persistent failure
still shows. Before the first successful poll the error fails setup, which HA
retries.

**Any other error strands the whole tracker.** The per-frame isolation above
catches only the three data-anomaly types. Any *other* exception — raised in a
frame compute, or anywhere else in the poll (ledger load, edge
firing) — escapes the update, so `last_update_success` goes false and **every**
sensor and binary sensor for that tracker goes `unavailable` until the next
successful poll (≤60 s later). It self-recovers on the next good tick and raises
**no** Repair issue, so it surfaces only as all-entities-unavailable plus an
error in the log — transient by design (a genuine programming bug is not
swallowed into a stale value).

**The recorder is required for accurate history.** This integration reconstructs
time-in-state from Home Assistant's recorder. If the recorder is disabled or
absent, the recorder query returns nothing: closed-day backfill stops, and each
frame degrades to the ledger's closed days plus a **live-only estimate** for
today — the current open state carried from the later of its last-changed
timestamp and today's local midnight to now, with no intra-day transition
reconstruction (today's timeline cannot be rebuilt without recorded rows). A `recorder_off`
Repair issue is raised (§10).

### Known limitations

**A configured state that was never recorded can read as a fold-equal sibling.**
Until a configured state's exact name has been recorded at least once, a single
different known state that folds to the same name (a zone "Not home" for a
configured `not_home`) is read as it, in every frame alike, because that is
indistinguishable from the ordinary spelling drift the match exists for. Once the
exact state is recorded it wins everywhere. The stored config is not rewritten
in this case (state-name matching, §4).

**All-states mode on a high-cardinality entity grows the ledger.** The per-day
ledger stores one bucket per distinct state per local day, capped at 200 states
per day (the 10,000 cap in §6 bounds only the `new_state` seen-set). Tracking
an entity that reports free-form or numeric values (for example a sensor with a
fresh reading each minute) in all-states mode still makes each day's bucket
large, and the whole document is rewritten on each dirty flush, for up to 400
days. Past the cap, a state not yet in that day's bucket is not stored for that
day, so its time reads as unaccounted once the day closes (a backfilled day
keeps its 200 longest states); frames over today's open day are unaffected.
Track such entities in specific-states mode, or do not track them.

---

## 10. Repair issues

These appear under **Settings → System → Repairs**. None has a fix button. Home
Assistant does not keep them across a restart; a condition that still holds
raises its issue again.

| Repair | Severity | Scope | Raised when | Clears when |
|---|---|---|---|---|
| `frame_compute_failed` | error | one per tracker and frame (issue id `frame_fail_<entry_id>_<frame>`) | one frame's compute raised a data anomaly on 10 consecutive refreshes (§9). The frame keeps its last value meanwhile. The text names the source entity, the frame by its label in the Home Assistant server language (the issue id keeps the stable frame key) and the count. | that frame's next successful compute, the frame is disabled, or the tracker is unloaded or deleted |
| `recorder_off` | warning | one for the whole integration, shared by every tracker | a recorder query returns nothing because the recorder is disabled or absent (§9). Raised once while the outage lasts. | the next successful recorder query by any tracker, or the last loaded tracker is unloaded or deleted |

The integration raises no persistent notifications.

---

## 11. Triggers, diagnostics and logbook

**Named triggers.** Each event in §2 has one named trigger in the automation
editor's trigger picker. The trigger subscribes to its bus event, drops events
outside the scope you set, and passes the payload through unchanged, so the
fields sit at the top level (`trigger.frame`, not `trigger.event.data.frame`).

| Trigger | Scope fields |
|---|---|
| `new_state` | `config_entry_id` |
| `dominant_changed` | `config_entry_id`, `frame` |
| `compliant_on` | `config_entry_id`, `frame` |
| `compliant_off` | `config_entry_id`, `frame` |

- `config_entry_id` must be one of this integration's entries; anything else is
  rejected when the automation is validated.
- `frame` is a free string, not validated. The editor offers a dropdown of the
  eleven built-in frames and also accepts a typed value, so a custom frame is
  scoped by typing its key (e.g. `12h`). The dropdown also offers the closed
  frames, which never fire (§2); they stay listed.
- A plain `event` trigger on the event type works too; its fields are then
  under `trigger.event.data`.

**Diagnostics.** Each tracker has **Download diagnostics**. It contains the
config entry (title, data, options); the coordinator's config (source entity,
mode, tracked and target states, threshold, `min_state_duration`, enabled
frames, `last_update_success`); per frame, the last computed window seconds,
percent, compliance percent, dominant, coverage, gap, `data_start`, per-state
`breakdown_seconds` and `unaccounted_seconds`; the ledger's day span with
per-state total seconds and visit counts, the current state and since when,
and the persisted dominant per frame; and the store's disk-read count. For a
`person` or `device_tracker` source the state names are zone names, so every
field holding a state name, a per-state figure, or the current state's start
time is redacted, as is the entry title; the rest is kept. Other sources are
not redacted.
If the tracker is not loaded the download returns only an error message.

**Logbook.** The integration adds no logbook entries. Its events do not appear
in the logbook.

---

## 12. Localization

The integration ships 29 locales (`translations/*.json`, plus the card's own
string table). Which language a string uses depends on who renders it.

Rendered by the **Home Assistant frontend**, so it follows **each user's
profile language** (falling back to the server language):

- config and options flow text — titles, field labels, descriptions, errors and
  the mode menu (`config.step.mode.menu_options`) and the frame and custom-unit
  selector options;
- named trigger names, descriptions and scope-field labels;
- Repair issue titles and text;
- the card's own text (headings, legend, tooltips, editor, the "sensors
  unavailable" message), with the locale's plural forms for counts, and its
  dates and clock times (formatted by `Intl` from the language tag itself); a
  language change re-renders the card, and card config errors use the language
  even before the card has received hass.
  Lookup goes exact language → script/base (`zh-TW` → `zh-Hant`, `pt-BR` → `pt`,
  `nn`/`no` → `nb`) → English.

Built by the **integration** and so in the **Home Assistant server language**
(`hass.config.language`) for every user:

- the entity-name template, e.g. `Duration ({frame})`;
- the `frame_label` attribute on Duration, Breakdown and Compliant entities,
  which the card shows as the frame name. Built-in frames use each locale's
  label; custom frames use the locale's "last N unit" template with the unit
  word (and, where the language needs it, the determiner) for N's CLDR plural
  category — the same categories the card's `Intl.PluralRules` gives, so
  Slavic/Baltic few/many forms and Romanian "de" for 20+ are correct. Lookup
  goes exact language → base language (`pt-BR` → `pt`) →
  for Chinese the script pack (`zh-TW`/`zh-HK`/`zh-MO`/`zh-Hant…` → `zh-Hant`,
  any other `zh` → `zh-Hans`) → English;
- values the integration fills into the frontend-rendered text above: the frame
  labels in the remove-custom-frames list, the custom-frame step's summary and
  its per-submit notice sentence, and the Repair `{frame}` placeholder (the
  frame's label; the issue id keeps the stable key).

What stays English or raw in every language:

- the `{frame}` placeholder inside entity names, so a non-English server shows
  a mixed name such as `Durata (Last 7 days)`;
- entity ids (§13), which never change with language;
- duration symbols in `duration_text` / `breakdown_text` (`s`, `m`, `h`, `d`,
  `w`);
- state names, which are the source entity's raw recorded states, and every
  event payload value.

`frame_label` is computed on every state write, so after a server-language
change it follows on the next refresh. Entity-name templates are resolved when
the entities are added, so names follow on the next reload.

---

## 13. Entity naming and id stability

**unique_id** — the stable identity in HA's entity registry:
`<entry_id>_<frame>_<translation key>` (frame key, e.g. `abc_7d_duration`). The
frameless Currently-in-state sensor uses an empty frame: `<entry_id>__currently_in_state`.

**Default entity_id** — set once, when the entity is first registered:

- per-frame: `<platform>.entity_state_tracker_<tracker>_<metric>_<frame token>`
- Currently-in-state: `binary_sensor.entity_state_tracker_<tracker>_in_a_tracked_state`

`<tracker>` is the slug of the tracker's title, with a leading "Entity State
Tracker" prefix stripped. `<metric>` is the slug of the entity's **English**
name. The `<frame token>` is the slug of the frame's **English label** (§1), not
the frame key: `7d` → `last_7_days`, `today` → `today`, custom `12h` →
`last_12_hours`, `1h` → `last_1_hour`.

| Translation key | English name | `<metric>` |
|---|---|---|
| `duration` | Duration ({frame}) | `duration` |
| `percent` | In a Tracked State % ({frame}) | `in_a_tracked_state_percent` |
| `compliance` | Compliance ({frame}) | `compliance` |
| `breakdown` | State Breakdown ({frame}) | `state_breakdown` |
| `currently_in_state` | In a Tracked State | `in_a_tracked_state` |
| `compliant` | Compliant ({frame}) | `compliant` |

Examples for a tracker titled "Front Door":
`sensor.entity_state_tracker_front_door_duration_last_7_days`,
`binary_sensor.entity_state_tracker_front_door_compliant_today`. There is no
frameless `…_compliant` entity: Compliant is always per frame.

**Stability.**

- HA's registry keeps an entity's id after first registration. Renaming the
  tracker or changing the server language later does not change existing ids;
  only entities registered afterwards (e.g. a newly enabled frame) use the new
  title.
- Two trackers with the same title produce the same default id; HA appends `_2`
  to the second.
- Rename entities freely. The card finds them by device and translation key,
  and history follows the registry entry.
- A frame that is turned off disables its entities rather than removing them, so
  their history survives (§14).

---

## 14. Configuration and options lifecycle

The source entity and the mode are fixed when the tracker is created. The
options flow edits the rest. Saving options **reloads the entry** (the setup-time
state-name heal, which rewrites the entry inside setup before the update
listener exists, does not): a new coordinator loads the ledger, re-runs
backfill, and starts edge detection from scratch (§6 Invariant A), and the
`new_state` seen-set is re-seeded from the ledger.

| Change | Effect |
|---|---|
| Turn a built-in frame on | Its entities are created, or re-enabled if this integration disabled them earlier. Re-enabling makes HA schedule one more entry reload about 30 s later; the entity comes back after that reload. If the entry's **Enable newly added entities** system option is off, nothing is re-enabled: HA marks its own new entities disabled the same way, and that choice wins. The window fills in from the ledger and recorder (§7). |
| Turn a frame off, or remove a custom frame | Its entities are **disabled** (`disabled_by: integration`), never removed, so their recorder history and long-term statistics survive. An entity you disabled yourself is left alone. Any `frame_compute_failed` issue for the frame clears. |
| Add custom frames | A looping step: each submit adds one amount + unit. Tick "add another" to add more; submitting without it, or with an empty amount, saves. A key that exactly equals a built-in key turns on that built-in instead (fold rule, §1). |
| Edit tracked states (specific mode) | Applies retroactively to every frame, because the ledger stores every state and the tracked set is only a read-time filter. Entered values are snapped to the source's real recorded state names. |
| Edit target states or threshold | Same: retroactive, read-time. Clearing the threshold field removes the threshold: the per-frame Compliant binary sensors are no longer created and are disabled as orphans (history kept, §13). States that resolve to nothing (e.g. `___`) are rejected. The options flow cannot turn compliance on or off. After a validation error the form keeps what you typed. |
| Change `min_state_duration` | On the reload the daily ledger is cleared and rebuilt from the recorder with the new threshold. Days older than the recorder's retention cannot be rebuilt; they are lost and refill over time (§8). |

**Setup.** Each entry setup also registers the Lovelace card as a Lovelace
resource entry when dashboards use storage mode. This is idempotent. In storage
mode it takes over **any** existing resource whose URL contains the card's file
name, including one you added by hand: duplicates are deleted and the remaining
one is rewritten to the integration's `?automatically-added&<version>` URL, so
the browser cache busts on every card update. With YAML-mode resources nothing
is created or rewritten; a log line gives the URL to add by hand. A failure
there is logged and never fails the tracker.

**Unload.** Clears the tracker's `frame_compute_failed` issues, then unloads
its platforms. Unloading the last loaded tracker also clears the `recorder_off`
issue (§10).

**Delete.** The tracker's ledger file
(`.storage/entity_state_tracker.<entry_id>`) is removed. Home Assistant removes
the entities and device. Deleting the last tracker also removes the card's
Lovelace resource entry (storage mode only). Because setup took over any card
resource (see Setup), that includes one you originally added by hand; a
YAML-mode resource is never touched.

**Integration load.** Once per HA start, every `.storage` file named
`entity_state_tracker.<suffix>`, where the suffix is a bare id (no further `.`)
that is not a current entry id, is deleted. Files with a further `.` — HA's
`.corrupt.<timestamp>` quarantine copies, your own `.bak` copies — are kept. This cleans up ledgers left behind by versions ≤ 0.1.6, which did not
delete them. The card file's static path is also registered here, so the card
URL is served even while no tracker has finished setup. A failure there is
logged and never fails the integration.

---

## Appendix: constants

Every number this reference quotes, with the code attribute it comes from. The
contract test checks each value.

| Attribute | Value | Unit | Meaning |
|---|---|---|---|
| `const.SCAN_INTERVAL` | 60 | s | poll interval |
| `coordinator._REFRESH_DEBOUNCE` | 0.5 | s | coalescing window for the refresh after a transition |
| `coordinator._RECORDER_COMMIT_WAIT` | 30 | s | longest wait for the recorder's boot rows before the start replay (§8) |
| `const.DOMINANT_SETTLE` | 60 | s | calendar-frame settle period (§6 Invariant D) |
| `const.DOMINANT_HYSTERESIS_PCT` | 1.0 | % of window | dominant hysteresis margin (§4) |
| `coordinator.FRAME_FAIL_ESCALATE` | 10 | refreshes | consecutive frame failures before `frame_compute_failed` (§10) |
| `coordinator._SEEN_CAP` | 10000 | states | `new_state` seen-set cap (§6) |
| `const.LEDGER_DAY_STATE_CAP` | 200 | states | distinct states stored per ledger day (§9 known limitations) |
| `engine._PRUNE_MARGIN_DAYS` | 2 | days | prune margin before the earliest frame start (§4) |
| `const.LEDGER_MAX_DAYS` | 400 | days | prune ceiling (§4) |
| `const.CUSTOM_FRAME_MAX_DAYS` | 365 | days | longest custom frame (§1) |
| `helpers._CUSTOM_FRAME_MIN_SECONDS` | 60 | s | shortest custom frame (§1) |
| `const.DEFAULT_MIN_STATE_DURATION` | 0 | s | default glitch filter (off, §4) |
| `const.STORAGE_VERSION` | 1 | — | ledger storage version (§8) |
