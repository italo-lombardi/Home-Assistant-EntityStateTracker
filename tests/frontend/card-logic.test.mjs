// Unit tests for the Entity State Tracker card's pure rendering logic.
//
// Harness note: the card is loaded via ./_harness.mjs, which stubs the browser
// globals the card reads at module-load and captures the card class. The three
// methods under test are reached off the prototype — _breakdownSlices and
// _specificSlices use no `this`; _transitionLine needs a stub `this` carrying
// _formatTrackedState and inherits the stubbed html/nothing.
//
// Scope note (issue #39): there is deliberately NO normalizeState↔Python
// normalize_state parity test. The card has no client-side normalize function —
// by design it does exact-key lookups on keys the backend has already
// normalized (engine norm loop + match_state emit canonical keys). The card's
// only folds are display-only (toLabel: `_`→space + title-case; stateColor:
// toLowerCase for a color key), neither implementing Python's
// strip→lower→`_`→space→whitespace-collapse rule. There is nothing on the JS
// side to assert parity against, so the gap is documented here rather than
// guarded by a test against code that does not exist.

import { test } from "node:test";
import assert from "node:assert/strict";
import { Card, NOTHING } from "./_harness.mjs";

const fakeThis = { _formatTrackedState: (_id, s) => s };

test("_transitionLine: sub-second weighted avg renders '0 s', not hidden (PR #36 guard)", () => {
  // Two tracked states, every per-visit avg rounds to 0 s, but there ARE visits.
  // Visit-weighted mean = (0.2*3 + 0.3*2) / 5 = 0.24 → fmtDuration → "0 s".
  // The count>0 guard means this is reported as 0, NOT hidden as "no data".
  const frag = Card.prototype._transitionLine.call(
    fakeThis,
    {
      counts: { on: 3, off: 2 },
      avg_duration_seconds: { on: 0.2, off: 0.3 },
      tracked_states: ["on", "off"],
      source_entity: "sensor.x",
    },
    null
  );
  assert.notEqual(frag, NOTHING, "sub-second avg must not be hidden");
  assert.match(frag.__html, /5 visits/);
  assert.match(
    frag.__html,
    /avg 0 s per visit/,
    "a genuine 0.0 avg is shown as '0 s', not dropped"
  );
});

test("_transitionLine: zero visits is hidden (returns nothing)", () => {
  // The discriminating case: count === 0 → null avg → whole line hidden.
  const frag = Card.prototype._transitionLine.call(
    fakeThis,
    {
      counts: {},
      avg_duration_seconds: {},
      tracked_states: ["on"],
      source_entity: "sensor.x",
    },
    null
  );
  assert.equal(frag, NOTHING);
});

test("_transitionLine: single-state key path reports that state's count + avg", () => {
  const frag = Card.prototype._transitionLine.call(
    fakeThis,
    {
      counts: { active: 4 },
      avg_duration_seconds: { active: 90 },
      source_entity: "sensor.x",
    },
    "active"
  );
  assert.match(frag.__html, /active — 4 visits/);
  assert.match(frag.__html, /avg 1\.5 min per visit/); // 90 s → "1.5 min"
});

test("_breakdownSlices: share-of-window math, sorted secs-descending", () => {
  const slices = Card.prototype._breakdownSlices.call(
    {},
    {
      breakdown_seconds: { on: 300, off: 100 },
      window_seconds: 600,
      unaccounted_seconds: 0,
      counts: { on: 2, off: 1 },
      avg_duration_seconds: { on: 150, off: 100 },
    }
  );
  assert.deepEqual(
    slices.map((s) => s.state),
    ["on", "off"],
    "biggest first"
  );
  assert.equal(Math.round(slices[0].pct), 50); // 300/600
  assert.equal(Math.round(slices[1].pct), 17); // 100/600
});

test("_breakdownSlices: gap > 10 s appends a 'No data' derived slice", () => {
  const slices = Card.prototype._breakdownSlices.call(
    {},
    {
      breakdown_seconds: { on: 500 },
      window_seconds: 600,
      unaccounted_seconds: 100,
    }
  );
  const tail = slices[slices.length - 1];
  assert.equal(tail.state, "No data");
  assert.equal(tail.derived, true);
  assert.equal(tail.secs, 100);
});

test("_breakdownSlices: gap <= 10 s is absorbed (no 'No data' slice)", () => {
  const slices = Card.prototype._breakdownSlices.call(
    {},
    {
      breakdown_seconds: { on: 595 },
      window_seconds: 600,
      unaccounted_seconds: 5,
    }
  );
  assert.ok(!slices.some((s) => s.state === "No data"));
});

