// Card translation tests: t() locale fallback, key coverage of the source, and
// per-locale key/placeholder parity with `en`.
//
// Run: node --test 'tests/frontend/*.test.mjs'

import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { Card } from "./_harness.mjs";
import {
  CARD_STRINGS,
  t,
} from "../../custom_components/entity_state_tracker/frontend/entity-state-tracker-card.js";

const SRC = readFileSync(
  new URL(
    "../../custom_components/entity_state_tracker/frontend/entity-state-tracker-card.js",
    import.meta.url
  ),
  "utf8"
);

// The locales the integration ships (translations/*.json). The card supports
// the same set; only `en` is filled in so far.
const LOCALES = "bg ca cs da de el en es fi fr hr hu it ja ko lt lv nb nl pl pt ro ru sk sv tr uk zh-Hans zh-Hant".split(" ");

// Install fake locale tables for one test, then remove them again.
function withLocales(tables, fn) {
  Object.assign(CARD_STRINGS, tables);
  try {
    fn();
  } finally {
    for (const k of Object.keys(tables)) delete CARD_STRINGS[k];
  }
}

const lang = (language) => ({ locale: { language } });

test("t: no hass / unknown language falls back to en", () => {
  assert.equal(t(undefined, "column_frame"), "Frame");
  assert.equal(t(lang("xx"), "column_frame"), "Frame");
  assert.equal(t({ language: "xx-YY" }, "column_frame"), "Frame");
});

test("t: exact tag, then base language, then en", () => {
  withLocales(
    { pt: { column_frame: "pt" }, "pt-BR": { column_frame: "pt-BR" } },
    () => {
      assert.equal(t(lang("pt-BR"), "column_frame"), "pt-BR");
      assert.equal(t(lang("pt-PT"), "column_frame"), "pt");
      assert.equal(t(lang("pt"), "column_frame"), "pt");
    }
  );
  withLocales({ de: { column_frame: "Zeitraum" } }, () => {
    assert.equal(t(lang("de-AT"), "column_frame"), "Zeitraum");
    // A key missing from a locale table falls back to en, never the raw key.
    assert.equal(t(lang("de"), "column_duration"), "Duration");
  });
});

test("t: hass.locale.language wins over hass.language", () => {
  withLocales({ de: { column_frame: "de" }, fr: { column_frame: "fr" } }, () => {
    assert.equal(t({ locale: { language: "de" }, language: "fr" }, "column_frame"), "de");
    assert.equal(t({ language: "fr" }, "column_frame"), "fr");
  });
});

test("t: Chinese maps to zh-Hant / zh-Hans", () => {
  withLocales(
    { "zh-Hant": { column_frame: "Hant" }, "zh-Hans": { column_frame: "Hans" } },
    () => {
      assert.equal(t(lang("zh-Hant"), "column_frame"), "Hant");
      assert.equal(t(lang("zh-Hans"), "column_frame"), "Hans");
      assert.equal(t(lang("zh-TW"), "column_frame"), "Hant");
      assert.equal(t(lang("zh-HK"), "column_frame"), "Hant");
      assert.equal(t(lang("zh-CN"), "column_frame"), "Hans");
      assert.equal(t(lang("zh"), "column_frame"), "Hans");
    }
  );
  // No Chinese table shipped yet → en.
  assert.equal(t(lang("zh-TW"), "column_frame"), "Frame");
});

test("t: fills {placeholders}; a template value yields render parts", () => {
  assert.equal(t(undefined, "visits_other", { count: 3 }), "3 visits");
  const name = { __html: "<span>X</span>" };
  assert.deepEqual(t(undefined, "tracking_unavailable", { name }), [
    "Tracking: ",
    name,
    " · unavailable",
  ]);
});

// Source text after the CARD_STRINGS table, i.e. the code that uses it.
const CODE = SRC.slice(SRC.indexOf("function cardStrings("));

// Every t(…) / tr(…) call, with its full argument text (paren-balanced).
function calls() {
  const out = [];
  for (const m of CODE.matchAll(/\b(?:t|tr)\(/g)) {
    let depth = 0;
    let i = m.index + m[0].length - 1;
    for (; i < CODE.length; i++) {
      if (CODE[i] === "(") depth++;
      else if (CODE[i] === ")" && --depth === 0) break;
    }
    out.push(CODE.slice(m.index, i + 1));
  }
  return out;
}

test("every t() key used in the card exists in CARD_STRINGS.en", () => {
  const used = new Set();
  for (const c of calls()) {
    for (const [, key] of c.matchAll(/"([a-z][a-z0-9_]*)"/g)) used.add(key);
  }
  assert.ok(used.size > 40, `scan found only ${used.size} keys`);
  const missing = [...used].filter((k) => !(k in CARD_STRINGS.en));
  assert.deepEqual(missing, []);
});

test("every CARD_STRINGS.en key is used by the card (no dead strings)", () => {
  const unused = Object.keys(CARD_STRINGS.en).filter(
    (k) => !CODE.includes(`"${k}"`)
  );
  assert.deepEqual(unused, []);
});

const placeholders = (s) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();

test("every locale table has exactly the en keys and placeholders", () => {
  const enKeys = Object.keys(CARD_STRINGS.en).sort();
  for (const [loc, table] of Object.entries(CARD_STRINGS)) {
    assert.ok(LOCALES.includes(loc), `unsupported locale ${loc}`);
    assert.deepEqual(Object.keys(table).sort(), enKeys, `${loc} key set`);
    for (const k of enKeys) {
      assert.equal(typeof table[k], "string", `${loc}.${k}`);
      assert.deepEqual(
        placeholders(table[k]),
        placeholders(CARD_STRINGS.en[k]),
        `${loc}.${k} placeholders`
      );
    }
  }
});

test("card renders the user's language end to end", () => {
  const de = { ...CARD_STRINGS.en, no_sensors: "Keine Sensoren gefunden." };
  withLocales({ de }, () => {
    const c = new Card();
    c.setConfig({ tracker_id: "entry1" });
    c.hass = { locale: { language: "de" }, states: {}, entities: {}, devices: {} };
    assert.match(c.render().__html, /Keine Sensoren gefunden\./);
  });
});
