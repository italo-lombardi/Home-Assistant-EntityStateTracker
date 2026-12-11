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
  tn,
} from "../../custom_components/entity_state_tracker/frontend/entity-state-tracker-card.js";

const SRC = readFileSync(
  new URL(
    "../../custom_components/entity_state_tracker/frontend/entity-state-tracker-card.js",
    import.meta.url
  ),
  "utf8"
);

// The locales the integration ships (translations/*.json); the card ships the
// same set.
const LOCALES = "bg ca cs da de el en es fi fr hr hu it ja ko lt lv nb nl pl pt ro ru sk sv tr uk zh-Hans zh-Hant".split(" ");

// Install fake locale tables for one test, then restore the real ones.
function withLocales(tables, fn) {
  const saved = Object.fromEntries(Object.keys(tables).map((k) => [k, CARD_STRINGS[k]]));
  Object.assign(CARD_STRINGS, tables);
  try {
    fn();
  } finally {
    for (const [k, v] of Object.entries(saved)) {
      if (v === undefined) delete CARD_STRINGS[k];
      else CARD_STRINGS[k] = v;
    }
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
  // The shipped table is restored afterwards (not deleted).
  assert.equal(t(lang("zh-TW"), "column_frame"), CARD_STRINGS["zh-Hant"].column_frame);
});

