"""Reset the service and play a short day with the courier apps simulated, so the console shows
couriers on multi-stop routes, every order status and a summary.
usage: python3 demo/seed.py BASE_URL [UNTIL_SECONDS=4200]      ops token: demo-ops (customer u1: demo-u1)
Stdlib only. Stops at UNTIL_SECONDS so couriers are mid-route."""
import heapq
import http.client
import json
import random
import sys
from urllib.parse import urlsplit

base = sys.argv[1]
until = int(sys.argv[2]) if len(sys.argv) > 2 else 4200
u = urlsplit(base)
conn = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
keyn = [0]


def call(method, path, body=None, token=None, idem=False):
    h = {}
    if token:
        h["Authorization"] = "Bearer " + token
    if idem:
        keyn[0] += 1
        h["Idempotency-Key"] = "seed-%d" % keyn[0]
    conn.request(method, path, json.dumps(body) if body is not None else None, h)
    r = conn.getresponse()
    t = r.read()
    return r.status, (json.loads(t) if t else None)


rnd = random.Random(11)
REST = {"r%d" % i: (rnd.randrange(100, 300), rnd.randrange(100, 300)) for i in range(1, 6)}
def near(p, d):
    return (min(399, max(0, p[0] + rnd.randint(-d, d))), min(399, max(0, p[1] + rnd.randint(-d, d))))


COUR = {"c%02d" % i: {"cap": [1, 2, 2, 3, 4][i % 5], "loc": near(rnd.choice(list(REST.values())), 30)} for i in range(1, 9)}
SHIFT = {"c03": {"start": 3600, "end": 28800}, "c05": {"start": 0, "end": 5400}, "c06": {"start": 600, "end": 28800}}
body = {"restaurants": [{"restaurant_id": r, "location": {"x": x, "y": y}, "prep_seconds": 420} for r, (x, y) in REST.items()],
        "couriers": [{"courier_id": c, "location": {"x": v["loc"][0], "y": v["loc"][1]}, "token": "demo-" + c, "capacity": v["cap"],
                      **({"shift": SHIFT[c]} if c in SHIFT else {})}
                     for c, v in COUR.items()],
        "customers": [{"customer_id": "u1", "token": "demo-u1"}], "ops_token": "demo-ops"}
assert call("POST", "/_test/reset", body)[0] == 204


def travel(a, b):
    return 20 * (abs(a[0] - b[0]) + abs(a[1] - b[1]))


orders = {}      # oid -> {"rest": rid, "drop": (x,y), "ready": t}
cour = {c: {"loc": v["loc"], "route": [], "ev": None} for c, v in COUR.items()}
q, seq = [], [0]


def push(t, kind, payload):
    seq[0] += 1
    heapq.heappush(q, (t, seq[0], kind, payload))


def stop_loc(s):
    o = orders[s["order_id"]]
    if s["action"] == "pickup":
        return REST[o["rest"]]
    return REST[o["rest2"]] if s["action"] == "second_pickup" else o["drop"]


def stops_of(oid):
    return [{"order_id": oid, "action": "pickup"}] + (
        [{"order_id": oid, "action": "second_pickup"}] if orders[oid].get("rest2") else []) + [
        {"order_id": oid, "action": "dropoff"}]


EVENT = {"pickup": "picked_up", "second_pickup": "second_picked_up", "dropoff": "delivered"}


def schedule(c, at):
    """The courier leaves its location at `at` for the first stop of its route."""
    st = cour[c]
    st["ev"] = None
    if not st["route"]:
        return
    s = st["route"][0]
    arrive = at + travel(st["loc"], stop_loc(s))
    if s["action"] == "pickup":
        arrive = max(arrive, orders[s["order_id"]]["ready"])
    elif s["action"] == "second_pickup":
        arrive = max(arrive, orders[s["order_id"]]["ready2"])
    st["ev"] = (s["order_id"], s["action"])
    push(arrive, "report", (c, s["order_id"], s["action"]))


def apply(resp, at, reporter=None):
    held_before = {c: bool(v["route"]) for c, v in cour.items()}
    for d in resp.get("dispatches", []):
        o = orders[d["order_id"]]
        cour[d["courier_id"]]["route"] += stops_of(d["order_id"])
    for r in resp.get("routes", []):
        cour[r["courier_id"]]["route"] = r["stops"]
    for c, st in cour.items():
        if not st["route"]:
            continue
        first = (st["route"][0]["order_id"], st["route"][0]["action"])
        if c == reporter or not held_before[c] or st["ev"] != first:
            if c == reporter or not held_before[c]:
                schedule(c, at)


for i in range(40):
    push(i * 75 + rnd.randrange(0, 40), "order", i)
for t in range(60, until + 1, 60):
    push(t, "tick", None)
placed = refused = 0
while q:
    t, _, kind, p = heapq.heappop(q)
    if t > until:
        break
    if kind == "order":
        rid = rnd.choice(list(REST))
        drop = near(REST[rid], 70)
        body = {"restaurant_id": rid, "dropoff": {"x": drop[0], "y": drop[1]},
                "price": rnd.randrange(3000, 20000), "at": t}
        if p % 5 == 2:  # an order from two restaurants
            body["second_restaurant_id"] = rnd.choice([x for x in REST if x != rid])
        st, r = call("POST", "/orders", body, "demo-u1", True)
        if st == 201:
            placed += 1
            orders[r["order"]["order_id"]] = {"rest": rid, "drop": drop, "ready": r["order"]["ready_at"],
                                              "rest2": body.get("second_restaurant_id"),
                                              "ready2": r["order"]["second_ready_at"]}
            apply(r, t)
        else:
            refused += 1
    elif kind == "tick":
        st, r = call("POST", "/ticks", {"at": t}, "demo-ops", True)
        if st == 200:
            apply(r, t)
        if t % 300 == 0 and t >= 600:  # a customer cancels an order that is still waiting
            st, lst = call("GET", "/orders?status=placed&limit=1", None, "demo-ops")
            if st == 200 and lst["orders"]:
                st, r = call("POST", "/orders/%s/cancel" % lst["orders"][0]["order_id"], {"at": t}, "demo-u1", True)
                if st == 200:
                    apply(r, t)
        if t == (until // 60 // 2) * 60:  # an idle courier goes offline for the rest of the day
            idle = [c for c, v in cour.items() if not v["route"] and not v.get("off")]
            if idle:
                st, r = call("POST", "/couriers/%s/reports" % idle[0], {"event": "offline", "at": t}, "demo-" + idle[0], True)
                if st == 200:
                    cour[idle[0]]["off"] = True
                    apply(r, t)
    else:
        c, oid, action = p
        if cour[c]["ev"] != (oid, action) or not cour[c]["route"] or cour[c]["route"][0] != {"order_id": oid, "action": action}:
            continue  # superseded
        ev = EVENT[action]
        st, r = call("POST", "/couriers/%s/reports" % c, {"event": ev, "order_id": oid, "at": t}, "demo-" + c, True)
        if st == 200:
            cour[c]["loc"] = stop_loc({"order_id": oid, "action": action})
            cour[c]["route"] = cour[c]["route"][1:]
            apply(r, t, reporter=c)
            if not cour[c]["route"]:
                cour[c]["ev"] = None
print("seeded: %d orders placed, %d refused, up to second %d" % (placed, refused, until))
print(call("GET", "/summary", None, "demo-ops")[1])
