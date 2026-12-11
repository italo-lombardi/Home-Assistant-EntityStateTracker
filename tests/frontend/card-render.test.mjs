// Render-gating, tooltip, formatting and editor tests for the card (F-48).
//
// Run: node --test 'tests/frontend/*.test.mjs'
//
// Uses the same stubbed-Lit harness as card-logic.test.mjs: `html` flattens to
// text, so render output is assertable as a string. Fixtures build the minimal
// `hass` shape the card reads: states, entities (registry), devices, config.

import { test } from "node:test";
import assert from "node:assert/strict";
import { Card, Editor } from "./_harness.mjs";
import { fmtDate } from "../../custom_components/entity_state_tracker/frontend/entity-state-tracker-card.js";

const DOMAIN = "entity_state_tracker";
const DEV = "dev1";
const DUR = "sensor.t_duration_today";
const COMPLIANT = "binary_sensor.t_compliant_today";
const SOURCE = "light.group";

function st(state, attributes = {}) {
  return { entity_id: "", state, attributes, last_changed: "" };
}

// A tracker with one duration sensor (frame today) + one compliant binary on
// device DEV, tracking SOURCE (a light group with members a/b).
function makeHass(over = {}) {
  const states = {
    [DUR]: st("3600", {
      frame: "today",
      source_entity: SOURCE,
      window_seconds: 7200,
      unaccounted_seconds: 0,
    }),
    [COMPLIANT]: st("on", { frame: "today" }),
    [SOURCE]: st("on", { entity_id: ["light.a", "light.b"] }),
    "light.a": st("on"),
    "light.b": st("off"),
    "light.unrelated": st("off"),
    ...(over.states || {}),
  };
  return {
    states,
    entities: over.entities || {
      [DUR]: { device_id: DEV, translation_key: "duration" },
      [COMPLIANT]: { device_id: DEV, translation_key: "compliant" },
    },
    devices: over.devices || {
      [DEV]: { identifiers: [[DOMAIN, "entry1"]], name: "Tracker A" },
    },
    config: over.config || { time_zone: "UTC" },
  };
}

function card(hass, config = { tracker_id: "entry1" }) {
  const c = new Card();
  c.setConfig(config);
  c.hass = hass;
  return c;
}

// shouldUpdate(changedProps) with `hass` changed from oldHass to card.hass.
function updates(c, oldHass) {
  return c.shouldUpdate(new Map([["hass", oldHass]]));
}

function withState(hass, id, value) {
  return { ...hass, states: { ...hass.states, [id]: value } };
}

// --- F-14 / F-41: shouldUpdate watches everything the card shows ------------

test("shouldUpdate: a frame sensor going unavailable re-renders (F-14)", () => {
  const old = makeHass();
  // Unavailable entities carry no extra attributes — no `frame`.
  const c = card(withState(old, DUR, st("unavailable")));
  assert.equal(updates(c, old), true);
});

test("shouldUpdate: an unavailable sensor coming back re-renders (F-14)", () => {
  const old = withState(makeHass(), DUR, st("unavailable"));
  const c = card(makeHass());
  assert.equal(updates(c, old), true);
});

test("shouldUpdate: compliant binary change re-renders", () => {
  const old = makeHass();
  const c = card(withState(old, COMPLIANT, st("off", { frame: "today" })));
  assert.equal(updates(c, old), true);
});

test("shouldUpdate: source entity change re-renders (F-41)", () => {
  const old = makeHass();
  const c = card(
    withState(old, SOURCE, st("off", { entity_id: ["light.a", "light.b"] }))
  );
  assert.equal(updates(c, old), true);
});

test("shouldUpdate: group member change re-renders (F-41)", () => {
  const old = makeHass();
  const c = card(withState(old, "light.b", st("on")));
  assert.equal(updates(c, old), true);
});

test("shouldUpdate: zone rename re-renders for a person source (F-41)", () => {
  const person = "person.p";
  const base = makeHass({
    states: {
      [DUR]: st("1", { frame: "today", source_entity: person }),
      [person]: st("office"),
      "zone.office": st("0", { friendly_name: "Office" }),
    },
  });
  const c = card(
    withState(base, "zone.office", st("0", { friendly_name: "HQ" }))
  );
  assert.equal(updates(c, base), true);
});

test("shouldUpdate: zones are not watched for a non-zone source", () => {
  const base = makeHass({ states: { "zone.office": st("0") } });
  const c = card(withState(base, "zone.office", st("1")));
  assert.equal(updates(c, base), false);
});