test("_specificSlices: tracked share + synthetic 'other' remainder", () => {
  const slices = Card.prototype._specificSlices.call(
    {},
    {
      window_seconds: 1000,
      unaccounted_seconds: 0,
      breakdown_seconds: { active: 400 },
      tracked_states: ["active"],
    },
    null
  );
  const active = slices.find((s) => s.state === "active");
  const other = slices.find((s) => s.state === "other");
  assert.equal(Math.round(active.pct), 40); // 400/1000
  assert.ok(other, "remainder is surfaced as an 'other' slice");
  assert.equal(Math.round(other.pct), 60); // (1000-400)/1000
});

test("_visibleSlices: drops zero-duration states (no '0 s · 0.0%' legend clutter)", () => {
  // bug_card.png: tracked states never seen in the window surfaced as "0 s ·
  // 0.0%" rows. Every render path (pie/bar/table) routes its slices through
  // _visibleSlices; call the SHIPPED static directly so reverting the fix fails
  // this test (a re-applied literal predicate would not).
  const slices = Card.prototype._breakdownSlices.call(
    {},
    {
      window_seconds: 1000,
      unaccounted_seconds: 0,
      breakdown_seconds: { seen: 600, unseen: 0 },
      tracked_states: ["seen", "unseen"],
    }
  );
  assert.ok(
    slices.some((s) => s.state === "unseen" && s.secs === 0),
    "builder still emits the 0-sec state"
  );
  const kept = Card._visibleSlices(slices);
  assert.ok(!kept.some((s) => s.state === "unseen"), "0-sec state is filtered out");
  assert.ok(kept.some((s) => s.state === "seen"), "non-zero state survives");
  // A sub-second DERIVED filler slice is dropped too (unchanged from before).
  assert.deepEqual(Card._visibleSlices([{ state: "x", secs: 0.4, derived: true }]), []);
});

test("_formatTrackedState: zone key resolves to the zone's LIVE friendly name, not re-cased key", () => {
  // The engine lowercases every state key, so a zone named "Zone One
  // (Suffix)" is stored as "zone one (suffix)". toLabel() only re-cases
  // word-initial chars → "(suffix)" keeps its lowercase s. The card must instead
  // pull the real friendly name from hass (ground truth).
  const stub = {
    hass: {
      states: {
        "zone.one": { attributes: { friendly_name: "Zone One (Suffix)" } },
        "person.x": { attributes: {} },
      },
      formatEntityState: () => null,
    },
  };
  const out = Card.prototype._formatTrackedState.call(
    stub,
    "person.x",
    "zone one (suffix)"
  );
  assert.equal(out, "Zone One (Suffix)");
});

test("_formatTrackedState: non-zone key still title-cases via toLabel", () => {
  const stub = { hass: { states: {}, formatEntityState: () => null } };
  const out = Card.prototype._formatTrackedState.call(stub, "sensor.x", "not_home");
  assert.equal(out, "Not Home");
});

test("_formatTrackedState: non-tracker domain does NOT adopt a colliding zone name", () => {
  // A climate "away" that happens to match a zone named "Away" must stay a
  // climate state — only person/device_tracker report a zone name as state.
  const stub = {
    hass: {
      states: { "zone.away": { attributes: { friendly_name: "Away" } } },
      formatEntityState: () => null,
    },
  };
  const out = Card.prototype._formatTrackedState.call(stub, "climate.hvac", "away");
  assert.equal(out, "Away"); // toLabel title-case, NOT the zone lookup path
  // Prove it's the toLabel path, not the zone path: a lowercase-preserving
  // zone name would leak through if the gate were missing.
  const stub2 = {
    hass: {
      states: { "zone.x": { attributes: { friendly_name: "mixedCase Zone" } } },
      formatEntityState: () => null,
    },
  };
  const out2 = Card.prototype._formatTrackedState.call(
    stub2,
    "climate.hvac",
    "mixedcase zone"
  );
  assert.equal(out2, "Mixedcase Zone"); // toLabel, not the zone's "mixedCase Zone"
});

test("_formatTrackedState: ambiguous zones (case-only diff) resolve to neither", () => {
  // Two zones whose names fold to the same key → never guess; fall back to
  // toLabel (matches helpers.zone_label_map's ambiguity drop).
  const stub = {
    hass: {
      states: {
        "zone.a": { attributes: { friendly_name: "Office" } },
        "zone.b": { attributes: { friendly_name: "OFFICE" } },
      },
      formatEntityState: () => null,
    },
  };
  const out = Card.prototype._formatTrackedState.call(stub, "person.x", "office");
  assert.equal(out, "Office"); // toLabel fallback, not a silent pick of either zone
});

