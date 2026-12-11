"""Shared pure helpers for Entity State Tracker.

Pure functions only — no HA I/O side effects, no storage. Callers (config flow,
engine, coordinator, sensor, card) share these so boundary/label/color logic has
a single source of truth.
"""

from __future__ import annotations

import re

from homeassistant.util import slugify

from .const import (
    CUSTOM_FRAME_MAX_DAYS,
    DOMAIN,
    FRAMES,
    SCAN_INTERVAL,
    TRANSLATION_KEY_BREAKDOWN,
    TRANSLATION_KEY_COMPLIANCE,
    TRANSLATION_KEY_COMPLIANT,
    TRANSLATION_KEY_CURRENTLY_IN_STATE,
    TRANSLATION_KEY_DURATION,
    TRANSLATION_KEY_PERCENT,
)
from .frame_labels_i18n import (
    CUSTOM_LABEL_I18N,
    CUSTOM_NOTICE_I18N,
    FRAME_LABELS_I18N,
)

# Human labels per frame. Plain nouns for calendar frames; the rolling frames
# name their span ("Last 24 hours"/"Last 7 days") without a "(rolling)" tag.
# "30d" is true rolling (now − 30 days → now), like 24h/7d/365d.
_FRAME_LABELS: dict[str, str] = {
    "today": "Today",
    "yesterday": "Yesterday",
    "24h": "Last 24 hours",
    "week": "This week",
    "last_week": "Last week",
    "7d": "Last 7 days",
    "30d": "Last 30 days",
    "month": "This month",
    "last_month": "Last month",
    "year": "This year",
    "365d": "Last 365 days",
}


# Custom rolling frames (§1, issue #61). A user may define arbitrary rolling
# windows as "<N><unit>" keys (e.g. "12h", "3d") alongside the predefined FRAMES.
# The unit table mirrors the suffix vocabulary of humanize_duration's
# _DURATION_REPS (w/d/h/m/s) so one vocab is single-sourced; "s" is intentionally
# excluded here (the 1-minute floor below makes sub-minute frames invalid).
_FRAME_UNIT_SECONDS: dict[str, int] = {"m": 60, "h": 3600, "d": 86400, "w": 604800}
# Human words per unit for the generated label ("Last 12 hours"), pluralized.
_FRAME_UNIT_WORD: dict[str, str] = {
    "m": "minute",
    "h": "hour",
    "d": "day",
    "w": "week",
}
# Magnitude is a positive integer with NO leading zero (so "012h" never aliases
# "12h" into a duplicate key via a hand-edited store); unit is one of m/h/d/w.
_CUSTOM_FRAME_RE = re.compile(r"^([1-9][0-9]*)([mhdw])$")  # ASCII only (P-05)
_CUSTOM_FRAME_MIN_SECONDS = int(SCAN_INTERVAL.total_seconds())  # 60s — one poll
_CUSTOM_FRAME_MAX_SECONDS = CUSTOM_FRAME_MAX_DAYS * 86400  # 365d


def parse_custom_frame(frame_key: str) -> int | None:
    """Parse a custom rolling-frame key ``"<N><unit>"`` to whole seconds, or None.

    Accepts an integer magnitude + a single lowercase unit (``m``/``h``/``d``/``w``)
    — ``"12h"`` → 43200. Returns ``None`` for anything malformed (``"12"``,
    ``"1.5h"``, ``"12H"``, ``"2mo"``, ``""``), below the 1-minute floor
    (``SCAN_INTERVAL`` — no sub-poll windows), or above the
    ``CUSTOM_FRAME_MAX_DAYS`` ceiling. Membership-NEUTRAL: it does not consult
    ``FRAMES``, so a predefined key like ``"24h"`` also parses here — collision
    handling is the caller's concern (see :func:`is_custom_frame`).
    """
    # fullmatch (not match): the `$` in a `re` pattern also matches just before a
    # trailing newline, so match("12h\n") would wrongly succeed — fullmatch pins
    # the whole string, keeping Python in lockstep with the card's strict JS regex.
    match = _CUSTOM_FRAME_RE.fullmatch(frame_key)
    if match is None:
        return None
    seconds = int(match.group(1)) * _FRAME_UNIT_SECONDS[match.group(2)]
    if seconds < _CUSTOM_FRAME_MIN_SECONDS or seconds > _CUSTOM_FRAME_MAX_SECONDS:
        return None
    return seconds


