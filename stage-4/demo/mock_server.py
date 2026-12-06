"""Walk the console before the service is complete (or without it): serves /console from the app
and answers /summary, /couriers, /orders from a populated demonstration day.
usage: python3 demo/mock_server.py PORT [--empty]     token: demo-ops
POST /_mock/offline?on=1|0 makes every API answer 503 (the 'service unreachable' state)."""
import json
import os
import random
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from app import server as appserver  # noqa: E402

TOKEN = "demo-ops"
STATE = {"offline": False}


def placed_at_of(n):
    return 600 + n * 90


def build(empty):
    if empty:
        return [], [], {"at": 0, "accepted": 0, "cancelled": 0, "delivered": 0, "value": 0}
    rnd = random.Random(7)
    couriers, orders = [], []
    for i in range(1, 13):
        cap = rnd.choice([1, 2, 2, 3, 4])
        couriers.append({"courier_id": "c%02d" % i, "status": "idle", "location": {"x": rnd.randrange(400), "y": rnd.randrange(400)},
                         "order_id": None, "delivered_count": rnd.randrange(0, 9), "capacity": cap, "order_ids": [], "route": [],
                         "shift": {"start": 3600, "end": 28800} if i == 3 else ({"start": 0, "end": 5400} if i == 5 else None),
                         "offline": i in (7, 11)})
    statuses = ["delivered"] * 22 + ["picked_up"] * 8 + ["dispatched"] * 12 + ["placed"] * 18 + ["cancelled"] * 6
    for n, st in enumerate(statuses, start=1):
        oid = "ord-%07d" % n
        orders.append({"order_id": oid, "customer_id": "u%d" % (1 + n % 4), "restaurant_id": "r%d" % (1 + n % 5),
                       "dropoff": {"x": rnd.randrange(400), "y": rnd.randrange(400)}, "price": rnd.randrange(1000, 100000),
                       "status": st, "placed_at": 600 + n * 90, "ready_at": 1200 + n * 90, "promised_by": 2500 + n * 90,
                       "courier_id": None, "dispatched_at": None, "picked_up_at": None, "delivered_at": None,
                       "cancelled_at": (placed_at_of(n) + 300) if st == "cancelled" else None})
    open_orders = [o for o in orders if o["status"] in ("dispatched", "picked_up")]
    free = list(couriers)
    rnd.shuffle(free)
    i = 0
    for c in free[:9]:
        take = open_orders[i:i + rnd.randint(1, c["capacity"])]
        i += len(take)
        if not take:
            break
        c["order_ids"] = [o["order_id"] for o in take]
        stops = []
        for o in take:
            o["courier_id"] = c["courier_id"]
            if o["status"] == "dispatched":
                stops.append({"order_id": o["order_id"], "action": "pickup"})
        for o in take:
            stops.append({"order_id": o["order_id"], "action": "dropoff"})
        c["route"] = stops
        c["status"] = "to_pickup" if stops[0]["action"] == "pickup" else "to_dropoff"
        c["order_id"] = stops[0]["order_id"]
    for c in couriers:  # a two-restaurant order: its second pickup follows the first
        if c["courier_id"] != "c03":
            for k, stop in enumerate(c["route"]):
                if stop["action"] == "pickup":
                    c["route"].insert(k + 1, {"order_id": stop["order_id"], "action": "second_pickup"})
                    break
            else:
                continue
            break
    for o in orders:
        if o["status"] == "delivered":
            o["courier_id"] = "c%02d" % rnd.randint(1, 12)
    summary = {"at": 9840, "accepted": len(orders), "cancelled": 6, "delivered": 22, "value": 21877340}
    return couriers, orders, summary


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    couriers, orders, summary = [], [], {}

    def log_message(self, *a):
        pass

    def send(self, status, body, ctype="application/json", extra=()):
        payload = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(payload)))
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self):
        u = urlsplit(self.path)
        if u.path == "/_mock/offline":
            STATE["offline"] = parse_qs(u.query).get("on", ["1"])[0] == "1"
            return self.send(204, b"")
        self.send(404, {"error": {"code": "not_found", "message": "x"}})

    def do_GET(self):
        u = urlsplit(self.path)
        if u.path == "/console":
            return self.send(200, bytes(appserver.CONSOLE), "text/html; charset=utf-8",
                             [("Content-Security-Policy", appserver.CONSOLE_CSP)])
        if STATE["offline"]:
            return self.send(503, {"error": {"code": "unavailable", "message": "down"}})
        auth = self.headers.get("Authorization", "")
        if auth != "Bearer " + TOKEN:
            code = 403 if auth == "Bearer demo-courier" else 401
            return self.send(code, {"error": {"code": "forbidden" if code == 403 else "unauthenticated", "message": "no"}})
        q = parse_qs(u.query)
        if u.path == "/summary":
            return self.send(200, self.summary)
        if u.path == "/couriers":
            return self.send(200, {"couriers": self.couriers})
        if u.path == "/orders":
            st = q.get("status", [""])[0]
            lim = int(q.get("limit", ["50"])[0])
            rows = [o for o in self.orders if not st or o["status"] == st]
            return self.send(200, {"orders": rows[:lim], "has_more": len(rows) > lim})
        self.send(404, {"error": {"code": "not_found", "message": "x"}})


if __name__ == "__main__":
    port = int(sys.argv[1])
    H.couriers, H.orders, H.summary = build("--empty" in sys.argv)
    print("mock on", port, "token", TOKEN, flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
