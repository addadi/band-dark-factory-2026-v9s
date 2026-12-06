"""Black-box checks for dispatch (stage 1 regression + stage 2). Python stdlib only."""
import http.client, json, time, urllib.parse, threading

BASE = None
REGISTRY = []          # (id, clause, fn)
MAX_LAT = [0.0]
LAT_FAIL = []

def check(cid, clause):
    def deco(fn):
        REGISTRY.append((cid, clause, fn))
        return fn
    return deco

VIOL = []   # invariant violations seen on any response (checked after every test)
ERR_CODES = {401: {"unauthenticated"}, 403: {"forbidden"}, 404: {"not_found"},
             409: {"stale_time", "no_capacity", "wrong_order", "wrong_state", "not_ready", "idempotency_key_reuse", "too_late"},
             422: {"validation_failed"}}
COURIER_KEYS = {"courier_id", "status", "location", "order_id", "delivered_count", "capacity", "order_ids", "route", "shift", "offline"}
ORDER_KEYS = {"order_id", "customer_id", "restaurant_id", "dropoff", "price", "status", "placed_at", "ready_at",
              "promised_by", "courier_id", "dispatched_at", "picked_up_at", "delivered_at", "scheduled_for", "eta",
              "cancelled_at", "second_restaurant_id", "second_ready_at", "second_picked_up_at"}

def monitor(method, path, status, j, rh):
    """Invariants stated over all responses, asserted on every response seen."""
    def v(m): VIOL.append("%s %s -> %s: %s" % (method, path, status, m))
    if status >= 400:
        if status in ERR_CODES:
            if not (isinstance(j, dict) and set(j) == {"error"} and isinstance(j["error"], dict)
                    and set(j["error"]) == {"code", "message"} and j["error"]["code"] in ERR_CODES[status]):
                v("bad error envelope/code %s" % (j,))
        elif status != 404 and status != 405 and status != 400:
            v("unexpected status")
        return
    if not isinstance(j, dict):
        return
    if "dispatches" in j and method == "POST" and not isinstance(j.get("routes"), list):
        v("200/201 response without a routes array")
    for it in j.get("routes", []) if isinstance(j.get("routes"), list) else []:
        if not (isinstance(it, dict) and set(it) == {"courier_id", "stops"} and isinstance(it["stops"], list)
                and all(isinstance(x, dict) and set(x) == {"order_id", "action"} and x["action"] in ("pickup", "second_pickup", "dropoff") for x in it["stops"])):
            v("bad route item %s" % (it,))
    cs_ = [j["courier"]] if isinstance(j.get("courier"), dict) else []
    if j.get("couriers") is not None and isinstance(j.get("couriers"), list):
        cs_ = [c for c in j["couriers"] if isinstance(c, dict)]
        if [c.get("courier_id") for c in cs_] != sorted(c.get("courier_id") for c in cs_): v("GET /couriers not in courier_id order")
    if j.get("courier_id") and "delivered_count" in j: cs_ = [j]
    for c in cs_:
        if set(c) != COURIER_KEYS: continue          # reported by the key check below
        r = c["route"]
        if isinstance(r, list):
            if c["status"] != ("idle" if not r else ("to_pickup" if r[0]["action"] in ("pickup", "second_pickup") else "to_dropoff")): v("courier status vs route %s" % c)
            if c["order_id"] != (r[0]["order_id"] if r else None): v("courier order_id vs route %s" % c)
            if not isinstance(c["capacity"], int) or not 1 <= c["capacity"] <= 4 or len(c["order_ids"]) > c["capacity"]: v("holds more than capacity / bad capacity %s" % c)
            held = set(c["order_ids"])
            if len(held) != len(c["order_ids"]) or not all(x["order_id"] in held for x in r) or any(sum(1 for x in r if x["order_id"] == o and x["action"] == "dropoff") != 1 for o in held):
                v("route does not hold exactly the stops of the held orders %s" % c)
    d = j.get("dispatches")
    if d is not None:
        if status not in (200, 201):
            v("dispatches on non-2xx")
        cs = [x.get("courier_id") for x in d]; os_ = [x.get("order_id") for x in d]
        if len(set(os_)) != len(os_):
            v("response names an order twice: %s" % d)      # a courier may now be named in several dispatches (capacity)
        for x in d:
            if set(x) != {"courier_id", "order_id"}:
                v("dispatch keys %s" % x)
    def chk_order(o, path=path):
        if set(o) != ORDER_KEYS: v("order keys %s" % sorted(o))
        else:
            if o["status"] not in ("placed", "dispatched", "picked_up", "delivered", "cancelled"): v("order status %s" % o["status"])
            if o["ready_at"] < o["placed_at"] or o["promised_by"] < o["ready_at"] + 900: v("order times %s" % o)
            if (o["status"] in ("placed", "cancelled")) != (o["courier_id"] is None): v("courier_id vs status %s" % o)
            if (o["status"] == "cancelled") != (o["cancelled_at"] is not None) and "as_of" not in path: v("cancelled_at vs status %s" % o)
            if (o["second_restaurant_id"] is None) != (o["second_ready_at"] is None): v("second_* fields %s" % o)
            if o["scheduled_for"] is not None and (not isinstance(o["scheduled_for"], int) or o["scheduled_for"] != o["ready_at"]): v("scheduled_for vs ready_at %s" % o)
            if "as_of" not in path:      # Delivery estimates: null unless dispatched/picked_up; an integer then
                if (o["status"] in ("dispatched", "picked_up")) != isinstance(o["eta"], int) or (o["eta"] is not None and (isinstance(o["eta"], bool) or o["eta"] < o["ready_at"])):
                    v("eta %r for status %s (ready_at %s)" % (o["eta"], o["status"], o["ready_at"]))
            elif o["eta"] is not None: v("eta in a read of the past %s" % o)
    if "order" in j and isinstance(j["order"], dict): chk_order(j["order"])
    if j.get("order_id") and "status" in j and "price" in j and isinstance(j.get("dropoff"), dict): chk_order(j)
    for o in j.get("orders", []) if isinstance(j.get("orders"), list) else []:
        chk_order(o)
    for e in j.get("entries", []) if isinstance(j.get("entries"), list) else []:
        chk_entry(e, v)
    if "entries" in j and set(j) != {"entries", "has_more"}: v("ledger keys")
    if "orders" in j and set(j) != {"orders", "has_more"}: v("orders list keys")
    for c in cs_:
        if set(c) != COURIER_KEYS: v("courier keys %s" % c)