def compose_frame_key(magnitude: int, unit: str) -> str:
    """Build a custom-frame key from a magnitude + unit (``12``, ``"h"`` → ``"12h"``).

    THE single place a config-flow number+unit pair becomes a canonical key. The
    result is NOT validated here — the caller runs it through
    :func:`parse_custom_frame` to check bounds/format.
    """
    return f"{magnitude}{unit}"


def is_custom_frame(frame_key: str) -> bool:
    """True iff ``frame_key`` is a valid user-defined rolling frame, not predefined.

    A predefined key (in ``FRAMES``) is never custom — this bakes in the collision
    rule so a typed ``"24h"`` resolves to the predefined frame, never a duplicate.
    """
    return frame_key not in FRAMES and parse_custom_frame(frame_key) is not None


def is_rolling_frame(frame_key: str) -> bool:
    """True for a rolling frame — predefined rolling (24h/7d/30d/365d) or custom.

    Replaces the coordinator's hardcoded ``_ROLLING_FRAMES`` tuple so a custom key
    takes the same recorder-seam path as the predefined rolling frames.
    """
    return FRAMES.get(frame_key) == "rolling" or is_custom_frame(frame_key)


def _custom_frame_label(frame_key: str) -> str:
    """English label for a custom frame (``"12h"`` → "Last 12 hours").

    Matches the predefined rolling-frame style ("Last 24 hours"). This English
    form feeds the entity name's ``{frame}`` placeholder and the entity_id slug,
    which stay English in every locale. Display surfaces (config screens, the
    card, the ``frame_label`` attribute) use :func:`frame_label_localized`
    instead. ``frame_key`` MUST already parse (callers gate on
    :func:`parse_custom_frame` first) — one fullmatch, result used directly.
    """
    match = _CUSTOM_FRAME_RE.fullmatch(frame_key)
    assert match is not None  # caller contract: frame_key already parsed
    magnitude = int(match.group(1))
    word = _FRAME_UNIT_WORD[match.group(2)]
    plural = "" if magnitude == 1 else "s"
    return f"Last {magnitude} {word}{plural}"


def _strip_integration_prefix(label: str) -> str:
    """Drop a leading "Entity State Tracker" from a user/derived label.

    The device name prepends "Entity State Tracker — " and the entity_id prepends
    the ``entity_state_tracker`` DOMAIN, so a label that ALREADY starts with the
    integration name doubles it (``Entity State Tracker — Entity State Tracker …``
    / ``sensor.entity_state_tracker_entity_state_tracker_…``). Strip it once, in a
    single place, so both paths stay clean regardless of what the user types.
    Case/separator-insensitive on the prefix; a bare label ("Entity State Tracker"
    alone) is left intact so we never produce an empty label.
    """
    stripped = label.strip()
    prefix = "entity state tracker"
    low = stripped.lower()
    # Whole-word prefix only: "Entity State Trackers X" is the user's own name,
    # not our prefix + "s X" (G-05).
    if low.startswith(prefix) and low[len(prefix) : len(prefix) + 1] in (
        "",
        " ",
        "-",
        "—",
        "–",
        ":",
    ):
        rest = stripped[len(prefix) :].lstrip(" -—–:")
        if rest:
            return rest
    return stripped


def tracker_device_name(entity_label: str) -> str:
    """Return the tracker's device name: ``Entity State Tracker — <label>`` (§13).

    The device name is mode-independent by design — one device per config entry
    regardless of mode — so it takes only the entity label. Any leading
    "Entity State Tracker" in the label is stripped first so the prefix is not
    doubled.
    """
    return f"Entity State Tracker — {_strip_integration_prefix(entity_label)}"


def normalize_state(state: str) -> str:
    """Canonical comparison form of a state string.

    THE single equivalence rule for matching a CONFIG state against a RECORDED
    state. Config flow, engine, sensors and the card must all agree on it so a
    user-typed ``Heat`` matches a recorded ``heat`` AND a user-typed
    ``city_centre`` matches the recorded ``city centre`` — the underscore/space
    mismatch that silently dropped states from ``percent`` and the tracked
    breakdown (config stored ``_``; a ``person``/zone state is space-separated).

    The rule, in order: strip, lowercase, fold every ``_`` to a space, then
    collapse any run of whitespace to one space. Underscore↔space only — NOT a
    full slugify: parentheses/accents are preserved, so two genuinely distinct
    states that differ by more than their separators never merge
    (``shopping centre (north)`` stays distinct from ``shopping centre``).

    This is a MATCH key, not a display or storage value: the ledger keeps the
    real recorded state verbatim (spaces) and the card still shows the real
    label — only comparisons route through here.
    """
    return " ".join(state.strip().lower().replace("_", " ").split())


