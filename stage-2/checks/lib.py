"""Black-box checks for dispatch stage 1. Python stdlib only."""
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
             409: {"stale_time", "no_capacity", "wrong_order", "wrong_state", "not_ready", "idempotency_key_reuse"},
             422: {"validation_failed"}}
ORDER_KEYS = {"order_id", "customer_id", "restaurant_id", "dropoff", "price", "status", "placed_at", "ready_at",
              "promised_by", "courier_id", "dispatched_at", "picked_up_at", "delivered_at"}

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
    d = j.get("dispatches")
    if d is not None:
        if status not in (200, 201):
            v("dispatches on non-2xx")
        cs = [x.get("courier_id") for x in d]; os_ = [x.get("order_id") for x in d]
        if len(set(cs)) != len(cs) or len(set(os_)) != len(os_):
            v("response names a courier or order twice: %s" % d)
        for x in d:
            if set(x) != {"courier_id", "order_id"}:
                v("dispatch keys %s" % x)
    def chk_order(o):
        if set(o) != ORDER_KEYS: v("order keys %s" % sorted(o))
        else:
            if o["status"] not in ("placed", "dispatched", "picked_up", "delivered"): v("order status %s" % o["status"])
            if o["ready_at"] < o["placed_at"] or o["promised_by"] < o["ready_at"] + 900: v("order times %s" % o)
            if (o["status"] == "placed") != (o["courier_id"] is None): v("courier_id vs status %s" % o)
    if "order" in j and isinstance(j["order"], dict): chk_order(j["order"])
    if j.get("order_id") and "status" in j and "price" in j and isinstance(j.get("dropoff"), dict): chk_order(j)
    for o in j.get("orders", []) if isinstance(j.get("orders"), list) else []:
        chk_order(o)
    for e in j.get("entries", []) if isinstance(j.get("entries"), list) else []:
        chk_entry(e, v)
    if "entries" in j and set(j) != {"entries", "has_more"}: v("ledger keys")
    if "orders" in j and set(j) != {"orders", "has_more"}: v("orders list keys")
    if "courier" in j and isinstance(j["courier"], dict):
        c = j["courier"]
        if set(c) != {"courier_id", "status", "location", "order_id", "delivered_count"}: v("courier keys %s" % c)
        elif (c["status"] == "idle") != (c["order_id"] is None): v("courier status vs order_id %s" % c)
    if j.get("courier_id") and "delivered_count" in j and (j["status"] == "idle") != (j["order_id"] is None):
        v("courier status vs order_id %s" % j)

# --- replay of every response in the order the client saw them (RULING R1-8, §1.1-1.3):
# a dispatch may not name an order already dispatched, nor a courier whose previously dispatched order has no accepted delivered report yet.
_RP = {"orders": set(), "courier": {}, "keys": set()}
_RL = threading.Lock()

def replay(method, path, status, j, req, h):
    if method == "POST" and path == "/_test/reset":
        with _RL: _RP["orders"].clear(); _RP["courier"].clear(); _RP["keys"].clear()
        return
    if method == "POST" and path == "/_test/import" and status == 204:
        with _RL: _RP["orders"].clear(); _RP["courier"].clear(); _RP["keys"].clear()
        return
    if status not in (200, 201) or not isinstance(j, dict) or "dispatches" not in j or method != "POST":
        return
    if isinstance(req, (bytes, str)):
        try: req = json.loads(req)
        except Exception: req = None
    key = (h.get("Authorization"), h.get("Idempotency-Key"), json.dumps(req, sort_keys=True))
    with _RL:
        if key in _RP["keys"]:
            return                      # a repeat returns the first response again (§10): not a new dispatch
        _RP["keys"].add(key)
        if path.endswith("/reports") and isinstance(req, dict) and req.get("event") == "delivered":
            cid = path.split("/")[2]
            if _RP["courier"].get(cid) == req.get("order_id"):
                del _RP["courier"][cid]
        for d in j["dispatches"]:
            c, o = d.get("courier_id"), d.get("order_id")
            if o in _RP["orders"]:
                VIOL.append("§1.1 dispatch of an order already dispatched: %s" % d)
            if c in _RP["courier"]:
                VIOL.append("§1.2/§1.3 dispatch names courier %s whose previous order %s has no accepted delivered report yet: %s" % (c, _RP["courier"][c], d))
            _RP["orders"].add(o); _RP["courier"][c] = o

def money(price, rx, ry, dx, dy):
    r = price * 70 // 100
    c = min(600 + 10 * (abs(rx - dx) + abs(ry - dy)), price - r)
    return r, c, price - r - c

def chk_entry(e, v):
    if set(e) != {"order_id", "courier_id", "restaurant_id", "price", "restaurant", "courier", "platform"}:
        v("ledger entry keys %s" % e); return
    if e["restaurant"] + e["courier"] + e["platform"] != e["price"] or min(e["restaurant"], e["courier"], e["platform"]) < 0:
        v("§1.5 split does not sum to price %s" % e)
    if e["restaurant"] != e["price"] * 70 // 100:
        v("restaurant share != floor(70%%) %s" % e)

class Fail(AssertionError):
    pass

class Skip(Exception):
    pass

def need(cond, msg):
    if not cond:
        raise Fail(msg)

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
    return method == "POST" and (path == "/orders" or path == "/ticks" or (path.startswith("/couriers/") and path.endswith("/reports")))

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

def reset_body(ncouriers=3, restaurants=None, ncust=2):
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
