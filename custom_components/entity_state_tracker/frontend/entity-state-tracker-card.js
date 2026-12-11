/**
 * Entity State Tracker Card
 * Custom Lovelace card for the Home Assistant Entity State Tracker integration.
 *
 * Renders the per-frame duration / breakdown sensors this integration emits as
 * one of three charts (bars | pie | table). One self-contained file, vanilla
 * LitElement via the home-assistant-main prototype. UI text lives in
 * CARD_STRINGS below and renders in the user's HA language (t()).
 */

const CARD_VERSION = "0.3.0";

// Every user-visible string the card renders. `{name}` = interpolated value.
// Count-bearing strings are plural families `<base>_<category>`, one key per
// CLDR plural category of the locale (Intl.PluralRules); `_other` is required.
// Only `en` ships here; other locales (same key set, same placeholders — a test
// enforces it) are added from translator output. Entity ids, state values and
// frame labels are NOT in here: HA / the backend already localize those.
export const CARD_STRINGS = {
  en: {
    card_description:
      "Time-in-state and transition metrics per frame — bars, pie, or table.",
    error_no_tracker_id:
      "You must define a 'tracker_id' in the card configuration.",
    error_unknown_chart: "Unknown chart type '{chart}' (use bars|pie|table).",
    not_configured: "Card not configured.",
    no_sensors: "No Entity State Tracker sensors found for this tracker.",
    sensors_unavailable: "This tracker's sensors are unavailable right now.",
    no_frames_match: "No frames match the configured filter.",
    members_heading: "Members · live state",
    entity_unavailable: "unavailable",
    state_unknown: "unknown",
    tracking_unavailable: "Tracking: {name} · unavailable",
    tracking_now: "Tracking: {name} · now {state}",
    since_time: "since {time}",
    changed_min_ago_one: "changed {n} min ago",
    changed_min_ago_other: "changed {n} min ago",
    changed_h_ago_one: "changed {n} h ago",
    changed_h_ago_other: "changed {n} h ago",
    changed_d_ago_one: "changed {n} d ago",
    changed_d_ago_other: "changed {n} d ago",
    data_since: "since {date}",
    duration_s: "{n} s",
    duration_min: "{n} min",
    duration_h: "{n} h",
    duration_d: "{n} d",
    visits_one: "{count} visit",
    visits_other: "{count} visits",
    tooltip_avg: "avg {duration}",
    transition_state: "{state} — {visits}",
    avg_per_visit: "avg {duration} per visit",
    tracked_states_group: "tracked states",
    tracked_slice: "tracked",
    compliance_met: "Compliant · {pct}",
    compliance_unmet: "Not compliant · {pct}",
    compliance_score: "compliance {pct}",
    tracked_state_line: "Tracked state: {states}",
    tracked_states_line: "Tracked states: {states}",
    compliance_target: "Compliance target ≥ {threshold}%",
    compliance: "Compliance",
    column_frame: "Frame",
    column_duration: "Duration",
    slice_no_data: "No data",
    slice_untracked: "other",
    more_states_one: "… {count} more",
    more_states_other: "… {count} more",
    editor_tracker: "Tracker",
    editor_tracker_not_found: "{id} (not found)",
    editor_no_trackers:
      "No Entity State Tracker trackers found. Add one via Settings → Devices & Services first.",
    editor_tracker_hint:
      "Pick the tracker to show — the card finds all its frames automatically.",
    editor_chart: "Chart",
    editor_chart_bars: "Bars (one row per frame)",
    editor_chart_pie: "Pie (a donut per frame)",
    editor_chart_table: "Table (states grouped by frame)",
    editor_frames: "Frames",
    editor_frames_hint:
      "Which frames to show (pie draws one donut each). None checked = all frames.",
    editor_compliance_pie: "Show compliance gauge",
    editor_compliance_pie_hint:
      "Adds a compliance-score gauge (green when the target is met, red when not) beside the state pie.",
    editor_group_members: "Show group members",
    editor_group_members_hint:
      "The tracked entity is a group — list its members with their current live state below the chart. Shows live states only, not tracked history.",
    editor_show_states: "Show per-state breakdown",
    editor_show_states_hint:
      "Adds a per-state table under each frame's total. Off by default — the table shows frame totals only.",
    editor_limit_states: "Limit to 5 states per frame",
    editor_limit_states_hint:
      "Shows the top 5 states in each frame; the rest collapse into a “… N more” row with their combined %.",
    editor_title: "Title (optional)",
    editor_title_placeholder: "Defaults to the tracker's name",
  },
};

// The CARD_STRINGS locale for the user's HA language: exact tag ("pt-BR",
// "zh-Hans"), then its base ("pt"), then Chinese script (zh-TW/zh-HK/zh-MO →
// zh-Hant, any other zh → zh-Hans), then English.
function cardLocale(hass) {
  const lang = hass?.locale?.language || hass?.language || "en";
  const base = lang.split("-")[0];
  const zh = /^zh-(hant|tw|hk|mo)\b/i.test(lang) ? "zh-Hant" : "zh-Hans";
  if (CARD_STRINGS[lang]) return lang;
  if (CARD_STRINGS[base]) return base;
  if (base === "zh" && CARD_STRINGS[zh]) return zh;
  return "en";
}

function cardStrings(hass) {
  return CARD_STRINGS[cardLocale(hass)];
}

// Translate `key`, filling `{name}` placeholders from `vars`. A placeholder
// filled with a Lit template (a clickable name) makes the result an array of
// parts, which Lit renders in order; otherwise it is a plain string.
export function t(hass, key, vars) {
  const text = cardStrings(hass)[key] ?? CARD_STRINGS.en[key] ?? key;
  if (!vars) return text;
  const parts = text
    .split(/\{(\w+)\}/)
    .map((p, i) => (i % 2 ? vars[p] ?? `{${p}}` : p));
  return parts.some((p) => typeof p === "object") ? parts : parts.join("");
}

// Plural form of family `base` for `count`: `<base>_<category>` by the
// locale's CLDR rules (Intl.PluralRules), else `<base>_other`.
export function tn(hass, base, count, vars) {
  const locale = cardLocale(hass);
  const key = `${base}_${new Intl.PluralRules(locale).select(count)}`;
  return t(hass, key in CARD_STRINGS[locale] ? key : `${base}_other`, vars);
}

console.info(
  `%c ENTITY-STATE-TRACKER-CARD %c v${CARD_VERSION} %c — github.com/italo-lombardi `,
  "color: white; background: #7e57c2; font-weight: bold; padding: 2px 6px; border-radius: 3px 0 0 3px;",
  "color: #7e57c2; background: #ede7f6; font-weight: bold; padding: 2px 6px;",
  "color: #9e9e9e; background: #ede7f6; padding: 2px 6px; border-radius: 0 3px 3px 0;"
);

window.customCards = window.customCards || [];
window.customCards.push({
  type: "entity-state-tracker-card",
  name: "Entity State Tracker Card",
  // No hass is handed to a card at load; read HA's root element if it is up.
  description: t(
    globalThis.document?.querySelector?.("home-assistant")?.hass,
    "card_description"
  ),
  preview: true,
  documentationURL:
    "https://github.com/italo-lombardi/Home-Assistant-EntityStateTracker",
});

// Canonical no-build LitElement bootstrap — matches the Entity Availability card
// and thomasloven/lovelace-card-tools. home-assistant-main / hui-view are in
// HA's initial bundle, so they're always defined before card JS runs.
const LitElement = Object.getPrototypeOf(
  customElements.get("home-assistant-main") || customElements.get("hui-view")
);
const html = LitElement.prototype.html;
const nothing = LitElement.prototype.nothing ?? "";
const css =
  LitElement.prototype.css ||
  (() => {
    class CSSResult {
      constructor(cssText) {
        this.cssText = cssText;
        this._styleSheet = null;
      }
      get styleSheet() {
        if (this._styleSheet === null && window.CSSStyleSheet) {
          try {
            this._styleSheet = new CSSStyleSheet();
            this._styleSheet.replaceSync(this.cssText);
          } catch (e) {
            this._styleSheet = null;
          }
        }
        return this._styleSheet;
      }
      toString() {
        return this.cssText;
      }
    }
    return (strings, ...values) =>
      new CSSResult(
        strings.reduce(
          (acc, str, i) =>
            acc + str + (values[i] != null ? String(values[i]) : ""),
          ""
        )
      );
  })();

// Canonical frame order + labels, mirroring helpers.py `_FRAME_LABELS`.
const FRAME_ORDER = ["today", "yesterday", "24h", "week", "last_week", "7d", "30d", "month", "last_month", "year", "365d"];
const FRAME_LABELS = {
  today: "Today",
  yesterday: "Yesterday",
  "24h": "Last 24 hours",
  week: "This week",
  last_week: "Last week",
  "7d": "Last 7 days",
  "30d": "Last 30 days",
  month: "This month",
  last_month: "Last month",
  year: "This year",
  "365d": "Last 365 days",
};

// Custom rolling frames (#61): "<N><unit>" keys (e.g. "12h", "3d") a user may
// add alongside the predefined frames. FRAME_ORDER is an ORDER HINT, not an
// allowlist — a discovered sensor carrying any frame attribute is kept; unknown
// (custom) frames sort AFTER the predefined ones, by their real duration. Mirror
// helpers.py parse_custom_frame / _custom_frame_label for the ENGLISH fallback
// label only; when a sensor carries the backend's localized frame_label
// attribute, frameLabelOf shows that instead.
const _FRAME_UNIT_SECONDS = { m: 60, h: 3600, d: 86400, w: 604800 };
const _FRAME_UNIT_WORD = { m: "minute", h: "hour", d: "day", w: "week" };
const _CUSTOM_FRAME_RE = /^([1-9]\d*)([mhdw])$/;
const _CUSTOM_FRAME_MIN_SECONDS = 60; // 1 minute (SCAN_INTERVAL)
const _CUSTOM_FRAME_MAX_SECONDS = 365 * 86400; // 365 days

// Exported for unit tests (harmless in-browser: an unused named export on a
// `type: module` script). Pure, deterministic, mirroring helpers.py —
// including the 1m floor / 365d ceiling, so an out-of-bounds hand-edited
// Lovelace key is rejected identically to the backend (and no absurd
// "Last 1e22 days" label can be synthesized from a garbage magnitude).
export function parseCustomFrame(key) {
  const m = _CUSTOM_FRAME_RE.exec(key);
  if (!m) return null;
  const secs = Number(m[1]) * _FRAME_UNIT_SECONDS[m[2]];
  if (secs < _CUSTOM_FRAME_MIN_SECONDS || secs > _CUSTOM_FRAME_MAX_SECONDS)
    return null;
  return secs;
}

export function customFrameLabel(key) {
  // "12h" -> "Last 12 hours"; null if not a valid custom key (caller falls back).
  const m = _CUSTOM_FRAME_RE.exec(key);
  if (!m || parseCustomFrame(key) === null) return null;
  const n = Number(m[1]);
  const word = _FRAME_UNIT_WORD[m[2]];
  return `Last ${n} ${word}${n === 1 ? "" : "s"}`;
}

export function frameOrderIndex(frame) {
  // Predefined frames keep their canonical position; custom frames sort after
  // all predefined (base offset) by duration, so ordering is stable.
  const i = FRAME_ORDER.indexOf(frame);
  if (i >= 0) return i;
  const secs = parseCustomFrame(frame);
  return secs === null ? Number.MAX_SAFE_INTEGER : FRAME_ORDER.length + secs;
}

export function frameLabelOf(frame, attrs) {
  // Prefer the backend-localized label (sensor `frame_label` attribute, HA
  // server language); fall back to the English predefined/custom label, then the
  // raw key. The fallback covers a cold start (no attrs yet) or an older backend
  // that doesn't expose frame_label.
  return (
    (attrs && attrs.frame_label) ||
    FRAME_LABELS[frame] ||
    customFrameLabel(frame) ||
    frame
  );
}

// Backend integration domain (device identifier + entity platform key). All of
// one tracker's entities live on a service device with identifier
// (DOMAIN, entry_id); the card discovers them by that device, never by parsing
// the entity_id string — so a user may rename any sensor's id freely.
const DOMAIN = "entity_state_tracker";

// translation_key values (backend TRANSLATION_KEY_*). The card charts the two
// per-frame metrics; the rest (percent/compliance/binary) aren't charted.
const TK_DURATION = "duration";
const TK_BREAKDOWN = "breakdown";
const TK_COMPLIANT = "compliant";
const CHART_METRICS = [TK_DURATION, TK_BREAKDOWN];

// Sort state names alphabetically, but keep the two "no reading" states
// (unavailable/unknown) at the end — they're noise, not a state you tracked on
// purpose. Mirrors the config-flow prefill sort so display and setup agree.
const _STATE_TAIL = { unavailable: 1, unknown: 1 };
function sortStates(states) {
  return [...states].sort((a, b) => {
    const ta = _STATE_TAIL[a] ? 1 : 0;
    const tb = _STATE_TAIL[b] ? 1 : 0;
    return ta - tb || String(a).localeCompare(String(b));
  });
}

