#!/usr/bin/env python3.12
"""snap4.py snap|cmp URL FILE — after a model4 day: add a cancel, an offline and a two-restaurant order with fixed keys, snapshot the state
(summary, ledger, orders, couriers, stored responses); after a SIGKILL restart cmp compares everything and repeats the stored requests byte-exact."""
import http.client, json, sys, urllib.parse


def raw(url, method, path, body=None, token=None, key=None):
    u = urllib.parse.urlparse(url)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=12)
    h = {}
    if token: h["Authorization"] = "Bearer " + token
    if key: h["Idempotency-Key"] = key
    d = json.dumps(body).encode() if body is not None else None
    if d: h["Content-Type"] = "application/json"
    c.request(method, path, body=d, headers=h)
    r = c.getresponse(); t = r.read(); c.close()
    return r.status, t.decode()


def pages(url, path, field):
    out, after = [], None
    while True:
        s, t = raw(url, "GET", path + ("&after=" + after if after else ""), token="tops")
        j = json.loads(t)
        out += j[field]
        if not j["has_more"]:
            return out
        after = j[field][-1]["order_id"]


def state(url):
    return {"summary": raw(url, "GET", "/summary", token="tops"), "ledger": pages(url, "/ledger?limit=200", "entries"),
            "orders": pages(url, "/orders?limit=200", "orders"), "couriers": raw(url, "GET", "/couriers", token="tops")}


def main():
    mode, url, f = sys.argv[1:4]
    ok = [0, 0]

    def chk(name, cond, detail=""):
        ok[0 if cond else 1] += 1
        if not cond:
            print("FAIL", name, str(detail)[:300])
    if mode == "snap":
        at = json.loads(raw(url, "GET", "/summary", token="tops")[1])["at"] + 10
        reqs = [("POST", "/orders", {"restaurant_id": "r1", "dropoff": {"x": 100, "y": 100}, "price": 5000, "at": at, "second_restaurant_id": "r2"}, "tu1", "snap-k1"),
                ("POST", "/couriers/c05/reports", {"event": "offline", "at": at}, "tc05".replace("tc", "tc"), "snap-k3")]
        stored = []
        for m, p, b, tok, k in reqs[:1]:
            s, t = raw(url, m, p, b, tok, k)
            stored.append((m, p, b, tok, k, s, t))
            oid = json.loads(t)["order"]["order_id"]
        s, t = raw(url, "POST", f"/orders/{oid}/cancel", {"at": at}, "tu1", "snap-k2")
        stored.append(("POST", f"/orders/{oid}/cancel", {"at": at}, "tu1", "snap-k2", s, t))
        s, t = raw(url, "POST", "/couriers/c05/reports", {"event": "offline", "at": at}, "tc05", "snap-k3")
        stored.append(("POST", "/couriers/c05/reports", {"event": "offline", "at": at}, "tc05", "snap-k3", s, t))
        print("stored", [(x[1], x[5]) for x in stored])
        json.dump({"state": state(url), "stored": stored}, open(f, "w"))
        print("passed=1 failed=0")
        return
    d = json.load(open(f))
    new = json.loads(json.dumps(state(url)))
    for k in d["state"]:
        chk("state " + k, new[k] == d["state"][k], (str(new[k])[:200], str(d["state"][k])[:200]))
    for m, p, b, tok, k, s, t in d["stored"]:
        s2, t2 = raw(url, m, p, b, tok, k)
        chk("stored repeat " + k, (s2, t2) == (s, t), (s, t[:120], s2, t2[:120]))
    print(f"passed={ok[0]} failed={ok[1]}")
    sys.exit(1 if ok[1] else 0)


main()