test("shouldUpdate: device or entity registry change re-renders (F-41)", () => {
  const old = makeHass();
  const renamed = {
    ...old,
    devices: { [DEV]: { ...old.devices[DEV], name_by_user: "Renamed" } },
  };
  assert.equal(updates(card(renamed), old), true);
  const reg = { ...old, entities: { ...old.entities } };
  assert.equal(updates(card(reg), old), true);
});

test("shouldUpdate: a language change re-renders", () => {
  const old = { ...makeHass(), locale: { language: "en" } };
  assert.equal(updates(card({ ...old, locale: { language: "de" } }), old), true);
  assert.equal(updates(card({ ...old, locale: { language: "en" } }), old), false);
});

test("shouldUpdate: an unrelated entity change does not re-render", () => {
  const old = makeHass();
  const c = card(withState(old, "light.unrelated", st("on")));
  assert.equal(updates(c, old), false);
});

test("shouldUpdate: config change and first hass always render", () => {
  const c = card(makeHass());
  assert.equal(c.shouldUpdate(new Map([["_config", {}]])), true);
  assert.equal(c.shouldUpdate(new Map([["hass", undefined]])), true);
});

test("render: all sensors unavailable no longer shows stale numbers (F-14)", () => {
  const hass = makeHass();
  const c = card(hass);
  assert.match(c.render().__html, /3600|1\.0 h/);
  const down = withState(
    withState(hass, DUR, st("unavailable")),
    COMPLIANT,
    st("unavailable")
  );
  c.hass = down;
  assert.equal(updates(c, hass), true);
  const out = c.render().__html;
  assert.doesNotMatch(out, /1\.0 h/);
  assert.match(out, /sensors are unavailable right now/);
});

// --- F-42: touch tap-to-pin toggles -----------------------------------------

// A card whose _showTip doesn't need a DOM (renderRoot is absent in node, so it
// falls back to a large default box).
function tipCard() {
  return card(makeHass());
}
const INFO = { label: "On", secs: 60, pct: 50, color: "#000" };
const ev = (pointerType) => ({
  pointerType,
  clientX: 10,
  clientY: 10,
  stopPropagation() {},
});

// The real touch sequence: pointerenter → pointerleave → click.
function touchTap(c, info = INFO) {
  c._hoverTip(ev("touch"), info);
  c._leaveTip(ev("touch"));
  c._tapTip(ev("touch"), info);
}

test("touch: first tap pins, second tap on the same segment unpins (F-42)", () => {
  const c = tipCard();
  touchTap(c);
  assert.equal(c._tip?.pinned, true);
  touchTap(c);
  assert.equal(c._tip, null);
});

test("touch: tapping a different segment moves the pin", () => {
  const c = tipCard();
  touchTap(c);
  touchTap(c, { ...INFO, label: "Off", secs: 30 });
  assert.equal(c._tip.label, "Off");
  assert.equal(c._tip.pinned, true);
});

test("touch: same state in another frame row is a different segment", () => {
  const c = tipCard();
  touchTap(c);
  touchTap(c, { ...INFO, secs: 3600, pct: 20 });
  assert.equal(c._tip?.pinned, true);
});

test("tap anywhere else dismisses a pinned tip (F-42)", () => {
  const c = tipCard();
  touchTap(c);
  c._onDocPointer();
  assert.equal(c._tip, null);
});

test("mouse: hover shows, leave hides; a pinned tip ignores hover", () => {
  const c = tipCard();
  c._hoverTip(ev("mouse"), INFO);
  assert.equal(c._tip.label, "On");
  c._leaveTip(ev("mouse"));
  assert.equal(c._tip, null);
  c._tapTip(ev("mouse"), INFO);
  c._hoverTip(ev("mouse"), { ...INFO, label: "Off" });
  c._leaveTip(ev("mouse"));
  assert.equal(c._tip.label, "On");
  assert.equal(c._tip.pinned, true);
});

// --- F-43: pointermove over one segment does not re-render ------------------

function domCard() {
  const c = tipCard();
  const tooltip = {
    style: "",
    setAttribute(name, value) {
      if (name === "style") this.style = value;
    },
  };
  const wrap = {
    getBoundingClientRect: () => ({ left: 0, top: 0, width: 400, height: 300 }),
  };
  c.renderRoot = {
    querySelector: (sel) =>
      sel === ".est-tooltip" ? tooltip : sel === ".card-body-wrap" ? wrap : null,
  };
  return { c, tooltip };
}

const at = (x, y) => ({ pointerType: "mouse", clientX: x, clientY: y });