// Effective frame selection for a card config: the `frames` array (a single
// `frames: today` string counts as one frame), or the legacy single `frame`
// string, ordered by frameOrderIndex. Empty = all frames. Shared by
// the card renderer and the editor so the two never drift. Exported for unit
// tests (harmless in-browser named export) — the "keep custom keys" behaviour
// has no other runnable guard.
export function selectedFrames(config) {
  const pick = config.frames ?? config.frame;
  const raw = Array.isArray(pick) ? pick : pick ? [pick] : [];
  // Keep every configured frame (predefined OR custom), ordered. Not an
  // allowlist — a custom key the user enabled must survive here.
  return [...raw].sort((a, b) => frameOrderIndex(a) - frameOrderIndex(b));
}

// Every frame a tracker actually publishes, in canonical order — the default
// selection for a fresh card so it opens with all real (enabled) frames checked.
function allFramesFor(hass, trackerId) {
  const set = new Set(
    trackerFrameSensors(hass, trackerId).map((s) => s.frame)
  );
  return [...set].sort((a, b) => frameOrderIndex(a) - frameOrderIndex(b));
}

// -----------------------------------------------------------------------------
// Deterministic per-state color.
//
// A state ALWAYS maps to the same color and a new slice never recolors existing
// ones. Common states get a SEMANTIC color (on=green, off=slate, home=green,
// away/off-ish=slate, unavailable/unknown=muted grey) so binary-sensor charts
// read intuitively; every other state hash-indexes into a fixed high-contrast
// categorical PALETTE (colorblind-friendly, no muddy red/blue pairs). Shared by
// pie, table and stacked bars, so all three agree.
// -----------------------------------------------------------------------------
const STATE_PALETTE = [
  "#4c8bf5", // blue
  "#f5a623", // amber
  "#7b61ff", // violet
  "#2ecc71", // green
  "#ff6b6b", // coral
  "#00b8a9", // teal
  "#e056fd", // magenta
  "#f9c80e", // yellow
  "#5f6caf", // indigo
  "#e17055", // burnt orange
];
const SEMANTIC_COLORS = {
  on: "#2ecc71",
  off: "#5c6b7a",
  home: "#2ecc71",
  away: "#5c6b7a",
  open: "#2ecc71",
  closed: "#5c6b7a",
  unavailable: "#9aa4ad",
  unknown: "#c2c8cf",
};

// Convert a stored state key ("train station", "not_home") to a
// human-readable label ("Train Station", "Not Home").
function toLabel(state) {
  return String(state)
    .replace(/_/g, " ")
    .replace(/(^|[\s])\S/g, (c) => c.toUpperCase());
}

// A person/device_tracker inside a zone reports that zone's friendly name as
// its state — but EST lowercases every state key for storage (engine.py), so
// "Zone One (Suffix)" becomes "zone one (suffix)". toLabel()
// only re-cases word-initial chars, so "(suffix)" can never recover its "S".
// Resolve the key back to the zone's LIVE friendly name from hass instead of
// reconstructing it. Returns null when no zone's friendly name matches.
//
// Gated to person/device_tracker by the CALLER: only those domains report a
// zone name as state, so a climate "away" or vacuum state that happens to
// match a zone's name must NOT be rewritten (mirrors config_flow's
// _ZONE_STATE_DOMAINS gate).
//
// Match key folds exactly like Python normalize_state (lowercase, `_`→space,
// collapse whitespace) so card and backend agree even if engine storage ever
// changes its separators. Ambiguous (two zones fold to one key) → null, never
// guess — same contract as helpers.zone_label_map.
function normalizeStateKey(s) {
  return String(s).trim().toLowerCase().replace(/_/g, " ").replace(/\s+/g, " ");
}
function zoneFriendlyName(hass, rawValue) {
  if (!hass || !hass.states || rawValue == null) return null;
  const key = normalizeStateKey(rawValue);
  let hit = null;
  for (const id in hass.states) {
    if (!id.startsWith("zone.")) continue;
    const friendly = hass.states[id].attributes?.friendly_name;
    if (friendly && normalizeStateKey(friendly) === key) {
      if (hit !== null && hit !== friendly) return null; // ambiguous → no guess
      hit = friendly;
    }
  }
  return hit;
}

function stateHashIndex(state, mod) {
  let h = 0x811c9dc5;
  const str = String(state);
  for (let i = 0; i < str.length; i++) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 0x01000193);
  }
  return (h >>> 0) % mod;
}

function stateColor(state) {
  const key = String(state).toLowerCase();
  if (key in SEMANTIC_COLORS) return SEMANTIC_COLORS[key];
  return STATE_PALETTE[stateHashIndex(key, STATE_PALETTE.length)];
}

// -----------------------------------------------------------------------------
// Formatting helpers
// -----------------------------------------------------------------------------
// The unit is picked from the ROUNDED value, so 3599 s reads "1.0 h", not
// "60 min", and 86399 s reads "1.0 d", not "24.0 h". Exported for unit tests.
export function fmtDuration(seconds, hass) {
  if (seconds == null || isNaN(seconds)) return "—";
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return t(hass, "duration_s", { n: s });
  const m = s / 60;
  const mins = m.toFixed(m < 10 ? 1 : 0);
  if (Number(mins) < 60) return t(hass, "duration_min", { n: mins });
  const hours = (m / 60).toFixed(1);
  if (Number(hours) < 24) return t(hass, "duration_h", { n: hours });
  return t(hass, "duration_d", { n: (s / 86400).toFixed(1) });
}

function fmtPct(pct) {
  if (pct == null || isNaN(pct)) return "—";
  const n = Math.max(0, Math.min(100, Number(pct)));
  // A nonzero-but-tiny slice must not read "0.0%" (mirrors the backend sentinel);
  // display-only string, the numeric attribute stays numeric.
  if (n > 0 && n < 0.1) return "<0.1%";
  return `${n.toFixed(1)}%`;
}

// "1 visit" / "N visits", in the locale's plural form.
function visitsText(hass, count) {
  return tn(hass, "visits", count, { count });
}

// The time zone dates are shown in, as HA's own frontend resolves it: the
// server's zone unless the user's profile picks "local" (the browser's zone).
// The backend's data_start is a SERVER-local midnight, so formatting it in the
// browser's zone could show the previous day.
function displayTimeZone(hass) {
  if (hass?.locale?.time_zone === "local") return undefined;
  return hass?.config?.time_zone || undefined;
}

// Exported for unit tests (harmless in-browser named export).
export function fmtDate(iso, timeZone) {
  if (!iso) return "";
  const d = new Date(iso);
  if (isNaN(d.getTime())) return String(iso);
  const opts = { year: "numeric", month: "short", day: "numeric" };
  try {
    return d.toLocaleDateString(undefined, { ...opts, timeZone });
  } catch (e) {
    // Unknown zone name (RangeError): fall back to the browser's zone.
    return d.toLocaleDateString(undefined, opts);
  }
}

// Compact "changed 2 h ago" / "since 14:32"-style suffix for the source
// entity's last_changed. Same-day → clock time ("since 14:32"); older → a
// coarse relative age ("changed 3 d ago"). Locale clock, no external deps.
function fmtLastChanged(iso, hass) {
  if (!iso) return "";
  const d = new Date(iso);
  if (isNaN(d.getTime())) return "";
  const now = Date.now();
  const diffMs = now - d.getTime();
  if (diffMs < 0) return "";
  const sameDay = new Date().toDateString() === d.toDateString();
  if (sameDay) {
    return t(hass, "since_time", {
      time: d.toLocaleTimeString(undefined, {
        hour: "2-digit",
        minute: "2-digit",
      }),
    });
  }
  const mins = Math.floor(diffMs / 60000);
  if (mins < 60) return tn(hass, "changed_min_ago", mins, { n: mins });
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return tn(hass, "changed_h_ago", hrs, { n: hrs });
  const days = Math.floor(hrs / 24);
  return tn(hass, "changed_d_ago", days, { n: days });
}

// Tooltip identity: one state appears in every frame row, so the label alone
// does not identify a segment; label + seconds + share does.
function tipKey(t) {
  return `${t.label}|${t.secs}|${t.pct}`;
}

// Tooltip position: anchor to the pointer and flip on both axes near the card
// edges so the tooltip is never clipped. Past the vertical midline it grows
// LEFT (translateX -100%), in the bottom band it grows UP (translateY -100%).
// CSS transforms do the sizing, so no width/height measurement is needed.
function tipStyle(t) {
  const w = t.w || 9999;
  const flipX = t.x > w / 2;
  const flipY = t.h != null && t.y + 96 > t.h;
  const left = flipX ? t.x - 12 : t.x + 12;
  const top = flipY ? t.y - 12 : t.y + 12;
  const tx = flipX ? "-100%" : "0";
  const ty = flipY ? "-100%" : "0";
  return `left:${left}px;top:${top}px;transform:translate(${tx}, ${ty});`;
}

// Registry-based discovery (mirrors the Entity Guard card). Every entity of one
// tracker lives on a service device with identifier (DOMAIN, entry_id); we key
// off that device_id and each entity's translation_key, NEVER the entity_id
// string — so a user may rename any sensor's id and the card still finds it.

// The device_id of the tracker whose config-entry id is `trackerId`, or "".
function deviceIdForTracker(hass, trackerId) {
  if (!hass || !trackerId) return "";
  const devices = hass.devices || {};
  for (const devId of Object.keys(devices)) {
    const ids = devices[devId]?.identifiers;
    if (!Array.isArray(ids)) continue;
    for (const pair of ids) {
      if (Array.isArray(pair) && pair[0] === DOMAIN && pair[1] === trackerId) {
        return devId;
      }
    }
  }
  return "";
}

// An entity's translation_key (registry entry, falling back to the live-state
// attribute HA copies onto states). This is the backend metric key
// (duration/breakdown/percent/…), stable across any entity_id rename.
function translationKeyOf(hass, id) {
  const entry = hass?.entities?.[id];
  const st = hass?.states?.[id];
  return entry?.translation_key || st?.attributes?.translation_key || null;
}

// The frame KEY a per-frame sensor reports, read straight off its `frame`
// attribute (backend emits the raw key: today/24h/7d/…). No id parsing.
function frameOf(hass, id) {
  return hass?.states?.[id]?.attributes?.frame ?? null;
}

// The chartable frame sensors of one tracker: sensor entities on the tracker's
// device whose translation_key is a chart metric (duration or breakdown) and
// which carry a frame. Returns [{entity_id, frame, translationKey}].
function trackerFrameSensors(hass, trackerId) {
  const devId = deviceIdForTracker(hass, trackerId);
  if (!devId) return [];
  const entities = hass.entities || {};
  const out = [];
  for (const id of Object.keys(entities)) {
    if (!id.startsWith("sensor.")) continue;
    if (entities[id]?.device_id !== devId) continue;
    const tk = translationKeyOf(hass, id);
    if (!CHART_METRICS.includes(tk)) continue;
    const frame = frameOf(hass, id);
    if (!frame) continue; // cold start before first coordinator refresh
    out.push({ entity_id: id, frame, translationKey: tk });
  }
  return out;
}

// True when the tracker's device has entities and every one of them is
// unavailable (or has no state at all) — e.g. the integration is unloaded.
function trackerUnavailable(hass, trackerId) {
  const devId = deviceIdForTracker(hass, trackerId);
  if (!devId) return false;
  const ids = Object.keys(hass.entities || {}).filter(
    (id) => hass.entities[id]?.device_id === devId
  );
  return (
    ids.length > 0 &&
    ids.every(
      (id) => (hass.states?.[id]?.state ?? "unavailable") === "unavailable"
    )
  );
}

// Discover every tracker present in `hass`, each as {trackerId, label} — the
// value the card's `tracker` config expects. Iterates the service devices this
// integration registers (identifier (DOMAIN, entry_id)); label = device name.
function trackerOptions(hass) {
  if (!hass) return [];
  const devices = hass.devices || {};
  const out = [];
  for (const devId of Object.keys(devices)) {
    const ids = devices[devId]?.identifiers;
    if (!Array.isArray(ids)) continue;
    for (const pair of ids) {
      if (Array.isArray(pair) && pair[0] === DOMAIN) {
        const dev = devices[devId];
        out.push({
          trackerId: pair[1],
          label: dev.name_by_user || dev.name || pair[1],
        });
        break;
      }
    }
  }
  return out.sort((a, b) => a.label.localeCompare(b.label));
}

// The tracker's device name, or "".
function deviceNameOf(hass, trackerId) {
  const devId = deviceIdForTracker(hass, trackerId);
  const dev = devId ? hass?.devices?.[devId] : null;
  return (dev && (dev.name_by_user || dev.name)) || "";
}

