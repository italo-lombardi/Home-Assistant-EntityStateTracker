"""Generate custom_components/entity_state_tracker/frame_labels_i18n.py.

Three tables, consumed by helpers.frame_label_localized and
helpers.custom_notice_localized (display only — never the entity_id slug):

* FRAME_LABELS_I18N[lang][predefined_key] — AUTO-derived from each locale's
  selector.frame.options block (already translated; previously vestigial).
* CUSTOM_LABEL_I18N[lang] = {"template": "...{n}...{unit}...",
  "units": {unit: {category: word}}, "tu": {unit: {category: tmpl}}} —
  the "Last N unit" builder for custom frames; ``tu`` optionally overrides the
  template per unit and plural category (gendered determiners, e.g. de/fi/el).
  Template + the unit word for every plural category are authored in
  the CUSTOM table below (the only genuinely-new translation data this feature
  adds); the locale files' selector.custom_unit.options are NOT consumed.
* CUSTOM_NOTICE_I18N[lang][kind] — the custom-frame step's per-submit notice
  sentence (``folded``/``added``/``exists``, ``{frame}`` placeholder), read from
  each locale file's selector.custom_notice.options.

Unit words and per-unit templates are keyed by CLDR plural category
(helpers.plural_category, integer rules matching Intl.PluralRules); a
(one, other) pair is shorthand for two-category languages.

Regenerate after editing locale files: `python <this> > <module path>`; the
i18n-parity test asserts the committed module matches a fresh run.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

TR = (
    Path(sys.argv[1])
    if len(sys.argv) > 1
    else (
        Path(__file__).resolve().parents[1]
        / "custom_components/entity_state_tracker/translations"
    )
)

_PREDEFINED = (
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
)
_UNITS = ("m", "h", "d", "w")
# Custom-frame step notice sentences ({frame} = localized frame label), carried in
# each locale's selector.custom_notice.options (a data-only selector block, like
# selector.frame) so they are translated in the locale files with everything else.
_NOTICES = ("folded", "added", "exists")

# Authored custom-label data per locale: the sentence template ({n} magnitude,
# {unit} the chosen unit word) + unit words per plural category in SENTENCE case
# (lowercase where the language lowercases mid-sentence nouns; German keeps nouns
# capitalized). NOT reused from selector.custom_unit.options — those are
# title-case dropdown labels, wrong mid-sentence. English is the canonical
# fallback and must be present. Each unit (and optional "tu" template override)
# is a (one, other) pair, or an explicit {CLDR category: text} map for languages
# with more categories (helpers.plural_category picks the category for N).
CUSTOM: dict[str, dict] = {
    "en": {
        "t": "Last {n} {unit}",
        "m": ("minute", "minutes"),
        "h": ("hour", "hours"),
        "d": ("day", "days"),
        "w": ("week", "weeks"),
    },
    "it": {
        "t": "Ultimi {n} {unit}",
        "m": ("minuto", "minuti"),
        "h": ("ora", "ore"),
        "d": ("giorno", "giorni"),
        "w": ("settimana", "settimane"),
        "tu": {
            "m": ("Ultimo {n} {unit}", "Ultimi {n} {unit}"),
            "h": ("Ultima {n} {unit}", "Ultime {n} {unit}"),
            "d": ("Ultimo {n} {unit}", "Ultimi {n} {unit}"),
            "w": ("Ultima {n} {unit}", "Ultime {n} {unit}"),
        },
    },
    "de": {
        "t": "Letzte {n} {unit}",
        "m": ("Minute", "Minuten"),
        "h": ("Stunde", "Stunden"),
        "d": ("Tag", "Tage"),
        "w": ("Woche", "Wochen"),
        "tu": {"d": ("Letzter {n} {unit}", "Letzte {n} {unit}")},
    },
    "fr": {
        "t": "{n} derniers {unit}",
        "m": ("minute", "minutes"),
        "h": ("heure", "heures"),
        "d": ("jour", "jours"),
        "w": ("semaine", "semaines"),
        "tu": {
            "m": ("Dernière {unit}", "{n} dernières {unit}"),
            "h": ("Dernière {unit}", "{n} dernières {unit}"),
            "d": ("Dernier {unit}", "{n} derniers {unit}"),
            "w": ("Dernière {unit}", "{n} dernières {unit}"),
        },
    },
    "es": {
        "t": "Últimos {n} {unit}",
        "m": ("minuto", "minutos"),
        "h": ("hora", "horas"),
        "d": ("día", "días"),
        "w": ("semana", "semanas"),
        "tu": {
            "m": ("Último {unit}", "Últimos {n} {unit}"),
            "h": ("Última {unit}", "Últimas {n} {unit}"),
            "d": ("Último {unit}", "Últimos {n} {unit}"),
            "w": ("Última {unit}", "Últimas {n} {unit}"),
        },
    },
    "pt": {
        "t": "Últimos {n} {unit}",
        "m": ("minuto", "minutos"),
        "h": ("hora", "horas"),
        "d": ("dia", "dias"),
        "w": ("semana", "semanas"),
        "tu": {
            "m": ("Último {n} {unit}", "Últimos {n} {unit}"),
            "h": ("Última {n} {unit}", "Últimas {n} {unit}"),
            "d": ("Último {n} {unit}", "Últimos {n} {unit}"),
            "w": ("Última {n} {unit}", "Últimas {n} {unit}"),
        },
    },
    "nl": {
        "t": "Laatste {n} {unit}",
        "m": ("minuut", "minuten"),
        "h": ("uur", "uur"),
        "d": ("dag", "dagen"),
        "w": ("week", "weken"),
    },
    "pl": {
        "t": "Ostatnie {n} {unit}",
        "m": {"one": "minuta", "few": "minuty", "many": "minut"},
        "h": {"one": "godzina", "few": "godziny", "many": "godzin"},
        "d": {"one": "dzień", "few": "dni", "many": "dni"},
        "w": {"one": "tydzień", "few": "tygodnie", "many": "tygodni"},
        "tu": {
            "m": {"one": "Ostatnia {unit}"},
            "h": {"one": "Ostatnia {unit}"},
            "d": {"one": "Ostatni {unit}"},
            "w": {"one": "Ostatni {unit}"},
        },
    },
    "cs": {
        "t": "Posledních {n} {unit}",
        "m": {"one": "minuta", "few": "minuty", "other": "minut"},
        "h": {"one": "hodina", "few": "hodiny", "other": "hodin"},
        "d": {"one": "den", "few": "dny", "other": "dní"},
        "w": {"one": "týden", "few": "týdny", "other": "týdnů"},
        "tu": {
            "m": {
                "one": "Poslední {n} {unit}",
                "few": "Poslední {n} {unit}",
                "other": "Posledních {n} {unit}",
            },
            "h": {
                "one": "Poslední {n} {unit}",
                "few": "Poslední {n} {unit}",
                "other": "Posledních {n} {unit}",
            },
            "d": {
                "one": "Poslední {n} {unit}",
                "few": "Poslední {n} {unit}",
                "other": "Posledních {n} {unit}",
            },
            "w": {
                "one": "Poslední {n} {unit}",
                "few": "Poslední {n} {unit}",
                "other": "Posledních {n} {unit}",
            },
        },
    },
    "sk": {
        "t": "Posledných {n} {unit}",
        "m": {"one": "minúta", "few": "minúty", "other": "minút"},
        "h": {"one": "hodina", "few": "hodiny", "other": "hodín"},
        "d": {"one": "deň", "few": "dni", "other": "dní"},
        "w": {"one": "týždeň", "few": "týždne", "other": "týždňov"},
        "tu": {
            "m": {"one": "Posledná {n} {unit}", "few": "Posledné {n} {unit}"},
            "h": {"one": "Posledná {n} {unit}", "few": "Posledné {n} {unit}"},
            "d": {"one": "Posledný {n} {unit}", "few": "Posledné {n} {unit}"},
            "w": {"one": "Posledný {n} {unit}", "few": "Posledné {n} {unit}"},
        },
    },
    "da": {
        "t": "Sidste {n} {unit}",
        "m": ("minut", "minutter"),
        "h": ("time", "timer"),
        "d": ("dag", "dage"),
        "w": ("uge", "uger"),
    },
    "sv": {
        "t": "Senaste {n} {unit}",
        "m": ("minuten", "minuterna"),
        "h": ("timmen", "timmarna"),
        "d": ("dagen", "dagarna"),
        "w": ("veckan", "veckorna"),
        "tu": {
            "m": ("Senaste {unit}", "Senaste {n} {unit}"),
            "h": ("Senaste {unit}", "Senaste {n} {unit}"),
            "d": ("Senaste {unit}", "Senaste {n} {unit}"),
            "w": ("Senaste {unit}", "Senaste {n} {unit}"),
        },
    },
    "nb": {
        "t": "Siste {n} {unit}",
        "m": ("minutt", "minutter"),
        "h": ("time", "timer"),
        "d": ("dag", "dager"),
        "w": ("uke", "uker"),
    },
    "fi": {
        "t": "Viimeiset {n} {unit}",
        "m": ("minuutti", "minuuttia"),
        "h": ("tunti", "tuntia"),
        "d": ("päivä", "päivää"),
        "w": ("viikko", "viikkoa"),
        "tu": {
            "m": ("Viimeinen {n} {unit}", "Viimeiset {n} {unit}"),
            "h": ("Viimeinen {n} {unit}", "Viimeiset {n} {unit}"),
            "d": ("Viimeinen {n} {unit}", "Viimeiset {n} {unit}"),
            "w": ("Viimeinen {n} {unit}", "Viimeiset {n} {unit}"),
        },
    },
    "el": {
        "t": "Τελευταίες {n} {unit}",
        "m": ("λεπτό", "λεπτά"),
        "h": ("ώρα", "ώρες"),
        "d": ("ημέρα", "ημέρες"),
        "w": ("εβδομάδα", "εβδομάδες"),
        "tu": {
            "m": ("Τελευταίο {n} {unit}", "Τελευταία {n} {unit}"),
            "h": ("Τελευταία {n} {unit}", "Τελευταίες {n} {unit}"),
            "d": ("Τελευταία {n} {unit}", "Τελευταίες {n} {unit}"),
            "w": ("Τελευταία {n} {unit}", "Τελευταίες {n} {unit}"),
        },
    },
    "ru": {
        "t": "Последние {n} {unit}",
        "m": {"one": "минута", "few": "минуты", "many": "минут"},
        "h": {"one": "час", "few": "часа", "many": "часов"},
        "d": {"one": "день", "few": "дня", "many": "дней"},
        "w": {"one": "неделя", "few": "недели", "many": "недель"},
        "tu": {
            "m": {"one": "Последняя {n} {unit}"},
            "h": {"one": "Последний {n} {unit}"},
            "d": {"one": "Последний {n} {unit}"},
            "w": {"one": "Последняя {n} {unit}"},
        },
    },
    "uk": {
        "t": "Останні {n} {unit}",
        "m": {"one": "хвилина", "few": "хвилини", "many": "хвилин"},
        "h": {"one": "година", "few": "години", "many": "годин"},
        "d": {"one": "день", "few": "дні", "many": "днів"},
        "w": {"one": "тиждень", "few": "тижні", "many": "тижнів"},
        "tu": {
            "m": {"one": "Остання {n} {unit}"},
            "h": {"one": "Остання {n} {unit}"},
            "d": {"one": "Останній {n} {unit}"},
            "w": {"one": "Останній {n} {unit}"},
        },
    },
    "bg": {
        "t": "Последните {n} {unit}",
        "m": ("минута", "минути"),
        "h": ("час", "часа"),
        "d": ("ден", "дни"),
        "w": ("седмица", "седмици"),
        "tu": {
            "m": ("Последната {n} {unit}", "Последните {n} {unit}"),
            "h": ("Последния {n} {unit}", "Последните {n} {unit}"),
            "d": ("Последния {n} {unit}", "Последните {n} {unit}"),
            "w": ("Последната {n} {unit}", "Последните {n} {unit}"),
        },
    },
    "hr": {
        "t": "Zadnjih {n} {unit}",
        "m": {"one": "minuta", "few": "minute", "other": "minuta"},
        "h": {"one": "sat", "few": "sata", "other": "sati"},
        "d": {"one": "dan", "few": "dana", "other": "dana"},
        "w": {"one": "tjedan", "few": "tjedna", "other": "tjedana"},
        "tu": {
            "m": {"one": "Zadnja {n} {unit}", "few": "Zadnje {n} {unit}"},
            "h": {"one": "Zadnji {n} {unit}", "few": "Zadnja {n} {unit}"},
            "d": {"one": "Zadnji {n} {unit}", "few": "Zadnja {n} {unit}"},
            "w": {"one": "Zadnji {n} {unit}", "few": "Zadnja {n} {unit}"},
        },
    },
    "ro": {
        "t": "Ultimele {n} {unit}",
        "m": {"one": "minut", "few": "minute", "other": "minute"},
        "h": {"one": "oră", "few": "ore", "other": "ore"},
        "d": {"one": "zi", "few": "zile", "other": "zile"},
        "w": {"one": "săptămână", "few": "săptămâni", "other": "săptămâni"},
        "tu": {
            "m": {"one": "Ultimul {unit}", "other": "Ultimele {n} de {unit}"},
            "h": {"one": "Ultima {unit}", "other": "Ultimele {n} de {unit}"},
            "d": {"one": "Ultima {unit}", "other": "Ultimele {n} de {unit}"},
            "w": {"one": "Ultima {unit}", "other": "Ultimele {n} de {unit}"},
        },
    },
    "hu": {
        "t": "Utolsó {n} {unit}",
        "m": ("perc", "perc"),
        "h": ("óra", "óra"),
        "d": ("nap", "nap"),
        "w": ("hét", "hét"),
    },
    "ca": {
        "t": "Últims {n} {unit}",
        "m": ("minut", "minuts"),
        "h": ("hora", "hores"),
        "d": ("dia", "dies"),
        "w": ("setmana", "setmanes"),
        "tu": {
            "m": ("Últim {n} {unit}", "Últims {n} {unit}"),
            "h": ("Última {n} {unit}", "Últimes {n} {unit}"),
            "d": ("Últim {n} {unit}", "Últims {n} {unit}"),
            "w": ("Última {n} {unit}", "Últimes {n} {unit}"),
        },
    },
    "lt": {
        "t": "Paskutinės {n} {unit}",
        "m": {"one": "minutė", "few": "minutės", "other": "minučių"},
        "h": {"one": "valanda", "few": "valandos", "other": "valandų"},
        "d": {"one": "diena", "few": "dienos", "other": "dienų"},
        "w": {"one": "savaitė", "few": "savaitės", "other": "savaičių"},
        "tu": {
            "m": {"one": "Paskutinė {n} {unit}"},
            "h": {"one": "Paskutinė {n} {unit}"},
            "d": {"one": "Paskutinė {n} {unit}"},
            "w": {"one": "Paskutinė {n} {unit}"},
        },
    },
    "lv": {
        "t": "Pēdējās {n} {unit}",
        "m": {"zero": "minūtes", "one": "minūte", "other": "minūtes"},
        "h": {"zero": "stundas", "one": "stunda", "other": "stundas"},
        "d": {"zero": "dienas", "one": "diena", "other": "dienas"},
        "w": {"zero": "nedēļas", "one": "nedēļa", "other": "nedēļas"},
        "tu": {
            "m": {"one": "Pēdējā {n} {unit}"},
            "h": {"one": "Pēdējā {n} {unit}"},
            "d": {"one": "Pēdējā {n} {unit}"},
            "w": {"one": "Pēdējā {n} {unit}"},
        },
    },
    "tr": {
        "t": "Son {n} {unit}",
        "m": ("dakika", "dakika"),
        "h": ("saat", "saat"),
        "d": ("gün", "gün"),
        "w": ("hafta", "hafta"),
    },
    "ja": {
        "t": "過去{n}{unit}",
        "m": ("分間", "分間"),
        "h": ("時間", "時間"),
        "d": ("日間", "日間"),
        "w": ("週間", "週間"),
    },
    "ko": {
        "t": "지난 {n}{unit}",
        "m": ("분", "분"),
        "h": ("시간", "시간"),
        "d": ("일", "일"),
        "w": ("주", "주"),
    },
    "zh-Hans": {
        "t": "过去 {n} {unit}",
        "m": ("分钟", "分钟"),
        "h": ("小时", "小时"),
        "d": ("天", "天"),
        "w": ("周", "周"),
    },
    "zh-Hant": {
        "t": "過去 {n} {unit}",
        "m": ("分鐘", "分鐘"),
        "h": ("小時", "小時"),
        "d": ("天", "天"),
        "w": ("週", "週"),
    },
}


def _forms(v: tuple[str, str] | dict[str, str]) -> dict[str, str]:
    """A (one, other) pair, or an explicit {CLDR category: text} map."""
    return dict(v) if isinstance(v, dict) else {"one": v[0], "other": v[1]}


def main() -> None:
    # Keys are LOWERCASED so helpers.frame_label_localized's
    # `language.lower()` lookup hits — HA's hass.config.language is
    # case-preserving BCP-47 ("zh-Hans"/"zh-Hant"), but the locale filenames
    # (and thus our stems) are mixed-case for exactly those two, so the table
    # keys are lowercased here. (The card has no locale table of its own: it
    # shows the backend's localized frame_label attribute.)
    pre: dict[str, dict[str, str]] = {}
    notice: dict[str, dict[str, str]] = {}
    for p in sorted(TR.glob("*.json")):
        loc = p.stem.lower()
        d = json.loads(p.read_text(encoding="utf-8"))
        opts = d.get("selector", {}).get("frame", {}).get("options", {})
        pre[loc] = {k: opts[k] for k in _PREDEFINED if k in opts}
        nopts = d.get("selector", {}).get("custom_notice", {}).get("options", {})
        notice[loc] = {k: nopts[k] for k in _NOTICES if k in nopts}

    custom: dict[str, dict] = {
        loc.lower(): {
            "template": data["t"],
            "units": {u: _forms(data[u]) for u in _UNITS},
            # Optional per-unit template override (gender/number agreement of the
            # determiner, e.g. de "Letzter 1 Tag" vs "Letzte 1 Minute").
            "tu": {u: _forms(v) for u, v in data.get("tu", {}).items()},
        }
        for loc, data in CUSTOM.items()
    }

    print('"""GENERATED by tools/gen_frame_labels_i18n.py — do not edit by hand.')
    print()
    print("Per-locale frame-label data for helpers.frame_label_localized (display")
    print("only; never the entity_id slug). Keys are lowercased to match the")
    print("helper's language.lower() lookup. Predefined labels derive from each")
    print("locale's selector.frame.options; custom template + per-plural-category unit")
    print('words are authored in the generator\'s CUSTOM table."""')
    print()
    print("from __future__ import annotations")
    print()
    print(f"FRAME_LABELS_I18N: dict[str, dict[str, str]] = {pre!r}")
    print()
    print(f"CUSTOM_LABEL_I18N: dict[str, dict] = {custom!r}")
    print()
    print(f"CUSTOM_NOTICE_I18N: dict[str, dict[str, str]] = {notice!r}")


if __name__ == "__main__":
    main()