# --- replay of every response in the order the client saw them (RULING R1-8; stage 2: capacity, routes, on-its-way, report effects).
# Tracks every courier's held orders and route from the responses alone and asserts §1.1-1.3 (capacity), the route rules and
# the on-its-way rule on every response. Disabled after an import (state not seen) until the next reset; loose() for racing clients.
_RP = {"cap": {}, "route": {}, "held": {}, "picked": set(), "disp": set(), "keys": set(), "enabled": False, "tok": {}, "shift": {}, "maxat": 0,
       "spicked": set(), "canc": set(), "off": set(), "two": set(), "last": {}, "mustart": {}, "lastret": []}
_RL = threading.Lock()

class loose:
    """context: concurrent clients see responses in an order that may differ from the server's; route replay is off inside it
    (and until the next reset)."""
    def __enter__(self):
        with _RL: _RP["enabled"] = False
    def __exit__(self, *a): return False

def _reset_replay(body):
    with _RL:
        _RP.update(cap={}, route={}, held={}, picked=set(), disp=set(), keys=set(), enabled=False, tok={}, shift={}, maxat=0,
                   spicked=set(), canc=set(), off=set(), two=set(), last={}, mustart={}, lastret=[])
        if isinstance(body, dict) and isinstance(body.get("couriers"), list):
            ok = True
            for c in body["couriers"]:
                if not isinstance(c, dict) or "courier_id" not in c: ok = False; continue
                _RP["cap"][c["courier_id"]] = c.get("capacity", 1) if isinstance(c.get("capacity", 1), int) else 1
                _RP["route"][c["courier_id"]] = []; _RP["held"][c["courier_id"]] = []
                sh = c.get("shift")
                _RP["shift"][c["courier_id"]] = (sh["start"], sh["end"]) if isinstance(sh, dict) and isinstance(sh.get("start"), int) and isinstance(sh.get("end"), int) else None
            _RP["enabled"] = ok

