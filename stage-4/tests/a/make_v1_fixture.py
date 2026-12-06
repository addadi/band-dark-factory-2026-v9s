"""Write tests/a/fixtures/v1_export.json with the ACCEPTED stage-1 service (repo stage-1/).
usage: python3.12 tests/a/make_v1_fixture.py   (uses port 19252 and a scratch dir under /var/tmp/sx-builder-a)"""
import http.client
import json
import os
import subprocess
import sys
import tempfile
import time

PORT = 19252
HERE = os.path.dirname(os.path.abspath(__file__))
STAGE1 = os.path.abspath(os.path.join(HERE, "..", "..", "..", "stage-1"))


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
data = tempfile.mkdtemp(prefix="v1fx-", dir="/var/tmp/sx-builder-a")
p = subprocess.Popen([sys.executable, "-m", "app.main"], cwd=STAGE1, stderr=subprocess.DEVNULL,
                     env=dict(os.environ, PORT=str(PORT), DATA_DIR=data))
try:
    for _ in range(100):
        try:
            if call("GET", "/health")[0] == 200:
                break
        except OSError:
            time.sleep(0.05)
    R = {"restaurants": [{"restaurant_id": "r1", "location": {"x": 10, "y": 12}, "prep_seconds": 600}],
         "couriers": [{"courier_id": "c%d" % i, "location": {"x": 10, "y": 12}, "token": "tc%d" % i} for i in (1, 2, 3)],
         "customers": [{"customer_id": "u1", "token": "tu1"}], "ops_token": "tops"}
    assert call("POST", "/_test/reset", R)[0] == 204
    order = lambda at, price: {"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18}, "price": price, "at": at}
    s, a = call("POST", "/orders", order(0, 8400), "tu1", "k-a")
    s, b = call("POST", "/orders", order(0, 9000), "tu1", "k-b")
    assert s == 201, (a, b)
    ca, cb = a["order"]["courier_id"] or a["dispatches"][0]["courier_id"], b["dispatches"][0]["courier_id"]
    print(call("POST", "/couriers/%s/reports" % ca, {"event": "picked_up", "order_id": a["order"]["order_id"], "at": 600}, "tc" + ca[1:], "k-p1"))
    print(call("POST", "/couriers/%s/reports" % ca, {"event": "delivered", "order_id": a["order"]["order_id"], "at": 900}, "tc" + ca[1:], "k-d1"))
    s, c = call("POST", "/orders", order(910, 7000), "tu1", "k-c")
    print(s, c)
    print(call("POST", "/couriers/%s/reports" % cb, {"event": "picked_up", "order_id": b["order"]["order_id"], "at": 920}, "tc" + cb[1:], "k-p2"))
    print(call("POST", "/ticks", {"at": 960}, "tops", "k-t1"))
    st, doc = call("GET", "/_test/export")
    assert st == 200 and doc["format"] == "dispatch-export-v1"
    with open(os.path.join(HERE, "fixtures", "v1_export.json"), "w") as f:
        json.dump(doc, f, indent=1, sort_keys=False)
    print({cid: (c["status"], c["order_id"]) for cid, c in doc["state"]["couriers"].items()}, len(doc["idem"]), "idem entries")
finally:
    p.kill()
    p.wait()
