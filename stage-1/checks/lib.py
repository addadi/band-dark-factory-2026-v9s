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

class Fail(AssertionError):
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
    return r.status, j, rh, el

OPS = "ops-tok"
def ctok(i): return "tk-c%d" % i
def utok(i): return "tk-u%d" % i

RESTAURANTS = [
    {"restaurant_id": "r1", "location": {"x": 10, "y": 12}, "prep_seconds": 600},
    {"restaurant_id": "r2", "location": {"x": 200, "y": 200}, "prep_seconds": 300},
    {"restaurant_id": "r3", "location": {"x": 0, "y": 0}, "prep_seconds": 60},
]
COURIER_LOCS = [(3, 40), (50, 50), (390, 390), (10, 12), (100, 0), (0, 100), (200, 200), (399, 0)]

def reset_body(ncouriers=3, restaurants=None, ncust=2):
    return {
        "restaurants": restaurants if restaurants is not None else [dict(r) for r in RESTAURANTS],
        "couriers": [{"courier_id": "c%d" % i, "location": {"x": COURIER_LOCS[(i - 1) % 8][0], "y": COURIER_LOCS[(i - 1) % 8][1]},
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