def match_state(candidate: str, real_states: list[str]) -> str | None:
    """Return the real state equivalent to ``candidate`` under :func:`normalize_state`.

    The config-flow "snap to a real HA state" primitive: given a value the user
    selected or typed and the list of states the entity actually reports, return
    the real recorded string whose canonical form matches ``candidate`` so the
    stored config holds the real separator/case by construction. ``None`` when no
    real state matches (the entity has never emitted that value — keep the typed
    value as-is; the runtime defensive match still handles it if it appears
    later).

    EXACT MATCH WINS; an AMBIGUOUS fold resolves to nothing. Because
    :func:`normalize_state` is many-to-one (``not_home`` and ``not home`` fold to
    the same key), resolution is layered:

    1. An exact (case-insensitive) hit on a real recorded state returns THAT
       state — a candidate that is itself a real state never maps to a fold-equal
       sibling. This keeps two genuinely-distinct recorded states (``not_home``
       vs a zone literally named ``Not home``) separate.
    2. Else, if EXACTLY ONE real state folds to the candidate's canonical form,
       return it — the real "config underscores vs recorded spaces" case.
    3. Else (no fold match, or TWO-OR-MORE reals fold to it — ambiguous), return
       ``None``. Ambiguous never silently picks one: the caller (heal / slice)
       then leaves the value alone, honouring the "unambiguous only" contract.
    """
    cand_lower = candidate.strip().lower()
    target = normalize_state(candidate)
    fold_hits: list[str] = []
    for real in real_states:
        if real.strip().lower() == cand_lower:
            return real  # exact (case-insensitive) match — always wins
        if normalize_state(real) == target:
            fold_hits.append(real)
    # One fold match → snap to it; zero or ambiguous (>1) → no resolution.
    return fold_hits[0] if len(fold_hits) == 1 else None


def resolve_wanted(subset: list[str], real_keys: list[str]) -> set[str]:
    """Resolve a config ``subset`` to the SET of distinct recorded keys it covers.

    De-duplicates on the resolved key: :func:`match_state` is many-to-one, so two
    config states can fold to one recorded key. Returning a set means a consumer
    summing seconds counts each recorded key once — the shared invariant behind
    both the ``In a Tracked State %`` (``engine._subset_percent``) and the headline
    tracked duration (``sensor._tracked_seconds``); they MUST agree, so the
    resolve+dedup rule lives here once instead of in each.
    """
    return {m for s in subset if (m := match_state(s, real_keys)) is not None}


def zone_label_map(zone_friendly_names: list[str]) -> dict[str, str]:
    """Map each recorded zone state key → the zone's REAL friendly name.

    A ``person``/``device_tracker`` reports its zone's friendly name as state,
    but EST lowercases every state key for storage/matching (engine + coordinator
    ``.lower()``). That fold is lossy — ``Zone One (Suffix)`` becomes
    ``zone one (suffix)`` and a title-case re-derivation can never recover
    the inner ``S``. So display code must not reconstruct the label; it looks the
    key back up here against the zones LIVE in ``hass`` to get the real name.

    Keyed by :func:`normalize_state` so the lookup survives the same case/separator
    fold the stored key went through. An ambiguous fold (two zones folding to one
    key) is dropped — never guess which zone a key meant.
    """
    out: dict[str, str] = {}
    seen_once: set[str] = set()
    for friendly in zone_friendly_names:
        key = normalize_state(friendly)
        if key in out:
            del out[key]  # ambiguous: two zones fold to one key → drop both
            seen_once.add(key)
        elif key not in seen_once:
            out[key] = friendly
    return out


def frame_label(frame_key: str) -> str:
    """Return the ENGLISH human label for a frame (§1).

    Predefined keys use the ``_FRAME_LABELS`` map; a valid custom rolling key
    (``"12h"``) gets a generated "Last N unit" label. Unknown keys fall back to
    the raw key so a future frame can't crash a label lookup — it just renders
    un-prettified.

    This is the CANONICAL English label and feeds the entity_id slug
    (:func:`_frame_label_slug`) — it must stay English and stable so entity_ids
    never shift. For a user-facing DISPLAY label in the HA language, use
    :func:`frame_label_localized`.
    """
    if frame_key in _FRAME_LABELS:
        return _FRAME_LABELS[frame_key]
    if parse_custom_frame(frame_key) is not None:
        return _custom_frame_label(frame_key)
    return frame_key


_ZH_HANT_RE = re.compile(r"zh-(hant|tw|hk|mo)\b")


