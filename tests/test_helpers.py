"""Tests for the pure helpers (§3)."""

from __future__ import annotations

import pytest

from custom_components.entity_state_tracker.const import (
    FRAMES,
    TRANSLATION_KEY_BREAKDOWN,
    TRANSLATION_KEY_COMPLIANT,
    TRANSLATION_KEY_CURRENTLY_IN_STATE,
    TRANSLATION_KEY_DURATION,
    TRANSLATION_KEY_PERCENT,
)
from custom_components.entity_state_tracker.helpers import (
    binary_entity_id,
    compose_frame_key,
    custom_notice_localized,
    frame_entity_id,
    frame_label,
    frame_label_localized,
    is_custom_frame,
    is_rolling_frame,
    match_state,
    normalize_state,
    parse_custom_frame,
    plural_category,
    tracker_device_name,
    unique_id,
    zone_label_map,
)


def test_normalize_state() -> None:
    """Case-fold and strip so user-typed states match recorded ones."""
    assert normalize_state("  Heat ") == "heat"
    assert normalize_state("AUTO") == "auto"
    assert normalize_state("off") == "off"


def test_normalize_state_folds_separators() -> None:
    """Underscore↔space unify and whitespace runs collapse (the mismatch bug)."""
    # Config "city_centre" must match recorded "city centre".
    assert normalize_state("city_centre") == "city centre"
    assert normalize_state("city centre") == "city centre"
    assert normalize_state("not_home") == "not home"
    assert normalize_state("City  Centre") == "city centre"
    # NOT slugify: parens stay, so distinct states never merge.
    assert normalize_state("Shopping Centre (North)") == "shopping centre (north)"
    assert normalize_state("shopping centre (north)") != normalize_state(
        "shopping centre"
    )


def test_match_state_snaps_to_real() -> None:
    """match_state returns the real recorded string for a separator variant."""
    real = ["city centre", "not_home", "shopping centre (north)"]
    assert match_state("city_centre", real) == "city centre"
    assert match_state("NOT HOME", real) == "not_home"
    assert match_state("shopping centre (north)", real) == "shopping centre (north)"
    # No real state corresponds → None (keep the typed value as-is).
    assert match_state("somewhere_else", real) is None


def test_match_state_exact_wins_over_fold() -> None:
    """A candidate equal to a real state resolves to ITSELF, not a fold sibling.

    normalize_state is many-to-one ("not_home" and "not home" fold the same), so
    match_state must prefer an exact (case-insensitive) recorded key over any
    fold-equal one — else two genuinely-distinct recorded states get conflated.
    """
    collide = ["not_home", "not home"]
    assert match_state("not_home", collide) == "not_home"
    assert match_state("not home", collide) == "not home"
    assert match_state("NOT_HOME", collide) == "not_home"  # case-insensitive exact


def test_match_state_ambiguous_fold_returns_none() -> None:
    """A candidate matching 2+ reals only by fold (no exact) resolves to None.

    Honours the heal's "unambiguous only" contract — never silently pick one of
    several distinct recorded states that happen to fold together.
    """
    collide = ["not_home", "not home"]
    # "not__home" folds to "not home" like both reals, matches neither exactly.
    assert match_state("not__home", collide) is None
    # Single fold match still resolves (the real mismatch-fix case).
    assert match_state("city_centre", ["city centre"]) == "city centre"


def test_frame_label_known_calendar() -> None:
    """Calendar frames read as plain nouns."""
    assert frame_label("today") == "Today"
    assert frame_label("yesterday") == "Yesterday"
    assert frame_label("month") == "This month"
    assert frame_label("year") == "This year"
    assert frame_label("30d") == "Last 30 days"


def test_frame_label_rolling_spans() -> None:
    """Rolling frames name their span without a (rolling) tag."""
    assert frame_label("24h") == "Last 24 hours"
    assert frame_label("7d") == "Last 7 days"


