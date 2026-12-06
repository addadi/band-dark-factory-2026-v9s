"""Write tests/a/fixtures/v2_export.json with the ACCEPTED stage-2 service (repo stage-2/).
usage: python3.12 tests/a/make_v2_fixture.py   (uses port 19257 and a scratch dir under /var/tmp/sx-builder-a)"""
import http.client
import json
import os
import subprocess
import sys
import tempfile
import time

PORT = 19257
HERE = os.path.dirname(os.path.abspath(__file__))
STAGE2 = os.path.abspath(os.path.join(HERE, "..", "..", "..", "stage-2"))


def call(method, path, body=None, token=None, key=None):
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=5)
    h = {}
    if token:
        h["Authorization"] = "Bearer " + token
    if key:
        h["Idempotency-Key"] = key
    c.request(method, path, json.dumps(body) if body is not None else None, h)
    r = c.getresponse()
    t = r.read()
    return r.status, (json.loads(t) if t else None)


os.makedirs("/var/tmp/sx-builder-a", exist_ok=True)
data = tempfile.mkdtemp(prefix="v2fx-", dir="/var/tmp/sx-builder-a")
p = subprocess.Popen([sys.executable, "-m", "app.main"], cwd=STAGE2, stderr=subprocess.DEVNULL,
                     env=dict(os.environ, PORT=str(PORT), DATA_DIR=data))
try:
    for _ in range(100):
        try:
            if call("GET", "/health")[0] == 200:
                break
        except OSError:
            time.sleep(0.05)
    R = {"restaurants": [{"restaurant_id": "r1", "location": {"x": 10, "y": 12}, "prep_seconds": 600}],
         "couriers": [{"courier_id": "c1", "location": {"x": 10, "y": 12}, "token": "tc1", "capacity": 2},
                      {"courier_id": "c2", "location": {"x": 10, "y": 12}, "token": "tc2"},
                      {"courier_id": "c3", "location": {"x": 40, "y": 40}, "token": "tc3", "capacity": 3}],
         "customers": [{"customer_id": "u1", "token": "tu1"}], "ops_token": "tops"}
    assert call("POST", "/_test/reset", R)[0] == 204
    order = lambda at, price, x=30, y=18: {"restaurant_id": "r1", "dropoff": {"x": x, "y": y}, "price": price, "at": at}
    placed = []
    for i, (at, price, x, y) in enumerate([(0, 8400, 30, 18), (5, 9000, 31, 18), (10, 7000, 12, 40), (20, 6500, 33, 20)]):
        s, r = call("POST", "/orders", order(at, price, x, y), "tu1", "k-o%d" % i)
        print("order", s, r.get("order", r).get("order_id") if isinstance(r, dict) else r,
              [d["courier_id"] for d in r.get("dispatches", [])] if isinstance(r, dict) else "")
        placed.append(r)
    # the first courier with an order picks it up and delivers it; the rest stay in flight
    holder = call("GET", "/couriers", None, "tops")[1]["couriers"]
    first = [c for c in holder if c["route"]][0]
    oid = first["route"][0]["order_id"]
    print(call("POST", "/couriers/%s/reports" % first["courier_id"],
               {"event": "picked_up", "order_id": oid, "at": 700}, "t" + first["courier_id"], "k-p1"))
    print(call("POST", "/ticks", {"at": 800}, "tops", "k-t1"))
    st, doc = call("GET", "/_test/export")
    assert st == 200 and doc["format"] == "dispatch-export-v2"
    with open(os.path.join(HERE, "fixtures", "v2_export.json"), "w") as f:
        json.dump(doc, f, indent=1, sort_keys=False)
    print({cid: (c["capacity"], c["order_ids"], len(c["route"])) for cid, c in doc["state"]["couriers"].items()},
          len(doc["idem"]), "idem entries")
finally:
    p.kill()
    p.wait()
