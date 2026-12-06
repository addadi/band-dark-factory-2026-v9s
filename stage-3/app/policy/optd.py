"""Candidate D: optc with the congestion charge on busy time (travel) instead of plan end time.

Stage 3 adds scheduled orders: a plan that holds one waits for its ready_at, so its end time
(optb's charge and backlog measure) grows by idle waiting, and optc then refuses orders an
idle fleet could carry. Here a plan's backlog and an insertion's charge count only the
travel seconds (end time minus waiting at pickups). Hybrid (default): when the fleet is not
congested, a plan is re-sequenced only for a strict value gain (the earliest-finish tie-break
lost value on light days); congested, optc's rule. Everything else is optc."""
import os
import time

from . import Overrun, base, optc

MU = float(os.environ.get("OPTD_MU", "1"))
B0 = float(os.environ.get("OPTD_B0", "2000"))
HYBRID = os.environ.get("OPTD_HYBRID", "1") == "1"
step = base.step


def wstep(state, stop, orders, R, lm):
    """base.step on (t, loc, n, v, wait): wait = seconds spent waiting for ready_at."""
    t, loc, n, v, w = state
    ns = step((t, loc, n, v), stop, orders, R, lm)
    if ns is None:
        return None
    if stop["action"] == "pickup":
        arrive = t + base.travel(loc, ns[1], t)
        w += ns[0] - arrive
    return ns + (w,)


def wsim(state, stops, orders, R, lm):
    for s in stops:
        state = wstep(state, s, orders, R, lm)
        if state is None:
            return None
    return state


def best_insertion(view, order, orders, plans, deadline=None):
    R = view["restaurants"]
    at = base.now(view)
    oid = order["order_id"]
    pk = {"order_id": oid, "action": "pickup"}
    dp = {"order_id": oid, "action": "dropoff"}
    pres = {}
    backlog = 0
    for cid, c in view["couriers"].items():
        plan = plans.get(cid, [])
        lm = base.lim(c)
        t, loc, n, fixed = base.start_state(c, at, orders)
        pre = [(t, loc, n, 0, 0)]
        for s in plan:
            pre.append(wstep(pre[-1], s, orders, R, lm) if pre[-1] is not None else None)
        pres[cid] = (pre, fixed)
        if pre[-1] is not None:
            backlog += max(0, pre[-1][0] - pre[-1][4] - max(at, t))
    mu = MU if backlog / max(1, len(pres)) > B0 else 0.0
    if HYBRID:
        optc.STRICT[0] = mu == 0
    best = None
    for cid in sorted(view["couriers"]):
        if deadline is not None and time.monotonic() > deadline:
            raise Overrun("optd.best_insertion")
        c = view["couriers"][cid]
        lm = base.lim(c)
        plan = plans.get(cid, [])
        pre, fixed = pres[cid]
        if pre[-1] is None:
            continue
        old_v, old_b = pre[-1][3], pre[-1][0] - pre[-1][4]
        L = len(plan)
        for i in range(1 if fixed else 0, L + 1):
            si = pre[i]
            if si is None:
                break
            sp = wstep(si, pk, orders, R, lm)
            if sp is None:
                continue
            for j in range(i, L + 1):
                mid = wsim(sp, plan[i:j], orders, R, lm)
                if mid is None:
                    break
                sd = wstep(mid, dp, orders, R, lm)
                if sd is None:
                    continue
                end = wsim(sd, plan[j:], orders, R, lm)
                if end is None:
                    continue
                net = end[3] - old_v - mu * max(0, (end[0] - end[4]) - old_b)
                if best is None or net > best[0]:
                    best = (net, cid, i, j + 1)
    return best


def decide(view, event, deadline=None):
    return optc.decide(view, event, deadline, ins=best_insertion)