def replay(method, path, status, j, req, h):
    if method == "POST" and path == "/_test/reset":
        if status == 204:
            try: body = req if isinstance(req, dict) else json.loads(req)
            except Exception: body = None
            _reset_replay(body)
        return
    if method == "POST" and path == "/_test/import" and status == 204:
        with _RL: _RP["enabled"] = False
        return
    if status not in (200, 201) or not isinstance(j, dict) or method != "POST":
        return
    if isinstance(req, (bytes, str)):
        try: req = json.loads(req)
        except Exception: req = None
    key = (h.get("Authorization"), h.get("Idempotency-Key"), json.dumps(req, sort_keys=True))
    with _RL:
        if not _RP["enabled"]: return
        if key in _RP["keys"]: return          # a repeat returns the first response again (§10)
        _RP["keys"].add(key)
        if "dispatches" not in j: return
        def v(m): VIOL.append("replay %s %s: %s" % (method, path, m))
        R, H, cap = _RP["route"], _RP["held"], _RP["cap"]
        own = None; ev = None; oid_rep = None
        rat = req.get("at") if isinstance(req, dict) and isinstance(req.get("at"), int) else None
        if rat is not None and rat > _RP["maxat"]: _RP["maxat"] = rat
        dat = _RP["maxat"]           # dispatches are made at the highest accepted at (R3-4: also in the response to a late report)
        _RP["lastret"] = []
        if path == "/orders" and isinstance(j.get("order"), dict) and j["order"].get("second_restaurant_id"):
            _RP["two"].add(j["order"].get("order_id"))
        if path.startswith("/orders/") and path.endswith("/cancel"):
            co = path.split("/")[2]
            if co in _RP["disp"]: v("§Cancellations a cancel was accepted for order %s, which is dispatched" % co)
            _RP["canc"].add(co)
        if path.startswith("/couriers/") and path.endswith("/reports") and isinstance(req, dict):
            own = path.split("/")[2]; ev = req.get("event"); oid_rep = req.get("order_id")
            if own in R and ev in ("picked_up", "second_picked_up", "delivered"):
                st = {"order_id": oid_rep, "action": {"picked_up": "pickup", "second_picked_up": "second_pickup", "delivered": "dropoff"}[ev]}
                if not R[own] or R[own][0] != st:
                    v("report accepted but %s is not the first stop of courier %s (route %s)" % (st, own, R[own]))
                else:
                    _RP["last"][own] = {"ev": ev, "oid": oid_rep, "H": list(H[own]), "stop": st, "since": []}
                    R[own].pop(0); _RP["mustart"][own] = None
                    if ev == "picked_up": _RP["picked"].add(oid_rep)
                    elif ev == "second_picked_up": _RP["spicked"].add(oid_rep)
                    elif oid_rep in H[own]: H[own].remove(oid_rep)
            elif own in R and ev == "offline":
                if own in _RP["off"]: v("a second offline report of %s was accepted" % own)
                _RP["off"].add(own); _RP["last"][own] = {"ev": "offline"}; _RP["mustart"][own] = None
                for o in list(H[own]):
                    if o not in _RP["picked"] and o not in _RP["spicked"]:
                        H[own].remove(o); R[own] = [x for x in R[own] if x["order_id"] != o]; _RP["disp"].discard(o); _RP["lastret"].append(o)
            elif own in R and ev == "undo":
                L = _RP["last"].get(own)
                if not L or L["ev"] not in ("picked_up", "second_picked_up", "delivered") or L["oid"] != oid_rep:
                    v("undo accepted for %s but its last accepted report is %s" % (own, L))
                else:
                    ret = [o for o in L["since"] if o in H[own]]
                    for o in ret: _RP["disp"].discard(o)
                    _RP["lastret"] = ret
                    if L["ev"] == "picked_up": _RP["picked"].discard(oid_rep)
                    if L["ev"] == "second_picked_up": _RP["spicked"].discard(oid_rep)
                    H[own] = [x for x in L["H"] if x not in ret]
                    R[own] = [L["stop"]] + [x for x in R[own] if x["order_id"] not in ret]
                    _RP["mustart"][own] = L["stop"]; _RP["last"][own] = {"ev": "undo"}
        old_first = {c: r[0] for c, r in R.items() if r and c != own}
        names = set()
        for d in j["dispatches"]:
            c, o = d.get("courier_id"), d.get("order_id")
            if o in _RP["disp"] or o in names: v("§1.1 order dispatched twice (or not placed): %s" % d)
            if o in _RP["canc"]: v("§Cancellations a cancelled order is dispatched: %s" % d)
            names.add(o)
            if c not in cap: v("dispatch names unknown courier %s" % c); continue
            if c in _RP["off"]: v("§Offline dispatch names offline courier %s: %s" % (c, d))
            sh = _RP["shift"].get(c)
            if sh and not (sh[0] <= dat < sh[1]): v("§Shifts dispatch names courier %s at %d, outside its shift %s-%s: %s" % (c, dat, sh[0], sh[1], d))
            if len(H[c]) >= cap[c]: v("§1.2/§1.3 dispatch names courier %s already holding %d of capacity %d: %s" % (c, len(H[c]), cap[c], d))
            _RP["disp"].add(o); H[c].append(o)
            L = _RP["last"].get(c)
            if L and L["ev"] in ("picked_up", "second_picked_up", "delivered"): L["since"].append(o)
            R[c] = R[c] + [{"order_id": o, "action": "pickup"}] + ([{"order_id": o, "action": "second_pickup"}] if o in _RP["two"] else []) + [{"order_id": o, "action": "dropoff"}]
        seen = set()
        routes = j.get("routes")
        if not isinstance(routes, list): v("response carries no routes array"); routes = []
        for it in routes:
            c = it.get("courier_id") if isinstance(it, dict) else None
            stops = it.get("stops") if isinstance(it, dict) else None
            if c not in cap or not isinstance(stops, list): v("bad route item %s" % (it,)); continue
            if c in seen: v("route for courier %s twice in one response" % c)
            seen.add(c)
            need_ = sorted([(o, "pickup") for o in H[c] if o not in _RP["picked"]] + [(o, "second_pickup") for o in H[c] if o in _RP["two"] and o not in _RP["spicked"]] + [(o, "dropoff") for o in H[c]])
            got = [(x.get("order_id"), x.get("action")) for x in stops if isinstance(x, dict)]
            if sorted(got) != need_: v("route for %s is not exactly the stops its held orders need: got %s need %s" % (c, got, need_))
            else:
                pos = {x: i for i, x in enumerate(got)}
                for o in H[c]:
                    for a in ("pickup", "second_pickup"):
                        if (o, a) in pos and pos[(o, a)] > pos[(o, "dropoff")]: v("route for %s: dropoff of %s before its %s" % (c, o, a))
            if c in old_first and (not got or got[0] != (old_first[c]["order_id"], old_first[c]["action"])):
                v("courier %s is on its way to %s but the response routes it first to %s" % (c, old_first[c], got[:1]))
            ms = _RP["mustart"].get(c)
            if ms and (not got or got[0] != (ms["order_id"], ms["action"])):
                v("§Undo courier %s must start with the stop taken back %s but the response routes it first to %s" % (c, ms, got[:1]))
            R[c] = [{"order_id": o, "action": a} for o, a in got]
        if "courier" in j and isinstance(j["courier"], dict) and own in R:
            cr = j["courier"]
            if cr.get("route") != R[own] or cr.get("order_ids") != H[own] or cr.get("capacity") != cap[own] or cr.get("offline") != (own in _RP["off"]):
                v("courier shown after the report differs from the replayed model: %s vs route %s held %s offline %s" % (cr, R[own], H[own], own in _RP["off"]))

