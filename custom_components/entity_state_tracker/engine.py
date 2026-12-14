"""Correctness-critical shared spine for Entity State Tracker.

Pure functions only — no class state, no ``Store``, no coordinator. ``hass``
is threaded in solely for the recorder query and the local time zone; every
other input is an explicit argument so each function is unit-testable in
isolation (the R1/R3/R4/R6/R7/R8/R9/R10 guards hit these directly).

Design invariants (see BEHAVIOR_REFERENCE.md §4):

* **One boundary source.** :func:`resolve_frame_bounds` is the *only* place a
  frame window is turned into ``(start_utc, end_utc)``. The fold-split and the
  today-slice-start both resolve through it, which is what closes the
  UTC-vs-local seam (§4, guards R3).
* **Real elapsed seconds everywhere.** Durations are wall-clock deltas between
  ``datetime`` instants, never ``86400`` or a count of calendar days, so a
  23h/25h DST day is accounted for correctly (§4, guards R1).
* **``unavailable``/``unknown``/``none`` are ordinary state names.** No
  coalescing, no "offline" bucket — a single wall-clock denominator (§4).
* **Glitch filter merges into the PRECEDING block.** A contiguous block shorter
  than ``min_state_duration`` is absorbed by the state that preceded it and is
  dropped from *both* ``secs`` and ``count`` (§4, guards R6).
"""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Collection

from homeassistant.core import HomeAssistant, State

from .const import DOMINANT_HYSTERESIS_PCT, FRAMES, LEDGER_MAX_DAYS
from .helpers import is_rolling_frame, parse_custom_frame, resolve_wanted
from .models import FrameResult

_LOGGER = logging.getLogger(__name__)

# Prune margin (days) added below the oldest enabled-frame start before the
# LEDGER_MAX_DAYS cap applies (§4).
_PRUNE_MARGIN_DAYS = 2

# Tolerance (seconds) below which a breakdown that exceeds the window is treated
# as sub-second rounding noise, not a real seam over-count. The coordinator's
# once-per-(entry, frame) overflow warning uses the same floor (L4).
OVERFLOW_TOLERANCE_SECS = 1.0

# A frame is treated as fully covered (no real "unaccounted" slice) when its
# uncovered remainder is at or below this floor — the same 1.0s tolerance the
# overflow guard uses. At/below it the sub-0.05% pct-rounding drift is folded
# into the largest real slice; above it "unaccounted" is a real slice and
# absorbs the drift as the balancing term.
_UNACCOUNTED_EPSILON_SECS = 1.0
# Note: the card has a separate display threshold of 10s (gap > 10) — it hides
# the "No data" slice for sub-10s recorder commit lag on open frames. The two
# thresholds are intentionally different: this epsilon controls server-side pct
# balancing; the card threshold controls whether the slice renders at all.

type StatesList = list[State]
type BlockMap = dict[str, dict[str, float]]


def resolve_frame_bounds(
    frame_key: str,
    now: dt.datetime,
    tz: dt.tzinfo,
) -> tuple[dt.datetime, dt.datetime]:
    """Resolve one frame key to its ``(start_utc, end_utc)`` window.

    THE single local-day boundary helper. ``now`` may be in any zone; it is
    normalised to ``tz`` first so every calendar boundary lands on a real local
    midnight/1st/Jan-1. ``end_utc`` is ``now`` for every open-ended window and
    the local-midnight edge for closed calendar frames (``yesterday``).

    * calendar — ``today``/``yesterday``/``week``/``last_week``/``month``/
      ``last_month``/``year`` snap to local boundaries; ``end`` is ``now`` (or the
      closing midnight for the closed frames ``yesterday``/``last_week``/
      ``last_month``). ``week`` starts at local Monday 00:00 (week-to-date);
      ``last_week`` is the previous full Monday-anchored week; ``last_month`` is
      the previous full calendar month.
    * rolling — ``24h``/``7d``/``30d``/``365d`` are ``now − delta → now``,
      true-rolling windows that include the current moment (``365d`` is the
      rolling sibling of the calendar ``year``). Their deep history past recorder
      retention comes from ledger whole-day buckets; the partial far-edge start
      day is dropped from the ledger (see :func:`_ledger_days_before`
      ``exclude_start_day``) so it is never over-counted as a whole bucket.

    Raises ``ValueError`` for an unknown frame key so a typo fails loudly rather
    than silently producing a zero window.
    """
    local_now = now.astimezone(tz)
    now_utc = now.astimezone(dt.UTC)

    if frame_key not in FRAMES:
        # Custom rolling frame (#61): "<N><unit>" → now − delta → now, absolute
        # time (DST-free, like 24h/7d). A malformed/out-of-range key still raises.
        custom_seconds = parse_custom_frame(frame_key)
        if custom_seconds is None:
            raise ValueError(f"Unknown frame key: {frame_key!r}")
        return now_utc - dt.timedelta(seconds=custom_seconds), now_utc

    today_midnight_local = _start_of_local_day(local_now, tz)

    if frame_key == "today":
        return today_midnight_local.astimezone(dt.UTC), now_utc

    if frame_key == "yesterday":
        start = _rewind_local_days(today_midnight_local, 1, tz)
        return start.astimezone(dt.UTC), today_midnight_local.astimezone(dt.UTC)

    if frame_key == "24h":
        return now_utc - dt.timedelta(hours=24), now_utc

    if frame_key == "week":
        # Week-to-date: since local Monday 00:00 (ISO weekday 1) → now.
        start = _rewind_local_days(today_midnight_local, local_now.weekday(), tz)
        return start.astimezone(dt.UTC), now_utc

    if frame_key == "7d":
        return now_utc - dt.timedelta(days=7), now_utc

    if frame_key == "30d":
        return now_utc - dt.timedelta(days=30), now_utc

    if frame_key == "365d":
        return now_utc - dt.timedelta(days=365), now_utc

    if frame_key == "month":
        start = today_midnight_local.replace(day=1)
        return start.astimezone(dt.UTC), now_utc

    if frame_key == "last_week":
        # Previous FULL Monday-anchored week (closed): last-last Monday 00:00 →
        # this-past Monday 00:00. Exactly 7 local days. Mirrors `week` but shifted
        # one whole week back and closed at this week's Monday midnight (not now).
        end = _rewind_local_days(today_midnight_local, local_now.weekday(), tz)
        start = _rewind_local_days(today_midnight_local, local_now.weekday() + 7, tz)
        return start.astimezone(dt.UTC), end.astimezone(dt.UTC)

    if frame_key == "last_month":
        # Previous FULL calendar month (closed): 1st of previous month 00:00 →
        # 1st of this month 00:00. Handles Jan→Dec year rollback. `end` already has
        # day=1, so replace(month=...) cannot overflow a short month.
        end = today_midnight_local.replace(day=1)
        if end.month == 1:
            start = end.replace(year=end.year - 1, month=12)
        else:
            start = end.replace(month=end.month - 1)
        return start.astimezone(dt.UTC), end.astimezone(dt.UTC)

    # year
    start = today_midnight_local.replace(month=1, day=1)
    return start.astimezone(dt.UTC), now_utc