test("_formatTrackedState: zone key folds underscores like normalize_state", () => {
  // A zone "Not Home" folds to "not home"; a stored "not_home" key must match.
  const stub = {
    hass: {
      states: { "zone.nh": { attributes: { friendly_name: "Not Home" } } },
      formatEntityState: () => null,
    },
  };
  const out = Card.prototype._formatTrackedState.call(stub, "person.x", "not_home");
  assert.equal(out, "Not Home");
});

// --------------------------------------------------------------------------
// Custom rolling frames (#61) — pure helpers mirror helpers.py
// --------------------------------------------------------------------------

import {
  parseCustomFrame,
  customFrameLabel,
  frameOrderIndex,
  frameLabelOf,
  selectedFrames,
} from "../../custom_components/entity_state_tracker/frontend/entity-state-tracker-card.js";

test("parseCustomFrame: integer magnitude + m/h/d/w → seconds, else null", () => {
  assert.equal(parseCustomFrame("12h"), 43200);
  assert.equal(parseCustomFrame("3d"), 259200);
  assert.equal(parseCustomFrame("90m"), 5400);
  assert.equal(parseCustomFrame("2w"), 1209600);
  assert.equal(parseCustomFrame("1m"), 60); // floor accepted
  assert.equal(parseCustomFrame("365d"), 365 * 86400); // ceiling accepted
  for (const bad of ["12", "1.5h", "12H", "2mo", "", "today", "012h", "0m", "366d", "53w"]) {
    assert.equal(parseCustomFrame(bad), null, bad);
  }
});

test("customFrameLabel: 'Last N unit', pluralized; null for non-custom", () => {
  assert.equal(customFrameLabel("12h"), "Last 12 hours");
  assert.equal(customFrameLabel("1d"), "Last 1 day");
  assert.equal(customFrameLabel("2w"), "Last 2 weeks");
  assert.equal(customFrameLabel("today"), null);
});

test("frameOrderIndex: predefined keep position, custom sort after by duration", () => {
  assert.equal(frameOrderIndex("today"), 0);
  // Every custom frame sorts after the last predefined (index 10).
  assert.ok(frameOrderIndex("1m") > frameOrderIndex("365d"));
  // Custom frames order among themselves by real duration.
  assert.ok(frameOrderIndex("6h") < frameOrderIndex("2d"));
  assert.ok(frameOrderIndex("12h") < frameOrderIndex("1w"));
});

test("frameLabelOf: predefined label, else custom label, else raw key", () => {
  assert.equal(frameLabelOf("today"), "Today");
  assert.equal(frameLabelOf("24h"), "Last 24 hours");
  assert.equal(frameLabelOf("12h"), "Last 12 hours");
  assert.equal(frameLabelOf("mystery"), "mystery");
});

test("frameLabelOf: backend frame_label attribute WINS over English fallback", () => {
  // Localization: the card shows the server-localized label from the sensor
  // attribute when present, falling back to English only when absent.
  assert.equal(
    frameLabelOf("24h", { frame_label: "Ultime 24 ore" }),
    "Ultime 24 ore"
  );
  assert.equal(
    frameLabelOf("12h", { frame_label: "Ultime 12 ore" }),
    "Ultime 12 ore"
  );
  // Absent / empty attribute → English fallback.
  assert.equal(frameLabelOf("24h", {}), "Last 24 hours");
  assert.equal(frameLabelOf("24h", undefined), "Last 24 hours");
  assert.equal(frameLabelOf("12h", { frame_label: "" }), "Last 12 hours");
});

test("frameLabelOf: upgrade safety — old-backend/cold-start sensor has no label break", () => {
  // Regression guard for existing installs: a sensor from a backend that
  // predates the frame_label attribute (or during the ≤1-poll cold start after
  // an upgrade, before the coordinator republishes) exposes attrs WITHOUT
  // frame_label. The card must still render a working English label, never blank
  // or crash — the attribute is a pure enhancement, not a dependency.
  const oldBackendAttrs = { frame: "24h", source_entity: "sensor.x" }; // no frame_label
  assert.equal(frameLabelOf("24h", oldBackendAttrs), "Last 24 hours");
  assert.equal(frameLabelOf("12h", oldBackendAttrs), "Last 12 hours");
  assert.equal(frameLabelOf("mystery", oldBackendAttrs), "mystery");
});