// -----------------------------------------------------------------------------
const cardStyles = css`
  :host {
    --est-text-primary: var(--primary-text-color, #212121);
    --est-text-secondary: var(--secondary-text-color, #727272);
    --est-divider: var(--divider-color, rgba(0, 0, 0, 0.12));
    --est-bar-bg: var(--disabled-color, #bdbdbd);
    /* Darker grey for the specific-mode pie's "other" (non-tracked time) slice,
       so it reads as distinct from the lighter --est-bar-bg "No data" slice. */
    --est-bar-bg-alt: var(--secondary-text-color, #727272);
    --est-accent: var(--primary-color, #7e57c2);
  }

  ha-card {
    overflow: hidden;
  }

  .card-header {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 16px 16px 8px;
  }

  .header-icon {
    --mdc-icon-size: 22px;
    color: var(--est-accent);
    flex-shrink: 0;
  }

  .title {
    font-size: 16px;
    font-weight: 500;
    color: var(--est-text-primary);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .header-text {
    min-width: 0;
    flex: 1;
  }

  .source-context {
    font-size: 12px;
    color: var(--est-text-secondary);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    margin-top: 2px;
  }

  .source-context .current {
    color: var(--est-text-primary);
    font-weight: 500;
  }

  .source-context .source-link {
    color: var(--est-text-primary);
    font-weight: 500;
    cursor: pointer;
    border-radius: 3px;
  }

  .source-context .source-link:hover {
    color: var(--est-accent);
    text-decoration: underline;
  }

  .source-context .source-link:focus-visible {
    outline: 2px solid var(--est-accent);
    outline-offset: 1px;
  }

  .body {
    padding: 4px 16px 16px;
  }

  /* Group members (tier-1 live states) — a chart-agnostic block below .body */
  .group-members {
    padding: 0 16px 12px;
  }
  .group-members .gm-head {
    font-size: 12px;
    font-weight: 600;
    color: var(--est-text-secondary, var(--secondary-text-color));
    margin: 4px 0 6px;
  }
  .group-members .gm-list {
    list-style: none;
    margin: 0;
    padding: 0;
  }
  .group-members .gm-row {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 3px 0;
    font-size: 12px;
  }
  /* Neutral list bullet — a marker only, no per-member status meaning. */
  .group-members .gm-bullet {
    flex: 0 0 auto;
    color: var(--est-text-secondary, var(--secondary-text-color));
    opacity: 0.6;
  }
  .group-members .gm-name {
    flex: 1 1 auto;
    color: var(--est-text-primary, var(--primary-text-color));
    cursor: pointer;
    border-radius: 3px;
  }
  .group-members .gm-name:hover {
    color: var(--est-accent);
    text-decoration: underline;
  }
  .group-members .gm-name:focus-visible {
    outline: 2px solid var(--est-accent);
    outline-offset: 1px;
  }
  .group-members .gm-state {
    flex: 0 0 auto;
    color: var(--est-text-secondary, var(--secondary-text-color));
    cursor: pointer;
    border-radius: 3px;
  }
  .group-members .gm-state:hover {
    color: var(--est-accent);
    text-decoration: underline;
  }
  .group-members .gm-state:focus-visible {
    outline: 2px solid var(--est-accent);
    outline-offset: 1px;
  }

  .error-message {
    padding: 16px;
    color: var(--error-color, #f44336);
    font-size: 14px;
  }

  /* Bars */
  .bars-note {
    font-size: 13px;
    font-weight: 500;
    color: var(--est-text-primary);
    margin-bottom: 8px;
  }

  .bar-row {
    margin: 12px 0;
  }

  .clickable {
    cursor: pointer;
    border-radius: 6px;
  }

  .clickable:focus-visible {
    outline: 2px solid var(--est-accent);
    outline-offset: 2px;
  }

  .bar-label {
    display: flex;
    justify-content: space-between;
    font-size: 13px;
    margin-bottom: 4px;
    color: var(--est-text-primary);
  }

  .bar-label .frame {
    font-weight: 500;
  }

  .bar-label .value {
    color: var(--est-text-secondary);
  }

  .bar-track {
    position: relative;
    height: 10px;
    border-radius: 5px;
    background: var(--est-bar-bg);
    overflow: hidden;
  }

  /* Stacked track: segments laid side by side — one per state (+ other/no-data),
     for both all-states and specific mode, instead of one absolute fill. */
  .bar-track-stacked {
    display: flex;
  }

  .bar-seg {
    height: 100%;
  }

  /* Positioning context for the hover/tap tooltip (absolute within the card). */
  .card-body-wrap {
    position: relative;
  }

  /* Styled hover/tap tooltip for pie slices + bar segments — themed, instant,
     touch-friendly (matches the HA / apexcharts-card norm, unlike OS title). */
  .est-tooltip {
    position: absolute;
    z-index: 5;
    pointer-events: none;
    min-width: 96px;
    max-width: 220px;
    padding: 6px 9px;
    border-radius: 6px;
    background: var(--card-background-color, #fff);
    color: var(--primary-text-color);
    box-shadow: 0 2px 8px rgba(0, 0, 0, 0.28);
    border: 1px solid var(--divider-color, rgba(0, 0, 0, 0.12));
    font-size: 12px;
    line-height: 1.35;
  }

  .est-tooltip-head {
    display: flex;
    align-items: center;
    gap: 6px;
    font-weight: 600;
  }

  .est-tooltip-dot {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    flex: 0 0 auto;
  }

  .est-tooltip-label {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .est-tooltip-metric {
    margin-top: 2px;
  }

  .est-tooltip-sub {
    margin-top: 1px;
    color: var(--secondary-text-color);
    font-size: 11px;
  }

  /* Compliance status chip: met vs not-met symbol + score/target text, in place
     of the old second bar (a single pass/fail flag reads clearer than a bar). */
  .bar-compliance-status {
    display: flex;
    align-items: baseline;
    gap: 6px;
    font-size: 12px;
    margin-top: 4px;
  }

  .bar-compliance-status .mark {
    font-weight: 700;
    line-height: 1;
  }

  .bar-compliance-status.met .mark {
    color: var(--success-color, #4caf50);
  }

  .bar-compliance-status.unmet .mark {
    color: var(--error-color, #f44336);
  }

  .bar-compliance-status .text {
    color: var(--est-text-secondary);
  }

  .transitions {
    font-size: 12px;
    color: var(--est-text-secondary);
    margin-top: 3px;
  }

  .incomplete {
    background-image: repeating-linear-gradient(
      45deg,
      transparent,
      transparent 4px,
      rgba(255, 255, 255, 0.25) 4px,
      rgba(255, 255, 255, 0.25) 8px
    );
  }

  .since {
    font-size: 11px;
    font-style: italic;
    color: var(--est-text-secondary);
    margin-left: 6px;
  }

  /* Pie / donut */
  .pie-charts {
    display: flex;
    align-items: flex-start;
    justify-content: center;
    gap: 24px;
    flex-wrap: wrap;
    padding-top: 8px;
  }

  /* Multi-frame: frames stack vertically (one pie below the next). Each frame is
     a .pie-frame row holding its donut + optional gauge side by side. */
  .pie-charts:has(.pie-frame) {
    flex-direction: column;
    flex-wrap: nowrap;
    align-items: center;
  }
  .pie-frame {
    display: flex;
    align-items: flex-start;
    gap: 24px;
    flex-wrap: wrap;
  }
  .pie-frame + .pie-frame {
    border-top: 1px solid var(--divider-color, #e0e0e0);
    padding-top: 16px;
  }

  /* One chart column: caption, then the donut+legend group. flex:0 1 auto +
     max-width:100% so it never grows past the card (no white gap on a wide
     card — the old 0 0 auto intent) but DOES shrink to the card's inner width
     on a narrow 4-across card. Without the shrink + ceiling the column sized to
     its content (donut ~130px + legend up to 260px ≈ 390px) and overflowed the
     ha-card{overflow:hidden} box, clipping the pinned legend value ("· 100.0%").
     min-width:0 lets it shrink past its content min; the legend then shrinks in
     place beside the donut (see .pie-body.beside / .legend below). */
  .pie-chart {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 8px;
    flex: 0 1 auto;
    min-width: 0;
    max-width: 100%;
  }

  /* A solo (beside) chart left-aligns its column so the donut+legend row hugs
     the left edge instead of centering awkwardly. Stacked (two-chart) columns
     stay centered. */
  .pie-chart:has(.pie-body.beside) {
    align-items: flex-start;
  }

  /* Donut + legend. Default stacks (legend below); .beside is a solo chart
     with the legend to the right of the donut. */
  .pie-body {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 8px;
  }

  .pie-body.beside {
    flex-direction: row;
    align-items: center;
    gap: 16px;
    /* nowrap: the legend stays BESIDE the donut and SHRINKS in place (label
       ellipsizes, value stays) instead of wrapping under it on a narrow card.
       Pairs with .legend flex:1 1 0 below — the legend sizes from the row's
       leftover width after the fixed donut, not from its own content, so it
       fits beside at any card width. (Earlier flex-wrap:wrap moved the legend
       under the donut once .pie-chart became shrinkable — a behaviour change;
       keep it beside.) */
    flex-wrap: nowrap;
    justify-content: flex-start;
  }

  .pie-svg {
    flex-shrink: 0;
  }

  .legend {
    /* basis 0: take the row's leftover width (after the fixed donut) rather
       than sizing to content, so the legend shrinks to fit beside the donut and
       the label ellipsis engages instead of the value clipping or wrapping. */
    flex: 1 1 0;
    min-width: 0;
    max-width: 260px;
  }

  /* Each legend row: swatch in a left column, then the text stacked in two
     lines (name on top, value below). Stacking the value under the name means
     the two never compete for horizontal width, so a long name can never shove
     the value off the card — the clip class of bug is gone by construction, not
     by shrink/ellipsis tuning. */
  .legend-item {
    display: flex;
    align-items: flex-start;
    gap: 8px;
    font-size: 13px;
    margin: 6px 0;
    color: var(--est-text-primary);
    min-width: 0;
  }

  .legend-text {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }

  /* The state name on its own line; still ellipsizes if absurdly long so the
     row never forces the column wider than the card. */
  .legend-label {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .legend-swatch {
    width: 12px;
    height: 12px;
    border-radius: 3px;
    flex-shrink: 0;
  }

  /* In the stacked pie legend only, nudge the swatch down to sit centered on
     the first (name) text line. Scoped to .legend-item so the table/bars view
     that also uses .legend-swatch inline is unaffected. */
  .legend-item .legend-swatch {
    margin-top: 3px;
  }

  /* The duration·% on its own line under the name — always fully visible. */
  .legend-value {
    color: var(--est-text-secondary);
    white-space: nowrap;
  }

  .frame-picker {
    font-size: 12px;
    color: var(--est-text-secondary);
    padding-bottom: 4px;
  }

  /* Table */
  table {
    width: 100%;
    border-collapse: collapse;
    font-size: 13px;
  }

  th,
  td {
    text-align: right;
    padding: 7px 10px;
    /* tabular-nums keeps digits the same width so columns line up. */
    font-variant-numeric: tabular-nums;
  }

  th:first-child,
  td:first-child {
    text-align: left;
  }

  /* State column takes the slack; duration/% stay tight and right-aligned. */
  .state-col {
    width: 100%;
    text-align: left;
  }

  thead th {
    color: var(--est-text-primary);
    font-weight: 600;
    border-bottom: 2px solid var(--est-divider);
    white-space: nowrap;
  }

  tbody td {
    border-bottom: 1px solid var(--est-divider);
  }

  /* Zebra + hover so the rows stay scannable. */
  tbody tr:nth-child(even) {
    background: color-mix(in srgb, var(--est-text-primary) 4%, transparent);
  }

  tbody tr:hover {
    background: color-mix(in srgb, var(--est-accent) 10%, transparent);
  }

  /* Class was on the span, not the td — the old td.state-cell selector never
     matched. Now it styles the swatch+label group directly. */
  .state-cell {
    display: flex;
    align-items: center;
    gap: 8px;
    font-weight: 500;
  }

  /* Value cell: a per-cell mini-bar (state color, width = share of frame) sits
     behind the number as a low-alpha background, giving the grid a scan anchor
     without a separate column. Theme-safe via color-mix on the state color. */
  td.value-cell {
    background-image: var(--cell-bar, none);
    background-repeat: no-repeat;
    background-position: right center;
  }

  .cell-primary {
    color: var(--est-text-primary);
  }

  .cell-secondary {
    color: var(--est-text-secondary);
    font-size: 11px;
  }

  .compliance-mark {
    font-weight: 700;
    margin-right: 3px;
  }

  /* Frame rows carry the window totals; their state sub-rows sit beneath as a
     drill-down. Weight the frame label and indent + lighten the sub-rows so the
     nesting reads without a separate table. */
  .frame-row td {
    font-weight: 600;
  }

  .state-indent {
    padding-left: 18px;
    font-weight: 400;
  }
`;