def test_frame_label_all_frames_covered() -> None:
    """Every canonical frame has a label."""
    for frame in FRAMES:
        assert frame_label(frame)


def test_frame_label_unknown_raw() -> None:
    """Unknown key falls back to the raw key, un-prettified."""
    assert frame_label("mystery") == "mystery"


def test_parse_custom_frame_valid() -> None:
    """Integer magnitude + m/h/d/w → seconds."""
    assert parse_custom_frame("12h") == 43200
    assert parse_custom_frame("3d") == 259200
    assert parse_custom_frame("90m") == 5400
    assert parse_custom_frame("2w") == 1209600


def test_parse_custom_frame_floor() -> None:
    """1-minute floor (= SCAN_INTERVAL): 1m accepted, below rejected."""
    assert parse_custom_frame("1m") == 60
    assert parse_custom_frame("0m") is None


def test_parse_custom_frame_ceiling() -> None:
    """365-day ceiling: 365d accepted, beyond rejected (incl. via weeks)."""
    assert parse_custom_frame("365d") == 365 * 86400
    assert parse_custom_frame("366d") is None
    assert parse_custom_frame("53w") is None  # 53*7 = 371 days


def test_parse_custom_frame_malformed() -> None:
    """Only a leading-zero-free integer magnitude + single lowercase m/h/d/w parses.

    Includes the fullmatch guards: a trailing/leading newline must NOT slip
    through (``re`` ``$`` matches before a final newline; fullmatch pins it).
    """
    bad = ("12", "1.5h", "12H", "2mo", "", "h", "-1h", "12s", "12y", "012h", "0h")
    for b in bad:
        assert parse_custom_frame(b) is None, b
    assert parse_custom_frame("12h\n") is None  # trailing newline rejected
    assert parse_custom_frame("\n12h") is None  # leading newline rejected


def test_compose_frame_key() -> None:
    """Magnitude + unit → canonical key string."""
    assert compose_frame_key(12, "h") == "12h"
    assert compose_frame_key(3, "d") == "3d"


def test_is_custom_frame_predefined_collision() -> None:
    """A predefined key is never custom; a valid new duration is."""
    assert is_custom_frame("24h") is False  # predefined wins
    assert is_custom_frame("7d") is False
    assert is_custom_frame("12h") is True
    assert is_custom_frame("mystery") is False


def test_is_rolling_frame() -> None:
    """Rolling = predefined rolling OR a valid custom key; calendar is not."""
    assert is_rolling_frame("24h") is True
    assert is_rolling_frame("12h") is True
    assert is_rolling_frame("today") is False
    assert is_rolling_frame("week") is False
    assert is_rolling_frame("mystery") is False


def test_frame_label_custom() -> None:
    """Custom keys get a generated 'Last N unit' label, pluralized."""
    assert frame_label("12h") == "Last 12 hours"
    assert frame_label("1d") == "Last 1 day"  # singular
    assert frame_label("2w") == "Last 2 weeks"
    assert frame_label("1m") == "Last 1 minute"


def test_frame_label_localized_english_fallback() -> None:
    """None / en* language → the canonical English label (unchanged)."""
    assert frame_label_localized("24h", None) == "Last 24 hours"
    assert frame_label_localized("24h", "en") == "Last 24 hours"
    assert frame_label_localized("24h", "en-US") == "Last 24 hours"
    assert frame_label_localized("12h", None) == "Last 12 hours"


def test_frame_label_localized_predefined() -> None:
    """Predefined keys localize from the per-locale table."""
    assert frame_label_localized("7d", "it") == "Ultimi 7 giorni"
    assert frame_label_localized("today", "de") == "Heute"
    assert frame_label_localized("24h", "it") == "Ultime 24 ore"


