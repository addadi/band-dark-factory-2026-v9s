"""(S3: the imported service is the stage-3 one; order objects gain scheduled_for/eta and couriers shift, stripped before comparing with the earlier stages)
Upgrades: a stage-1 export (written by the ACCEPTED stage-1 service, started from the repo's stage-1/) imports into the stage-2 service
and the day continues; responses completed before the export repeat exactly. Plus a stage-2 round trip with multi-stop routes."""
import os, shutil, socket, subprocess, sys, tempfile, copy, json
from lib import *
from t_money import RLOC

HERE = os.path.dirname(os.path.abspath(__file__))
STAGE1 = os.environ.get("STAGE1_DIR") or os.path.normpath(os.path.join(HERE, "..", "..", "stage-1"))

def free_port():
    for p in range(19450, 19500):
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", p)); s.close(); return p
        except OSError:
            s.close()
    raise Fail("no free port in 19450-19499")

class Stage1:
    def __enter__(self):
        if not os.path.isdir(os.path.join(STAGE1, "app")):
            raise Skip("accepted stage-1 service not found at %s (STAGE1_DIR)" % STAGE1)
        self.port = free_port()
        self.data = tempfile.mkdtemp(prefix="s1data-", dir="/var/tmp/sx-tester" if os.path.isdir("/var/tmp/sx-tester") else None)
        env = dict(os.environ, PORT=str(self.port), DATA_DIR=self.data)
        py = shutil.which("python3.12") or sys.executable
        self.p = subprocess.Popen([py, "-m", "app.main"], cwd=STAGE1, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.url = "http://127.0.0.1:%d" % self.port
        for _ in range(60):
            time.sleep(0.25)
            try:
                with using(self.url):
                    if call("GET", "/health")[0] == 200: return self
            except Exception: pass
        raise Fail("stage-1 service did not start")
    def __exit__(self, *a):
        self.p.kill(); self.p.wait(); shutil.rmtree(self.data, ignore_errors=True)
        return False

def s1(fn, url):
    with using(url): return fn()

def build_day_s1(url):
    """a day on the stage-1 service: 5 couriers (at the restaurants), orders delivered, to_pickup, to_dropoff; stored responses"""
    keys = []
    def S(method, path, body, token, key):
        r = call(method, path, body, token, headers={"Idempotency-Key": key})
        keys.append((method, path, body, token, key, r[0], r[1]))
        return r
    with using(url):
        rb = reset_body1(ncouriers=5)
        pts = [(10, 12), (390, 10), (10, 390), (200, 200), (390, 390)]
        rb["restaurants"] = [{"restaurant_id": "r%d" % (i + 1), "location": {"x": p[0], "y": p[1]}, "prep_seconds": 120 + 60 * i} for i, p in enumerate(pts)]
        for i, c in enumerate(rb["couriers"]): c["location"] = {"x": pts[i][0], "y": pts[i][1]}
        need(call("POST", "/_test/reset", rb)[0] == 204, "s1 reset")
        placed = []
        for i, (rid, drop) in enumerate([("r1", (11, 12)), ("r2", (391, 10)), ("r3", (11, 391)), ("r4", (201, 200)), ("r5", (391, 391))]):
            r = S("POST", "/orders", {"restaurant_id": rid, "dropoff": {"x": drop[0], "y": drop[1]}, "price": 3000 + 111 * i, "at": 100 + i}, utok(1 + i % 2), "c1-o%d" % i)
            need(r[0] == 201, "s1 order %s" % (r[1],)); placed.append(r[1]["order"])
        r = S("POST", "/ticks", {"at": 200}, OPS, "c1-t0"); need(r[0] == 200, r[1])
        orders = {o["order_id"]: call("GET", "/orders/" + o["order_id"], token=OPS)[1] for o in placed}
        disp = {o: v["courier_id"] for o, v in orders.items() if v["courier_id"]}
        need(len(disp) == 5, "stage-1 starting policy should have dispatched every order (5 couriers at 5 restaurants): %s" % disp)
        done = None
        # deliver the first dispatched order completely; pick up the second (to_dropoff); leave the rest to_pickup
        ids = sorted(disp, key=lambda o: orders[o]["placed_at"])
        a, b = ids[0], ids[1]
        ca, cb = int(disp[a][1:]), int(disp[b][1:])
        at = 700
        need(S("POST", "/couriers/c%d/reports" % ca, {"event": "picked_up", "order_id": a, "at": max(at, orders[a]["ready_at"])}, ctok(ca), "c1-p0")[0] == 200, "pickup a")
        at = max(at, orders[a]["ready_at"]) + 100
        need(S("POST", "/couriers/c%d/reports" % ca, {"event": "delivered", "order_id": a, "at": at}, ctok(ca), "c1-d0")[0] == 200, "deliver a")
        at += 10
        need(S("POST", "/couriers/c%d/reports" % cb, {"event": "picked_up", "order_id": b, "at": max(at, orders[b]["ready_at"])}, ctok(cb), "c1-p1")[0] == 200, "pickup b")
        doc = call("GET", "/_test/export")[1]
        need(doc is not None, "export")
        views = {"orders": call("GET", "/orders?limit=200", token=OPS)[1], "ledger": call("GET", "/ledger?limit=200", token=OPS)[1],
                 "summary": call("GET", "/summary", token=OPS)[1],
                 "couriers": [call("GET", "/couriers/c%d" % i, token=OPS)[1] for i in range(1, 6)]}
    return doc, keys, views, placed

def follow(url, v1):
    """deterministic follow-up: every in-flight order is picked up / delivered by its courier"""
    out = []
    with url_ctx(url):
        cs = [call("GET", "/couriers/c%d" % i, token=OPS)[1] for i in range(1, 6)]
        at = 5000
        for c in cs:
            if c["status"] == "idle": continue
            oid = c["order_id"]
            o = call("GET", "/orders/" + oid, token=OPS)[1]
            i = int(c["courier_id"][1:])
            if c["status"] == "to_pickup":
                at += 5
                out.append(("pickup", call("POST", "/couriers/%s/reports" % c["courier_id"], {"event": "picked_up", "order_id": oid, "at": max(at, o["ready_at"])}, ctok(i), headers={"Idempotency-Key": "f-p-%s" % oid}), max(at, o["ready_at"])))
                at = max(at, o["ready_at"])
            at += 300
            out.append(("deliver", call("POST", "/couriers/%s/reports" % c["courier_id"], {"event": "delivered", "order_id": oid, "at": at}, ctok(i), headers={"Idempotency-Key": "f-d-%s" % oid}), at))
        out.append(("ledger", call("GET", "/ledger?limit=200", token=OPS), 0))
        out.append(("summary", call("GET", "/summary", token=OPS), 0))
        out.append(("orders", call("GET", "/orders?limit=200", token=OPS), 0))
    return out

class url_ctx:
    def __init__(self, url): self.u = url
    def __enter__(self):
        if self.u: self.c = using(self.u); self.c.__enter__()
        return self
    def __exit__(self, *a):
        if self.u: self.c.__exit__(*a)
        return False

STRIP = {"capacity", "order_ids", "route", "shift", "offline"}
def strip(c):
    if "offline" in c: need(c["offline"] is False, "an imported courier is not offline: %s" % c)
    return {k: v for k, v in c.items() if k not in STRIP}

def lstrip(led):
    """ledger of a later stage without the keys it added (second_restaurant_id null, second_restaurant 0 for imported entries)"""
    out = {"entries": [], "has_more": led["has_more"]}
    for e in led["entries"]:
        if "second_restaurant_id" in e:
            need(e["second_restaurant_id"] is None and e["second_restaurant"] == 0, "imported ledger entry with a second restaurant: %s" % e)
        out["entries"].append({k: v for k, v in e.items() if k not in ("second_restaurant_id", "second_restaurant")})
    return out

def sstrip(s):
    if "cancelled" in s: need(s["cancelled"] == 0, "an imported day has no cancelled order: %s" % s)
    return {k: v for k, v in s.items() if k != "cancelled"}

def ostrip(listing):
    """GET /orders listing of stage 3 without the keys later stages added (scheduled_for must be null for imported orders; eta an integer iff in flight)"""
    out = {"orders": [], "has_more": listing["has_more"]}
    for o in listing["orders"]:
        need(o["scheduled_for"] is None, "imported order %s has scheduled_for %r" % (o["order_id"], o["scheduled_for"]))
        need(o["status"] != "cancelled" and all(o[k] is None for k in ("cancelled_at", "second_restaurant_id", "second_ready_at", "second_picked_up_at")), "imported order %s: %s" % (o["order_id"], o))
        need((o["status"] in ("dispatched", "picked_up")) == isinstance(o["eta"], int), "imported order %s: eta %r for status %s" % (o["order_id"], o["eta"], o["status"]))
        out["orders"].append({k: v for k, v in o.items() if k not in ("scheduled_for", "eta", "cancelled_at", "second_restaurant_id", "second_ready_at", "second_picked_up_at")})
    return out

@check("S2up.stage1-export-imports-and-day-continues", "Upgrades: POST /_test/import accepts a document exported by the stage-1 service; every courier has capacity 1 and the day continues from where the export left it")
def _():
    with Stage1() as S1:
        doc, keys, views, placed = build_day_s1(S1.url)
        r = call("POST", "/_test/import", doc)
        need(r[0] == 204, "import of a stage-1 export: expected 204, got %s %s" % (r[0], r[1]))
        need(ostrip(call("GET", "/orders?limit=200", token=OPS)[1]) == views["orders"], "orders differ after import")
        need(lstrip(call("GET", "/ledger?limit=200", token=OPS)[1]) == views["ledger"], "ledger differs after import")
        need(sstrip(call("GET", "/summary", token=OPS)[1]) == views["summary"], "summary differs after import: %s vs %s" % (call("GET", "/summary", token=OPS)[1], views["summary"]))
        for i in range(1, 6):
            c = call("GET", "/couriers/c%d" % i, token=OPS)[1]
            v = views["couriers"][i - 1]
            need(strip(c) == strip(v), "courier c%d differs: %s vs stage-1 %s" % (i, c, v))
            need(c["capacity"] == 1, "capacity 1")
            held = [] if v["status"] == "idle" else [v["order_id"]]
            need(c["order_ids"] == held, "order_ids %s vs %s" % (c["order_ids"], held))
            exp = [] if v["status"] == "idle" else ([{"order_id": v["order_id"], "action": "dropoff"}] if v["status"] == "to_dropoff" else
                  [{"order_id": v["order_id"], "action": "pickup"}, {"order_id": v["order_id"], "action": "dropoff"}])
            need(c["route"] == exp, "route %s vs %s" % (c["route"], exp))
        # stale clock survives
        err(tick(0), 409, "stale_time")
        # responses completed before the export are repeated exactly
        for method, path, body, token, key, st, bd in keys:
            with quiet():
                r = call(method, path, body, token, headers={"Idempotency-Key": key})
            need(r[0] == st and r[1] == bd, "stored response for key %s repeated differently: %s %s vs %s %s" % (key, r[0], r[1], st, bd))
        # the same key with a different body is still a reuse
        err(call("POST", "/ticks", {"at": 9999}, OPS, headers={"Idempotency-Key": "c1-t0"}), 409, "idempotency_key_reuse")

@check("S2up.stage1-day-continues-like-stage-1", "Upgrades: after the import, the delivery of in-flight orders pays and sums exactly as the stage-1 service does (same ledger, summary, order and courier fields)")
def _():
    with Stage1() as S1:
        doc, keys, views, placed = build_day_s1(S1.url)
        f1 = follow(S1.url, views)                  # continue on the stage-1 service itself
        need(call("POST", "/_test/import", doc)[0] == 204, "import")
        f2 = follow(None, views)                    # same follow-up on the service under test
    need(len(f1) == len(f2), "follow-up length")
    for (n1, r1, at1), (n2, r2, at2) in zip(f1, f2):
        need(r1[0] == r2[0] == 200, "%s: %s vs %s %s" % (n1, r1[0], r2[0], r2[1]))
        if n1 in ("pickup", "deliver"):
            need(strip(r1[1]["courier"]) == strip(r2[1]["courier"]) or r2[1]["dispatches"] != [], "%s courier: %s vs %s" % (n1, r1[1]["courier"], r2[1]["courier"]))
        else:
            if n1 == "orders": r2 = (r2[0], ostrip(r2[1]))
            if n1 == "ledger": r2 = (r2[0], lstrip(r2[1]))
            if n1 == "summary": r2 = (r2[0], sstrip(r2[1]))
            need(r1[1] == r2[1], "%s differs after import:\n stage1 %s\n stage2 %s" % (n1, json.dumps(r1[1])[:500], json.dumps(r2[1])[:500]))

@check("S2up.import-rejects-foreign-documents", "Upgrades: anything that is not an export of an earlier stage (or of this one) is 422 validation_failed and changes nothing")
def _():
    reset(ncouriers=2)
    need(place(100, rid="r3", drop=(1, 1))[0] == 201, "place")
    before = (call("GET", "/orders?limit=200", token=OPS)[1], all_couriers_safe())
    with Stage1() as S1:
        doc, *_x = build_day_s1(S1.url)
    # restore our state first (build_day wiped the stage-1 world only)
    for bad in ({}, [], {"format": "dispatch-export-v9"}, {"format": "dispatch-export-v1"}, {"format": "dispatch-export-v1", "state": {}, "idem": []}):
        r = call("POST", "/_test/import", bad)
        try: err(r, 422, "validation_failed")
        except Fail as e: raise Fail("%s: %s" % (str(bad)[:60], e))
    need((call("GET", "/orders?limit=200", token=OPS)[1], all_couriers_safe()) == before, "a refused import changed the state")

def all_couriers_safe():
    r = call("GET", "/couriers", token=OPS)
    return r[1]

@check("S2up.v2-roundtrip-with-routes", "Export/import round trip of a stage-2 day: capacities, held orders and multi-stop routes survive; the day continues the same")
def _():
    from t_s2 import multi_world, play_route, all_couriers
    orders, c = multi_world(cap=3, n=3, drops=((11, 12), (12, 12), (13, 12)), caps=[3, 2])
    # progress a little: first stop reported
    cid = int(c["courier_id"][1:]); by = {o["order_id"]: o for o in orders}
    s = c["route"][0]
    need(report(cid, "picked_up", s["order_id"], max(by[s["order_id"]]["ready_at"], 300))[0] == 200, "first pickup")
    before = all_couriers(); orders_before = call("GET", "/orders?limit=200", token=OPS)[1]
    doc = call("GET", "/_test/export")[1]
    need(doc is not None, "export")
    reset(ncouriers=1)
    need(call("POST", "/_test/import", doc)[0] == 204, "import of own export")
    need(all_couriers() == before, "couriers (capacity, order_ids, route) differ after the round trip")
    need(call("GET", "/orders?limit=200", token=OPS)[1] == orders_before, "orders differ")
    held = [by[o] for o in c["order_ids"]]
    led = play_route(cid, held, at0=2000)
    need(len(led) == len(held), "the day continues: every held order delivered")
