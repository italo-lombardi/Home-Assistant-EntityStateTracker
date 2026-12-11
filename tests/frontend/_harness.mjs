// Shared test harness for the Entity State Tracker card.
//
// The card (../../custom_components/entity_state_tracker/frontend/
// entity-state-tracker-card.js) is a no-build LitElement served to the browser
// as `type: module`. It derives its LitElement base at module-load time from
//   Object.getPrototypeOf(customElements.get("home-assistant-main"))
// and reads `.prototype.html` / `.css` / `.nothing` off it. In node none of
// those globals exist, so importing the card bare throws.
//
// We stub just enough of the browser before importing the card, then capture
// the card class from its own customElements.define() call (it is not exported
// — and must not be, since exporting would mean editing the shipped file).
//
// The html stub joins the template's `${}` interpolations with String.raw so a
// rendered fragment's text is assertable (e.g. "… avg 0 s per visit"). css is a
// no-op; nothing is a unique sentinel so tests can assert "render was hidden".

export const NOTHING = "__NOTHING__";

// Flatten a tagged-template call to its rendered text. Nested html`` fragments
// (produced by the same stub) carry a __html string; splice those in.
// Arrays (e.g. `${rows.map(...)}`) flatten element-wise, like Lit renders them.
function flatten(v) {
  if (Array.isArray(v)) return v.map(flatten).join("");
  return v != null && typeof v === "object" && "__html" in v ? v.__html : v;
}
function htmlTag(strings, ...values) {
  return { __html: String.raw({ raw: strings }, ...values.map(flatten)) };
}

// The card does `LitElement = Object.getPrototypeOf(customElements.get(...))`,
// so get() must return a subclass whose prototype (the superclass) carries the
// Lit members. class Sub extends Base ⇒ Object.getPrototypeOf(Sub) === Base.
class LitBase {}
LitBase.prototype.html = htmlTag;
LitBase.prototype.css = () => ({});
LitBase.prototype.nothing = NOTHING;
class HaMainStub extends LitBase {}

const defined = {};
globalThis.window = globalThis.window || { customCards: [] };
globalThis.window.customCards = globalThis.window.customCards || [];
globalThis.customElements = {
  get: () => HaMainStub,
  define: (name, cls) => {
    defined[name] = cls;
  },
};
// The card logs a banner at import; keep test output clean.
globalThis.console.info = () => {};

await import(
  "../../custom_components/entity_state_tracker/frontend/entity-state-tracker-card.js"
);

export const Card = defined["entity-state-tracker-card"];
if (!Card) throw new Error("card class not captured from customElements.define");
export const Editor = defined["entity-state-tracker-card-editor"];
if (!Editor) throw new Error("editor class not captured from customElements.define");
