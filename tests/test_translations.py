"""Structural parity guard for the translation files (§12).

Values are intentionally NOT compared (some technical terms stay English in a few
locales), only the leaf-KEY sets:

* ``strings.json`` and ``translations/en.json`` must be structurally identical —
  catches "edited strings.json, forgot to sync en.json" (or vice versa).
* every ``translations/<locale>.json`` must carry the exact same leaf keys as
  ``en.json`` — so a newly-added source string fails CI until every locale has
  been given the key, making straggler drift impossible to reintroduce silently.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

_COMPONENT = Path(__file__).parent.parent / "custom_components" / "entity_state_tracker"
_STRINGS = _COMPONENT / "strings.json"
_TRANSLATIONS = _COMPONENT / "translations"
_PLACEHOLDER = re.compile(r"\{(\w+)\}")


def _leaf_keys(obj: object, prefix: str = "") -> set[str]:
    """Flatten a nested dict to its dotted leaf-key paths."""
    if not isinstance(obj, dict):
        return {prefix}
    keys: set[str] = set()
    for key, value in obj.items():
        path = f"{prefix}.{key}" if prefix else key
        keys |= _leaf_keys(value, path)
    return keys


def _load(path: Path) -> set[str]:
    return _leaf_keys(json.loads(path.read_text(encoding="utf-8")))


def test_strings_and_en_are_structurally_identical() -> None:
    """strings.json (source) and translations/en.json share the exact key set."""
    strings = _load(_STRINGS)
    en = _load(_TRANSLATIONS / "en.json")
    assert strings == en, {
        "only_in_strings": sorted(strings - en),
        "only_in_en": sorted(en - strings),
    }


def _locale_files() -> list[Path]:
    return sorted(p for p in _TRANSLATIONS.glob("*.json") if p.stem != "en")


@pytest.mark.parametrize("locale", _locale_files(), ids=lambda p: p.stem)
def test_locale_key_parity_with_en(locale: Path) -> None:
    """Every locale carries exactly en.json's leaf keys — no missing, no extra."""
    en = _load(_TRANSLATIONS / "en.json")
    keys = _load(locale)
    assert keys == en, {
        "missing_from_locale": sorted(en - keys),
        "extra_in_locale": sorted(keys - en),
    }


def _placeholders(obj: object, prefix: str = "") -> dict[str, set[str]]:
    """Map each leaf-string path to the set of ``{placeholder}`` tokens it uses."""
    out: dict[str, set[str]] = {}
    if isinstance(obj, dict):
        for key, value in obj.items():
            out |= _placeholders(value, f"{prefix}.{key}" if prefix else key)
    elif isinstance(obj, str):
        out[prefix] = set(_PLACEHOLDER.findall(obj))
    return out


def _load_placeholders(path: Path) -> dict[str, set[str]]:
    return _placeholders(json.loads(path.read_text(encoding="utf-8")))


@pytest.mark.parametrize("locale", _locale_files(), ids=lambda p: p.stem)
def test_locale_placeholder_tokens_match_en(locale: Path) -> None:
    """Every translated VALUE must carry the same ``{placeholder}`` tokens as its
    en.json source — so a locale that drops (or invents) a placeholder like
    ``{notice}``/``{count}``/``{summary}`` fails CI instead of silently rendering
    a dead/broken interpolation in that language. (Key parity alone can't catch a
    token lost inside a value — see test_locale_key_parity_with_en.)"""
    en = _load_placeholders(_TRANSLATIONS / "en.json")
    loc = _load_placeholders(locale)
    mismatches = {
        path: {"en": sorted(tokens), "locale": sorted(loc.get(path, set()))}
        for path, tokens in en.items()
        if path in loc and loc[path] != tokens
    }
    assert not mismatches, mismatches


def test_frame_labels_i18n_tables_complete() -> None:
    """The generated frame_labels_i18n tables cover every locale with complete
    data — predefined labels for all 29 locales, and custom packs with all 4
    units × both plural forms (the invariant frame_label_localized relies on for
    its direct units[unit][form] lookup)."""
    import sys

    sys.path.insert(0, str(_COMPONENT))  # import the generated module by file location
    from custom_components.entity_state_tracker import frame_labels_i18n as m

    # Table keys are lowercased (to match frame_label_localized's language.lower()
    # lookup); compare against lowercased locale stems.
    locales = {p.stem.lower() for p in _TRANSLATIONS.glob("*.json")}
    assert set(m.FRAME_LABELS_I18N) == locales, {
        "missing": sorted(locales - set(m.FRAME_LABELS_I18N)),
        "extra": sorted(set(m.FRAME_LABELS_I18N) - locales),
    }
    _FRAMES = {
        "today",
        "yesterday",
        "24h",
        "week",
        "last_week",
        "7d",
        "30d",
        "month",
        "last_month",
        "year",
        "365d",
    }
    for loc, labels in m.FRAME_LABELS_I18N.items():
        assert set(labels) == _FRAMES, (loc, sorted(_FRAMES - set(labels)))
    assert set(m.CUSTOM_LABEL_I18N) == locales
    from custom_components.entity_state_tracker.helpers import plural_category

    for loc, pack in m.CUSTOM_LABEL_I18N.items():
        assert "{n}" in pack["template"] and "{unit}" in pack["template"], loc
        # Every category the locale's rule can return for a magnitude (rules are
        # periodic mod 100, so 1..299 reaches them all) has a word per unit.
        cats = {plural_category(loc, n) for n in range(1, 300)}
        for unit in ("m", "h", "d", "w"):
            assert cats <= set(pack["units"][unit]), (loc, unit, cats)
            assert all(pack["units"][unit].values()), (loc, unit)
            for tmpl in pack["tu"].get(unit, {}).values():
                assert "{unit}" in tmpl, (loc, unit)


def test_frame_labels_i18n_module_matches_generator() -> None:
    """The committed frame_labels_i18n.py matches a fresh generator run — guards
    against hand-editing the generated module or forgetting to regenerate after a
    locale edit."""
    import subprocess
    import sys

    gen = _COMPONENT.parent.parent / "tools" / "gen_frame_labels_i18n.py"
    committed = (_COMPONENT / "frame_labels_i18n.py").read_text(encoding="utf-8")
    fresh = subprocess.run(
        [sys.executable, "-I", str(gen), str(_TRANSLATIONS)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    # Normalize trailing whitespace / ruff-format differences by comparing the
    # parsed data, not byte-for-byte (the committed file is ruff-formatted).
    import ast

    names = ("FRAME_LABELS_I18N", "CUSTOM_LABEL_I18N", "CUSTOM_NOTICE_I18N")

    def _tables(src: str) -> tuple:
        tree = ast.parse(src)
        ns: dict = {}
        for node in tree.body:
            if isinstance(node, ast.Assign):
                name = node.targets[0]
                if isinstance(name, ast.Name) and name.id in names:
                    ns[name.id] = ast.literal_eval(node.value)
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                if node.target.id in names:
                    ns[node.target.id] = ast.literal_eval(node.value)
        return tuple(ns[n] for n in names)

    assert _tables(committed) == _tables(fresh), (
        "frame_labels_i18n.py is stale — regenerate with tools/gen_frame_labels_i18n.py"
    )
