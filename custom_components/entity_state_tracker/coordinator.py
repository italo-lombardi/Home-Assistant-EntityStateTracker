"""DataUpdateCoordinator for Entity State Tracker.

The convergence point: it wires the pure :mod:`engine` frame math to the
persisted :mod:`storage` ledger and the live state-change stream, and emits a
:class:`~.models.TrackerData` every tick that the sensors read.

Data flow (§8):

* **Setup** — load the ledger, ``get_or_create_tracker`` (once, before any
  fold), backfill closed days since ``last_updated_day`` from the recorder
  (replace-not-add, advancing ``last_updated_day`` only after a successful
  flush — R8), then the first frame computation.
* **Live** — one ``async_track_state_change_event`` subscription, registered
  *inside* an ``async_at_started`` callback so subscribe→backfill ordering holds.
  Each transition folds the *previous* state's elapsed time into the correct
  local-day bucket(s) (split at midnight), bumps ``count`` once on the start
  day, and updates the live transition metadata; a debounced refresh coalesces
  the resulting recompute.
* **Poll** — the 1-minute base-class timer advances open blocks and flushes the
  in-memory ledger to disk (in-memory is truth; disk writes are debounced —
  §8). A final flush fires on ``EVENT_HOMEASSISTANT_STOP`` and on shutdown.

Recorder-off (§9): :func:`engine.query_recorder` returns ``None`` when the
recorder is disabled; we then compute live-only (ledger + in-memory today) and
raise a Repair issue once.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP, STATE_HOME, STATE_NOT_HOME
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, State, callback
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util
from sqlalchemy.exc import SQLAlchemyError

from .const import (
    CONF_ENTITY,
    CONF_FRAMES,
    CONF_MIN_STATE_DURATION,
    CONF_MODE,
    CONF_STATES,
    CONF_TARGET,
    CONF_TARGET_THRESHOLD,
    DEFAULT_MIN_STATE_DURATION,
    DOMAIN,
    DOMINANT_SETTLE,
    EVENT_COMPLIANT_OFF,
    EVENT_COMPLIANT_ON,
    EVENT_DOMINANT_CHANGED,
    EVENT_NEW_STATE,
    FRAMES,
    LEDGER_DAY_STATE_CAP,
    MODE_ALL,
    SCAN_INTERVAL,
)
from .engine import (
    OVERFLOW_TOLERANCE_SECS,
    accumulate_blocks,
    compute_frame,
    next_local_midnight,
    prune_cutoff_iso,
    query_recorder,
    resolve_frame_bounds,
    split_visit_across_days,
)
from .helpers import (
    frame_label_localized,
    is_custom_frame,
    is_rolling_frame,
    match_state,
    parse_custom_frame,
)
from .models import FrameResult, TrackerData, TrackerLedger, frame_compliant
from .storage import EntityStateTrackerStore

_LOGGER = logging.getLogger(__name__)

# Coalesce a burst of same-entity transitions before recomputing. A high-churn
# entity can fire several state_changed events within a poll; 0.5s batches them
# into one refresh without perceptible latency (matches the sibling repos).
_REFRESH_DEBOUNCE = 0.5  # seconds
_RECORDER_COMMIT_WAIT = 30  # seconds; bound on waiting for the boot rows (§8)

# hass.data flag so the recorder-off Repair issue is raised at most once per
# process, not once per tick per tracker.
_RECORDER_OFF_ISSUE = "recorder_off"

# Consecutive per-frame compute failures before we raise a Repair issue. One bad
# refresh is isolated silently (transient data blip); a frame failing this many
# refreshes in a row is a real fault that must become visible rather than freeze
# on a stale value. Counted per REFRESH — the 1-min poll AND the debounced refresh
# after each source transition — so a busy entity can reach it in well under 10
# minutes.
FRAME_FAIL_ESCALATE = 10
# Consecutive failed tick recorder queries that keep the last values before the
# tracker goes unavailable, so a persistent failure still shows (§9).
RECORDER_FAIL_TOLERANCE = 3

# Rolling frames whose window_start lands MID-DAY. Their recent portion is
# computed from the recorder (real intra-day timeline) clamped at recorder
# retention, and the ledger only fills WHOLE days strictly below that seam — so
# the oldest partial day is never counted as a whole 86400 bucket (the
# over-count this seam closes). Calendar frames start on a local midnight and
# need no such treatment (their windows are whole local days already).
# Rolling-ness is now a predicate — helpers.is_rolling_frame covers the
# predefined rolling frames (24h/7d/30d/365d) AND user-defined custom frames
# (#61), which need the same recorder-seam handling.

# Calendar frames snap their window to a local boundary (midnight/Monday/1st/
# Jan-1) and RESET to a disjoint window when that boundary passes — unlike
# rolling frames, whose start merely slides a tick each poll. Only these can
# straddle a reset between two ticks, so only these gate the edge suppression in
# ``_frame_edges`` (Invariant D). Derived from FRAMES so a new calendar
# frame is covered automatically — single source of truth.
_CALENDAR_EDGE_FRAMES = frozenset(k for k, kind in FRAMES.items() if kind == "calendar")

# Upper bound on the durable per-session ``_seen`` set. A pathological entity
# that emits a unique state per transition (e.g. a timestamp as its state) would
# otherwise grow ``_seen`` without bound AND fire a persistent notification per
# distinct state. Past the cap we stop tracking/announcing new states and log
# once — new-state announce is a UX nicety, not a correctness feature (§6).
_SEEN_CAP = 10_000


class EntityStateTrackerCoordinator(DataUpdateCoordinator[TrackerData]):
    """Coordinator that folds live transitions into a ledger and computes frames."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize the coordinator from the config entry."""
        super().__init__(
            hass,
            _LOGGER,
            name=f"Entity State Tracker - {entry.title}",
            update_interval=SCAN_INTERVAL,
            config_entry=entry,
        )
        self.entry = entry
        config = {**entry.data, **entry.options}

        self.entity_id: str = config[CONF_ENTITY]
        self.mode: str = config[CONF_MODE]
        states = config.get(CONF_STATES)
        self.tracked_states: list[str] | None = (
            [s.lower() for s in states] if states else None
        )
        target = config.get(CONF_TARGET)
        self.target_states: list[str] | None = (
            [s.lower() for s in target] if target else None
        )
        self.target_threshold: float | None = config.get(CONF_TARGET_THRESHOLD)
        self.min_state_duration: float = config.get(
            CONF_MIN_STATE_DURATION, DEFAULT_MIN_STATE_DURATION
        )
        # Enabled frames = predefined (canonical FRAMES order) then enabled
        # custom rolling frames (#61), sorted by duration so ordering is stable.
        frame_flags: dict[str, bool] = config.get(CONF_FRAMES, {})
        predefined = [k for k in FRAMES if frame_flags.get(k)]
        custom = sorted(
            (k for k in frame_flags if frame_flags.get(k) and is_custom_frame(k)),
            key=parse_custom_frame,
        )
        self.enabled_frames: list[str] = predefined + custom

        self.store = EntityStateTrackerStore(hass, entry.entry_id)
        # Held reference to the cached ledger (same object the store mutates), so
        # live folds mutate in-memory and disk writes stay debounced (§8).
        self._ledger: TrackerLedger | None = None
        self._dirty = False
        # Previous state name (the one held before the current live state), used
        # only for the TrackerData.previous_state attribute. Seeded on the first
        # transition after start; None until then.
        self._previous_state: str | None = None
        # Durable per-session set of every state name ever announced/observed.
        # Seeded from the ledger at first refresh (and reset) so a state that
        # later ages out of every retained daily bucket is NOT re-announced when
        # it recurs — prune erodes ``ledger.daily`` but must not erode "seen".
        # (Per-session only: not persisted across restart — new-state announce
        # is a UX nicety, so a restart may re-announce a long-dormant state.)
        self._seen: set[str] = set()
        # One-time guard: True once _seen hit _SEEN_CAP, so the "cap reached"
        # warning logs once, not per subsequent new state (S4).
        self._seen_cap_hit = False
        # Every state name the tracker knows (durable _seen + ledger keys),
        # refreshed each tick: config states resolve against this ONE set, so a
        # frame's result never depends on which keys its window happens to hold.
        self.known_states: set[str] = set()
        # One-time guard: True once the recorder-retention warning has logged,
        # so the "keep_days unavailable" diagnostic fires once per coordinator,
        # not once per tick when the recorder is off (rolling-frame seam).
        self._retention_warned = False
        # Frame labels whose Σbreakdown > window invariant has already warned FOR
        # THIS tracker, so the diagnostic logs once per (entry, frame) rather than
        # once per frame label process-wide — a real overflow in one tracker is no
        # longer suppressed by an unrelated tracker that warned the same label
        # first (L4). Per-coordinator, so each instance warns independently.
        self._warned_overflow: set[str] = set()
        # Consecutive compute failures per frame key. A single frame's compute is
        # isolated (one bad frame must not blank the whole tracker), but a
        # PERSISTENT failure must still surface — after FRAME_FAIL_ESCALATE refreshes
        # we raise a Repair issue so a frozen frame isn't hidden behind a stale
        # value forever. Reset to 0 on the frame's next success.
        self._frame_fail_streak: dict[str, int] = {}
        # Last SETTLED result per frame — the baseline edges compare against. A
        # result computed inside a fresh window's settle period is NOT stored
        # here (P-03): it is a first-sample, not a real dominant, and keeping it
        # as the baseline let the next settled tick fire the very phantom edge
        # Invariant D suppresses. Lost on restart, like ``self.data`` (Invariant A).
        self._edge_prior: dict[str, FrameResult] = {}
        # (state, start_day_iso) of the most recent SURVIVING live fold — the
        # "preceding block" a sub-``min_state_duration`` glitch merges into, so
        # the live fold matches ``accumulate_blocks``' glitch rule (§4). None
        # until the first surviving fold; unused when min_state_duration == 0.
        self._last_fold: tuple[str, str] | None = None
        # First-ever setup only (F-05): the instant today's head was backfilled up
        # to, and the state that head ended in. The open-visit seed anchors at
        # that same instant so [midnight, anchor) is owned by the head and
        # [anchor, ...) by live folds — no gap, no overlap.
        self._head_end: dt.datetime | None = None
        self._recorder_fail_streak = 0
        self._unsub_state: CALLBACK_TYPE | None = None
        self._debouncer = Debouncer(
            hass,
            _LOGGER,
            cooldown=_REFRESH_DEBOUNCE,
            immediate=False,
            function=self.async_refresh,
        )

    @property
    def _entry_id(self) -> str:
        return self.entry.entry_id

    async def async_config_entry_first_refresh(self) -> None:
        """Load the ledger, backfill closed days, then do the first refresh.

        A store read error or a recorder failure during backfill is transient
        (disk busy, database locked/migrating at boot): raise ConfigEntryNotReady
        so HA retries setup with backoff instead of failing the entry for good.
        Backfill advances its marker per day, so a retry resumes where it stopped.
        """
        try:
            await self._async_load_and_backfill()
        except (HomeAssistantError, OSError, SQLAlchemyError) as err:
            raise ConfigEntryNotReady(
                f"ledger load / recorder backfill failed: {err}"
            ) from err
        await super().async_config_entry_first_refresh()

        # Subscribe once HA has STARTED: the recorder commits no rows before then
        # (its thread waits for STARTED), so only from here can the replay see what
        # the entity did during boot — an ``unavailable`` blip that came back to the
        # anchored state is otherwise invisible and booked to it (§8). Register
        # both cancellers.
        self.entry.async_on_unload(
            async_at_started(self.hass, self._async_subscribe_at_start)
        )
        self.entry.async_on_unload(
            self.hass.bus.async_listen_once(
                EVENT_HOMEASSISTANT_STOP, self._async_flush_on_stop
            )
        )

    async def _async_load_and_backfill(self) -> None:
        """Load the ledger, backfill closed days from the recorder, heal config."""
        data = await self.store.load()
        self._ledger = await self.store.get_or_create_tracker(
            self._entry_id,
            self.entity_id,
            self.mode,
            self.tracked_states,
            self.target_states,
        )
        # Re-read the held reference from the freshly loaded document (a cold
        # load inside get_or_create replaces the cache object).
        self._ledger = data.trackers.get(self._entry_id, self._ledger)
        # Seed the durable seen-set from whatever history the ledger carries now,
        # BEFORE any prune, so states already recorded never re-announce (§6).
        self._seen = self._ledger_seen_states(self._ledger)

        self._reconcile_min_state_duration(self._ledger)
        await self._async_backfill()
        # Rebuild the open visit's span from the recorder BEFORE the first refresh:
        # a restored anchor older than the recorder's rows (a state change while HA
        # was down or booting) would otherwise be painted over by the overlay.
        await self._async_replay_recorder_gap()
        # Backfill populates ledger.daily with the real recorded state names on a
        # fresh install — states the pre-backfill seed (line above) could not know.
        # Union them into _seen so the heal below snaps against them on the FIRST
        # boot, not only the second. Union (not reassign) preserves the durable-set
        # semantics: a state that has since aged out of daily stays "seen".
        self._seen |= self._ledger_seen_states(self._ledger)
        # Heal a stored config whose states drifted from the real recorded ones
        # (e.g. underscores "city_centre" vs recorded "city centre").
        # Runs after backfill so the ledger carries the real state names to snap
        # against; mutates self.tracked_states/target_states in-memory for THIS
        # boot and rewrites the entry only when something actually changed.
        self._heal_config_states()

    async def _async_subscribe_at_start(self, _hass: HomeAssistant) -> None:
        """Wire the live state-change subscription (runs once HA has started).

        The canceller is owned solely by :meth:`async_shutdown` (itself an
        ``entry.async_on_unload`` callback). Registering it a second time via
        ``async_on_unload`` would double-invoke it on unload — HA pops the
        listener first, then ``async_shutdown`` calls the (already-removed)
        canceller again, raising ``ValueError: list.remove(x): x not in list``
        and aborting the unload, which strands the reloaded entities.
        """
        self._seed_open_visit()
        # Whatever the entity did between the load-time replay and now (a boot-time
        # unavailable blip) is in the recorder: fold it before the live catch-up.
        # Best effort — a failed query leaves the live catch-up below to cover it.
        try:
            await self._async_recorder_commit()
            await self._async_replay_recorder_gap()
        except (HomeAssistantError, OSError, SQLAlchemyError) as err:
            _LOGGER.warning(
                "Entity State Tracker: %s recorder replay at start failed: %s",
                self.entity_id,
                err,
            )
        if self._shutdown_requested:  # unloaded while the query was in flight
            return
        # Reconcile and subscribe in ONE synchronous section: no await between
        # them, so no state change can land in the gap and be lost.
        self._reconcile_live_state()
        self._unsub_state = async_track_state_change_event(
            self.hass, [self.entity_id], self._handle_state_change
        )
        # The first refresh ran BEFORE the seed, so on a fresh install (recorder
        # not committed yet, no anchor) it computed an empty window: the breakdown
        # sensor read unknown until the next 60 s poll. Recompute now that the open
        # visit is anchored (the seed's zero-second slice makes the live state show
        # at once). Before F-04 an attribute-only update happened to do this.
        self._debouncer.async_schedule_call()

    async def _async_recorder_commit(self) -> None:
        """Wait (bounded) until the recorder has committed the queued boot rows.

        It batches writes (``commit_interval``, default 5 s), so a change seconds
        before HA started may not be queryable yet. No recorder → nothing to wait
        for; a slow one (live migration) is not waited on past the bound — the
        live catch-up then covers the final state.
        """
        from homeassistant.components.recorder import get_instance

        try:
            instance = get_instance(self.hass)
        except KeyError:
            return
        try:
            async with asyncio.timeout(_RECORDER_COMMIT_WAIT):
                await instance.async_block_till_done()
        except TimeoutError:
            _LOGGER.debug(
                "Entity State Tracker: %s recorder commit not seen within %ss",
                self.entity_id,
                _RECORDER_COMMIT_WAIT,
            )

    async def _async_replay_recorder_gap(self) -> None:
        """Fold the entity's recorded changes since the stored anchor (restart).

        The anchor (``last_state`` @ ``last_changed_ts``) is the open visit. While
        HA was down or booting the entity can leave that state and come back
        (``on`` → ``unavailable`` → ``on``): comparing only the state at start sees
        no change, so the whole span would be booked to the stale state. The
        recorder has the rows — replay each real change after the anchor through
        :meth:`_apply_transition` (counts, ``_seen``, ``min_state_duration``, the
        split at local midnights), exactly as the live handler would have. A
        trailing ``unavailable`` row (HA's shutdown marker) is replayed like any
        row: the gap it opens is ``unavailable``, exactly as every recorder-built
        slice and backfilled day books it, so ledger and recorder agree.
        Rows are read from the anchor on, so the
        head baked up to ``_head_end`` is never re-read. Recorder off → no-op; a
        recorder lagging behind the live state is caught up by
        :meth:`_reconcile_live_state`.
        """
        ledger = self._ledger
        anchor = _parse_ts(ledger.last_changed_ts) if ledger else None
        now = dt_util.utcnow()
        if ledger is None or ledger.last_state is None or anchor is None:
            return
        if anchor >= now:
            return
        rows = await query_recorder(self.hass, self.entity_id, anchor, now)
        if not rows or self._shutdown_requested:
            return
        for row in rows:
            # The recorder's synthetic start-time row sits AT the anchor (it is the
            # open visit itself); only later rows are changes.
            when = row.last_changed
            name = row.state.lower()
            if when <= anchor or name == ledger.last_state:
                continue
            self._apply_transition(ledger, name, when)

    @callback
    def _reconcile_live_state(self) -> None:
        """Catch a restored ledger up with the state the entity is in NOW (F-03).

        The subscription only sees changes from here on, so a transition during
        downtime or boot never reaches ``_handle_state_change``. Without this the
        restored anchor stays on the stale state: the overlay then paints the
        stale state over the correct recorded rows, and the next live transition
        folds the whole gap into the stale state.

        Same state → untouched. Different → fold ``[stale ts, max(stale ts,
        live.last_changed))`` to the stale state and re-anchor at the live state,
        through :meth:`_apply_transition` (so ``_seen``/first-seen/stamps behave as
        for an event). No live state (entity absent) → today's behaviour. Changes
        between the stale anchor and ``live.last_changed`` were already folded
        from the recorder by :meth:`_async_replay_recorder_gap`; only what it
        had not committed yet is invisible here.
        """
        ledger = self._ledger
        live = self.hass.states.get(self.entity_id)
        if ledger is None or live is None or ledger.last_state is None:
            return
        name = live.state.lower()
        if name == ledger.last_state:
            return
        prev_ts = _parse_ts(ledger.last_changed_ts)
        now = live.last_changed if prev_ts is None else max(prev_ts, live.last_changed)
        self._apply_transition(ledger, name, now)

    @callback
    def _seed_open_visit(self) -> None:
        """Anchor the open visit from the live state when the ledger is fresh.

        On a fresh install the ledger carries no ``last_state`` — backfill only
        advances ``last_updated_day`` (§8), never seeds the open block. Without
        an anchor the first transition reads ``last_state is None`` and DROPS the
        time the entity held its state from start until that transition (H1).

        Seed ``last_state`` from HA's current state and anchor
        ``last_changed_ts`` at *now* (on a first-ever setup: at the instant today's
        head was backfilled up to, F-05): today's recent slice is reconstructed
        from the recorder, so anchoring there (not the state's older
        ``last_changed``) avoids double-counting recorder-covered time while still
        giving the first live fold a real start. Only seeds when unset — never
        clobbers a restored ledger. When the head had recorder rows it already set
        ``last_state`` to the state in force at its end, so this is skipped and
        :meth:`_reconcile_live_state` folds any change since.
        """
        ledger = self._ledger
        if ledger is None or ledger.last_state is not None:
            return
        state = self.hass.states.get(self.entity_id)
        if state is None:
            return
        ledger.last_state = state.state.lower()
        anchor = self._head_end or dt_util.utcnow()
        ledger.last_changed_ts = anchor.isoformat()
        self._dirty = True

    async def async_shutdown(self) -> None:
        """Flush the ledger and cancel subscriptions on unload."""
        await super().async_shutdown()
        if self._unsub_state is not None:
            self._unsub_state()
            self._unsub_state = None
        self._debouncer.async_shutdown()
        await self._async_flush()

    async def _async_flush_on_stop(self, _event: Event) -> None:
        """Flush the ledger to disk on Home Assistant stop (§8).

        Forced, not dirty-gated: HA's Store logs and swallows write failures, so an
        earlier failed write left ``_dirty`` False with the change only in memory.
        One unconditional save at stop retries it.
        """
        self._dirty = True
        await self._async_flush()

    async def _async_flush(self) -> None:
        """Persist the in-memory ledger if it has unsaved mutations."""
        if not self._dirty:
            return
        data = await self.store.load()
        # Clear the dirty flag BEFORE awaiting the save: store.save snapshots
        # data synchronously, so a fold that runs during the save's await
        # mutates the ledger in place and must re-dirty for the next flush.
        # Clearing after the await would wipe that re-dirty and silently drop
        # the mutation (high-churn entity during a flush). F2.
        self._dirty = False
        await self.store.save(data)

    # --- Live path --------------------------------------------------------

    @callback
    def _handle_state_change(self, event: Event) -> None:
        """Fold the previous state's elapsed time on each transition (§8)."""
        ledger = self._ledger
        if ledger is None:  # pragma: no cover - subscription starts after load
            return
        new_state = event.data.get("new_state")
        if new_state is None:
            return
        # Attribute-only update (HA fires state_changed for these too): the state
        # did not change, so there is no transition to fold. Folding anyway set
        # previous_state/last_exited to the CURRENT state and cost a recorder
        # query + full ledger save per update (F-04). The startup seed does not
        # come through here, so it is unaffected.
        old_state = event.data.get("old_state")
        if old_state is not None and old_state.state == new_state.state:
            return
        now = new_state.last_changed
        if now.tzinfo is None:  # pragma: no cover - HA always sets tz
            now = now.replace(tzinfo=dt.UTC)
        self._apply_transition(ledger, new_state.state.lower(), now)

    @callback
    def _apply_transition(
        self, ledger: TrackerLedger, new_name: str, now: dt.datetime
    ) -> None:
        """Fold the previous visit up to ``now`` and re-anchor at ``new_name``.

        The ONE transition path: the live event handler and the subscribe-time
        reconcile (:meth:`_reconcile_live_state`) both land here, so a state seen
        first at subscribe gets the same ``_seen`` / first-seen / stamp handling
        as one seen from an event.
        """

        # Fold the interval [last_changed_ts, now) spent in last_state into the
        # ledger, split at local midnights; count once on the start day (§4).
        prev_state = ledger.last_state
        prev_ts = _parse_ts(ledger.last_changed_ts)
        # ponytail: NO monotonic clamp on the live path. An NTP step-back makes
        # now < prev_ts: the reversed interval is dropped and the anchor regresses,
        # a bounded undercount that self-heals on the next forward transition. A
        # blanket clamp was tried and regressed smoke EC35 (PR #64), before the
        # subscribe-time reconcile existed; revisit it once EC35 is stable. The
        # reconcile path clamps for itself (max(prev_ts, live.last_changed)).
        now_iso = now.isoformat()
        if prev_state is not None and prev_ts is not None:
            self._fold_visit(ledger, prev_state, prev_ts, now)
            # The state we just left is now the "previous" state.
            self._previous_state = prev_state

        first_seen = new_name not in self._seen
        # Cap _seen so a unique-state-per-transition entity can't grow it (and
        # spam notifications) without bound — past the cap, stop tracking and
        # announcing new states; warn once (S4).
        if first_seen and len(self._seen) >= _SEEN_CAP:
            if not self._seen_cap_hit:
                self._seen_cap_hit = True
                _LOGGER.warning(
                    "Entity State Tracker: %s exceeded %d distinct states; "
                    "stopping new-state tracking to bound memory",
                    self.entity_id,
                    _SEEN_CAP,
                )
            first_seen = False
        else:
            self._seen.add(new_name)
        # Stamp entry of B and exit of A (§3) — but only for states the cap still
        # tracks (present in _seen). Stamping unconditionally would let the same
        # unique-state-per-transition entity _SEEN_CAP guards against grow these
        # persisted dicts without bound, defeating the cap. A state past the cap
        # is untracked here too; the very first observed state has no prior A, so
        # only its entry is recorded.
        # ponytail: no recorder-backfill for last_entered/exited — these are
        # best-effort from the first post-start transition, same class as the
        # §4 carry-forward heuristic. Days before the first live transition
        # carry no per-state entry/exit stamp.
        if new_name in self._seen:
            ledger.last_entered[new_name] = now_iso
        if prev_state is not None and prev_ts is not None and prev_state in self._seen:
            ledger.last_exited[prev_state] = now_iso
        ledger.last_state = new_name
        ledger.last_changed_ts = now_iso
        self._dirty = True

        if self.mode == MODE_ALL and first_seen:
            self._announce_new_state(new_name)

        # Coalesce the recompute; async_schedule_call is the callback-safe
        # (sync) Debouncer entry point — no untracked task per transition.
        self._debouncer.async_schedule_call()

    def _fold_visit(
        self,
        ledger: TrackerLedger,
        state: str,
        start: dt.datetime,
        end: dt.datetime,
    ) -> None:
        """Fold one visit's elapsed seconds into the daily buckets in-memory.

        Applies the same glitch rule as :func:`engine.accumulate_blocks` so a
        closed day written live matches one a recorder backfill would produce
        (§4, guards R6). A visit shorter than ``min_state_duration`` is a
        glitch: its whole duration merges into the PRECEDING surviving visit's
        state (no new ``count``); a leading glitch with no predecessor is
        dropped outright as unattributable. When ``min_state_duration == 0``
        every visit survives — the common case, unchanged from before.
        """
        segments = split_visit_across_days(start, end, self.tz)
        # Drop any segment on a day the backfill already baked wholesale
        # (``day <= last_updated_day``). If HA restarts mid-visit, ``last_changed_ts``
        # still points at the visit's real (pre-restart) start, so this fold spans
        # local days the post-restart backfill already recomputed via
        # ``replace_day`` — folding them again would ADD the pre-midnight seconds a
        # second time, pushing a closed day's Σsecs past 86400 (the bucket-seam
        # over-count L4 warns about). The backfill owns those days; the fold owns
        # only days strictly after ``last_updated_day``.
        true_start_day = segments[0][0] if segments else None
        last_baked = ledger.last_updated_day
        if last_baked is not None:
            segments = [(day, secs) for day, secs in segments if day > last_baked]
        if not segments:
            return
        # If the visit's true start day was dropped as already-backfilled, the
        # surviving head is a continuation the backfill already counted — carry
        # its seconds but open no new count on this day.
        head_is_continuation = segments[0][0] != true_start_day
        total_secs = sum(secs for _, secs in segments)

        if self.min_state_duration > 0 and total_secs < self.min_state_duration:
            # Glitch: re-attribute its time to the preceding surviving visit's
            # state, in that visit's start-day bucket; never opens a new count.
            # ponytail: if a restart truncated this visit to a sub-threshold tail
            # (start day dropped as backfilled), _last_fold may be a stale
            # pre-restart predecessor whose prev_day has since been pruned — the
            # setdefault below then resurrects a pruned bucket for one tick. It is
            # re-pruned next pass and never summed into any frame (pruned days lie
            # outside every window), so output is unchanged; unreachable at the
            # min_state_duration=0 default. The real guard (if it ever matters) is
            # `if prev_day in ledger.daily:` around the write — do NOT bother
            # resurrecting a dead bucket. (A load-time _last_fold reset is a no-op:
            # a reload already rebuilds the coordinator with _last_fold=None.)
            if self._last_fold is not None:
                prev_state, prev_day = self._last_fold
                bucket = ledger.daily.setdefault(prev_day, {})
                # F-13: the predecessor may itself have been capped out.
                if prev_state in bucket or len(bucket) < LEDGER_DAY_STATE_CAP:
                    row = bucket.setdefault(prev_state, {"secs": 0.0, "count": 0})
                    row["secs"] = float(row["secs"]) + total_secs
            # else: leading glitch, unattributable — drop.
            return

        start_day = segments[0][0]
        # A surviving visit whose state matches the preceding surviving visit
        # (they can only be adjacent because a glitch was absorbed between them)
        # coalesces into ONE visit — extend secs, no second count (matches the
        # engine's post-glitch same-state merge).
        coalesce = self._last_fold is not None and self._last_fold[0] == state
        for i, (day_iso, secs) in enumerate(segments):
            day_bucket = ledger.daily.setdefault(day_iso, {})
            if state not in day_bucket and len(day_bucket) >= LEDGER_DAY_STATE_CAP:
                continue  # F-13: day full of distinct states — time unaccounted
            row = day_bucket.setdefault(state, {"secs": 0.0, "count": 0})
            row["secs"] = float(row["secs"]) + secs
            # Count the visit once, on the day it began (§4) — unless this
            # visit coalesces into the preceding same-state visit, or its true
            # start day was already backfilled (head is a continuation).
            if i == 0 and not coalesce and not head_is_continuation:
                row["count"] = int(row["count"]) + 1
        # The predecessor for the next glitch is this visit's start-day bucket
        # (or the coalesced original, whose day we keep).
        self._last_fold = self._last_fold if coalesce else (state, start_day)

    def _ledger_seen_states(self, ledger: TrackerLedger) -> set[str]:
        """Return every state name the ledger currently records (pre-prune seed).

        Used once at first-refresh/reset to seed the durable :attr:`_seen` set.
        After that, :attr:`_seen` is the authority — it survives prune, whereas
        re-deriving from ``ledger.daily`` here would shrink as buckets age out.
        """
        seen: set[str] = set()
        for day_bucket in ledger.daily.values():
            seen.update(k.lower() for k in day_bucket)
        if ledger.last_state is not None:
            seen.add(ledger.last_state)
        return seen

    @callback
    def _announce_new_state(self, state: str) -> None:
        """Log + fire the event for a new state (§2).

        Fires the ``entity_state_tracker_new_state`` event so automations can
        react; deliberately does NOT raise a persistent notification (user
        decision — event-only, no HA notification clutter). Build a notification
        in an automation off the event if you want one.
        """
        _LOGGER.info("Entity State Tracker: %s saw new state %r", self.entity_id, state)
        self.hass.bus.async_fire(
            EVENT_NEW_STATE,
            {
                "entry_id": self._entry_id,
                "entity_id": self.entity_id,
                "state": state,
            },
        )

    def _frame_edges(
        self,
        frame_key: str,
        prior: FrameResult | None,
        result: FrameResult,
        *,
        window_settled: bool = True,
    ) -> list[tuple[str, dict[str, Any]]]:
        """Return the ``(event, payload)`` edges backing the named triggers (§6).

        Pure: nothing is fired here. ``_async_update_data`` collects every
        frame's edges and fires them only after the whole tick has computed and
        pruned, so a tick that fails midway re-fires nothing (P-04).

        Invariant A: ``prior is None`` means this frame had no value last tick
        (first refresh — ``self.data`` was None — or a frame enabled mid-session),
        so no edge exists yet; suppress. This prevents a spurious edge on startup
        and when a new frame comes online.

        Invariant D (calendar-frame edge guard): suppress a calendar-frame edge
        when EITHER (a) the frame's window has not yet aged ``DOMINANT_SETTLE`` past
        its own reset, OR (b) ``prior`` and ``result`` describe DIFFERENT windows
        (``window_start`` moved). The two cover distinct phantom modes and are both
        required — neither subsumes the other:

        (a) FRESH-WINDOW NOISE (open frames: ``today``/``week``/``month``/``year``).
        A frame rolls its lower bound at a local boundary — ``today`` at midnight,
        ``week`` at Monday, ``month`` at the 1st, ``year`` at Jan 1 — and for the
        first poll(s) after that reset the window is only seconds wide, so whatever
        state the entity sits in at the boundary trivially "dominates" a near-empty
        window. That is the first sample, not a real dominant: hysteresis cannot
        damp it (its margin is a percent of a tiny ``window_seconds``), and which
        state leads is decided by sub-second refresh-vs-transition timing —
        non-deterministic. If the reset tick captures a transient loser (e.g. a
        camera briefly ``off`` at 00:00 after a wifi blip) and the true leader
        overtakes a LATER same-window tick, that later edge (same ``window_start``,
        so (b) alone would miss it) would fire a phantom. ``window_settled`` is
        ``(now - start_utc) >= DOMINANT_SETTLE`` from the call site's aware-UTC
        bounds — per-frame-relative (each frame's own first ``DOMINANT_SETTLE``
        after ITS reset) and tz-agnostic (holds when local midnight is not 00:00Z).

        (b) DISJOINT-WINDOW ROLL (closed frames: ``yesterday``/``last_week``/
        ``last_month`` — and the reset tick of open frames too). A closed frame's
        freshly-rolled window is a COMPLETE, OLD period (age ≫ settle, so (a) alone
        passes it through), but ``prior`` describes the PREVIOUS period and
        ``result`` the new one — disjoint windows whose dominants are unrelated.
        Comparing them (e.g. ``yesterday`` rolling from a day whose dominant was
        ``off`` to one whose dominant was ``on``) would fire a phantom
        ``dominant_changed``/compliance flip for an entity that never changed state.
        The ``window_start`` delta catches this for every calendar frame at its
        roll. Rolling frames (``24h``/``7d``/``30d``/``365d``) never enter this
        branch — their start slides every tick but never resets to a disjoint
        window, so their dominant is continuous and real flips must fire.

        The caller compares against the last SETTLED result (``_edge_prior``), never
        a fresh-window one, so the phantom cannot be re-created by the NEXT tick.

        Tradeoff (mode (a) only): a GENUINE flip within the first couple of polls of
        a fresh open-frame window is delayed — the first settled tick only
        establishes the baseline, so it fires from the next tick if still crossed —
        or suppressed if it was a startup transient. The correct bias: a window's
        dominant is not meaningful seconds after it opens.
        """
        edges: list[tuple[str, dict[str, Any]]] = []
        if prior is None:
            return edges

        if frame_key in _CALENDAR_EDGE_FRAMES and (
            not window_settled or prior.window_start != result.window_start
        ):
            return edges

        # Invariant B: dominant edge only between two real state names. ``dominant``
        # is None at count==0; firing into/out of None is not a meaningful flip.
        # (Hysteresis already lives in compute_frame's _pick_dominant, so a flip
        # here is already debounced — do not add another.)
        # Gated to all-states mode: ``dominant`` is only surfaced as an entity (the
        # BreakdownSensor) in all-states mode, so a dominant_changed trigger is only
        # meaningful there. In specific mode the user has no dominant entity and the
        # max-duration state may be an untracked one — don't fire a trigger for a
        # value the tracker never exposes.
        if (
            self.mode == MODE_ALL
            and result.dominant is not None
            and prior.dominant is not None
            and prior.dominant != result.dominant
        ):
            edges.append(
                (
                    EVENT_DOMINANT_CHANGED,
                    {
                        "entry_id": self._entry_id,
                        "entity_id": self.entity_id,
                        "frame": frame_key,
                        "dominant": result.dominant,
                        "previous_dominant": prior.dominant,
                        "dominant_pct": result.breakdown_pct.get(result.dominant),
                    },
                )
            )

        # Invariant C: compliance edge only between two known (non-None) verdicts.
        # frame_compliant returns None for "unknown" (threshold cleared / N/A
        # window), which is deliberately NOT an edge. Shared with the binary
        # sensor's is_on so trigger and sensor can never disagree.
        threshold = self.target_threshold
        was = frame_compliant(prior, threshold)
        now_compliant = frame_compliant(result, threshold)
        if was is not None and now_compliant is not None and was != now_compliant:
            edges.append(
                (
                    EVENT_COMPLIANT_ON if now_compliant else EVENT_COMPLIANT_OFF,
                    {
                        "entry_id": self._entry_id,
                        "entity_id": self.entity_id,
                        "frame": frame_key,
                        "compliant": now_compliant,
                        "compliance_percent": result.compliance_percent,
                        "threshold": threshold,
                    },
                )
            )
        return edges

    # --- Backfill ---------------------------------------------------------

    @callback
    def _reconcile_min_state_duration(self, ledger: TrackerLedger) -> None:
        """Re-backfill closed days when the glitch threshold changed (H1).

        Closed-day daily buckets are baked with the ``min_state_duration`` in
        force when they were folded/backfilled. An OptionsFlow edit that changes
        ``min_state_duration`` reloads the entry, but the change would otherwise
        apply ONLY to future folds and the open-day recompute — leaving the
        closed days (which every 7d/30d/month/year frame sums) built with the OLD
        threshold, silently mixing old- and new-threshold buckets.

        Fix: persist the threshold each ledger was built with
        (``built_min_state_duration``) and, on setup/reload, compare it to the
        configured value. When they differ, the closed-day buckets are stale, so
        clear ``ledger.daily`` and reset ``last_updated_day`` to ``None`` — the
        subsequent :meth:`_async_backfill` then rebuilds every closed day within
        recorder retention using the NEW threshold. Days older than recorder
        retention cannot be rebuilt (the ledger stores whole-day sums, not the
        intra-day timeline) — that granularity limit is documented and accepted;
        those far-back frames simply refill over time as new days close.

        A fresh or legacy (pre-field) ledger carries ``built is None``: we seed it
        to the current value WITHOUT wiping, so the field-introducing upgrade
        never discards a user's existing history — only a genuine subsequent
        change triggers a rebuild.
        """
        built = ledger.built_min_state_duration
        if built is not None and built != self.min_state_duration:
            _LOGGER.info(
                "Entity State Tracker: %s min_state_duration changed %s→%s; "
                "clearing closed-day buckets to re-backfill from the recorder "
                "with the new glitch threshold (days older than recorder "
                "retention rebuild from whole-day sums as they age in)",
                self.entity_id,
                built,
                self.min_state_duration,
            )
            ledger.daily.clear()
            ledger.last_updated_day = None
            # The open-visit anchor was measured under the old threshold's fold
            # semantics; drop the last_fold predecessor so the first post-reset
            # fold starts clean (no stale glitch-merge target).
            self._last_fold = None
        ledger.built_min_state_duration = self.min_state_duration
        self._dirty = True

    @callback
    def _heal_config_states(self) -> None:
        """Rewrite stored config states that drifted from the real recorded ones.

        A tracker configured with a separator/case variant of a real state (the
        reported ``city_centre`` vs recorded ``city centre``) matches
        at read time via the runtime canonical fold, but the STORED config stays
        wrong. This one-shot heal snaps each stored ``CONF_STATES``/``CONF_TARGET``
        value to the real recorded state name (from the ledger's buckets, which
        hold exactly what the entity emitted) and persists the corrected config.

        Safety:

        * Only an UNAMBIGUOUS match heals — a value that resolves to exactly one
          real recorded state. An unmatched value is left as-is (the entity may
          not have emitted it yet; the runtime fold still covers it, and a later
          boot re-snaps once it appears).
        * Only a drift of the SAME state heals (G-09): a target another config
          value already names is left alone (``on_hold`` + ``on hold``), and so is
          ``home``/``not_home`` on a person/device tracker, a real state of its own
          that may simply not be recorded yet.
        * In-memory ``self.tracked_states``/``self.target_states`` are updated for
          THIS boot so the current session uses the healed values immediately,
          independent of the entry rewrite's reload.
        * The entry is rewritten ONLY when a value actually changed, so a clean
          config never dirties the entry (which would reload-loop every boot).
        """
        # Real recorded state names (lowercased, real separators) the entity has
        # emitted — the snap targets. self._seen was seeded from the ledger above.
        real_states = sorted(self._seen)
        if not real_states:
            return
        # States the source can report without having done so yet: never snap one
        # of these onto a fold-equal sibling (``not_home`` onto a zone "Not home").
        # ponytail: only the zone domains' built-ins; an enum's `options` would be
        # the next source if another domain shows the same collision.
        intrinsic = (
            {STATE_HOME, STATE_NOT_HOME}
            if self.entity_id.split(".")[0] in ("person", "device_tracker")
            else set()
        )

        def _snap(values: list[str] | None) -> tuple[list[str] | None, bool]:
            if not values:
                return values, False
            out: list[str] = []
            changed = False
            for i, v in enumerate(values):
                real = match_state(v, real_states)
                # Heal only a drift of the SAME state: skip a target another config
                # value already names, and a value that is a state of its own (G-09).
                claimed = {o.strip().lower() for j, o in enumerate(values) if j != i}
                if (
                    real is not None
                    and real != v
                    and real not in claimed
                    and v.strip().lower() not in intrinsic
                ):
                    changed = True
                    out.append(real)
                else:
                    out.append(v)
            # Dedup in case two config variants snapped to the same real state.
            deduped = list(dict.fromkeys(out))
            return deduped, changed or len(deduped) != len(values)

        new_tracked, tracked_changed = _snap(self.tracked_states)
        new_target, target_changed = _snap(self.target_states)
        if not (tracked_changed or target_changed):
            return

        # Mirror into this boot's in-memory config so the current session uses the
        # healed values right away (the entry reload below is async/deferred).
        self.tracked_states = new_tracked
        self.target_states = new_target

        # Persist: rewrite the entry's stored states so the fix is permanent. The
        # stored config is entry.data (the create-flow sink); options may also
        # carry CONF_STATES/CONF_TARGET (options-flow edits) — rewrite both where
        # present so the merged {**data, **options} the coordinator reads is clean.
        new_data = dict(self.entry.data)
        new_options = dict(self.entry.options)
        for store in (new_data, new_options):
            if CONF_STATES in store and new_tracked is not None:
                store[CONF_STATES] = new_tracked
            if CONF_TARGET in store and new_target is not None:
                store[CONF_TARGET] = new_target
        _LOGGER.info(
            "Entity State Tracker: healing config states for %s to match recorded "
            "names (tracked=%s, target=%s)",
            self.entity_id,
            new_tracked,
            new_target,
        )
        self.hass.config_entries.async_update_entry(
            self.entry, data=new_data, options=new_options
        )

    async def _async_backfill(self) -> None:
        """Recompute closed days since ``last_updated_day`` from the recorder (§8).

        Each recomputed closed day is written wholesale (replace-not-add, R8);
        ``last_updated_day`` advances only after the flush succeeds, so a crash
        mid-backfill re-runs the same days rather than double-counting them.
        """
        ledger = self._ledger
        if ledger is None:  # pragma: no cover
            return
        now = dt_util.utcnow()
        today_local = now.astimezone(self.tz).date()
        # Backfill from the day after the last fully-recorded day, else from the
        # oldest queryable point (prune cutoff) so a first run seeds recent days.
        last_day = _parse_day(ledger.last_updated_day)
        # Bake today's head when nothing live has ever been folded into today
        # (never seeded: ``last_state`` is None — also true on a setup retry after
        # a mid-backfill failure) or when the whole ledger is being rebuilt (no
        # watermark: a first run, or a min_state_duration rebuild whose
        # ``daily.clear()`` also wiped today's bucket).
        bake_head = ledger.last_state is None or last_day is None
        start_day = (
            last_day + dt.timedelta(days=1)
            if last_day is not None
            else dt.date.fromisoformat(
                prune_cutoff_iso(self.enabled_frames, now, self.tz)
            )
        )

        day = start_day
        while day < today_local:
            day_start = dt.datetime.combine(day, dt.time(), tzinfo=self.tz)
            day_end = day_start + dt.timedelta(days=1)
            states = await query_recorder(
                self.hass,
                self.entity_id,
                day_start.astimezone(dt.UTC),
                day_end.astimezone(dt.UTC),
            )
            if states is None:
                # Recorder off: no backfill possible (§9). Stop; live-only path
                # will take over in _async_update_data.
                return
            blocks = accumulate_blocks(
                states,
                day_start.astimezone(dt.UTC),
                day_end.astimezone(dt.UTC),
                self.min_state_duration,
                now,
            )
            day_iso = day.isoformat()
            # A day with no recorded activity yields no buckets — skip the
            # wholesale write so backfill never pollutes the ledger with empty
            # day dicts (they'd distort prune/coverage and defeat the no-op
            # fold invariant). The marker still advances so the day counts as
            # backfilled.
            # One save per day: the marker rides in the same write as the day.
            if blocks:
                await self.store.replace_day(
                    self._entry_id, day_iso, blocks, last_updated_day=day_iso
                )
            else:
                await self.store.set_meta(self._entry_id, last_updated_day=day_iso)
            day += dt.timedelta(days=1)

        if bake_head:
            await self._async_backfill_today_head()

    async def _async_backfill_today_head(self) -> None:
        """Bake today's head ``[local midnight, now)`` into today's bucket (F-05).

        Backfill stops before today and the open-visit seed anchors at now, so
        without this the install day's closed bucket holds only live folds from
        install on, and ``yesterday``/``week``/``month`` read short with no gap
        flag once the day closes. A ``min_state_duration`` rebuild needs it too:
        its ``daily.clear()`` wiped today's bucket along with the closed days. The
        bucket is written WITHOUT advancing ``last_updated_day`` (live folds own
        days after it).

        The open visit is then re-anchored on what the recorder says was in force
        at the head's end (``last_state`` = the head's last state, anchor = that
        instant), so head and live folds never overlap and the first live fold
        continues the head's last visit (no second count). The live state, if it
        has since changed, is caught up by :meth:`_reconcile_live_state`, which
        folds ``[head end, live.last_changed)`` to the right state.
        """
        ledger = self._ledger
        now = dt_util.utcnow()
        day_start = dt.datetime.combine(
            now.astimezone(self.tz).date(), dt.time(), tzinfo=self.tz
        ).astimezone(dt.UTC)
        states = await query_recorder(self.hass, self.entity_id, day_start, now)
        if states is None:  # recorder off — nothing to bake (§9)
            return
        blocks = accumulate_blocks(states, day_start, now, self.min_state_duration, now)
        if blocks:
            day_iso = now.astimezone(self.tz).date().isoformat()
            await self.store.replace_day(self._entry_id, day_iso, blocks)
            tail = states[-1].state.lower()
            ledger.last_state = tail
            ledger.last_changed_ts = now.isoformat()
            self._last_fold = (tail, day_iso)
            self._dirty = True
        self._head_end = now

    # --- Frame computation ------------------------------------------------

    async def _async_update_data(self) -> TrackerData:
        """Compute every enabled frame from ledger + recorder (§4)."""
        ledger = self._ledger
        if ledger is None:  # pragma: no cover - first_refresh sets it
            ledger = await self.store.get_or_create_tracker(
                self._entry_id,
                self.entity_id,
                self.mode,
                self.tracked_states,
                self.target_states,
            )
            self._ledger = ledger

        now = dt_util.utcnow()
        today_midnight_utc = dt.datetime.combine(
            now.astimezone(self.tz).date(), dt.time(), tzinfo=self.tz
        ).astimezone(dt.UTC)
        data_start_iso = min(ledger.daily) if ledger.daily else None
        self.known_states = self._seen | self._ledger_seen_states(ledger)

        # ONE recorder query per tick (P2). Every open frame's recent portion is
        # a sub-window of the widest span we need: the today-slice
        # [today_midnight, now) for calendar frames, and [recorder_floor, now)
        # for each rolling frame (24h/7d), where recorder_floor is the later of
        # the window start and recorder retention. Fetch the earliest of those
        # starts once; accumulate_blocks (pure, clamps to any start) then derives
        # each sub-window from the same states list. Rolling frames start MID-DAY
        # so their recent portion MUST come from the recorder's real intra-day
        # timeline, not a whole-day ledger bucket — that, plus the ledger seam at
        # recorder_floor's local day, removes the oldest-partial-day over-count.
        rolling = [f for f in self.enabled_frames if is_rolling_frame(f)]
        floors = self._rolling_floors(rolling, now)
        query_start = min([today_midnight_utc, *floors.values()])
        try:
            states = await self._window_states(ledger, query_start, now)
        except (HomeAssistantError, OSError, SQLAlchemyError) as err:
            # A transient recorder error (database locked by the nightly purge,
            # a busy disk) must not strand every entity of the tracker for a
            # tick: keep the last good values for a few polls. A persistent
            # failure still raises, so the entities go unavailable and show it.
            self._recorder_fail_streak += 1
            if (
                self.data is None
                or self._recorder_fail_streak > RECORDER_FAIL_TOLERANCE
            ):
                raise
            if self._recorder_fail_streak == 1:
                _LOGGER.warning(
                    "Entity State Tracker: %s recorder query failed, keeping the "
                    "last values: %s",
                    self.entity_id,
                    err,
                )
            return self.data
        self._recorder_fail_streak = 0
        if self._shutdown_requested:
            # Unloaded (e.g. an options reload) while the query was in flight: a
            # new coordinator now owns the ledger file. Firing edges, raising
            # issues or flushing this stale ledger over it would be wrong (F-37).
            return self.data

        def _blocks(start_utc: dt.datetime) -> dict[str, dict[str, float]]:
            """Accumulate [start_utc, now) from the shared states list."""
            if states is None:  # recorder off — live-meta fallback (§9)
                return self._live_today_blocks(ledger, start_utc, now, now)
            return accumulate_blocks(
                states, start_utc, now, self.min_state_duration, now
            )

        today_blocks = _blocks(today_midnight_utc)

        frames: dict[str, Any] = {}
        prior = self.data.frames if self.data is not None else {}
        # Edges are COLLECTED here and fired only once the whole tick has computed
        # and pruned (P-04); the settled baseline is committed at the same point.
        edges: list[tuple[str, dict[str, Any]]] = []
        settled: dict[str, FrameResult] = {}
        for frame_key in self.enabled_frames:
            start_utc, end_utc = resolve_frame_bounds(frame_key, now, self.tz)
            window_settled = (now - start_utc) >= DOMINANT_SETTLE
            window_id = start_utc.astimezone(self.tz).isoformat()
            calendar = frame_key in _CALENDAR_EDGE_FRAMES
            ledger_upper_local_day: str | None = None
            if is_rolling_frame(frame_key) and states is not None:
                # Recorder covers [recorder_floor, now) at real seconds; the
                # ledger fills only WHOLE days strictly below recorder_floor's
                # local day (passed as ledger_upper_local_day) — seam, no
                # over-count, no double-count.
                floor = floors[frame_key]
                recent_blocks = _blocks(floor)
                ledger_upper_local_day = floor.astimezone(self.tz).date().isoformat()
            else:
                # Calendar frames, and rolling frames when the recorder is off:
                # reuse the shared today-slice for windows that reach today (the
                # recorder-off rolling fallback degrades to ledger whole-days +
                # the live open block, the pre-existing safe path, §9); a closed
                # frame's recent window is empty.
                recent_blocks = today_blocks if today_midnight_utc < end_utc else {}

            prior_dominant = prior[frame_key].dominant if frame_key in prior else None
            incumbent_window = (
                prior[frame_key].window_start if frame_key in prior else None
            )
            # First tick after a restart/reload: self.data is None, so there is no
            # in-memory prior. Re-seed the hysteresis incumbent from the persisted
            # ledger so a near-tie dominant that _pick_dominant had pinned does not
            # silently flip to the raw leader across the restart boundary (R10).
            if frame_key not in prior:
                prior_dominant = ledger.last_dominant.get(frame_key)
                incumbent_window = ledger.last_dominant_window.get(frame_key)
            # A calendar frame that has rolled to a new window (yesterday, a new
            # week/month/day) is a DISJOINT period: the previous period's dominant
            # is not an incumbent to defend, and carrying it made a near-tie report
            # the old loser as this period's dominant (F-22). Rolling frames slide
            # continuously, so their incumbent always carries. A persisted dominant
            # with no recorded window (legacy store) is treated as stale once.
            if calendar and incumbent_window != window_id:
                prior_dominant = None
            try:
                result = compute_frame(
                    frame_key,
                    now,
                    self.tz,
                    recent_blocks,
                    ledger.daily,
                    data_start_iso,
                    mode=self.mode,
                    tracked_states=self.tracked_states,
                    target_states=self.target_states,
                    known_states=self.known_states,
                    prior_dominant=prior_dominant,
                    ledger_upper_local_day=ledger_upper_local_day,
                    ledger_last_updated_day=ledger.last_updated_day,
                    open_state=ledger.last_state,
                    open_ts=_parse_ts(ledger.last_changed_ts),
                )
            except (ValueError, ArithmeticError, LookupError) as err:
                # Isolate a single frame's DATA anomaly: the frames dict is shared
                # entry-wide, so a propagating error would flip
                # last_update_success=False and strand EVERY sensor. Keep this
                # frame's prior value (last good) so it doesn't flicker on a
                # transient blip. Narrow catch — a programming error of another
                # kind still propagates and fails the tick visibly.
                streak = self._frame_fail_streak.get(frame_key, 0) + 1
                self._frame_fail_streak[frame_key] = streak
                _LOGGER.warning(
                    "Entity State Tracker: frame %r failed for %s (%d in a row): %s",
                    frame_key,
                    self.entity_id,
                    streak,
                    err,
                )
                # A PERSISTENT failure must surface, not hide behind a stale value.
                if streak >= FRAME_FAIL_ESCALATE:
                    self._raise_frame_fail_issue(frame_key, streak)
                if frame_key in prior:
                    frames[frame_key] = prior[frame_key]
                continue
            # Success: clear any failure streak + its Repair issue for this frame.
            self._clear_frame_fail(frame_key)
            self._warn_overflow(frame_key, result)
            frames[frame_key] = result
            # Persist the reported dominant so hysteresis survives a restart (R10).
            # Only a real state name is a valid incumbent; a None dominant (count 0)
            # clears any stale entry so the next boot does not resurrect it.
            if result.dominant is not None:
                # Calendar frames also persist WHICH window the incumbent belongs
                # to, so a restart across a roll doesn't seed a stale period (F-22).
                window = window_id if calendar else None
                if (
                    ledger.last_dominant.get(frame_key) != result.dominant
                    or ledger.last_dominant_window.get(frame_key) != window
                ):
                    ledger.last_dominant[frame_key] = result.dominant
                    if window is None:
                        ledger.last_dominant_window.pop(frame_key, None)
                    else:
                        ledger.last_dominant_window[frame_key] = window
                    self._dirty = True
            elif frame_key in ledger.last_dominant:
                del ledger.last_dominant[frame_key]
                ledger.last_dominant_window.pop(frame_key, None)
                self._dirty = True
            edges.extend(
                self._frame_edges(
                    frame_key,
                    self._edge_prior.get(frame_key),
                    result,
                    window_settled=window_settled,
                )
            )
            if window_settled:
                settled[frame_key] = result

        # A frame dropped from enabled_frames (toggled off / default narrowed)
        # is never revisited by the loop above, so a Repair issue it raised while
        # failing would strand forever. Clear frame-fail state for any frame no
        # longer enabled.
        for stale in [
            f for f in self._frame_fail_streak if f not in self.enabled_frames
        ]:
            self._clear_frame_fail(stale)

        # Drop persisted dominant incumbents for frames no longer enabled, so a
        # frame toggled off (then later back on) does not resurrect a stale
        # pre-disable dominant as its hysteresis seed.
        for stale in [f for f in ledger.last_dominant if f not in self.enabled_frames]:
            del ledger.last_dominant[stale]
            ledger.last_dominant_window.pop(stale, None)
            self._dirty = True

        # Prune stale buckets IN-MEMORY and let the single flush persist (one
        # disk write, not prune's own save + flush — P4). Disk is best-effort:
        # the in-memory ledger is truth (§8), so a failed write must NOT discard
        # the frames we just computed (S9) — log and carry on.
        try:
            self._prune_ledger(
                ledger, prune_cutoff_iso(self.enabled_frames, now, self.tz)
            )
            await self._async_flush()
        except (OSError, HomeAssistantError) as err:
            _LOGGER.warning(
                "Entity State Tracker: ledger persist failed for %s (kept in memory): %s",
                self.entity_id,
                err,
            )

        # The tick has computed every frame and pruned: commit the settled
        # baseline and fire the collected edges. Deliberately independent of the
        # flush — a failing disk must not silence automations — and deliberately
        # AFTER everything that can raise, so a tick that fails midway fires
        # nothing and the next successful tick fires each edge exactly once (P-04).
        self._edge_prior.update(settled)
        for event, payload in edges:
            self.hass.bus.async_fire(event, payload)

        return TrackerData(
            frames=frames,
            last_state=ledger.last_state,
            previous_state=self._previous_state,
            # Flat {state: iso_ts} snapshots from the ledger — tracker-global,
            # so every frame's sensor exposes the same dicts (§3). Copied so a
            # later live fold can't mutate the emitted TrackerData in place.
            last_entered=dict(ledger.last_entered),
            last_exited=dict(ledger.last_exited),
        )

    async def _window_states(
        self,
        ledger: TrackerLedger,
        start_utc: dt.datetime,
        now: dt.datetime,
    ) -> list[State] | None:
        """Recorder states for ``[start_utc, now)``, overlaid with the open visit.

        Returns the normalised states list the tick's frames all accumulate from
        (one query per tick, P2), or ``None`` when the recorder is off (§9) so
        the caller falls back to the live-meta block. ``_overlay_open_visit``
        clamps its cutoff at ``max(open_ts, start_utc)`` so it is correct for ANY
        start_utc — a mid-day rolling recorder_floor as well as today-midnight.
        """
        states = await query_recorder(self.hass, self.entity_id, start_utc, now)
        if states is None:
            self._raise_recorder_off_issue()
            return None
        self._clear_recorder_off_issue()
        return self._overlay_open_visit(states, ledger, start_utc, now)

    @property
    def tz(self) -> dt.tzinfo:
        """HA's CURRENT configured zone, read live so a runtime change applies (F-39).

        ``get_time_zone`` is cached per name, so this is a dict hit per call.
        """
        return (
            dt_util.get_time_zone(self.hass.config.time_zone)
            or dt_util.DEFAULT_TIME_ZONE
        )

    def _rolling_floors(
        self,
        rolling: list[str],
        now: dt.datetime,
    ) -> dict[str, dt.datetime]:
        """Recorder-floor per rolling frame: ``max(window_start, retention)``.

        The recorder purges rows older than ``now − keep_days`` (recorder core:
        ``purge_before = utcnow() - timedelta(days=self.keep_days)``), so the
        recorder can only be trusted from ``retention_start`` forward. The floor
        is therefore the later of the frame's window start and retention_start:

        * Common case (retention ≥ window, HA default keep_days=10 ≥ 7d):
          floor = window_start → the recorder covers the ENTIRE rolling window
          at real seconds (partial oldest day included exactly), ledger adds
          nothing.
        * Edge case (keep_days < window): floor = the first local midnight at or
          after retention_start → the recorder covers ``[floor, now)``; the
          purged head falls to the ledger as WHOLE local days below the floor's
          day, which now INCLUDES the retention_start day (F-02). The only
          unavoidable loss is the window's own far-edge partial day (daily-sum
          buckets carry no intra-day timeline).

        Detection is defensive: recorder off / no ``keep_days`` → retention_start
        = now (recorder covers nothing → ledger-only whole days, the pre-existing
        safe path), logged once.
        """
        if not rolling:
            return {}
        retention_start = self._recorder_retention_start(now)
        floors: dict[str, dt.datetime] = {}
        for frame_key in rolling:
            start_utc, _ = resolve_frame_bounds(frame_key, now, self.tz)
            floor = max(start_utc, retention_start)
            if (
                retention_start > start_utc
                and retention_start.astimezone(self.tz).date()
                > start_utc.astimezone(self.tz).date()
            ):
                # Retention-limited: the ledger can only add WHOLE days strictly
                # below the floor's day, so a mid-day floor left the floor day's
                # head [midnight, floor) in nobody's hands (F-02). Snap UP to the
                # next local midnight so the ledger owns that whole day and the
                # recorder owns [midnight, now). Skipped when the floor day is the
                # window's own far-edge day (the ledger can't supply it) or the
                # midnight is still in the future (DST 25h day).
                snapped = next_local_midnight(retention_start, self.tz)
                if snapped <= now:
                    floor = snapped
            floors[frame_key] = floor
        return floors

    def _recorder_retention_start(self, now: dt.datetime) -> dt.datetime:
        """Earliest instant the recorder still retains, from its ``keep_days``.

        Defensive: if the recorder is off or exposes no ``keep_days``, return
        ``now`` (recorder covers nothing → recorder_floor = now → the rolling
        frame falls back to ledger-only whole days) and log once. Verified
        against HA core: ``get_instance(hass)`` returns the ``Recorder`` whose
        ``keep_days`` attribute drives ``purge_before``.
        """
        from homeassistant.components.recorder import get_instance

        try:
            instance = get_instance(self.hass)
        except KeyError:
            # Recorder not set up: get_instance raises rather than returning
            # None (its lru_cache reads hass.data[DATA_INSTANCE] directly).
            instance = None
        keep_days = getattr(instance, "keep_days", None) if instance else None
        if not keep_days:
            if not self._retention_warned:
                self._retention_warned = True
                _LOGGER.warning(
                    "Entity State Tracker: recorder retention (keep_days) "
                    "unavailable for %s; rolling frames fall back to whole-day "
                    "ledger granularity",
                    self.entity_id,
                )
            return now
        return now - dt.timedelta(days=keep_days)

    @callback
    def _overlay_open_visit(
        self,
        states: list[State],
        ledger: TrackerLedger,
        start_utc: dt.datetime,
        now: dt.datetime,
    ) -> list[State]:
        """Ensure the states list ends with the ledger's open visit.

        The recorder commits on an interval (~5s), so the just-entered state's row
        may not be queryable yet; accumulate_blocks would then attribute the open
        tail to the PRIOR committed state and omit the current one. The ledger holds
        the open visit synchronously — inject it so accumulate_blocks sees reality.
        Idempotent: once the recorder has committed the same row, the trailing state
        already == ledger.last_state and we no-op, so the visit is counted exactly
        once (never double).
        """
        open_state = ledger.last_state
        open_ts = _parse_ts(ledger.last_changed_ts)
        if open_state is None or open_ts is None:
            return states
        if open_ts >= now:
            return states
        # Recorder already fresh for this visit? trailing row is the open state and
        # began at/after the visit start -> nothing to inject.
        if (
            states
            and states[-1].state.lower() == open_state
            and states[-1].last_changed >= open_ts
        ):
            return states
        cutoff = max(open_ts, start_utc)
        if any(s.last_changed > cutoff for s in states):
            # The recorder holds a real change AFTER the open visit began: live
            # events fold synchronously, so the ledger can only trail the recorder
            # when it is stale (a restored anchor before the boot replay ran).
            # Trust the recorder; painting the stale state over it credited the
            # restart gap to the old state for a tick, then dipped.
            return states
        # The recorder trails the ledger (commit lag): append the true open row at
        # its REAL start (unclamped) so accumulate_blocks' continuation rule
        # handles a straddle-midnight visit as count=0 (counted on its start day).
        trimmed = [s for s in states if s.last_changed < cutoff]
        return [*trimmed, State(self.entity_id, open_state, last_changed=open_ts)]

    @callback
    def _warn_overflow(self, frame_key: str, result: FrameResult) -> None:
        """Warn once per (entry, frame) when Σbreakdown exceeds the window (L4).

        The engine clamps the overflow so ``unaccounted_seconds`` never goes
        negative, but a >``OVERFLOW_TOLERANCE_SECS`` overshoot is a diagnostic
        signal (a bucket seam over-counted). We log it here — the coordinator
        owns ``entry_id`` — so each tracker warns independently; a real overflow
        in tracker B is no longer suppressed because tracker A warned the same
        frame label first. Diagnostic only: logged once per frame label per
        coordinator, never raised.
        """
        if frame_key in self._warned_overflow:
            return
        breakdown_total = sum(result.breakdown_seconds.values())
        if breakdown_total <= result.window_seconds + OVERFLOW_TOLERANCE_SECS:
            return
        self._warned_overflow.add(frame_key)
        _LOGGER.warning(
            "Entity State Tracker: %s %s breakdown %.1fs exceeds window %.1fs "
            "(clamped); this indicates a bucket-seam over-count",
            self.entity_id,
            frame_key,
            breakdown_total,
            result.window_seconds,
        )

    @staticmethod
    def _prune_ledger(ledger: TrackerLedger, before_iso: str) -> None:
        """Drop in-memory daily buckets before ``before_iso`` (mirrors storage).

        The coordinator holds the same ledger object the store persists, so
        pruning here + one debounced flush avoids ``store.prune_days``' own save
        stacking a second disk write on the flush (P4).
        """
        stale = [day for day in ledger.daily if day < before_iso]
        for day in stale:
            del ledger.daily[day]

    def _live_today_blocks(
        self,
        ledger: TrackerLedger,
        start_utc: dt.datetime,
        end_utc: dt.datetime,
        now: dt.datetime,
    ) -> dict[str, dict[str, float]]:
        """Recorder-off fallback: the open state's slice from live meta (§9).

        With no recorder we cannot reconstruct today's transitions; the best we
        have is the current state carried from ``last_changed_ts`` to now.
        """
        state = ledger.last_state
        ts = _parse_ts(ledger.last_changed_ts)
        if state is None or ts is None:
            live_state = self.hass.states.get(self.entity_id)
            if live_state is None:
                return {}
            state = live_state.state.lower()
            ts = live_state.last_changed
            if ts.tzinfo is None:  # pragma: no cover
                ts = ts.replace(tzinfo=dt.UTC)
        block_start = max(ts, start_utc)
        secs = (min(end_utc, now) - block_start).total_seconds()
        if secs <= 0:
            return {}
        return {state: {"secs": secs, "count": 1}}

    @callback
    def _raise_recorder_off_issue(self) -> None:
        """Raise the recorder-disabled Repair issue at most once (§10)."""
        flags = self.hass.data.setdefault(DOMAIN, {})
        if flags.get(_RECORDER_OFF_ISSUE):
            return
        flags[_RECORDER_OFF_ISSUE] = True
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            _RECORDER_OFF_ISSUE,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=_RECORDER_OFF_ISSUE,
        )

    @callback
    def _clear_recorder_off_issue(self) -> None:
        """Delete the recorder-disabled Repair once the recorder recovers (§10).

        The raise-side guard flag suppresses re-raising while the recorder stays
        down; without a matching clear the Repair would linger forever after the
        recorder came back. When a query succeeds and the flag is set, drop the
        issue and reset the flag so a later outage can raise it afresh.
        """
        flags = self.hass.data.setdefault(DOMAIN, {})
        if not flags.get(_RECORDER_OFF_ISSUE):
            return
        flags[_RECORDER_OFF_ISSUE] = False
        ir.async_delete_issue(self.hass, DOMAIN, _RECORDER_OFF_ISSUE)

    @callback
    def _raise_frame_fail_issue(self, frame_key: str, streak: int) -> None:
        """Raise a Repair issue for a frame that has failed many refreshes in a row.

        Per (entry, frame) so distinct frozen frames surface independently; the
        issue is deleted on the frame's next success, when the frame is dropped
        from enabled_frames, or on unload (see _clear_frame_fail).
        """
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            f"frame_fail_{self.entry.entry_id}_{frame_key}",
            is_fixable=False,
            severity=ir.IssueSeverity.ERROR,
            translation_key="frame_compute_failed",
            translation_placeholders={
                "entity": self.entity_id,
                "frame": frame_label_localized(frame_key, self.hass.config.language),
                "count": str(streak),
            },
        )

    @callback
    def _clear_frame_fail(self, frame_key: str) -> None:
        """Drop a frame's failure streak and delete its Repair issue.

        No-op when the frame has no active streak (the common success path), so
        a healthy tick does not fire a delete per frame. Called on the frame's
        next success, when it leaves enabled_frames, and (via
        clear_all_frame_fail_issues) on unload so a stranded issue can't outlive
        the thing it describes. Relies on a stored streak always being >= 1
        (seeded as get(...)+1): a 0 would be falsy and skip the delete, so never
        store 0 — clear instead.
        """
        if self._frame_fail_streak.pop(frame_key, 0):
            ir.async_delete_issue(
                self.hass, DOMAIN, f"frame_fail_{self.entry.entry_id}_{frame_key}"
            )

    @callback
    def clear_all_frame_fail_issues(self) -> None:
        """Clear every outstanding frame-fail Repair issue for this entry.

        Called from async_unload_entry (which HA runs before async_remove_entry
        on deletion) — an issue active at teardown would otherwise linger in the
        UI with no backing entry.
        """
        for frame_key in list(self._frame_fail_streak):
            self._clear_frame_fail(frame_key)


def _parse_ts(iso: str | None) -> dt.datetime | None:
    """Parse an ISO timestamp to a tz-aware UTC datetime (``None`` on failure)."""
    if not iso:
        return None
    try:
        parsed = dt.datetime.fromisoformat(iso)
    except ValueError:
        return None
    if parsed.tzinfo is None:  # pragma: no cover
        parsed = parsed.replace(tzinfo=dt.UTC)
    return parsed.astimezone(dt.UTC)


def _parse_day(iso: str | None) -> dt.date | None:
    """Parse a ``YYYY-MM-DD`` local-day key (``None`` on failure)."""
    if not iso:
        return None
    try:
        return dt.date.fromisoformat(iso)
    except ValueError:
        return None
