"""Docs contract: the user docs must match the real code.

Adapted from the Entity Guard sibling. Every fenced ``yaml`` (or unlabelled)
block in the docs that mentions ``entity_state_tracker`` is parsed with PyYAML
(node graph, so each hit keeps its line number) and checked; a few
machine-readable tables in BEHAVIOR_REFERENCE.md are checked against the code.

* C-1  ``event_type: entity_state_tracker_*`` is a real ``const.EVENT_*`` value.
* C-2  ``trigger: entity_state_tracker.<key>`` is a real trigger key, and the
       trigger set agrees across trigger.py, triggers.yaml and strings.json.
* C-3  trigger scope fields (top level or under ``options:``) are real for that
       trigger; a literal ``frame`` is a valid frame key and not a closed frame
       (closed frames never fire, BEHAVIOR_REFERENCE §2).
* C-4  ``trigger.<field>`` (named trigger) and ``trigger.event.data.<field>``
       (event trigger) are keys of the payload the coordinator really fires.
* C-5  every ``sensor.`` / ``binary_sensor.entity_state_tracker_*`` id in the
       docs ends in a real ``<metric>[_<frame token>]`` suffix (§13).
* C-6  every ``state_attr(<id>, '<attr>')`` names an attribute that entity kind
       emits, and the §3 attribute table equals the emitted / unrecorded sets.
* C-7  ``_unrecorded_attributes`` only lists attributes the entity emits.
* C-8  the §2 event table equals ``const.EVENT_*``, the trigger keys and names,
       and the fired payload keys.
* C-9  the §10 Repair table equals strings.json issues and the issue
       translation keys the coordinator raises.
* C-10 every ``BEHAVIOR_REFERENCE.md#anchor`` link and every ``§N`` reference
       inside BEHAVIOR_REFERENCE.md resolves to a real heading; every ``§N``
       citation in custom_components/ and tests/ cites BEHAVIOR_REFERENCE.md
       and resolves to a real section (the out-of-repo plan is not cited).
* C-11 the §1 frame table equals ``const.FRAMES`` (order, kind),
       ``DEFAULT_FRAMES`` and the English labels; the §13 metric table equals
       the translation names and entity-id slugs.
* C-12 every Appendix constant equals the code attribute it names.
* C-13 every YAML block parses, and each extractor found something.

ponytail: the attribute and payload extractors read the source AST (string
dict keys + ``attrs["k"] = ...``), not live entities. Coarse but enough for
these modules; instantiate entities with a stub coordinator if that ever gives
a false positive.
"""

from __future__ import annotations

import ast
import importlib
import inspect
import json
import re
import textwrap
from datetime import timedelta
from pathlib import Path

import pytest
import yaml

from custom_components.entity_state_tracker import (
    binary_sensor,
    const,
    helpers,
    sensor,
    trigger,
)

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "custom_components" / const.DOMAIN
DOCS = ("README.md", "AUTOMATION_EXAMPLES.md", "BEHAVIOR_REFERENCE.md", "info.md")
BR_NAME = "BEHAVIOR_REFERENCE.md"
BR = (ROOT / BR_NAME).read_text(encoding="utf-8")
FENCE = re.compile(
    r"^[ \t]*```([\w-]*)[ \t]*\n(.*?)^[ \t]*```", re.MULTILINE | re.DOTALL
)
PREFIX = f"{const.DOMAIN}."
STRINGS = json.loads((PKG / "strings.json").read_text(encoding="utf-8"))

EVENT_TYPES = {
    v for k, v in vars(const).items() if k.startswith("EVENT_") and isinstance(v, str)
}
TRIGGER_EVENT = {k: cls._event_type for k, cls in trigger._TRIGGERS.items()}
TRIGGER_FIELDS = {
    k: {str(f) for f in cls._options_schema()} for k, cls in trigger._TRIGGERS.items()
}
# Generic keys any trigger mapping may carry besides its own scope fields.
TRIGGER_GENERIC_KEYS = {"trigger", "platform", "id", "alias", "enabled", "variables"}
# Variables HA itself sets on every trigger, never payload fields.
HA_TRIGGER_VARS = {"platform", "id", "idx", "alias", "description", "event"}
CLOSED_FRAMES = {"yesterday", "last_week", "last_month"}