class EntityStateTrackerCard extends LitElement {
  static get properties() {
    return {
      hass: { attribute: false },
      _config: { state: true },
      _tip: { state: true },
    };
  }

  static get styles() {
    return cardStyles;
  }

  static getConfigElement() {
    return document.createElement("entity-state-tracker-card-editor");
  }

  static getStubConfig(hass) {
    // Preview: offer the first discovered tracker (by its config-entry id).
    // Harmless literal fallback if none is present.
    const [first] = trackerOptions(hass);
    const tracker_id = first ? first.trackerId : "";
    // Fresh card opens with every real (enabled) frame checked. Empty stays "all"
    // at render, but pre-checking makes the default explicit and editable.
    const frames = allFramesFor(hass, tracker_id);
    return {
      tracker_id,
      chart: "bars",
      ...(frames.length ? { frames } : {}),
    };
  }

  // Slices visible in the legend / donut / bar / table: drop anything under a
  // second. That covers both DERIVED filler (other / No-data float residue) and
  // REAL tracked states that recorded no time in the window — both render as
  // "0 s · 0.0%" clutter with nothing to see. The slice builders emit the full
  // set (they don't dust-filter); every render path routes through here so the
  // threshold lives in one place. Exposed as a static so it is unit-testable
  // without a DOM (the render methods that call it are not).
  static _visibleSlices(slices) {
    return slices.filter((s) => s.secs >= 1);
  }

  constructor() {
    super();
    this._config = {};
    // Dismiss a pinned (tapped) tooltip when the user taps anywhere else,
    // inside the card or out. A tap on a segment never gets here: _tapTip
    // stops its propagation. Bound once so add/removeEventListener pair up.
    this._onDocPointer = () => {
      if (this._tip && this._tip.pinned) this._hideTip();
    };
  }

  connectedCallback() {
    super.connectedCallback();
    document.addEventListener("click", this._onDocPointer);
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    document.removeEventListener("click", this._onDocPointer);
  }

  setConfig(config) {
    if (!config || !config.tracker_id) {
      throw new Error(t(this.hass, "error_no_tracker_id"));
    }
    const chart = config.chart || "bars";
    if (!["bars", "pie", "table"].includes(chart)) {
      throw new Error(t(this.hass, "error_unknown_chart", { chart }));
    }
    this._config = { chart, ...config };
  }

  getCardSize() {
    return this._config.chart === "table" ? 4 : 3;
  }

  shouldUpdate(changedProps) {
    if (changedProps.has("_config") || changedProps.has("_tip")) return true;
    if (!this.hass) return false;
    const oldHass = changedProps.get("hass");
    if (!oldHass) return true;
    // A registry change (entity/device added, removed or renamed) can change
    // discovery and labels; HA only replaces these objects when they change.
    if (
      oldHass.entities !== this.hass.entities ||
      oldHass.devices !== this.hass.devices
    ) {
      return true;
    }
    for (const id of this._watchedIds()) {
      if (oldHass.states[id] !== this.hass.states[id]) return true;
    }
    return false;
  }

  // Every entity whose state can change what the card shows: ALL of the
  // tracker's device entities (not just the chartable frame sensors — an
  // unavailable sensor carries no `frame` attribute, so frame-based discovery
  // would miss the very change that should re-render), the tracked source
  // entity, its group members, and the zones when the source reports zone
  // names (person/device_tracker).
  _watchedIds() {
    const hass = this.hass;
    const ids = new Set();
    const devId = deviceIdForTracker(hass, this._config.tracker_id);
    if (!devId) return ids;
    let sourceId = null;
    for (const [id, entry] of Object.entries(hass.entities || {})) {
      if (entry?.device_id !== devId) continue;
      ids.add(id);
      sourceId ??= hass.states[id]?.attributes?.source_entity ?? null;
    }
    if (!sourceId) return ids;
    ids.add(sourceId);
    const members = hass.states[sourceId]?.attributes?.entity_id;
    if (Array.isArray(members)) members.forEach((m) => ids.add(m));
    const domain = sourceId.split(".", 1)[0];
    if (domain === "person" || domain === "device_tracker") {
      for (const id of Object.keys(hass.states)) {
        if (id.startsWith("zone.")) ids.add(id);
      }
    }
    return ids;
  }

  // The tracker's chartable frame sensors, discovered by device_id +
  // translation_key (never by parsing the entity_id — ids are user-renameable).
  // Reads each sensor's frame from its `frame` attribute. Returns the render
  // shape {entity_id, frame, state, attrs} in canonical frame order.
  _trackerSensors() {
    const found = trackerFrameSensors(this.hass, this._config.tracker_id);
    const out = found.map(({ entity_id, frame }) => {
      const st = this.hass.states[entity_id];
      return { entity_id, frame, state: st.state, attrs: st.attributes };
    });
    out.sort((a, b) => frameOrderIndex(a.frame) - frameOrderIndex(b.frame));
    return out;
  }

  // Frames the card is configured to show (see module-level selectedFrames).
  _selectedFrames() {
    return selectedFrames(this._config);
  }

  _framesToShow(sensors) {
    const filter = this._selectedFrames();
    if (filter.length === 0) return sensors;
    return sensors.filter((s) => filter.includes(s.frame));
  }

  render() {
    if (!this._config || !this.hass) {
      return html`<ha-card
        ><div class="error-message">${t(this.hass, "not_configured")}</div></ha-card
      >`;
    }
    const all = this._trackerSensors();
    if (all.length === 0) {
      // An unavailable sensor carries no `frame` attribute, so discovery finds
      // nothing — tell that apart from a tracker that truly has no sensors.
      const down = trackerUnavailable(this.hass, this._config.tracker_id);
      return html`<ha-card>
        <div class="error-message">
          ${t(this.hass, down ? "sensors_unavailable" : "no_sensors")}
        </div>
      </ha-card>`;
    }
    const sensors = this._framesToShow(all);
    if (sensors.length === 0) {
      return html`<ha-card>
        <div class="error-message">${t(this.hass, "no_frames_match")}</div>
      </ha-card>`;
    }

    const title = this._config.title ?? this._deriveTitle(sensors);
    let body;
    if (this._config.chart === "pie") body = this._renderPie(sensors);
    else if (this._config.chart === "table") body = this._renderTable(sensors);
    else body = this._renderBars(sensors);

    return html`<ha-card>
      <div class="card-header">
        <ha-icon class="header-icon" icon="mdi:chart-timeline-variant"></ha-icon>
        <div class="header-text">
          <div class="title" title="${title}">${title}</div>
          ${this._renderSourceContext(sensors)}
        </div>
      </div>
      <div class="card-body-wrap">
        <div class="body">${body}</div>
        ${this._renderGroupMembers(sensors)}
        ${this._renderTip()}
      </div>
    </ha-card>`;
  }

  // Live member states for a GROUP tracked entity (tier-1 group expand). When the
  // tracked source entity is a domain-group helper (it carries an `entity_id`
  // attribute listing its members) AND the card's `show_group_members` option is
  // on, render a flat list of each member with its CURRENT state. This is a
  // chart-agnostic sibling of `.body` (renders identically under bars/pie/table),
  // mirroring `_renderTip`.
  //
  // IMPORTANT: re-validates group-ness here independent of the config flag — a
  // stale `show_group_members: true` can persist in a saved config after the
  // tracked entity stopped being a group (same stale-key class as the gauge
  // option), so the flag means "user asked", not "safe to render". Degrades to
  // `nothing` (like `_renderSourceContext`) when the option is off, the source
  // isn't a group, or it's unavailable — never a crash or an empty box.
  _renderGroupMembers(sensors) {
    if (!this._config.show_group_members) return nothing;
    const sourceId = (sensors[0]?.attrs || {}).source_entity;
    if (!sourceId) return nothing;
    const src = this.hass.states[sourceId];
    const members = src?.attributes?.entity_id;
    // Re-validate: a real domain group exposes entity_id as a non-empty array.
    if (!Array.isArray(members) || members.length === 0) return nothing;

    const rows = members.map((mid) => {
      const st = this.hass.states[mid];
      const friendly =
        (st && st.attributes && st.attributes.friendly_name) || mid;
      // Show the member's state the SAME way HA does (device-class label +
      // locale) with the raw state in parens — e.g. "Clear (off)" — via the
      // shared Entity-Guard-style formatter, consistent with the top row and the
      // breakdown rows. "unavailable" when the member isn't in hass.
      const state = st
        ? this._formatStateDisplay(st, st.state)
        : t(this.hass, "entity_unavailable");
      return html`<li class="gm-row">
        <span class="gm-bullet">•</span>
        <span
          class="gm-name"
          role="button"
          tabindex="0"
          @click=${(e) => this._handleEntityClick(e, mid)}
          @keydown=${(e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              this._handleEntityClick(e, mid);
            }
          }}
          >${friendly}</span
        >
        <span
          class="gm-state"
          role="button"
          tabindex="0"
          @click=${(e) => this._handleEntityClick(e, mid)}
          @keydown=${(e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              this._handleEntityClick(e, mid);
            }
          }}
          >${state}</span
        >
      </li>`;
    });

    return html`<div class="group-members">
      <div class="gm-head">${t(this.hass, "members_heading")}</div>
      <ul class="gm-list">
        ${rows}
      </ul>
    </div>`;
  }

  // Per-card context for the tracked SOURCE entity (all frames share one
  // source). Reads the `source_entity` attribute the backend exposes on every
  // frame sensor; resolves its friendly name + live state + last_changed from
  // hass.states. Degrades to nothing when the attribute is absent (older
  // sensor) or the source entity isn't in hass (unloaded/unknown).
  _renderSourceContext(sensors) {
    const sourceId = (sensors[0]?.attrs || {}).source_entity;
    if (!sourceId) return nothing;
    const st = this.hass.states[sourceId];
    const friendly = (st && st.attributes && st.attributes.friendly_name) || sourceId;
    // The source name opens the tracked entity's more-info dialog (EA parity).
    // role/tabindex + Enter/Space keep it keyboard-accessible; the click fires
    // hass-more-info for the SOURCE entity (not the tracker sensor).
    const name = html`<span
      class="source-link"
      role="button"
      tabindex="0"
      @click=${(e) => this._handleEntityClick(e, sourceId)}
      @keydown=${(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          this._handleEntityClick(e, sourceId);
        }
      }}
      >${friendly}</span
    >`;
    if (!st) {
      return html`<div
        class="source-context"
        title="${t(this.hass, "tracking_unavailable", { name: friendly })}"
      >
        ${t(this.hass, "tracking_unavailable", { name })}
      </div>`;
    }
    const changed = fmtLastChanged(st.last_changed, this.hass);
    // "Clear (off)" style via the shared formatter — consistent with the member
    // list and the breakdown rows.
    const stateLabel = this._formatStateDisplay(st, st.state);
    // The context line is one nowrap line that ellipsizes when long — the
    // "since …" tail is the first thing clipped on a narrow card. A native
    // title gives the full text on hover/long-press without a custom tooltip.
    const fullContext =
      t(this.hass, "tracking_now", { name: friendly, state: stateLabel }) +
      (changed ? ` · ${changed}` : "");
    const stateLink = html`<span
        class="current source-link"
        role="button"
        tabindex="0"
        @click=${(e) => this._handleEntityClick(e, sourceId)}
        @keydown=${(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            this._handleEntityClick(e, sourceId);
          }
        }}
        >${stateLabel}</span
      >`;
    return html`<div class="source-context" title="${fullContext}">
      ${t(this.hass, "tracking_now", { name, state: stateLink })}${changed
        ? html` · ${changed}`
        : nothing}
    </div>`;
  }

  // Open the more-info dialog for an entity (EA parity). Stops propagation so a
  // click on the source name doesn't also trigger any card-level handler; fires
  // the standard `hass-more-info` event HA's dialog manager listens for. Guards
  // a missing/non-string id (never dispatches an empty more-info).
  _handleEntityClick(e, entityId) {
    e.stopPropagation();
    if (typeof entityId !== "string" || !entityId) return;
    this.dispatchEvent(
      new CustomEvent("hass-more-info", {
        detail: { entityId },
        bubbles: true,
        composed: true,
      })
    );
  }

  // --- State display formatting (ported from the Entity Guard card, which
  // handles the cases: numeric passthrough, device-class translation, and the
  // "label == raw" dedup so we don't print redundant "Off (off)"). Produces
  // "Clear (off)" — the device-class/localized label plus the raw state EST
  // actually tracks — used uniformly in the top row, the member list, AND the
  // breakdown/table rows so the whole card speaks one language. ---
  _applyStateFormat(stateObj, rawValue) {
    // A numeric state (a value sensor) has no device-class label — show as-is.
    if (!isNaN(parseFloat(rawValue))) return rawValue;
    let label = rawValue;
    if (this.hass.formatEntityState) {
      try {
        label = this.hass.formatEntityState(stateObj) ?? rawValue;
      } catch (e) {}
    }
    // No translation happened (label is just the raw state) → don't duplicate.
    if (label.toLowerCase() === rawValue.toLowerCase()) return label;
    return `${label} (${rawValue})`;
  }