def split_visit_across_days(
    start_utc: dt.datetime,
    end_utc: dt.datetime,
    tz: dt.tzinfo,
) -> list[tuple[str, float]]:
    """Split ``[start_utc, end_utc)`` at LOCAL midnights.

    Returns ``[(local_day_iso, secs), ...]`` where each ``secs`` is the *real*
    elapsed wall-clock time attributed to that local day (DST-safe — a fold that
    straddles a spring-forward yields 23h for that day, not 24h). The caller
    attributes ``count`` once, on the *start* day only (§4).

    An empty or reversed interval yields ``[]``.
    """
    if end_utc <= start_utc:
        return []

    out: list[tuple[str, float]] = []
    cursor = start_utc
    while cursor < end_utc:
        local_cursor = cursor.astimezone(tz)
        day_iso = local_cursor.date().isoformat()
        # Next local midnight strictly after ``cursor``.
        next_midnight_local = _start_of_local_day(local_cursor, tz) + dt.timedelta(
            days=1
        )
        segment_end = min(next_midnight_local.astimezone(dt.UTC), end_utc)
        # ``segment_end`` is strictly after ``cursor`` (next midnight > cursor and
        # end_utc > cursor by the loop guard), so the segment is always positive.
        out.append((day_iso, (segment_end - cursor).total_seconds()))
        cursor = segment_end
    return out