def test_frame_label_localized_custom() -> None:
    """Custom keys localize via template + singular/plural unit (two-form)."""
    assert frame_label_localized("12h", "it") == "Ultime 12 ore"  # plural
    assert frame_label_localized("1h", "it") == "Ultima 1 ora"  # singular form
    assert frame_label_localized("2w", "de") == "Letzte 2 Wochen"
    # Per-unit template override ("tu"): determiner agrees with the unit noun.
    assert frame_label_localized("1d", "de") == "Letzter 1 Tag"
    assert frame_label_localized("1h", "de") == "Letzte 1 Stunde"
    assert frame_label_localized("1m", "el") == "Τελευταίο 1 λεπτό"
    assert frame_label_localized("2m", "el") == "Τελευταία 2 λεπτά"
    assert frame_label_localized("2h", "el") == "Τελευταίες 2 ώρες"
    assert frame_label_localized("1w", "fi") == "Viimeinen 1 viikko"
    assert frame_label_localized("3w", "fi") == "Viimeiset 3 viikkoa"
    assert frame_label_localized("2h", "fr") == "2 dernières heures"
    assert frame_label_localized("1h", "fr") == "Dernière heure"
    assert frame_label_localized("1h", "es") == "Última hora"  # n=1 template omits {n}


def test_frame_label_localized_base_language_fallback() -> None:
    """A region variant (pt-BR) falls back to the base language (pt)."""
    assert frame_label_localized("7d", "pt-BR") == frame_label_localized("7d", "pt")
    assert frame_label_localized("12h", "pt-BR") == frame_label_localized("12h", "pt")


@pytest.mark.parametrize("tag", ["nn", "no", "nn-NO", "no-NO"])
def test_norwegian_tags_read_bokmal(tag: str) -> None:
    """Mirror the card: Nynorsk/bare-``no`` read the Bokmål ``nb`` pack, not English."""
    assert frame_label_localized("7d", tag) == frame_label_localized("7d", "nb")
    assert frame_label_localized("7d", tag) != frame_label_localized("7d", "en")
    assert custom_notice_localized("added", "X", tag) == custom_notice_localized(
        "added", "X", "nb"
    )


@pytest.mark.parametrize(
    ("tag", "script"),
    [
        ("zh", "zh-hans"),
        ("zh-CN", "zh-hans"),
        ("zh-SG", "zh-hans"),
        ("zh-Hans", "zh-hans"),
        ("zh-TW", "zh-hant"),
        ("zh-HK", "zh-hant"),
        ("zh-MO", "zh-hant"),
        ("zh-Hant", "zh-hant"),
        ("zh-Hant-TW", "zh-hant"),
    ],
)
def test_chinese_tags_resolve_to_their_script_pack(tag: str, script: str) -> None:
    """Mirror the card's cardLocale: zh-TW/HK/MO/Hant* → zh-Hant, other zh → zh-Hans.
    The packs are keyed by script, so a bare or regional tag must not fall to English."""
    for key in ("7d", "12h"):
        assert frame_label_localized(key, tag) == frame_label_localized(key, script)
        assert frame_label_localized(key, tag) != frame_label_localized(key, "en")
    assert custom_notice_localized("added", "X", tag) == custom_notice_localized(
        "added", "X", script
    )
    assert custom_notice_localized("added", "X", tag) != 'Added "X".'
    # The two scripts really differ (else the mapping above proves nothing).
    assert frame_label_localized("7d", "zh-hans") != frame_label_localized(
        "7d", "zh-hant"
    )


def test_frame_label_localized_unknown_language_english() -> None:
    """An unknown language falls back to English, never raises."""
    assert frame_label_localized("7d", "xx") == "Last 7 days"
    assert frame_label_localized("12h", "xx") == "Last 12 hours"


def test_frame_label_localized_unknown_key_raw() -> None:
    """A non-frame key returns the raw key (localized path, any language)."""
    assert frame_label_localized("mystery", "it") == "mystery"
    assert frame_label_localized("", "it") == ""