ENTITY_KINDS = {
    "duration": sensor.DurationSensor,
    "percent": sensor.PercentSensor,
    "compliance": sensor.ComplianceSensor,
    "breakdown": sensor.BreakdownSensor,
    "currently_in_state": binary_sensor.CurrentlyInStateBinarySensor,
    "compliant": binary_sensor.CompliantBinarySensor,
}


# ------------------------------------------------------------------ helpers


def _doc(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def _blocks() -> list[tuple[str, int, str]]:
    """(doc, first body line, body) for every YAML block mentioning the domain."""
    out = []
    for doc in DOCS:
        text = _doc(doc)
        for m in FENCE.finditer(text):
            if m.group(1) in ("", "yaml", "yml") and const.DOMAIN in m.group(2):
                out.append((doc, text.count("\n", 0, m.start(2)) + 1, m.group(2)))
    return out


def _cell(text: str) -> str:
    return text.strip().strip("`").strip()


def _table(after: str, first_col: str) -> list[dict[str, str]]:
    """Rows of the first markdown table after ``after`` whose header starts
    with ``first_col``, as {header: cell} with backticks stripped."""
    start = BR.index(after)
    lines = BR[start:].splitlines()
    for i, line in enumerate(lines):
        cols = [_cell(c) for c in line.strip().strip("|").split("|")]
        if line.startswith("|") and cols[0] == first_col:
            rows = []
            for row in lines[i + 2 :]:
                if not row.startswith("|"):
                    break
                cells = [_cell(c) for c in row.strip().strip("|").split("|")]
                rows.append(dict(zip(cols, cells, strict=True)))
            return rows
    raise AssertionError(f"no table starting with {first_col!r} after {after!r}")


def _list_cell(text: str) -> list[str]:
    return [_cell(x) for x in text.split(",") if _cell(x)]


# ---------------------------------------------------------------- YAML walk


def _trigger_nodes(node: yaml.Node):
    """Yield every mapping node that is an EST trigger (trigger/platform key)."""
    if isinstance(node, yaml.SequenceNode):
        for child in node.value:
            yield from _trigger_nodes(child)
    elif isinstance(node, yaml.MappingNode):
        for k, v in node.value:
            if (
                k.value in ("trigger", "platform")
                and isinstance(v, yaml.ScalarNode)
                and str(v.value).startswith(PREFIX)
            ):
                yield node, v
        for _, child in node.value:
            yield from _trigger_nodes(child)


def _scalars(node: yaml.Node):
    """Yield (key, value node) for every scalar mapping value under ``node``."""
    if isinstance(node, yaml.SequenceNode):
        for child in node.value:
            yield from _scalars(child)
    elif isinstance(node, yaml.MappingNode):
        for k, v in node.value:
            if isinstance(v, yaml.ScalarNode):
                yield k.value, v
            else:
                yield from _scalars(v)


def _parsed() -> tuple[list, list[str]]:
    nodes, bad = [], []
    for doc, line, body in _blocks():
        try:
            nodes += [(doc, line, body, n) for n in yaml.compose_all(body)]
        except yaml.YAMLError as err:
            bad.append(f"{doc}:{line}: {err}")
    return nodes, bad


PARSED, UNPARSEABLE = _parsed()


def _events_found() -> list:
    return [
        pytest.param(v.value, id=f"{doc}:{line + v.start_mark.line}")
        for doc, line, _, root in PARSED
        for k, v in _scalars(root)
        if k == "event_type" and str(v.value).startswith(f"{const.DOMAIN}_")
    ]


def _triggers_found() -> list:
    out = []
    for doc, line, _, root in PARSED:
        for mapping, val in _trigger_nodes(root):
            fields: dict[str, object] = {}
            for k, v in mapping.value:
                if k.value == "options" and isinstance(v, yaml.MappingNode):
                    fields |= yaml.safe_load(yaml.serialize(v)) or {}
                elif k.value not in TRIGGER_GENERIC_KEYS:
                    fields[k.value] = yaml.safe_load(yaml.serialize(v))
            out.append(
                pytest.param(
                    val.value.removeprefix(PREFIX),
                    fields,
                    id=f"{doc}:{line + val.start_mark.line}",
                )
            )
    return out


EVENTS_FOUND = _events_found()
TRIGGERS_FOUND = _triggers_found()


# --------------------------------------------------------- payloads (C-4/C-8)


def _payloads() -> dict[str, set[str]]:
    """event type -> payload keys, from coordinator.py.

    Edges are built as ``(EVENT_X, {...})`` tuples and fired later in one loop
    (P-04), other events via ``bus.async_fire(EVENT_X, {...})`` directly; both
    shapes are read. The generic ``async_fire(event, payload)`` loop over the
    collected tuples has Name args and is skipped. At least one pair must be
    found per event constant the code fires, so a new emission shape fails here
    rather than silently dropping out of the check.
    """
    tree = ast.parse((PKG / "coordinator.py").read_text(encoding="utf-8"))
    out: dict[str, set[str]] = {}

    def _event_names(node: ast.expr) -> list[ast.Name]:
        cands = [node.body, node.orelse] if isinstance(node, ast.IfExp) else [node]
        return [
            c for c in cands if isinstance(c, ast.Name) and c.id.startswith("EVENT_")
        ]

    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "async_fire":
            pair = n.args if len(n.args) == 2 else None
        elif isinstance(n, ast.Tuple) and len(n.elts) == 2:
            pair = n.elts
        else:
            continue
        if pair is None:
            continue
        first, payload = pair
        names = _event_names(first)
        if not names or not isinstance(payload, ast.Dict):
            continue
        keys = {k.value for k in payload.keys if isinstance(k, ast.Constant)}
        for name in names:
            out.setdefault(getattr(const, name.id), set()).update(keys)
    fired = {
        getattr(const, n.id)
        for n in ast.walk(tree)
        if isinstance(n, ast.Name)
        and n.id.startswith("EVENT_")
        and hasattr(const, n.id)
    }
    assert fired <= set(out), f"events with no extractable payload: {fired - set(out)}"
    return out


PAYLOADS = _payloads()
FIELD_REF = re.compile(r"\btrigger\.(?:event\.data\.(\w+)|event_data\.(\w+)|(\w+))")


def _field_refs() -> list:
    """(field, resolved events, line) for trigger fields used in EST automations.

    An automation is a mapping with a ``trigger``/``triggers`` list. Its fields
    are checked only when every one of its triggers is an EST trigger or an
    EST ``event_type``; an automation mixing in foreign triggers is skipped.
    ponytail: a field must exist on at least one resolved event (union), so a
    catch-all automation guarding with ``is defined`` passes; tighten to
    "every event" if a doc ever needs it.
    """
    out = []
    for doc, base, body, root in PARSED:
        lines = body.splitlines()
        stack = [root]
        while stack:
            node = stack.pop()
            if isinstance(node, yaml.SequenceNode):
                stack += node.value
                continue
            if not isinstance(node, yaml.MappingNode):
                continue
            stack += [v for _, v in node.value]
            trig = next(
                (
                    v
                    for k, v in node.value
                    if k.value in ("trigger", "triggers")
                    and isinstance(v, yaml.SequenceNode)
                ),
                None,
            )
            if trig is None:
                continue
            events, foreign = [], False
            for t in trig.value:
                kv = dict(_scalars(t))
                plat = str(
                    kv["trigger"].value
                    if "trigger" in kv
                    else kv.get("platform", yaml.ScalarNode("", "")).value
                )
                if plat.startswith(PREFIX):
                    events.append(TRIGGER_EVENT.get(plat.removeprefix(PREFIX), plat))
                elif plat == "event" and str(kv["event_type"].value) in EVENT_TYPES:
                    events.append(str(kv["event_type"].value))
                else:
                    foreign = True
            if foreign or not events:
                continue
            for i in range(
                node.start_mark.line, min(node.end_mark.line + 1, len(lines))
            ):
                for m in FIELD_REF.finditer(lines[i]):
                    field = next(g for g in m.groups() if g)
                    if m.group(3) and field in HA_TRIGGER_VARS:
                        continue
                    out.append(
                        pytest.param(
                            field, tuple(events), id=f"{doc}:{base + i}:{field}"
                        )
                    )
    return out


FIELD_REFS = _field_refs()


# ------------------------------------------------------ attributes (C-6/C-7)


def _dict_keys(fn) -> set[str]:
    """String keys of dict literals + ``attrs["k"] = ...`` in ``fn``'s source."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
    keys: set[str] = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Dict):
            keys |= {
                k.value
                for k in n.keys
                if isinstance(k, ast.Constant) and isinstance(k.value, str)
            }
        elif (
            isinstance(n, ast.Subscript)
            and isinstance(n.ctx, ast.Store)
            and getattr(n.value, "id", "") == "attrs"
            and isinstance(n.slice, ast.Constant)
        ):
            keys.add(n.slice.value)
        elif (
            isinstance(n, ast.Call)
            and getattr(n.func, "id", "") == "_transition_metrics"
        ):
            keys |= _dict_keys(sensor._transition_metrics)
    return keys


def _emitted(cls: type) -> set[str]:
    own = [
        k
        for k in cls.__mro__
        if k.__module__.startswith("custom_components.")
        and "extra_state_attributes" in vars(k)
    ]
    return _dict_keys(vars(own[0])["extra_state_attributes"].fget) if own else set()


ATTR_TABLE = _table("### Attributes", "Entity")


# -------------------------------------------------------- entity ids (C-5)

_M = helpers._METRIC_ENTITY_SLUG
FRAME_TOKEN = (
    "(?:"
    + "|".join(helpers._frame_label_slug(k) for k in const.FRAMES)
    + r"|last_\d+_(?:minute|hour|day|week)s?)"
)
_SENSOR_METRICS = {k: _M[k] for k in ("duration", "percent", "compliance", "breakdown")}
SUFFIX = {
    "sensor": {
        k: re.compile(rf"_{v}_{FRAME_TOKEN}$") for k, v in _SENSOR_METRICS.items()
    },
    "binary_sensor": {
        "currently_in_state": re.compile(rf"_{_M['currently_in_state']}$"),
        "compliant": re.compile(rf"_{_M['compliant']}_{FRAME_TOKEN}$"),
    },
}
ENTITY_REF = re.compile(rf"\b(sensor|binary_sensor)\.{const.DOMAIN}_([\w<>.]*[\w>])")
STATE_ATTR = re.compile(
    rf"state_attr\(\s*['\"](sensor|binary_sensor)\.{const.DOMAIN}_([\w<>.]*)['\"]\s*,"
    r"\s*['\"](\w+)['\"]"
)


def _kind(domain: str, rest: str) -> str | None:
    return next((k for k, rx in SUFFIX[domain].items() if rx.search(rest)), None)


def _entity_refs() -> list:
    out = []
    for doc in DOCS:
        for n, line in enumerate(_doc(doc).splitlines(), 1):
            for m in ENTITY_REF.finditer(line):
                if not re.search(r"<\w+>$", m[2]):  # generic `<metric>_<frame>` form
                    out.append(pytest.param(m[1], m[2], id=f"{doc}:{n}"))
    return out


def _state_attr_refs() -> list:
    return [
        pytest.param(m[1], m[2], m[3], id=f"{doc}:{n}")
        for doc in DOCS
        for n, line in enumerate(_doc(doc).splitlines(), 1)
        for m in STATE_ATTR.finditer(line)
    ]


ENTITY_REFS = _entity_refs()
STATE_ATTR_REFS = _state_attr_refs()


# ================================================================== tests


def test_extraction_found_occurrences() -> None:
    """C-13: guard against an extractor silently matching nothing."""
    found = {
        "events": len(EVENTS_FOUND),
        "triggers": len(TRIGGERS_FOUND),
        "fields": len(FIELD_REFS),
        "entity_ids": len(ENTITY_REFS),
        "state_attr": len(STATE_ATTR_REFS),
        "payloads": len(PAYLOADS),
    }
    assert all(found.values()), found


def test_doc_yaml_parses() -> None:
    """C-13."""
    assert not UNPARSEABLE, UNPARSEABLE


@pytest.mark.parametrize("event_type", EVENTS_FOUND)
def test_doc_event_type_exists(event_type: str) -> None:
    """C-1."""
    assert event_type in EVENT_TYPES, f"{event_type}; valid: {sorted(EVENT_TYPES)}"


def test_trigger_sets_agree() -> None:
    """C-2: trigger.py, triggers.yaml and strings.json name the same triggers
    with the same scope fields."""
    declared = {
        k: set(v.get("fields", {}))
        for k, v in yaml.safe_load((PKG / "triggers.yaml").read_text()).items()
        if not k.startswith(".")
    }
    assert declared == TRIGGER_FIELDS
    assert set(STRINGS["triggers"]) == set(TRIGGER_FIELDS)
    assert set(TRIGGER_EVENT.values()) == EVENT_TYPES


@pytest.mark.parametrize(("key", "fields"), TRIGGERS_FOUND)
def test_doc_trigger_valid(key: str, fields: dict) -> None:
    """C-2 + C-3."""
    assert key in TRIGGER_FIELDS, (
        f"{key!r} is not a trigger; valid: {sorted(TRIGGER_FIELDS)}"
    )
    unknown = set(fields) - TRIGGER_FIELDS[key]
    assert not unknown, f"{key}: unknown scope fields {unknown}"
    frame = fields.get(const.CONF_FRAME)
    if isinstance(frame, str) and "{{" not in frame:
        assert frame in const.FRAMES or helpers.parse_custom_frame(frame), frame
        assert frame not in CLOSED_FRAMES, f"{key}: closed frame {frame!r} never fires"


@pytest.mark.parametrize(("field", "events"), FIELD_REFS)
def test_doc_payload_field_exists(field: str, events: tuple[str, ...]) -> None:
    """C-4."""
    keys = set().union(*(PAYLOADS.get(e, set()) for e in events))
    assert field in keys, (
        f"`{field}` not in payload of {list(events)}; keys: {sorted(keys)}"
    )


@pytest.mark.parametrize(("domain", "rest"), ENTITY_REFS)
def test_doc_entity_id_shape(domain: str, rest: str) -> None:
    """C-5: e.g. a frameless ``..._compliant`` id never exists."""
    assert _kind(domain, rest), (
        f"{domain}.{const.DOMAIN}_{rest} has no valid <metric>[_<frame token>] "
        f"suffix (BEHAVIOR_REFERENCE §13)"
    )


@pytest.mark.parametrize(("domain", "rest", "attr"), STATE_ATTR_REFS)
def test_doc_state_attr_exists(domain: str, rest: str, attr: str) -> None:
    """C-6a."""
    kind = _kind(domain, rest)
    assert kind, f"{domain}.{const.DOMAIN}_{rest}: unknown entity kind"
    assert attr in _emitted(ENTITY_KINDS[kind]), f"{kind} has no attribute {attr!r}"


@pytest.mark.parametrize("kind", ENTITY_KINDS)
def test_attribute_table_matches_code(kind: str) -> None:
    """C-6b: §3 table rows == emitted attributes; 'no' rows == unrecorded set."""
    cls = ENTITY_KINDS[kind]
    rows = {r["Attribute"]: r["Recorded"] for r in ATTR_TABLE if r["Entity"] == kind}
    assert set(rows) == _emitted(cls)
    assert {a for a, rec in rows.items() if rec == "no"} == set(
        getattr(cls, "_unrecorded_attributes", frozenset())
    )
    assert set(rows.values()) <= {"yes", "no"}


def test_attribute_table_kinds_known() -> None:
    assert {r["Entity"] for r in ATTR_TABLE} <= set(ENTITY_KINDS)


@pytest.mark.parametrize("kind", ENTITY_KINDS)
def test_unrecorded_subset_of_emitted(kind: str) -> None:
    """C-7."""
    cls = ENTITY_KINDS[kind]
    assert getattr(cls, "_unrecorded_attributes", frozenset()) <= _emitted(cls)


def test_entity_table_matches_code() -> None:
    """§3 entity table: translation keys and platforms."""
    rows = _table("## 3. The sensors", "Entity")
    got = {r["Translation key"]: r["Platform"] for r in rows}
    want = {k: cls.__module__.rsplit(".", 1)[1] for k, cls in ENTITY_KINDS.items()}
    assert got == want


def test_event_table_matches_code() -> None:
    """C-8."""
    rows = _table("## 2. The four events", "Event type")
    assert {r["Event type"] for r in rows} == EVENT_TYPES
    for r in rows:
        key = r["Trigger"].removeprefix(PREFIX)
        assert TRIGGER_EVENT[key] == r["Event type"]
        assert STRINGS["triggers"][key]["name"] == r["Trigger name"]
        assert set(_list_cell(r["Payload fields"])) == PAYLOADS[r["Event type"]]


def test_trigger_table_matches_code() -> None:
    """C-2 for the §11 trigger table."""
    rows = _table("## 11. Triggers", "Trigger")
    assert {r["Trigger"]: set(_list_cell(r["Scope fields"])) for r in rows} == (
        TRIGGER_FIELDS
    )


def test_repair_table_matches_code() -> None:
    """C-9."""
    rows = _table("## 10. Repair issues", "Repair")
    raised = set(
        re.findall(
            r'translation_key=["\'](\w+)["\']',
            (PKG / "coordinator.py").read_text(encoding="utf-8"),
        )
    ) | {"recorder_off"}  # raised via the _RECORDER_OFF_ISSUE constant
    assert {r["Repair"] for r in rows} == set(STRINGS["issues"]) == raised


def _slug(heading: str) -> str:
    return re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")


BR_ANCHORS = {_slug(h) for h in re.findall(r"^#{1,6} (.+)$", BR, re.MULTILINE)}
BR_SECTIONS = {int(n) for n in re.findall(r"^## (\d+)\. ", BR, re.MULTILINE)}


def _anchor_refs() -> list:
    out = []
    for doc in DOCS:
        for n, line in enumerate(_doc(doc).splitlines(), 1):
            pattern = (
                r"\]\((?:BEHAVIOR_REFERENCE\.md)?#([\w-]+)\)"
                if doc == BR_NAME
                else r"\]\(BEHAVIOR_REFERENCE\.md#([\w-]+)\)"
            )
            out += [pytest.param(a, id=f"{doc}:{n}") for a in re.findall(pattern, line)]
    return out


@pytest.mark.parametrize("anchor", _anchor_refs())
def test_doc_anchor_resolves(anchor: str) -> None:
    """C-10 (doc anchors)."""
    assert anchor in BR_ANCHORS, f"#{anchor}; headings: {sorted(BR_ANCHORS)}"


def test_br_section_refs_resolve() -> None:
    """C-10: every §N inside BEHAVIOR_REFERENCE.md names a real section."""
    refs = {int(n) for n in re.findall(r"§(\d+)", BR)}
    assert refs <= BR_SECTIONS, sorted(refs - BR_SECTIONS)


# The i18n batch owns these; they carry no § citations.
_SRC_SKIP = ("translations", "frontend", "frame_labels_i18n.py")


def _src_section_refs() -> list:
    out = []
    for top in ("custom_components", "tests"):
        for path in sorted((ROOT / top).rglob("*")):
            if path.suffix not in {".py", ".yaml", ".js", ".mjs"} or any(
                part in _SRC_SKIP for part in path.parts
            ):
                continue
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                rel = path.relative_to(ROOT)
                if path != Path(__file__).resolve():
                    assert "ENTITYSTATETRACKER_PLAN" not in line, f"{rel}:{n}"
                out += [
                    pytest.param(ref, id=f"{rel}:{n}")
                    for ref in re.findall(r"§(\d+(?:\.\d+)*)", line)
                ]
    return out


@pytest.mark.parametrize("ref", _src_section_refs())
def test_src_section_refs_resolve(ref: str) -> None:
    """C-10 (src/tests): a bare §N in code cites BEHAVIOR_REFERENCE.md."""
    assert ref.isdigit() and int(ref) in BR_SECTIONS, f"§{ref}"


def test_frame_table_matches_code() -> None:
    """C-11."""
    rows = _table("## 1. What a tracker does", "Frame")
    assert [r["Frame"] for r in rows] == list(const.FRAMES)
    for r in rows:
        assert r["Kind"] == const.FRAMES[r["Frame"]]
        assert (r["On by default"] == "yes") == (r["Frame"] in const.DEFAULT_FRAMES)
        assert r["Label"] == helpers.frame_label(r["Frame"])


def test_metric_table_matches_code() -> None:
    """C-11 for the §13 naming table."""
    rows = _table("## 13. Entity naming", "Translation key")
    names = {
        k: v["name"]
        for entities in STRINGS["entity"].values()
        for k, v in entities.items()
    }
    assert {r["Translation key"] for r in rows} == set(_M) == set(names)
    for r in rows:
        assert r["English name"] == names[r["Translation key"]]
        assert r["<metric>"] == _M[r["Translation key"]]


@pytest.mark.parametrize(
    "row", _table("## Appendix: constants", "Attribute"), ids=lambda r: r["Attribute"]
)
def test_appendix_constant_matches_code(row: dict[str, str]) -> None:
    """C-12."""
    module, name = row["Attribute"].split(".")
    value = getattr(
        importlib.import_module(f"custom_components.{const.DOMAIN}.{module}"), name
    )
    if isinstance(value, timedelta):
        value = value.total_seconds()
    assert float(row["Value"]) == float(value)
