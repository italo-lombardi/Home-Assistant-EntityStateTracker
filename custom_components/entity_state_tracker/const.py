"""Constants for the Entity State Tracker integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Literal

from homeassistant.const import Platform

DOMAIN = "entity_state_tracker"

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR]

# Modes (config-flow branch point — §1)
MODE_SPECIFIC = "specific_states"
MODE_ALL = "all_states"
Mode = Literal["specific_states", "all_states"]

# Frames (canonical set — §1). Each frame is either calendar-aligned
# (bounded by local midnight/1st/Jan 1) or rolling (now − delta → now).
FrameKind = Literal["calendar", "rolling"]

FRAMES: dict[str, FrameKind] = {
    "today": "calendar",
    "yesterday": "calendar",
    "24h": "rolling",
    "week": "calendar",
    "last_week": "calendar",
    "7d": "rolling",
    "30d": "rolling",
    "month": "calendar",
    "last_month": "calendar",
    "year": "calendar",
    "365d": "rolling",
}

# Frames on by default; week/30d/month/year/365d exceed recorder retention and
# fill in over time (365d is the deepest — mostly ledger whole-day buckets).
DEFAULT_FRAMES = ["today", "yesterday", "24h", "7d"]

# Config flow keys
CONF_ENTITY = "entity"
CONF_MODE = "mode"
CONF_STATES = "states"
CONF_ENABLE_COMPLIANCE = "enable_compliance"
CONF_TARGET = "target"
CONF_TARGET_THRESHOLD = "target_threshold"
CONF_FRAMES = "frames"
CONF_MIN_STATE_DURATION = "min_state_duration"

# Defaults
DEFAULT_MIN_STATE_DURATION = 0  # seconds — glitch filter opt-in

# Storage (§8)
STORAGE_VERSION = 1
STORAGE_KEY_FMT = "entity_state_tracker.{entry_id}"

# Coordinator base-class poll cadence (§8) — advances open blocks.
SCAN_INTERVAL = timedelta(minutes=1)

# Prune ceiling: buckets older than this many days are dropped (§4).
LEDGER_MAX_DAYS = 400
# Distinct state keys kept per stored day (F-13). An all-states tracker on a
# high-cardinality entity (e.g. a numeric sensor) would otherwise grow the
# persisted ledger without bound. Past the cap a NEW state's time is not stored
# for that day (it reads as unaccounted once the day closes); states already in
# the day keep accruing. Open-day frames read the recorder and are unaffected.
LEDGER_DAY_STATE_CAP = 200

# Custom rolling-frame duration ceiling (days). A user-defined frame (e.g. 12h,
# 3d) may span at most this long — the deepest predefined frame (365d/year),
# kept safely below LEDGER_MAX_DAYS so a custom window's start never lands at the
# prune floor. The floor is SCAN_INTERVAL (1m); both are enforced in
# helpers.parse_custom_frame.
CUSTOM_FRAME_MAX_DAYS = 365

# Dominant-state hysteresis margin in percent of window (§4, guards R10).
DOMINANT_HYSTERESIS_PCT = 1.0

# Fresh calendar-window settling period: dominant/compliance edges are
# suppressed until a frame's window is at least this old, so the first poll of a
# new day/week/month/year cannot fire a phantom edge off a transient state that
# briefly leads a near-empty window (§6 named-trigger edge emission).
DOMINANT_SETTLE = SCAN_INTERVAL

# Bus event fired when an all-states tracker sees a previously unseen state (§2).
EVENT_NEW_STATE = "entity_state_tracker_new_state"

# Per-frame edge events backing the named automation triggers (§2). Fired from
# the coordinator's per-frame compute loop when a frame's verdict flips.
EVENT_DOMINANT_CHANGED = "entity_state_tracker_dominant_changed"
EVENT_COMPLIANT_ON = "entity_state_tracker_compliant_on"
EVENT_COMPLIANT_OFF = "entity_state_tracker_compliant_off"

# Scope-field keys for the trigger options (editor-settable). CONF_CONFIG_ENTRY_ID
# limits a trigger to one tracker; CONF_FRAME limits a per-frame trigger to one
# window. Both optional — blank = fire for any entry/frame.
CONF_CONFIG_ENTRY_ID = "config_entry_id"
CONF_FRAME = "frame"

# Translation keys per metric (§3, §12) — one per emitted entity kind.
TRANSLATION_KEY_DURATION = "duration"
TRANSLATION_KEY_PERCENT = "percent"
TRANSLATION_KEY_COMPLIANCE = "compliance"
TRANSLATION_KEY_BREAKDOWN = "breakdown"
TRANSLATION_KEY_CURRENTLY_IN_STATE = "currently_in_state"
TRANSLATION_KEY_COMPLIANT = "compliant"