def test_frame_label_localized_every_locale_through_lower_path() -> None:
    """EVERY shipped locale localizes through the real language.lower() lookup —
    not just the table's own keys. Guards the zh-Hans/zh-Hant class of bug where
    a case-preserving BCP-47 code (HA sends "zh-Hans") misses lowercased table
    keys and silently falls back to English. Uses the locale codes HA actually
    passes (filename stems), asserting a predefined + a custom frame both
    localize (i.e. differ from the English label) for each."""
    from pathlib import Path

    tr = (
        Path(__file__).parent.parent
        / "custom_components/entity_state_tracker/translations"
    )
    for p in sorted(tr.glob("*.json")):
        code = p.stem  # the exact code HA's config.language resembles (zh-Hans etc)
        if code == "en":
            continue
        # Predefined "today" must localize (every locale translates it).
        assert frame_label_localized("today", code) != "Today", (
            code,
            "predefined not localized — likely a case-mismatch lookup miss",
        )
        # Custom "12h" must localize (template differs from the English builder).
        assert frame_label_localized("12h", code) != "Last 12 hours", (
            code,
            "custom not localized — case-mismatch or missing pack",
        )


def test_frame_label_localized_chinese_explicit() -> None:
    """zh-Hans / zh-Hant localize (the exact mixed-case codes that regressed)."""
    assert frame_label_localized("7d", "zh-Hans") == "过去 7 天"
    assert frame_label_localized("7d", "zh-Hant") == "過去 7 天"
    assert frame_label_localized("7d", "zh-hans") == "过去 7 天"  # lower input too


def test_unique_id() -> None:
    """unique_id is <entry_id>_<frame>_<metric>."""
    assert unique_id("abc", "today", "duration") == "abc_today_duration"
    assert unique_id("e1", "24h", "breakdown") == "e1_24h_breakdown"


def test_tracker_device_name() -> None:
    """Device name is mode-independent: Entity State Tracker — <label>."""
    assert tracker_device_name("Front Door") == ("Entity State Tracker — Front Door")


def test_integration_prefix_not_doubled() -> None:
    """A label already carrying the integration name must not double it.

    Guards the reported bug: a title like "Entity State Tracker - Person A - All"
    yielded "Entity State Tracker — Entity State Tracker - …" as the device name
    and "sensor.entity_state_tracker_entity_state_tracker_…" as the entity_id.
    """
    label = "Entity State Tracker - Person A - All States"
    assert tracker_device_name(label) == "Entity State Tracker — Person A - All States"
    assert tracker_device_name("entity state tracker — Foo") == (
        "Entity State Tracker — Foo"
    )
    # A bare "Entity State Tracker" label is left intact (never emptied).
    assert tracker_device_name("Entity State Tracker") == (
        "Entity State Tracker — Entity State Tracker"
    )
    eid = frame_entity_id(label, "7d", TRANSLATION_KEY_DURATION)
    assert eid == "sensor.entity_state_tracker_person_a_all_states_duration_last_7_days"
    assert "entity_state_tracker_entity_state_tracker" not in eid
    assert binary_entity_id(label, TRANSLATION_KEY_COMPLIANT) == (
        "binary_sensor.entity_state_tracker_person_a_all_states_compliant"
    )


# --------------------------------------------------------------------------- #
# Pinned entity_ids — id == slugify(name), namespaced by the tracker NAME
# (entry.title), never the entry_id ULID. Frame token is the frame-label slug,
# last. The card discovers by device_id + translation_key (not the id string),
# so these ids are only the shipped DEFAULT and are freely renameable.
# --------------------------------------------------------------------------- #


def test_frame_entity_id_exact_shape() -> None:
    """Pinned frame entity_id is id==slug(name), metric slug, frame last."""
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
    # Custom rolling frame (#61): slug derives from the generated label.
    assert (
        frame_entity_id("Front Door", "12h", TRANSLATION_KEY_DURATION)
        == "sensor.entity_state_tracker_front_door_duration_last_12_hours"
    )