def accumulate_blocks(
    states_list: StatesList,
    window_start: dt.datetime,
    window_end: dt.datetime,
    min_state_duration: float,
    now: dt.datetime,
) -> BlockMap:
    """History-stats-style contiguous-block accumulation, per state.

    ``states_list`` must be the recorder result queried with
    ``include_start_time_state=True`` — its first element is the state in force
    at ``window_start``. Returns ``{state: {"secs": float, "count": int}}``.

    Rules (§4, guards R6):

    * Each maximal run of one state name is a block; ``secs`` is its real
      elapsed duration clamped to ``[window_start, min(window_end, now)]``.
    * A block shorter than ``min_state_duration`` is a *glitch*: its time is
      re-attributed to the **preceding** block's state (carry-forward) and it
      is dropped from both ``secs`` and ``count``. A leading glitch (no
      predecessor) is dropped outright — its time is unattributable. The leading
      *continuation* block (a visit that began before the window) is exempt: its
      clamped slice is not the visit's length, so it is never a glitch.
    * The trailing open block extends to ``min(window_end, now)``.
    * ``Σ(secs)`` equals the covered wall-clock of the window (modulo any
      unattributable leading-glitch time).

    ``count`` is the number of *qualifying* entries into each state within the
    window (a block that survives the glitch filter increments its state's
    count by one) — EXCEPT the block in force at ``window_start``, whichever row
    of the list it is (the coordinator cuts several sub-windows from one shared
    query, so it is not always row 0). A row that began before ``window_start``
    — or row 0 stamped at it (the recorder's synthetic
    ``include_start_time_state`` row) — describes a visit that *began before
    this window*: it is a continuation, already counted in the ledger day it began
    (§4, guards R1). It contributes ``secs`` but ``count == 0``, so the
    ledger-day-before + today-slice seam does not double-count one continuous
    visit that straddles midnight. This mirrors the live-fold path, which counts
    a visit once on its start day only.
    """
    result: BlockMap = {}
    measure_end = min(window_end, now)
    if measure_end <= window_start or not states_list:
        return result

    # When the list was queried from window_start itself, the recorder's first
    # row is the state in force AT window_start; if it began at or before the
    # window start the leading block is a continuation of a pre-window visit
    # and must not be counted as a fresh entry (it's already counted on its
    # true start day). ``<=`` not ``<``: the real recorder's
    # synthetic include-start-time row carries ``last_changed == window_start``
    # (its timestamps are literal 0 → LazyState falls back to the query start),
    # so a strict ``<`` never matched and every window re-counted a held visit
    # (P-01). A real row can't sit exactly at window_start (the recorder filters
    # ``last_updated > start``), so ``<=`` loses no genuine entry.
    # ponytail: a visit that began before the ledger/recorder history existed
    # (fresh install, entity already held) is a continuation in every window and
    # is never counted — no day owns its start. Counts heal forward only.
    leading_is_continuation = states_list[0].last_changed <= window_start

    # Build (state, block_start, block_end, counts) quads clamped to the window,
    # collapsing consecutive same-state rows into one contiguous block. The
    # ``counts`` flag rides through the glitch filter so the leading
    # continuation stays count-free even after merges.
    raw: list[tuple[str, dt.datetime, dt.datetime, bool]] = []
    for i, state in enumerate(states_list):
        block_start = max(window_start, state.last_changed)
        if block_start >= measure_end:
            break
        if i + 1 < len(states_list):
            block_end = min(states_list[i + 1].last_changed, measure_end)
        else:
            block_end = measure_end
        if block_end <= block_start:
            continue
        name = state.state.lower()
        # A row that began BEFORE window_start is the visit in force at the
        # window start, whatever its index: the coordinator feeds ONE shared
        # recorder list (queried from the earliest frame start) to every frame,
        # so for a later-starting frame that row sits at i > 0 and must still be
        # a continuation, or each such frame counts the held visit again.
        # ``<`` here (a real row exactly at a later window start is a genuine
        # entry); only row 0's synthetic include-start row uses ``<=``.
        counts = not (
            state.last_changed < window_start or (i == 0 and leading_is_continuation)
        )
        if raw and raw[-1][0] == name:
            # Merge consecutive identical-state rows into the open block.
            prev_name, prev_start, _, prev_counts = raw[-1]
            raw[-1] = (prev_name, prev_start, block_end, prev_counts)
        else:
            raw.append((name, block_start, block_end, counts))

    # Apply the glitch filter: fold sub-threshold blocks into the predecessor.
    # When a glitch is absorbed, the block that follows it coalesces into that
    # same predecessor if it shares its state — the entity never really left,
    # so it stays ONE visit (one ``count``), not two (guards R6).
    filtered: list[tuple[str, float, bool]] = []
    for name, b_start, b_end, counts in raw:
        secs = (b_end - b_start).total_seconds()
        # The leading continuation (``counts`` False) is never a glitch: its
        # in-window slice is clamped to the window and says nothing about the
        # visit's real length (it began earlier). The live fold judges the whole
        # visit, so judging the clamped slice here dropped real time and made
        # recorder- and ledger-built buckets disagree (F-06).
        is_glitch = counts and min_state_duration > 0 and secs < min_state_duration
        if is_glitch and filtered:
            # Merge glitch time into the preceding surviving block.
            prev_name, prev_secs, prev_counts = filtered[-1]
            filtered[-1] = (prev_name, prev_secs + secs, prev_counts)
            continue
        if is_glitch and not filtered:
            # Leading glitch with no predecessor — unattributable, drop it.
            continue
        if filtered and filtered[-1][0] == name:
            # Same state as the (now-adjacent) predecessor — one contiguous
            # block: extend it rather than opening a second visit.
            prev_name, prev_secs, prev_counts = filtered[-1]
            filtered[-1] = (prev_name, prev_secs + secs, prev_counts)
            continue
        filtered.append((name, secs, counts))

    for name, secs, counts in filtered:
        row = result.setdefault(name, {"secs": 0.0, "count": 0})
        row["secs"] += secs
        if counts:
            row["count"] += 1
    return result


def carry_forward_states(states_list: StatesList) -> StatesList:
    """Normalise a recorder result for HA-down-gap carry-forward (§4, guards R4).

    Across an HA-down gap the recorder holds no rows, so the last-known state is
    implicitly carried forward — matching ``history_stats`` and the recorder's
    own behaviour, which is correct for steady entities (a light left ``on``).

    The one correction (R4): HA writes an ``unavailable`` row on a *clean*
    shutdown. If that is the *last* row the recorder returns, everything after it
    to ``now`` is the HA-down gap, and the trailing-block rule in
    :func:`accumulate_blocks` would otherwise attribute the whole gap to
    ``unavailable`` as real occupancy. That row marks the gap *start*, not a real
    ``unavailable`` visit, so we drop it: the block that precedes it then carries
    forward across the gap (the documented steady-entity heuristic — a light left
    ``on`` reads ``on`` across the outage, not ``unavailable``).

    A ``unavailable`` row that is *not* the last row (a real transient
    unavailability that HA later recovered from) is left untouched — it occupies
    only its own interval, exactly like any ordinary state name.

    Dropping the sole row (a result that is *only* a trailing shutdown marker)
    would erase all history, so it is kept — there is no preceding state to carry
    forward and an empty list is strictly worse.
    """
    if len(states_list) > 1 and states_list[-1].state.lower() == "unavailable":
        return states_list[:-1]
    return states_list


