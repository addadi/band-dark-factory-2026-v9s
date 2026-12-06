"""Play make_day() days over HTTP against a running service (black-box World).
usage (kickoff venv): python http_play.py <url> <seed> <orders> <couriers> <restaurants>
prints the Result fields the simulator reports, as JSON."""
import json
import os
import sys
import time

sys.path.insert(0, "/home/guy/src/tlv-buildathon-2026/challenges/dispatch/test")
import world  # noqa: E402

url, seed, no, nc, nr = sys.argv[1], *map(int, sys.argv[2:6])
day = world.make_day(seed, stage=4, orders=no, couriers=nc, restaurants=nr)
if os.environ.get("NOLATE") == "1":
    day["late"] = {"share": 0, "longest": 0}  # control run: no late reports (lab can match exactly)
    day["mistakes"] = {"share": 0}  # and no mistaken reports (the lab does not model undo)
t0 = time.time()
res = world.World(day, world.Http(url), stage=4).play()
out = {"seed": seed, "orders": no, "couriers": nc, "restaurants": nr, "wall_s": round(time.time() - t0, 1)}
for k in dir(res):
    if k.startswith("_"):
        continue
    v = getattr(res, k)
    if callable(v):
        continue
    if isinstance(v, (int, float, str, bool)) or v is None:
        out[k] = v
    elif isinstance(v, (list, dict)):
        out[k + "_len"] = len(v)
print(json.dumps(out))