def replay_model():
    with _RL: return {"route": {c: list(r) for c, r in _RP["route"].items()}, "held": {c: list(x) for c, x in _RP["held"].items()}, "cap": dict(_RP["cap"]), "enabled": _RP["enabled"],
                    "off": set(_RP["off"]), "canc": set(_RP["canc"]), "mustart": dict(_RP["mustart"]), "lastret": list(_RP["lastret"]), "two": set(_RP["two"])}

def money(price, rx, ry, dx, dy):
    r = price * 70 // 100
    c = min(600 + 10 * (abs(rx - dx) + abs(ry - dy)), price - r)
    return r, c, price - r - c

def chk_entry(e, v):
    if set(e) != {"order_id", "courier_id", "restaurant_id", "second_restaurant_id", "price", "restaurant", "second_restaurant", "courier", "platform"}:
        v("ledger entry keys %s" % e); return
    if e["restaurant"] + e["second_restaurant"] + e["courier"] + e["platform"] != e["price"] or min(e["restaurant"], e["second_restaurant"], e["courier"], e["platform"]) < 0:
        v("§1.5 split does not sum to price %s" % e)
    if e["restaurant"] + e["second_restaurant"] != e["price"] * 70 // 100:
        v("restaurants' parts != floor(70%%) %s" % e)