async def query_recorder(
    hass: HomeAssistant,
    entity_id: str,
    start_utc: dt.datetime,
    end_utc: dt.datetime,
) -> StatesList | None:
    """Query recorder state changes for ``[start_utc, end_utc)``.

    Uses ``state_changes_during_period(include_start_time_state=True,
    no_attributes=True)`` on the recorder executor. Returns the entity's state
    list (possibly empty), or ``None`` when the recorder is unavailable so the
    caller can fall back to live-only accumulation (§9).

    Recorder-absent detection (verified against HA core): ``get_instance`` reads
    ``hass.data[DATA_INSTANCE]`` through an ``lru_cache`` and *raises* ``KeyError``
    when the recorder is not set up — it never returns ``None``. So the absence
    signal is the ``KeyError``, caught here and mapped to ``None`` (mirroring
    :meth:`EntityStateTrackerCoordinator._recorder_retention_start`); there is no
    ``instance is None`` case to guard.
    """
    # Imported lazily: recorder is an ``after_dependencies`` and may be absent.
    from homeassistant.components.recorder import get_instance, history

    try:
        instance = get_instance(hass)
    except KeyError:
        # Recorder not set up: get_instance raises rather than returning None.
        return None

    def _query() -> StatesList:
        return history.state_changes_during_period(
            hass,
            start_utc,
            end_utc,
            entity_id,
            include_start_time_state=True,
            no_attributes=True,
        ).get(entity_id, [])

    return await instance.async_add_executor_job(_query)


def _merge_block_maps(base: BlockMap, other: BlockMap) -> BlockMap:
    """Return ``base`` with ``other`` summed in (secs added, counts added)."""
    for name, row in other.items():
        into = base.setdefault(name, {"secs": 0.0, "count": 0})
        into["secs"] += row["secs"]
        into["count"] += row["count"]
    return base


def _ledger_days_before(
    daily: dict[str, dict[str, dict[str, float]]],
    window_start_local_day: str,
    upper_exclusive_local_day: str,
    *,
    exclude_start_day: bool = False,
) -> BlockMap:
    """Sum ledger buckets for closed local days inside ``[start_day, upper)``.

    ``upper_exclusive_local_day`` is the local day at which the *recorder* takes
    over, i.e. the recorder-floor's local day (rolling) or ``end_utc``'s local day
    (calendar). The ledger fills only WHOLE days strictly below it.

    ``exclude_start_day`` guards the FAR edge. A true-rolling window
    (``24h``/``7d``/``30d``/``365d``) starts MID-DAY (``now − delta``), so its
    ``window_start_local_day`` is a *partial* day. When the recorder covers that
    day (retention reaches it), the recorder owns the partial slice and this
    function is called with ``upper`` = window_start's day, so the partial day is
    already excluded. But when the window exceeds recorder retention
    (``365d`` always; ``30d`` if ``keep_days < 30``) the recorder floor sits
    *inside* the window, ``upper`` is the floor day, and the mid-day
    ``window_start_local_day`` would otherwise be summed as a WHOLE ``86400``
    bucket — a one-directional over-count at the far edge (the mirror of the
    ``last_week`` seam bug). ``exclude_start_day=True`` drops that partial day
    from the ledger entirely: the window loses at most one sub-day slice at its
    far edge (bounded UNDER, never over — matching the never-overstate rule),
    rather than over-counting it to a full day.
    """
    agg: BlockMap = {}
    lower = (
        _next_local_day_iso(window_start_local_day)
        if exclude_start_day
        else window_start_local_day
    )
    for day, states in daily.items():
        if day < lower or day >= upper_exclusive_local_day:
            continue
        for name, row in states.items():
            into = agg.setdefault(name, {"secs": 0.0, "count": 0})
            into["secs"] += float(row.get("secs", 0.0))
            into["count"] += int(row.get("count", 0))
    return agg


def _next_local_day_iso(day_iso: str) -> str:
    """Return the ISO date string one day after ``day_iso`` (``YYYY-MM-DD``)."""
    return (dt.date.fromisoformat(day_iso) + dt.timedelta(days=1)).isoformat()


