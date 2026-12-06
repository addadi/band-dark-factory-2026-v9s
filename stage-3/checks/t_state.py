"""§2 restart, §11 export/import."""
import os, subprocess, json, threading, time
from lib import *
from t_money import run_order

def build_state():
    """Delivered orders, in-flight orders, repeated keys: returns {key-name: (path, body, token, first-response)} to replay."""
    reset(ncouriers=4)
    keys = {}
    at = 100
    for i in range(3):
        o, c, at = run_order(at, rid="r3", drop=(i + 1, 2), price=2500 + i, cust=1 + i % 2)
        at += 5
    # in flight: one picked up, one dispatched, one possibly waiting
    b1 = {"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18}, "price": 8400, "at": at}
    r1 = call("POST", "/orders", b1, utok(1), headers={"Idempotency-Key": "state-k1"})
    need(r1[0] == 201, r1[1])
    keys["k1"] = ("/orders", b1, utok(1), "state-k1", r1)
    b2 = {"restaurant_id": "r2", "dropoff": {"x": 100, "y": 100}, "price": 5000, "at": at + 1}
    r2 = call("POST", "/orders", b2, utok(2), headers={"Idempotency-Key": "state-k2"})
    need(r2[0] in (201, 409), r2[1])
    keys["k2"] = ("/orders", b2, utok(2), "state-k2", r2)
    bt = {"at": at + 60}
    rt = call("POST", "/ticks", bt, OPS, headers={"Idempotency-Key": "state-kt"})
    need(rt[0] == 200, rt[1])
    keys["kt"] = ("/ticks", bt, OPS, "state-kt", rt)
    o1 = r1[1]["order"]
    d = get_order(o1["order_id"])[1]
    if d["status"] == "dispatched":
        c = int(d["courier_id"][1:])
        bp = {"event": "picked_up", "order_id": o1["order_id"], "at": max(o1["ready_at"], at + 61)}
        rp = call("POST", "/couriers/c%d/reports" % c, bp, ctok(c), headers={"Idempotency-Key": "state-kp"})
        need(rp[0] == 200, rp[1])
        keys["kp"] = ("/couriers/c%d/reports" % c, bp, ctok(c), "state-kp", rp)
    # a refusal stored
    bw = {"event": "delivered", "order_id": "nope", "at": at + 70}
    rw = call("POST", "/couriers/c1/reports", bw, ctok(1), headers={"Idempotency-Key": "state-kw"})
    need(rw[0] == 409, rw[1])
    keys["kw"] = ("/couriers/c1/reports", bw, ctok(1), "state-kw", rw)
    return keys

def snapshot():
    s = {}
    orders = call("GET", "/orders?limit=200", token=OPS)[1]["orders"]
    s["orders"] = orders
    for o in orders:
        s["order:" + o["order_id"]] = get_order(o["order_id"])[1]
    for i in range(1, 5):
        s["courier%d" % i] = get_courier(i)[1]
    s["ledger"] = call("GET", "/ledger?limit=200", token=OPS)[1]
    s["summary"] = call("GET", "/summary", token=OPS)[1]
    return s

def check_keys(keys):
    for name, (path, body, tok, key, first) in keys.items():
        r = call("POST", path, body, tok, headers={"Idempotency-Key": key})
        need(r[0] == first[0] and r[1] == first[1], "key %s repeat after state transfer: %s %s vs first %s %s" % (name, r[0], r[1], first[0], first[1]))

def restart():
    cmd = os.environ.get("DISPATCH_RESTART_CMD")
    if not cmd:
        raise Skip("set DISPATCH_RESTART_CMD to a command that kills -9 the service and starts it again until /health is 200")
    subprocess.run(cmd, shell=True, check=True, timeout=120)
    for _ in range(120):
        try:
            if call("GET", "/health")[0] == 200: return
        except Exception:
            pass
        time.sleep(0.5)
    raise Fail("service not healthy 60 s after restart")

@check("R2.restart-state-survives", "§2 State survives an abrupt restart: every response sent stays true; §10 repeats recognised after a restart")
def _():
    keys = build_state()
    before = snapshot()
    restart()
    after = snapshot()
    need(after == before, "state after restart differs: %s" % [k for k in before if before[k] != after.get(k)])
    check_keys(keys)
    # stale clock survives
    err(tick(0), 409, "stale_time")
    # tokens still work, service keeps working
    at = before["summary"]["at"] + 100
    need(tick(at)[0] == 200, "tick after restart")
    r = place(at + 1, rid="r3", drop=(5, 5))
    need(r[0] in (201, 409), r[1])
    if r[0] == 201:
        ids = {o["order_id"] for o in before["orders"]}
        need(r[1]["order"]["order_id"] not in ids, "new order id collides with an old one")

@check("R2.restart-twice", "§2 two restarts in a row keep the state (journal replay is repeatable)")
def _():
    keys = build_state()
    before = snapshot()
    restart(); restart()
    need(snapshot() == before, "state differs after two restarts")
    check_keys(keys)

@check("R2.restart-reset-then-restart", "§2/§4 a reset is durable too: after reset + restart the new world is the one that survives")
def _():
    build_state()
    reset(ncouriers=2)
    need(place(10, rid="r3", drop=(1, 1))[0] == 201, "place")
    before = {"orders": call("GET", "/orders", token=OPS)[1], "c1": get_courier(1)[1]}
    restart()
    need({"orders": call("GET", "/orders", token=OPS)[1], "c1": get_courier(1)[1]} == before, "post-reset world after restart")
    err(call("GET", "/couriers/c3", token=OPS), 404, "not_found")

# ---- §11
def export():
    r = call("GET", "/_test/export")
    need(r[0] == 200 and r[1] is not None, "export %s" % r[0])
    return r[1]

def imp(doc):
    return call("POST", "/_test/import", doc)

def alias(o, ids):
    """normalise service-generated order ids by order of first appearance"""
    s = json.dumps(o, sort_keys=True)
    for oid in ids:
        pass
    return s

@check("R11.export-import-roundtrip", "§11 export returns a JSON document from which import restores the service (state, ledger, clock, completed responses)")
def _():
    keys = build_state()
    before = snapshot()
    doc = export()
    reset(ncouriers=1)                                   # wipe to another world
    need(call("GET", "/orders", token=OPS)[1]["orders"] == [], "wiped")
    r = imp(doc)
    need(r[0] == 204, "import expected 204 got %s %s" % (r[0], r[1]))
    after = snapshot()
    need(after == before, "restored state differs: %s" % [k for k in before if before[k] != after.get(k)])
    check_keys(keys)
    err(tick(0), 409, "stale_time")

@check("R11.import-onto-itself-idempotent", "§11 importing the document a service just exported changes nothing")
def _():
    build_state()
    before = snapshot()
    need(imp(export())[0] == 204, "import")
    need(snapshot() == before, "state changed by self-import")

@check("R11.import-restores-token-world", "§11 the restaurants, couriers, customers and tokens of the reset are restored")
def _():
    reset(ncouriers=3)
    doc = export()
    b = reset_body(ncouriers=1); b["ops_token"] = "ops-zzz"; b["customers"] = [{"customer_id": "q", "token": "tk-q"}]
    need(call("POST", "/_test/reset", b)[0] == 204, "reset other")
    need(imp(doc)[0] == 204, "import")
    need(get_courier(3, ctok(3))[0] == 200 and call("GET", "/orders", token=OPS)[0] == 200, "old tokens work again")
    err(call("GET", "/orders", token="ops-zzz"), 401, "unauthenticated")
    need(place(10, rid="r3", drop=(1, 1), cust=2)[0] in (201, 409), "restaurants restored")

@check("R11.import-behaves-as-exporter", "§11 After an import, the service behaves as the exporting one would have (same follow-up responses)")
def _():
    keys = build_state()
    doc = export()
    at0 = snapshot()["summary"]["at"]
    def follow():
        out = []
        out.append(tick(at0 + 100))
        r = place(at0 + 101, rid="r3", drop=(7, 7), price=3000)
        out.append(r)
        out.append(tick(at0 + 400))
        out.append(call("GET", "/summary", token=OPS))
        out.append(call("GET", "/ledger?limit=200", token=OPS))
        return out
    a = follow()
    need(imp(doc)[0] == 204, "import")
    b = follow()
    # generated ids may differ between the runs; compare with the new order's id normalised
    def norm(res):
        rs = []
        new = None
        for st, j, *_ in res:
            rs.append((st, j))
        s = json.dumps(rs, sort_keys=True)
        return s
    ids_a = {x[1]["order"]["order_id"] for x in a if x[0] == 201 and "order" in (x[1] or {})}
    ids_b = {x[1]["order"]["order_id"] for x in b if x[0] == 201 and "order" in (x[1] or {})}
    sa, sb = norm(a), norm(b)
    for i, j in zip(sorted(ids_a), sorted(ids_b)):
        sb = sb.replace(j, i)
    need(sa == sb, "follow-up responses differ after import:\n%s\n%s" % (sa[:600], sb[:600]))

@check("R11.import-invalid-422-no-change", "§11 An import of a document the service did not produce is 422 validation_failed and changes nothing")
def _():
    build_state()
    before = snapshot()
    good = export()
    for name, raw in [("empty-object", "{}"), ("array", "[]"), ("null", "null"), ("string", '"x"'), ("not-json", "garbage{"),
                      ("empty", ""), ("reset-body", json.dumps(reset_body())), ("orders-only", '{"orders": [], "ledger": []}'),
                      ("number", "42")]:
        r = call("POST", "/_test/import", raw=raw)
        try:
            err(r, 422, "validation_failed")
        except Fail as e:
            raise Fail("%s: %s" % (name, e))
        need(snapshot() == before, "state changed by invalid import %s" % name)
    # a wrapped/foreign variation of the real document
    r = call("POST", "/_test/import", {"document": good})
    err(r, 422, "validation_failed")
    need(snapshot() == before, "state changed by wrapped import")
    # and the real document still imports
    need(imp(good)[0] == 204, "good import after bad ones")

@check("R11.export-no-state-change", "§11 export changes nothing and repeated exports are equal")
def _():
    build_state()
    a = export(); b = export()
    need(a == b, "two exports of an unchanged service differ")
    need(call("GET", "/_test/export")[0] == 200, "export")

@check("R2.restart-under-load", "§2 An abrupt restart under concurrent load: every response the service sent (writes AND reads) stays true after it")
def _():
    if not os.environ.get("DISPATCH_RESTART_CMD"):
        raise Skip("needs DISPATCH_RESTART_CMD")
    b = reset_body(ncouriers=0)
    for i in range(1, 41):
        b["couriers"].append({"courier_id": "c%d" % i, "location": {"x": COURIER_LOCS[(i - 1) % 12][0], "y": COURIER_LOCS[(i - 1) % 12][1]}, "token": ctok(i)})
    need(call("POST", "/_test/reset", b)[0] == 204, "reset")
    loose().__enter__()
    stop = threading.Event()
    placed = []; seen_orders = {}; seen_at = [0]; lock = threading.Lock()
    clock = [100]
    def writer(k):
        i = 0
        while not stop.is_set():
            i += 1
            try:
                with lock:
                    clock[0] += 1; at = clock[0]
                r = place(at, rid="r%d" % (1 + (i + k) % 3), drop=({"r1": (10, 12), "r2": (200, 200), "r3": (0, 0)}["r%d" % (1 + (i + k) % 3)][0] + i % 4, {"r1": (10, 12), "r2": (200, 200), "r3": (0, 0)}["r%d" % (1 + (i + k) % 3)][1] + k % 3), price=3000 + i, cust=1 + k % 2)
            except Exception:
                return
            if r[0] == 201:
                with lock: placed.append(r[1])
    def reader():
        while not stop.is_set():
            try:
                r = call("GET", "/orders?limit=200", token=OPS)
                s = call("GET", "/summary", token=OPS)
            except Exception:
                return
            with lock:
                if r[0] == 200:
                    for o in r[1]["orders"]: seen_orders[o["order_id"]] = o
                if s[0] == 200: seen_at[0] = max(seen_at[0], s[1]["at"])
    ts = [threading.Thread(target=writer, args=(k,)) for k in range(8)] + [threading.Thread(target=reader) for _ in range(3)]
    [t.start() for t in ts]
    time.sleep(2.0)
    restart_cmd = os.environ["DISPATCH_RESTART_CMD"]
    subprocess.run(restart_cmd, shell=True, check=True, timeout=120)
    stop.set(); [t.join(timeout=30) for t in ts]
    for _ in range(120):
        try:
            if call("GET", "/health")[0] == 200: break
        except Exception: pass
        time.sleep(0.5)
    need(len(placed) > 20, "load did not run (%d orders)" % len(placed))
    after = {o["order_id"]: o for o in call("GET", "/orders?limit=200", token=OPS)[1]["orders"]}
    # orders list is capped at 200 per page; page through
    allo = {}; q = "/orders?limit=200"; 
    while True:
        j = call("GET", q, token=OPS)[1]
        for o in j["orders"]: allo[o["order_id"]] = o
        if not j["has_more"]: break
        q = "/orders?limit=200&after=" + j["orders"][-1]["order_id"]
    for r in placed:
        o = r["order"]
        need(o["order_id"] in allo, "an accepted order (201 sent) is lost after the restart: %s" % o["order_id"])
        a = allo[o["order_id"]]
        need(a["placed_at"] == o["placed_at"] and a["promised_by"] == o["promised_by"] and a["price"] == o["price"], "order changed %s vs %s" % (a, o))
        for d in r["dispatches"]:
            x = allo[d["order_id"]]
            need(x["courier_id"] == d["courier_id"] and x["status"] != "placed", "dispatch sent in a response is not true after restart: %s -> %s" % (d, x))
    for oid, o in seen_orders.items():
        need(oid in allo, "an order a GET returned before the kill is gone after it: %s" % oid)
        need(allo[oid]["status"] == o["status"] or o["status"] == "placed" and allo[oid]["status"] != "placed",
             "state regressed: before %s after %s" % (o, allo[oid]))
    need(call("GET", "/summary", token=OPS)[1]["at"] >= seen_at[0], "summary.at went back after restart")
    cs = [get_courier(i)[1] for i in range(1, 41)]
    busy = {c["order_id"]: c["courier_id"] for c in cs if c["status"] != "idle"}
    for oid, a in allo.items():
        if a["status"] == "dispatched":
            need(busy.get(oid) == a["courier_id"], "order %s dispatched to %s but courier record says %s" % (oid, a["courier_id"], busy.get(oid)))
