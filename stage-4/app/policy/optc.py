"""Exact re-sequencing of one courier's plan (used by optd; stage-2 candidate C).

Depth-first search over every order of a plan's stops that keeps each dropoff after all of its
order's pickups (one or two), the capacity, the shift end and the fixed next stop of a courier
on its way (or the stop taken back by an undo), maximizing the plan's value, then the earliest
finish."""
import os
import time

from . import base

MAX_STOPS = int(os.environ.get("OPTC_MAX_STOPS", "9"))
step = base.step


def resequence(c, plan, at, orders, R, deadline):
    """Best valid ordering of `plan` for courier c: (value, end_t, stops) or None."""
    t, loc, n, fixed = base.start_state(c, at, orders)
    lm = base.lim(c)
    if len(plan) > MAX_STOPS or len(plan) < 2:
        return None
    head = []
    st = (t, loc, n, 0)
    rest = list(plan)
    if fixed:
        st = step(st, rest[0], orders, R, lm)
        if st is None:
            return None
        head = [rest.pop(0)]
    best = [None]
    count = [0]

    def dfs(state, remaining, seq):
        count[0] += 1
        if deadline is not None and count[0] % 256 == 0 and time.monotonic() > deadline:
            raise base.Late("resequence")
        if not remaining:
            key = (state[3], -state[0])
            if best[0] is None or key > best[0][0]:
                best[0] = (key, list(seq))
            return
        for k, s in enumerate(remaining):
            if s["action"] == "dropoff" and any(r["order_id"] == s["order_id"] and r["action"] != "dropoff"
                                                for r in remaining):
                continue
            ns = step(state, s, orders, R, lm)
            if ns is None:
                continue
            seq.append(s)
            dfs(ns, remaining[:k] + remaining[k + 1:], seq)
            seq.pop()

    try:
        dfs(st, rest, [])
    except TimeoutError:
        pass
    if best[0] is None:
        return None
    (v, neg_t), seq = best[0]
    return v, -neg_t, head + seq


def improve(view, cid, plans, orders, deadline, strict=False):
    """Replace cid's plan by its best re-sequencing when that is better: a higher value, or
    (unless strict) the same value finishing earlier."""
    c = view["couriers"][cid]
    plan = plans.get(cid, [])
    if len(plan) < 3:
        return
    R = view["restaurants"]
    at = base.now(view)
    cur = base.simulate(base.start_state(c, at, orders)[:3] + (0,), plan, orders, R, base.lim(c))
    r = resequence(c, plan, at, orders, R, deadline)
    if r is None:
        return
    if cur is None or r[0] > cur[3] or (not strict and (r[0], -r[1]) > (cur[3], -cur[0])):
        plans[cid] = r[2]


def decide(view, event, deadline=None):
    from . import optd
    return optd.decide(view, event, deadline, mu_on=False, hybrid=False)