def compute_frame(
    frame_key: str,
    now: dt.datetime,
    tz: dt.tzinfo,
    recent_blocks: BlockMap,
    ledger_daily: dict[str, dict[str, dict[str, float]]],
    ledger_data_start_iso: str | None,
    *,
    mode: str,
    tracked_states: list[str] | None = None,
    target_states: list[str] | None = None,
    known_states: Collection[str] = (),
    prior_dominant: str | None = None,
    ledger_upper_local_day: str | None = None,
    ledger_last_updated_day: str | None = None,
    open_state: str | None = None,
    open_ts: dt.datetime | None = None,
) -> FrameResult:
    """Combine recorder (recent) + ledger (long) into one :class:`FrameResult`.

    No double-count: the ledger contributes *closed local days only* and the
    recent portion arrives via ``recent_blocks``. The seam between them is
    ``ledger_upper_local_day`` — the local day at which the recorder takes over.

    * **Calendar frames** (``today``/``yesterday``/``week``/``last_week``/
      ``month``/``last_month``/``year``) start on a local midnight, so their
      windows are whole local days and the seam defaults to ``end_utc``'s local
      day: an OPEN frame (``today``/``week``/``month``/``year``) ends at ``now``
      so that seam is today — the ledger owns every closed day and the recorder
      recomputes the open day; ``yesterday`` closes AT today's midnight so
      its seam is today too, and only ``last_week``/``last_month`` close on an
      EARLIER local midnight, so the ledger owns only days below THAT midnight and
      never the days after the window closed (the ``last_week`` over-count this
      seam closes).
    * **Rolling frames** (``24h``/``7d``/``30d``/``365d``) start MID-DAY. The caller anchors the
      recorder query at ``recorder_floor`` and passes that day here as
      ``ledger_upper_local_day``, so the ledger fills only WHOLE days strictly
      below it — the oldest partial day is counted at its real recorder seconds,
      never as a whole ``86400`` bucket (the over-count the frame-agnostic
      invariant guards against).

    For windows entirely within retention the caller may pass the whole window
    as ``recent_blocks`` and an empty ``ledger_daily`` — the seam math still
    holds because ledger days are only counted below ``ledger_upper_local_day``.

    ``recent_blocks`` MUST already be glitch-filtered (via
    :func:`accumulate_blocks`); this function does no block math, only summation
    and derived metrics.

    Percent denominator is ``(end_utc − start_utc)`` in real seconds, never
    ``86400`` (§4, guards R1). ``dominant`` flips from ``prior_dominant`` only
    when a new leader exceeds it by more than ``DOMINANT_HYSTERESIS_PCT`` of the
    window (§4, guards R10). ``avg_duration`` is ``round(secs / count, 1)``
    (``None`` at ``count == 0``). ``breakdown_pct`` is 2-dp with a nonzero-slice sentinel
    (a state holding real time never renders as ``0.0`` — see :func:`_pct`); it
    additionally carries an ``"unaccounted"`` key (the remainder as a percent,
    ``0.0`` when fully covered) and is balanced so a template looping
    ``breakdown_pct`` sums to EXACTLY ``100.00``: the least-meaningful term
    (``"unaccounted"`` on a gap frame, else the largest real slice) absorbs the
    sub-0.05% rounding drift. That key is absent from
    ``breakdown_seconds``/``counts``/
    ``avg_duration`` — it is not a real state, so those stay per-state pure and
    ``dominant`` can never be ``"unaccounted"``.
    ``unaccounted_seconds`` is the window time attributed to no state.
    """
    start_utc, end_utc = resolve_frame_bounds(frame_key, now, tz)
    window_seconds = (end_utc - start_utc).total_seconds()

    window_start_local_day = start_utc.astimezone(tz).date().isoformat()
    # The ledger owns closed local days strictly below the point the recorder
    # (recent_blocks) takes over. That seam is end_utc's local day, NOT today:
    # an OPEN frame ends at now (seam == today, recorder owns the open day), and
    # yesterday closes AT today's midnight (seam still today), but last_week/
    # last_month close on an EARLIER local midnight — defaulting the seam to today
    # would sum ledger days AFTER the window closed (the last_week 142.9%
    # over-count). Rolling frames still pass an explicit ledger_upper_local_day
    # (recorder_floor's day), which wins.
    frame_upper_local_day = end_utc.astimezone(tz).date().isoformat()
    upper_local_day = ledger_upper_local_day or frame_upper_local_day

    # Far-edge guard: a true-rolling frame (24h/7d/30d/365d/custom) starts
    # MID-DAY, so its window_start_local_day is a PARTIAL day. If the recorder
    # reaches that day it owns the slice (upper == window_start day → already
    # excluded). But when the window exceeds recorder retention (365d always; 30d
    # if keep_days < 30) the floor sits inside the window and that mid-day start
    # day would be summed as a WHOLE 86400 ledger bucket — a one-directional
    # far-edge over-count (mirror of the last_week seam). Drop its partial day
    # from the ledger (bounded UNDER, never over). Gated on the frame KIND, not
    # on the start's wall-clock: calendar frames always start on their day's
    # first instant, and in a zone whose clocks skip 00:00 that instant reads
    # 01:00 (F-07). A rolling start that IS the day's first instant is whole.
    start_local = start_utc.astimezone(tz)
    rolling_partial_start = is_rolling_frame(frame_key) and start_utc != (
        _start_of_local_day(start_local, tz)
    )

    combined: BlockMap = {}
    _merge_block_maps(
        combined,
        _ledger_days_before(
            ledger_daily,
            window_start_local_day,
            upper_local_day,
            exclude_start_day=rolling_partial_start,
        ),
    )
    _merge_block_maps(combined, {k: dict(v) for k, v in recent_blocks.items()})

    # Carry the OPEN visit's pre-boundary tail into the closed days it spans.
    # An entity held in one state across local midnight (no transition yet) has
    # that visit's tail for each already-closed day neither in recent_blocks (the
    # recorder slice starts at today's midnight) nor in ledger.daily (``_fold_visit``
    # writes a day's bucket only on the NEXT transition). So between midnight and
    # that transition the closed day is missing the tail and a cumulative frame
    # dips (the midnight shed). Backfill already carries a held state across such a
    # gap (``_async_backfill`` → whole-day bucket); this makes the LIVE path agree:
    # attribute the open visit's real per-day seconds to each day it covered that
    # is inside the window, below the seam, and NOT already folded. Computed
    # at READ time only — never written to ledger.daily, so the eventual real fold
    # (which owns days > last_updated_day) can't double-count, and the seam day
    # stays owned by exactly one side. The skip is gated on the fold watermark
    # (``ledger_last_updated_day``), NOT on whether the day's bucket already holds
    # this state name — an earlier CLOSED visit of the same state that day leaves
    # the name present while THIS open visit is still unfolded, so a presence test
    # would wrongly drop the open tail. Idempotent: the same open_ts/now yield the
    # same split every tick until the visit folds.
    if open_state is not None and open_ts is not None and open_ts < end_utc:
        open_key = open_state.lower()
        for day_iso, secs in split_visit_across_days(
            max(open_ts, start_utc), end_utc, tz
        ):
            if day_iso < window_start_local_day or day_iso >= upper_local_day:
                continue  # outside window, or recorder/seam owns it (not a closed ledger day)
            # Skip a day only when the ledger has REAL folded data for it: the
            # fold watermark covers it (``day <= last_updated_day``) AND its bucket
            # is non-empty. Both conditions are needed:
            #  * Watermark, not state-name presence — an earlier CLOSED visit of the
            #    same state leaves ``open_key`` present while THIS still-open visit
            #    is unfolded, so a presence test would wrongly drop the open tail
            #    (the midnight-shed, same-state-recurs variant).
            #  * Non-empty bucket, not watermark alone — ``_async_backfill`` advances
            #    the watermark for EVERY processed day but only writes a bucket when
            #    the recorder returned rows (``if blocks:``, see coordinator). A day
            #    with no recorder data (HA-down gap, entity unavailable all day, or
            #    below recorder retention) is watermark-covered yet has NO bucket to
            #    supply the tail, so skipping on the watermark alone would drop the
            #    open visit's seconds for that day (undercount). When the bucket is
            #    empty the ledger owns nothing, so the carry must fill it.
            # This matches ``_fold_visit``'s ownership seam (days > watermark are the
            # live path's) while closing the empty-watermarked-day hole.
            day_owned = (
                ledger_last_updated_day is not None
                and day_iso <= ledger_last_updated_day
                and bool(ledger_daily.get(day_iso))
            )
            if day_owned:
                continue
            row = combined.setdefault(open_key, {"secs": 0.0, "count": 0})
            row["secs"] += secs

    # Seed the live open state at zero seconds so a JUST-discovered state renders
    # a (0s) slice the instant it appears, instead of vanishing until it accrues
    # measurable time — its open block spans [now, now) and accumulate_blocks
    # drops the zero-width block, so it never reaches ``combined`` on its own.
    # Only on frames whose window reaches now (end_utc == now for open-ended
    # frames); a closed frame (yesterday/last_week/…) must not gain a phantom
    # current-state slice. setdefault never overwrites a real accrued value.
    if open_state is not None and end_utc >= now:
        combined.setdefault(open_state.lower(), {"secs": 0.0, "count": 0})

    # ponytail: norm loop is defense-in-depth for ledger.daily keys written by
    # pre-v0.1.4 code before accumulate_blocks lowercased at line 239. New
    # writes are always lowercase; remove when ledger migration is shipped.
    norm: BlockMap = {}
    for name, row in combined.items():
        key = name.lower()
        into = norm.setdefault(key, {"secs": 0.0, "count": 0})
        into["secs"] += row["secs"]
        into["count"] += row["count"]

    breakdown_seconds = {name: row["secs"] for name, row in norm.items()}
    counts = {name: int(row["count"]) for name, row in norm.items()}
    avg_duration: dict[str, float | None] = {
        # Seconds per visit, 1-dp float (359s / 2 → 179.5), matching
        # breakdown_pct's precision so the display layer sees a consistent
        # granularity across metrics. ``None`` at count 0 (a ledger
        # continuation day).
        name: (round(row["secs"] / row["count"], 1) if row["count"] else None)
        for name, row in norm.items()
    }
    # Window time attributed to no state — the pre-data gap and/or a transient
    # open-state lag. A single honest number the card renders as a trailing
    # slice so the donut sums to 100. Kept OUT of breakdown_seconds/counts/
    # avg_duration so per-state counts/color/dominant stay pure (it is not a
    # real state and has no count/avg).
    breakdown_total = sum(breakdown_seconds.values())
    # Invariant (v8): the breakdown can never exceed the window. A >1s overflow
    # means a bucket seam over-counted (the rolling-frame partial-day bug this
    # fix closes). We clamp so a negative unaccounted can never surface; the
    # once-per-(entry, frame) diagnostic warning lives in the coordinator (L4),
    # which owns entry_id and can warn per tracker instead of once per label
    # process-wide.
    unaccounted_seconds = max(0.0, window_seconds - breakdown_total)

    breakdown_pct = {
        name: _pct(secs, window_seconds) for name, secs in breakdown_seconds.items()
    }
    # Inject an additive "unaccounted" key in breakdown_pct ONLY (never a real
    # state) so a template looping breakdown_pct sums to EXACTLY 100.00 — not
    # 100.0x, which sum-of-independently-rounded-parts otherwise produces. Real
    # per-state slices keep their own _pct (rounding + tiny-nonzero sentinel);
    # only the LEAST-meaningful term absorbs the sub-0.05% rounding drift:
    #   - Genuine gap (unaccounted_seconds > EPSILON): "unaccounted" is a real
    #     slice, so it takes the balance (100 - Σ reals). Drift lands there.
    #   - Fully covered (unaccounted_seconds <= EPSILON, has_gap False): there is
    #     no real remainder, so "unaccounted" is 0.0 and the drift is folded into
    #     the largest real slice (max secs, tie-break by name) instead — the real
    #     states themselves then sum to 100.00 without a phantom gap slice.
    # dominant is picked from breakdown_seconds (no "unaccounted" key), so the
    # remainder can never win dominant regardless of this balancing.
    # ponytail: the 0.01 nonzero-pct sentinel (_pct) can inflate this sum above
    # 100 when many sub-second states each round to 0.01 while their true share is
    # far smaller (~50 such states → drift ~-0.5), so the negative drift folded
    # into the dominant slice below can understate its DISPLAYED pct by ~0.01×N.
    # Cosmetic only: the set still sums to 100.00, and dominant SELECTION reads
    # seconds (not pct), so it is unaffected. Extreme all-states input only.
    real_pct_sum = round(sum(breakdown_pct.values()), 2)
    if window_seconds <= 0:
        breakdown_pct["unaccounted"] = 0.0
    elif unaccounted_seconds <= _UNACCOUNTED_EPSILON_SECS:
        breakdown_pct["unaccounted"] = 0.0
        drift = round(100.0 - real_pct_sum, 2)
        # Only rounding drift is balanced away. A genuine over-count (Σreals more
        # than epsilon above the window — a seam bug) is left visible: folding it
        # into the largest slice made the set sum to 100 and masked the overflow
        # the coordinator warns about (P-15).
        overflow = breakdown_total - window_seconds
        if drift and breakdown_seconds and overflow <= _UNACCOUNTED_EPSILON_SECS:
            _fold_into_largest(breakdown_pct, breakdown_seconds, drift)
    else:
        drift = round(100.0 - real_pct_sum, 2)
        if drift < 0 and breakdown_seconds:
            # Tiny real gap (a 1-5s commit lag is ~0.001-0.006%) but the slices'
            # independent rounds overshoot 100 (e.g. 100.01). "unaccounted" can't
            # go negative, so clamping it to 0 left the set at 100.01 (F-24):
            # fold the overshoot into the largest real slice, as the covered
            # branch does, so the set still sums to exactly 100.00.
            breakdown_pct["unaccounted"] = 0.0
            _fold_into_largest(breakdown_pct, breakdown_seconds, drift)
        else:
            breakdown_pct["unaccounted"] = max(0.0, drift)

    dominant = _pick_dominant(breakdown_seconds, window_seconds, prior_dominant)

    percent = _subset_percent(
        breakdown_seconds, tracked_states, window_seconds, known_states
    )
    compliance_percent = _subset_percent(
        breakdown_seconds, target_states, window_seconds, known_states
    )

    # An EMPTY ledger holds nothing below the seam, so the recorder slice (which
    # starts at the seam) is all the data there is: report the seam as the data
    # start rather than claiming a full window (F-23).
    data_start, window_coverage, has_gap = _coverage(
        start_utc, end_utc, ledger_data_start_iso or upper_local_day, tz, window_seconds
    )

    return FrameResult(
        window_seconds=window_seconds,
        breakdown_seconds=breakdown_seconds,
        breakdown_pct=breakdown_pct,
        counts=counts,
        avg_duration=avg_duration,
        dominant=dominant,
        window_start=start_utc.astimezone(tz).isoformat(),
        data_start=data_start,
        window_coverage=window_coverage,
        has_gap=has_gap,
        percent=percent,
        compliance_percent=compliance_percent,
        unaccounted_seconds=unaccounted_seconds,
    )