test("pointermove on the same segment moves the tooltip without a render (F-43)", () => {
  const { c, tooltip } = domCard();
  c._hoverTip(at(10, 10), INFO); // first show: assigns _tip (renders)
  const shown = c._tip;
  c._hoverTip(at(50, 20), INFO); // move: same object, style written directly
  assert.equal(c._tip, shown, "_tip must not be reassigned on a move");
  assert.equal(shown.x, 50);
  assert.equal(tooltip.style, "left:62px;top:32px;transform:translate(0, 0);");
});

test("moving onto another segment reassigns _tip (renders new content)", () => {
  const { c } = domCard();
  c._hoverTip(at(10, 10), INFO);
  const shown = c._tip;
  c._hoverTip(at(20, 10), { ...INFO, label: "Off" });
  assert.notEqual(c._tip, shown);
  assert.equal(c._tip.label, "Off");
});

test("tooltip flips left past the midline and up near the bottom", () => {
  const { c, tooltip } = domCard();
  c._hoverTip(at(10, 10), INFO);
  c._hoverTip(at(300, 250), INFO);
  assert.equal(
    tooltip.style,
    "left:288px;top:238px;transform:translate(-100%, -100%);"
  );
  assert.match(c._renderTip().__html, /left:288px;top:238px/);
});

// --- F-40: the card passes the server zone (or the browser's, if the user's
// profile says "local") to the "since" date ---------------------------------

function gapHass(config, locale) {
  const hass = makeHass({ config });
  hass.locale = locale;
  hass.states[DUR] = st("3600", {
    frame: "today",
    source_entity: SOURCE,
    window_seconds: 7200,
    unaccounted_seconds: 3600,
    has_gap: true,
    window_coverage: 0.5,
    data_start: "2026-03-01T00:00:00+01:00",
  });
  return hass;
}

test("render: 'since' date uses hass.config.time_zone (F-40)", () => {
  const out = card(gapHass({ time_zone: "Europe/Rome" })).render().__html;
  assert.match(out, /since [^<]*\b1\b/);
  const ny = card(gapHass({ time_zone: "America/New_York" })).render().__html;
  assert.match(ny, /since [^<]*28/);
});

test("render: profile time_zone 'local' uses the browser zone", () => {
  const out = card(
    gapHass({ time_zone: "Asia/Tokyo" }, { time_zone: "local" })
  ).render().__html;
  const iso = "2026-03-01T00:00:00+01:00";
  const browser = fmtDate(iso, undefined);
  assert.ok(out.includes(`since ${browser}`), out);
  // Where the browser zone gives a different day (e.g. UTC CI), prove the
  // server zone was NOT used.
  const server = fmtDate(iso, "Asia/Tokyo");
  if (browser !== server) assert.ok(!out.includes(`since ${server}`), out);
});

test("render: dates and clock times follow the HA language, not the browser's", () => {
  const out = card(
    gapHass({ time_zone: "Europe/Rome" }, { language: "de" })
  ).render().__html;
  const iso = "2026-03-01T00:00:00+01:00";
  const de = fmtDate(iso, "Europe/Rome", "de");
  assert.notEqual(de, fmtDate(iso, "Europe/Rome", "en"));
  assert.ok(out.includes(de), out);

  const now = new Date();
  const hass = makeHass();
  hass.locale = { language: "ko" };
  hass.states[SOURCE] = { ...hass.states[SOURCE], last_changed: now.toISOString() };
  const html = card(hass).render().__html;
  const clock = (l) => now.toLocaleTimeString(l, { hour: "2-digit", minute: "2-digit" });
  assert.ok(html.includes(clock("ko")), html);
  assert.ok(!html.includes(clock("en")), html);
});

// --- G-06: editor tracker <select> has an empty placeholder -----------------

function editor(config, hass = makeHass()) {
  const e = new Editor();
  e.hass = hass;
  e.setConfig(config);
  return e;
}

test("editor: no tracker_id selects the blank placeholder, not the first tracker (G-06)", () => {
  const out = editor({ type: "custom:entity-state-tracker-card" }).render().__html;
  assert.match(out, /<option\s+value=""\s+disabled\s+hidden\s+\?selected=true/);
  assert.match(out, /value=entry1\s+\?selected=false/);
});

test("editor: a set tracker_id selects it, the placeholder is not selected", () => {
  const out = editor({ tracker_id: "entry1" }).render().__html;
  assert.match(out, /<option\s+value=""\s+disabled\s+hidden\s+\?selected=false/);
  assert.match(out, /value=entry1\s+\?selected=true/);
});

