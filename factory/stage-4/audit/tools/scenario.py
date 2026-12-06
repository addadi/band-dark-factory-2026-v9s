#!/usr/bin/env python
"""scenario.py BASE_URL SEED ORDERS COURIERS RESTAURANTS — kickoff-venv python; black-box simulator play over HTTP.
prints value, refused, delivered and the slowest request (client side, http.client wrap)."""
import sys, time, json, http.client
sys.path.insert(0, "/home/guy/src/tlv-buildathon-2026/challenges/dispatch/test")
from world import make_day, World, Http  # noqa
url, seed, orders, couriers, rest = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5])
lat = []
_req, _get = http.client.HTTPConnection.request, http.client.HTTPConnection.getresponse
def req(self, *a, **k):
    self._t0 = time.time(); return _req(self, *a, **k)
def get(self, *a, **k):
    r = _get(self, *a, **k)
    lat.append(time.time() - getattr(self, "_t0", time.time())); return r
http.client.HTTPConnection.request, http.client.HTTPConnection.getresponse = req, get
day = make_day(seed, stage=int(__import__("os").environ.get("STAGE_N","1")), orders=orders, couriers=couriers, restaurants=rest)
t = time.time()
res = World(day, Http(url), stage=int(__import__("os").environ.get("STAGE_N","1"))).play()
print(json.dumps({"seed": seed, "orders": orders, "couriers": couriers, "restaurants": rest, "elapsed_s": round(time.time() - t, 1),
                  "value": res.value, "refused": res.refused, "delivered": len(res.delivered), "calls": res.calls,
                  "timed_requests": len(lat), "slowest_ms": round(max(lat) * 1000, 1) if lat else None}))
