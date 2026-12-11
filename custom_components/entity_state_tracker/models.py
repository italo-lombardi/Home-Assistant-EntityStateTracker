"""Data models for Entity State Tracker.

Three concerns live here:

* :class:`StoredData` / :class:`TrackerLedger` — the persisted daily-bucket
  ledger (§6.2). One :class:`TrackerLedger` per config entry, keyed inside
  :class:`StoredData` by ``entry_id``. ``from_dict`` is defensive: malformed
  rows are swallowed rather than raising, so a partially corrupt store still
  loads (mirrors the WashWise store contract).
* :class:`FrameResult` / :class:`TrackerData` — the coordinator's computed
  output (§5.2). Never persisted; rebuilt every tick from ledger + recorder.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


def _str_map(raw: Any) -> dict[str, str]:
    """Coerce a raw value into a ``{str: str}`` dict, dropping non-string rows.

    Used for the persisted ``last_entered`` / ``last_exited`` (state → ISO ts) and
    ``last_dominant`` (frame_key → state) maps: a legacy store (written before a
    field existed) or a corrupt row yields an empty/clean dict rather than raising,
    matching the defensive daily-bucket load contract. Keys AND values are
    lowercased — correct for every current map (state names are stored lowercase
    throughout, and all frame_keys are already lowercase); if a future map ever
    needs case-preserving keys, it must not reuse this helper.
    """
    if not isinstance(raw, dict):
        return {}
    return {str(k).lower(): str(v) for k, v in raw.items() if isinstance(v, str)}


@dataclass(frozen=True, slots=True)
class FrameResult:
    """Computed metrics for a single frame (window) of one tracker.

    ``breakdown_*`` / ``counts`` / ``avg_duration`` are keyed by state name.
    ``dominant`` is the max-duration state. ``window_start`` is the frame
    window's start as a local-time ISO timestamp (§5.1). ``percent`` is the
    tracked-state share (specific mode) and ``compliance_percent`` the target
    share (specific mode with a target set); both are ``None`` when N/A.
    ``unaccounted_seconds`` is the window time not attributed to any state
    (pre-data gap and/or transient open-state lag), so the card can render a
    trailing slice and the donut visibly sums to 100.
    """

    window_seconds: float
    breakdown_seconds: dict[str, float] = field(default_factory=dict)
    breakdown_pct: dict[str, float] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)
    avg_duration: dict[str, float | None] = field(default_factory=dict)
    dominant: str | None = None
    window_start: str | None = None
    data_start: str | None = None
    window_coverage: float = 1.0
    has_gap: bool = False
    percent: float | None = None
    compliance_percent: float | None = None
    unaccounted_seconds: float = 0.0


def frame_compliant(result: FrameResult | None, threshold: float | None) -> bool | None:
    """Return the compliance verdict for one frame, or ``None`` when N/A.

    Single source of truth shared by ``CompliantBinarySensor.is_on`` and the
    coordinator's ``compliant_on``/``compliant_off`` trigger edge, so the trigger
    can never disagree with the sensor (divergent copies have bitten this repo
    before — see the separator-mismatch regression). ``None`` when the threshold
    is cleared, the frame is absent, or its ``compliance_percent`` is ``None``
    (N/A window) — i.e. "unknown", which is deliberately NOT a trigger edge.

    Note: this is a bare threshold compare with NO hysteresis (unlike the
    dominant-state verdict). Compliance can therefore flap tick-to-tick if the
    percentage oscillates around the bar — accepted on purpose: the trigger MUST
    equal the sensor's on/off contract, and adding a debounce here would desync
    the trigger from the binary_sensor it mirrors.
    """
    if threshold is None or result is None or result.compliance_percent is None:
        return None
    return result.compliance_percent >= threshold


@dataclass(frozen=True, slots=True)
class TrackerData:
    """Coordinator output for one tracker — not persisted.

    ``frames`` maps each enabled frame key to its :class:`FrameResult`.
    ``last_state`` / ``previous_state`` are the live transition context.
    ``last_entered`` / ``last_exited`` are the tracker-global per-state
    transition timestamps (§7), surfaced from the ledger as flat
    ``{state: iso_ts}`` dicts (same value on every frame's sensor).
    """

    frames: dict[str, FrameResult] = field(default_factory=dict)
    last_state: str | None = None
    previous_state: str | None = None
    last_entered: dict[str, str] = field(default_factory=dict)
    last_exited: dict[str, str] = field(default_factory=dict)


@dataclass
class TrackerLedger:
    """Persisted daily-bucket ledger for one tracked entity (§6.2).

    ``daily`` maps ``local_day_iso`` → state → ``{"secs": float, "count": int}``.
    ``count`` is entries into the state that day (a midnight-spanning visit is
    counted once, on the day it began). Timestamps are ISO strings.
    """

    entity_id: str
    mode: str
    states: list[str] | None = None
    target: list[str] | None = None
    daily: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)
    last_state: str | None = None
    last_changed_ts: str | None = None
    last_updated_day: str | None = None
    # Per-state timestamps of the most recent transition INTO (``last_entered``)
    # and OUT OF (``last_exited``) each state, as ISO strings (§7). Tracker-
    # global (frame-independent): the live fold stamps both on every transition.
    # Persisted so they survive a restart, defaulting empty on legacy stores
    # without the keys (no STORAGE_VERSION bump).
    last_entered: dict[str, str] = field(default_factory=dict)
    last_exited: dict[str, str] = field(default_factory=dict)
    # The dominant state last REPORTED per frame (``frame_key`` → state), persisted
    # so dominant hysteresis (``_pick_dominant``, R10) survives a restart/reload.
    # Without it the first post-restart tick has no prior incumbent and reverts to
    # the raw max-seconds leader, silently flipping a near-tie that hysteresis had
    # pinned — and the flip fires no edge (prior is None), so it is invisible and
    # permanent. Empty on a fresh/legacy store (no STORAGE_VERSION bump).
    last_dominant: dict[str, str] = field(default_factory=dict)
    # For CALENDAR frames only: the window (``FrameResult.window_start``) each
    # ``last_dominant`` entry was reported for. A restart that straddles a roll
    # (yesterday/week/month) must not re-seed the previous period's dominant as an
    # incumbent of the new one (F-22). Empty on a legacy store (missing key) — a
    # calendar dominant with no recorded window is then treated as stale once.
    last_dominant_window: dict[str, str] = field(default_factory=dict)
    # The min_state_duration (glitch threshold) the closed-day daily buckets were
    # LAST built with. Persisted so an options edit that changes the threshold can
    # detect stale buckets across a restart and re-backfill them with the new
    # value (H1) — closed-day buckets written under the old threshold would
    # otherwise mix silently with new-threshold folds. ``None`` on a fresh/legacy
    # ledger; the coordinator seeds it on first build.
    built_min_state_duration: float | None = None

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> TrackerLedger:
        """Build from a raw dict, dropping malformed buckets/rows."""
        daily: dict[str, dict[str, dict[str, Any]]] = {}
        for day, states in (d.get("daily") or {}).items():
            if not isinstance(states, dict):
                continue
            day_bucket: dict[str, dict[str, Any]] = {}
            for state, row in states.items():
                if not isinstance(row, dict):
                    continue
                try:
                    key = str(state).lower()
                    secs = float(row.get("secs", 0.0))
                    count = int(row.get("count", 0))
                    existing = day_bucket.setdefault(key, {"secs": 0.0, "count": 0})
                    existing["secs"] += secs
                    existing["count"] += count
                except (TypeError, ValueError):
                    continue
            if day_bucket:
                daily[str(day)] = day_bucket
        states_raw = d.get("states")
        target_raw = d.get("target")
        built = d.get("built_min_state_duration")
        try:
            built_min_state_duration = float(built) if built is not None else None
        except (TypeError, ValueError):
            built_min_state_duration = None
        # ``.get(..., {})`` so a legacy store written before these fields loads
        # clean with empty dicts — no STORAGE_VERSION bump (§8). Coerce to
        # {str: str}, dropping malformed rows (mirrors the daily-bucket contract).
        last_entered = _str_map(d.get("last_entered"))
        last_exited = _str_map(d.get("last_exited"))
        last_dominant = _str_map(d.get("last_dominant"))
        last_dominant_window = _str_map(d.get("last_dominant_window"))
        raw_last_state = d.get("last_state")
        return cls(
            entity_id=str(d.get("entity_id", "")),
            mode=str(d.get("mode", "")),
            states=[str(s).lower() for s in states_raw]
            if isinstance(states_raw, list)
            else None,
            target=[str(s).lower() for s in target_raw]
            if isinstance(target_raw, list)
            else None,
            daily=daily,
            last_state=raw_last_state.lower()
            if isinstance(raw_last_state, str)
            else None,
            last_changed_ts=d.get("last_changed_ts"),
            last_updated_day=d.get("last_updated_day"),
            last_entered=last_entered,
            last_exited=last_exited,
            last_dominant=last_dominant,
            last_dominant_window=last_dominant_window,
            built_min_state_duration=built_min_state_duration,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "mode": self.mode,
            "states": list(self.states) if self.states is not None else None,
            "target": list(self.target) if self.target is not None else None,
            "daily": {
                day: {state: dict(row) for state, row in states.items()}
                for day, states in self.daily.items()
            },
            "last_state": self.last_state,
            "last_changed_ts": self.last_changed_ts,
            "last_updated_day": self.last_updated_day,
            "last_entered": dict(self.last_entered),
            "last_exited": dict(self.last_exited),
            "last_dominant": dict(self.last_dominant),
            "last_dominant_window": dict(self.last_dominant_window),
            "built_min_state_duration": self.built_min_state_duration,
        }


@dataclass
class StoredData:
    """Root persisted document — one ledger per config entry (§6.2)."""

    version: int = 1
    trackers: dict[str, TrackerLedger] = field(default_factory=dict)

    @classmethod
    def empty(cls) -> StoredData:
        return cls(version=1, trackers={})

    @classmethod
    def from_dict(cls, d: dict[str, Any] | None) -> StoredData:
        """Build from a raw dict, dropping malformed tracker rows."""
        if not d:
            return cls.empty()
        trackers_raw = d.get("trackers") or {}
        trackers: dict[str, TrackerLedger] = {}
        for key, row in trackers_raw.items():
            if not isinstance(row, dict):
                continue
            try:
                trackers[str(key)] = TrackerLedger.from_dict(row)
            except (TypeError, ValueError, KeyError):
                continue
        try:
            version = int(d.get("version", 1))
        except (TypeError, ValueError):
            version = 1
        return cls(version=version, trackers=trackers)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "trackers": {k: v.to_dict() for k, v in self.trackers.items()},
        }