def _locale_codes(lang: str) -> tuple[str, ...]:
    """Lookup chain for a lowercased language tag, mirroring the card's
    ``cardLocale``: exact, base, then — for Chinese only — the script pack
    (``zh-tw``/``zh-hk``/``zh-mo``/``zh-hant*`` → ``zh-hant``, any other ``zh`` →
    ``zh-hans``). The packs are keyed by script, so a bare ``zh`` or a regional
    tag would otherwise miss and fall back to English. Norwegian ``nn``/``no``
    read the Bokmål ``nb`` pack, as the card does."""
    base = lang.split("-")[0]
    if base in ("nn", "no"):
        return (lang, base, "nb")
    if base != "zh":
        return (lang, base)
    return (lang, base, "zh-hant" if _ZH_HANT_RE.match(lang) else "zh-hans")


def custom_notice_localized(kind: str, label: str, language: str | None) -> str:
    """The custom-frame step's one-line notice (``folded``/``added``/``exists``)
    in ``language``, with ``{frame}`` filled by the (already localized) ``label``.

    Same lookup chain as :func:`frame_label_localized` (exact → base → English).
    The sentences live in each locale file's ``selector.custom_notice.options``
    and are generated into ``CUSTOM_NOTICE_I18N``.
    """
    lang = (language or "en").lower()
    for code in (*_locale_codes(lang), "en"):
        template = CUSTOM_NOTICE_I18N.get(code, {}).get(kind)
        if template:
            return template.replace("{frame}", label)
    return label  # pragma: no cover - en always carries every kind


def plural_category(language: str, n: int) -> str:
    """CLDR cardinal plural category of a non-negative integer ``n`` in ``language``.

    Integer-only subset of the CLDR rules (custom frame magnitudes are positive
    integers), mirroring the card's ``Intl.PluralRules``. Languages not listed
    use the one/other rule; ja/ko/zh have a single ``other`` form.
    """
    base = language.lower().split("-")[0]
    m10, m100 = n % 10, n % 100
    if base in ("ja", "ko", "zh"):
        return "other"
    if base in ("ru", "uk", "hr", "pl"):
        if base != "pl" and m10 == 1 and m100 != 11:
            return "one"
        if base == "pl" and n == 1:
            return "one"
        if 2 <= m10 <= 4 and not 12 <= m100 <= 14:
            return "few"
        return "other" if base == "hr" else "many"
    if base in ("cs", "sk"):
        return "one" if n == 1 else "few" if 2 <= n <= 4 else "other"
    if base == "lt":
        if 11 <= m100 <= 19:
            return "other"
        return "one" if m10 == 1 else "few" if m10 >= 2 else "other"
    if base == "lv":
        if m10 == 0 or 11 <= m100 <= 19:
            return "zero"
        return "one" if m10 == 1 else "other"
    if base == "ro":
        return "one" if n == 1 else "few" if n == 0 or 1 <= m100 <= 19 else "other"
    if base in ("fr", "pt"):
        return "one" if n in (0, 1) else "other"
    return "one" if n == 1 else "other"


def frame_label_localized(frame_key: str, language: str | None) -> str:
    """Return a DISPLAY label for a frame in ``language`` (falls back to English).

    Used ONLY for display surfaces — config-flow text and the card's ``frame_label``
    attribute — never for the entity_id slug (which stays English via
    :func:`frame_label`). ``language`` is the HA server language
    (``hass.config.language``); ``None``/``en*`` → English.

    - Predefined keys → the per-locale label from ``FRAME_LABELS_I18N`` (derived
      from the locale files), else English.
    - Custom keys (``"12h"``) → a localized "Last N unit" built from the locale's
      template + the unit word for n's CLDR plural category
      (:func:`plural_category`).
    - Unknown keys → raw key.

    Fallback chain per lookup: exact language → base language (``pt-BR`` → ``pt``)
    → English. Never raises.
    """
    if language is None:
        return frame_label(frame_key)
    lang = language.lower()
    base = lang.split("-")[0]
    if base == "en":
        return frame_label(frame_key)
    codes = _locale_codes(lang)

    if frame_key in _FRAME_LABELS:
        for code in codes:
            label = FRAME_LABELS_I18N.get(code, {}).get(frame_key)
            if label:
                return label
        return _FRAME_LABELS[frame_key]  # English fallback

    secs = parse_custom_frame(frame_key)
    if secs is None:
        return frame_key
    match = _CUSTOM_FRAME_RE.fullmatch(frame_key)
    assert match is not None  # parse_custom_frame already matched this exact regex
    magnitude = int(match.group(1))
    unit = match.group(2)
    for code in codes:
        pack = CUSTOM_LABEL_I18N.get(code)
        if pack is not None:
            # Packs are COMPLETE: all 4 units carry every CLDR category the
            # locale's rule can return (test_frame_labels_i18n_tables_complete).
            cat = plural_category(code, magnitude)
            word = pack["units"][unit][cat]
            tmpl = pack["tu"].get(unit, {}).get(cat, pack["template"])
            return tmpl.format(n=magnitude, unit=word)
    return _custom_frame_label(frame_key)  # English fallback (unknown language)


