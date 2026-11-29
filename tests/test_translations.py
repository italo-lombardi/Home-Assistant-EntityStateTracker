"""Structural parity guard for the translation files (§11).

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
