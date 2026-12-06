"""Candidate B (opportunity-cost family).

Courier time is the scarce resource at peaks and an order's price does not depend on its
length, so an insertion is charged MU (1) agorot per second it adds to the courier's queue
whenever the fleet is congested (mean queue backlog > B0 = 1500 seconds). The insertion with the
largest gain - charge is chosen and accepted iff that net gain >= 3/4 of the price
(the §12 rule when the fleet is not congested)."""
import os

from . import base

MU = float(os.environ.get("OPTB_MU", "1"))
B0 = float(os.environ.get("OPTB_B0", "1500"))
THRESH = float(os.environ.get("OPTB_THRESH", "0.75"))
RAMP = float(os.environ.get("OPTB_RAMP", "0"))  # >0: charge rises linearly from B0 - RAMP to B0 + RAMP
travel = base.travel
order_value = base.order_value


def evaluate(start, loc, oids, orders, restaurants):
    t, total = start, 0
    for oid in oids:
        o = orders[oid]
        if t > o["promised_by"]:
            return None
        r = restaurants[o["restaurant_id"]]
        t = max(t + travel(loc, r), o["ready_at"]) + travel(r, o["dropoff"])
        late = t - o["promised_by"]
        if late > 1800:
            return None
        total += order_value(o["price"], late)
        loc = o["dropoff"]
    return total, t


def decide(view, event, deadline=None):
    queues = {cid: [o for o in q if o in view["pending"]] for cid, q in view["queues"].items()}
    accept = None
    if event["kind"] == "order":
        order = event["order"]
        oid = order["order_id"]
        orders = dict(view["pending"])
        orders[oid] = order
        R = view["restaurants"]
        at = view["at"]
        cur = {}
        backlog = 0
        for cid, c in view["couriers"].items():
            q = queues.get(cid, [])
            r = evaluate(c["free_at"], c["free_location"], q, orders, R)
            cur[cid] = r if r is not None else (0, c["free_at"])
            backlog += max(0, cur[cid][1] - at)
        b = backlog / max(1, len(cur))
        if RAMP > 0:
            mu = MU * min(1.0, max(0.0, (b - B0 + RAMP) / (2 * RAMP)))
        else:
            mu = MU if b > B0 else 0.0
        best = None
        for cid in sorted(view["couriers"]):
            c = view["couriers"][cid]
            q = queues.get(cid, [])
            ov, oe = cur[cid]
            for pos in range(len(q) + 1):
                r = evaluate(c["free_at"], c["free_location"], q[:pos] + [oid] + q[pos:], orders, R)
                if r is None:
                    continue
                net = r[0] - ov - mu * (r[1] - oe)
                if best is None or net > best[0]:
                    best = (net, cid, pos)
        accept = best is not None and best[0] >= THRESH * order["price"]
        if accept:
            _, cid, pos = best
            q = queues.get(cid, [])
            queues[cid] = q[:pos] + [oid] + q[pos:]
    dispatches = base.dispatch_idle(view, queues)
    decision = {"queues": {cid: q for cid, q in queues.items() if q}, "dispatches": dispatches}
    if accept is not None:
        decision["accept"] = accept
    return decision