  // Display string for a LIVE entity state (top row, group members).
  _formatStateDisplay(stateObj, rawValue) {
    if (!stateObj || rawValue == null)
      return rawValue ?? t(this.hass, "state_unknown");
    return this._applyStateFormat(stateObj, rawValue);
  }

  // Display string for a RAW state VALUE that has no live state object of its
  // own — the breakdown/table rows, keyed by raw tracked states like "off".
  // Fabricate a stateObj from the source entity's attributes so
  // formatEntityState can resolve its device_class (mirrors Entity Guard's
  // _formatHypotheticalState). Falls back to toLabel() (title-cased raw) when
  // there's no live source or formatter — preserving the pre-existing label
  // style for plain states that have no device-class translation.
  _formatTrackedState(sourceId, rawValue) {
    if (rawValue == null) return t(this.hass, "state_unknown");
    // Ground truth for a zone state: the zone's LIVE friendly name in hass,
    // not the lowercased key re-cased by toLabel (which mangles "(Suffix)").
    // ONLY for person/device_tracker — the domains whose state IS a zone name;
    // any other domain's state that collides with a zone name is NOT a zone.
    const domain = typeof sourceId === "string" ? sourceId.split(".", 1)[0] : "";
    if (domain === "person" || domain === "device_tracker") {
      const zone = zoneFriendlyName(this.hass, rawValue);
      if (zone) return zone;
    }
    const existing = sourceId ? this.hass.states[sourceId] : null;
    if (!existing || !this.hass.formatEntityState) return toLabel(rawValue);
    const fakeState = {
      ...existing,
      state: rawValue,
      attributes: { ...existing.attributes },
    };
    const out = this._applyStateFormat(fakeState, rawValue);
    // _applyStateFormat returns the raw value unchanged when no device-class
    // translation applies; title-case it (toLabel) for display consistency.
    return out === rawValue ? toLabel(rawValue) : out;
  }

  // ---------------------------------------------------------------------------
  // Shared hover/tap tooltip for pie slices + bar segments (matches the HA /
  // apexcharts-card norm — a styled, instant, themed tooltip, not the OS `title`
  // box which never appears on touch). One reactive `_tip` slot; the tooltip div
  // is rendered once at the card root and positioned to the pointer.
  //
  // Mobile: pointer events fire for mouse AND pen; touch has no hover, so a
  // segment TAP pins the tooltip and stops the row's more-info click from also
  // firing. Any other click or tap, inside the card or out, dismisses it.
  // Desktop hover just tracks the pointer and clears on leave.
  // ---------------------------------------------------------------------------
  _showTip(e, info) {
    // Position relative to the card so the tooltip stays put on scroll and is
    // clamped inside the card box (no viewport spill on a narrow phone).
    const card = this.renderRoot?.querySelector(".card-body-wrap");
    const rect = card
      ? card.getBoundingClientRect()
      : { left: 0, top: 0, width: 9999, height: 9999 };
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;
    // Same segment already shown (a pointermove): move the rendered tooltip in
    // place. Mutating _tip without reassigning it skips Lit's re-render, so
    // hovering costs one style write per move instead of a full card render.
    const el = this.renderRoot?.querySelector(".est-tooltip");
    const t = this._tip;
    if (el && t && !t.pinned && tipKey(t) === tipKey(info)) {
      Object.assign(t, { x, y, w: rect.width, h: rect.height });
      el.setAttribute("style", tipStyle(t));
      return;
    }
    this._tip = { ...info, x, y, w: rect.width, h: rect.height };
  }

  _hideTip() {
    if (this._tip) this._tip = null;
  }

  // Hover handlers. Touch has no hover: a tap fires pointerenter → pointerleave
  // → click, and letting enter/leave touch the tip would reset the pin before
  // the click could toggle it. So touch is handled by _tapTip alone, and a
  // pinned tip ignores hover until it is dismissed.
  _hoverTip(e, info) {
    if (e.pointerType === "touch" || this._tip?.pinned) return;
    this._showTip(e, info);
  }

  _leaveTip(e) {
    if (e.pointerType === "touch" || this._tip?.pinned) return;
    this._hideTip();
  }

  // Tap/click pins: show + swallow the click so the row more-info doesn't also
  // open. A second tap on the SAME segment toggles it off. Segments are told
  // apart by tipKey, since one state appears in every frame row.
  _tapTip(e, info) {
    e.stopPropagation();
    if (this._tip?.pinned && tipKey(this._tip) === tipKey(info)) {
      this._hideTip();
      return;
    }
    this._showTip(e, info);
    this._tip = { ...this._tip, pinned: true };
  }

  _renderTip() {
    const tip = this._tip;
    if (!tip) return nothing;
    const hass = this.hass;
    return html`<div
      class="est-tooltip"
      style="${tipStyle(tip)}"
      role="tooltip"
    >
      <div class="est-tooltip-head">
        <span class="est-tooltip-dot" style="background:${tip.color}"></span>
        <span class="est-tooltip-label">${tip.label}</span>
      </div>
      <div class="est-tooltip-metric">
        ${fmtDuration(tip.secs, hass)} · ${fmtPct(tip.pct)}
      </div>
      ${tip.count != null
        ? html`<div class="est-tooltip-sub">
            ${visitsText(hass, tip.count)}${tip.avg != null
              ? html` · ${t(hass, "tooltip_avg", {
                  duration: fmtDuration(tip.avg, hass),
                })}`
              : nothing}
          </div>`
        : nothing}
    </div>`;
  }
  // "compliant", matching frame), or null. Keyed off the bar sensor's OWN
  // device_id so it works no matter how the tracker was configured, and never
  // parses an entity_id string (rename-safe).
  _frameCompliantId(s) {
    const devId = this.hass?.entities?.[s.entity_id]?.device_id;
    if (!devId) return null;
    const entities = this.hass.entities || {};
    // ponytail: O(rows×entities) scan per render. A render runs when one of the
    // card's watched entities changes (shouldUpdate) or a tooltip opens, moves
    // to another segment or closes; pointermove over one segment does not
    // render. Index entities by device_id if this shows up on huge installs.
    for (const id of Object.keys(entities)) {
      if (!id.startsWith("binary_sensor.")) continue;
      if (entities[id].device_id !== devId) continue;
      if (translationKeyOf(this.hass, id) !== TK_COMPLIANT) continue;
      if (frameOf(this.hass, id) === s.frame) return id;
    }
    return null;
  }

  _deriveTitle(sensors) {
    // The device carries the human name the user configured ("Entity State
    // Tracker — Global, Any Light"); read it from the registry by tracker_id.
    // Fall back to the source entity's friendly name only when the device
    // registry isn't reachable (e.g. card preview without a full hass).
    return (
      deviceNameOf(this.hass, this._config.tracker_id) ||
      (sensors[0]?.attrs || {}).source_entity ||
      "Entity State Tracker"
    );
  }

  // A sensor is a breakdown (all-states) sensor when it has NO tracked_states
  // set. Specific-mode duration sensors ALWAYS carry tracked_states (and now a
  // tracked-only breakdown_seconds too), so we cannot key off breakdown_seconds
  // presence — that would misroute specific sensors into the all-states branch.
  _isBreakdown(s) {
    return s.attrs && s.attrs.tracked_states == null;
  }

  // "since <date>" tag on a frame whose recorded data starts inside the window.
  _dataSince(a) {
    const date = fmtDate(a.data_start, displayTimeZone(this.hass));
    return html`<span class="since">${t(this.hass, "data_since", { date })}</span>`;
  }

  _incomplete(attrs) {
    return (attrs.window_coverage != null && attrs.window_coverage < 1) ||
      attrs.has_gap === true;
  }

  // ---------------------------------------------------------------------------
  // Bars: one row per frame. % fill + "6.2 h · 26%"; compliance pass/fail chip
  // (✓/✗ + score) when a target is set; transition line from counts/avg_duration_seconds.
  // ---------------------------------------------------------------------------
  _renderBars(sensors) {
    // Header rows above the bars: the tracked state(s) and the compliance target
    // (stated once, instead of repeating "(target ≥ N%)" on every row's chip).
    const header = this._metaHeader(sensors[0]?.attrs || {});
    const rows = sensors.map((s) => {
      const a = s.attrs || {};
      let pct;
      let durSecs;
      if (this._isBreakdown(s)) {
        // Dominant state's slice for the bar; state name is s.state.
        durSecs = (a.breakdown_seconds || {})[s.state];
        pct = (a.breakdown_pct || {})[s.state];
      } else {
        // Prefer the raw seconds attr (HA serves s.state already unit-converted
        // to hours, so Number(s.state) here is unit-ambiguous). Fall back only
        // for older backends without duration_seconds.
        durSecs =
          a.duration_seconds != null ? Number(a.duration_seconds) : Number(s.state);
        pct = a.percent;
      }
      const incomplete = this._incomplete(a);
      const label = this._isBreakdown(s)
        ? this._formatTrackedState(a.source_entity, s.state)
        : "";
      const compliantId = this._frameCompliantId(s);
      // Row opens its own duration/breakdown sensor; the compliance chip opens
      // that frame's Compliant binary sensor instead (its click stops bubbling).
      return html`<div
        class="bar-row clickable"
        role="button"
        tabindex="0"
        @click=${(e) => this._handleEntityClick(e, s.entity_id)}
        @keydown=${(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            this._handleEntityClick(e, s.entity_id);
          }
        }}
      >
        <div class="bar-label">
          <span class="frame"
            >${frameLabelOf(s.frame, s.attrs)}${label
              ? html` <span class="cell-secondary">· ${label}</span>`
              : nothing}</span
          >
          <span class="value"
            >${fmtDuration(durSecs, this.hass)} · ${fmtPct(pct)}${incomplete &&
            a.data_start
              ? this._dataSince(a)
              : nothing}</span
          >
        </div>
        <div class="bar-track bar-track-stacked">
          ${EntityStateTrackerCard._visibleSlices(
              this._isBreakdown(s) ? this._breakdownSlices(a) : this._specificSlices(a, s)
            )
            .map((seg) => {
              // Stacked segment per state (+ other / no-data), width = its share
              // of the window, same colors as pie/table. Real states carry
              // count/avg; derived fillers don't.
              const w =
                seg.pct == null ? 0 : Math.max(0, Math.min(100, Number(seg.pct)));
              const info = {
                label: seg.derived
                  ? seg.state
                  : this._formatTrackedState(a.source_entity, seg.state),
                secs: seg.secs,
                pct: seg.pct,
                color: seg.color,
                count: seg.count != null ? seg.count : null,
                avg: seg.avg != null ? seg.avg : null,
              };
              return html`<div
                class="bar-seg ${incomplete && !seg.derived ? "incomplete" : ""}"
                style="width:${w}%;background:${seg.color};"
                @pointerenter=${(e) => this._hoverTip(e, info)}
                @pointermove=${(e) => this._hoverTip(e, info)}
                @pointerleave=${(e) => this._leaveTip(e)}
                @click=${(e) => this._tapTip(e, info)}
              ></div>`;
            })}
        </div>
        ${a.compliance_percent != null
          ? this._complianceStatus(a, compliantId)
          : nothing}
        ${this._transitionLine(a, this._isBreakdown(s) ? s.state : null)}
      </div>`;
    });
    return html`${header}${rows}`;
  }

