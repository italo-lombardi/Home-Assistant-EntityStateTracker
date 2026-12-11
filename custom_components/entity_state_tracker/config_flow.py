"""Config flow for Entity State Tracker integration."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_NAME, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector

from .const import (
    CONF_ENABLE_COMPLIANCE,
    CONF_ENTITY,
    CONF_FRAMES,
    CONF_MIN_STATE_DURATION,
    CONF_MODE,
    CONF_STATES,
    CONF_TARGET,
    CONF_TARGET_THRESHOLD,
    DEFAULT_FRAMES,
    DEFAULT_MIN_STATE_DURATION,
    DOMAIN,
    FRAMES,
    MODE_ALL,
    MODE_SPECIFIC,
)
from .helpers import (
    compose_frame_key,
    custom_notice_localized,
    frame_label_localized,
    is_custom_frame,
    match_state,
    normalize_state,
    parse_custom_frame,
    zone_label_map,
)

_LOGGER = logging.getLogger(__name__)

# Domains whose state, while the entity is inside a zone, IS that zone's friendly
# name (plus the "home"/"not_home" literals). Only these get zone-aware resolution
# of a typed state — a climate/vacuum state ("cleaning") has no zone meaning.
_ZONE_STATE_DOMAINS = ("person", "device_tracker")

# Cap on the RECORDER-derived distinct seen states offered as prefilled options.
# A numeric entity (e.g. an input_number cycling through hundreds of distinct
# float values) would otherwise flood the SelectSelector. The cap applies ONLY
# to the recorder-derived set — the current live state and the always-offered
# ``unavailable``/``unknown`` are added on top. custom_value=True still lets the
# user type any state omitted by the cap.
# Recorder rows scanned per prefill (F-32), newest first. ponytail: a recorder
# that applies ``limit`` before the descending sort would scan the OLDEST rows
# instead — still bounded, only the suggestions get staler.
_SEEN_PREFILL_ROWS = 5000
_SEEN_PREFILL_CAP = 50

# Transient config-flow keys (stripped before async_create_entry).
_KEY_ENTITY = f"_{CONF_ENTITY}"
_KEY_MODE = f"_{CONF_MODE}"
_KEY_STATES = f"_{CONF_STATES}"
_KEY_NAME = f"_{CONF_NAME}"
# In-progress frame flags/tail stashed across the custom-frame loop (#61).
_KEY_FLAGS = "_frame_flags"
_KEY_TAIL = "_frame_tail"
# Ordered list of frame keys the user added/folded IN the loop this session —
# drives the step's running tally + notice (a fold appears even if it re-enabled
# an already-on built-in).
_KEY_LOOP_ADDED = "_frame_loop_added"


def _to_label(state: str, zone_names: dict[str, str] | None = None) -> str:
    """Human-readable label for a raw state key — mirrors card toLabel().

    A key that matches a LIVE zone's friendly name (via ``zone_names``) is shown
    with that real name — never re-cased, so "Zone … (Suffix)" keeps its inner
    caps. Everything else capitalises the first letter of each whitespace-
    separated word only, so apostrophes ("st. john's") don't produce mid-word
    capitals.
    """
    if zone_names:
        real = zone_names.get(normalize_state(state))
        if real is not None:
            return real
    return " ".join(w.capitalize() for w in state.replace("_", " ").split())


def _live_zone_names(hass: HomeAssistant, source_entity_id: str) -> dict[str, str]:
    """Map each live zone's state key → its friendly name (see helpers).

    Empty for a non-``person``/``device_tracker`` source: only those domains
    report a zone name as state, so a climate/vacuum state that merely collides
    with a zone's name must not be relabelled (same gate as ``_resolve_states``).
    """
    if source_entity_id.split(".", 1)[0] not in _ZONE_STATE_DOMAINS:
        return {}
    return zone_label_map(
        [
            z.attributes.get("friendly_name") or z.entity_id.split(".", 1)[1]
            for z in hass.states.async_all("zone")
        ]
    )


def _state_options(
    states: list[str], zone_names: dict[str, str] | None = None
) -> list[dict[str, str]]:
    """Convert lowercase state list to [{value, label}] selector options."""
    return [{"value": s, "label": _to_label(s, zone_names)} for s in states]


def _seen_states_schema(
    seen: list[str], zone_names: dict[str, str] | None = None
) -> Any:
    """SelectSelector for tracked states, prefilled with seen states."""
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=_state_options(seen, zone_names),
            multiple=True,
            custom_value=True,
        )
    )


def _target_selector(
    options: list[str], zone_names: dict[str, str] | None = None
) -> Any:
    """SelectSelector for the compliance target set."""
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=_state_options(options, zone_names),
            multiple=True,
            custom_value=True,
        )
    )


def _threshold_selector() -> Any:
    """Optional 0–100 percentage threshold."""
    return selector.NumberSelector(
        selector.NumberSelectorConfig(min=0, max=100, step=1, unit_of_measurement="%")
    )


def _min_duration_selector() -> Any:
    """Glitch-filter seconds (BOX so 0 stays 0)."""
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=0,
            step=1,
            unit_of_measurement="s",
            mode=selector.NumberSelectorMode.BOX,
        )
    )


def _frames_schema(
    defaults: dict[str, bool],
    current: dict[str, Any],
    existing_custom: list[str] | None = None,
    language: str | None = None,
) -> dict[Any, Any]:
    """Shared tail: a BooleanSelector per predefined frame, the custom-frame
    add (number + unit) and remove widgets, and min_duration.

    ``defaults`` maps each predefined frame to its on/off default; ``current``
    supplies stored values (options-flow edit) and falls back to those defaults.
    ``existing_custom`` is the entry's current custom-frame keys (e.g.
    ``["12h", "3d"]``) — used to populate the remove multi-select; empty/None on
    the create flow (nothing to remove yet). ``language`` localizes the
    remove-list option labels (HA server language).
    """
    schema: dict[Any, Any] = {}
    for frame in FRAMES:
        schema[vol.Optional(frame, default=current.get(frame, defaults[frame]))] = (
            selector.BooleanSelector()
        )
    # Custom rolling frames (#61): a toggle (default OFF) below the predefined
    # frames. When ON, submitting routes to the repeating `custom_frame` step
    # where the user adds each custom window one at a time (number + translated
    # unit), mirroring EntityGuard's add-condition loop. The remove multi-select
    # for EXISTING custom frames stays on this page.
    schema[vol.Optional("add_custom_frames", default=False)] = (
        selector.BooleanSelector()
    )
    if existing_custom:
        schema[vol.Optional("remove_custom_frames", default=[])] = (
            selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        selector.SelectOptionDict(
                            value=k, label=frame_label_localized(k, language)
                        )
                        for k in existing_custom
                    ],
                    multiple=True,
                )
            )
        )
    schema[
        vol.Optional(
            CONF_MIN_STATE_DURATION,
            default=current.get(CONF_MIN_STATE_DURATION, DEFAULT_MIN_STATE_DURATION),
        )
    ] = _min_duration_selector()
    return schema


def _custom_frame_schema() -> vol.Schema:
    """Schema for ONE iteration of the repeating custom-frame add step (#61).

    Number magnitude (0 = done) + translated unit + an ``add_another`` toggle.
    Empty/0 submit ends the loop; a valid magnitude accumulates and loops while
    add_another. The running count/summary live in description_placeholders.
    """
    return vol.Schema(
        {
            vol.Optional("custom_magnitude", default=0): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=525600, step=1, mode=selector.NumberSelectorMode.BOX
                )
            ),
            vol.Optional("custom_unit", default="h"): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=["m", "h", "d", "w"],
                    translation_key="custom_unit",
                )
            ),
            vol.Optional("add_another", default=False): selector.BooleanSelector(),
        }
    )


def _split_frames(
    user_input: dict[str, Any], existing_custom: list[str] | None = None
) -> tuple[dict[str, bool], dict[str, Any]]:
    """Split a frames-step submission into (frame-flag dict, tail).

    ``CONF_FRAMES`` is stored as ``{frame: bool}`` — predefined toggles plus any
    accumulated custom keys. ``existing_custom`` carries the entry's current
    custom keys forward (a save must not wipe them), minus any ticked in
    ``remove_custom_frames``. Adding NEW custom frames happens in the separate
    repeating ``custom_frame`` step (see :func:`_apply_custom_add`), not here.
    """
    flags = {frame: bool(user_input.get(frame)) for frame in FRAMES}

    # Carry existing custom keys forward, honoring the remove list. Removed keys
    # are dropped entirely (not kept as dead `{key: False}` cruft).
    to_remove = set(user_input.get("remove_custom_frames") or [])
    for key in existing_custom or []:
        if key not in to_remove:
            flags[key] = True

    tail = {
        CONF_MIN_STATE_DURATION: int(
            user_input.get(CONF_MIN_STATE_DURATION, DEFAULT_MIN_STATE_DURATION)
        ),
    }
    return flags, tail


def _apply_custom_add(
    flags: dict[str, bool], user_input: dict[str, Any]
) -> tuple[str, str | None]:
    """Apply ONE iteration of the repeating custom-frame step to ``flags``.

    Returns ``(outcome, detail)``:
    - ``("empty", None)`` — magnitude 0/absent → end the loop.
    - ``("error", "invalid_custom_frame")`` — malformed/out-of-range → re-show.
    - ``("folded", key)`` — the typed key exactly matches a predefined frame
      (e.g. ``24h``); that built-in is enabled (``detail`` = the built-in key).
      The step shows an explicit "matches a built-in frame" notice so the fold
      is acknowledged even when that built-in was already on (a no-op enable
      would otherwise read as "nothing happened").
    - ``("added", key)`` — a new custom frame was enabled (``detail`` = its key).
    - ``("exists", key)`` — that custom frame is already enabled; no change.
    """
    raw = user_input.get("custom_magnitude") or 0
    if raw != int(raw):
        # 0.5 must not floor to 0 (the loop terminator) and end the flow silently.
        return "error", "invalid_custom_frame"
    magnitude = int(raw)
    if magnitude < 1:
        return "empty", None  # loop terminator
    key = compose_frame_key(magnitude, user_input.get("custom_unit", "h"))
    # Fold ONLY on an exact STRING match of a predefined key — NOT on equal
    # seconds. A custom typed as "24h" IS the built-in 24h frame → fold into it
    # (no duplicate of a shipped sensor). But "1440m" (also 86400s) is KEPT as a
    # custom "Last 1440 minutes": choosing minutes is a deliberate preference, and
    # the key is the entity_id identity, so we never silently rewrite the user's
    # chosen unit into a different one. (Deliberate product decision — see
    # BEHAVIOR_REFERENCE.md §1; do not "optimize" this to seconds-based folding.)
    if key in FRAMES:
        flags[key] = True
        return "folded", key
    if parse_custom_frame(key) is None:
        return "error", "invalid_custom_frame"
    if flags.get(key):
        # Already one of the entry's frames: nothing changes, so don't report
        # (or count) it as added (F-33).
        return "exists", key
    flags[key] = True
    return "added", key


def _custom_loop_placeholders(
    added: list[str],
    last_action: str | None,
    last_key: str | None,
    language: str | None = None,
) -> dict[str, str]:
    """Description placeholders for the repeating custom-frame step.

    ``added`` is the ordered list of frame keys the user acted on this loop
    session (customs added + built-ins folded into). The running tally counts
    ONLY genuine custom frames — a folded built-in (``24h``) is NOT a "custom
    frame added", so it is excluded from the count/summary and acknowledged by
    the notice instead (otherwise the tally would contradict the notice by
    calling a built-in a custom frame). ``last_action``/``last_key`` drive the
    one-line notice for the most recent submit: a fold says "matches a built-in
    frame", a real add says "Added …", a repeat of an existing custom frame says
    so. Frame names and the notice sentence localize to ``language`` (HA server
    language).
    """
    customs = [k for k in added if is_custom_frame(k)]
    count = len(customs)
    summary = (
        ", ".join(frame_label_localized(k, language) for k in customs)
        if customs
        else "—"
    )
    if last_action in ("folded", "added", "exists") and last_key is not None:
        notice = custom_notice_localized(
            last_action, frame_label_localized(last_key, language), language
        )
    else:
        notice = ""
    return {"count": str(count), "summary": summary, "notice": notice}


def _custom_frame_form(
    added: list[str],
    last_action: str | None,
    last_key: str | None,
    errors: dict[str, str],
    language: str | None = None,
) -> dict[str, Any]:
    """``async_show_form`` kwargs for the repeating custom-frame step.

    Shared by BOTH the create and options flows so the two render identically
    (same step_id, schema, tally + notice) — a single source for the loop form.
    """
    return {
        "step_id": "custom_frame",
        "data_schema": _custom_frame_schema(),
        "errors": errors,
        "description_placeholders": _custom_loop_placeholders(
            added, last_action, last_key, language
        ),
    }


async def _async_seen_states(hass: HomeAssistant, entity_id: str) -> list[str]:
    """Best-effort list of states seen for an entity (current + recorder), lowercased.

    Recorder query runs on the recorder executor and degrades to just the current
    state if the recorder is unavailable. The returned list is:

    ``[real states (live + recorder-distinct) sorted alphabetically,
    unavailable, unknown]``

    — deduped, in that order. The recorder-derived distinct states are capped at
    ``_SEEN_PREFILL_CAP`` (most-recent kept) so a numeric entity with hundreds of
    distinct values can't flood the selector; the current live state is pulled
    out BEFORE the cap so it ALWAYS survives even when the recorder set exceeds
    the cap, then folded back into the alphabetical sort. ``unavailable`` and
    ``unknown`` are ALWAYS offered last (unavailable before unknown), on top of
    the cap, because entities routinely pass through them (startup, source
    outage) and tracking them is a common ask but they are filtered from the
    live/recorder scan. ``custom_value=True`` on the selector lets the user type
    any omitted state.
    """
    live: str | None = None
    state = hass.states.get(entity_id)
    if state is not None and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        live = state.state.lower()

    from datetime import timedelta

    from homeassistant.components.recorder import get_instance, history
    from homeassistant.util import dt as dt_util

    now = dt_util.utcnow()
    start = now - timedelta(days=10)

    def _distinct() -> list[str]:
        # F-32: newest rows first, bounded — a per-second sensor would otherwise
        # materialise ~860k States per form render. Reversed back to oldest-first.
        changes = history.state_changes_during_period(
            hass,
            start,
            now,
            entity_id,
            no_attributes=True,
            descending=True,
            limit=_SEEN_PREFILL_ROWS,
        )
        return [s.state.lower() for s in reversed(changes.get(entity_id, []))]

    recorder: list[str] = []
    try:
        instance = get_instance(hass)  # raises if recorder not set up
        recorder = await instance.async_add_executor_job(_distinct)
    except Exception as err:  # noqa: BLE001 - recorder absent/failed: prefill is best-effort
        _LOGGER.debug("State prefill for %s skipped: %s", entity_id, err)

    # Cap the RECORDER-derived distinct set only — never the live state. Recorder
    # history arrives oldest-first, so a straight dedup keeps chronological order;
    # the cap trims from the FRONT (oldest) to keep the most-recent
    # ``_SEEN_PREFILL_CAP`` distinct states. Drop unavailable/unknown (and the
    # live state, re-prepended below) here: unavailable/unknown are ALWAYS
    # re-appended at the tail in a fixed order, so a recorder scan that surfaced
    # them must not pin them mid-list. Excluding the live state before the cap
    # guarantees the CURRENT state survives even for an entity with >cap distinct
    # recorder states (else the front-trim would drop the index-0 live state and
    # violate this function's ``[current live state, ...]`` contract).
    distinct = [
        s
        for s in dict.fromkeys(recorder)
        if s not in (STATE_UNAVAILABLE, STATE_UNKNOWN) and s != live
    ]
    if len(distinct) > _SEEN_PREFILL_CAP:
        distinct = distinct[-_SEEN_PREFILL_CAP:]

    # Offer the real states alphabetically (live + recorder-distinct, sorted),
    # then always offer "unavailable" then "unknown" (in that order) as the LAST
    # two options: entities routinely pass through both and they are filtered from
    # the current-state check above, so seed them explicitly. Sorting the real
    # states — rather than live-first, chronological — matches the card's tracked-
    # states display sort; unavailable/unknown stay pinned last regardless.
    head = [live] if live is not None else []
    real = sorted(dict.fromkeys([*head, *distinct]))
    # For a person/device_tracker, "home" and "not_home" are the zone specials HA
    # emits (in zone.home / in no zone). They may not appear in recent history, so
    # always offer them — like the unavailable/unknown tail — deduped against the
    # real set. Zone friendly names the user wants are typed/resolved via zones.
    specials: list[str] = []
    if entity_id.split(".", 1)[0] in _ZONE_STATE_DOMAINS:
        specials = [s for s in ("home", "not_home") if s not in real]
    return [*real, *specials, STATE_UNAVAILABLE, STATE_UNKNOWN]


def _zone_state_map(hass: HomeAssistant) -> dict[str, str]:
    """Map every zone's identifiers → the state a tracker reports inside it.

    A ``person``/``device_tracker`` entity, while inside a zone, reports that
    zone's FRIENDLY NAME as its state (and the literal ``home`` for ``zone.home``,
    ``not_home`` when in no zone). So to turn a user-typed zone reference into the
    string the entity will actually emit, we map each zone's friendly name, its
    ``entity_id``, and its object_id (all canonicalised) → the emitted state.

    ``zone.home`` is special-cased to the ``home`` literal, not its friendly name
    ("Home"), because HA reports ``home`` (lowercase literal) for the home zone.
    """
    out: dict[str, str] = {}
    for state in hass.states.async_all("zone"):
        entity_id = state.entity_id  # "zone.dublin_city_center_usc"
        object_id = entity_id.split(".", 1)[1]
        friendly = state.attributes.get("friendly_name") or object_id
        emitted = "home" if entity_id == "zone.home" else friendly
        emitted_stored = normalize_state(emitted)
        # All the ways a user might refer to this zone → the emitted state.
        for key in (friendly, entity_id, object_id):
            out[normalize_state(key)] = emitted_stored
    return out


def _resolve_state(
    raw: str,
    seen: list[str],
    zone_map: dict[str, str],
) -> str:
    """Snap a user-selected/typed state to the string the entity actually emits.

    Order (ground truth first):

    1. ``match_state`` against ``seen`` — the recorder/live states the entity has
       really reported. A real recorded state always wins (its exact separators
       and case are authoritative).
    2. Zone map — only reached when the entity has never yet been in that zone
       (not in history). A typed zone friendly_name / ``zone.x`` id / object_id
       resolves to the state the entity WILL emit there.
    3. Fallback — the canonicalised typed value as-is. The runtime match (Layer 2)
       still catches it once the entity emits the matching form; the first-refresh
       heal re-snaps it later if a real match appears.

    Zone resolution is best-effort config-time convenience: if the zone is absent
    at config time, or its friendly_name is later renamed, the stored value can
    drift. Case/separator drift is covered by the runtime normalize + the heal;
    a full rename is not (same limitation as any label-based config).
    """
    real = match_state(raw, seen)
    if real is not None:
        return real
    zoned = zone_map.get(normalize_state(raw))
    if zoned is not None:
        return zoned
    return normalize_state(raw)


def _resolve_states(
    hass: HomeAssistant,
    source_entity_id: str,
    raw_states: list[str],
    seen: list[str],
) -> list[str]:
    """Resolve + dedup a list of user states against seen + (gated) zones.

    Zone resolution applies ONLY when the tracked entity is a ``person`` or
    ``device_tracker`` (the domains whose state is a zone name); every other
    domain just snaps to the seen-set / canonical form. Dedup is on the resolved
    values so two inputs that resolve to the same real state collapse to one. A
    value that canonicalises to empty (e.g. a stray ``"___"``) is dropped — a
    blank state name is never a real tracked state.
    """
    domain = source_entity_id.split(".", 1)[0]
    zone_map = _zone_state_map(hass) if domain in _ZONE_STATE_DOMAINS else {}
    resolved = [_resolve_state(s, seen, zone_map) for s in raw_states]
    return list(dict.fromkeys(s for s in resolved if s))


class EntityStateTrackerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Entity State Tracker."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._data: dict[str, Any] = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Step 1: pick the entity to track."""
        if user_input is not None:
            self._data[_KEY_ENTITY] = user_input[CONF_ENTITY]
            name = (user_input.get(CONF_NAME) or "").strip()
            if name:
                self._data[_KEY_NAME] = name
            return await self.async_step_mode()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ENTITY): selector.EntitySelector(
                        selector.EntitySelectorConfig()
                    ),
                    vol.Optional(CONF_NAME): selector.TextSelector(
                        selector.TextSelectorConfig()
                    ),
                }
            ),
        )

    async def async_step_mode(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Step 2: the branch point — specific states or all states."""
        return self.async_show_menu(
            step_id="mode",
            menu_options=[MODE_SPECIFIC, MODE_ALL],
        )

    async def async_step_specific_states(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Specific leg entry — the menu routes here for the specific mode."""
        self._data[_KEY_MODE] = MODE_SPECIFIC
        return await self.async_step_specific(user_input)

    async def async_step_all_states(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """All-states leg — no state pick, no compliance; straight to the tail."""
        self._data[_KEY_MODE] = MODE_ALL
        return await self.async_step_frames()

    async def async_step_specific(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Specific leg: choose states, optionally enable compliance."""
        errors: dict[str, str] = {}

        if user_input is not None:
            raw = [s for s in user_input.get(CONF_STATES, []) if s.strip()]
            # Snap each selected/typed state to the string the entity really
            # emits: a recorded state wins; else a typed zone reference resolves
            # to its emitted state (person/device_tracker only). Emptiness is
            # judged AFTER resolving: "___" survives strip() but resolves to
            # nothing (F-30).
            entity_id = self._data[_KEY_ENTITY]
            resolved = (
                _resolve_states(
                    self.hass,
                    entity_id,
                    raw,
                    await _async_seen_states(self.hass, entity_id),
                )
                if raw
                else []
            )
            if not resolved:
                errors[CONF_STATES] = "no_states_selected"
            else:
                self._data[_KEY_STATES] = resolved
                if user_input.get(CONF_ENABLE_COMPLIANCE):
                    return await self.async_step_compliance()
                return await self.async_step_frames()

        seen = await _async_seen_states(self.hass, self._data[_KEY_ENTITY])
        return self.async_show_form(
            step_id="specific",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_STATES, default=(user_input or {}).get(CONF_STATES, seen)
                    ): _seen_states_schema(
                        seen, _live_zone_names(self.hass, self._data[_KEY_ENTITY])
                    ),
                    vol.Optional(
                        CONF_ENABLE_COMPLIANCE,
                        default=(user_input or {}).get(CONF_ENABLE_COMPLIANCE, False),
                    ): selector.BooleanSelector(),
                }
            ),
            errors=errors,
        )

    async def async_step_compliance(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Specific leg: declare the compliance target set + optional threshold."""
        errors: dict[str, str] = {}

        if user_input is not None:
            raw = [s for s in user_input.get(CONF_TARGET, []) if s.strip()]
            threshold = user_input.get(CONF_TARGET_THRESHOLD)
            # The threshold selector already clamps to 0–100; only presence matters.
            # Target states have the same separator-mismatch class as tracked
            # states — snap them to real emitted states too; judge emptiness on
            # the resolved list (F-30).
            entity_id = self._data[_KEY_ENTITY]
            resolved = (
                _resolve_states(
                    self.hass,
                    entity_id,
                    raw,
                    await _async_seen_states(self.hass, entity_id),
                )
                if raw
                else []
            )
            if not resolved:
                errors[CONF_TARGET] = "no_target_selected"
            else:
                self._data[CONF_TARGET] = resolved
                if threshold is not None:
                    self._data[CONF_TARGET_THRESHOLD] = threshold
                return await self.async_step_frames()

        # The compliance target is independent of the tracked states: scoring
        # runs against the entity's full state breakdown, so a desired state you
        # do not otherwise track (e.g. `off`) is a valid target. Offer the full
        # seen-states list (recorder + current + `unknown`) unioned with the
        # tracked states — so tracked states always appear even if not in recent
        # history — and prefill with the tracked states as a convenience.
        tracked = self._data.get(_KEY_STATES, [])
        seen = await _async_seen_states(self.hass, self._data[_KEY_ENTITY])
        options = list(dict.fromkeys([*tracked, *seen]))
        return self.async_show_form(
            step_id="compliance",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_TARGET, default=tracked): _target_selector(
                        options,
                        _live_zone_names(self.hass, self._data[_KEY_ENTITY]),
                    ),
                    vol.Optional(CONF_TARGET_THRESHOLD): _threshold_selector(),
                }
            ),
            errors=errors,
        )

    async def async_step_frames(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Predefined-frame toggles + glitch filter. Routes to the custom-frame
        loop when the user ticked ``add_custom_frames``, else creates the entry."""
        errors: dict[str, str] = {}

        if user_input is not None:
            flags, tail = _split_frames(user_input)
            if not any(flags.values()) and not user_input.get("add_custom_frames"):
                # No predefined frame AND not heading into the custom loop — the
                # loop could still add the only frame, so only error when it's off.
                errors["base"] = "no_frames_selected"
            else:
                self._data[_KEY_FLAGS] = flags
                self._data[_KEY_TAIL] = tail
                self._data[_KEY_LOOP_ADDED] = []  # frames added/folded in the loop
                if user_input.get("add_custom_frames"):
                    return await self.async_step_custom_frame()
                return self._finalize_create()

        defaults = {frame: frame in DEFAULT_FRAMES for frame in FRAMES}
        return self.async_show_form(
            step_id="frames",
            data_schema=vol.Schema(
                _frames_schema(
                    defaults, user_input or {}, language=self.hass.config.language
                )
            ),
            errors=errors,
        )

    async def async_step_custom_frame(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Repeating custom-frame add step (#61). One window per iteration
        (number + translated unit); ``add_another`` loops; an empty (0) magnitude
        ends the loop. Mirrors EntityGuard's add-condition loop."""
        errors: dict[str, str] = {}
        flags: dict[str, bool] = self._data[_KEY_FLAGS]
        added: list[str] = self._data[_KEY_LOOP_ADDED]
        last_action: str | None = None
        last_key: str | None = None

        if user_input is not None:
            outcome, detail = _apply_custom_add(flags, user_input)
            if outcome == "error":
                errors["custom_magnitude"] = "invalid_custom_frame"
            elif outcome == "empty":
                if not any(flags.values()):
                    errors["base"] = "no_frames_selected"
                else:
                    return self._finalize_create()
            else:  # "added", "folded" or "exists"
                last_action, last_key = outcome, detail
                if outcome != "exists" and detail is not None and detail not in added:
                    added.append(detail)
                if not user_input.get("add_another"):
                    return self._finalize_create()
                # add_another → fall through to re-show the form

        return self.async_show_form(
            **_custom_frame_form(
                added, last_action, last_key, errors, self.hass.config.language
            )
        )

    def _finalize_create(self) -> ConfigFlowResult:
        """Build the entry data from the stashed flags/tail and create it."""
        flags: dict[str, bool] = self._data[_KEY_FLAGS]
        tail: dict[str, Any] = self._data[_KEY_TAIL]
        mode = self._data[_KEY_MODE]
        entity_id = self._data[_KEY_ENTITY]
        states = self._data.get(_KEY_STATES, [])

        # No unique_id / duplicate guard: multiple trackers on the same entity are
        # allowed (different states, name, or just a second tracker). Each entry
        # has its own entry_id; HA numbers any repeated entity_ids automatically.
        data: dict[str, Any] = {
            CONF_ENTITY: entity_id,
            CONF_MODE: mode,
            CONF_FRAMES: flags,
            **tail,
        }
        if mode == MODE_SPECIFIC:
            data[CONF_STATES] = states
            if CONF_TARGET in self._data:
                data[CONF_ENABLE_COMPLIANCE] = True
                data[CONF_TARGET] = self._data[CONF_TARGET]
                if CONF_TARGET_THRESHOLD in self._data:
                    data[CONF_TARGET_THRESHOLD] = self._data[CONF_TARGET_THRESHOLD]

        # Custom name from step 1 sets the config/device title; falls back to the
        # entity_id prettified + the tracker mode so two trackers on the same
        # entity (specific vs all-states) stay distinguishable. No integration
        # prefix (the device already sits under it). id/slug unaffected.
        custom_name = self._data.get(_KEY_NAME)
        if custom_name:
            title = custom_name
        else:
            base = entity_id.split(".", 1)[-1].replace("_", " ").title()
            kind = "All States" if mode == MODE_ALL else "Specific States"
            title = f"{base} ({kind})"
        return self.async_create_entry(title=title, data=data)

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: ConfigEntry,
    ) -> EntityStateTrackerOptionsFlow:
        """Get the options flow for this handler."""
        return EntityStateTrackerOptionsFlow()