def unique_id(entry_id: str, frame: str, metric: str) -> str:
    """Build an entity unique_id: ``<entry_id>_<frame>_<metric>`` (§13)."""
    return f"{entry_id}_{frame}_{metric}"


# Fixed two-unit duration representations, ordered minimum granularity → maximum
# (minutes/seconds up to weeks/days). Each is a (big_unit, small_unit) pair where
# the pair tiles the whole duration: the big unit is uncapped (``1113m``,
# ``365d``) and the small unit is its immediate subdivision. humanize_duration
# emits the single-unit ``s`` (total seconds) first, then these pairs — dict
# insertion order (s, ms, hm, dh, wd), which HA preserves when serializing.
_DURATION_REPS: tuple[tuple[str, str, int, str, int], ...] = (
    # key, big_suffix, big_seconds, small_suffix, small_seconds
    ("ms", "m", 60, "s", 1),
    ("hm", "h", 3600, "m", 60),
    ("dh", "d", 86400, "h", 3600),
    ("wd", "w", 604800, "d", 86400),
)


def humanize_duration(seconds: float) -> dict[str, str]:
    """Humanize a seconds duration into fixed representations (§3).

    The sensor STATE is seconds (``device_class: duration``); HA pretty-prints it
    in the FRONTEND only, so a template reading ``states(...)`` gets a raw number
    (hours after unit conversion), never the human form. This exposes the human
    form server-side as an attribute dict, ordered minimum → maximum granularity:

        {"s": "66816s", "ms": "1113m 36s", "hm": "18h 33m", "dh": "0d 18h",
         "wd": "0w 0d"}

    The ``s`` key is the whole total seconds (single unit, finest); the rest are
    two-unit pairs. Each value TRUNCATES (never rounds up), so the text never
    overstates elapsed time — ``119s`` → ``{"s": "119s", "ms": "1m 59s", ...}``
    not ``"2m"``. The pair's big unit is uncapped (``1113m``); the small unit is
    its subdivision, ``0``-padded in value only (``"0w 0d"`` for a sub-day
    duration). Negative input is clamped to zero (a duration is never negative).

    Unit suffixes (``w``/``d``/``h``/``m``/``s``) are locale-neutral symbols, like
    ``%`` or ``kWh`` — the sensor already ships bare ``%``/``UnitOfTime`` untranslated
    — so this dict needs no per-locale translation.
    """
    total = int(max(0.0, seconds))
    # "s" first — the whole duration in seconds, finest granularity, single unit.
    out: dict[str, str] = {"s": f"{total}s"}
    for key, big_suffix, big_secs, small_suffix, small_secs in _DURATION_REPS:
        big, rem = divmod(total, big_secs)
        small = rem // small_secs
        out[key] = f"{big}{big_suffix} {small}{small_suffix}"
    return out


# Metric token → the English ENTITY NAME (base, without the "({frame})" suffix),
# mirroring translations/en.json. This is the SINGLE SOURCE for the entity_id
# slug: the default entity_id tail is slugify(name), so id == slugify(friendly
# name), every word, same order (see _METRIC_ENTITY_SLUG below). Keep these in
# lockstep with en.json — the __main__ self-check pins the expected slugs so a
# name edit that breaks the convention fails CI.
_METRIC_NAME_EN: dict[str, str] = {
    TRANSLATION_KEY_DURATION: "Duration",
    TRANSLATION_KEY_PERCENT: "In a Tracked State %",
    TRANSLATION_KEY_COMPLIANCE: "Compliance",
    TRANSLATION_KEY_BREAKDOWN: "State Breakdown",
    TRANSLATION_KEY_CURRENTLY_IN_STATE: "In a Tracked State",
    TRANSLATION_KEY_COMPLIANT: "Compliant",
}


