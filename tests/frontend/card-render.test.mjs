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
  assert.match(out, /No Entity State Tracker sensors found/);
});