  // Compliance status chip: pass/fail mark + score, replacing the old second
  // bar. Met = score ≥ threshold (or no threshold → always met, just informational).
  // ✓ green when met, ✗ red when a threshold exists and is missed. Plain unicode
  // marks (no icon dep). The target itself is stated once in the bars header, not
  // repeated per row. Caller gated on compliance_percent. When compliantId is set
  // the chip opens that frame's Compliant binary sensor (click stops bubbling so
  // it doesn't also trigger the row's duration more-info).
  _complianceStatus(a, compliantId) {
    const pct = Number(a.compliance_percent);
    const hasTarget = a.target_threshold != null;
    const met = !hasTarget || pct >= Number(a.target_threshold);
    const text = t(
      this.hass,
      hasTarget ? (met ? "compliance_met" : "compliance_unmet") : "compliance_score",
      { pct: fmtPct(a.compliance_percent) }
    );
    const clickable = compliantId
      ? {
          class: `bar-compliance-status clickable ${met ? "met" : "unmet"}`,
          role: "button",
          tabindex: "0",
          click: (e) => this._handleEntityClick(e, compliantId),
          keydown: (e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              this._handleEntityClick(e, compliantId);
            }
          },
        }
      : null;
    if (!clickable) {
      return html`<div class="bar-compliance-status ${met ? "met" : "unmet"}">
        <span class="mark">${met ? "✓" : "✗"}</span>
        <span class="text">${text}</span>
      </div>`;
    }
    return html`<div
      class=${clickable.class}
      role="button"
      tabindex="0"
      @click=${clickable.click}
      @keydown=${clickable.keydown}
    >
      <span class="mark">${met ? "✓" : "✗"}</span>
      <span class="text">${text}</span>
    </div>`;
  }

  // Self-explanatory per-state transition line, state name ADJACENT to the
  // count so it reads unambiguously as "this state, entered N times, avg M per
  // visit". Breakdown: stateKey = the row's state. Specific: label from
  // tracked_states (1 → its name; several → "tracked states"). Renders
  // "on — 2 visits · avg 5 min"; drops the "— …" tail when the state is unknown
  // (specific mode with no tracked_states) so it never dangles a bare count.
  _transitionLine(attrs, stateKey) {
    const counts = attrs.counts || {};
    const avg = attrs.avg_duration_seconds || {};
    const sourceId = attrs.source_entity;
    let count;
    let avgSecs;
    let label;
    if (stateKey != null) {
      count = counts[stateKey];
      avgSecs = avg[stateKey];
      label = this._formatTrackedState(sourceId, stateKey);
    } else {
      const keys = Object.keys(counts);
      count = keys.reduce((n, k) => n + (counts[k] || 0), 0);
      // Visit-weighted avg across ALL counted states = Σ(avg·count) / Σcount
      // (total time in the set / total visits), not an arbitrary single state's
      // avg. null only when there are no visits at all (count 0) — a genuine 0.0
      // avg (sub-second flaps rounding to 0) is reported as 0, not hidden.
      const totSecs = keys.reduce(
        (n, k) => n + (avg[k] != null ? avg[k] * (counts[k] || 0) : 0),
        0
      );
      avgSecs = count > 0 ? totSecs / count : null;
      const tracked = Array.isArray(attrs.tracked_states)
        ? attrs.tracked_states
        : null;
      if (tracked && tracked.length === 1)
        label = this._formatTrackedState(sourceId, tracked[0]);
      else if (tracked && tracked.length > 1)
        label = t(this.hass, "tracked_states_group");
      else label = null;
    }
    if (count == null || count === 0) return nothing;
    const visits = visitsText(this.hass, count);
    const avgTxt =
      avgSecs != null
        ? ` · ${t(this.hass, "avg_per_visit", {
            duration: fmtDuration(avgSecs, this.hass),
          })}`
        : "";
    // State name adjacent to the count. No label (specific mode, no tracked
    // states) → plain "N visits", never a dangling bare count.
    return html`<div class="transitions">
      ${label != null
        ? t(this.hass, "transition_state", { state: label, visits })
        : visits}${avgTxt}
    </div>`;
  }

  // ---------------------------------------------------------------------------
  // Shared header: tracked state(s) + compliance target, stated once. Used by
  // the bars and pie views so both carry the same context line(s).
  // ---------------------------------------------------------------------------
  _metaHeader(a) {
    const tracked = a.tracked_states;
    const threshold = a.target_threshold;
    const trackedLine =
      Array.isArray(tracked) && tracked.length
        ? html`<div class="bars-note">
            ${t(
              this.hass,
              tracked.length > 1 ? "tracked_states_line" : "tracked_state_line",
              {
                states: sortStates(tracked)
                  .map((st) => this._formatTrackedState(a.source_entity, st))
                  .join(", "),
              }
            )}
          </div>`
        : nothing;
    return html`${trackedLine}${threshold != null
      ? html`<div class="bars-note">
          ${t(this.hass, "compliance_target", { threshold })}
        </div>`
      : nothing}`;
  }

  // One donut column: caption on top, then the donut+legend group. With
  // beside=true (solo chart) the legend sits to the RIGHT of the donut; else
  // (two charts side-by-side) it stacks BELOW. legendItems: [{color,label,value}].
  _pieColumn(caption, paths, legendItems, beside = false) {
    return html`
      <div class="pie-chart">
        ${caption}
        <div class="pie-body${beside ? " beside" : ""}">
          ${this._pieSvg(paths)}
          <div class="legend">
            ${legendItems.map(
              (i) => html`<div class="legend-item">
                <span class="legend-swatch" style="background:${i.color}"></span>
                <div class="legend-text">
                  <span class="legend-label" title="${i.label}">${i.label}</span>
                  ${i.value != null
                    ? html`<span class="legend-value">${i.value}</span>`
                    : nothing}
                </div>
              </div>`
            )}
          </div>
        </div>
      </div>
    `;
  }

  // ---------------------------------------------------------------------------
  // Compliance gauge: a single-value donut reading the aggregate
  // compliance_percent against the target threshold. Arc length = the score;
  // arc color = green when met, red when under. The REMAINDER is the same hue
  // faded (~0.18 opacity), NOT grey — grey would collide with the state pie's
  // no-data grey, and the remainder is "not-yet-target time", not an alarm.
  // Center prints the % (arc-colored) + a pass/fail glyph; no legend (the
  // number is the legend). Opt-in (config.compliance_pie); shown only with a
  // numeric threshold (met/unmet is undefined without one). Never blank:
  // full solid ring at 100%, full faint ring at 0%.
  // ---------------------------------------------------------------------------
  _renderComplianceGauge(a) {
    const pct = a.compliance_percent;
    const threshold = a.target_threshold;
    // No score, or no threshold to score against → nothing meaningful to gauge.
    // (target_states can be set without a threshold; met/unmet needs the number.)
    if (pct == null || threshold == null) return nothing;
    const met = Number(pct) >= Number(threshold);
    const p = Math.max(0, Math.min(100, Number(pct)));
    const compColor = met
      ? "var(--success-color, #4caf50)"
      : "var(--error-color, #f44336)";
    // Remainder = same hue, faded. color-mix keeps it theme-safe and always the
    // arc's own hue, so a passing gauge never shows a second alarm color.
    const faint = `color-mix(in srgb, ${compColor} 18%, transparent)`;
    const cx = 50, cy = 50, r = 40, inner = 24;
    // A ~0-area slice can't paint an arc, so at the extremes draw ONE full ring:
    // solid arc-color at 100%, faint at 0%. Mid-range draws the two arcs.
    let paths;
    if (p >= 99.95) {
      paths = [{ d: this._ring(cx, cy, r, inner), color: compColor, evenodd: true }];
    } else if (p <= 0.05) {
      paths = [{ d: this._ring(cx, cy, r, inner), color: faint, evenodd: true }];
    } else {
      const a0 = -Math.PI / 2;
      const a1 = a0 + (p / 100) * 2 * Math.PI;
      paths = [
        { d: this._arc(cx, cy, r, inner, a0, a1), color: compColor, evenodd: false },
        { d: this._arc(cx, cy, r, inner, a1, a0 + 2 * Math.PI), color: faint, evenodd: false },
      ];
    }
    // No legend, no target line here — _metaHeader already states the target
    // once for the whole card, and the center number + glyph carry meaning.
    return html`
      <div class="pie-chart">
        <div class="frame-picker">${t(this.hass, "compliance")}</div>
        <div class="pie-body">
          ${this._pieSvg(paths, {
            value: `${Math.round(p)}%`,
            glyph: met ? "✓" : "✗",
            color: compColor,
          })}
        </div>
      </div>
    `;
  }

  // Specific mode: one slice per TRACKED STATE from the sensor's tracked-only
  // breakdown_seconds (each its own deterministic color, same as all-states),
  // plus derived filler slices so the set sums to 100:
  //   other   = window_seconds - in-state total - no-data
  //   no-data = unaccounted_seconds  ("No data" past window / "In progress")
  // Never blank at 0% in-state, never mislabels absence of data as a non-tracked
  // state. Falls back to a single summed "in-state" slice when breakdown_seconds
  // is absent (older backend / staged deploy). Shared by the pie and the stacked
  // bar. Returns [{state, secs, pct, color, derived?}]; NOT dust-filtered (each
  // caller filters as it needs).
  // All-states stacked-bar slices: one segment per observed state (each enriched
  // with visit count + avg-duration), plus a derived "No data"/"In progress" tail
  // for uncomputed time. On long frames (last_7_days, last_30_days) that tail is
  // the window portion predating our recorded history ("No data"); on the current
  // frame it's a transient open-state lag ("In progress"). Every state is tracked
  // here, so there is no non-tracked "other" — only states + the gap. Percentages
  // are of window_seconds so the bar sums to 100. Returns [{state, secs, pct,
  // color, count?, avg?, derived?}]; NOT dust-filtered (caller filters).
  _breakdownSlices(a) {
    const bs = a.breakdown_seconds || {};
    const bp = a.breakdown_pct || {};
    const counts = a.counts || {};
    const avgs = a.avg_duration_seconds || {};
    const ws = Number(a.window_seconds) || 0;
    const gap = Math.max(0, Number(a.unaccounted_seconds) || 0);
    const inSecs = Object.values(bs).reduce((n, v) => n + (Number(v) || 0), 0);
    const denom = ws > 0 ? ws : inSecs + gap;
    const pctOf = (secs) => (denom > 0 ? (secs / denom) * 100 : null);
    const slices = Object.keys(bs)
      .map((state) => ({
        state,
        secs: Number(bs[state]) || 0,
        pct: bp[state] != null ? bp[state] : pctOf(Number(bs[state]) || 0),
        color: stateColor(state),
        count: counts[state] != null ? counts[state] : null,
        avg: avgs[state] != null ? avgs[state] : null,
      }))
      // Biggest first, so the table/pie/bars lead with the dominant state and
      // the top-5 cap keeps the states that actually matter.
      .sort((x, y) => y.secs - x.secs);
    if (gap > 10) {
      slices.push({
        state: t(this.hass, "slice_no_data"),
        secs: gap,
        pct: pctOf(gap),
        color: "var(--est-bar-bg)",
        derived: true,
      });
    }
    return slices;
  }

  _specificSlices(a, pick) {
    const ws = Number(a.window_seconds) || 0;
    const gap = Math.max(0, Number(a.unaccounted_seconds) || 0);
    const bs = a.breakdown_seconds;
    const tracked = a.tracked_states || [];
    let inSlices;
    let inSecs;
    if (bs != null) {
      inSlices = tracked
        .map((state) => ({
          state,
          secs: Number(bs[state]) || 0,
          color: stateColor(state),
        }))
        // Biggest first (see _breakdownSlices) — % descending in the table.
        .sort((x, y) => y.secs - x.secs);
      inSecs = inSlices.reduce((n, s) => n + s.secs, 0);
    } else {
      // pick.state is unit-converted to hours by HA (unit-ambiguous); prefer the
      // raw seconds attr.
      inSecs =
        (a.duration_seconds != null ? Number(a.duration_seconds) : Number(pick.state)) || 0;
      // SYNTHETIC slice label — a joined list of the tracked states ("on, off")
      // or "tracked", NOT a real entity state. It is deliberately NOT marked
      // `derived`, so downstream label formatting runs _formatTrackedState on it;
      // formatEntityState can't resolve the joined string, so it falls through to
      // toLabel ("On, Off"), which is the intended display. Don't "fix" this into
      // a single real state — it represents the combined tracked set.
      const label = tracked.join(", ") || t(this.hass, "tracked_slice");
      inSlices = [{ state: label, secs: inSecs, color: stateColor(label) }];
    }
    const other = ws > 0 ? Math.max(0, ws - inSecs - gap) : 0;
    const denom = ws > 0 ? ws : inSecs + other + gap;
    const pctOf = (secs) => (denom > 0 ? (secs / denom) * 100 : null);
    const slices = inSlices.map((s) => ({ ...s, pct: pctOf(s.secs) }));
    slices.push({
      state: t(this.hass, "slice_untracked"),
      secs: other,
      pct: pctOf(other),
      color: "var(--est-bar-bg-alt)",
      derived: true,
    });
    if (gap > 10) {
      slices.push({
        state: t(this.hass, "slice_no_data"),
        secs: gap,
        pct: pctOf(gap),
        color: "var(--est-bar-bg)",
        derived: true, // computed filler, not real occupancy → dust-filterable
      });
    }
    return slices;
  }

  // ---------------------------------------------------------------------------
  // Pie/donut: one donut per selected frame. all-states → every state; specific
  // → in-state vs rest. Deterministic per-state color.
  // ---------------------------------------------------------------------------
  _renderPie(sensors) {
    // One donut per frame. Solo → single donut (legacy legend-beside look);
    // multi → frames stack vertically (one pie below the next), each frame's
    // donut + optional gauge side by side in a .pie-frame row.
    // solo is on the POST-filter count: one frame checked out of many → solo
    // (legend beside, flat), same as a tracker that only has one frame enabled.
    const solo = sensors.length === 1;
    return html`
      ${this._metaHeader(sensors[0]?.attrs || {})}
      <div class="pie-charts">
        ${sensors.map((s) => this._pieColumnFor(s, solo))}
      </div>
    `;
  }

  // Build one frame's donut column + optional compliance gauge. `solo` (single
  // frame) returns a flat column; multi-frame wraps in a .pie-frame row so frames
  // stack vertically. Legend placement is independent of solo (see below).
  _pieColumnFor(pick, solo) {
    const a = pick.attrs || {};
    // all-states reuses _breakdownSlices (sorted, gap-tailed); specific its own.
    let slices = this._isBreakdown(pick)
      ? this._breakdownSlices(a)
      : this._specificSlices(a, pick);
    // Drop sub-second slices (derived filler + real 0-time states) — see
    // EntityStateTrackerCard._visibleSlices.
    slices = EntityStateTrackerCard._visibleSlices(slices);
    const total = slices.reduce((n, s) => n + s.secs, 0) || 1;

    // Build a donut with stacked conic-gradient-free SVG arcs.
    const cx = 50;
    const cy = 50;
    const r = 40;
    const inner = 24;
    let angle = -Math.PI / 2;
    const single = slices.length === 1;
    // Compute each slice as a plain {d, color, evenodd} descriptor, then build
    // the whole <svg> IMPERATIVELY with document.createElementNS below. HA's
    // LitElement prototype exposes no `svg` template tag, and a <path>
    // interpolated into an `html` <svg> is parsed standalone in the HTML
    // namespace → an unknown element that never paints (the "legend shows,
    // arcs don't" bug). createElementNS guarantees the SVG namespace, so the
    // geometry renders; Lit renders a returned Node value in place as-is.
    const paths = slices.map((s) => {
      const frac = s.secs / total;
      // Per-slice tooltip meta (real states enriched with count/avg; derived
      // other/no-data slices carry only duration/pct).
      const count = s.derived ? null : (a.counts || {})[s.state];
      const avg = s.derived ? null : (a.avg_duration_seconds || {})[s.state];
      const tip = {
        label: s.derived
          ? s.state
          : this._formatTrackedState(a.source_entity, s.state),
        secs: s.secs,
        pct: s.pct,
        color: s.color,
        count: count != null ? count : null,
        avg: avg != null ? avg : null,
      };
      // A full-circle slice (only slice, or frac≈1) has coincident arc
      // endpoints → a zero-length, INVISIBLE path. Draw a donut RING (outer
      // circle + inner hole punched via even-odd fill) instead.
      if (single || frac >= 0.9999) {
        return { d: this._ring(cx, cy, r, inner), color: s.color, evenodd: true, tip };
      }
      const a0 = angle;
      const a1 = angle + frac * 2 * Math.PI;
      angle = a1;
      return {
        d: this._arc(cx, cy, r, inner, a0, a1),
        color: s.color,
        evenodd: false,
        tip,
      };
    });

    const incomplete = this._incomplete(a);
    // Opt-in compliance gauge beside the state donut — only when the card asks
    // for it AND the frame has a compliance figure to show.
    const gauge =
      this._config.compliance_pie && a.compliance_percent != null
        ? this._renderComplianceGauge(a)
        : nothing;
    const stateCaption = html`<div class="frame-picker">
      ${frameLabelOf(pick.frame, a)}${incomplete && a.data_start
        ? this._dataSince(a)
        : nothing}
    </div>`;
    // Legend beside the donut whenever the beside slot is free. Frames stack
    // vertically (one .pie-frame row each), so each donut has room beside it
    // regardless of frame count; only a compliance gauge takes that slot.
    const column = html`
      ${this._pieColumn(
        stateCaption,
        paths,
        slices.map((s) => ({
          color: s.color,
          label: s.derived
            ? s.state
            : this._formatTrackedState(a.source_entity, s.state),
          value: html`${fmtDuration(s.secs, this.hass)} · ${fmtPct(s.pct)}`,
        })),
        gauge === nothing
      )}
      ${gauge}
    `;
    // Multi-frame: wrap each frame's donut+gauge in a row so the frames stack
    // vertically (one pie below the next) while a frame's own gauge stays beside
    // its donut. Solo keeps the flat .pie-charts row (unchanged look).
    return solo ? column : html`<div class="pie-frame">${column}</div>`;
  }

  // Build the donut <svg> as a real SVG-namespaced DOM node. Every element is
  // created with createElementNS(NS, …) so <path> lands in
  // http://www.w3.org/2000/svg and the browser renders it as geometry. Lit
  // renders a Node child value directly (no re-parsing, no namespace loss),
  // which sidesteps the missing `svg` template tag entirely. Rebuilt each
  // render — cheap (a handful of nodes) and always fresh.
  _pieSvg(paths, center = null) {
    const NS = "http://www.w3.org/2000/svg";
    const el = document.createElementNS(NS, "svg");
    el.setAttribute("class", "pie-svg");
    el.setAttribute("width", "100");
    el.setAttribute("height", "100");
    el.setAttribute("viewBox", "0 0 100 100");
    let hasTip = false;
    for (const p of paths) {
      const path = document.createElementNS(NS, "path");
      path.setAttribute("d", p.d);
      path.setAttribute("fill", p.color);
      if (p.evenodd) path.setAttribute("fill-rule", "evenodd");
      // Hover/tap tooltip: same info + behaviour as the bar segments. Guarded on
      // `p.tip` so the compliance gauge (no tip) stays inert. pointerleave is on
      // the <svg> (below), not per-path — a per-path leave misses when the pointer
      // exits through a transparent gap between slices, leaving the tip stuck.
      if (p.tip) {
        hasTip = true;
        path.style.cursor = "pointer";
        path.addEventListener("pointerenter", (e) => this._hoverTip(e, p.tip));
        path.addEventListener("pointermove", (e) => this._hoverTip(e, p.tip));
        path.addEventListener("click", (e) => this._tapTip(e, p.tip));
      }
      el.appendChild(path);
    }
    if (hasTip) el.addEventListener("pointerleave", (e) => this._leaveTip(e));
    // Optional center label (gauge): a big value + small glyph in the hole.
    if (center) {
      const val = document.createElementNS(NS, "text");
      val.setAttribute("x", "50");
      val.setAttribute("y", center.glyph ? "48" : "50");
      val.setAttribute("text-anchor", "middle");
      val.setAttribute("dominant-baseline", "central");
      val.setAttribute("fill", center.color);
      val.setAttribute("style", "font-size:14px;font-weight:700");
      // Only cap width when the text is long enough to risk spilling past the
      // inner ring ("100%"). textLength on a short string ("0%") stretches it
      // to the full width and wrecks the glyph spacing, so leave those natural.
      if (center.value.length >= 4) {
        val.setAttribute("textLength", "40");
        val.setAttribute("lengthAdjust", "spacingAndGlyphs");
      }
      val.textContent = center.value;
      el.appendChild(val);
      if (center.glyph) {
        const g = document.createElementNS(NS, "text");
        g.setAttribute("x", "50");
        g.setAttribute("y", "64");
        g.setAttribute("text-anchor", "middle");
        g.setAttribute("dominant-baseline", "central");
        g.setAttribute("fill", center.color);
        g.setAttribute("style", "font-size:12px");
        g.textContent = center.glyph;
        el.appendChild(g);
      }
    }
    return el;
  }

  // Full donut RING for a single 100% slice — outer + inner circle as one
  // even-odd path so the inner hole is punched out (an arc path with coincident
  // endpoints would be zero-length and invisible). Two arcs per circle since SVG
  // arcs can't span a full 360°. Returns the `d` string; the caller emits the
  // <path> inline inside the <svg> template (SVG namespace).
  _ring(cx, cy, r, ri) {
    return (
      `M ${cx - r} ${cy} A ${r} ${r} 0 1 1 ${cx + r} ${cy} ` +
      `A ${r} ${r} 0 1 1 ${cx - r} ${cy} Z ` +
      `M ${cx - ri} ${cy} A ${ri} ${ri} 0 1 0 ${cx + ri} ${cy} ` +
      `A ${ri} ${ri} 0 1 0 ${cx - ri} ${cy} Z`
    );
  }

  // SVG donut-segment path between two angles (radians), outer radius r, inner ri.
  _arc(cx, cy, r, ri, a0, a1) {
    const large = a1 - a0 > Math.PI ? 1 : 0;
    const x0 = cx + r * Math.cos(a0);
    const y0 = cy + r * Math.sin(a0);
    const x1 = cx + r * Math.cos(a1);
    const y1 = cy + r * Math.sin(a1);
    const xi1 = cx + ri * Math.cos(a1);
    const yi1 = cy + ri * Math.sin(a1);
    const xi0 = cx + ri * Math.cos(a0);
    const yi0 = cy + ri * Math.sin(a0);
    return (
      `M ${x0} ${y0} A ${r} ${r} 0 ${large} 1 ${x1} ${y1} ` +
      `L ${xi1} ${yi1} A ${ri} ${ri} 0 ${large} 0 ${xi0} ${yi0} Z`
    );
  }

  // ---------------------------------------------------------------------------
  // Table — one narrow table, one row per enabled frame (Frame | Duration | %
  // [| Compliance when a specific target is set]) — the window-level story, same
  // axis as the bars. Duration/% is the tracked total (specific) or the
  // observed-state total = window − gap (all-states).
  // With `show_states` on (OFF by default), each frame row is immediately
  // followed by indented per-state sub-rows in the SAME table — that frame's
  // states drilled down beneath it. States come from the mode's slice builder,
  // capped at 5 per frame (`limit_states`, on unless false) with the rest folded
  // into a "… N more" row.
  // ---------------------------------------------------------------------------
  _renderTable(sensors) {
    const isBreakdown = sensors.some((s) => this._isBreakdown(s));
    const hasCompliance = sensors.some(
      (s) => (s.attrs || {}).compliance_percent != null
    );
    const showStates = !!this._config.show_states;
    return html`
      ${this._metaHeader(sensors[0]?.attrs || {})}
      <table>
        <thead>
          <tr>
            <th class="state-col">${t(this.hass, "column_frame")}</th>
            <th>${t(this.hass, "column_duration")}</th>
            <th>%</th>
            ${hasCompliance ? html`<th>${t(this.hass, "compliance")}</th>` : nothing}
          </tr>
        </thead>
        <tbody>
          ${sensors.map((s) => {
            const stateRows = showStates
              ? this._capSlices(
                  EntityStateTrackerCard._visibleSlices(
                    isBreakdown
                      ? this._breakdownSlices(s.attrs || {})
                      : this._specificSlices(s.attrs || {}, s)
                  )
                )
              : [];
            return html`${this._frameRow(s, hasCompliance)}${this._stateSubRows(
              stateRows,
              hasCompliance,
              (s.attrs || {}).source_entity
            )}`;
          })}
        </tbody>
      </table>
    `;
  }

  // One frame's total row. Total duration/% is the tracked total (specific:
  // duration_seconds/percent) or the observed-state total for all-states
  // (window − unaccounted, so "no data" time is excluded).
  _frameRow(s, hasCompliance) {
    const a = s.attrs || {};
    let secs;
    let pct;
    if (this._isBreakdown(s)) {
      const ws = Number(a.window_seconds) || 0;
      const gap = Math.max(0, Number(a.unaccounted_seconds) || 0);
      secs = Math.max(0, ws - gap);
      pct = ws > 0 ? (secs / ws) * 100 : null;
    } else {
      secs =
        (a.duration_seconds != null ? Number(a.duration_seconds) : Number(s.state)) || 0;
      pct = a.percent;
    }
    const compliance = a.compliance_percent;
    const threshold = a.target_threshold;
    const w = pct == null ? 0 : Math.max(0, Math.min(100, Number(pct)));
    const tint = `color-mix(in srgb, var(--est-accent) 22%, transparent)`;
    const bar =
      w > 0
        ? `linear-gradient(90deg, ${tint} 0 ${w}%, transparent ${w}% 100%)`
        : "none";
    return html`<tr class="frame-row">
      <td class="state-col">
        ${frameLabelOf(s.frame, s.attrs)}${this._incomplete(a) && a.data_start
          ? this._dataSince(a)
          : nothing}
      </td>
      <td class="cell-primary">${fmtDuration(secs, this.hass)}</td>
      <td class="value-cell cell-secondary" style="--cell-bar:${bar}">
        ${fmtPct(pct)}
      </td>
      ${hasCompliance
        ? html`<td class="cell-secondary">
            ${compliance != null && threshold != null
              ? html`<span
                    class="compliance-mark"
                    style="color:${Number(compliance) >= Number(threshold)
                      ? "var(--success-color, #4caf50)"
                      : "var(--error-color, #f44336)"}"
                    >${Number(compliance) >= Number(threshold) ? "✓" : "✗"}</span
                  >${fmtPct(compliance)}`
              : fmtPct(compliance)}
          </td>`
        : nothing}
    </tr>`;
  }

  // Cap a frame's slices at 5 (unless limit_states is explicitly false). The
  // derived tail ("other"/"No data"/"In progress") always stays visible — only
  // real states are capped — so the overflow row folds surplus *states* into one
  // "… (N more)" entry carrying their summed secs/pct, inserted before the tail.
  _capSlices(slices) {
    if (this._config.limit_states === false) return slices;
    const CAP = 5;
    const real = slices.filter((s) => !s.derived);
    const tail = slices.filter((s) => s.derived);
    if (real.length <= CAP) return slices;
    const shown = real.slice(0, CAP);
    const hidden = real.slice(CAP);
    const secs = hidden.reduce((n, s) => n + (Number(s.secs) || 0), 0);
    const pct = hidden.reduce((n, s) => n + (Number(s.pct) || 0), 0);
    return [
      ...shown,
      {
        state: tn(this.hass, "more_states", hidden.length, {
          count: hidden.length,
        }),
        secs,
        pct,
        color: "var(--est-bar-bg-alt)",
        derived: true,
      },
      ...tail,
    ];
  }

  // A frame's state slices → indented sub-rows in the SAME table (a drill-down
  // beneath the frame row). Same three/four columns as the frame row; the state
  // name is indented + swatched so it reads as nested. slices already
  // dust-filtered + capped by the caller.
  _stateSubRows(slices, hasCompliance, sourceId) {
    return slices.map((s) => {
      const { state, secs, pct, color, derived } = s;
      const label = derived
        ? state
        : this._formatTrackedState(sourceId, state);
      const w = pct == null ? 0 : Math.max(0, Math.min(100, Number(pct)));
      const tint = `color-mix(in srgb, ${color} 22%, transparent)`;
      const bar =
        w > 0
          ? `linear-gradient(90deg, ${tint} 0 ${w}%, transparent ${w}% 100%)`
          : "none";
      return html`<tr>
        <td class="state-col">
          <span class="state-cell state-indent"
            ><span class="legend-swatch" style="background:${color}"></span
            >${label}</span
          >
        </td>
        <td class="cell-primary">${fmtDuration(secs, this.hass)}</td>
        <td class="value-cell cell-secondary" style="--cell-bar:${bar}">
          ${fmtPct(pct)}
        </td>
        ${hasCompliance ? html`<td></td>` : nothing}
      </tr>`;
    });
  }
}