def _pct(secs: float, window_seconds: float) -> float:
    """Percent of the window, 2-dp, with a nonzero-slice sentinel (Fix 3a).

    A slice that holds real time must never render as exactly ``0.0`` (the card
    and templates do arithmetic on this number, so it stays numeric). When the
    rounded value collapses to zero but ``secs > 0``, floor it to a small
    sentinel so a tiny-but-present state stays visible.
    """
    if window_seconds <= 0:
        return 0.0
    pct = round(secs / window_seconds * 100, 2)
    if pct == 0.0 and secs > 0:
        return 0.01
    return pct


def _fold_into_largest(
    breakdown_pct: dict[str, float],
    breakdown_seconds: dict[str, float],
    drift: float,
) -> None:
    """Add rounding ``drift`` to the real slice with the most seconds (name breaks ties)."""
    largest = max(breakdown_seconds, key=lambda k: (breakdown_seconds[k], k))
    breakdown_pct[largest] = round(breakdown_pct[largest] + drift, 2)


def _pick_dominant(
    breakdown_seconds: dict[str, float],
    window_seconds: float,
    prior_dominant: str | None,
) -> str | None:
    """Return the max-seconds state, applying hysteresis vs ``prior_dominant``.

    Only flip away from ``prior_dominant`` when the new leader exceeds the prior
    dominant's seconds by more than ``DOMINANT_HYSTERESIS_PCT`` of the window
    (§4, guards R10). Near-ties therefore keep the incumbent and don't flap.
    """
    if not breakdown_seconds:
        return None
    leader = max(breakdown_seconds, key=lambda k: breakdown_seconds[k])
    if prior_dominant is None or prior_dominant == leader:
        return leader
    if prior_dominant not in breakdown_seconds:
        return leader
    margin = window_seconds * DOMINANT_HYSTERESIS_PCT / 100
    if breakdown_seconds[leader] - breakdown_seconds[prior_dominant] > margin:
        return leader
    return prior_dominant