test("editor: picking the only tracker writes tracker_id and its frames", () => {
  const e = editor({ type: "custom:entity-state-tracker-card" });
  let fired = null;
  e.dispatchEvent = (ev) => (fired = ev.detail.config);
  globalThis.CustomEvent ??= class {
    constructor(type, init) {
      this.type = type;
      this.detail = init?.detail;
    }
  };
  e._updateConfig({ tracker_id: "entry1", frames: ["today"], frame: undefined });
  assert.deepEqual(fired, {
    type: "custom:entity-state-tracker-card",
    tracker_id: "entry1",
    frames: ["today"],
  });
});

test("render: `frames: today` (YAML string) shows only that frame (P-13)", () => {
  const hass = makeHass();
  hass.states["sensor.t_duration_7d"] = st("60", {
    frame: "7d",
    source_entity: SOURCE,
    window_seconds: 7200,
    unaccounted_seconds: 0,
  });
  hass.entities["sensor.t_duration_7d"] = {
    device_id: DEV,
    translation_key: "duration",
  };
  const c = card(hass, { tracker_id: "entry1", frames: "7d" });
  const shown = c._framesToShow(c._trackerSensors()).map((s) => s.frame);
  assert.deepEqual(shown, ["7d"]);
});

// --- F-48: discovery, error states and config validation --------------------

test("setConfig: missing tracker_id and unknown chart are rejected", () => {
  const c = new Card();
  assert.throws(() => c.setConfig({}), /tracker_id/);
  assert.throws(
    () => c.setConfig({ tracker_id: "entry1", chart: "radar" }),
    /Unknown chart type/
  );
  c.setConfig({ tracker_id: "entry1" });
  assert.equal(c._config.chart, "bars");
});

test("render: error states", () => {
  const c = new Card();
  c.setConfig({ tracker_id: "entry1" });
  assert.match(c.render().__html, /Card not configured/);
  c.hass = makeHass({ devices: {} });
  assert.match(c.render().__html, /No Entity State Tracker sensors found/);
  c.setConfig({ tracker_id: "entry1", frames: ["year"] });
  c.hass = makeHass();
  assert.match(c.render().__html, /No frames match the configured filter/);
});

test("render: all sensors unavailable vs a tracker with no sensors", () => {
  const down = makeHass({
    states: { [DUR]: st("unavailable"), [COMPLIANT]: st("unavailable") },
  });
  const out = card(down).render().__html;
  assert.match(out, /This tracker's sensors are unavailable right now\./);
  assert.doesNotMatch(out, /No Entity State Tracker sensors found/);
  // Registered on the device but with no state at all (unloaded) = unavailable.
  const gone = makeHass();
  delete gone.states[DUR];
  delete gone.states[COMPLIANT];
  assert.match(card(gone).render().__html, /unavailable right now/);
  // Device exists but carries no entities, or no device: truly not found.
  for (const hass of [makeHass({ entities: {} }), makeHass({ devices: {} })]) {
    const msg = card(hass).render().__html;
    assert.match(msg, /No Entity State Tracker sensors found for this tracker\./);
    assert.doesNotMatch(msg, /unavailable right now/);
  }
  // One sensor still up (no frame yet), the other down: not "all unavailable".
  const partial = makeHass({
    states: { [DUR]: st("unknown"), [COMPLIANT]: st("unavailable") },
  });
  assert.match(card(partial).render().__html, /No Entity State Tracker sensors found/);
});

test("discovery: by device + translation key, so a renamed entity_id is still found", () => {
  const renamed = "sensor.my_custom_name";
  const hass = makeHass({
    states: { [renamed]: st("10", { frame: "24h", source_entity: SOURCE }) },
  });
  hass.entities[renamed] = { device_id: DEV, translation_key: "duration" };
  // Another tracker's sensor on a different device is not picked up.
  hass.states["sensor.other"] = st("5", { frame: "today" });
  hass.entities["sensor.other"] = { device_id: "dev2", translation_key: "duration" };
  const frames = card(hass)._trackerSensors().map((s) => s.entity_id);
  assert.deepEqual(frames, [DUR, renamed]); // canonical order: today, 24h
});

test("getStubConfig: first tracker with all its frames; none → empty id", () => {
  assert.deepEqual(Card.getStubConfig(makeHass()), {
    tracker_id: "entry1",
    chart: "bars",
    frames: ["today"],
  });
  assert.deepEqual(Card.getStubConfig(makeHass({ devices: {} })), {
    tracker_id: "",
    chart: "bars",
  });
});