# Metric token → the default entity_id slug, DERIVED from the English name so it
# can never silently drift from it (id == slugify(name), every word, same order).
# One transform rule: map "%" → "percent" first (HA slugify would otherwise DROP
# "%" entirely, losing the word), then slugify (lowercase, non-alphanumerics → "_",
# collapse runs). So "In a Tracked State %" → "in_a_tracked_state_percent". The
# entity_id is only the DEFAULT — a user may rename it freely; the card discovers
# by device_id + translation_key (frontend), never by this id string, so renames
# don't break the card. The __main__ self-check pins the expected slugs so a name
# edit that breaks the convention fails CI.
def _metric_slug(name: str) -> str:
    """Slug of an entity name for the default entity_id (id == slugify(name)).

    Maps "%" → "percent" before slugify so the percent sensor's id spells the
    word rather than dropping the glyph (HA ``slugify`` discards "%").
    """
    return slugify(name.replace("%", "percent"))


_METRIC_ENTITY_SLUG: dict[str, str] = {
    key: _metric_slug(name) for key, name in _METRIC_NAME_EN.items()
}


def _frame_label_slug(frame: str) -> str:
    """Slug of a frame's English label, for the default entity_id frame token.

    e.g. ``7d`` → ``last_7_days`` (slug of "Last 7 days"), so the id reads like the
    friendly name ("… (Last 7 days)" → ``…_last_7_days``). slugify: lowercase,
    non-alphanumerics → "_", collapse, trim.
    """
    return slugify(frame_label(frame))


def frame_entity_id(name: str, frame: str, metric: str) -> str:
    """Default entity_id for a per-frame sensor: ``id == slugify(name)``.

    ``sensor.entity_state_tracker_<name_slug>_<metric_slug>_<frame_label_slug>``
    — ``name`` is the tracker's user-visible name (``entry.title``), NOT the
    entry_id: an internal ULID must never leak into a public entity_id. metric_slug
    is slugify(English name) (see ``_METRIC_ENTITY_SLUG``) and the frame token is
    the frame LABEL slug ("Last 7 days" → ``last_7_days``), so the whole id reads
    as the slugified friendly name ("Duration (Last 7 days)" → ``duration_last_7_days``),
    every word, same order, frame last. This is only the DEFAULT — users may rename
    it; the card discovers by device_id + translation_key, not this id string.

    ponytail: two trackers sharing a title collide here; HA's registry auto-suffixes
    ``_2`` on insert, so a colliding pin is deduped safely — no guard needed.
    """
    return (
        f"sensor.{DOMAIN}_{slugify(_strip_integration_prefix(name))}_"
        f"{_METRIC_ENTITY_SLUG[metric]}_{_frame_label_slug(frame)}"
    )


def binary_entity_id(name: str, metric: str) -> str:
    """Default entity_id for a (frameless) binary sensor: ``id == slugify(name)``.

    ``binary_sensor.entity_state_tracker_<name_slug>_<metric_slug>`` — same
    namespacing as ``frame_entity_id`` minus the frame token (the binary sensors
    are not per-frame). ``name`` is ``entry.title`` (never the entry_id ULID). Only
    the DEFAULT; renameable, not depended on by the card.
    """
    return f"binary_sensor.{DOMAIN}_{slugify(_strip_integration_prefix(name))}_{_METRIC_ENTITY_SLUG[metric]}"


def binary_frame_entity_id(name: str, frame: str, metric: str) -> str:
    """Default entity_id for a PER-FRAME binary sensor: ``id == slugify(name)``.

    ``binary_sensor.entity_state_tracker_<name_slug>_<metric_slug>_<frame_label_slug>``
    — the ``frame_entity_id`` shape on the ``binary_sensor`` domain, used by the
    per-frame Compliant sensors (one per enabled frame). frame last, so the id
    reads as "Compliant (This month)" → ``compliant_this_month``.
    """
    return (
        f"binary_sensor.{DOMAIN}_{slugify(_strip_integration_prefix(name))}_"
        f"{_METRIC_ENTITY_SLUG[metric]}_{_frame_label_slug(frame)}"
    )


