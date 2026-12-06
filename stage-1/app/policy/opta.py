"""Candidate A (insertion family + rebalancing).

On top of §12 insertion (same acceptance rule): queued, undispatched orders are not fixed
to a courier. An idle courier with an empty queue takes the queued order whose move raises
the total plan value most (STEAL), and an idle courier is only dispatched its queue head
when waiting longer would delay the pickup (HOLD)."""
import os
import time

from . import base

STEAL = os.environ.get("OPTA_STEAL", "1") == "1"
HOLD = os.environ.get("OPTA_HOLD", "0") == "1"
travel = base.travel
qv = base.queue_value


def steal(view, orders, queues, deadline):
    R = view["restaurants"]
    C = view["couriers"]
    cur = {}
    for cid, q in queues.items():
        if q:
            c = C[cid]
            cur[cid] = qv(c["free_at"], c["free_location"], q, orders, R)
    for b in sorted(C):
        cb = C[b]
        if cb["status"] != "idle" or queues.get(b):
            continue
        if deadline is not None and time.monotonic() > deadline:
            break
        best = None
        for a, q in queues.items():
            if a == b or len(q) < 1 or cur.get(a) is None:
                continue
            ca = C[a]
            for i, oid in enumerate(q):
                rest = q[:i] + q[i + 1:]
                va = qv(ca["free_at"], ca["free_location"], rest, orders, R)
                if va is None:
                    continue
                vb = qv(cb["free_at"], cb["free_location"], [oid], orders, R)
                if vb is None:
                    continue
                g = va + vb - cur[a]
                if g > 0 and (best is None or g > best[0]):
                    best = (g, a, i, va)
        if best:
            g, a, i, va = best
            oid = queues[a][i]
            queues[a] = queues[a][:i] + queues[a][i + 1:]
            cur[a] = va
            queues[b] = [oid]
            cur[b] = qv(cb["free_at"], cb["free_location"], [oid], orders, R)


def dispatch(view, queues, orders):
    out = []
    R = view["restaurants"]
    at = view["at"]
    for cid in sorted(view["couriers"]):
        c = view["couriers"][cid]
        q = queues.get(cid)
        if c["status"] != "idle" or not q:
            continue
        o = orders[q[0]]
        if HOLD and at + 60 + travel(c["location"], R[o["restaurant_id"]]) <= o["ready_at"]:
            continue
        out.append([cid, q[0]])
        queues[cid] = q[1:]
    return out


def decide(view, event, deadline=None):
    queues = {cid: [o for o in q if o in view["pending"]] for cid, q in view["queues"].items()}
    orders = dict(view["pending"])
    accept = None
    if event["kind"] == "order":
        order = event["order"]
        orders[order["order_id"]] = order
        best = base.best_insertion(view, order, orders, queues)
        accept = best is not None and 4 * best[0] >= 3 * order["price"]
        if accept:
            _, cid, pos = best
            q = queues.get(cid, [])
            queues[cid] = q[:pos] + [order["order_id"]] + q[pos:]
    if STEAL:
        steal(view, orders, queues, None if deadline is None else deadline - 0.1)
    dispatches = dispatch(view, queues, orders)
    decision = {"queues": {cid: q for cid, q in queues.items() if q}, "dispatches": dispatches}
    if accept is not None:
        decision["accept"] = accept
    return decision