def _subset_percent(
    breakdown_seconds: dict[str, float],
    subset: list[str] | None,
    window_seconds: float,
    known_states: Collection[str] = (),
) -> float | None:
    """Percent of the window spent in any of ``subset`` (``None`` when N/A).

    Clamped to ``[0, 100]``: ``matched`` is a subset of ``breakdown_seconds``,
    which the frame math holds at ``≤ window_seconds`` (modulo ≤1s seam/rounding
    noise, see ``unaccounted_seconds``), so a value above 100 is never a real
    occupancy — only that sub-second noise. Capping keeps a nonsensical "137%
    compliance" off the sensor. The cap is NOT a substitute for the overflow
    guard: a genuine bucket-seam over-count still surfaces via
    ``unaccounted_seconds`` and the coordinator's :meth:`_warn_overflow` log, so
    the diagnostic that made the ``last_week`` bug visible is preserved.
    """
    if not subset or window_seconds <= 0:
        return None
    # Resolve each CONFIG state to the one REAL recorded key it denotes, then sum
    # EXACT on those real keys. match_state prefers an exact recorded key over a
    # canonical fold and returns None on an ambiguous fold, so a config
    # "city_centre" picks up recorded "city centre" (the mismatch fix) WITHOUT a
    # second distinct recorded key that merely folds the same ("not_home" vs a
    # zone "Not home") being swept in and over-counting. Exact-config matches are
    # unchanged. A config value with no real match contributes nothing. Resolved
    # against every KNOWN state, not just this window's keys, so a config value
    # whose exact key is absent here can't snap onto a fold-sibling (G-08).
    real_keys = list(set(breakdown_seconds) | set(known_states))
    wanted = resolve_wanted(subset, real_keys)
    matched = sum(secs for name, secs in breakdown_seconds.items() if name in wanted)
    return min(100.0, round(matched / window_seconds * 100, 1))


