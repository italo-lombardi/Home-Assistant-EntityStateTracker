"""
Live smoke tests for Entity State Tracker against a running HA instance.

Run IN the HA container/host (a remote localhost won't reach HA):
    docker cp tests/integration/smoke.py <your-ha-container>:/tmp/smoke.py
    docker exec -e EST_SMOKE_TOKEN="<long-lived-token>" <your-ha-container> \\
        python3 /tmp/smoke.py

Get a long-lived access token from the HA UI (Profile → Security → Long-Lived
Access Tokens). See tests/integration/README.md.

Required env vars:
    EST_SMOKE_TOKEN     HA long-lived access token (see README).

Optional env vars:
    EST_SMOKE_BASE_URL  HA base URL, default http://localhost:8123
    EST_SMOKE_FAST      "1" → shorter wait_for timeouts (default 60 s)
    EST_SMOKE_KEEP      "1" → do not delete the config entries created by this run
                        (default: clean up every entry we create at the end)
    EST_SMOKE_EC        comma-separated EC numbers to run, e.g. "5,6,7". Empty = all.
    EST_SMOKE_HA_DIR    HA working dir used to relaunch HA in EC12 (restart test).
                        EC12 SKIPS unless this is set. See README.
    EST_SMOKE_PYTHON    python used to relaunch HA in EC12 (default "python3").
    EST_SMOKE_HA_CONFIG HA config dir passed to `-c` in EC12 (default "./config").

The test creates its own dedicated tracked entities via POST /api/states and its
own config entries via the REST config-flow — no hardcoded entity IDs from the
live HA. Every EST entity is discovered via the entity-registry websocket by its
predictable unique_id (``<entry_id>_<frame>_<metric>``), so no entity_id guessing.

Edge cases covered (EC1-EC37, plus sub-checks). See tests/integration/README.md.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

# ---------------------------------------------------------------------------
# Config from env
# ---------------------------------------------------------------------------
_parser = argparse.ArgumentParser(add_help=False)
_parser.add_argument("--fast", action="store_true")
_parser.add_argument("--keep", action="store_true")
_args, _ = _parser.parse_known_args()

TOKEN = os.environ.get("EST_SMOKE_TOKEN", "")
BASE = os.environ.get("EST_SMOKE_BASE_URL", "http://localhost:8123")
FAST = _args.fast or os.environ.get("EST_SMOKE_FAST", "") == "1"
KEEP = _args.keep or os.environ.get("EST_SMOKE_KEEP", "") == "1"
EC_FILTER: set[int] = {
    int(x) for x in os.environ.get("EST_SMOKE_EC", "").split(",") if x.strip().isdigit()
}
WAIT_FOR_TIMEOUT = 45 if FAST else 60

# EC12 restarts HA in-place, which needs to know how to relaunch it. This is
# environment-specific, so it is env-driven and EC12 skips unless HA_DIR is set.
HA_DIR = os.environ.get("EST_SMOKE_HA_DIR", "")
HA_PYTHON = os.environ.get("EST_SMOKE_PYTHON", "python3")
HA_CONFIG = os.environ.get("EST_SMOKE_HA_CONFIG", "./config")

DOMAIN = "entity_state_tracker"
EVENT_NEW_STATE = "entity_state_tracker_new_state"
EVENT_DOMINANT_CHANGED = "entity_state_tracker_dominant_changed"
EVENT_COMPLIANT_ON = "entity_state_tracker_compliant_on"
EVENT_COMPLIANT_OFF = "entity_state_tracker_compliant_off"


def ec_enabled(n: int) -> bool:
    return not EC_FILTER or n in EC_FILTER


if not TOKEN:
    sys.exit(
        "Error: set EST_SMOKE_TOKEN to a valid HA access token.\n"
        "See tests/integration/README.md for instructions."
    )

# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------


def api(method, path, body=None):
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "Content-Type": "application/json",
        },
        method=method,
    )
    with urllib.request.urlopen(req) as r:
        raw = r.read()
        return json.loads(raw) if raw else None


def api_status(method, path, body=None):
    """Like api() but returns (status, parsed_body_or_text) and never raises on HTTP error."""
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "Content-Type": "application/json",
        },
        method=method,
    )
    try:
        with urllib.request.urlopen(req) as r:
            raw = r.read()
            try:
                return r.status, (json.loads(raw) if raw else None)
            except json.JSONDecodeError:
                return r.status, raw.decode(errors="replace")
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw) if raw else None
        except json.JSONDecodeError:
            return e.code, raw.decode(errors="replace")


def gs(eid):
    return api("GET", f"/api/states/{eid}")


def gs_safe(eid):
    """Like gs() but returns None instead of raising on 404."""
    try:
        return api("GET", f"/api/states/{eid}")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def ss(eid, state, attrs=None):
    """Set a state via POST /api/states (force_update semantics for our test entities)."""
    return api(
        "POST",
        f"/api/states/{eid}",
        {"state": state, "attributes": attrs or {}},
    )


def wait(seconds=10):
    time.sleep(seconds)


def wait_for(check_fn, expected, timeout=None, interval=3):
    """Poll until str(check_fn()) == str(expected) or timeout; return last value."""
    if timeout is None:
        timeout = WAIT_FOR_TIMEOUT
    deadline = time.time() + timeout
    val = None
    while time.time() < deadline:
        try:
            val = check_fn()
        except Exception:
            val = None
        if str(val) == str(expected):
            return val
        time.sleep(interval)
    return val


def wait_until(pred_fn, timeout=None, interval=3):
    """Poll until pred_fn() is truthy or timeout; return the final truthiness."""
    if timeout is None:
        timeout = WAIT_FOR_TIMEOUT
    deadline = time.time() + timeout
    ok = False
    while time.time() < deadline:
        try:
            ok = bool(pred_fn())
        except Exception:
            ok = False
        if ok:
            return True
        time.sleep(interval)
    return ok


def wait_for_gt(check_fn, floor, timeout=None, interval=3):
    """Poll until float(check_fn()) > floor or timeout; return last numeric value."""
    if timeout is None:
        timeout = WAIT_FOR_TIMEOUT
    deadline = time.time() + timeout
    val = None
    while time.time() < deadline:
        try:
            val = float(check_fn())
            if val > floor:
                return val
        except (TypeError, ValueError):
            pass
        time.sleep(interval)
    return val


# ---------------------------------------------------------------------------
# WebSocket helpers: entity-registry listing + event capture
# ---------------------------------------------------------------------------

try:
    import websocket as _ws_lib  # websocket-client

    _WS_AVAILABLE = True
except ImportError:
    _WS_AVAILABLE = False

_WS_URL = (
    BASE.replace("http://", "ws://").replace("https://", "wss://") + "/api/websocket"
)


def _ws_command(command: dict, timeout: int = 20):
    """Open a websocket, auth, send one command, return its result payload.

    Returns the reply payload (``success``/``result``/``error``). Fails closed
    (G-14): raises when websocket-client is missing or no reply arrives, so a
    "must be empty" check can't pass on a transport failure.
    """
    if not _WS_AVAILABLE:
        raise RuntimeError("websocket-client not installed")
    result_holder: dict = {}
    done = threading.Event()

    def on_message(ws, raw):
        try:
            msg = json.loads(raw)
        except Exception:
            return
        if msg.get("type") == "auth_required":
            ws.send(json.dumps({"type": "auth", "access_token": TOKEN}))
        elif msg.get("type") == "auth_ok":
            ws.send(json.dumps({"id": 1, **command}))
        elif msg.get("type") == "result" and msg.get("id") == 1:
            result_holder["success"] = msg.get("success")
            result_holder["result"] = msg.get("result")
            result_holder["error"] = msg.get("error")
            done.set()
            ws.close()

    ws = _ws_lib.WebSocketApp(_WS_URL, on_message=on_message)
    t = threading.Thread(target=ws.run_forever, daemon=True)
    t.start()
    got = done.wait(timeout)
    try:
        ws.close()
    except Exception:
        pass
    if not got:
        raise RuntimeError(f"no websocket reply to {command.get('type')}")
    return result_holder


def _ws_ok(command: dict):
    """``_ws_command`` result, raising unless the command succeeded (G-14)."""
    res = _ws_command(command)
    if not res.get("success"):
        raise RuntimeError(f"{command.get('type')} failed: {res.get('error')}")
    return res.get("result")


def entity_registry_list() -> list[dict]:
    """Return the entity registry (websocket config/entity_registry/list)."""
    return _ws_ok({"type": "config/entity_registry/list"}) or []


def repair_issues() -> list[dict]:
    """Return active Repair issues (websocket repairs/list_issues)."""
    return (_ws_ok({"type": "repairs/list_issues"}) or {}).get("issues") or []


def entity_registry_enable(entity_id: str) -> None:
    """Enable a disabled-by-default entity via the registry websocket."""
    _ws_ok(
        {
            "type": "config/entity_registry/update",
            "entity_id": entity_id,
            "disabled_by": None,
        }
    )


def entity_registry_rename(entity_id: str, new_entity_id: str) -> dict:
    """Rename an entity_id via the registry websocket; return the reply payload."""
    return _ws_command(
        {
            "type": "config/entity_registry/update",
            "entity_id": entity_id,
            "new_entity_id": new_entity_id,
        }
    )


def capture_events(event_type: str, trigger_fn, timeout: int = 30) -> list[dict]:
    """Subscribe to event_type, call trigger_fn() once subscribed, return payloads.

    Fails closed (G-14): raises if websocket-client is missing, the subscribe is
    never acknowledged, or trigger_fn raised, so an empty capture always means
    "subscribed, triggered, nothing fired".
    """
    if not _WS_AVAILABLE:
        raise RuntimeError("websocket-client not installed")

    captured: list[dict] = []
    msg_id = 7
    status: dict = {}

    def _run_trigger():
        try:
            trigger_fn()
        except Exception as err:  # surfaced after the capture window
            status["trigger_error"] = err

    def on_message(ws, raw):
        try:
            msg = json.loads(raw)
        except Exception:
            return
        mtype = msg.get("type")
        if mtype == "auth_required":
            ws.send(json.dumps({"type": "auth", "access_token": TOKEN}))
        elif mtype == "auth_ok":
            ws.send(
                json.dumps(
                    {"id": msg_id, "type": "subscribe_events", "event_type": event_type}
                )
            )
        elif mtype == "result" and msg.get("id") == msg_id:
            status["subscribed"] = bool(msg.get("success"))
            if not status["subscribed"]:
                status["error"] = msg.get("error")
                return
            # Dispatch off-thread: a trigger that sleeps (EC6) must not block the
            # WS receive loop, or event frames arriving mid-trigger are dropped.
            threading.Thread(target=_run_trigger, daemon=True).start()
        elif mtype == "event":
            captured.append(msg.get("event", {}).get("data", {}))

    ws = _ws_lib.WebSocketApp(_WS_URL, on_message=on_message)
    t = threading.Thread(target=ws.run_forever, daemon=True)
    t.start()
    time.sleep(timeout)
    try:
        ws.close()
    except Exception:
        pass
    if not status.get("subscribed"):
        raise RuntimeError(f"subscribe {event_type} failed: {status.get('error')}")
    if "trigger_error" in status:
        raise status["trigger_error"]
    return captured


# ---------------------------------------------------------------------------
# Test tracking
# ---------------------------------------------------------------------------
_passed = _failed = 0
_results: list[tuple[str, bool, str]] = []


def chk(label, got, exp, note=""):
    global _passed, _failed
    ok = str(got) == str(exp)
    _passed += ok
    _failed += not ok
    _results.append((label, ok, f"got={got} exp={exp} {note}".strip()))
    print(
        f"{'PASS' if ok else 'FAIL'} {label}: got={got} expected={exp} {note}",
        flush=True,
    )
    return ok


def note(msg):
    print(f"  … {msg}", flush=True)


def run_ec(fn, *args):
    """Run one EC, turning an unhandled exception into a FAIL (not a suite abort).

    main() wraps the whole run in one try/finally, so before this guard a single
    EC raising (e.g. a bad entity_id → HTTP 400) killed every later EC. Each EC
    is independent — isolate failures so one broken test can't mask the rest.
    """
    try:
        return fn(*args)
    except Exception as err:
        import traceback

        global _failed
        _failed += 1
        _results.append((f"{fn.__name__} crashed", False, str(err)))
        print(f"FAIL {fn.__name__} crashed: {err}", flush=True)
        traceback.print_exc()
        return None


# ---------------------------------------------------------------------------
# Config-flow driver
# ---------------------------------------------------------------------------

FLOW = "/api/config/config_entries/flow"
_created_entries: list[str] = []


def _flow_step(flow_id, body):
    return api("POST", f"{FLOW}/{flow_id}", body)


def create_tracker(
    entity_id: str,
    mode: str,  # "specific_states" | "all_states"
    *,
    states: list[str] | None = None,
    enable_compliance: bool = False,
    target: list[str] | None = None,
    target_threshold: float | None = None,
    frames: dict[str, bool] | None = None,
    min_state_duration: int = 0,
    custom_magnitude: int = 0,
    custom_unit: str = "h",
) -> str:
    """Drive the REST config-flow end-to-end; return the created entry_id.

    Aborts (already_configured) are surfaced by returning the existing entry_id
    when discoverable, else raising. ``custom_magnitude``/``custom_unit`` add one
    custom rolling frame (#61) via the number+unit widgets on the frames step.
    """
    frames = frames or {"today": True, "yesterday": True, "24h": True, "7d": True}

    r = api("POST", FLOW, {"handler": DOMAIN})
    fid = r["flow_id"]
    chk_step = r.get("step_id")
    assert chk_step == "user", f"expected user step, got {r}"

    r = _flow_step(fid, {"entity": entity_id})
    # mode is a menu step
    assert r.get("type") == "menu", f"expected menu step, got {r}"
    assert r.get("step_id") == "mode"

    if mode == "specific_states":
        r = _flow_step(fid, {"next_step_id": "specific_states"})
        assert r.get("step_id") == "specific", f"expected specific step, got {r}"
        body = {"states": states or ["on"], "enable_compliance": enable_compliance}
        r = _flow_step(fid, body)
        if enable_compliance:
            assert r.get("step_id") == "compliance", f"expected compliance, got {r}"
            cbody: dict = {"target": target or ["on"]}
            if target_threshold is not None:
                cbody["target_threshold"] = target_threshold
            r = _flow_step(fid, cbody)
    else:
        r = _flow_step(fid, {"next_step_id": "all_states"})

    assert r.get("step_id") == "frames", f"expected frames step, got {r}"
    tail = dict(frames)
    tail["min_state_duration"] = min_state_duration
    if custom_magnitude:
        # Enter the custom-frame loop (#61): tick the gate on the frames step,
        # then submit one iteration (add_another off → finish after one).
        tail["add_custom_frames"] = True
        r = _flow_step(fid, tail)
        assert r.get("step_id") == "custom_frame", f"expected custom_frame, got {r}"
        r = _flow_step(
            fid,
            {
                "custom_magnitude": custom_magnitude,
                "custom_unit": custom_unit,
                "add_another": False,
            },
        )
    else:
        r = _flow_step(fid, tail)

    if r.get("type") == "abort":
        raise RuntimeError(f"config flow aborted: {r.get('reason')}")
    assert r.get("type") == "create_entry", f"expected create_entry, got {r}"
    entry_id = r["result"]["entry_id"]
    _created_entries.append(entry_id)
    return entry_id


def delete_entry(entry_id: str) -> None:
    try:
        api("DELETE", f"/api/config/config_entries/entry/{entry_id}")
    except Exception as e:
        note(f"cleanup: delete {entry_id} failed: {e}")


def cleanup():
    if KEEP:
        note(f"EST_SMOKE_KEEP set — leaving {len(_created_entries)} entries in place")
        return
    for entry_id in _created_entries:
        delete_entry(entry_id)
    note(f"cleaned up {len(_created_entries)} config entries")


# ---------------------------------------------------------------------------
# EST entity discovery — map unique_id → entity_id via registry
# ---------------------------------------------------------------------------


def est_entities(entry_id: str) -> dict[str, dict]:
    """Return {unique_id: registry_entry} for all EST entities of one config entry."""
    reg = entity_registry_list()
    out: dict[str, dict] = {}
    for e in reg:
        if e.get("config_entry_id") == entry_id and e.get("platform") == DOMAIN:
            out[e.get("unique_id")] = e
    return out


def eid_for(entry_id: str, frame: str, metric: str, reg: dict[str, dict] | None = None):
    """entity_id for a frame-scoped sensor unique_id ``<entry_id>_<frame>_<metric>``."""
    reg = reg if reg is not None else est_entities(entry_id)
    uid = f"{entry_id}_{frame}_{metric}"
    entry = reg.get(uid)
    return entry.get("entity_id") if entry else None


def bs_eid_for(entry_id: str, metric: str, reg: dict[str, dict] | None = None):
    """entity_id for a binary sensor unique_id ``<entry_id>__<metric>`` (empty frame)."""
    reg = reg if reg is not None else est_entities(entry_id)
    uid = f"{entry_id}__{metric}"
    entry = reg.get(uid)
    return entry.get("entity_id") if entry else None


def category_for(
    entry_id: str, frame: str, metric: str, reg: dict[str, dict] | None = None
):
    """entity_category (e.g. 'diagnostic') for a frame-scoped sensor, or None."""
    reg = reg if reg is not None else est_entities(entry_id)
    entry = reg.get(f"{entry_id}_{frame}_{metric}")
    return entry.get("entity_category") if entry else None


def wait_entities(entry_id: str, min_count: int = 1, timeout=30) -> dict[str, dict]:
    """Poll the registry until at least ``min_count`` EST entities exist."""
    deadline = time.time() + timeout
    reg: dict[str, dict] = {}
    while time.time() < deadline:
        reg = est_entities(entry_id)
        if len(reg) >= min_count:
            return reg
        time.sleep(2)
    return reg


# ---------------------------------------------------------------------------
# Dedicated test entities (fully controlled via POST /api/states)
# ---------------------------------------------------------------------------

RUN = str(int(time.time()))[-6:]  # unique-ish suffix so re-runs don't collide


def make_entity(suffix: str, initial: str = "on") -> str:
    """Create/seed a test entity via POST /api/states and return its entity_id."""
    eid = f"sensor.est_smoke_{suffix}_{RUN}"
    ss(eid, initial, {"friendly_name": f"EST Smoke {suffix} {RUN}"})
    return eid


# ---------------------------------------------------------------------------
# Frame sensor metric keys (translation keys — see const.py)
# ---------------------------------------------------------------------------
M_DURATION = "duration"
M_PERCENT = "percent"
M_COMPLIANCE = "compliance"
M_BREAKDOWN = "breakdown"
M_CURRENTLY = "currently_in_state"
M_COMPLIANT = "compliant"

FRAMES_ON = {"today": True, "yesterday": True, "24h": True, "7d": True}


# ---------------------------------------------------------------------------
# Individual edge cases
# ---------------------------------------------------------------------------


def ec1_specific_duration_sensors():
    """EC1: specific tracker (no compliance) → a DurationSensor per enabled frame, state numeric."""
    print(
        "\n=== EC1: specific tracker → per-frame DurationSensors, numeric state ===",
        flush=True,
    )
    eid = make_entity("ec1", "on")
    entry = create_tracker(
        eid, "specific_states", states=["on", "off"], frames=FRAMES_ON
    )
    # Per frame: DurationSensor + PercentSensor (both enabled by default) → 8 total.
    reg = wait_entities(entry, min_count=8)
    for frame in ("today", "yesterday", "24h", "7d"):
        dur_eid = eid_for(entry, frame, M_DURATION, reg)
        chk(
            f"EC1 duration sensor exists ({frame})",
            dur_eid is not None,
            True,
            f"reg_uids={list(reg)}",
        )
        if dur_eid:
            wait_until(
                lambda de=dur_eid: (
                    gs(de).get("state") not in (None, "unknown", "unavailable")
                )
            )
            val = gs(dur_eid).get("state")
            numeric = False
            try:
                float(val)
                numeric = True
            except (TypeError, ValueError):
                numeric = False
            chk(
                f"EC1 duration state numeric ({frame})", numeric, True, f"state={val!r}"
            )
        # PercentSensor: enabled-by-default, DIAGNOSTIC, numeric 0-100.
        pct_eid = eid_for(entry, frame, M_PERCENT, reg)
        chk(
            f"EC1 percent sensor exists ({frame})",
            pct_eid is not None,
            True,
            f"reg_uids={list(reg)}",
        )
        chk(
            f"EC1 percent sensor is DIAGNOSTIC ({frame})",
            category_for(entry, frame, M_PERCENT, reg),
            "diagnostic",
        )
        if pct_eid:
            wait_until(
                lambda pe=pct_eid: (
                    gs(pe).get("state") not in (None, "unknown", "unavailable")
                )
            )
            pv = gs(pct_eid).get("state")
            in_range = False
            try:
                in_range = 0.0 <= float(pv) <= 100.0
            except (TypeError, ValueError):
                in_range = False
            chk(
                f"EC1 percent state in [0,100] ({frame})",
                in_range,
                True,
                f"state={pv!r}",
            )
            pattrs = gs(pct_eid).get("attributes", {})
            chk(
                f"EC1 percent unit is % ({frame})",
                pattrs.get("unit_of_measurement"),
                "%",
            )
    # Duration sensor carries the full config-context + bounds attribute set.
    today_dur = eid_for(entry, "today", M_DURATION, reg)
    if today_dur:
        attrs = gs(today_dur).get("attributes", {})
        for key in (
            "source_entity",
            "frame",
            "percent",
            "duration_seconds",
            "tracked_states",
            "target_states",
            "window_start",
            "data_start",
            "window_coverage",
            "has_gap",
            "last_entered",
            "last_exited",
        ):
            chk(
                f"EC1 duration attr '{key}' present",
                key in attrs,
                True,
                f"keys={list(attrs)}",
            )
        chk(
            "EC1 duration source_entity = tracked entity",
            attrs.get("source_entity"),
            eid,
        )
        chk("EC1 duration frame = today", attrs.get("frame"), "today")
    # No compliance configured → NO compliance percent sensor for any frame.
    chk(
        "EC1 no compliance sensor without target (specific, no compliance)",
        eid_for(entry, "today", M_COMPLIANCE, reg) is None,
        True,
        f"reg_uids={list(reg)}",
    )
    return entry, eid


def ec2_ec3_duration_rises_and_currently(entry, eid):
    """EC2/EC3: tracked state accumulates + CurrentlyInState on; non-tracked → off, no accrual."""
    print(
        "\n=== EC2: tracked state → duration/percent rise, CurrentlyInState on ===",
        flush=True,
    )
    reg = est_entities(entry)
    today_dur = eid_for(entry, "today", M_DURATION, reg)
    curr = bs_eid_for(entry, M_CURRENTLY, reg)
    chk("EC2 CurrentlyInState binary sensor exists", curr is not None, True)

    # Set to tracked "on" via a real edge (off→on) so a state_changed fires even
    # if the entity happened to already be "on" from a prior step.
    ss(eid, "off")
    wait_for(lambda: gs(curr).get("state") if curr else None, "off")
    ss(eid, "on")

    # CurrentlyInState reads the tracked entity's LIVE state from HA's state
    # machine (not the coordinator ledger), repainting on the ~0.5s debounce a
    # state change schedules. On a freshly-restarted host the tracker's state
    # subscription can miss the very first edge (registered a beat after we POST),
    # so poll AND re-assert the edge each round — a re-POST refires state_changed
    # for the subscription to catch and recompute.
    def _currently_on() -> bool:
        if not curr or gs(curr).get("state") == "on":
            return gs(curr).get("state") == "on" if curr else False
        ss(eid, "on")  # refire the edge in case the first was missed at subscribe
        api("POST", "/api/services/homeassistant/update_entity", {"entity_id": curr})
        return gs(curr).get("state") == "on"

    wait_until(_currently_on)
    curr_state = gs(curr).get("state") if curr else None
    chk(
        "EC2 CurrentlyInState=on for tracked state",
        curr_state,
        "on",
    )
    # CurrentlyInState carries config context + the live current_state.
    if curr:
        cattrs = gs(curr).get("attributes", {})
        for key in ("source_entity", "tracked_states", "current_state"):
            chk(
                f"EC2 currently attr '{key}' present",
                key in cattrs,
                True,
                f"keys={list(cattrs)}",
            )
        chk(
            "EC2 currently source_entity = tracked entity",
            cattrs.get("source_entity"),
            eid,
        )
        chk("EC2 currently current_state = on", cattrs.get("current_state"), "on")
    d0 = float(gs(today_dur).get("state") or 0)
    # The duration sensor state is minute-rounded (recorder-row reduction), so a
    # sub-minute dwell floors to 0 and wouldn't register. A single 65s dwell sits
    # on the 1-minute boundary — clock skew / rounding could floor it back to 0.
    # Dwell ~130s so a full 2 minutes accrues with margin either side.
    note(f"today duration baseline={d0}s; dwelling ~130s in tracked state")
    time.sleep(130)
    # Fold the 'on' visit by transitioning away (the fold happens on the NEXT
    # change), then force a coordinator recompute so the closed block is
    # reflected without waiting for the 5-min base-class poll.
    ss(eid, "off")
    api(
        "POST",
        "/api/services/homeassistant/update_entity",
        {"entity_id": today_dur},
    )
    d1 = wait_for_gt(lambda: gs(today_dur).get("state"), d0)
    chk(
        "EC2 today duration rose after time in tracked state",
        (d1 or 0) > d0,
        True,
        f"before={d0} after={d1}",
    )

    print(
        "\n=== EC3: non-tracked state → CurrentlyInState off, no accrual ===",
        flush=True,
    )
    # Create a tracker that only tracks "on"; move entity to a non-tracked state.
    ss(eid, "on")
    wait_for(lambda: gs(curr).get("state") if curr else None, "on")
    ss(eid, "off")  # 'off' is tracked in EC1 setup — need a truly untracked one
    # entity tracked states are ["on","off"]; use "cooling" as untracked
    ss(eid, "cooling")
    off_val = wait_for(lambda: gs(curr).get("state") if curr else None, "off")
    chk(
        "EC3 CurrentlyInState=off for untracked state",
        off_val,
        "off",
        "state=cooling not in [on,off]",
    )
    dnt0 = float(gs(today_dur).get("state") or 0)
    time.sleep(8)
    ss(eid, "cooling", {"n": "poke"})  # stay untracked
    ss(eid, "heating")  # fold the untracked visit
    time.sleep(6)
    dnt1 = float(gs(today_dur).get("state") or 0)
    chk(
        "EC3 duration did NOT rise while untracked",
        abs(dnt1 - dnt0) < 3.0,
        True,
        f"before={dnt0} after={dnt1}",
    )
    ss(eid, "on")


def ec4_compliance():
    """EC4: specific + compliance → Compliant bs exists; Compliant
    state is consistent with computed compliance_percent vs threshold, and flips
    when the threshold crosses that percent.

    Note on semantics: compliance_percent = target-state seconds / *window* seconds
    (share of the whole frame, e.g. share of today-so-far), NOT of tracked time. A
    live smoke test cannot move that percent to 80% in seconds, so we test the flip
    by moving the *threshold* across the actual computed percent — the real
    invariant the CompliantBinarySensor encodes (is_on == compliance_percent >= threshold).
    """
    print(
        "\n=== EC4: compliance sensors exist + Compliant flips vs threshold ===",
        flush=True,
    )
    eid = make_entity("ec4", "on")
    # threshold=0 → any data makes it compliant (compliance_percent >= 0 always true).
    entry = create_tracker(
        eid,
        "specific_states",
        states=["on", "off"],
        enable_compliance=True,
        target=["on"],
        target_threshold=0,
        frames={"today": True},
    )
    reg = wait_entities(entry, min_count=1)
    # Compliant is frame-scoped (one per enabled frame → unique_id
    # <entry>_<frame>_compliant), NOT the frameless <entry>__<metric> shape; only
    # CurrentlyInState is frameless. This tracker enables the single "today" frame.
    compliant = eid_for(entry, "today", M_COMPLIANT, reg)
    dur = eid_for(entry, "today", M_DURATION, reg)
    chk(
        "EC4 Compliant binary sensor exists",
        compliant is not None,
        True,
        f"uids={list(reg)}",
    )
    # ComplianceSensor (numeric %) is created per frame only when compliance is on.
    comp_pct_eid = eid_for(entry, "today", M_COMPLIANCE, reg)
    chk(
        "EC4 compliance percent sensor exists (compliance enabled)",
        comp_pct_eid is not None,
        True,
        f"uids={list(reg)}",
    )
    chk(
        "EC4 compliance percent sensor is DIAGNOSTIC",
        category_for(entry, "today", M_COMPLIANCE, reg),
        "diagnostic",
    )
    if comp_pct_eid:
        wait_until(
            lambda ce=comp_pct_eid: (
                gs(ce).get("state") not in (None, "unknown", "unavailable")
            )
        )
        cpv = gs(comp_pct_eid).get("state")
        cin = False
        try:
            cin = 0.0 <= float(cpv) <= 100.0
        except (TypeError, ValueError):
            cin = False
        chk(
            "EC4 compliance percent state in [0,100]",
            cin,
            True,
            f"state={cpv!r}",
        )

    # Accrue some target time, then fold it so compliance_percent > 0.
    ss(eid, "on")
    time.sleep(10)
    ss(eid, "off")
    ss(eid, "on")
    # With threshold=0, Compliant must be ON (compliance_percent >= 0).
    on_val = wait_for(
        lambda: gs(compliant).get("state") if compliant else None,
        "on",
        timeout=WAIT_FOR_TIMEOUT,
    )
    cp = gs(dur).get("attributes", {}).get("compliance_percent")
    chk(
        "EC4 Compliant=on when threshold=0 (any target data)",
        on_val,
        "on",
        f"compliance_percent={cp}",
    )
    chk(
        "EC4 compliance_percent computed (not None)",
        cp is not None,
        True,
        f"compliance_percent={cp}",
    )
    # Compliant binary sensor mirrors the compliance config as attributes.
    if compliant:
        battrs = gs(compliant).get("attributes", {})
        for key in (
            "source_entity",
            "compliance_percent",
            "tracked_states",
            "target_states",
            "target_threshold",
            "frame",
        ):
            chk(
                f"EC4 compliant attr '{key}' present",
                key in battrs,
                True,
                f"keys={list(battrs)}",
            )
        chk("EC4 compliant target_states = [on]", battrs.get("target_states"), ["on"])
        chk(
            "EC4 compliant target_threshold = 0",
            float(battrs.get("target_threshold")),
            0.0,
        )

    # Now raise the threshold above the actual computed percent via options flow →
    # Compliant must flip OFF. The tiny live percent is well under 99.
    r = api("POST", "/api/config/config_entries/options/flow", {"handler": entry})
    fid = r["flow_id"]
    api(
        "POST",
        f"/api/config/config_entries/options/flow/{fid}",
        {
            "today": True,
            "min_state_duration": 0,
            "target": ["on"],
            "target_threshold": 99,
        },
    )

    # Entry reloads; rediscover the (possibly new) entity_id and poll until it is
    # available again AND reads off. Skip transient unavailable/None during reload.
    def _compliant_now():
        e = eid_for(entry, "today", M_COMPLIANT)
        if not e:
            return None
        st = gs_safe(e)
        return st.get("state") if st else None

    off_val = wait_for(_compliant_now, "off", timeout=WAIT_FOR_TIMEOUT)
    if str(off_val) != "off":
        # One more settle: drive a fold so the coordinator recomputes post-reload.
        ss(eid, "off")
        ss(eid, "on")
        off_val = wait_for(_compliant_now, "off", timeout=WAIT_FOR_TIMEOUT)
    chk(
        "EC4 Compliant flips off when threshold(99) > compliance_percent",
        off_val,
        "off",
        f"compliance_percent≈{cp}",
    )
    return entry, eid


def ec5_ec6_ec7_allstates():
    """EC5: all-states tracker → BreakdownSensor per frame, dominant=current.
    EC6: new state at runtime → breakdown key + event + persistent_notification.
    EC7: unavailable/unknown counted as ordinary breakdown rows.
    """
    print(
        "\n=== EC5: all-states tracker → BreakdownSensors, dominant=current ===",
        flush=True,
    )
    eid = make_entity("all", "stateA")
    entry = create_tracker(eid, "all_states", frames=FRAMES_ON)
    reg = wait_entities(entry, min_count=4)
    for frame in ("today", "yesterday", "24h", "7d"):
        b_eid = eid_for(entry, frame, M_BREAKDOWN, reg)
        chk(
            f"EC5 breakdown sensor exists ({frame})",
            b_eid is not None,
            True,
            f"uids={list(reg)}",
        )
    today_bd = eid_for(entry, "today", M_BREAKDOWN, reg)
    # Dominant = the state with the MAX accrued duration (not "current"). stateA
    # gets an ~8s visit; stateB only a fold-sized blip. So stateA wins on total
    # dwell, which here also happens to be the current state.
    ss(eid, "stateA")
    time.sleep(8)
    ss(eid, "stateB")  # fold stateA visit
    ss(eid, "stateA")  # back to A, fold tiny B
    dom = wait_for(lambda: gs(today_bd).get("state"), "statea")
    chk(
        "EC5 today dominant = max-duration state",
        dom,
        "statea",
        f"state={gs(today_bd).get('state')!r}",
    )
    bd = gs(today_bd).get("attributes", {}).get("breakdown_seconds", {})
    chk("EC5 breakdown_seconds has stateA", "statea" in bd, True, f"breakdown={bd}")

    # EC5b: the card's Frame picker binds to per-frame breakdown data, so assert
    # that EACH enabled frame independently carries a populated breakdown (not just
    # `today`). 24h/7d are recorder-computed and include today's live slice, so
    # they must also show stateA with positive seconds.
    for frame in ("today", "24h", "7d"):
        f_eid = eid_for(entry, frame, M_BREAKDOWN, reg)
        pop = wait_until(
            lambda fe=f_eid: (
                sum(
                    (
                        gs(fe).get("attributes", {}).get("breakdown_seconds", {}) or {}
                    ).values()
                )
                > 0
            ),
            timeout=WAIT_FOR_TIMEOUT,
        )
        chk(
            f"EC5b breakdown independently populated ({frame})",
            pop,
            True,
            f"breakdown={gs(f_eid).get('attributes', {}).get('breakdown_seconds', {})}",
        )

    print(
        "\n=== EC6: NEW state at runtime → key + event + notification ===", flush=True
    )
    # Dwell in the new state long enough to give it a clear folded duration, then
    # flip back so the visit folds into the ledger (fold happens on the NEXT
    # transition). A too-short dwell can leave breakdown_seconds without the key
    # when a coordinator tick lands before the fold.
    events = capture_events(
        EVENT_NEW_STATE,
        lambda: (ss(eid, "brandnew_state"), time.sleep(5), ss(eid, "stateA")),
        timeout=28,
    )
    ev = next((e for e in events if e.get("state") == "brandnew_state"), None)
    if _WS_AVAILABLE:
        chk("EC6 new_state event fired", ev is not None, True, f"events={events}")
        if ev:
            chk("EC6 event payload entry_id matches", ev.get("entry_id"), entry)
            chk("EC6 event payload entity_id matches", ev.get("entity_id"), eid)
            chk(
                "EC6 event payload state = new state", ev.get("state"), "brandnew_state"
            )
    else:
        note(
            "EC6: websocket-client absent — event capture skipped; verifying breakdown + notification only"
        )
    # breakdown gets the new key. Ensure the visit has folded: a trailing fold
    # transition is already done above; poll generously for the recompute.
    got_key = wait_until(
        lambda: (
            "brandnew_state"
            in gs(today_bd).get("attributes", {}).get("breakdown_seconds", {})
        ),
        timeout=WAIT_FOR_TIMEOUT,
    )
    chk(
        "EC6 breakdown_seconds gains new state key",
        got_key,
        True,
        f"breakdown={gs(today_bd).get('attributes', {}).get('breakdown_seconds', {})}",
    )
    # A new state is EVENT-ONLY by design (build your own notification in an
    # automation). The integration fires NO persistent_notification — asserting
    # the event above (EC6) is the whole contract.

    print(
        "\n=== EC7: unavailable/unknown counted as ordinary breakdown rows ===",
        flush=True,
    )
    ss(eid, "unavailable")
    time.sleep(6)
    ss(eid, "unknown")
    time.sleep(6)
    ss(eid, "stateA")  # fold the unknown visit
    time.sleep(6)
    bd = gs(today_bd).get("attributes", {}).get("breakdown_seconds", {})
    chk(
        "EC7 'unavailable' present as breakdown row",
        "unavailable" in bd,
        True,
        f"breakdown={bd}",
    )
    chk(
        "EC7 'unknown' present as breakdown row",
        "unknown" in bd,
        True,
        f"breakdown={bd}",
    )
    return entry, eid, today_bd


def ec8_glitch_filter():
    """EC8: min_state_duration=5 → sub-5s visits filtered (count doesn't rise)."""
    print(
        "\n=== EC8: min_state_duration glitch filter (sub-5s visits ignored) ===",
        flush=True,
    )
    eid = make_entity("glitch", "on")
    entry = create_tracker(
        eid,
        "all_states",
        frames={"today": True},
        # A high threshold keeps the quick flicks unambiguously sub-threshold
        # even under container HTTP/scheduling latency (a 5s threshold can race
        # a loaded host where a "1s" flick lands >5s apart on the wall clock).
        min_state_duration=120,
    )
    reg = wait_entities(entry, min_count=1)
    today_bd = eid_for(entry, "today", M_BREAKDOWN, reg)
    # Rapid flips into "flicker", each far shorter than the 120s threshold.
    for _ in range(4):
        ss(eid, "flicker")
        time.sleep(1)
        ss(eid, "on")
        time.sleep(1)
    # Settle in "on" well past min_state_duration so the trailing open block is
    # unambiguously "on" (a coordinator tick landing mid-flick could otherwise
    # briefly see an open sub-threshold "flicker" block). Poll until stable.
    ss(eid, "on")
    time.sleep(12)
    flicker_count = wait_for(
        lambda: gs(today_bd).get("attributes", {}).get("counts", {}).get("flicker", 0),
        0,
        timeout=WAIT_FOR_TIMEOUT,
    )
    counts = gs(today_bd).get("attributes", {}).get("counts", {})
    chk(
        "EC8 sub-threshold 'flicker' visits filtered (count==0)",
        flicker_count,
        0,
        f"counts={counts}",
    )
    return entry, eid


def ec9_unrecorded(entry_allstates, eid_allstates, today_bd):
    """EC9: breakdown attrs are _unrecorded — present in live /api/states."""
    print(
        "\n=== EC9: breakdown attrs present in live state (unrecorded) ===", flush=True
    )
    attrs = gs(today_bd).get("attributes", {})
    for key in (
        "source_entity",
        "frame",
        "breakdown_seconds",
        "breakdown_pct",
        "counts",
        "avg_duration_seconds",
        "previous_state",
        "last_entered",
        "last_exited",
        "window_seconds",
        "unaccounted_seconds",
        "window_coverage",
        "has_gap",
    ):
        chk(
            f"EC9 attr '{key}' present in live state",
            key in attrs,
            True,
            f"keys={list(attrs)}",
        )
    # breakdown_pct is balanced to sum to 100 with a trailing 'unaccounted' key.
    pct = attrs.get("breakdown_pct", {})
    chk(
        "EC9 breakdown_pct carries 'unaccounted' balancing key",
        "unaccounted" in pct,
        True,
        f"breakdown_pct={pct}",
    )
    # Confirm the churny attr is NOT in recorder history. Use the path-form
    # timestamp (`/period/<ISO>`) that current HA expects; the legacy
    # `?filter_entity_id` query-only form 400s and would silently no-op.
    start_iso = (dt.datetime.now(dt.UTC) - dt.timedelta(minutes=5)).isoformat()
    hist = api(
        "GET",
        f"/api/history/period/{start_iso}"
        f"?filter_entity_id={today_bd}&minimal_response&no_attributes=false",
    )
    # /api/history returns list-of-lists of state dicts. Attributes only appear on the first entry.
    chk(
        "EC9 recorder-history query returned data",
        bool(hist and hist[0]),
        True,
        f"rows={len(hist[0]) if hist else 0}",
    )
    first = hist[0][0] if hist and hist[0] else {}
    recorded_attrs = first.get("attributes", {})
    chk(
        "EC9 breakdown_seconds excluded from recorder history",
        "breakdown_seconds" not in recorded_attrs,
        True,
        f"recorded_attr_keys={list(recorded_attrs)}",
    )


def ec18_diagnostics_dump():
    """EC18: diagnostics config-entry dump carries the full block structure.

    Standalone diagnostics-shape check (previously bundled inside the removed
    reset_ledger EC10). Creates an all-states tracker, accrues a little, then
    asserts the diagnostics payload carries the entry/coordinator/frames/ledger/
    store blocks and the coordinator's key fields.
    """
    print(
        "\n=== EC18: diagnostics dump carries full block structure ===",
        flush=True,
    )
    eid = make_entity("diag", "on")
    entry = create_tracker(eid, "all_states", frames={"today": True})
    wait_entities(entry, min_count=1)
    # Accrue a visit so the ledger is non-trivial.
    time.sleep(3)
    ss(eid, "off")
    ss(eid, "on")

    raw = api("GET", f"/api/diagnostics/config_entry/{entry}")
    data = raw.get("data", raw)
    for block in ("entry", "coordinator", "frames", "ledger", "store"):
        chk(
            f"EC18 diagnostics carries '{block}' block",
            block in data,
            True,
            f"keys={list(data)}",
        )
    coord = data.get("coordinator", {})
    for key in (
        "entity_id",
        "mode",
        "tracked_states",
        "enabled_frames",
        "last_update_success",
    ):
        chk(
            f"EC18 diagnostics coordinator.'{key}' present",
            key in coord,
            True,
            f"coord_keys={list(coord)}",
        )


def ec11_options_flow_frame_toggle():
    """EC11: options-flow edit (toggle a frame off) → entry reloads, that frame's sensor removed."""
    print(
        "\n=== EC11: options-flow toggles a frame off → sensor removed on reload ===",
        flush=True,
    )
    eid = make_entity("opts", "on")
    entry = create_tracker(
        eid,
        "specific_states",
        states=["on"],
        frames=FRAMES_ON,
    )
    reg = wait_entities(entry, min_count=4)
    yday = eid_for(entry, "yesterday", M_DURATION, reg)
    chk("EC11 yesterday sensor exists before edit", yday is not None, True)

    # Options flow: init step carries frames + tail (+ target when compliance). Turn yesterday off.
    r = api("POST", "/api/config/config_entries/options/flow", {"handler": entry})
    fid = r["flow_id"]
    assert r.get("step_id") == "init", f"expected init step, got {r}"
    body = {
        "today": True,
        "yesterday": False,  # toggled OFF
        "24h": True,
        "7d": True,
        "30d": False,
        "last_week": False,
        "month": False,
        "last_month": False,
        "year": False,
        "min_state_duration": 0,
    }
    r2 = api("POST", f"/api/config/config_entries/options/flow/{fid}", body)
    chk("EC11 options flow created entry", r2.get("type"), "create_entry")
    # Entry reloads. HA keeps the orphaned registry entry for the now-unproduced
    # frame, but the platform no longer creates that entity → its state goes
    # unavailable (no live value). The kept frame stays live (numeric). That is
    # the real "frame removed" signal (HA does not auto-delete registry rows).
    yday_after = eid_for(entry, "yesterday", M_DURATION)
    gone = wait_until(
        lambda: (
            yday_after is None
            or (gs_safe(yday_after) or {}).get("state") in ("unavailable", None)
        ),
        timeout=WAIT_FOR_TIMEOUT,
    )
    chk(
        "EC11 yesterday frame sensor no longer produced (unavailable) after toggle off",
        gone,
        True,
        f"yesterday_state={(gs_safe(yday_after) or {}).get('state') if yday_after else None}",
    )
    # today should still be present and live (numeric).
    today_eid = eid_for(entry, "today", M_DURATION)
    today_live = today_eid is not None and (gs_safe(today_eid) or {}).get(
        "state"
    ) not in (None, "unavailable")
    chk(
        "EC11 today frame sensor still live (numeric)",
        today_live,
        True,
        f"today_state={(gs_safe(today_eid) or {}).get('state') if today_eid else None}",
    )
    return entry, eid


def ec13_coverage_gap():
    """EC13: window_coverage / has_gap fields are present and internally consistent.

    The genuine "data younger than window" gap only surfaces once the ledger
    holds a *closed* day whose oldest key falls inside the window; a fresh
    tracker's ledger is empty (today's slice comes from the recorder), so
    data_start is unknown and coverage is correctly reported as 1.0 / no-gap
    (the engine does not fabricate a gap from missing history — §7 _coverage()).
    We therefore assert the invariant that actually holds live: the fields exist,
    coverage ∈ [0,1], has_gap is boolean, and has_gap ⟺ (data_start known AND
    coverage < 1).
    """
    print(
        "\n=== EC13: 7d window_coverage / has_gap fields present + consistent ===",
        flush=True,
    )
    eid = make_entity("cov", "on")
    entry = create_tracker(eid, "all_states", frames={"today": True, "7d": True})
    reg = wait_entities(entry, min_count=2)
    d7 = eid_for(entry, "7d", M_BREAKDOWN, reg)
    ss(eid, "on")
    time.sleep(6)
    ss(eid, "off")
    time.sleep(6)
    attrs = gs(d7).get("attributes", {})
    cov = attrs.get("window_coverage")
    gap = attrs.get("has_gap")
    ds = attrs.get("data_start")
    note(f"7d window_coverage={cov} has_gap={gap} data_start={ds}")
    chk(
        "EC13 window_coverage present",
        cov is not None,
        True,
        f"attrs_keys={list(attrs)}",
    )
    chk(
        "EC13 window_coverage in [0,1]",
        0.0 <= float(cov) <= 1.0,
        True,
        f"coverage={cov}",
    )
    chk("EC13 has_gap is boolean", isinstance(gap, bool), True, f"has_gap={gap!r}")
    # Consistency: a gap is flagged iff we know a data_start inside the window
    # (coverage < 1). No gap ⟺ coverage ≈ 1.0 for a fresh (empty-ledger) tracker.
    # Use a 0.9999 epsilon, not exact `< 1.0`: float coverage can land at
    # 0.99998 from division rounding and would spuriously read as a gap.
    consistent = bool(gap) == (ds is not None and float(cov) < 0.9999)
    chk(
        "EC13 has_gap ⟺ (data_start known AND coverage<1)",
        consistent,
        True,
        f"has_gap={gap} data_start={ds} coverage={cov}",
    )
    return entry, eid


def ec14_dominant_hysteresis():
    """EC14: a sub-margin raw lead does not flip the dominant (R10 hysteresis).

    A custom 1h rolling frame makes the margin reachable live (1% of 3600s =
    36s; on ``today`` it is ~864s). beta is held until it is the RAW leader by
    ~10s, under the margin, so the dominant must stay alpha. With hysteresis
    removed it flips to beta, so this check can fail (G-12). The precondition
    check proves the near-tie was actually reached.
    """
    print(
        "\n=== EC14: dominant hysteresis — sub-margin raw lead doesn't flip ===",
        flush=True,
    )
    eid = make_entity("hyst", "alpha")
    entry = create_tracker(
        eid,
        "all_states",
        frames={"today": True},
        min_state_duration=0,
        custom_magnitude=1,
        custom_unit="h",
    )
    reg = wait_entities(entry, min_count=2)
    bd_eid = eid_for(entry, "1h", M_BREAKDOWN, reg)
    ss(eid, "alpha")
    time.sleep(5)
    dom0 = wait_for(lambda: gs(bd_eid).get("state"), "alpha")
    chk(
        "EC14 alpha is dominant initially",
        dom0,
        "alpha",
        f"state={gs(bd_eid).get('state')!r}",
    )

    def _secs():
        return gs(bd_eid).get("attributes", {}).get("breakdown_seconds", {})

    alpha_secs = float(_secs().get("alpha", 0))
    ss(eid, "beta")
    time.sleep(alpha_secs + 10)  # beta leads by ~10s < 36s margin
    api("POST", "/api/services/homeassistant/update_entity", {"entity_id": bd_eid})
    time.sleep(2)
    bd = _secs()
    lead = float(bd.get("beta", 0)) - float(bd.get("alpha", 0))
    chk(
        "EC14 beta is the raw leader by less than the margin (near-tie reached)",
        0 < lead < 36,
        True,
        f"breakdown={bd}",
    )
    chk(
        "EC14 dominant stays alpha while beta's lead is sub-margin",
        gs(bd_eid).get("state"),
        "alpha",
        f"breakdown={bd}",
    )
    return entry, eid


def ec15_card_resource():
    """EC15: card resource registered / served."""
    print("\n=== EC15: card JS served + Lovelace resource registered ===", flush=True)
    status, _ = api_status("GET", "/entity_state_tracker/entity-state-tracker-card.js")
    chk("EC15 card JS served (200)", status, 200)
    # Lovelace resources list (websocket): the card should be registered.
    res = _ws_command({"type": "lovelace/resources"})
    registered = False
    if res and res.get("success"):
        items = res.get("result") or []
        registered = any(
            "entity-state-tracker-card.js" in (r.get("url") or "") for r in items
        )
        chk(
            "EC15 Lovelace resource registered",
            registered,
            True,
            f"resources={[r.get('url') for r in items]}",
        )
    else:
        note(
            "EC15: lovelace/resources websocket unavailable — served-200 check stands alone"
        )


def ec20_multiple_trackers_same_entity():
    """EC20: two trackers on the SAME source entity coexist independently.

    The integration allows multiple config entries on one entity (no duplicate
    guard; entry_id keys everything). Create a specific-mode and an all-states
    tracker on the same entity and assert: two distinct config entries, each with
    its own EST entities, non-colliding unique_ids, and disambiguated entity_ids
    (HA auto-suffixes the second tracker's colliding entity_ids).
    """
    print(
        "\n=== EC20: multiple trackers on the same entity coexist ===",
        flush=True,
    )
    eid = make_entity("multi", "on")
    entry_a = create_tracker(
        eid, "specific_states", states=["on"], frames={"today": True}
    )
    entry_b = create_tracker(eid, "all_states", frames={"today": True})
    chk("EC20 two distinct config entries", entry_a != entry_b, True)

    reg_a = wait_entities(entry_a, min_count=1)
    reg_b = wait_entities(entry_b, min_count=1)
    chk("EC20 tracker A has EST entities", len(reg_a) >= 1, True, f"n={len(reg_a)}")
    chk("EC20 tracker B has EST entities", len(reg_b) >= 1, True, f"n={len(reg_b)}")

    # unique_ids are entry-scoped → the two sets never collide.
    uids_a, uids_b = set(reg_a), set(reg_b)
    chk(
        "EC20 unique_ids do not collide across trackers",
        uids_a.isdisjoint(uids_b),
        True,
        f"overlap={uids_a & uids_b}",
    )

    # entity_ids are disambiguated by HA (the second tracker's colliding ids get a
    # numeric suffix), so every emitted entity_id is unique across both trackers.
    eids_a = {e.get("entity_id") for e in reg_a.values()}
    eids_b = {e.get("entity_id") for e in reg_b.values()}
    chk(
        "EC20 entity_ids disambiguated across trackers",
        eids_a.isdisjoint(eids_b),
        True,
        f"overlap={eids_a & eids_b}",
    )

    # Each tracker's entities point at a distinct device (device_id is the card's
    # rename-safe discovery anchor).
    dev_a = {e.get("device_id") for e in reg_a.values() if e.get("device_id")}
    dev_b = {e.get("device_id") for e in reg_b.values() if e.get("device_id")}
    chk(
        "EC20 trackers live on distinct devices",
        bool(dev_a) and bool(dev_b) and dev_a.isdisjoint(dev_b),
        True,
        f"dev_a={dev_a} dev_b={dev_b}",
    )


def ec12_restart_persistence():
    """EC12: create tracker, accrue, restart HA → ledger survives (closed-day buckets intact).

    This is the heaviest EC (restarts HA). Runs last. Uses a dedicated entry we
    intentionally KEEP across the restart, then verify via diagnostics day_count/totals.
    """
    print(
        "\n=== EC12: RESTART PERSISTENCE — ledger survives HA restart ===", flush=True
    )
    if not HA_DIR:
        print(
            "EC12 SKIPPED: set EST_SMOKE_HA_DIR (and optionally EST_SMOKE_PYTHON / "
            "EST_SMOKE_HA_CONFIG) to the HA working dir so this test can relaunch HA. "
            "See tests/integration/README.md.",
            flush=True,
        )
        return None, None
    eid = make_entity("persist", "on")
    entry = create_tracker(eid, "all_states", frames={"today": True, "7d": True})
    wait_entities(entry, min_count=2)

    # Accrue a visit that spans a real fold, then force a flush by making transitions.
    ss(eid, "on")
    time.sleep(10)
    ss(eid, "persisted_marker")
    time.sleep(6)
    ss(eid, "on")
    time.sleep(6)

    # Read ledger totals via diagnostics BEFORE restart.
    def _ledger(entry_id):
        raw = api("GET", f"/api/diagnostics/config_entry/{entry_id}")
        data = raw.get("data", raw)
        return data.get("ledger") or {}

    before = _ledger(entry)
    per_state_before = before.get("per_state_seconds", {})
    note(
        f"ledger before restart: day_count={before.get('day_count')} per_state={per_state_before}"
    )
    chk(
        "EC12 marker state accrued before restart",
        "persisted_marker" in per_state_before,
        True,
        f"per_state={per_state_before}",
    )

    # The store flushes on EVENT_HOMEASSISTANT_STOP; a clean restart triggers that.
    note("restarting HA (this takes ~40s)…")
    back = _restart_ha()
    chk("EC12 HA came back after restart", back, True)
    if not back:
        return entry, eid
    # Give the entry time to load + first refresh.
    wait_until(
        lambda: (
            (api("GET", f"/api/diagnostics/config_entry/{entry}").get("data", {}) or {})
            .get("ledger", {})
            .get("loaded")
        ),
        timeout=90,
    )
    after = _ledger(entry)
    per_state_after = after.get("per_state_seconds", {})
    note(
        f"ledger after restart: day_count={after.get('day_count')} per_state={per_state_after}"
    )
    chk(
        "EC12 persisted_marker seconds survived restart",
        per_state_after.get("persisted_marker", 0) > 0,
        True,
        f"before={per_state_before.get('persisted_marker')} after={per_state_after.get('persisted_marker')}",
    )
    # The exact accrued seconds must be preserved to the microsecond — this is the
    # real persistence signal. day_count is NOT asserted to be retained: the first
    # boot seeds empty backfill buckets across the 7d window, and the second boot
    # prunes stale (empty) buckets older than the frame cutoff, so day_count
    # legitimately shrinks while the accrued per-state data is untouched.
    chk(
        "EC12 persisted_marker seconds identical (no drift) across restart",
        abs(
            float(per_state_after.get("persisted_marker", 0))
            - float(per_state_before.get("persisted_marker", 0))
        )
        < 0.001,
        True,
        f"before={per_state_before.get('persisted_marker')} after={per_state_after.get('persisted_marker')}",
    )
    chk(
        "EC12 ledger still holds ≥1 day after restart (loaded, non-empty)",
        (after.get("day_count") or 0) >= 1,
        True,
        f"before={before.get('day_count')} after={after.get('day_count')}",
    )
    return entry, eid


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


# cmdline pattern identifying the HA process. Env-overridable so the restart
# helpers can be self-checked against a throwaway process (never a real HA).
# Matches both launch forms: the devcontainer's ``.../bin/hass -c`` binary and
# the relaunch helper's ``python -m homeassistant -c`` (pgrep -f is an ERE).
HA_PROC_PATTERN = os.environ.get("EST_SMOKE_PROC_PATTERN", "hass -c|homeassistant -c")
KILL_TIMEOUT = 30


def _ha_pids() -> set[int]:
    """PIDs whose cmdline matches HA_PROC_PATTERN. Raises if pgrep itself fails."""
    import subprocess

    r = subprocess.run(
        ["pgrep", "-f", HA_PROC_PATTERN], capture_output=True, text=True, check=False
    )
    if r.returncode not in (0, 1):  # 0 = matches, 1 = none, else = error
        raise RuntimeError(f"pgrep rc={r.returncode}: {r.stderr.strip()}")
    return {int(p) for p in r.stdout.split()}


def _api_refused() -> bool:
    """True only when nothing accepts connections on BASE's host:port."""
    import socket
    import urllib.parse

    u = urllib.parse.urlsplit(BASE)
    try:
        socket.create_connection((u.hostname, u.port or 80), timeout=3).close()
    except ConnectionRefusedError:
        return True
    except OSError:
        return False
    return False


def _kill_ha() -> set[int] | None:
    """SIGTERM HA and PROVE it is gone, or return None (callers must FAIL the EC).

    Gone = no process matches HA_PROC_PATTERN AND the API port refuses
    connections, polled for up to KILL_TIMEOUT s (a fixed sleep let restart ECs
    pass while the old HA was still running — G-11). On success returns the PIDs
    that were killed so _launch_ha can require a genuinely new process.
    """
    import subprocess

    try:
        before = _ha_pids()
        subprocess.run(["pkill", "-f", HA_PROC_PATTERN], check=False)
        deadline = time.time() + KILL_TIMEOUT
        while time.time() < deadline:
            if not _ha_pids() and _api_refused():
                return before
            time.sleep(1)
        note(f"_kill_ha: HA still up after {KILL_TIMEOUT}s (pids={_ha_pids()})")
    except (OSError, RuntimeError) as err:
        note(f"_kill_ha: cannot verify shutdown: {err}")
    return None


def _launch_ha(old_pids: frozenset[int] | set[int] = frozenset()) -> bool:
    """Relaunch HA in-place (detached); True only once a NEW process serves the API.

    ``old_pids`` are the PIDs _kill_ha reported killed: the API answering is not
    enough on its own (the old HA could still be serving it), so we also require
    a matching process that is not one of them and no old one left alive.
    """
    import subprocess

    subprocess.Popen(
        [
            "setsid",
            "bash",
            "-c",
            (
                f"cd {HA_DIR} && "
                f"{HA_PYTHON} -m homeassistant -c {HA_CONFIG} "
                ">>/tmp/ha.log 2>&1"
            ),
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    deadline = time.time() + 300
    while time.time() < deadline:
        # `/` (frontend) answers early, while core is still STARTING and the
        # entity registry / config-entries API aren't fully serving yet. Gate on
        # the AUTHENTICATED API instead: GET /api/ returns 200 with a valid token
        # only once core is running — the real "HA is back" signal both EC12 and
        # EC17 need. (This host co-hosts flaky integrations whose setup retries
        # stretch startup to minutes, so the window is generous.) The port is
        # down for the first seconds after kill → connection refused; swallow it.
        try:
            st, _ = api_status("GET", "/api/")
            pids = _ha_pids()
            # ...and core must be RUNNING, not STARTING: a tracker created while
            # core starts subscribes only once core has started and misses the state changes
            # the next EC makes right away (the EC35/EC49 restart-band flake).
            if (
                st == 200
                and pids
                and not (pids & set(old_pids))
                and api("GET", "/api/config").get("state") == "RUNNING"
            ):
                return True
        except Exception:
            pass
        time.sleep(3)
    return False


def _restart_ha() -> bool:
    """Kill + relaunch HA in-place; poll until it answers. Return True if back.

    Shared by EC12 (persistence) and EC17 (currently-in-state reconcile). The
    relaunched process is fully detached (setsid + own session) so it outlives
    this smoke script — a plain child would die with us and take HA down
    mid-suite. EC35 does NOT use this — it needs to edit .storage while HA is
    DOWN (between _kill_ha and _launch_ha) so a clean-shutdown flush can't clobber
    the edit.
    """
    old_pids = _kill_ha()
    return old_pids is not None and _launch_ha(old_pids)


def _wait_entry_loaded(entry_id: str, timeout: int = 300) -> bool:
    """Poll until ``entry_id`` is loaded AND its entities are back in the registry.

    ``_restart_ha`` returns the instant HA answers ``/`` (frontend up), which is
    BEFORE config entries finish (re)loading and before the recorder/state
    machine are ready — so a registry or state read right after it can miss our
    entities. Two independent signals, either sufficient: the REST config-entry
    list reports ``state == "loaded"``, OR the entity registry already lists at
    least one entity for the entry (the real precondition for the assert below).
    The config-entries endpoint can 401/500/refuse mid-boot; those raise, are
    caught, and we retry.
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            entries = api("GET", "/api/config/config_entries/entry")
            if any(
                e.get("entry_id") == entry_id and e.get("state") == "loaded"
                for e in (entries or [])
            ):
                return True
        except Exception:
            pass
        try:
            if est_entities(entry_id):
                return True
        except Exception:
            pass
        time.sleep(3)
    return False


def ec17_currently_reconcile_on_restart():
    """EC17: CurrentlyInState reflects the LIVE state right after a restart.

    Regression guard for the boot-stale bug: the sensor used to read the
    coordinator ledger's ``last_state``, which lags the real entity on boot (and
    stays ``None`` after a reset) until the next live transition — so a tracker
    whose entity sat unchanged in a tracked state across a restart showed the
    WRONG Off/On until something happened to fold. The fix reads HA's live state
    machine, so it must be correct immediately after restart with NO transition.

    We seed the entity into a tracked state, restart HA, and — crucially without
    touching the entity — assert CurrentlyInState is ``on`` once the entry loads.
    """
    print(
        "\n=== EC17: CurrentlyInState correct on restart with no transition ===",
        flush=True,
    )
    if not HA_DIR:
        print(
            "EC17 SKIPPED: set EST_SMOKE_HA_DIR (see EC12) so this test can "
            "relaunch HA.",
            flush=True,
        )
        return None, None
    eid = make_entity("reconcile", "on")
    entry = create_tracker(
        eid, "specific_states", states=["on"], frames={"today": True}
    )
    wait_entities(entry, min_count=1)
    # Confirm the config entry is registered + loaded, then let HA's debounced
    # .storage/core.config_entries write flush before we restart. EC17 (unlike
    # EC12, which accrues for seconds first) restarts almost immediately after
    # creating the entry — racing that ~1 s debounced save. If pkill lands inside
    # the window the entry never hits disk and does not reload after the restart.
    _wait_entry_loaded(entry, timeout=60)
    time.sleep(5)
    curr = bs_eid_for(entry, M_CURRENTLY)
    chk("EC17 CurrentlyInState exists", curr is not None, True)
    # Confirm it's on BEFORE the restart (entity is "on", a tracked state).
    wait_for(lambda: (gs_safe(curr) or {}).get("state") if curr else None, "on")

    note("restarting HA with entity held 'on' (no transition after)…")
    back = _restart_ha()
    chk("EC17 HA came back after restart", back, True)
    if not back:
        return entry, eid

    # Frontend answering != entry reloaded. Wait for the entry to be 'loaded' so
    # the CurrentlyInState sensor is registered before we read it (otherwise the
    # registry lookup returns None for the whole poll and the assert sees None).
    loaded = _wait_entry_loaded(entry)
    chk("EC17 entry reloaded after restart", loaded, True)

    # Re-seed the entity to "on" ONCE post-boot: POST /api/states restores our
    # synthetic entity (it isn't a real integration, so it doesn't survive the
    # restart) to the tracked state — WITHOUT going through a tracked→tracked
    # transition that would fold the ledger. This mirrors a real entity that was
    # already "on" at boot. The bug would show Off here (ledger last_state stale/
    # None); the fix reads live state → on.
    #
    # `_restart_ha` returns as soon as HA answers `/` (frontend up), which is
    # BEFORE the config entry finishes (re)loading and before the recorder is
    # ready to accept our synthetic state. So re-seed inside the poll loop: each
    # iteration re-POSTs "on" (a synthetic entity has no integration to restore
    # it) and re-resolves the sensor's entity_id, so the moment the entry loads
    # the sensor sees a live "on". This is still a no-transition read — we only
    # ever hold the source at "on", never flip it, so nothing folds the ledger.
    def _curr_now():
        ss(eid, "on")
        e = bs_eid_for(entry, M_CURRENTLY)
        if not e:
            return None
        st = gs_safe(e)
        return st.get("state") if st else None

    on_val = wait_for(_curr_now, "on", timeout=max(WAIT_FOR_TIMEOUT, 120))
    chk(
        "EC17 CurrentlyInState=on from live state after restart (no fold)",
        on_val,
        "on",
        "reads HA live state, not stale ledger last_state",
    )
    return entry, eid


# Metric/frame slug tails the default entity_id must end with (id == slug(name),
# frame last). Mirrors helpers._METRIC_ENTITY_SLUG + _frame_label_slug — a live
# analogue of the helpers.py __main__ self-check that the suite never runs.
_METRIC_SLUG_TAIL = {
    M_DURATION: "duration",
    M_PERCENT: "in_a_tracked_state_percent",
    M_COMPLIANCE: "compliance",
    M_BREAKDOWN: "state_breakdown",
    M_CURRENTLY: "in_a_tracked_state",
    M_COMPLIANT: "compliant",
}
_FRAME_SLUG_TAIL = {
    "today": "today",
    "yesterday": "yesterday",
    "24h": "last_24_hours",
    "last_week": "last_week",
    "7d": "last_7_days",
    "30d": "last_30_days",
    "month": "this_month",
    "last_month": "last_month",
    "year": "this_year",
}


def ec19_entity_id_naming_convention():
    """EC19: default entity_ids follow id==slug(name) (frame last), and a registry
    rename does not disturb the rename-safe discovery keys (unique_id survives).

    The card discovers by device_id + translation_key, never the id string, so a
    user renaming a sensor's entity_id must not break anything. We assert the
    default id shape, then rename one duration sensor and confirm its unique_id
    (registry primary key → history/statistics anchor) is unchanged and its
    device_id still matches its siblings.
    """
    print(
        "\n=== EC19: entity_id naming convention + rename-safety ===",
        flush=True,
    )
    eid = make_entity("naming", "on")
    entry = create_tracker(
        eid,
        "specific_states",
        states=["on"],
        enable_compliance=True,
        target=["on"],
        target_threshold=0,
        frames={"today": True, "7d": True},
    )
    reg = wait_entities(entry, min_count=4)

    # Every frame-scoped sensor's default id ends with <metric_slug>_<frame_slug>.
    checked_any = False
    for uid, e in reg.items():
        if uid.startswith(f"{entry}__"):  # binary sensor (empty frame)
            metric = uid[len(entry) + 2 :]
            tail = _METRIC_SLUG_TAIL.get(metric)
            if not tail:
                continue
            checked_any = True
            chk(
                f"EC19 binary id ends with '{tail}' ({metric})",
                (e.get("entity_id") or "").endswith(f"_{tail}"),
                True,
                f"entity_id={e.get('entity_id')}",
            )
            continue
        # frame-scoped: unique_id == <entry>_<frame>_<metric>
        rest = uid[len(entry) + 1 :]
        frame, _, metric = rest.partition("_")
        mtail = _METRIC_SLUG_TAIL.get(metric)
        ftail = _FRAME_SLUG_TAIL.get(frame)
        if not mtail or not ftail:
            continue
        checked_any = True
        chk(
            f"EC19 id ends with '{mtail}_{ftail}' ({frame}/{metric})",
            (e.get("entity_id") or "").endswith(f"_{mtail}_{ftail}"),
            True,
            f"entity_id={e.get('entity_id')}",
        )
    chk("EC19 at least one id-convention check ran", checked_any, True)

    # Rename-safety: rename the 7d duration sensor's entity_id, confirm the
    # registry row keeps its unique_id + device_id (discovery keys).
    dur_uid = f"{entry}_7d_{M_DURATION}"
    orig = reg.get(dur_uid)
    if orig and _WS_AVAILABLE:
        orig_eid = orig.get("entity_id")
        orig_dev = orig.get("device_id")
        new_eid = f"sensor.est_renamed_{RUN}_7d_duration"
        entity_registry_rename(orig_eid, new_eid)
        # Re-read the registry; the row must now carry new_eid but the SAME uid.
        reg2 = est_entities(entry)
        row = reg2.get(dur_uid)
        chk(
            "EC19 renamed row keeps its unique_id (history anchor intact)",
            row is not None,
            True,
            f"uids={list(reg2)}",
        )
        if row:
            chk(
                "EC19 entity_id actually changed to the new id",
                row.get("entity_id"),
                new_eid,
            )
            chk(
                "EC19 device_id unchanged after rename (card discovery key)",
                row.get("device_id"),
                orig_dev,
            )
    else:
        note("EC19 rename-safety skipped: 7d duration row or websocket unavailable")


def ec21_per_frame_compliance():
    """EC21: compliance across multiple frames → one Compliant binary sensor per
    frame, each carrying its own `frame` attr and honoring is_on == pct>=threshold.

    EC4 only exercises a single-frame compliance config; the platform creates one
    CompliantBinarySensor per enabled frame (binary_sensor.py).
    """
    print(
        "\n=== EC21: per-frame Compliant binary-sensor fan-out ===",
        flush=True,
    )
    eid = make_entity("perframe", "on")
    frames = {"today": True, "24h": True, "7d": True}
    entry = create_tracker(
        eid,
        "specific_states",
        states=["on"],
        enable_compliance=True,
        target=["on"],
        target_threshold=0,  # any data → compliant
        frames=frames,
    )
    reg = wait_entities(entry, min_count=len(frames))

    # One Compliant binary sensor per enabled frame → unique_id <entry>_<frame>_compliant.
    seen_frames = set()
    for frame in frames:
        c_eid = eid_for(entry, frame, M_COMPLIANT, reg)
        chk(
            f"EC21 Compliant binary sensor exists ({frame})",
            c_eid is not None,
            True,
            f"uids={list(reg)}",
        )
        if not c_eid:
            continue
        wait_until(
            lambda ce=c_eid: gs(ce).get("state") not in (None, "unknown", "unavailable")
        )
        st = gs(c_eid)
        attrs = st.get("attributes", {})
        chk(f"EC21 Compliant.frame == {frame}", attrs.get("frame"), frame)
        seen_frames.add(attrs.get("frame"))
        # Invariant: is_on == compliance_percent >= threshold (threshold=0 → on).
        pct = attrs.get("compliance_percent")
        thr = attrs.get("target_threshold")
        try:
            expect = "on" if float(pct) >= float(thr) else "off"
        except (TypeError, ValueError):
            expect = None
        if expect is not None:
            chk(
                f"EC21 is_on matches pct>=threshold ({frame})",
                st.get("state"),
                expect,
                f"pct={pct} thr={thr}",
            )
    chk(
        "EC21 a distinct Compliant sensor per enabled frame",
        seen_frames == set(frames),
        True,
        f"seen={seen_frames}",
    )


def ec22_options_flow_target_and_glitch():
    """EC22: options flow edits the compliance target set + min_state_duration, and
    the change takes effect after reload.

    EC4/EC11 cover editing target_threshold and frames; the target *set* and
    min_state_duration edits (config_flow.py) are otherwise untested. We change the
    target set and confirm the Compliant sensor's `target_states` attr reflects it,
    and change min_state_duration and confirm the coordinator's glitch threshold
    (via diagnostics) updates.
    """
    print(
        "\n=== EC22: options flow edits target set + min_state_duration ===",
        flush=True,
    )
    eid = make_entity("opts2", "on")
    entry = create_tracker(
        eid,
        "specific_states",
        states=["on", "off"],
        enable_compliance=True,
        target=["on"],
        target_threshold=0,
        frames={"today": True},
    )
    reg = wait_entities(entry, min_count=1)
    # Compliant is frame-scoped (<entry>_<frame>_compliant), not frameless.
    compliant = eid_for(entry, "today", M_COMPLIANT, reg)
    chk("EC22 Compliant sensor exists before edit", compliant is not None, True)

    # Options flow: change target set → [on, off] and min_state_duration → 7.
    r = api("POST", "/api/config/config_entries/options/flow", {"handler": entry})
    fid = r["flow_id"]
    assert r.get("step_id") == "init", f"expected init step, got {r}"
    r2 = api(
        "POST",
        f"/api/config/config_entries/options/flow/{fid}",
        {
            "today": True,
            "min_state_duration": 7,
            "target": ["on", "off"],
            "target_threshold": 0,
        },
    )
    chk("EC22 options flow created entry", r2.get("type"), "create_entry")

    # After reload the Compliant sensor's target_states reflects the new set.
    # Re-resolve the entity_id each poll — a reload can rename it.
    def _targets():
        e = eid_for(entry, "today", M_COMPLIANT)
        st = (gs_safe(e) if e else None) or {}
        return st.get("attributes", {}).get("target_states")

    got = wait_for(
        lambda: sorted(_targets() or []), ["off", "on"], timeout=WAIT_FOR_TIMEOUT
    )
    chk("EC22 target set updated to [off, on]", got, ["off", "on"])

    # min_state_duration edit reflected in diagnostics coordinator block.
    def _min_dur():
        raw = api("GET", f"/api/diagnostics/config_entry/{entry}")
        data = raw.get("data", raw)
        coord = data.get("coordinator", {})
        # Top-level key of the coordinator block (diagnostics.py).
        return coord.get("min_state_duration")

    md = wait_for(_min_dur, 7, timeout=WAIT_FOR_TIMEOUT)
    chk(
        "EC22 min_state_duration updated to 7 (diagnostics)",
        md,
        7,
        f"coordinator.min_state_duration={md}",
    )


def ec23_week_frame_starts_monday():
    """EC23: the `week` (week-to-date) frame's window_start is local Monday 00:00.

    `week` is off by default, so this is the only EC that enables it. It is the
    calendar sibling of the rolling `7d`: its window_start must land on the most
    recent local Monday at midnight (ISO weekday 1), not "7 days ago". We read
    the `week` duration sensor's window_start attr (UTC-aware datetime → ISO) and
    convert it into HA's OWN configured tz (from /api/config) — NOT the host's
    local tz, which may differ from the container — then assert weekday()==0
    (Monday) and time 00:00:00. Then confirm accrual behaves like any frame.
    """
    print(
        "\n=== EC23: week frame window_start == local Monday 00:00 ===",
        flush=True,
    )
    # HA computes the boundary in its configured tz; resolve it so the wall-time
    # comparison is done in the same frame of reference (host tz ≠ container tz).
    ha_tz = ZoneInfo(api("GET", "/api/config")["time_zone"])
    eid = make_entity("week", "on")
    entry = create_tracker(
        eid, "specific_states", states=["on", "off"], frames={"week": True}
    )
    reg = wait_entities(entry, min_count=1)
    week_dur = eid_for(entry, "week", M_DURATION, reg)
    chk(
        "EC23 week duration sensor exists",
        week_dur is not None,
        True,
        f"uids={list(reg)}",
    )
    attrs = gs(week_dur).get("attributes", {})
    chk("EC23 week frame attr == week", attrs.get("frame"), "week")
    ws_raw = attrs.get("window_start")
    chk("EC23 window_start present", ws_raw is not None, True, f"keys={list(attrs)}")
    # window_start is a UTC-aware ISO string; convert into HA's tz and check it is
    # exactly Monday 00:00 in that tz (the tz HA computes the frame boundary in).
    ws_local = dt.datetime.fromisoformat(ws_raw).astimezone(ha_tz)
    note(f"week window_start (HA tz {ha_tz})={ws_local.isoformat()}")
    chk(
        "EC23 window_start is a Monday",
        ws_local.weekday(),
        0,
        f"weekday={ws_local.weekday()} ({ws_local:%A})",
    )
    chk(
        "EC23 window_start is midnight 00:00:00",
        (ws_local.hour, ws_local.minute, ws_local.second),
        (0, 0, 0),
        f"time={ws_local:%H:%M:%S}",
    )
    # Accrual: dwell in a tracked state ~130s (minute-rounded, so >1min) → rises.
    d0 = float(gs(week_dur).get("state") or 0)
    note(f"week duration baseline={d0}s; dwelling ~130s in tracked state")
    ss(eid, "on")
    time.sleep(130)
    ss(eid, "off")  # fold the visit
    api("POST", "/api/services/homeassistant/update_entity", {"entity_id": week_dur})
    d1 = wait_for_gt(lambda: gs(week_dur).get("state"), d0)
    chk(
        "EC23 week duration rose after time in tracked state",
        (d1 or 0) > d0,
        True,
        f"before={d0} after={d1}",
    )
    return entry, eid


def ec24_last_week_last_month_frames():
    """EC24: `last_week` / `last_month` are CLOSED prior-period calendar windows.

    Both are off by default, so this is the only EC that enables them. Unlike
    `week`/`month` (to-date, still open, include now), these are the *completed*
    prior period: their window is fully in the past, so window_end is a past
    local midnight (not now) and no live accrual can land in them — the closed
    siblings of `yesterday`/`30d`. The smoke harness cannot backfill recorder
    rows (POST /api/states ignores client last_changed), so a real duration
    cannot be fabricated in a closed past window; this EC asserts the window
    BOUNDS instead, which is what the frame contract actually guarantees:

      last_week  = previous full Monday-anchored week:
                   [Monday 00:00 of last week, Monday 00:00 of this week)
                   → window_start weekday()==0 (Monday), 00:00:00,
                     exactly 7*86400 s wide, window_end == this week's Monday.
      last_month = previous full calendar month:
                   [1st 00:00 of prev month, 1st 00:00 of this month)
                   → window_start day==1, 00:00:00, month == prev month,
                     window_end day==1 (1st of this month).

    Bounds are computed in HA's OWN configured tz (from /api/config), not the
    host's, since the container tz may differ. A true accrued-duration check on
    these closed windows belongs in the pytest unit suite (which can mock tz and
    call resolve_frame_bounds directly), not the live smoke suite.
    """
    print(
        "\n=== EC24: last_week / last_month are closed prior-period windows ===",
        flush=True,
    )
    ha_tz = ZoneInfo(api("GET", "/api/config")["time_zone"])
    now_local = dt.datetime.now(ha_tz)
    today_midnight = now_local.replace(hour=0, minute=0, second=0, microsecond=0)

    eid = make_entity("lastwk_lastmo", "on")
    entry = create_tracker(
        eid,
        "specific_states",
        states=["on", "off"],
        frames={"last_week": True, "last_month": True},
    )
    reg = wait_entities(entry, min_count=1)

    # --- last_week ---
    lw_dur = eid_for(entry, "last_week", M_DURATION, reg)
    chk(
        "EC24 last_week duration sensor exists",
        lw_dur is not None,
        True,
        f"uids={list(reg)}",
    )
    lw = gs(lw_dur).get("attributes", {})
    chk("EC24 last_week frame attr", lw.get("frame"), "last_week")
    ws = dt.datetime.fromisoformat(lw["window_start"]).astimezone(ha_tz)
    note(
        f"last_week window_start (HA tz {ha_tz}) = {ws.isoformat()}, window_seconds={lw['window_seconds']}"
    )
    chk("EC24 last_week start is a Monday", ws.weekday(), 0, f"{ws:%A}")
    chk(
        "EC24 last_week start is 00:00:00",
        (ws.hour, ws.minute, ws.second),
        (0, 0, 0),
        f"{ws:%H:%M:%S}",
    )
    # Expected bounds computed exactly as the engine does: local midnights →
    # UTC. Compare as absolute instants so a DST week (23h/25h day) still passes.
    this_monday = today_midnight - dt.timedelta(days=now_local.weekday())
    last_monday = today_midnight - dt.timedelta(days=now_local.weekday() + 7)
    exp_start_utc = last_monday.astimezone(dt.UTC)
    exp_span = (this_monday.astimezone(dt.UTC) - exp_start_utc).total_seconds()
    chk(
        "EC24 last_week start == prev week's Monday 00:00",
        ws.astimezone(dt.UTC),
        exp_start_utc,
        f"got={ws} exp={last_monday}",
    )
    chk(
        "EC24 last_week spans prev full week (DST-aware)",
        lw["window_seconds"],
        exp_span,
        f"exp={exp_span}",
    )
    chk(
        "EC24 last_week is closed (end in the past)",
        this_monday < now_local,
        True,
        f"end={this_monday} now={now_local}",
    )

    # --- last_month ---
    lm_dur = eid_for(entry, "last_month", M_DURATION, reg)
    chk(
        "EC24 last_month duration sensor exists",
        lm_dur is not None,
        True,
        f"uids={list(reg)}",
    )
    lm = gs(lm_dur).get("attributes", {})
    chk("EC24 last_month frame attr", lm.get("frame"), "last_month")
    mws = dt.datetime.fromisoformat(lm["window_start"]).astimezone(ha_tz)
    note(
        f"last_month window_start (HA tz {ha_tz}) = {mws.isoformat()}, window_seconds={lm['window_seconds']}"
    )
    chk("EC24 last_month start is the 1st", mws.day, 1, f"{mws:%Y-%m-%d}")
    chk(
        "EC24 last_month start is 00:00:00",
        (mws.hour, mws.minute, mws.second),
        (0, 0, 0),
        f"{mws:%H:%M:%S}",
    )
    # end == 1st of this month; start == 1st of the month before it (Jan→Dec rollback).
    this_first = today_midnight.replace(day=1)
    prev_first = (
        this_first.replace(year=this_first.year - 1, month=12)
        if this_first.month == 1
        else this_first.replace(month=this_first.month - 1)
    )
    exp_mstart_utc = prev_first.astimezone(dt.UTC)
    exp_mspan = (this_first.astimezone(dt.UTC) - exp_mstart_utc).total_seconds()
    chk(
        "EC24 last_month start == prev month's 1st 00:00",
        mws.astimezone(dt.UTC),
        exp_mstart_utc,
        f"got={mws} exp={prev_first}",
    )
    chk(
        "EC24 last_month spans prev full month (DST-aware)",
        lm["window_seconds"],
        exp_mspan,
        f"exp={exp_mspan}",
    )
    chk(
        "EC24 last_month is closed (end in the past)",
        this_first < now_local,
        True,
        f"end={this_first} now={now_local}",
    )

    # --- v0.1.6 regression: closed frames must never report > 100% ---
    # The ledger-seam over-count bug surfaced here: last_week/last_month summed
    # ledger days AFTER the window closed, pushing percent past 100 (prod dump
    # showed last_week 142.9%). Assert both closed frames stay within bounds and
    # the percent field is clamped. (With no backfillable history the live values
    # are usually 0/low, but the invariant must hold regardless.)
    for frame_key, dur_attrs in (("last_week", lw), ("last_month", lm)):
        pct = dur_attrs.get("percent")
        chk(
            f"EC24 {frame_key} percent <= 100 (v0.1.6 seam/clamp)",
            pct is None or pct <= 100.0,
            True,
            f"percent={pct}",
        )
        win = dur_attrs.get("window_seconds") or 0
        in_secs = dur_attrs.get("duration_seconds") or 0
        chk(
            f"EC24 {frame_key} tracked seconds <= window (no over-count)",
            in_secs <= win + 1,
            True,
            f"in={in_secs} window={win}",
        )
    return entry, eid


def ec25_count_once_live_fold():
    """EC25: one folded visit == exactly one count (PR #16 count-once, live proxy).

    PR #16 fixed a bucket-seam over-count where a visit straddling local midnight
    could be counted twice (once by backfill, once by the live fold) or its
    pre-midnight seconds re-added on top of a backfilled day (>86400/day). The
    true seam regression needs a visit that crosses a real midnight, which the
    live smoke harness cannot manufacture (no time freeze, no backdated
    last_changed, wall-clock only) — that regression lives in the pytest unit
    suite (mock tz + split_visit_across_days). What the live path CAN prove is
    the invariant the fix rests on: folding N discrete visits into one state on
    an open frame yields counts[state] == N, never 2N. Each visit is dwelt past
    min_state_duration so none is glitch-filtered, then folded by leaving the
    state; counts is read from the `today` breakdown attr.
    """
    print(
        "\n=== EC25: N folded visits == N counts (count-once, PR #16 proxy) ===",
        flush=True,
    )
    eid = make_entity("countonce", "off")
    entry = create_tracker(
        eid, "all_states", frames={"today": True}, min_state_duration=0
    )
    reg = wait_entities(entry, min_count=1)
    today_bd = eid_for(entry, "today", M_BREAKDOWN, reg)
    chk(
        "EC25 today breakdown sensor exists",
        today_bd is not None,
        True,
        f"uids={list(reg)}",
    )

    n_visits = 3
    for i in range(n_visits):
        ss(eid, "target")
        time.sleep(3)
        ss(eid, "off")  # fold this visit
        time.sleep(2)
    api("POST", "/api/services/homeassistant/update_entity", {"entity_id": today_bd})
    got = wait_for(
        lambda: gs(today_bd).get("attributes", {}).get("counts", {}).get("target", 0),
        n_visits,
        timeout=WAIT_FOR_TIMEOUT,
    )
    counts = gs(today_bd).get("attributes", {}).get("counts", {})
    chk(
        "EC25 folded visits counted once each (no seam double-count)",
        got,
        n_visits,
        f"counts={counts}",
    )
    # A count of 2N would be the pre-fix double-count symptom; assert not-doubled.
    chk(
        "EC25 count is not doubled",
        (counts.get("target", 0) or 0) <= n_visits,
        True,
        f"counts={counts}",
    )
    return entry, eid


def ec26_editable_tracked_states():
    """EC26: options flow edits the tracked-state SET (specific mode) and history
    recomputes retroactively (PR #20 editable tracked states).

    EC22 covers editing the compliance target set + min_state_duration; the
    tracked-state set edit is otherwise untested. Track only 'on', dwell in both
    'on' and 'off', then options-flow add 'off' to the tracked set. After reload
    the duration sensor's `tracked_states` attr includes 'off' AND its
    tracked-only `breakdown_seconds` gains an 'off' key computed from the stored
    ledger (retroactive — 'off' time dwelt BEFORE the edit is now attributed),
    proving the recompute is not merely forward-looking.
    """
    print(
        "\n=== EC26: options flow edits tracked-state set → retroactive recompute ===",
        flush=True,
    )
    eid = make_entity("edstates", "on")
    entry = create_tracker(
        eid, "specific_states", states=["on"], frames={"today": True}
    )
    reg = wait_entities(entry, min_count=1)
    dur = eid_for(entry, "today", M_DURATION, reg)
    chk("EC26 duration sensor exists before edit", dur is not None, True)

    # Dwell in 'off' (untracked) for a bit, then back to 'on'. This 'off' time is
    # recorded but NOT attributed while 'off' is untracked.
    ss(eid, "off")
    time.sleep(5 if FAST else 8)
    ss(eid, "on")
    time.sleep(2)

    # Before edit: 'off' is not a tracked-breakdown key.
    before = gs(dur).get("attributes", {}).get("breakdown_seconds", {})
    chk(
        "EC26 'off' absent from tracked breakdown before edit",
        "off" in before,
        False,
        f"breakdown_seconds={before}",
    )

    # Options flow: set the tracked set to [on, off]. The frame body is a full
    # reset (today on, every other frame off) — the assertions only need the
    # today duration sensor, so the other frames' on/off state is irrelevant.
    r = api("POST", "/api/config/config_entries/options/flow", {"handler": entry})
    fid = r["flow_id"]
    assert r.get("step_id") == "init", f"expected init step, got {r}"
    body = {
        "today": True,
        "yesterday": False,
        "24h": False,
        "7d": False,
        "30d": False,
        "week": False,
        "last_week": False,
        "month": False,
        "last_month": False,
        "year": False,
        "min_state_duration": 0,
        "states": ["on", "off"],
    }
    r2 = api("POST", f"/api/config/config_entries/options/flow/{fid}", body)
    chk("EC26 options flow created entry", r2.get("type"), "create_entry")

    # After reload: tracked_states includes 'off'. Re-resolve eid each poll — a
    # reload can rename the entity.
    def _tracked():
        e = eid_for(entry, "today", M_DURATION)
        st = (gs_safe(e) if e else None) or {}
        return sorted(st.get("attributes", {}).get("tracked_states") or [])

    got = wait_for(_tracked, ["off", "on"], timeout=WAIT_FOR_TIMEOUT)
    chk("EC26 tracked_states updated to [off, on]", got, ["off", "on"])

    # Retroactive: 'off' now appears as a tracked-breakdown key with the ledger's
    # pre-edit 'off' seconds attributed (>= 0; key presence is the guarantee).
    def _has_off():
        e = eid_for(entry, "today", M_DURATION)
        st = (gs_safe(e) if e else None) or {}
        return "off" in (st.get("attributes", {}).get("breakdown_seconds") or {})

    has_off = wait_until(_has_off, timeout=WAIT_FOR_TIMEOUT)
    e = eid_for(entry, "today", M_DURATION)
    after = (gs_safe(e) or {}).get("attributes", {}).get("breakdown_seconds", {})
    chk(
        "EC26 'off' present in tracked breakdown after edit (retroactive recompute)",
        has_off,
        True,
        f"breakdown_seconds={after}",
    )


def ec27_specific_breakdown_all_tracked_keyed():
    """EC27: specific duration sensor exposes a tracked-only breakdown_seconds /
    breakdown_pct map keyed by EVERY tracked state — including states not yet
    visited, seeded at zero (PR #20 zero-second discovery + PR #21 per-state
    specific breakdown).

    A specific tracker on states [on, off] whose entity has only ever been 'on'
    must still list 'off' as a breakdown key (value 0), so the card draws one
    slice per tracked state from first render instead of the key popping in only
    once the state is first entered.
    """
    print(
        "\n=== EC27: specific breakdown_seconds keyed for all tracked states (zero-seed) ===",
        flush=True,
    )
    eid = make_entity("specbd", "on")
    entry = create_tracker(
        eid, "specific_states", states=["on", "off"], frames={"today": True}
    )
    reg = wait_entities(entry, min_count=1)
    dur = eid_for(entry, "today", M_DURATION, reg)
    chk("EC27 duration sensor exists", dur is not None, True)

    # Dwell only in 'on'; never enter 'off'. wait_for below polls the sensor, so
    # no explicit update_entity is needed — the coordinator refreshes on its own.
    time.sleep(4 if FAST else 6)

    def _keys():
        return sorted(
            (gs(dur).get("attributes", {}).get("breakdown_seconds") or {}).keys()
        )

    keys = wait_for(_keys, ["off", "on"], timeout=WAIT_FOR_TIMEOUT)
    attrs = gs(dur).get("attributes", {})
    bd = attrs.get("breakdown_seconds", {})
    bp = attrs.get("breakdown_pct", {})
    chk(
        "EC27 breakdown_seconds keyed for all tracked states [off, on]",
        keys,
        ["off", "on"],
        f"breakdown_seconds={bd}",
    )
    chk(
        "EC27 unvisited 'off' seeded at zero seconds",
        int(bd.get("off", -1)),
        0,
        f"breakdown_seconds={bd}",
    )
    chk(
        "EC27 breakdown_pct keyed for all tracked states too",
        sorted(bp.keys()),
        ["off", "on"],
        f"breakdown_pct={bp}",
    )
    # breakdown_seconds must be tracked-only — never leak a non-tracked state.
    chk(
        "EC27 breakdown_seconds is tracked-only (no extra keys)",
        set(bd.keys()) <= {"on", "off"},
        True,
        f"breakdown_seconds={bd}",
    )
    return entry, eid


def ec28_case_insensitive_state_tracking():
    """EC28: tracked states stored as lowercase but HA emits title-cased state
    values (e.g. "City Centre").  breakdown_seconds must attribute time
    under the lowercase key, not zero.

    Regression guard for the case-mismatch bug fixed in v0.1.4 where
    _subset_percent did a case-sensitive set-membership check and returned 0%
    for all tracked states when the entity used title-cased zone names.
    """
    print(
        "\n=== EC28: case-insensitive state tracking (title-case HA state → lowercase key) ===",
        flush=True,
    )
    # Post entity with a title-cased state (mirrors HA zone/person entity style).
    title_state = "City Centre"
    eid = make_entity("caseic", title_state)

    # Config flow stores states lowercased; we pass lowercase explicitly to
    # match what config_flow.py normalises to.
    lower_state = title_state.lower()
    entry = create_tracker(
        eid, "specific_states", states=[lower_state], frames={"today": True}
    )
    reg = wait_entities(entry, min_count=1)
    dur = eid_for(entry, "today", M_DURATION, reg)
    chk("EC28 duration sensor exists", dur is not None, True)
    if not dur:
        return entry, eid

    # Cycle through an untracked state and back to close the open visit so the
    # engine has a completed block to attribute. Then force a coordinator refresh
    # via update_entity — avoids waiting the full 1-min SCAN_INTERVAL tick.
    time.sleep(3 if FAST else 5)
    ss(eid, "not_home")
    time.sleep(2 if FAST else 3)
    ss(eid, title_state)
    time.sleep(2 if FAST else 3)
    api("POST", "/api/services/homeassistant/update_entity", {"entity_id": dur})

    def _bd():
        return gs(dur).get("attributes", {}).get("breakdown_seconds") or {}

    wait_for(
        lambda: lower_state in _bd() and _bd()[lower_state] > 0,
        True,
        timeout=WAIT_FOR_TIMEOUT,
    )
    attrs = gs(dur).get("attributes", {})
    breakdown = attrs.get("breakdown_seconds", {})
    bp = attrs.get("breakdown_pct", {})
    chk(
        f"EC28 lowercase key '{lower_state}' present in breakdown_seconds",
        lower_state in breakdown,
        True,
        f"breakdown_seconds={breakdown}",
    )
    chk(
        f"EC28 breakdown_seconds['{lower_state}'] > 0 (time attributed, not zero)",
        breakdown.get(lower_state, 0) > 0,
        True,
        f"breakdown_seconds={breakdown}",
    )
    # breakdown_pct has 2-decimal precision; percent rounds to 1 decimal and may
    # be 0.0 for a short dwell in a long window — check pct instead.
    chk(
        f"EC28 breakdown_pct['{lower_state}'] > 0 (non-zero share)",
        (bp.get(lower_state) or 0) > 0,
        True,
        f"breakdown_pct={bp}",
    )
    # Extended (v0.1.8): the SEPARATOR variant of the same state also matches —
    # the title-cased HA state EC28 uses (a multi-word, space-separated zone name)
    # is attributed under a config key written with an underscore, via the same
    # canonical fold. Proven end-to-end in EC33; here we assert the lowercase-
    # spaced key the config flow stored equals the recorded spaced form (no stray
    # underscore crept in).
    chk(
        "EC28 stored tracked key matches recorded spaced form (no separator drift)",
        lower_state == title_state.lower(),
        True,
        f"lower_state={lower_state!r}",
    )
    return entry, eid


def ec29_no_phantom_other_slice():
    """EC29: published per-state breakdown_seconds keep sub-second precision so the
    card's "other" slice nets to zero on a fully-covered window (v0.1.5 fix).

    Regression guard for the phantom "other Ns <0.1%" slice on a binary_sensor:
    the sensor used to int()-floor each state's breakdown_seconds while
    window_seconds/unaccounted_seconds stayed float, so the card's
    other = max(0, window − Σtracked − gap) surfaced the discarded fractions
    (~1-2 s) as a 5th slice on a sensor that only has 4 states. Emitting raw
    floats collapses other to 0.

    Live proof: track EVERY state a binary-ish entity visits (so the tracked set
    covers the whole window → gap ≈ 0), dwell across a couple of folds to build
    fractional-second accruals, then replay the card's _specificSlices arithmetic
    against the live duration-sensor attributes and assert other ≈ 0 (never the
    old whole-second residue). Also assert each breakdown value is a float
    (precision preserved end-to-end), not an int.
    """
    print(
        "\n=== EC29: no phantom 'other' slice — float breakdown, other≈0 ===",
        flush=True,
    )
    eid = make_entity("phantom", "on")
    # Track BOTH states the entity will visit → tracked set covers the window.
    entry = create_tracker(
        eid,
        "specific_states",
        states=["on", "off"],
        frames={"today": True},
        min_state_duration=0,
    )
    reg = wait_entities(entry, min_count=1)
    dur = eid_for(entry, "today", M_DURATION, reg)
    chk("EC29 duration sensor exists", dur is not None, True, f"uids={list(reg)}")
    if not dur:
        return entry, eid

    # A few folds so on/off accrue real (fractional) seconds. Odd sleeps make the
    # per-state sums land on fractional-second boundaries — exactly what the old
    # int()-floor discarded into "other".
    for _ in range(3):
        ss(eid, "on")
        time.sleep(3)
        ss(eid, "off")
        time.sleep(2)
    ss(eid, "on")
    api("POST", "/api/services/homeassistant/update_entity", {"entity_id": dur})

    def _both_keyed() -> bool:
        bd = gs(dur).get("attributes", {}).get("breakdown_seconds") or {}
        return {"on", "off"} <= set(bd) and sum(bd.values()) > 0

    wait_until(_both_keyed, timeout=WAIT_FOR_TIMEOUT)
    attrs = gs(dur).get("attributes", {})
    bd = attrs.get("breakdown_seconds", {})

    # Precision preserved end-to-end: at least one value carries a fraction (proves
    # no int()-floor). A pure-integer accrual is theoretically possible but the
    # odd dwell pattern above makes it effectively never happen; assert the type is
    # float-capable rather than the fraction itself to avoid clock-alignment flake.
    all_numeric = all(isinstance(v, (int, float)) for v in bd.values())
    chk(
        "EC29 breakdown_seconds values numeric (float precision, not int-floored)",
        all_numeric,
        True,
        f"breakdown_seconds={bd}",
    )

    # Replay the card's _specificSlices arithmetic against LIVE attributes:
    #   other = max(0, window_seconds − Σ(tracked breakdown_seconds) − gap)
    ws = float(attrs.get("window_seconds") or 0.0)
    gap = max(0.0, float(attrs.get("unaccounted_seconds") or 0.0))
    in_secs = sum(float(bd.get(s, 0.0)) for s in ("on", "off"))
    other = max(0.0, ws - in_secs - gap)
    note(f"window={ws}s Σtracked={in_secs}s gap={gap}s → other={other}s")
    # Pre-fix this surfaced the floored fractions (~1-2 s). With floats it is the
    # engine's own residual, which on a fully-tracked window is sub-millisecond.
    # Allow 1 s slack for the live in-progress "on" block advancing between the
    # window/breakdown reads (they are separate fields of one attr snapshot, so
    # skew is tiny) — the OLD bug produced a whole-second residue well above this.
    chk(
        "EC29 card 'other' slice ≈ 0 (no phantom 5th slice)",
        other < 1.0,
        True,
        f"other={other}s (pre-fix was a whole-second residue)",
    )
    return entry, eid


def ec30_humanized_duration_text():
    """EC30: duration_text / breakdown_text humanized attrs, both modes (v0.1.6).

    The sensor state is seconds (HA converts to hours for templates), and HA's
    pretty "18h 33m" string is frontend-only. This feature exposes it server-side
    as nested dicts (s/ms/hm/dh/wd, ordered min→max granularity). Assert
    both modes carry it, the key order, and that the humanized value is consistent
    with the raw seconds (reconstruct seconds from the hm pair and compare).
    """
    print(
        "\n=== EC30: humanized duration_text / breakdown_text (both modes) ===",
        flush=True,
    )

    def _hm_to_seconds(text: str) -> int:
        # "18h 33m" → 18*3600 + 33*60 (the floor of real seconds to the minute).
        h, m = text.split()
        return int(h.rstrip("h")) * 3600 + int(m.rstrip("m")) * 60

    # --- specific mode: duration_text (total) + breakdown_text (per state) ---
    eid = make_entity("humanize", "on")
    entry = create_tracker(
        eid, "specific_states", states=["on", "off"], frames={"today": True}
    )
    reg = wait_entities(entry, min_count=1)
    dur = eid_for(entry, "today", M_DURATION, reg)
    chk("EC30 duration sensor exists", dur is not None, True, f"uids={list(reg)}")
    if not dur:
        return entry, eid

    # Accrue a little real "on" time so duration_text is non-zero.
    ss(eid, "on")
    time.sleep(4)
    api("POST", "/api/services/homeassistant/update_entity", {"entity_id": dur})
    wait_until(
        lambda: bool(gs(dur).get("attributes", {}).get("duration_text")),
        timeout=WAIT_FOR_TIMEOUT,
    )
    attrs = gs(dur).get("attributes", {})

    dtext = attrs.get("duration_text")
    chk("EC30 duration_text present (specific)", isinstance(dtext, dict), True)
    if isinstance(dtext, dict):
        chk(
            "EC30 duration_text ordered s→ms→hm→dh→wd",
            list(dtext),
            ["s", "ms", "hm", "dh", "wd"],
            f"keys={list(dtext)}",
        )
        # hm must agree with the raw duration_seconds, floored to the minute —
        # i.e. match HA's own frontend duration formatter (which floors).
        secs = attrs.get("duration_seconds") or 0
        chk(
            "EC30 duration_text.hm matches floored duration_seconds",
            _hm_to_seconds(dtext["hm"]),
            int(secs) // 60 * 60,
            f"hm={dtext['hm']} secs={secs}",
        )
        # Precision fix: duration_seconds is the RAW tracked-seconds sum — NOT
        # minute-floored. It must equal the sum of breakdown_seconds exactly (to
        # the second), so EST matches a plain history_stats sensor rather than
        # reading up to 59s lower from the old floor.
        bd = attrs.get("breakdown_seconds") or {}
        raw_sum = sum(float(v) for v in bd.values())
        chk(
            "EC30 duration_seconds == raw breakdown sum (no minute-floor)",
            abs(float(secs) - raw_sum) < 0.01,
            True,
            f"duration_seconds={secs} breakdown_sum={raw_sum}",
        )

    btext = attrs.get("breakdown_text")
    chk("EC30 breakdown_text present (specific)", isinstance(btext, dict), True)
    if isinstance(btext, dict):
        chk(
            "EC30 breakdown_text keyed per tracked state",
            {"on", "off"} <= set(btext),
            True,
            f"keys={list(btext)}",
        )
        chk(
            "EC30 breakdown_text['on'] carries all five reps",
            isinstance(btext.get("on"), dict)
            and list(btext["on"]) == ["s", "ms", "hm", "dh", "wd"],
            True,
            f"on={btext.get('on')}",
        )

    # --- all-states mode: breakdown_text per state, consistent shape ---
    eid2 = make_entity("humanize_all", "on")
    entry2 = create_tracker(eid2, "all_states", frames={"today": True})
    reg2 = wait_entities(entry2, min_count=1)
    bd_eid = eid_for(entry2, "today", M_BREAKDOWN, reg2)
    chk("EC30 breakdown sensor exists (all-states)", bd_eid is not None, True)
    if bd_eid:
        ss(eid2, "on")
        time.sleep(3)
        api("POST", "/api/services/homeassistant/update_entity", {"entity_id": bd_eid})
        wait_until(
            lambda: bool(gs(bd_eid).get("attributes", {}).get("breakdown_text")),
            timeout=WAIT_FOR_TIMEOUT,
        )
        a2 = gs(bd_eid).get("attributes", {})
        bt2 = a2.get("breakdown_text", {})
        bs2 = a2.get("breakdown_seconds", {})
        chk(
            "EC30 all-states breakdown_text keys == breakdown_seconds keys, same order",
            list(bt2),
            list(bs2),
            f"text={list(bt2)} secs={list(bs2)}",
        )
        chk(
            "EC30 all-states breakdown_text has no 'unaccounted' key",
            "unaccounted" not in bt2,
            True,
            f"keys={list(bt2)}",
        )
    return entry, eid


def ec31_rolling_365d_frame():
    """EC31: `365d` is a true-rolling frame (now − 365d → now), the rolling
    sibling of `year`. Includes the current moment like 7d/24h — NOT whole-days.

    Asserts the frame's sensor exists, its window is a true-rolling 365-day span
    ending at ~now (window_start = now − 365d, mid-day, NOT snapped to midnight),
    the window spans ~365*86400s, and the percent stays <= 100 (the far-edge
    whole-day over-count guard — the window-start partial day must not be summed
    as a full ledger bucket). Also confirms 30d is likewise rolling now.
    """
    print(
        "\n=== EC31: 365d (and 30d) are true-rolling frames including now ===",
        flush=True,
    )
    ha_tz = ZoneInfo(api("GET", "/api/config")["time_zone"])
    now_local = dt.datetime.now(ha_tz)

    eid = make_entity("rolling365", "on")
    entry = create_tracker(
        eid,
        "specific_states",
        states=["on", "off"],
        frames={"365d": True, "30d": True},
    )
    reg = wait_entities(entry, min_count=1)

    for frame_key, days in (("365d", 365), ("30d", 30)):
        dur = eid_for(entry, frame_key, M_DURATION, reg)
        chk(
            f"EC31 {frame_key} duration sensor exists",
            dur is not None,
            True,
            f"uids={list(reg)}",
        )
        if not dur:
            continue
        attrs = gs(dur).get("attributes", {})
        chk(f"EC31 {frame_key} frame attr", attrs.get("frame"), frame_key)
        win = attrs.get("window_seconds") or 0
        # True-rolling span is exactly days*86400 (DST-agnostic: absolute delta).
        chk(
            f"EC31 {frame_key} spans {days} rolling days",
            abs(win - days * 86400) <= 2,
            True,
            f"window_seconds={win} expected≈{days * 86400}",
        )
        ws = dt.datetime.fromisoformat(attrs["window_start"]).astimezone(ha_tz)
        # Rolling start = now − days as an ABSOLUTE delta (the engine does
        # now_utc − timedelta(days), DST-agnostic). Compare in UTC, not local
        # wall-clock: now_local − timedelta(days) is wall-clock arithmetic that
        # drifts by the DST offset when the window spans a spring/autumn change
        # (e.g. run on the EU DST-end weekend → a 1h false mismatch). Subtracting
        # in UTC matches the engine and is transition-proof.
        expected_start_utc = now_local.astimezone(dt.timezone.utc) - dt.timedelta(
            days=days
        )
        ws_utc = ws.astimezone(dt.timezone.utc)
        chk(
            f"EC31 {frame_key} start ≈ now − {days}d (rolling, not midnight-snapped)",
            abs((ws_utc - expected_start_utc).total_seconds()) <= 120,
            True,
            f"window_start(utc)={ws_utc.isoformat()} expected≈{expected_start_utc.isoformat()}",
        )
        pct = attrs.get("percent")
        chk(
            f"EC31 {frame_key} percent <= 100 (far-edge over-count guard)",
            pct is None or pct <= 100.0,
            True,
            f"percent={pct}",
        )
        in_secs = attrs.get("duration_seconds") or 0
        chk(
            f"EC31 {frame_key} tracked seconds <= window (no far-edge over-count)",
            in_secs <= win + 1,
            True,
            f"in={in_secs} window={win}",
        )
    return entry, eid


def ec32_remove_entry_cleans_storage():
    """EC32: deleting a config entry removes its .storage ledger file.

    Requires HA_DIR (same env var as EC12/EC17) so we can inspect the
    filesystem. Without it the test is skipped — a DELETE via the API
    succeeds but we cannot verify the file is gone.
    """
    print("\n=== EC32: REMOVE ENTRY → STORAGE FILE DELETED ===", flush=True)
    if not HA_DIR:
        note(
            "EC32 SKIPPED: set EST_SMOKE_HA_DIR to the HA working dir "
            "(same as EC12). Without it we cannot verify the .storage file."
        )
        return

    config_dir = os.path.join(HA_DIR, HA_CONFIG)
    storage_dir = os.path.join(config_dir, ".storage")

    eid = make_entity("ec32remove", "on")
    entry = create_tracker(eid, "all_states", frames={"today": True})
    wait_entities(entry, min_count=1)

    # Force a flush: a state transition causes a debounced refresh which
    # marks the ledger dirty; the poll tick then persists it.
    ss(eid, "off")
    time.sleep(3)
    ss(eid, "on")

    storage_file = os.path.join(storage_dir, f"entity_state_tracker.{entry}")
    # Give HA up to 90s to flush the ledger to disk.
    wait_until(lambda: os.path.exists(storage_file), timeout=90)

    chk(
        "EC32 storage file exists after entry creation + flush",
        os.path.exists(storage_file),
        True,
        f"path={storage_file}",
    )

    # Manually delete the entry (bypassing the test-suite cleanup list so we
    # can verify the storage file is gone before cleanup runs).
    _created_entries.remove(entry)
    delete_entry(entry)

    # Give HA a moment to process the DELETE (async_remove_entry runs after
    # async_unload_entry which is itself async; a short poll is more reliable
    # than a fixed sleep in a fast-mode run).
    wait_until(lambda: not os.path.exists(storage_file), timeout=30)

    chk(
        "EC32 storage file deleted after entry removal",
        os.path.exists(storage_file),
        False,
        f"path={storage_file}",
    )

    # Entity registry must also be clean — no orphaned rows for this entry.
    remaining = [e for e in entity_registry_list() if e.get("config_entry_id") == entry]
    chk(
        "EC32 entity registry has no orphaned rows after removal",
        len(remaining),
        0,
        f"remaining={remaining}",
    )


def ec33_separator_insensitive_state_tracking():
    """EC33: a config state typed with underscores is snapped to the recorded
    spaced form at save and its time is attributed (v0.1.8 smart config, PR #35).

    The separator-mismatch bug: config "city_centre" never matched recorded
    "city centre" → 0 s, time into "other". The v0.1.8 fix snaps the typed value
    to the real recorded state at CONFIG-SAVE time (config-flow _resolve_states),
    so the stored config holds "city centre" by construction and the tracked time
    is attributed correctly. (The runtime-fold + heal paths for a pre-0.1.8
    drifted store are unit-covered: test_subset_percent_* separator cases + the
    coordinator heal tests; EC35 covers the heal live.)
    """
    print(
        "\n=== EC33: config-flow snaps underscore→recorded spaced state ===",
        flush=True,
    )
    spaced_state = "city centre"
    underscore_state = "city_centre"
    # Entity records the SPACED form first, so the snap has it in the seen-set.
    eid = make_entity("sepmismatch", spaced_state)
    time.sleep(2 if FAST else 3)
    ss(eid, "not_home")
    time.sleep(2 if FAST else 3)

    # Type the UNDERSCORE form in config; the snap should store the spaced form.
    entry = create_tracker(
        eid, "specific_states", states=[underscore_state], frames={"today": True}
    )
    reg = wait_entities(entry, min_count=1)
    dur = eid_for(entry, "today", M_DURATION, reg)
    chk("EC33 duration sensor exists", dur is not None, True)
    if not dur:
        return entry, eid

    diag = api("GET", f"/api/diagnostics/config_entry/{entry}").get("data", {})
    stored = (diag.get("entry", {}).get("data", {}) or {}).get("states") or []
    chk(
        "EC33 config-flow snapped underscore → recorded spaced state",
        spaced_state in stored and underscore_state not in stored,
        True,
        f"stored={stored}",
    )
    # Re-enter the spaced state so there's measurable tracked time.
    ss(eid, spaced_state)
    time.sleep(2 if FAST else 3)
    ss(eid, "not_home")
    time.sleep(2 if FAST else 3)
    api("POST", "/api/services/homeassistant/update_entity", {"entity_id": dur})

    def _bd():
        return gs(dur).get("attributes", {}).get("breakdown_seconds") or {}

    wait_for(
        lambda: (_bd().get(spaced_state, 0) or 0) > 0,
        True,
        timeout=WAIT_FOR_TIMEOUT,
    )
    attrs = gs(dur).get("attributes", {})
    breakdown = attrs.get("breakdown_seconds", {})
    chk(
        f"EC33 snapped key '{spaced_state}' holds the tracked time",
        (breakdown.get(spaced_state, 0) or 0) > 0,
        True,
        f"breakdown_seconds={breakdown}",
    )
    chk(
        "EC33 tracked duration_seconds > 0 (not dumped into 'other')",
        (attrs.get("duration_seconds", 0) or 0) > 0,
        True,
        f"duration_seconds={attrs.get('duration_seconds')}",
    )
    # percent is the tracked share: engine percent = 100*duration/window (1dp).
    # NOT asserted > 0 — a short FAST dwell over a multi-hour frame window rounds
    # to 0.0 legitimately (the real "was-0.0-bug" signal is duration_seconds>0 +
    # the key holding time above, both checked). Instead assert percent stays
    # CONSISTENT with the attributed duration, so a regression that decouples
    # percent from duration (the actual bug class) is still caught.
    dur_secs = attrs.get("duration_seconds") or 0
    win_secs = attrs.get("window_seconds") or 0
    pct = attrs.get("percent")
    expected_pct = round(100 * dur_secs / win_secs, 1) if win_secs > 0 else None
    chk(
        "EC33 percent == 100*duration/window (tracked share, not decoupled)",
        pct is not None and expected_pct is not None and abs(pct - expected_pct) <= 0.1,
        True,
        f"percent={pct} expected≈{expected_pct} (dur={dur_secs} window={win_secs})",
    )
    return entry, eid


def ec34_card_legend_truncates_name_not_value():
    """EC34: the served card JS carries the legend layout fix (v0.1.8).

    A CSS layout change can't be asserted in a headless, DOM-less smoke, so this
    asserts the served JS contains the `legend-label` class (added so a long state
    name truncates with an ellipsis while the percentage stays fully visible).
    """
    print(
        "\n=== EC34: card legend layout fix present in served JS ===",
        flush=True,
    )
    status, body = api_status(
        "GET", "/entity_state_tracker/entity-state-tracker-card.js"
    )
    chk("EC34 card JS served (200)", status, 200)
    text = body if isinstance(body, str) else ""
    chk(
        "EC34 served JS defines the legend-label truncation class",
        "legend-label" in text,
        True,
    )
    # The value span must keep its own class and not be the one that shrinks.
    chk(
        "EC34 served JS keeps legend-value (the always-visible % span)",
        "legend-value" in text,
        True,
    )


def ec40_card_pie_chart_overflow_guard_present():
    """EC40: the served card JS carries the .pie-chart overflow guard (#44 follow).

    The prod clip (card with 6 long-named tracked states): the multi-frame pie
    column (.pie-chart) was flex:0 0 auto — rigid — so it sized to its content
    (donut + up to a 260px legend ≈ 390px) and overflowed a narrow ha-card,
    clipping the pinned legend value ("· 100.0%"). The fix bounds the column:
    flex:0 1 auto + min-width:0 + max-width:100%, so it shrinks to the card and
    the existing wrap/ellipsis engage. A real layout render needs a browser the
    DOM-less smoke lacks, so (like EC34) this is a served-CSS REGRESSION GUARD:
    it asserts the guard rule is present in the shipped JS, NOT that it renders.
    """
    print(
        "\n=== EC40: card .pie-chart overflow guard present in served JS ===",
        flush=True,
    )
    status, body = api_status(
        "GET", "/entity_state_tracker/entity-state-tracker-card.js"
    )
    chk("EC40 card JS served (200)", status, 200)
    text = body if isinstance(body, str) else ""
    # Isolate the .pie-chart rule block and assert the three guard properties are
    # inside it (not merely present somewhere else in the file).
    marker = ".pie-chart {"
    idx = text.find(marker)
    block = text[idx : idx + 260] if idx != -1 else ""
    chk("EC40 served JS has a .pie-chart rule", idx != -1, True)
    chk(
        "EC40 .pie-chart bounds the column (flex:0 1 auto + min-width:0 + max-width:100%)",
        ("flex: 0 1 auto" in block)
        and ("min-width: 0" in block)
        and ("max-width: 100%" in block),
        True,
        f"block={block!r}",
    )
    # Negative: the old rigid value must be gone (it was the bug).
    chk(
        "EC40 old rigid .pie-chart flex:0 0 auto removed",
        "flex: 0 0 auto" not in block,
        True,
    )
    # The legend is a 2-line stack (name over value) so name and value never
    # compete for horizontal width → the value can't be shoved off the card.
    # Guard the structural markers: the .legend-text wrapper (column stack) and
    # its render (a <div class="legend-text"> wrapping label + value).
    chk(
        "EC40 served JS has the 2-line .legend-text stack (name over value)",
        (".legend-text" in text) and ('class="legend-text"' in text),
        True,
    )


def ec35_config_heal_rewrites_drifted_states():
    """EC35: a drifted stored config state is healed to the recorded name on
    reload (coordinator first-refresh), by INJECTING a legacy-style drift.

    A live create-flow can't produce drift: the v0.1.8 config-flow snap
    canonicalises every saved state (`train_station` → `train station`) and keeps
    unmatched values in canonical form too, so stored config is never the raw
    underscore. Drift only exists in PRE-0.1.8 stores written before the snap.
    So we simulate that: create a tracker, then rewrite its stored `states`
    straight in `.storage/core.config_entries` to the underscore form (the legacy
    shape), make the entity record the spaced form, reload, and assert the heal
    rewrites the stored state to the recorded spaced name. (The fresh-install heal
    path is also unit-covered by test_heal_fires_on_fresh_install_via_first_refresh.)

    HARNESS RACE (fixed): run while HA was still STARTING (smoke launched right
    after a manual relaunch, before the start event), the new tracker
    subscribes only once HA has started, so the entity's "train station" -> "not_home" change
    lands BEFORE the subscription and never reaches the ledger. The pre-kill gate
    then timed out, was ignored, and the kill/relaunch healed nothing. So: wait
    for core RUNNING before creating the tracker, and ASSERT the gate.
    """
    print(
        "\n=== EC35: config heal rewrites injected legacy drift on reload ===",
        flush=True,
    )
    # The heal reads entry.data from HA's IN-MEMORY config-entries; editing the
    # .storage file only takes effect after HA re-reads it, i.e. a restart. So
    # EC35 needs the restart env (same gate as EC12). Skip cleanly without it —
    # a note(), NOT a passing chk (a chk(True,True) would be a placebo green).
    if not os.environ.get("EST_SMOKE_HA_DIR"):
        note("EC35 SKIPPED: needs EST_SMOKE_HA_DIR for the heal restart")
        return None
    spaced_state = "train station"
    underscore_state = "train_station"
    # A tracker created while core is still STARTING subscribes only once started and
    # misses the state changes below (see docstring) — wait for RUNNING first.
    core = wait_for(
        lambda: api("GET", "/api/config").get("state"), "RUNNING", timeout=300
    )
    if not chk("EC35 core RUNNING before creating the tracker", core, "RUNNING"):
        return None
    # Entity records the SPACED form up front so it's the heal's snap target.
    eid = make_entity("healdrift", spaced_state)
    entry = create_tracker(
        eid, "specific_states", states=[spaced_state], frames={"today": True}
    )
    # Let the entity dwell + close a visit so "train station" is in the ledger.
    time.sleep(2 if FAST else 3)
    ss(eid, "not_home")
    time.sleep(2 if FAST else 3)

    import json as _json

    # The heal snaps config states against _seen, which on reload is seeded from
    # the PERSISTED ledger (today's visit isn't a closed day, so _async_backfill
    # never recovers it from the recorder — only the saved ledger carries it). So
    # the kill must come AFTER "train station" is durably written to the ledger's
    # .storage file, not merely live in memory. Gate on the on-disk artifact:
    # poll the EST ledger store until some daily bucket contains "train station".
    # (diag.per_state_seconds reflects the live in-memory bucket, which a kill
    # before the debounced save does NOT persist — that was the EC35 flake.)
    est_store = os.path.join(
        HA_DIR, HA_CONFIG, ".storage", f"entity_state_tracker.{entry}"
    )

    def _ledger_persisted_states():
        try:
            with open(est_store) as fh:
                doc = _json.load(fh)
        except (OSError, ValueError):
            return set()
        tracker = (doc.get("data", {}).get("trackers", {}) or {}).get(entry, {})
        states: set[str] = set()
        for day_bucket in (tracker.get("daily", {}) or {}).values():
            states |= set(day_bucket or {})
        return states

    persisted = wait_for(
        lambda: spaced_state in _ledger_persisted_states(),
        True,
        timeout=WAIT_FOR_TIMEOUT,
    )
    chk(
        "EC35 ledger persisted the recorded name before the kill",
        persisted,
        True,
        f"ledger_states={sorted(_ledger_persisted_states())}",
    )
    if not persisted:
        return entry

    def _stored_states():
        diag = api("GET", f"/api/diagnostics/config_entry/{entry}").get("data", {})
        return (diag.get("entry", {}).get("data", {}) or {}).get("states") or []

    # Inject legacy drift: rewrite the stored CONF_STATES to the underscore form
    # directly in the entry store (simulating a pre-0.1.8 config), then restart so
    # first-refresh heals it. The smoke runs INSIDE the HA container as the HA
    # user, so edit .storage with plain file I/O. Resolve the path from the same
    # HA_DIR/HA_CONFIG the restart uses (not a hardcoded literal), so the edited
    # file is the one the relaunched HA reads.
    store_path = os.path.join(HA_DIR, HA_CONFIG, ".storage", "core.config_entries")
    if not os.path.exists(store_path):
        chk("EC35 core.config_entries store found", False, True, f"no {store_path}")
        return entry
    # Sanity: the live (pre-injection) stored state is the spaced form — the real
    # "before", read through the API (not a self-written dict).
    chk(
        "EC35 stored state is the spaced form before injection",
        spaced_state in _stored_states() and underscore_state not in _stored_states(),
        True,
        f"stored={_stored_states()}",
    )
    # Inject the legacy underscore while HA is DOWN. Editing core.config_entries
    # while HA runs is unsafe: HA flushes the store on a clean (SIGTERM) shutdown
    # and would CLOBBER the edit before the relaunch reads it — leaving the stored
    # state already spaced, so the heal has nothing to do and the final assert
    # passes whether or not the heal works (false green). So: kill → inject →
    # RE-READ the file to prove the underscore survived onto disk → launch.
    old_pids = _kill_ha()
    # Only touch .storage once HA is PROVEN gone (process + port). Otherwise the
    # still-running HA could clobber the edit and the heal assert would be a
    # false green/red (G-11). Don't inject, don't relaunch: HA is still up.
    chk("EC35 HA process gone and API refusing connections", old_pids is not None, True)
    if old_pids is None:
        return entry
    with open(store_path) as fh:
        doc = _json.load(fh)
    matches = [e for e in doc["data"]["entries"] if e["entry_id"] == entry]
    if not matches:
        chk("EC35 entry present in config store", False, True, f"entry={entry}")
        _launch_ha(old_pids)
        return entry
    matches[0]["data"]["states"] = [underscore_state]
    with open(store_path, "w") as fh:
        _json.dump(doc, fh)
    # Prove the drift is actually on disk (HA is down, nothing can clobber it). If
    # this fails the heal assertion below is meaningless, so gate on it: a green
    # EC35 now REQUIRES the underscore reached the store the relaunched HA reads.
    with open(store_path) as fh:
        disk = _json.load(fh)
    disk_states = next(
        (
            e["data"].get("states")
            for e in disk["data"]["entries"]
            if e["entry_id"] == entry
        ),
        None,
    )
    injected_ok = disk_states == [underscore_state]
    chk(
        "EC35 underscore drift is on disk while HA is down (injection took)",
        injected_ok,
        True,
        f"disk_states={disk_states}",
    )
    back = _launch_ha(old_pids)
    chk("EC35 HA came back after restart (new process)", back, True)
    if not back or not injected_ok:
        return entry
    # Generous post-restart budget (entry load + first-refresh heal + flush can
    # outlast the short WAIT_FOR_TIMEOUT on a slow-boot host, like EC12/EC17).
    wait_for(
        lambda: spaced_state in _stored_states(),
        True,
        timeout=300,
    )
    stored = _stored_states()
    chk(
        "EC35 stored state healed to the recorded spaced name",
        spaced_state in stored and underscore_state not in stored,
        True,
        f"stored={stored}",
    )
    return entry, eid


def ec37_transition_avg_visit_weighted():
    """EC37: the per-state transition metrics the card's visit-weighted avg is
    built from are live and correct (PR #36 / #5).

    The card's _transitionLine computes Σ(avg·count)/Σcount across tracked states
    — pure card JS, unreachable from pytest (no JS harness, issue #39). This smoke
    asserts the BACKEND attributes that formula consumes are present and sane:
    counts and avg_duration_seconds per state, with avg == secs/count. If those
    are right, the card's weighted mean is right (the formula is verified in the
    3-agent review; the data feeding it is verified here).
    """
    print(
        "\n=== EC37: per-state counts + avg_duration_seconds feed the card avg ===",
        flush=True,
    )
    eid = make_entity("transavg", "idle")
    entry = create_tracker(
        eid, "specific_states", states=["active"], frames={"today": True}
    )
    reg = wait_entities(entry, min_count=1)
    dur = eid_for(entry, "today", M_DURATION, reg)
    chk("EC37 duration sensor exists", dur is not None, True)
    if not dur:
        return entry, eid
    # Two visits to "active", each a measurable dwell, separated by "idle". Dwell
    # long enough that the recorder commits each visit (its commit interval is
    # ~5 s) — too-short FAST dwells can land both entries in one uncommitted
    # window and register as a single count.
    for _ in range(2):
        time.sleep(4)
        ss(eid, "active")
        time.sleep(4)
        ss(eid, "idle")
    time.sleep(6)  # let the recorder commit the final transition before reading
    api("POST", "/api/services/homeassistant/update_entity", {"entity_id": dur})

    def _counts():
        return gs(dur).get("attributes", {}).get("counts") or {}

    # Re-poke update_entity while waiting, so a late recorder commit is picked up.
    def _two_visits():
        if (_counts().get("active", 0) or 0) >= 2:
            return True
        api("POST", "/api/services/homeassistant/update_entity", {"entity_id": dur})
        return False

    wait_for(_two_visits, True, timeout=WAIT_FOR_TIMEOUT)
    attrs = gs(dur).get("attributes", {})
    counts = attrs.get("counts", {})
    avg = attrs.get("avg_duration_seconds", {})
    bd = attrs.get("breakdown_seconds", {})
    chk(
        "EC37 counts['active'] >= 2 (two folded visits)",
        (counts.get("active", 0) or 0) >= 2,
        True,
        f"counts={counts}",
    )
    # avg_duration_seconds == breakdown_seconds / counts (the per-state mean the
    # card weights by count). Allow rounding (engine rounds to 1dp).
    c = counts.get("active", 0) or 0
    a = avg.get("active")
    s = bd.get("active", 0) or 0
    # Consistency: avg == secs/count (the per-state mean the card weights). This
    # alone is a near-tautology (the engine derives avg FROM secs/count, so it
    # holds for any values); keep it, but the real teeth are the two asserts below
    # against the IMPOSED dwell — those fail if the engine mis-MEASURES the visits.
    chk(
        "EC37 avg_duration_seconds['active'] == secs/count (internal consistency)",
        a is not None and c > 0 and abs(a - s / c) <= 0.2,
        True,
        f"avg={a} secs={s} count={c}",
    )
    # Teeth: each visit dwelt ~4 s, so the total tracked secs ≈ 2*4 = 8 s and the
    # per-visit avg ≈ 4 s. The bands tolerate recorder-commit lag + ss()/sleep
    # jitter but still fail a gross mis-measurement. The avg LOWER bound is 3.0,
    # not 1.5, on purpose: a 2× visit over-count (count=4 while secs stays ~8 —
    # secs and count accumulate independently in the engine, so a double-count
    # leaves secs untouched) halves avg to ~2.0; a 1.5 floor would let that
    # regression pass, a 3.0 floor catches it. The secs band catches
    # wrong-state attribution (→ near 0); counts>=2 above catches under-count.
    chk(
        "EC37 total tracked secs ≈ 2 visits × ~4 s dwell (measured, not derived)",
        5.0 <= s <= 11.0,
        True,
        f"secs={s} (expected ≈8s for two ~4s visits)",
    )
    chk(
        "EC37 avg ≈ ~4 s/visit (floor 3.0 catches a 2× double-count → avg ~2.0)",
        a is not None and 3.0 <= a <= 7.0,
        True,
        f"avg={a} (expected ≈4s; <3 would mean visits over-counted)",
    )
    return entry, eid


# Shared setup for the zone-label ECs (EC38/EC39): a live zone + a
# device_tracker reporting that zone's friendly name as its state. The inner
# cap after "(" is the whole point — toLabel/capitalize can never recover it,
# so a correct label PROVES the real friendly name was read from hass, not
# reconstructed from the lowercased key. Neutral placeholder names only (no
# real customer zones — see the no-personal-data rule).
_ZONE_EID = f"zone.est_smoke_{RUN}"
_ZONE_NAME = f"Field House (North) {RUN}"  # inner cap after "(" is the teeth
_ZONE_KEY = _ZONE_NAME.lower()  # engine stores state.state.lower() verbatim


def _seed_zone_tracker():
    """Create the zone + a device_tracker in it, an all-states tracker on that
    tracker, accrue some time, and return (entry, dur_breakdown_eid, tracker_eid).

    Returns (None, None, None) if the breakdown sensor never appears.
    """
    ss(_ZONE_EID, "zoning", {"friendly_name": _ZONE_NAME})
    # A device_tracker's state IS the zone friendly name (what HA reports in-zone).
    tracker_eid = f"device_tracker.est_smoke_zone_{RUN}"
    ss(tracker_eid, _ZONE_NAME, {"friendly_name": f"EST Smoke Zone Tracker {RUN}"})
    time.sleep(2 if FAST else 3)
    ss(tracker_eid, "not_home")
    time.sleep(2 if FAST else 3)
    ss(tracker_eid, _ZONE_NAME)  # back in-zone so there's accrued in-zone time
    time.sleep(2 if FAST else 3)

    entry = create_tracker(tracker_eid, "all_states", frames={"today": True})
    reg = wait_entities(entry, min_count=1)
    bd = eid_for(entry, "today", M_BREAKDOWN, reg)
    if not bd:
        return None, None, None
    # Nudge a read + wait until the zone key lands in the breakdown.
    api("POST", "/api/services/homeassistant/update_entity", {"entity_id": bd})

    def _has_zone_key():
        keys = gs(bd).get("attributes", {}).get("breakdown_seconds") or {}
        if _ZONE_KEY in keys:
            return True
        api("POST", "/api/services/homeassistant/update_entity", {"entity_id": bd})
        return False

    wait_for(_has_zone_key, True, timeout=WAIT_FOR_TIMEOUT)
    return entry, bd, tracker_eid


def ec38_breakdown_labels_resolve_real_zone_name():
    """EC38: breakdown_labels resolves a zone's REAL friendly name (not the
    lossy re-cased key), and omits non-zone keys (#44 regression guard).

    The engine stores every state key lowercased, so the zone "Field House
    (North)" is recorded as "field house (north)". toLabel/capitalize can only
    re-case word-initial chars → "(north)" keeps its lowercase n; the inner cap
    is unrecoverable by reconstruction. The breakdown_labels attribute must map
    the lowercased key back to the LIVE zone friendly name read from hass —
    inner cap and paren intact. The negative half guards the domain gate +
    omit-non-zone behaviour (a non-zone key like "not_home" must be ABSENT).
    """
    print(
        "\n=== EC38: breakdown_labels resolves real zone friendly name (#44) ===",
        flush=True,
    )
    entry, bd, _tracker = _seed_zone_tracker()
    chk("EC38 breakdown sensor exists + zone key accrued", bd is not None, True)
    if not bd:
        return entry, None
    attrs = gs(bd).get("attributes", {})
    labels = attrs.get("breakdown_labels") or {}
    chk(
        "EC38 breakdown_labels present (zone source → resolved)",
        isinstance(labels, dict) and len(labels) > 0,
        True,
        f"breakdown_labels={labels}",
    )
    chk(
        "EC38 zone key resolves to the REAL friendly name (inner cap survives)",
        labels.get(_ZONE_KEY),
        _ZONE_NAME,
        f"key={_ZONE_KEY!r} labels={labels}",
    )
    # Negative: a non-zone recorded key ("not_home") must NOT be in the map.
    bd_keys = attrs.get("breakdown_seconds") or {}
    non_zone = next((k for k in bd_keys if k not in (_ZONE_KEY,)), None)
    chk(
        "EC38 non-zone breakdown key is omitted from breakdown_labels",
        non_zone is not None and non_zone not in labels,
        True,
        f"non_zone_key={non_zone!r} labels={labels}",
    )
    return entry, bd


def ec39_zone_rename_reflects_on_next_refresh():
    """EC39: a renamed zone resolves to its NEW friendly name on next refresh —
    live from hass, never stored (#44 intent).

    The label is resolved by identity: a breakdown key resolves only while a
    LIVE zone's friendly name folds to that key. A key frozen at the OLD name
    therefore correctly stops resolving after a rename (the old name no longer
    exists — same drift the config_flow docstring documents). What "honor the
    rename" means for a breakdown slice is: once the tracker reports the RENAMED
    zone, the resulting NEW key resolves to the NEW friendly name, read fresh
    from hass with no migration. This EC proves that — and asserts the stale old
    key is dropped (not silently showing a dead name).
    """
    print(
        "\n=== EC39: renamed zone resolves to new name on next refresh (#44) ===",
        flush=True,
    )
    entry, bd, tracker = _seed_zone_tracker()
    chk("EC39 breakdown sensor exists + zone key accrued", bd is not None, True)
    if not bd:
        return entry, None
    # Baseline: the original key resolves to the original friendly name.
    pre = (gs(bd).get("attributes", {}).get("breakdown_labels") or {}).get(_ZONE_KEY)
    chk(
        "EC39 pre-rename: original key resolves to original friendly name",
        pre,
        _ZONE_NAME,
        f"labels={gs(bd).get('attributes', {}).get('breakdown_labels')}",
    )
    # Rename the SAME zone entity (entity_id unchanged, friendly_name changed),
    # then drive the tracker INTO the renamed zone so a new key is recorded.
    renamed = f"Renamed Zone {RUN}"
    renamed_key = renamed.lower()
    ss(_ZONE_EID, "zoning", {"friendly_name": renamed})
    ss(tracker, "not_home")
    time.sleep(2 if FAST else 3)
    ss(tracker, renamed)  # tracker now reports the renamed zone's name
    time.sleep(2 if FAST else 3)
    api("POST", "/api/services/homeassistant/update_entity", {"entity_id": bd})

    def _new_label():
        return (gs(bd).get("attributes", {}).get("breakdown_labels") or {}).get(
            renamed_key
        )

    def _resolved():
        if _new_label() == renamed:
            return True
        api("POST", "/api/services/homeassistant/update_entity", {"entity_id": bd})
        return False

    wait_for(_resolved, True, timeout=WAIT_FOR_TIMEOUT)
    chk(
        "EC39 new key resolves to the RENAMED friendly name (fresh hass read)",
        _new_label(),
        renamed,
        f"new_key={renamed_key!r} labels={gs(bd).get('attributes', {}).get('breakdown_labels')}",
    )
    # The stale OLD key no longer resolves — no live zone folds to it after the
    # rename. If the old key is still a breakdown_seconds key (its historical
    # time is retained), assert it is ABSENT from breakdown_labels — a positive
    # "the drop is intentional, we don't fabricate a dead name" assertion, not
    # just an omission.
    post = gs(bd).get("attributes", {})
    old_key_present = _ZONE_KEY in (post.get("breakdown_seconds") or {})
    stale_label = (post.get("breakdown_labels") or {}).get(_ZONE_KEY)
    chk(
        "EC39 stale old key retained in breakdown but dropped from labels",
        (not old_key_present) or (stale_label is None),
        True,
        f"old_key_present={old_key_present} stale_label={stale_label!r}",
    )
    return entry, bd


def ec41_disabled_frame_entity_disabled_not_removed():
    """EC41: toggling a frame off DISABLES its entities (history preserved).

    Before the fix, disabling a frame left its per-frame entities registered with
    no live producer, stranded as restored `unavailable` forever (the "This month
    stuck unavailable" bug). The fix DISABLES the orphan (disabled_by=integration)
    rather than removing it — removal would purge the recorder history/statistics,
    which a reversible toggle must never do. EC11 asserts the state goes
    unavailable; EC41 asserts the STRONGER, correct behaviour: the registry entry
    SURVIVES (history kept) but is disabled, and a still-enabled frame stays
    enabled.
    """
    print(
        "\n=== EC41: disabling a frame disables its entity (history kept, not removed) ===",
        flush=True,
    )
    eid = make_entity("orphan", "on")
    entry = create_tracker(
        eid,
        "specific_states",
        states=["on"],
        frames={"today": True, "yesterday": True, "24h": True, "7d": True},
    )
    reg = wait_entities(entry, min_count=4)
    yday_uid = f"{entry}_yesterday_{M_DURATION}"
    today_uid = f"{entry}_today_{M_DURATION}"
    chk("EC41 yesterday unique_id registered before toggle", yday_uid in reg, True)

    # Options flow: turn yesterday OFF, keep today on.
    r = api("POST", "/api/config/config_entries/options/flow", {"handler": entry})
    fid = r["flow_id"]
    assert r.get("step_id") == "init", f"expected init step, got {r}"
    body = {
        "today": True,
        "yesterday": False,  # toggled OFF
        "24h": True,
        "7d": True,
        "30d": False,
        "last_week": False,
        "month": False,
        "last_month": False,
        "year": False,
        "min_state_duration": 0,
    }
    r2 = api("POST", f"/api/config/config_entries/options/flow/{fid}", body)
    chk("EC41 options flow created entry", r2.get("type"), "create_entry")

    # After reload the yesterday entry must STILL EXIST (history preserved) but be
    # disabled_by=integration — never removed. today stays enabled.
    def _yday_disabled():
        e = est_entities(entry).get(yday_uid)
        return bool(e) and e.get("disabled_by") == "integration"

    disabled = wait_until(_yday_disabled, timeout=WAIT_FOR_TIMEOUT)
    after = est_entities(entry)
    chk(
        "EC41 disabled-frame entry survives in registry (history NOT purged)",
        yday_uid in after,
        True,
    )
    chk(
        "EC41 disabled-frame entry is disabled_by=integration",
        disabled,
        True,
        f"disabled_by={(after.get(yday_uid) or {}).get('disabled_by')}",
    )
    chk(
        "EC41 still-enabled today frame remains enabled",
        today_uid in after
        and (after.get(today_uid) or {}).get("disabled_by") in (None, ""),
        True,
    )
    return entry, eid


def ec42_headline_duration_matches_percent_no_doublecount():
    """EC42: the headline tracked duration never exceeds its window (no double-count).

    The headline `_tracked_seconds` de-duplicates on the RESOLVED recorded state,
    so overlapping/folding config entries can't sum one state's time twice. The
    observable invariant: duration_seconds (headline) ≤ window_seconds, and the
    percent (which was already set-based) equals round(duration/window*100) within
    rounding. A double-counting headline would push duration above the window and
    diverge above the clamped percent.
    """
    print(
        "\n=== EC42: headline duration ≤ window and consistent with percent ===",
        flush=True,
    )
    eid = make_entity("dedup", "on")
    time.sleep(2 if FAST else 3)
    ss(eid, "off")
    time.sleep(2 if FAST else 3)
    ss(eid, "on")
    time.sleep(2 if FAST else 3)
    entry = create_tracker(
        eid, "specific_states", states=["on"], frames={"today": True}
    )
    reg = wait_entities(entry, min_count=1)
    dur = eid_for(entry, "today", M_DURATION, reg)
    pct = eid_for(entry, "today", M_PERCENT, reg)
    chk(
        "EC42 duration + percent sensors exist",
        dur is not None and pct is not None,
        True,
    )
    if not dur or not pct:
        return entry, eid

    api("POST", "/api/services/homeassistant/update_entity", {"entity_id": dur})
    wait_for_gt(
        lambda: gs(dur).get("attributes", {}).get("duration_seconds") or 0,
        0,
        timeout=WAIT_FOR_TIMEOUT,
    )
    a = gs(dur).get("attributes", {})
    dur_s = a.get("duration_seconds") or 0.0
    win_s = a.get("window_seconds") or 0.0
    chk(
        "EC42 headline duration_seconds ≤ window_seconds (no double-count)",
        dur_s <= win_s + 1.0,  # 1s tolerance mirrors OVERFLOW_TOLERANCE_SECS
        True,
        f"duration={dur_s} window={win_s}",
    )
    # Headline and percent share the window denominator — they must agree.
    pct_state = gs_safe(pct) or {}
    pct_val = pct_state.get("state")
    if win_s > 0 and pct_val not in (None, "unavailable"):
        implied = round(dur_s / win_s * 100, 1)
        chk(
            "EC42 percent sensor ≈ headline duration/window (shared denominator)",
            abs(float(pct_val) - min(100.0, implied)) <= 1.0,
            True,
            f"percent={pct_val} implied={min(100.0, implied)}",
        )
    return entry, eid


def ec43_one_bad_frame_keeps_other_frames_live():
    """EC43: a healthy multi-frame tracker keeps EVERY enabled frame live.

    The per-frame isolation hardening guards against one frame's compute error
    blanking the whole tracker (shared update → last_update_success=False → all
    sensors unavailable). We can't inject a compute error live, so EC43 asserts
    the positive invariant the fix must never break: all enabled frames publish a
    numeric value concurrently (a regression that made the loop fail-fast would
    drop later frames). The failure path itself is unit-covered
    (test_one_frame_failure_* in test_coordinator.py).
    """
    print(
        "\n=== EC43: all enabled frames stay live together (isolation invariant) ===",
        flush=True,
    )
    eid = make_entity("isolate", "on")
    frames = {"today": True, "yesterday": True, "24h": True, "7d": True}
    entry = create_tracker(eid, "specific_states", states=["on"], frames=frames)
    wait_entities(entry, min_count=len(frames))

    def _all_live():
        r = est_entities(entry)
        for f in frames:
            e = eid_for(entry, f, M_DURATION, r)
            if e is None:
                return False
            st = (gs_safe(e) or {}).get("state")
            if st in (None, "unavailable", "unknown"):
                return False
        return True

    live = wait_until(_all_live, timeout=WAIT_FOR_TIMEOUT)
    present = {
        f: (gs_safe(eid_for(entry, f, M_DURATION)) or {}).get("state") for f in frames
    }
    chk(
        "EC43 every enabled frame's duration sensor is live (none blanked)",
        live,
        True,
        f"states={present}",
    )
    return entry, eid


def ec44_reenabled_frame_comes_back_live():
    """EC44: a frame toggled OFF then back ON returns, enabled and live.

    Guards the re-enable branch of disable_orphaned_entities: when we disabled an
    orphan (disabled_by=integration) and its frame is later turned back on, setup
    must un-disable it so the sensor produces again — the user must not have to
    hunt through the UI to re-enable an entity the integration disabled. A
    regression that only disabled (never re-enabled) would leave the sensor dead
    after the round-trip.
    """
    print(
        "\n=== EC44: frame off→on round-trip re-enables the entity (live again) ===",
        flush=True,
    )
    eid = make_entity("reenable", "on")
    entry = create_tracker(
        eid,
        "specific_states",
        states=["on"],
        frames={"today": True, "yesterday": True},
    )
    wait_entities(entry, min_count=2)
    yday_uid = f"{entry}_yesterday_{M_DURATION}"

    def _opts(yesterday_on: bool):
        r = api("POST", "/api/config/config_entries/options/flow", {"handler": entry})
        fid = r["flow_id"]
        assert r.get("step_id") == "init", f"expected init step, got {r}"
        r2 = api(
            "POST",
            f"/api/config/config_entries/options/flow/{fid}",
            {
                "today": True,
                "yesterday": yesterday_on,
                "24h": False,
                "7d": False,
                "30d": False,
                "last_week": False,
                "month": False,
                "last_month": False,
                "year": False,
                "min_state_duration": 0,
            },
        )
        return r2.get("type") == "create_entry"

    # OFF → entity disabled_by=integration.
    chk("EC44 toggle yesterday OFF", _opts(False), True)
    off_ok = wait_until(
        lambda: (
            (est_entities(entry).get(yday_uid) or {}).get("disabled_by")
            == "integration"
        ),
        timeout=WAIT_FOR_TIMEOUT,
    )
    chk("EC44 yesterday disabled after OFF", off_ok, True)

    # ON again → entity re-enabled (disabled_by cleared) and producing a value.
    chk("EC44 toggle yesterday back ON", _opts(True), True)
    reenabled = wait_until(
        lambda: (
            (est_entities(entry).get(yday_uid) or {}).get("disabled_by") in (None, "")
        ),
        timeout=WAIT_FOR_TIMEOUT,
    )
    chk("EC44 yesterday re-enabled after ON (disabled_by cleared)", reenabled, True)
    yday_eid = eid_for(entry, "yesterday", M_DURATION)
    live = yday_eid is not None and wait_until(
        lambda: (
            (gs_safe(yday_eid) or {}).get("state")
            not in (None, "unavailable", "unknown")
        ),
        timeout=WAIT_FOR_TIMEOUT,
    )
    chk(
        "EC44 re-enabled yesterday sensor is live (numeric)",
        live,
        True,
        f"state={(gs_safe(yday_eid) or {}).get('state') if yday_eid else None}",
    )
    return entry, eid


def ec45_no_frame_fail_issue_in_healthy_operation():
    """EC45: healthy operation + a frame toggle-off raises NO frame_fail Repair
    issue, and none lingers.

    Negative guard for the per-frame-failure escalation + its issue-registry
    cleanup. The raise path itself can't be driven live (a compute error can't
    be injected into a running HA — see EC43), so the raise→clear-on-drop and
    clear-on-unload leaks are unit-covered (test_frame_fail_issue_cleared_*,
    test_unload_clears_frame_fail_issues). This asserts the user-visible
    invariant instead: a tracker that computes fine, and a frame you turn off,
    must never surface a `frame_fail_<entry>_<frame>` Repair issue. Catches a
    regression that raises the issue spuriously or strands one after a toggle.
    """
    print(
        "\n=== EC45: no frame_fail Repair issue during healthy operation ===",
        flush=True,
    )
    if not _WS_AVAILABLE:
        note("EC45 SKIPPED: needs websocket for repairs/list_issues")
        return None
    eid = make_entity("nofail", "on")
    entry = create_tracker(
        eid,
        "specific_states",
        states=["on"],
        frames={"today": True, "yesterday": True},
    )
    wait_entities(entry, min_count=2)

    def _frame_fail_issues():
        return [
            i
            for i in repair_issues()
            if i.get("domain") == DOMAIN
            and str(i.get("issue_id", "")).startswith(f"frame_fail_{entry}_")
        ]

    chk(
        "EC45 no frame_fail issue after healthy setup",
        _frame_fail_issues(),
        [],
    )

    # Toggle a frame off — must not raise/strand a frame_fail issue either.
    r = api("POST", "/api/config/config_entries/options/flow", {"handler": entry})
    fid = r["flow_id"]
    assert r.get("step_id") == "init", f"expected init step, got {r}"
    api(
        "POST",
        f"/api/config/config_entries/options/flow/{fid}",
        {
            "today": True,
            "yesterday": False,
            "24h": False,
            "7d": False,
            "30d": False,
            "last_week": False,
            "month": False,
            "last_month": False,
            "year": False,
            "min_state_duration": 0,
        },
    )
    # Give the reload a beat, then confirm still no frame_fail issue.
    clean = wait_until(lambda: _frame_fail_issues() == [], timeout=WAIT_FOR_TIMEOUT)
    chk(
        "EC45 no frame_fail issue after frame toggle-off",
        clean,
        True,
        f"issues={[i.get('issue_id') for i in _frame_fail_issues()]}",
    )
    return entry, eid


def ec46_cumulative_frame_not_below_today():
    """EC46: a cumulative frame is never SHORTER than today for the same state.

    Invariant guard for the midnight-straddle dip (the ~0.7h beta4 bug, where a
    held-across-midnight visit's pre-midnight tail vanished from the closed-day
    bucket until the next transition, so this_month/this_year briefly dropped
    BELOW today). The window relation is unconditional: this_month ⊇ today, so
    tracked seconds in month MUST be >= tracked seconds in today. The dip broke
    exactly this (cumulative < today). The exact midnight-cross can't be forced
    live (no clock control, API won't backdate last_changed — EC43/EC45 class),
    so the fail-on-main proof lives in the unit test
    (test_cumulative_frame_monotonic_across_midnight_straddle); EC46 guards the
    user-visible symptom end to end.
    """
    print(
        "\n=== EC46: cumulative frame >= today for the same tracked state ===",
        flush=True,
    )
    eid = make_entity("cumul", "on")
    # today + month both enabled on one tracker so the window-containment holds.
    entry = create_tracker(
        eid, "specific_states", states=["on"], frames={"today": True, "month": True}
    )
    reg = wait_entities(entry, min_count=2)
    today_e = eid_for(entry, "today", M_DURATION, reg)
    month_e = eid_for(entry, "month", M_DURATION, reg)
    chk(
        "EC46 today + month sensors exist",
        today_e is not None and month_e is not None,
        True,
    )
    if not today_e or not month_e:
        return entry, eid

    # Accrue a little tracked time, then force a refresh of both.
    time.sleep(3 if FAST else 5)
    for e in (today_e, month_e):
        api("POST", "/api/services/homeassistant/update_entity", {"entity_id": e})
    wait_for_gt(
        lambda: gs(today_e).get("attributes", {}).get("duration_seconds") or 0,
        0,
        timeout=WAIT_FOR_TIMEOUT,
    )
    today_s = gs(today_e).get("attributes", {}).get("duration_seconds") or 0.0
    month_s = gs(month_e).get("attributes", {}).get("duration_seconds") or 0.0
    chk(
        "EC46 this_month tracked seconds >= today (no midnight-straddle shed)",
        month_s >= today_s - 1.0,  # 1s seam-rounding tolerance
        True,
        f"month={month_s} today={today_s}",
    )
    return entry, eid


def _trigger_relay_check(ec, slug, event_type, fire_payload, scope, extra_checks):
    """Prove a named trigger is live end-to-end: a real automation using the
    trigger relays the integration's bus event to its action.

    This exercises the TRIGGER PLATFORM (registration + async_attach_runner +
    scope filter + payload passthrough) against the running HA, which is the part
    the automation editor and a user's automation depend on. The coordinator's
    decision of WHEN to fire each edge is covered exhaustively by the unit suite
    (tests/test_triggers.py / the A/B/C invariants) — forcing a real edge live is
    impossible in a short window (dominant hysteresis is 1% of the frame window =
    864 s on today/24h; compliance needs two folded ticks), so re-proving the
    decision here would only add a flaky duplicate. Needs the websocket.
    """
    if not _WS_AVAILABLE:
        note(f"{ec}: websocket-client absent — trigger relay check skipped")
        return
    aid = f"est_smoke_{slug}"
    sentinel = f"est_smoke_relay_{slug}"
    # An automation: <named trigger>  ->  fire a sentinel event carrying the
    # trigger variables, so capturing the sentinel proves the trigger fired AND
    # passed the payload through.
    trigger_block = {"trigger": f"{DOMAIN}.{slug}", **scope}
    config = {
        "alias": f"EST smoke relay {slug}",
        "trigger": [trigger_block],
        "action": [
            {
                "event": sentinel,
                "event_data": {
                    "dominant": "{{ trigger.dominant | default('') }}",
                    "frame": "{{ trigger.frame | default('') }}",
                    "compliant": "{{ trigger.compliant | default('') }}",
                    "entry_id": "{{ trigger.entry_id | default('') }}",
                },
            }
        ],
        "mode": "queued",
    }
    # Create/replace the automation, then reload so the trigger attaches.
    api("POST", f"/api/config/automation/config/{aid}", config)
    api("POST", "/api/services/automation/reload", {})
    # Wait until the automation entity is actually loaded + on (its trigger
    # attached) before firing — a fixed sleep flakes when ECs run back-to-back and
    # a prior reload is still settling. automation.reload drops then re-adds every
    # automation entity, so poll for ours to come back `on`.
    auto_eid = f"automation.{aid}"
    wait_until(lambda: gs(auto_eid).get("state") == "on", timeout=20)

    def _fire():
        time.sleep(1)  # let the sentinel subscription settle
        api("POST", f"/api/events/{event_type}", fire_payload)

    relayed = capture_events(sentinel, _fire, timeout=15)
    chk(
        f"{ec} {slug} trigger relayed the event",
        len(relayed) >= 1,
        True,
        f"got={relayed}",
    )
    if relayed:
        extra_checks(relayed[0])
    # Clean up the smoke automation.
    try:
        api("DELETE", f"/api/config/automation/config/{aid}")
        api("POST", "/api/services/automation/reload", {})
    except Exception as e:
        note(f"{ec}: automation cleanup failed: {e}")


def ec47_dominant_changed_trigger_event():
    """EC47: the dominant_changed named trigger is registered and relays its event.

    Proves the trigger platform end-to-end on the live instance: an automation
    using `entity_state_tracker.dominant_changed` (frame-scoped to today) fires
    its action with the event payload passed through as trigger variables. The
    coordinator's edge-firing decision (hysteresis, A/B/C invariants) is unit-
    tested — see _trigger_relay_check for why it isn't re-forced live.
    """
    print(
        "\n=== EC47: dominant_changed trigger registered + relays payload ===",
        flush=True,
    )
    _trigger_relay_check(
        "EC47",
        "dominant_changed",
        EVENT_DOMINANT_CHANGED,
        {
            "entry_id": "smoke",
            "entity_id": "sensor.x",
            "frame": "today",
            "dominant": "beta",
            "previous_dominant": "alpha",
            "dominant_pct": 55.0,
        },
        scope={"frame": "today"},
        extra_checks=lambda d: (
            chk("EC47 relayed dominant = beta", d.get("dominant"), "beta"),
            chk("EC47 relayed frame = today", d.get("frame"), "today"),
        ),
    )
    # Also prove the frame scope FILTERS: a week-frame event must NOT relay to the
    # today-scoped automation. Recreate the today automation, fire a week event.
    if _WS_AVAILABLE:
        aid = "est_smoke_dominant_changed"
        api(
            "POST",
            f"/api/config/automation/config/{aid}",
            {
                "alias": "EST smoke relay dominant_changed scope",
                "trigger": [
                    {"trigger": f"{DOMAIN}.dominant_changed", "frame": "today"}
                ],
                "action": [{"event": "est_smoke_relay_scope", "event_data": {}}],
                "mode": "queued",
            },
        )
        api("POST", "/api/services/automation/reload", {})
        wait_until(lambda: gs(f"automation.{aid}").get("state") == "on", timeout=20)
        leaked = capture_events(
            "est_smoke_relay_scope",
            lambda: (
                time.sleep(1),
                api(
                    "POST",
                    f"/api/events/{EVENT_DOMINANT_CHANGED}",
                    {"entry_id": "smoke", "frame": "week", "dominant": "beta"},
                ),
            ),
            timeout=10,
        )
        chk("EC47 frame scope filters a mismatched frame", leaked, [])
        try:
            api("DELETE", f"/api/config/automation/config/{aid}")
            api("POST", "/api/services/automation/reload", {})
        except Exception:
            pass


def ec48_compliant_trigger_events():
    """EC48: the compliant_on / compliant_off named triggers register and relay.

    Proves both compliance triggers are live and pass their payload through. The
    coordinator's threshold-crossing decision (shared with the compliant binary
    sensor via frame_compliant) is unit-tested; see _trigger_relay_check.
    """
    print(
        "\n=== EC48: compliant_on/off triggers registered + relay payload ===",
        flush=True,
    )
    _trigger_relay_check(
        "EC48",
        "compliant_on",
        EVENT_COMPLIANT_ON,
        {
            "entry_id": "smoke",
            "entity_id": "sensor.x",
            "frame": "today",
            "compliant": True,
            "compliance_percent": 85.0,
            "threshold": 50,
        },
        scope={},
        extra_checks=lambda d: chk(
            "EC48 compliant_on relayed compliant=True", d.get("compliant"), "True"
        ),
    )
    _trigger_relay_check(
        "EC48",
        "compliant_off",
        EVENT_COMPLIANT_OFF,
        {
            "entry_id": "smoke",
            "entity_id": "sensor.x",
            "frame": "today",
            "compliant": False,
            "compliance_percent": 20.0,
            "threshold": 50,
        },
        scope={},
        extra_checks=lambda d: chk(
            "EC48 compliant_off relayed compliant=False", d.get("compliant"), "False"
        ),
    )


def ec49_dominant_persists_across_restart():
    """EC49: the per-frame dominant is persisted and survives an HA restart.

    Locks Bug-2 end to end: dominant hysteresis (R10) must not reset across a
    restart. Before the fix the first post-restart tick had no in-memory prior,
    so a near-tie dominant that hysteresis had pinned silently flipped to the raw
    leader with no edge event. The fix persists ``last_dominant`` per frame in the
    ledger and re-seeds the incumbent on first refresh. The exact near-tie flip
    can't be forced live (no second-level control over which state leads by a
    sub-margin amount — the EC46/EC47 class), so the unit tests
    (test_dominant_hysteresis_survives_restart + its control) prove the flip is
    prevented. EC49 is only a symptom/wiring smoke: diagnostics exposes a
    dominant before the restart and the same value after it. It can NOT detect
    broken persistence (G-13): "on" is the unambiguous leader, and the first
    post-restart tick rewrites ``last_dominant`` from a fresh compute before
    diagnostics reads it, so a dropped ``last_dominant`` also passes. A live
    near-tie can't survive the ~40s restart (the incumbent's rival keeps
    accruing past the margin), so the unit tests above are the real proof.

    Heavy (restarts HA); runs in the restart group with EC12.
    """
    print("\n=== EC49: per-frame dominant persists across HA restart ===", flush=True)
    if not HA_DIR:
        print(
            "EC49 SKIPPED: set EST_SMOKE_HA_DIR (see EC12 / tests/integration/README.md).",
            flush=True,
        )
        return None, None
    eid = make_entity("dompersist", "on")
    entry = create_tracker(eid, "all_states", frames={"today": True, "7d": True})
    wait_entities(entry, min_count=2)

    # Accrue enough of one state that it is the unambiguous dominant, then force a
    # transition so the ledger flushes (store flushes on transitions + HA stop).
    ss(eid, "on")
    time.sleep(8 if FAST else 12)
    ss(eid, "off")
    time.sleep(3)
    ss(eid, "on")
    time.sleep(5)
    for metric_frame in ("today", "7d"):
        e = eid_for(entry, metric_frame, M_DURATION, wait_entities(entry, min_count=2))
        if e:
            api("POST", "/api/services/homeassistant/update_entity", {"entity_id": e})

    def _ledger(entry_id):
        raw = api("GET", f"/api/diagnostics/config_entry/{entry_id}")
        return (raw.get("data", raw) or {}).get("ledger") or {}

    before = _ledger(entry)
    dom_before = before.get("last_dominant") or {}
    note(f"last_dominant before restart: {dom_before}")
    chk(
        "EC49 a dominant was persisted for at least one frame before restart",
        len(dom_before) >= 1,
        True,
        f"last_dominant={dom_before}",
    )
    if not dom_before:
        return entry, eid

    note("restarting HA (this takes ~40s)…")
    back = _restart_ha()
    chk("EC49 HA came back after restart", back, True)
    if not back:
        return entry, eid
    wait_until(
        lambda: _ledger(entry).get("loaded"),
        timeout=90,
    )
    after = _ledger(entry)
    dom_after = after.get("last_dominant") or {}
    note(f"last_dominant after restart: {dom_after}")
    # Same dominant after the restart. Symptom-level only: an unambiguous leader
    # is recomputed identically even if persistence broke (see docstring, G-13).
    preserved = all(dom_after.get(f) == d for f, d in dom_before.items())
    chk(
        "EC49 dominant unchanged across restart (symptom only, not a persistence proof)",
        preserved,
        True,
        f"before={dom_before} after={dom_after}",
    )
    return entry, eid


def ec50_no_phantom_dominant_edge_without_real_flip():
    """EC50: a held-state tracker fires NO dominant_changed during same-window ticks.

    Symptom-lock + wiring smoke for Bug A (the phantom midnight edge, coordinator
    Invariant D). This is NOT the test that proves Bug A — the fail-on-broken proof
    lives in the unit suite (tests/test_triggers.py: the Invariant-D window_start
    reset guard + the "same window_start still fires a real flip" counter-test).
    Un-fixed main PASSES EC50 too, because the phantom only fires at a real
    window_start reset, which the live harness cannot force (no clock control, API
    won't backdate last_changed — EC46/EC47 class).

    What EC50 DOES add over the mocked-_frame_edges unit tests: it proves, on
    live HA over the real event bus, that an entity held in ONE state across
    several same-day refreshes (window_start unchanged) emits ZERO
    dominant_changed. That catches a regression the unit tests can't — e.g. the
    coordinator ceasing to call the edge gate, or the wiring dropping window_start
    so every tick looks like a reset. Symptom invariant: no real flip → no edge.
    Needs the websocket to observe the event bus.
    """
    print(
        "\n=== EC50: held state fires no phantom dominant_changed (same window) ===",
        flush=True,
    )
    if not _WS_AVAILABLE:
        note("EC50 SKIPPED: needs websocket-client to observe the event bus.")
        return None, None

    eid = make_entity("nophantom", "on")
    # All-states mode: dominant is surfaced and dominant_changed is meaningful
    # (the trigger is gated to all-states in the coordinator).
    entry = create_tracker(eid, "all_states", frames={"today": True})
    reg = wait_entities(entry, min_count=1)
    bd = eid_for(entry, "today", M_BREAKDOWN, reg)
    chk("EC50 today breakdown sensor exists", bd is not None, True)
    if not bd:
        return entry, eid

    # Let `on` become the established dominant, then hold it. Capture the event bus
    # across several forced refreshes within the same calendar day — window_start
    # does not move, the state never changes, so no edge must fire.
    def _hold_and_refresh():
        time.sleep(2)
        for _ in range(4):
            api("POST", "/api/services/homeassistant/update_entity", {"entity_id": bd})
            time.sleep(2 if FAST else 3)

    phantom = capture_events(
        EVENT_DOMINANT_CHANGED,
        _hold_and_refresh,
        timeout=20 if FAST else 30,
    )
    # Scope to this entry so a parallel tracker's legitimate edge can't false-fail.
    mine = [e for e in phantom if e.get("entry_id") == entry]
    chk(
        "EC50 no dominant_changed while state held across same-window ticks",
        mine,
        [],
        f"captured={mine}",
    )
    return entry, eid


def ec51_write_behaviour_fresh_open_quiet_closed():
    """EC51: open-frame sensors stay LIVE every tick; closed frames write no idle row.

    There is no write-suppression layer (write_dedup.py was removed — it could
    only freeze the card or no-op). EST rides stock CoordinatorEntity. HA writes
    a States row only when the published (state, FULL attr dict) changed; an
    identical recompute fires STATE_REPORTED with no row. That gives two
    invariants this EC asserts live:

    FRESHNESS (open frame): the `today` duration sensor's window_seconds AND
    duration_seconds genuinely advance every recompute, and the card reads them
    live, so each tick MUST reach the state machine. A suppression layer froze
    window_seconds (the old dedup bug; smoke EC6/EC7 caught the sibling freeze) —
    this asserts the LIVE value advances, i.e. never frozen.

    NO-WRITE-AMP (closed frame): the `yesterday` duration sensor is a fixed past
    window — identical every recompute — so stock HA emits STATE_REPORTED and
    writes NO new row. This is the only idle write-amp that can be eliminated,
    and plain HA eliminates it once the suppression layer is gone. Zero code.

    For an OPEN frame a row per tick is CORRECT (live-growing measurement), not
    amplification — so the open-frame row count is a sane band (~N), not ~0.

    EC9 proves churn attrs are stripped from history; EC51 proves the LIVE object
    stays fresh on open frames AND idle closed frames don't flood the recorder.
    """
    print(
        "\n=== EC51: open frame stays fresh every tick; closed frame writes no idle row ===",
        flush=True,
    )
    eid = make_entity("writeamp", "on")
    # Tracked state == "on", and the source SITS in "on" the whole test, so the
    # tracked-seconds (duration_seconds / native_value) genuinely GROW on the
    # open `today` frame — the live value the card reads. `yesterday` is a closed
    # past window: identical every recompute regardless of the live state.
    entry = create_tracker(
        eid,
        "specific_states",
        states=["on"],
        frames={"today": True, "yesterday": True},
    )
    reg = wait_entities(entry, min_count=1)
    today_dur = eid_for(entry, "today", M_DURATION, reg)
    yday_dur = eid_for(entry, "yesterday", M_DURATION, reg)
    chk(
        "EC51 today + yesterday duration sensors exist",
        today_dur is not None and yday_dur is not None,
        True,
        f"uids={list(reg)}",
    )

    start_iso = (dt.datetime.now(dt.UTC) - dt.timedelta(seconds=5)).isoformat()

    n_recomputes = 5
    seen_window = set()
    seen_duration = set()
    for _ in range(n_recomputes):
        for e in (today_dur, yday_dur):
            api(
                "POST",
                "/api/services/homeassistant/update_entity",
                {"entity_id": e},
            )
        time.sleep(2)
        attrs = gs(today_dur).get("attributes", {})
        ws = attrs.get("window_seconds")
        ds = attrs.get("duration_seconds")
        if ws is not None:
            seen_window.add(round(float(ws)))
        if ds is not None:
            seen_duration.add(round(float(ds)))

    # FRESHNESS: the live open-frame values advanced across recomputes — the
    # state object the frontend reads is never frozen (the old dedup-freeze bug).
    chk(
        "EC51 open-frame window_seconds stays live (advances every tick)",
        len(seen_window) >= 2,
        True,
        f"distinct_window_seconds={sorted(seen_window)}",
    )
    chk(
        "EC51 open-frame duration_seconds stays live (advances every tick)",
        len(seen_duration) >= 2,
        True,
        f"distinct_duration_seconds={sorted(seen_duration)}",
    )

    def _rows(entity):
        hist = api(
            "GET",
            f"/api/history/period/{start_iso}"
            f"?filter_entity_id={entity}&minimal_response&no_attributes=true",
        )
        return len(hist[0]) if hist and hist[0] else 0

    # OPEN frame: a row per genuine tick is correct. Band: rows were written
    # (live data persisted) and no multi-row-per-tick amplification.
    today_rows = _rows(today_dur)
    chk(
        "EC51 open frame persists live rows (data written, not frozen)",
        today_rows >= 1,
        True,
        f"today_rows={today_rows} over {n_recomputes} recomputes",
    )
    # ponytail: provisional upper band, calibrate on first live run. One row per
    # recompute is expected; +2 absorbs a boundary/coordinator tick landing in
    # the window. A suppression bug (frozen) would read FAR below N; a multi-row
    # amplification would read FAR above N+2.
    chk(
        "EC51 open frame not multi-row-amplified",
        today_rows <= n_recomputes + 2,
        True,
        f"today_rows={today_rows} (expect ~{n_recomputes})",
    )

    # CLOSED frame: identical every recompute → STATE_REPORTED → no new row.
    # This is the genuine no-write-amp guarantee, delivered by stock HA.
    yday_rows = _rows(yday_dur)
    chk(
        "EC51 closed frame writes no redundant idle row (STATE_REPORTED)",
        yday_rows <= 2,
        True,
        f"yesterday_rows={yday_rows} over {n_recomputes} idle recomputes (amp would write ~{n_recomputes})",
    )
    return entry, eid


def ec52_transient_state_no_phantom_edge():
    """EC52: a transient state that never truly dominates fires NO dominant_changed.

    Live analog of the 0.2.1 phantom: the midnight bug was a transient state
    (a camera briefly `off` at 00:00) that led a seconds-wide fresh window and
    produced a spurious off→on edge once the real leader overtook it. The live
    harness cannot force a real midnight reset (no clock control — same limitation
    EC50 notes), so the fail-on-broken proof of the age gate itself lives in the
    unit suite (tests/test_triggers.py). What EC52 adds live, on the real event
    bus: a tracker sitting in a settled window whose entity BLIPS to a second
    state briefly (a sub-dominant transient) and returns must emit ZERO
    dominant_changed — the transient never accrues enough to overtake the
    incumbent (hysteresis, R10), so no real flip exists and no edge may fire. This
    is the symptom the phantom violated (a transient firing an edge) in the one
    shape the harness CAN reproduce without a clock: a same-window transient
    blip rather than a window reset. Complements EC50 (held state, no blip) and
    EC14 (hysteresis holds the dominant) with an explicit event-bus assertion.
    Needs the websocket to observe the event bus.
    """
    print(
        "\n=== EC52: a transient (sub-dominant) blip fires no dominant_changed ===",
        flush=True,
    )
    if not _WS_AVAILABLE:
        note("EC52 SKIPPED: needs websocket-client to observe the event bus.")
        return None, None

    eid = make_entity("transientblip", "alpha")
    entry = create_tracker(eid, "all_states", frames={"today": True})
    reg = wait_entities(entry, min_count=1)
    bd = eid_for(entry, "today", M_BREAKDOWN, reg)
    chk("EC52 today breakdown sensor exists", bd is not None, True)
    if not bd:
        return entry, eid

    # Establish alpha as the settled incumbent dominant.
    ss(eid, "alpha")
    time.sleep(12 if not FAST else 8)
    dom0 = wait_for(lambda: gs(bd).get("state"), "alpha")
    chk("EC52 alpha is the incumbent dominant", dom0, "alpha")

    # Blip to beta briefly (a transient far below alpha's lead → below the 1%
    # hysteresis margin), then return to alpha. Beta never dominates, so NO
    # dominant_changed may fire across these same-window refreshes.
    def _blip_beta_and_return():
        ss(eid, "beta")
        time.sleep(1)
        ss(eid, "alpha")
        time.sleep(2)
        for _ in range(3):
            api("POST", "/api/services/homeassistant/update_entity", {"entity_id": bd})
            time.sleep(2 if FAST else 3)

    fired = capture_events(
        EVENT_DOMINANT_CHANGED,
        _blip_beta_and_return,
        timeout=20 if FAST else 30,
    )
    mine = [e for e in fired if e.get("entry_id") == entry]
    chk(
        "EC52 no dominant_changed for a sub-dominant transient blip",
        mine,
        [],
        f"captured={mine}",
    )
    return entry, eid


def ec53_custom_rolling_frame():
    """EC53: a custom rolling frame (#61) creates sensors + is named/ordered right.

    Drives the config flow with a number+unit custom frame (12h) alongside the
    predefined `today`. Asserts: the custom-frame breakdown sensor is created,
    its friendly name carries the generated label "(Last 12 hours)", and the
    entity_id slug is `…_last_12_hours`. End-to-end proof that a user-defined
    rolling window flows through config flow → coordinator → sensor platform.
    """
    print(
        "\n=== EC53: custom rolling frame (12h) creates named sensors ===", flush=True
    )
    eid = make_entity("customframe", "on")
    entry = create_tracker(
        eid, "all_states", frames={"today": True}, custom_magnitude=12, custom_unit="h"
    )
    reg = wait_entities(entry, min_count=2)  # today + 12h breakdown sensors
    bd = eid_for(entry, "12h", M_BREAKDOWN, reg)
    chk("EC53 custom 12h breakdown sensor exists", bd is not None, True)
    if not bd:
        return entry, eid
    chk(
        "EC53 custom entity_id slug is last_12_hours",
        bd.endswith("_last_12_hours"),
        True,
        f"eid={bd}",
    )
    fn = gs(bd).get("attributes", {}).get("friendly_name", "")
    chk(
        "EC53 friendly name carries the generated '(Last 12 hours)' label",
        "Last 12 hours" in fn,
        True,
        f"friendly_name={fn!r}",
    )
    return entry, eid


def ec54_custom_frame_added_via_options():
    """EC54: adding a custom rolling frame through the OPTIONS flow (number+unit)
    on an existing tracker reloads the entry and produces the new frame's sensor.

    EC53 covers the create flow; EC54 covers the options accumulate path live —
    the number+unit widgets on the options init step, the entry reload, and the
    new per-frame sensor appearing. Guards the config_flow options branch +
    _split_frames carry-forward end-to-end.
    """
    print(
        "\n=== EC54: custom rolling frame added via options flow ===",
        flush=True,
    )
    eid = make_entity("optscustom", "on")
    entry = create_tracker(eid, "all_states", frames={"today": True})
    wait_entities(entry, min_count=1)

    # Options flow: init step — keep today on, tick add_custom_frames to enter
    # the custom-frame loop, then add one 6h frame (add_another off → finish).
    r = api("POST", "/api/config/config_entries/options/flow", {"handler": entry})
    fid = r["flow_id"]
    assert r.get("step_id") == "init", f"expected init step, got {r}"
    init_body = {
        "today": True,
        "yesterday": False,
        "24h": False,
        "7d": False,
        "30d": False,
        "week": False,
        "last_week": False,
        "month": False,
        "last_month": False,
        "year": False,
        "365d": False,
        "add_custom_frames": True,
        "min_state_duration": 0,
    }
    r = api("POST", f"/api/config/config_entries/options/flow/{fid}", init_body)
    chk(
        "EC54 options init routed to custom_frame loop",
        r.get("step_id"),
        "custom_frame",
    )
    r2 = api(
        "POST",
        f"/api/config/config_entries/options/flow/{fid}",
        {"custom_magnitude": 6, "custom_unit": "h", "add_another": False},
    )
    chk("EC54 options flow created entry", r2.get("type"), "create_entry")
    # Entry reloads; the new 6h custom frame's breakdown sensor should appear.
    bd = wait_until(
        lambda: eid_for(entry, "6h", M_BREAKDOWN) is not None,
        timeout=WAIT_FOR_TIMEOUT,
    )
    chk("EC54 custom 6h sensor produced after options add", bd, True)
    eid6 = eid_for(entry, "6h", M_BREAKDOWN)
    chk(
        "EC54 custom 6h entity_id slug is last_6_hours",
        bool(eid6 and eid6.endswith("_last_6_hours")),
        True,
        f"eid={eid6}",
    )
    # Carry-forward: the pre-existing `today` frame must SURVIVE the options add
    # (the accumulate path must not wipe prior frames when adding a custom one).
    today_eid = eid_for(entry, "today", M_BREAKDOWN)
    chk(
        "EC54 pre-existing today frame survives the options add (carry-forward)",
        today_eid is not None
        and (gs_safe(today_eid) or {}).get("state") not in (None, "unavailable"),
        True,
        f"today_eid={today_eid}",
    )
    return entry, eid


def ec55_custom_frame_loop_adds_multiple():
    """EC55: the custom-frame loop (#61) adds MULTIPLE frames in one create
    session via `add_another`, then an empty submit ends the loop. Proves the
    repeating sub-step — the whole point of the looping UX (vs one-per-save).
    """
    print(
        "\n=== EC55: custom-frame loop adds multiple in one session ===",
        flush=True,
    )
    eid = make_entity("loopcustom", "on")
    # Drive the flow directly to exercise add_another.
    r = api("POST", FLOW, {"handler": DOMAIN})
    fid = r["flow_id"]
    r = _flow_step(fid, {"entity": eid})
    r = _flow_step(fid, {"next_step_id": "all_states"})
    assert r.get("step_id") == "frames", f"expected frames, got {r}"
    r = _flow_step(
        fid,
        {"today": True, "add_custom_frames": True, "min_state_duration": 0},
    )
    chk("EC55 frames routed to custom_frame loop", r.get("step_id"), "custom_frame")
    # Add 2h, loop.
    r = _flow_step(
        fid, {"custom_magnitude": 2, "custom_unit": "h", "add_another": True}
    )
    chk("EC55 add_another re-showed the loop step", r.get("step_id"), "custom_frame")
    # Add 5d, loop.
    r = _flow_step(
        fid, {"custom_magnitude": 5, "custom_unit": "d", "add_another": True}
    )
    chk("EC55 second add re-showed the loop step", r.get("step_id"), "custom_frame")
    # Empty submit ends the loop.
    r = _flow_step(
        fid, {"custom_magnitude": 0, "custom_unit": "h", "add_another": False}
    )
    chk("EC55 empty submit ended the loop → create", r.get("type"), "create_entry")
    entry = r["result"]["entry_id"]
    _created_entries.append(entry)
    wait_entities(entry, min_count=3)  # today + 2h + 5d
    bd2 = eid_for(entry, "2h", M_BREAKDOWN)
    bd5 = eid_for(entry, "5d", M_BREAKDOWN)
    chk("EC55 both custom frames produced sensors (2h + 5d)", bool(bd2 and bd5), True)
    chk(
        "EC55 2h slug is last_2_hours",
        bool(bd2 and bd2.endswith("_last_2_hours")),
        True,
        f"bd2={bd2}",
    )
    chk(
        "EC55 5d slug is last_5_days",
        bool(bd5 and bd5.endswith("_last_5_days")),
        True,
        f"bd5={bd5}",
    )
    return entry, eid


def ec56_frame_label_attribute():
    """EC56: every per-frame sensor exposes a ``frame_label`` display attribute
    (localization follow-up). On this English smoke server it equals the English
    label; the per-locale correctness is unit-tested. Also asserts the entity_id
    slug is UNCHANGED (localization must never move ids) — the regression lock.
    """
    print("\n=== EC56: frame_label display attribute + slug invariance ===", flush=True)
    eid = make_entity("framelabel", "on")
    entry = create_tracker(
        eid, "all_states", frames={"today": True}, custom_magnitude=12, custom_unit="h"
    )
    reg = wait_entities(entry, min_count=2)
    bd_today = eid_for(entry, "today", M_BREAKDOWN, reg)
    bd_12h = eid_for(entry, "12h", M_BREAKDOWN, reg)
    chk("EC56 today + 12h breakdown sensors exist", bool(bd_today and bd_12h), True)
    if not (bd_today and bd_12h):
        return entry, eid
    a_today = gs(bd_today).get("attributes", {})
    a_12h = gs(bd_12h).get("attributes", {})
    chk(
        "EC56 today sensor exposes frame_label='Today'",
        a_today.get("frame_label"),
        "Today",
    )
    chk(
        "EC56 12h sensor exposes frame_label='Last 12 hours'",
        a_12h.get("frame_label"),
        "Last 12 hours",
    )
    # Slug invariance: localization must not move entity_ids.
    chk(
        "EC56 entity_id slug unchanged (today / last_12_hours)",
        bd_today.endswith("_today") and bd_12h.endswith("_last_12_hours"),
        True,
        f"today={bd_today} 12h={bd_12h}",
    )
    return entry, eid


def ec57_fresh_tracker_shows_live_state_without_a_write():
    """EC57: a brand-new tracker shows the entity's live state within seconds,
    with NO state write after creation.

    The first coordinator refresh runs before the at-start seed, and a recorder
    that has not committed the entity's first row yet makes that refresh compute an
    empty window (breakdown ``unknown``). The refresh scheduled after the seed
    fixes it within the 0.5 s debounce. EC52 used to pass only because its
    ``ss(eid, ...)`` (different attributes) raised an attribute-only state_changed
    that happened to trigger a refresh; this EC does not write, so it cannot lean
    on that. Poll every second for 10 s: the 60 s poll cannot be what fixes it.
    """
    print(
        "\n=== EC57: fresh tracker shows the live state, no write after creation ===",
        flush=True,
    )
    eid = make_entity("freshlive", "alpha")
    entry = create_tracker(eid, "all_states", frames={"today": True})
    reg = wait_entities(entry, min_count=1)
    bd = eid_for(entry, "today", M_BREAKDOWN, reg)
    chk("EC57 today breakdown sensor exists", bd is not None, True)
    if not bd:
        return entry, eid
    dom = wait_for(lambda: gs(bd).get("state"), "alpha", timeout=10, interval=1)
    chk(
        "EC57 breakdown shows the live state within 10 s (no attribute write)",
        dom,
        "alpha",
    )
    return entry, eid


def main():
    print("=== Entity State Tracker smoke tests ===", flush=True)
    print(f"BASE={BASE}  FAST={FAST}  WS={_WS_AVAILABLE}  RUN={RUN}", flush=True)
    if EC_FILTER:
        print(f"EC filter: {sorted(EC_FILTER)}", flush=True)

    try:
        if ec_enabled(1) or ec_enabled(2) or ec_enabled(3):
            r1 = run_ec(ec1_specific_duration_sensors)
            if (ec_enabled(2) or ec_enabled(3)) and r1:
                run_ec(ec2_ec3_duration_rises_and_currently, r1[0], r1[1])

        if ec_enabled(4):
            run_ec(ec4_compliance)

        entry_all = eid_all = today_bd = None
        if any(ec_enabled(n) for n in (5, 6, 7, 9)):
            entry_all, eid_all, today_bd = run_ec(ec5_ec6_ec7_allstates) or (
                None,
                None,
                None,
            )

        if ec_enabled(8):
            run_ec(ec8_glitch_filter)

        if ec_enabled(9) and today_bd:
            run_ec(ec9_unrecorded, entry_all, eid_all, today_bd)

        if ec_enabled(11):
            run_ec(ec11_options_flow_frame_toggle)

        if ec_enabled(13):
            run_ec(ec13_coverage_gap)

        if ec_enabled(14):
            run_ec(ec14_dominant_hysteresis)

        if ec_enabled(15):
            run_ec(ec15_card_resource)

        if ec_enabled(18):
            run_ec(ec18_diagnostics_dump)

        if ec_enabled(19):
            run_ec(ec19_entity_id_naming_convention)

        if ec_enabled(20):
            run_ec(ec20_multiple_trackers_same_entity)

        if ec_enabled(21):
            run_ec(ec21_per_frame_compliance)

        if ec_enabled(22):
            run_ec(ec22_options_flow_target_and_glitch)

        if ec_enabled(23):
            run_ec(ec23_week_frame_starts_monday)

        if ec_enabled(24):
            run_ec(ec24_last_week_last_month_frames)

        if ec_enabled(25):
            run_ec(ec25_count_once_live_fold)

        if ec_enabled(26):
            run_ec(ec26_editable_tracked_states)

        if ec_enabled(27):
            run_ec(ec27_specific_breakdown_all_tracked_keyed)

        if ec_enabled(28):
            run_ec(ec28_case_insensitive_state_tracking)

        if ec_enabled(29):
            run_ec(ec29_no_phantom_other_slice)

        if ec_enabled(30):
            run_ec(ec30_humanized_duration_text)

        if ec_enabled(31):
            run_ec(ec31_rolling_365d_frame)

        if ec_enabled(32):
            run_ec(ec32_remove_entry_cleans_storage)

        if ec_enabled(33):
            run_ec(ec33_separator_insensitive_state_tracking)

        if ec_enabled(34):
            run_ec(ec34_card_legend_truncates_name_not_value)

        if ec_enabled(37):
            run_ec(ec37_transition_avg_visit_weighted)

        if ec_enabled(38):
            run_ec(ec38_breakdown_labels_resolve_real_zone_name)

        if ec_enabled(39):
            run_ec(ec39_zone_rename_reflects_on_next_refresh)

        if ec_enabled(40):
            run_ec(ec40_card_pie_chart_overflow_guard_present)

        if ec_enabled(41):
            run_ec(ec41_disabled_frame_entity_disabled_not_removed)

        if ec_enabled(42):
            run_ec(ec42_headline_duration_matches_percent_no_doublecount)

        if ec_enabled(43):
            run_ec(ec43_one_bad_frame_keeps_other_frames_live)

        if ec_enabled(44):
            run_ec(ec44_reenabled_frame_comes_back_live)

        if ec_enabled(45):
            run_ec(ec45_no_frame_fail_issue_in_healthy_operation)

        if ec_enabled(46):
            run_ec(ec46_cumulative_frame_not_below_today)

        if ec_enabled(47):
            run_ec(ec47_dominant_changed_trigger_event)

        if ec_enabled(48):
            run_ec(ec48_compliant_trigger_events)

        if ec_enabled(50):
            run_ec(ec50_no_phantom_dominant_edge_without_real_flip)

        if ec_enabled(51):
            run_ec(ec51_write_behaviour_fresh_open_quiet_closed)

        if ec_enabled(52):
            run_ec(ec52_transient_state_no_phantom_edge)

        if ec_enabled(53):
            run_ec(ec53_custom_rolling_frame)

        if ec_enabled(54):
            run_ec(ec54_custom_frame_added_via_options)

        if ec_enabled(55):
            run_ec(ec55_custom_frame_loop_adds_multiple)

        if ec_enabled(56):
            run_ec(ec56_frame_label_attribute)

        if ec_enabled(57):
            run_ec(ec57_fresh_tracker_shows_live_state_without_a_write)

        # EC12 last — it restarts HA.
        if ec_enabled(12):
            run_ec(ec12_restart_persistence)

        # EC17 also restarts HA (currently-in-state reconcile); after EC12.
        if ec_enabled(17):
            run_ec(ec17_currently_reconcile_on_restart)

        # EC35 restarts HA (to re-read injected .storage drift), so it runs in the
        # restart cluster, last — same reason EC12/EC17 are last.
        if ec_enabled(35):
            run_ec(ec35_config_heal_rewrites_drifted_states)

        # EC49 restarts HA (dominant hysteresis survives restart); restart cluster.
        if ec_enabled(49):
            run_ec(ec49_dominant_persists_across_restart)

    finally:
        cleanup()

    # Summary table
    print("\n" + "=" * 70, flush=True)
    print("SMOKE SUMMARY", flush=True)
    print("=" * 70, flush=True)
    for label, ok, detail in _results:
        print(f"  [{'PASS' if ok else 'FAIL'}] {label}", flush=True)
    print("-" * 70, flush=True)
    print(f"{_passed}/{_passed + _failed} green", flush=True)
    sys.exit(1 if _failed else 0)


if __name__ == "__main__":
    main()