customElements.define("entity-state-tracker-card", EntityStateTrackerCard);

// --- Card Editor ---
//
// Mirrors the Entity Availability card editor (its proven, browser-tested
// pattern): a vanilla LitElement with hand-rolled inputs + a `_updateConfig`
// that fires `config-changed`, NOT `ha-form`. Same properties/style bootstrap,
// same `.value`/`@change` bindings, same undefined-key stripping. Adapted to
// EST's config keys: entity (tracker), chart, frame (pie/table only), title.

class EntityStateTrackerCardEditor extends LitElement {
  static get properties() {
    return {
      hass: { attribute: false },
      _config: { state: true },
    };
  }

  static get styles() {
    return css`
      .editor-row {
        margin-bottom: 12px;
      }
      .editor-row label {
        display: block;
        font-weight: 500;
        margin-bottom: 4px;
      }
      .editor-row input[type="text"],
      .editor-row select {
        width: 100%;
        padding: 8px;
        border: 1px solid var(--divider-color, #ccc);
        border-radius: 4px;
        box-sizing: border-box;
        background: var(--card-background-color, var(--primary-background-color, #fafafa));
        color: var(--primary-text-color, #212121);
      }
      .editor-hint {
        font-size: 12px;
        color: var(--secondary-text-color, #727272);
        margin-top: 4px;
      }
      .frame-checklist {
        display: flex;
        flex-wrap: wrap;
        gap: 6px 16px;
      }
      .frame-check {
        display: inline-flex;
        align-items: center;
        gap: 4px;
        font-weight: 400;
        margin-bottom: 0;
      }
    `;
  }