if __name__ == "__main__":  # pragma: no cover
    # Self-check: normalization, device name, and every canonical frame labels.
    assert normalize_state("  Heat ") == "heat"
    # Separator fold: underscore↔space unify, whitespace runs collapse, so a
    # config "city_centre" matches the recorded "city centre".
    assert normalize_state("city_centre") == "city centre"
    assert normalize_state("City  Centre") == "city centre"
    assert normalize_state("not_home") == "not home"
    # NOT slugify: parens/accents preserved so distinct states don't merge.
    assert normalize_state("Shopping Centre (North)") == "shopping centre (north)"
    assert normalize_state("shopping centre (north)") != normalize_state(
        "shopping centre"
    )
    # match_state snaps a config value to the real recorded string (real wins).
    _real = ["city centre", "not_home", "shopping centre (north)"]
    assert match_state("city_centre", _real) == "city centre"
    assert match_state("NOT HOME", _real) == "not_home"
    assert match_state("nonexistent", _real) is None
    # EXACT recorded key wins over a fold-equal sibling (many-to-one safety): with
    # both "not_home" and "not home" recorded, each resolves to ITSELF, not the
    # other; an AMBIGUOUS candidate matching both by fold (and neither exactly)
    # resolves to None rather than silently picking one.
    _coll = ["not_home", "not home"]
    assert match_state("not_home", _coll) == "not_home"  # exact wins
    assert match_state("not home", _coll) == "not home"  # exact wins
    assert match_state("not__home", _coll) is None  # folds to both → ambiguous
    assert tracker_device_name("Front Door") == ("Entity State Tracker — Front Door")
    # Prefix-doubling guard: a label already carrying the integration name must not
    # double it in the device name or the entity_id slug (the reported bug).
    assert (
        _strip_integration_prefix("Entity State Tracker - Person A - All")
        == "Person A - All"
    )
    assert _strip_integration_prefix("entity state tracker — Foo") == "Foo"
    assert _strip_integration_prefix("Living Room") == "Living Room"
    assert _strip_integration_prefix("Entity State Tracker") == "Entity State Tracker"
    assert (
        tracker_device_name("Entity State Tracker - Person A - All States")
        == "Entity State Tracker — Person A - All States"
    )
    assert (
        frame_entity_id(
            "Entity State Tracker - Person A - All States",
            "7d",
            TRANSLATION_KEY_DURATION,
        )
        == "sensor.entity_state_tracker_person_a_all_states_duration_last_7_days"
    )
    assert frame_label("24h") == "Last 24 hours"
    assert frame_label("today") == "Today"
    assert frame_label("mystery") == "mystery"
    assert unique_id("abc", "today", "duration") == "abc_today_duration"
    assert set(_FRAME_LABELS) == set(FRAMES)
    # Custom rolling frames (#61). parse_custom_frame: integer magnitude + a
    # single lowercase m/h/d/w unit; 1-minute floor, 365-day ceiling.
    assert parse_custom_frame("12h") == 43200
    assert parse_custom_frame("3d") == 259200
    assert parse_custom_frame("90m") == 5400
    assert parse_custom_frame("2w") == 1209600
    assert parse_custom_frame("1m") == 60  # floor accepted
    assert parse_custom_frame("365d") == 365 * 86400  # ceiling accepted
    assert parse_custom_frame("0m") is None  # zero → below floor
    assert parse_custom_frame("30s") is None  # "s" not a unit
    assert parse_custom_frame("366d") is None  # above ceiling
    assert parse_custom_frame("53w") is None  # above ceiling (53*7=371d)
    assert parse_custom_frame("12H") is None  # uppercase rejected
    assert parse_custom_frame("1.5h") is None  # fractions rejected
    assert parse_custom_frame("12") is None  # no unit
    assert parse_custom_frame("2mo") is None  # multi-char unit
    assert parse_custom_frame("012h") is None  # leading zero rejected
    assert parse_custom_frame("12h\n") is None  # trailing newline rejected (fullmatch)
    assert parse_custom_frame("\n12h") is None
    assert parse_custom_frame("") is None
    assert compose_frame_key(12, "h") == "12h"
    assert is_custom_frame("12h") is True
    assert is_custom_frame("24h") is False  # predefined wins the collision
    assert is_custom_frame("mystery") is False
    assert is_rolling_frame("12h") is True
    assert is_rolling_frame("24h") is True  # predefined rolling
    assert is_rolling_frame("today") is False  # predefined calendar
    assert frame_label("12h") == "Last 12 hours"
    assert frame_label("1d") == "Last 1 day"  # singular, no trailing "s"
    assert frame_label("2w") == "Last 2 weeks"
    assert _frame_label_slug("12h") == "last_12_hours"
    # Localized DISPLAY labels (frame_label_localized) — never feed the slug.
    assert frame_label_localized("24h", None) == "Last 24 hours"  # None → English
    assert frame_label_localized("24h", "en") == "Last 24 hours"
    assert frame_label_localized("7d", "it") == "Ultimi 7 giorni"  # predefined
    assert frame_label_localized("today", "de") == "Heute"
    assert frame_label_localized("12h", "it") == "Ultimi 12 ore"  # custom, plural
    assert frame_label_localized("2w", "de") == "Letzte 2 Wochen"
    assert frame_label_localized("12h", "pt-BR") == "Últimos 12 horas"  # base-lang
    assert frame_label_localized("12h", "xx") == "Last 12 hours"  # unknown → English
    assert frame_label_localized("bogus", "it") == "bogus"  # raw key
    # The slug is derived from the ENGLISH label and is locale-INVARIANT.
    assert _frame_label_slug("7d") == "last_7_days"  # not "ultimi_7_giorni"
    assert (
        frame_entity_id("Front Door", "12h", TRANSLATION_KEY_DURATION)
        == "sensor.entity_state_tracker_front_door_duration_last_12_hours"
    )
    # Convention: the DEFAULT entity_id tail == slugify(name) (with "%"→"percent"),
    # every word, same order. Pin the expected slug per metric so a name edit that
    # breaks id==slug(name) fails here. _METRIC_NAME_EN must mirror en.json.
    assert set(_METRIC_NAME_EN) == set(_METRIC_ENTITY_SLUG)
    assert _METRIC_ENTITY_SLUG == {
        TRANSLATION_KEY_DURATION: "duration",
        TRANSLATION_KEY_PERCENT: "in_a_tracked_state_percent",
        TRANSLATION_KEY_COMPLIANCE: "compliance",
        TRANSLATION_KEY_BREAKDOWN: "state_breakdown",
        TRANSLATION_KEY_CURRENTLY_IN_STATE: "in_a_tracked_state",
        TRANSLATION_KEY_COMPLIANT: "compliant",
    }
    # Every slug is exactly slugify(name-with-%→percent) — the drift guard.
    for _k, _name in _METRIC_NAME_EN.items():
        assert _METRIC_ENTITY_SLUG[_k] == _metric_slug(_name)
    # Pinned entity_ids reproduce EXACTLY the id==slug(name) shape, namespaced by
    # the tracker NAME (entry.title) — never the entry_id ULID.
    assert (
        frame_entity_id("Front Door", "7d", TRANSLATION_KEY_DURATION)
        == "sensor.entity_state_tracker_front_door_duration_last_7_days"
    )
    assert (
        frame_entity_id("Front Door", "today", TRANSLATION_KEY_PERCENT)
        == "sensor.entity_state_tracker_front_door_in_a_tracked_state_percent_today"
    )
    assert (
        frame_entity_id("Front Door", "month", TRANSLATION_KEY_BREAKDOWN)
        == "sensor.entity_state_tracker_front_door_state_breakdown_this_month"
    )
    assert (
        binary_entity_id("Front Door", TRANSLATION_KEY_COMPLIANT)
        == "binary_sensor.entity_state_tracker_front_door_compliant"
    )
    assert (
        binary_entity_id("Front Door", TRANSLATION_KEY_CURRENTLY_IN_STATE)
        == "binary_sensor.entity_state_tracker_front_door_in_a_tracked_state"
    )
    assert (
        binary_frame_entity_id("Front Door", "month", TRANSLATION_KEY_COMPLIANT)
        == "binary_sensor.entity_state_tracker_front_door_compliant_this_month"
    )
    # humanize_duration: ordered s→ms→hm→dh→wd; "s" is total seconds (single
    # unit), the rest two-unit, all TRUNCATE (never round up). 66816s = 18h 33m
    # 36s: the hm rep floors to "18h 33m" (not 34). Pin it so a refactor that
    # accidentally rounds fails here; hm is the value matching HA's frontend.
    assert humanize_duration(66816) == {
        "s": "66816s",
        "ms": "1113m 36s",
        "hm": "18h 33m",
        "dh": "0d 18h",
        "wd": "0w 0d",
    }
    # Truncation guard: 119s must read 1m 59s, never 2m.
    assert humanize_duration(119)["ms"] == "1m 59s"
    # "s" is the whole duration in seconds, truncated to a whole second.
    assert humanize_duration(66816)["s"] == "66816s"
    assert humanize_duration(119.9)["s"] == "119s"
    # Zero and negative both floor to all-zero reps (duration never negative).
    assert humanize_duration(0)["hm"] == "0h 0m"
    assert humanize_duration(0)["s"] == "0s"
    assert humanize_duration(-5)["ms"] == "0m 0s"
    # Week rollover: 1313000s = 2w 1d 4h… → wd pair "2w 1d".
    assert humanize_duration(1313000)["wd"] == "2w 1d"
    # Order is min→max granularity (s first, wd last) — templates rely on it.
    assert list(humanize_duration(100)) == ["s", "ms", "hm", "dh", "wd"]
    print("helpers self-check OK")