test("selectedFrames: keeps custom keys (not an allowlist), ordered", () => {
  // The exact regression the card-side fix targets: a custom frame in the
  // config must SURVIVE selection, not be filtered out like the old
  // FRAME_ORDER.filter allowlist did. Predefined ordering preserved; custom
  // sorts after, by duration.
  assert.deepEqual(selectedFrames({ frames: ["today", "12h"] }), ["today", "12h"]);
  assert.deepEqual(selectedFrames({ frames: ["12h", "today", "6h"] }), [
    "today",
    "6h",
    "12h",
  ]);
  // Legacy single-frame string + empty.
  assert.deepEqual(selectedFrames({ frame: "3d" }), ["3d"]);
  assert.deepEqual(selectedFrames({}), []);
});

// --------------------------------------------------------------------------
// F-40: "since <date>" uses the server time zone, not the browser's
// --------------------------------------------------------------------------

import { fmtDate } from "../../custom_components/entity_state_tracker/frontend/entity-state-tracker-card.js";

const SERVER_MIDNIGHT = "2026-03-01T00:00:00+01:00"; // Mar 1 in Europe/Rome

test("fmtDate: server-local midnight renders as that day in the server zone", () => {
  // In a UTC-5 browser this instant is Feb 28; the server zone keeps Mar 1.
  assert.match(fmtDate(SERVER_MIDNIGHT, "Europe/Rome"), /1/);
  assert.doesNotMatch(fmtDate(SERVER_MIDNIGHT, "Europe/Rome"), /28/);
  assert.match(fmtDate(SERVER_MIDNIGHT, "America/New_York"), /28/);
});

test("fmtDate: unknown zone falls back instead of throwing; empty/invalid input", () => {
  assert.equal(typeof fmtDate(SERVER_MIDNIGHT, "Not/AZone"), "string");
  assert.equal(fmtDate("", "UTC"), "");
  assert.equal(fmtDate("garbage", "UTC"), "garbage");
});

// --------------------------------------------------------------------------
// P-12: fmtDuration picks the unit after rounding
// --------------------------------------------------------------------------

import { fmtDuration } from "../../custom_components/entity_state_tracker/frontend/entity-state-tracker-card.js";

test("fmtDuration: rounding never crosses a unit boundary (P-12)", () => {
  assert.equal(fmtDuration(3599), "1.0 h"); // was "60 min"
  assert.equal(fmtDuration(3569), "59 min");
  assert.equal(fmtDuration(86399), "1.0 d"); // was "24.0 h"
  assert.equal(fmtDuration(86039), "23.9 h");
  assert.equal(fmtDuration(59.6), "1.0 min"); // rounds to 60 s
  assert.equal(fmtDuration(59.4), "59 s");
  assert.equal(fmtDuration(90), "1.5 min");
  assert.equal(fmtDuration(null), "—");
  assert.equal(fmtDuration(-5), "0 s");
});

test("selectedFrames: a single `frames: today` string counts as one frame (P-13)", () => {
  assert.deepEqual(selectedFrames({ frames: "today" }), ["today"]);
  assert.deepEqual(selectedFrames({ frames: "12h", frame: "today" }), ["12h"]);
  // An explicit empty list still means all frames and ignores legacy `frame`.
  assert.deepEqual(selectedFrames({ frames: [], frame: "today" }), []);
});

// -----------------------------------------------------------------------------
// Numbers follow the HA language; a bad language tag falls back, never throws
// -----------------------------------------------------------------------------
import { fmtNum, fmtPct } from "../../custom_components/entity_state_tracker/frontend/entity-state-tracker-card.js";

test("fmtNum/fmtPct/fmtDuration: HA-language decimals + bad-tag fallback", () => {
  const de = { locale: { language: "de" } };
  assert.equal(fmtNum(1.5, 1, de), "1,5");
  assert.equal(fmtPct(12.34, de), "12,3 %");
  assert.equal(fmtPct(0.01, de), "<0,1 %");
  assert.equal(fmtPct(12.34), "12.3%");
  assert.equal(fmtPct(0.01), "<0.1%");
  assert.match(fmtDuration(5400, de), /^1,5 /);
  const bad = { locale: { language: "not a tag!" } };
  assert.equal(fmtNum(1.5, 1, bad), "1.5");
  assert.equal(fmtPct(12.34, bad), "12.3%");
});