class Fail(AssertionError):
    pass

class Skip(Exception):
    pass

def need(cond, msg):
    if not cond:
        raise Fail(msg)

_QUIET = [False]

class using:
    """talk to another service (the accepted stage-1 service in the compat checks): no stage-2 monitor/replay on its responses"""
    def __init__(self, url):
        u = urllib.parse.urlparse(url); self.b = (u.hostname, u.port or 80)
    def __enter__(self):
        global BASE
        self.old = BASE; BASE = self.b; _QUIET[0] = True
    def __exit__(self, *a):
        global BASE
        BASE = self.old; _QUIET[0] = False
        return False

class quiet:
    """no stage-2 monitor/replay on the responses inside (repeats of stage-1 responses carry no routes, by design)"""
    def __enter__(self): _QUIET[0] = True
    def __exit__(self, *a):
        _QUIET[0] = False
        return False

def set_base(url):
    global BASE
    u = urllib.parse.urlparse(url)
    BASE = (u.hostname, u.port or 80)

_local = threading.local()

_KEYN = [0]
_RUN = "k%d-" % int(time.time())
def fresh_key():
    _KEYN[0] += 1
    return _RUN + str(_KEYN[0])

def needs_key(method, path):
    return method == "POST" and (path == "/orders" or path == "/ticks" or (path.startswith("/couriers/") and path.endswith("/reports")) or (path.startswith("/orders/") and path.endswith("/cancel")))

def call(method, path, body=None, token=None, headers=None, raw=None, timeout=12.0, nokey=False):
    """Returns (status, parsed_json_or_None, headers_dict, elapsed)."""
    h = {}
    if token is not None:
        h["Authorization"] = "Bearer " + token
    data = None
    if raw is not None:
        data = raw if isinstance(raw, bytes) else raw.encode()
        h["Content-Type"] = "application/json"
    elif body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    if headers:
        h.update(headers)
    if needs_key(method, path) and not nokey and not any(k.lower() == "idempotency-key" for k in h):
        h["Idempotency-Key"] = fresh_key()
    t0 = time.time()
    c = http.client.HTTPConnection(BASE[0], BASE[1], timeout=timeout)
    try:
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        txt = r.read()
        el = time.time() - t0
        rh = {k.lower(): v for k, v in r.getheaders()}
    finally:
        c.close()
    limit = 10.0 if path.startswith("/_test/reset") or path.startswith("/_test/import") else 1.0
    if el > MAX_LAT[0]:
        MAX_LAT[0] = el
    if el > limit:
        LAT_FAIL.append((method, path, el))
    try:
        j = json.loads(txt) if txt else None
    except Exception:
        j = None
        if txt and r.status != 204:
            VIOL.append("%s %s -> %s non-JSON body %r" % (method, path, r.status, txt[:80]))
    if not _QUIET[0]:
        monitor(method, path, r.status, j, rh)
        replay(method, path, r.status, j, body if body is not None else raw, h)
    return r.status, j, rh, el

OPS = "ops-tok"
def ctok(i): return "tk-c%d" % i
def utok(i): return "tk-u%d" % i