test("t: Norwegian nn / no read the Bokmal (nb) table", () => {
  const nb = CARD_STRINGS.nb.column_frame;
  assert.notEqual(nb, CARD_STRINGS.en.column_frame);
  for (const code of ["nn", "no", "nb-NO", "nn-NO"]) {
    assert.equal(t(lang(code), "column_frame"), nb, code);
  }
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
const CODE = SRC.slice(SRC.indexOf("function cardLocale("));

// Every t(…) / tr(…) / tn(…) call, with its full argument text (paren-balanced).
function calls() {
  const out = [];
  for (const m of CODE.matchAll(/\b(?:t|tr|tn)\(/g)) {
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

const literals = (c) => [...c.matchAll(/"([a-z][a-z0-9_]*)"/g)].map((m) => m[1]);

test("every t()/tn() key used in the card exists in CARD_STRINGS.en", () => {
  const used = new Set();
  for (const c of calls()) {
    // tn(hass, "base", …) names a plural family: `<base>_other` must exist.
    for (const k of literals(c)) used.add(c.startsWith("tn(") ? `${k}_other` : k);
  }
  assert.ok(used.size > 40, `scan found only ${used.size} keys`);
  const missing = [...used].filter((k) => !(k in CARD_STRINGS.en));
  assert.deepEqual(missing, []);
});

const CATEGORIES = ["zero", "one", "two", "few", "many", "other"];
const PLURAL_RE = new RegExp(`^(.+)_(${CATEGORIES.join("|")})$`);

// Plural families of en: base → its `_other` text. A key is plural when it
// ends in a CLDR category and its `<base>_other` sibling exists.
const FAMILIES = Object.fromEntries(
  Object.keys(CARD_STRINGS.en)
    .map((k) => PLURAL_RE.exec(k)?.[1])
    .filter((b) => b && `${b}_other` in CARD_STRINGS.en)
    .map((b) => [b, CARD_STRINGS.en[`${b}_other`]])
);
const familyOf = (k) => {
  const b = PLURAL_RE.exec(k)?.[1];
  return b in FAMILIES ? b : null;
};

test("every CARD_STRINGS.en key is used by the card (no dead strings)", () => {
  const unused = Object.keys(CARD_STRINGS.en).filter(
    (k) => !CODE.includes(`"${familyOf(k) ?? k}"`)
  );
  assert.deepEqual(unused, []);
});

const placeholders = (s) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();

// Problems with one locale table vs en: every non-plural en key, exactly; for
// each plural family exactly the locale's CLDR categories (which always
// include `other`); same {placeholders} as the en counterpart.
function localeProblems(loc, table) {
  const problems = [];
  const cats = new Intl.PluralRules(loc).resolvedOptions().pluralCategories;
  const expected = new Set();
  for (const k of Object.keys(CARD_STRINGS.en)) if (!familyOf(k)) expected.add(k);
  for (const b of Object.keys(FAMILIES)) for (const c of cats) expected.add(`${b}_${c}`);
  for (const k of expected) if (!(k in table)) problems.push(`missing ${k}`);
  for (const k of Object.keys(table)) {
    if (!expected.has(k)) {
      problems.push(`extra ${k}`);
      continue;
    }
    if (typeof table[k] !== "string") {
      problems.push(`${k} not a string`);
      continue;
    }
    const b = familyOf(k);
    const en = b ? FAMILIES[b] : CARD_STRINGS.en[k];
    if (placeholders(table[k]).join() !== placeholders(en).join())
      problems.push(`${k} placeholders`);
  }
  return problems;
}

test("every locale table matches the en keys, plural categories and placeholders", () => {
  assert.ok(Object.keys(FAMILIES).length >= 5, "plural families not detected");
  for (const [loc, table] of Object.entries(CARD_STRINGS)) {
    assert.ok(LOCALES.includes(loc), `unsupported locale ${loc}`);
    assert.deepEqual(localeProblems(loc, table), [], loc);
  }
});

test("parity check: plural categories follow each language's CLDR rules", () => {
  const plain = Object.fromEntries(
    Object.entries(CARD_STRINGS.en).filter(([k]) => !familyOf(k))
  );
  const forms = (cats) =>
    Object.fromEntries(
      Object.keys(FAMILIES).flatMap((b) =>
        cats.map((c) => [`${b}_${c}`, FAMILIES[b]])
      )
    );
  // ru: one/few/many/other; ja: other only.
  assert.deepEqual(localeProblems("ru", { ...plain, ...forms(["one", "few", "many", "other"]) }), []);
  assert.deepEqual(localeProblems("ja", { ...plain, ...forms(["other"]) }), []);
  // Missing a category the language has, or carrying one it does not, fails.
  assert.ok(localeProblems("ru", { ...plain, ...forms(["one", "other"]) }).includes("missing visits_few"));
  assert.ok(localeProblems("ja", { ...plain, ...forms(["one", "other"]) }).includes("extra visits_one"));
  // A missing non-plural key fails.
  const { column_frame, ...short } = plain;
  assert.ok(localeProblems("ja", { ...short, ...forms(["other"]) }).includes("missing column_frame"));
});

test("tn: picks the CLDR plural form, falling back to _other", () => {
  assert.equal(tn(undefined, "visits", 1, { count: 1 }), "1 visit");
  assert.equal(tn(undefined, "visits", 0, { count: 0 }), "0 visits");
  assert.equal(tn(undefined, "visits", 2, { count: 2 }), "2 visits");
  const ru = { ...CARD_STRINGS.en, visits_one: "{count} визит", visits_few: "{count} визита", visits_many: "{count} визитов", visits_other: "{count} визита*" };
  delete ru.visits_two;
  withLocales({ ru, ja: { ...CARD_STRINGS.en, visits_other: "{count} 回" } }, () => {
    const h = lang("ru");
    assert.equal(tn(h, "visits", 1, { count: 1 }), "1 визит");
    assert.equal(tn(h, "visits", 3, { count: 3 }), "3 визита");
    assert.equal(tn(h, "visits", 5, { count: 5 }), "5 визитов");
    assert.equal(tn(h, "visits", 21, { count: 21 }), "21 визит");
    // ja has only "other"; even a stray _one key would be ignored.
    assert.equal(tn(lang("ja"), "visits", 1, { count: 1 }), "1 回");
  });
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

test("setConfig errors use the language of HA's root element before hass is set", () => {
  const saved = globalThis.document;
  globalThis.document = {
    querySelector: (sel) => (sel === "home-assistant" ? { hass: lang("de") } : null),
  };
  try {
    const c = new Card();
    assert.throws(() => c.setConfig({}), { message: CARD_STRINGS.de.error_no_tracker_id });
    assert.throws(
      () => c.setConfig({ tracker_id: "e", chart: "x" }),
      { message: t(lang("de"), "error_unknown_chart", { chart: "x" }) }
    );
    // An already-set hass wins over the root element.
    c.hass = lang("fr");
    assert.throws(() => c.setConfig({}), { message: CARD_STRINGS.fr.error_no_tracker_id });
  } finally {
    if (saved === undefined) delete globalThis.document;
    else globalThis.document = saved;
  }
});