  setConfig(config) {
    this._config = config;
  }

  // Frame options for the pie/table frame picker — only frames the chosen
  // tracker actually publishes, so we never offer a window the coordinator
  // isn't computing. Falls back to the full canonical set when no tracker is
  // resolved yet.
  _frameOptions() {
    const frames = new Set(
      trackerFrameSensors(this.hass, this._config?.tracker_id).map(
        (s) => s.frame
      )
    );
    // Also surface any already-checked frame whose sensor has since been disabled
    // in the tracker, so the checkbox stays visible (checked-but-unavailable)
    // instead of silently vanishing on next editor open.
    this._selectedFrames().forEach((f) => frames.add(f));
    if (frames.size > 0)
      return [...frames].sort((a, b) => frameOrderIndex(a) - frameOrderIndex(b));
    return FRAME_ORDER;
  }

  _frameLabelFor(frame) {
    // Localized label for a frame in the editor picker: read any of this
    // tracker's sensors carrying this frame and use its backend frame_label
    // attribute; fall back to the English label (frameLabelOf).
    for (const s of trackerFrameSensors(this.hass, this._config?.tracker_id)) {
      if (s.frame === frame) {
        return frameLabelOf(frame, this.hass.states[s.entity_id]?.attributes);
      }
    }
    return frameLabelOf(frame);
  }

  // Effective selected frames: the multi-select `frames` array, or the legacy
  // single `frame` string (back-compat), else none = all. FRAME_ORDER-normalized.
  _selectedFrames() {
    return selectedFrames(this._config);
  }

  // Toggle one frame in the selection, write it back as `frames`, and drop the
  // legacy `frame` key so a picked card migrates cleanly. Empty selection clears
  // `frames` (undefined → stripped by _updateConfig) = all frames.
  _toggleFrame(f, on) {
    const next = this._selectedFrames().filter((x) => x !== f);
    if (on) next.push(f);
    const ordered = [...next].sort((a, b) => frameOrderIndex(a) - frameOrderIndex(b));
    // One update: write `frames` and drop the legacy `frame` key together.
    this._updateConfig({ frames: ordered.length ? ordered : undefined, frame: undefined });
  }

  // True when the selected tracker has a compliance target — the gauge is
  // meaningless without one, so the checkbox only appears then. Read off any
  // frame sensor's live attrs (target_threshold rides on the duration sensor).
  _hasTarget() {
    return trackerFrameSensors(this.hass, this._config?.tracker_id).some(
      (s) => this.hass?.states?.[s.entity_id]?.attributes?.target_threshold != null
    );
  }

  // True when the selected tracker's SOURCE entity is a domain-group helper (it
  // exposes a non-empty `entity_id` member list). The "show group members"
  // checkbox is meaningless for a single-entity tracker, so it only appears when
  // this holds. Mirrors `_hasTarget()`: resolve source_entity off any frame
  // sensor's live attrs, then check the source's own entity_id attribute.
  _isGroup() {
    const sensors = trackerFrameSensors(this.hass, this._config?.tracker_id);
    const sourceId =
      this.hass?.states?.[sensors[0]?.entity_id]?.attributes?.source_entity;
    const members = this.hass?.states?.[sourceId]?.attributes?.entity_id;
    return Array.isArray(members) && members.length > 0;
  }

  render() {
    if (!this._config) return html``;

    const chart = this._config.chart || "bars";
    const options = trackerOptions(this.hass);
    const tr = (key, vars) => t(this.hass, key, vars);

    return html`
      <div style="padding: 16px;">
        <div class="editor-row">
          <label>${tr("editor_tracker")}</label>
          ${options.length > 0
            ? html`<select
                .value=${this._config.tracker_id || ""}
                @change=${(e) => {
                  const frames = allFramesFor(this.hass, e.target.value);
                  this._updateConfig({
                    tracker_id: e.target.value,
                    frames: frames.length ? frames : undefined,
                    frame: undefined,
                  });
                }}
              >
                <!-- Placeholder (G-06): with no tracker_id, the browser would
                  otherwise show the first tracker as chosen, and picking it
                  would fire no change event. Hidden + disabled: it shows as
                  blank, can't be picked, and makes every real option a
                  change. No text, so nothing to translate. -->
                <option
                  value=""
                  disabled
                  hidden
                  ?selected=${!this._config.tracker_id}
                ></option>
                ${this._config.tracker_id &&
                !options.some((o) => o.trackerId === this._config.tracker_id)
                  ? html`<option value=${this._config.tracker_id} selected>
                      ${tr("editor_tracker_not_found", {
                        id: this._config.tracker_id,
                      })}
                    </option>`
                  : nothing}
                ${options.map(
                  (o) => html`<option
                    value=${o.trackerId}
                    ?selected=${this._config.tracker_id === o.trackerId}
                  >
                    ${o.label}
                  </option>`
                )}
              </select>`
            : html`<div class="editor-hint">
                ${tr("editor_no_trackers")}
              </div>`}
          <div class="editor-hint">
            ${tr("editor_tracker_hint")}
          </div>
        </div>
        <div class="editor-row">
          <label>${tr("editor_chart")}</label>
          <select
            .value=${chart}
            @change=${(e) => this._updateConfig("chart", e.target.value)}
          >
            <option value="bars" ?selected=${chart === "bars"}>${tr("editor_chart_bars")}</option>
            <option value="pie" ?selected=${chart === "pie"}>${tr("editor_chart_pie")}</option>
            <option value="table" ?selected=${chart === "table"}>${tr("editor_chart_table")}</option>
          </select>
        </div>
        <div class="editor-row">
          <label>${tr("editor_frames")}</label>
          <div class="frame-checklist">
            ${this._frameOptions().map((f) => {
              const on = this._selectedFrames().includes(f);
              return html`<label class="frame-check">
                <input
                  type="checkbox"
                  ?checked=${on}
                  @change=${(e) => this._toggleFrame(f, e.target.checked)}
                />
                ${this._frameLabelFor(f)}
              </label>`;
            })}
          </div>
          <div class="editor-hint">
            ${tr("editor_frames_hint")}
          </div>
        </div>
        ${chart === "pie" && this._hasTarget()
          ? html`<div class="editor-row">
              <label>
                <input
                  type="checkbox"
                  ?checked=${!!this._config.compliance_pie}
                  @change=${(e) =>
                    this._updateConfig(
                      "compliance_pie",
                      e.target.checked || undefined
                    )}
                />
                ${tr("editor_compliance_pie")}
              </label>
              <div class="editor-hint">
                ${tr("editor_compliance_pie_hint")}
              </div>
            </div>`
          : nothing}
        ${this._isGroup()
          ? html`<div class="editor-row">
              <label>
                <input
                  type="checkbox"
                  ?checked=${!!this._config.show_group_members}
                  @change=${(e) =>
                    this._updateConfig(
                      "show_group_members",
                      e.target.checked || undefined
                    )}
                />
                ${tr("editor_group_members")}
              </label>
              <div class="editor-hint">
                ${tr("editor_group_members_hint")}
              </div>
            </div>`
          : nothing}
        ${chart === "table"
          ? html`<div class="editor-row">
              <label>
                <input
                  type="checkbox"
                  ?checked=${!!this._config.show_states}
                  @change=${(e) =>
                    this._updateConfig(
                      "show_states",
                      e.target.checked || undefined
                    )}
                />
                ${tr("editor_show_states")}
              </label>
              <div class="editor-hint">
                ${tr("editor_show_states_hint")}
              </div>
            </div>`
          : nothing}
        ${chart === "table" && this._config.show_states
          ? html`<div class="editor-row">
              <label>
                <input
                  type="checkbox"
                  ?checked=${this._config.limit_states !== false}
                  @change=${(e) =>
                    this._updateConfig(
                      "limit_states",
                      e.target.checked ? undefined : false
                    )}
                />
                ${tr("editor_limit_states")}
              </label>
              <div class="editor-hint">
                ${tr("editor_limit_states_hint")}
              </div>
            </div>`
          : nothing}
        <div class="editor-row">
          <label>${tr("editor_title")}</label>
          <input
            type="text"
            .value=${this._config.title || ""}
            @input=${(e) =>
              this._updateConfig("title", e.target.value || undefined)}
            placeholder=${tr("editor_title_placeholder")}
          />
        </div>
      </div>
    `;
  }

  // key,value for one field, or a patch object for several at once (undefined
  // values are stripped either way).
  _updateConfig(key, value) {
    if (!this._config) return;
    const patch = typeof key === "object" ? key : { [key]: value };
    const newConfig = { ...this._config, ...patch };
    Object.keys(newConfig).forEach((k) => {
      if (newConfig[k] === undefined) delete newConfig[k];
    });
    this._config = newConfig;
    this.dispatchEvent(
      new CustomEvent("config-changed", {
        detail: { config: this._config },
        bubbles: true,
        composed: true,
      })
    );
  }
}

customElements.define(
  "entity-state-tracker-card-editor",
  EntityStateTrackerCardEditor
);