RESTAURANTS = [
    {"restaurant_id": "r1", "location": {"x": 10, "y": 12}, "prep_seconds": 600},
    {"restaurant_id": "r2", "location": {"x": 200, "y": 200}, "prep_seconds": 300},
    {"restaurant_id": "r3", "location": {"x": 0, "y": 0}, "prep_seconds": 60},
]
# couriers sit at the restaurants (r1, r2, r3, r1, ...) so that orders on a quiet day are deliverable on time
COURIER_LOCS = [(10, 12), (200, 200), (0, 0), (10, 12), (200, 200), (0, 0), (10, 12), (200, 200), (0, 0), (10, 12), (200, 200), (0, 0)]

def reset_body(ncouriers=3, restaurants=None, ncust=2, caps=None, shifts=None, traffic=None, locs=None):
    b = reset_body1(ncouriers, restaurants, ncust)
    if caps:
        for i, c in enumerate(b["couriers"]):
            if i < len(caps) and caps[i] is not None: c["capacity"] = caps[i]
    if shifts:
        for i, c in enumerate(b["couriers"]):
            if i < len(shifts) and shifts[i] is not None: c["shift"] = {"start": shifts[i][0], "end": shifts[i][1]}
    if locs:
        for i, c in enumerate(b["couriers"]):
            if i < len(locs) and locs[i] is not None: c["location"] = {"x": locs[i][0], "y": locs[i][1]}
    if traffic is not None: b["traffic"] = [{"from": f, "seconds_per_block": s_} for f, s_ in traffic]
    return b

def rate(traffic, t):
    """seconds per block at time t for a table [(from, spb), ...] (None: 20)"""
    r = 20
    for f, s_ in (traffic or [(0, 20)]):
        if f <= t: r = s_
    return r

def reset_body1(ncouriers=3, restaurants=None, ncust=2):
    return {
        "restaurants": restaurants if restaurants is not None else [dict(r) for r in RESTAURANTS],
        "couriers": [{"courier_id": "c%d" % i, "location": {"x": COURIER_LOCS[(i - 1) % 12][0], "y": COURIER_LOCS[(i - 1) % 12][1]},
                      "token": ctok(i)} for i in range(1, ncouriers + 1)],
        "customers": [{"customer_id": "u%d" % i, "token": utok(i)} for i in range(1, ncust + 1)],
        "ops_token": OPS,
    }

def reset(**kw):
    st, j, _, _ = call("POST", "/_test/reset", reset_body(**kw))
    need(st == 204, "reset expected 204 got %s %s" % (st, j))

def tt(n):  # travel
    return 20 * n

def travel(a, b):
    return 20 * (abs(a[0] - b[0]) + abs(a[1] - b[1]))

def place(at, rid="r1", drop=(30, 18), price=8400, cust=1, extra=None, headers=None):
    body = {"restaurant_id": rid, "dropoff": {"x": drop[0], "y": drop[1]}, "price": price, "at": at}
    if extra: body.update(extra)
    return call("POST", "/orders", body, utok(cust), headers=headers)

def tick(at, headers=None):
    return call("POST", "/ticks", {"at": at}, OPS, headers=headers)

def report(c, event, oid, at, headers=None):
    return call("POST", "/couriers/c%d/reports" % c, {"event": event, "order_id": oid, "at": at}, ctok(c), headers=headers)

def get_order(oid, token=OPS):
    return call("GET", "/orders/" + oid, token=token)

def get_courier(c, token=OPS):
    return call("GET", "/couriers/c%d" % c, token=token)

def err(r, status, code):
    st, j = r[0], r[1]
    need(st == status, "expected %s %s got %s %s" % (status, code, st, j))
    need(isinstance(j, dict) and isinstance(j.get("error"), dict) and j["error"].get("code") == code
         and isinstance(j["error"].get("message"), str) and set(j["error"].keys()) == {"code", "message"} and set(j.keys()) == {"error"},
         "expected error code %s in {error:{code,message}} got %s" % (code, j))

def ok_order(r, status=201):
    need(r[0] == status, "expected %s got %s %s" % (status, r[0], r[1]))
    return r[1]