def _coverage(
    start_utc: dt.datetime,
    end_utc: dt.datetime,
    ledger_data_start_iso: str,
    tz: dt.tzinfo,
    window_seconds: float,
) -> tuple[str | None, float, bool]:
    """Compute ``(data_start_iso, window_coverage, has_gap)``.

    When the window reaches further back than the oldest data we hold, the
    window is only partially covered: ``data_start`` is surfaced (so the card
    can render "since <date>"), ``window_coverage`` is the covered fraction, and
    ``has_gap`` is set (§7, guards R7). ``data_start`` is returned as an ISO
    timestamp in local time.
    """
    data_start_local = _parse_local_day_start(ledger_data_start_iso, tz)
    if data_start_local is None:
        return None, 1.0, False

    data_start_utc = data_start_local.astimezone(dt.UTC)
    if data_start_utc <= start_utc:
        return None, 1.0, False

    covered = (end_utc - data_start_utc).total_seconds()
    coverage = (
        max(0.0, min(1.0, covered / window_seconds)) if window_seconds > 0 else 0.0
    )
    return data_start_local.isoformat(), round(coverage, 4), True


def prune_cutoff_iso(
    enabled_frames: list[str],
    now: dt.datetime,
    tz: dt.tzinfo,
) -> str:
    """Return the local-day ISO before which ledger buckets may be dropped.

    The cutoff is the earliest enabled-frame start (via the same
    :func:`resolve_frame_bounds` helper — no second boundary source) minus
    ``_PRUNE_MARGIN_DAYS``, floored at ``LEDGER_MAX_DAYS`` back from now so an
    always-on ``year`` frame near a leap-year boundary keeps Jan 1 (§4, guards
    R9). Days with a key strictly less than the returned value are stale.
    """
    local_now = now.astimezone(tz)
    today_midnight = _start_of_local_day(local_now, tz)
    hard_floor = today_midnight - dt.timedelta(days=LEDGER_MAX_DAYS)

    earliest_start = today_midnight
    for frame_key in enabled_frames:
        # Predefined OR a valid custom rolling frame widens the prune floor; an
        # unparseable key is skipped (defensive — never reaches enabled_frames).
        if frame_key not in FRAMES and parse_custom_frame(frame_key) is None:
            continue
        start_utc, _ = resolve_frame_bounds(frame_key, now, tz)
        start_local = start_utc.astimezone(tz)
        earliest_start = min(earliest_start, start_local)

    cutoff = earliest_start - dt.timedelta(days=_PRUNE_MARGIN_DAYS)
    cutoff = max(cutoff, hard_floor)
    return cutoff.date().isoformat()


def _start_of_local_day(local_dt: dt.datetime, tz: dt.tzinfo) -> dt.datetime:
    """Local midnight for ``local_dt``'s calendar day, tz-aware in ``tz``.

    Mirrors ``dt_util.start_of_local_day`` but honours the caller-supplied
    ``tz`` (freezegun/test zones) rather than the process default zone.
    """
    return dt.datetime.combine(
        local_dt.astimezone(tz).date(), dt.time(0, 0, 0), tzinfo=tz
    )


def next_local_midnight(t: dt.datetime, tz: dt.tzinfo) -> dt.datetime:
    """First local midnight at or after ``t`` (UTC out). Wall-clock day step."""
    local = t.astimezone(tz)
    mid = _start_of_local_day(local, tz)
    if mid < t:
        mid = _start_of_local_day(local + dt.timedelta(days=1), tz)
    return mid.astimezone(dt.UTC)


def _rewind_local_days(
    midnight_local: dt.datetime, n: int, tz: dt.tzinfo
) -> dt.datetime:
    """Return the local midnight ``n`` calendar days before ``midnight_local``.

    THE day-rewind rule for calendar frames whose start is "N whole local days
    ago" (``yesterday`` N=1, ``week`` N=weekday()). Correctness is
    made structural rather than implicit: rewind by ``n`` days, then RE-SNAP to
    local midnight. The re-snap is what guarantees DST-safety and self-documents
    it — even though ``midnight_local - timedelta(days=n)`` already lands on local
    00:00 today (subtracting a ``timedelta`` from a ``ZoneInfo``-aware datetime is
    wall-clock arithmetic: it shifts the naive Y/M/D fields and lazily re-derives
    the offset, so the wall clock stays 00:00 while the absolute UTC span absorbs
    the 23h/25h DST day), that safety hinges on a subtle tz property. Snapping via
    ``_start_of_local_day`` makes the midnight landing explicit and immune to a
    future refactor to absolute-time subtraction (``now_utc - timedelta``), which
    WOULD drift the start to 01:00/23:00 across a transition.
    """
    return _start_of_local_day(midnight_local - dt.timedelta(days=n), tz)


def _parse_local_day_start(day_iso: str, tz: dt.tzinfo) -> dt.datetime | None:
    """Parse a ``YYYY-MM-DD`` local-day key to that day's local midnight."""
    try:
        day = dt.date.fromisoformat(day_iso)
    except ValueError:
        return None
    return dt.datetime.combine(day, dt.time(0, 0, 0), tzinfo=tz)