class EntityStateTrackerOptionsFlow(OptionsFlow):
    """Handle options for Entity State Tracker — within-mode edits only.

    Editable: frames, min_state_duration, the tracked-states set (specific mode),
    and (when compliance is enabled) target / target_threshold. Entity and mode
    are fixed — changing those means a new tracker. Editing tracked states
    recomputes history retroactively (the ledger stores every state's duration;
    tracked_states is only a read-time filter).
    """

    def __init__(self) -> None:
        """Hold the validated options + loop state across the custom-frame
        loop (#61)."""
        self._pending_options: dict[str, Any] = {}
        self._loop_added: list[str] = []

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the options."""
        errors: dict[str, str] = {}
        current = {**self.config_entry.data, **self.config_entry.options}
        has_compliance = bool(current.get(CONF_ENABLE_COMPLIANCE))
        tracked = current.get(CONF_STATES, [])
        # Entry's current custom rolling frames (#61) — carried forward on save
        # and offered in the remove multi-select. Match on "not a predefined
        # key" rather than is_custom_frame(): a stored key that has drifted out
        # of bounds (e.g. a future ceiling change, or a hand-edited store) must
        # still be visible/removable, not silently dropped on the next save.
        stored_frames = current.get(CONF_FRAMES, {})
        existing_custom = [k for k, v in stored_frames.items() if v and k not in FRAMES]

        if user_input is not None:
            flags, tail = _split_frames(user_input, existing_custom)
            options: dict[str, Any] = {CONF_FRAMES: flags, **tail}

            if not any(flags.values()) and not user_input.get("add_custom_frames"):
                errors["base"] = "no_frames_selected"

            # Resolve edited states/target to real emitted states, same as the
            # create flow. Fetch the seen-set once if either block needs it.
            source_entity = current[CONF_ENTITY]
            seen = (
                await _async_seen_states(self.hass, source_entity)
                if (tracked or has_compliance)
                else []
            )

            if tracked:  # specific mode: tracked states are editable + required
                raw = [s for s in user_input.get(CONF_STATES, []) if s.strip()]
                resolved = _resolve_states(self.hass, source_entity, raw, seen)
                if not resolved:  # judged after resolving (F-30)
                    errors[CONF_STATES] = "no_states_selected"
                else:
                    options[CONF_STATES] = resolved

            if has_compliance:
                raw_target = [s for s in user_input.get(CONF_TARGET, []) if s.strip()]
                threshold = user_input.get(CONF_TARGET_THRESHOLD)
                # The threshold selector already clamps to 0–100.
                resolved_target = _resolve_states(
                    self.hass, source_entity, raw_target, seen
                )
                if not resolved_target:  # judged after resolving (F-30)
                    errors[CONF_TARGET] = "no_target_selected"
                else:
                    options[CONF_TARGET] = resolved_target
                    # Always written, None when the field was cleared: options
                    # override data in the {**data, **options} merge, so an
                    # absent key would resurface the create-time threshold and
                    # the threshold could never be removed (F-08).
                    options[CONF_TARGET_THRESHOLD] = threshold

            if not errors:
                if user_input.get("add_custom_frames"):
                    # Stash the validated options + enter the custom-frame loop;
                    # the loop's finalize writes the entry.
                    self._pending_options = options
                    self._loop_added = []
                    return await self.async_step_custom_frame()
                return self.async_create_entry(title="", data=options)

        # Frame booleans default from what the tracker currently tracks; the
        # tail setting comes straight from stored data/options (falling back to
        # the shared default inside _frames_schema when absent). Only predefined
        # frames are checkboxes; custom frames are managed via the remove list.
        frame_current: dict[str, Any] = {
            frame: bool(stored_frames.get(frame)) for frame in FRAMES
        }
        frame_current[CONF_MIN_STATE_DURATION] = current.get(
            CONF_MIN_STATE_DURATION, DEFAULT_MIN_STATE_DURATION
        )
        schema: dict[Any, Any] = dict(
            _frames_schema(
                {frame: frame in DEFAULT_FRAMES for frame in FRAMES},
                frame_current,
                existing_custom,
                self.hass.config.language,
            )
        )

        if tracked:  # specific mode — all-states entries have no tracked set.
            # Offer the current tracked set as options; custom_value=True still
            # lets the user type any state not currently tracked. Editing this
            # recomputes history retroactively (the ledger stores every state;
            # tracked_states is only a read-time filter).
            schema[vol.Optional(CONF_STATES, default=tracked)] = _seen_states_schema(
                tracked, _live_zone_names(self.hass, current[CONF_ENTITY])
            )

        if has_compliance:
            # The saved target may include states that are not tracked (the
            # target is independent of the tracked set), so offer the union of
            # tracked states + the currently-saved target — guaranteeing every
            # saved target state is a selectable option. custom_value=True still
            # lets the user type any other state.
            target_options = list(
                dict.fromkeys([*tracked, *current.get(CONF_TARGET, [])])
            )
            schema[
                vol.Optional(CONF_TARGET, default=current.get(CONF_TARGET, tracked))
            ] = _target_selector(
                target_options, _live_zone_names(self.hass, current[CONF_ENTITY])
            )
            # suggested_value, not default: a default is re-injected by
            # voluptuous when the user empties the field, so clearing would
            # silently keep the old threshold (F-08).
            schema[
                vol.Optional(
                    CONF_TARGET_THRESHOLD,
                    description={"suggested_value": current.get(CONF_TARGET_THRESHOLD)},
                )
            ] = _threshold_selector()

        data_schema = vol.Schema(schema)
        if user_input is not None:
            # Re-render after a validation error with what the user typed, not
            # the stored values, so their other edits survive (P-10). A cleared
            # threshold is an ABSENT key, and an absent key leaves the stored
            # suggestion in place — so pass its None explicitly (F-08).
            # (An extra key is ignored when the schema has no threshold field.)
            typed = {
                **user_input,
                CONF_TARGET_THRESHOLD: user_input.get(CONF_TARGET_THRESHOLD),
            }
            data_schema = self.add_suggested_values_to_schema(data_schema, typed)
        return self.async_show_form(
            step_id="init",
            data_schema=data_schema,
            errors=errors,
        )

    async def async_step_custom_frame(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Repeating custom-frame add step (#61), options flow — same loop as the
        create flow. Accumulates into the stashed options' CONF_FRAMES; empty
        magnitude ends the loop, ``add_another`` continues it."""
        errors: dict[str, str] = {}
        flags: dict[str, bool] = self._pending_options[CONF_FRAMES]
        last_action: str | None = None
        last_key: str | None = None

        if user_input is not None:
            outcome, detail = _apply_custom_add(flags, user_input)
            if outcome == "error":
                errors["custom_magnitude"] = "invalid_custom_frame"
            elif outcome == "empty":
                if not any(flags.values()):
                    errors["base"] = "no_frames_selected"
                else:
                    return self.async_create_entry(title="", data=self._pending_options)
            else:  # "added", "folded" or "exists"
                last_action, last_key = outcome, detail
                if (
                    outcome != "exists"
                    and detail is not None
                    and detail not in self._loop_added
                ):
                    self._loop_added.append(detail)
                if not user_input.get("add_another"):
                    return self.async_create_entry(title="", data=self._pending_options)
                # add_another → fall through to re-show the form

        return self.async_show_form(
            **_custom_frame_form(
                self._loop_added,
                last_action,
                last_key,
                errors,
                self.hass.config.language,
            )
        )