def test_binary_entity_id_exact_shape() -> None:
    """Pinned binary entity_id shares the name stem, no frame token."""
    assert (
        binary_entity_id("Front Door", TRANSLATION_KEY_CURRENTLY_IN_STATE)
        == "binary_sensor.entity_state_tracker_front_door_in_a_tracked_state"
    )
    assert (
        binary_entity_id("Front Door", TRANSLATION_KEY_COMPLIANT)
        == "binary_sensor.entity_state_tracker_front_door_compliant"
    )


def test_entity_id_uses_name_not_entry_id() -> None:
    """Regression: an internal ULID must never leak into a public entity_id."""
    ulid = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
    assert ulid.lower() not in frame_entity_id(
        "Front Door", "today", TRANSLATION_KEY_DURATION
    )
    assert ulid.lower() not in binary_entity_id("Front Door", TRANSLATION_KEY_COMPLIANT)


def test_zone_label_map_resolves_lowercased_key_to_real_name() -> None:
    """A lowercased stored key maps back to the zone's real friendly name."""
    zmap = zone_label_map(["Zone One (Suffix)", "Office HQ"])
    # Keyed by normalize_state, so the lowercased storage key resolves.
    assert zmap[normalize_state("zone one (suffix)")] == "Zone One (Suffix)"
    assert zmap[normalize_state("office hq")] == "Office HQ"


def test_zone_label_map_drops_ambiguous_fold() -> None:
    """Two+ zones folding to one key are all dropped — never guess."""
    # All three normalize identically; the 3rd exercises the already-seen arc.
    zmap = zone_label_map(["not home", "not_home", "NOT HOME"])
    assert normalize_state("not home") not in zmap


def test_parse_custom_frame_rejects_non_ascii_digits() -> None:
    """P-05: "1٢h" (Arabic-Indic 2) must not parse as 12h — it would be a
    distinct key/unique_id with the same label and slug as the real 12h."""
    assert parse_custom_frame("1٢h") is None
    assert parse_custom_frame("١h") is None


def test_strip_prefix_is_whole_word() -> None:
    """G-05: only the whole-word integration name is stripped from a title."""
    assert tracker_device_name("Entity State Trackers Kitchen") == (
        "Entity State Tracker — Entity State Trackers Kitchen"
    )
    assert tracker_device_name("Entity State Tracker: Kitchen") == (
        "Entity State Tracker — Kitchen"
    )


def test_custom_notice_localized_fallback_chain() -> None:
    """exact → base → English; {frame} filled with the given label."""
    assert custom_notice_localized("added", "X", "en") == 'Added "X".'
    assert custom_notice_localized("added", "X", "xx") == 'Added "X".'
    assert custom_notice_localized("added", "X", "de-AT") == custom_notice_localized(
        "added", "X", "de"
    )
    assert custom_notice_localized("added", "X", "de") != 'Added "X".'
    assert "X" in custom_notice_localized("exists", "X", "zh-Hans")


@pytest.mark.parametrize(
    ("lang", "cases"),
    [
        (
            "ru",
            {
                1: "one",
                21: "one",
                11: "many",
                2: "few",
                24: "few",
                12: "many",
                5: "many",
            },
        ),
        ("pl", {1: "one", 21: "many", 22: "few", 12: "many"}),
        ("cs", {1: "one", 3: "few", 5: "other"}),
        ("hr", {21: "one", 23: "few", 25: "other"}),
        ("lt", {1: "one", 11: "other", 9: "few", 10: "other"}),
        ("lv", {10: "zero", 1: "one", 11: "zero", 2: "other"}),
        ("ro", {1: "one", 19: "few", 20: "other", 101: "few"}),
        ("fr", {0: "one", 1: "one", 2: "other"}),
        ("ja", {1: "other"}),
        ("de", {1: "one", 2: "other"}),
    ],
)
def test_plural_category_matches_cldr(lang: str, cases: dict[int, str]) -> None:
    """Spot values verified against Intl.PluralRules (the card's source)."""
    for n, cat in cases.items():
        assert plural_category(lang, n) == cat, (lang, n)
