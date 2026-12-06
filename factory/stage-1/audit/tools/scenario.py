#!/usr/bin/env python
"""scenario.py BASE_URL SEED ORDERS COURIERS  — run with kickoff venv python; black-box simulator play."""
import sys, time, json
sys.path.insert(0, "/home/guy/src/tlv-buildathon-2026/challenges/dispatch/test")
from world import make_day, World, Http  # noqa
url, seed, orders, couriers = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
day = make_day(seed, stage=1, orders=orders, couriers=couriers)
t = time.time()
res = World(day, Http(url), stage=1).play()
print(json.dumps({"seed": seed, "orders": orders, "couriers": couriers, "elapsed_s": round(time.time() - t, 1),
                  "result": repr(res)[:1500]}))
