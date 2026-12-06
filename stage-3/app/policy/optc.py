"""Candidate C (exact sequencing family).

The starting policy only ever inserts a new order into a fixed sequence of stops. Here a
courier's whole plan is re-sequenced exactly (depth-first search over every order of its
stops that keeps each pickup before its dropoff, the capacity, and the fixed next stop of a
courier on its way), maximizing the plan's value, then the earliest finish:
- after an order is inserted (the starting policy's choice of courier and acceptance), and
- for the courier whose report this request is (it may reorder all of its stops).
The stage-1 congestion charge (MU=1 agorot/s when mean plan backlog > B0=2000 s) picks the insertion and decides acceptance."""
import os
import time

from . import base

MAX_STOPS = int(os.environ.get("OPTC_MAX_STOPS", "9"))
MU = float(os.environ.get("OPTC_MU", "1"))
B0 = float(os.environ.get("OPTC_B0", "2000"))
ON_INSERT = os.environ.get("OPTC_ON_INSERT", "1") == "1"
ON_REPORT = os.environ.get("OPTC_ON_REPORT", "1") == "1"
MIN_GAIN = int(os.environ.get("OPTC_MIN_GAIN", "0"))
STRICT = [False]  # set per request by a caller (optd hybrid): strict value gain only
step = base.step


def resequence(c, plan, at, orders, R, deadline):
    """Best valid ordering of `plan` for courier c: (value, end_t, stops) or None."""
    t, loc, n, fixed = base.start_state(c, at, orders)
    cap = base.lim(c)
    if len(plan) > MAX_STOPS or len(plan) < 2:
        return None
    head = []
    st = (t, loc, n, 0)
    rest = list(plan)
    if fixed:
        st = step(st, rest[0], orders, R, cap)
        if st is None:
            return None
        head = [rest.pop(0)]
    picked_in_plan = {s["order_id"] for s in rest if s["action"] == "pickup"}
    best = [None]
    count = [0]

    def dfs(state, remaining, seq, done_pickups):
        count[0] += 1
        if deadline is not None and count[0] % 256 == 0 and time.monotonic() > deadline:
            raise TimeoutError
        if not remaining:
            key = (state[3], -state[0])
            if best[0] is None or key > best[0][0]:
                best[0] = (key, list(seq))
            return
        for k, s in enumerate(remaining):
            if s["action"] == "dropoff" and s["order_id"] in picked_in_plan and s["order_id"] not in done_pickups:
                continue
            ns = step(state, s, orders, R, cap)
            if ns is None:
                continue
            seq.append(s)
            if s["action"] == "pickup":
                done_pickups.add(s["order_id"])
            dfs(ns, remaining[:k] + remaining[k + 1:], seq, done_pickups)
            if s["action"] == "pickup":
                done_pickups.discard(s["order_id"])
            seq.pop()

    try:
        dfs(st, rest, [], set())
    except TimeoutError:
        pass
    if best[0] is None:
        return None
    (v, neg_t), seq = best[0]
    return v, -neg_t, head + seq


def improve(view, cid, plans, orders, deadline):
    c = view["couriers"][cid]
    plan = plans.get(cid, [])
    if len(plan) < 3:
        return
    R = view["restaurants"]
    cur = base.simulate(base.start_state(c, base.now(view), orders)[:3] + (0,), plan, orders, R, base.lim(c))
    r = resequence(c, plan, base.now(view), orders, R, deadline)
    if r is None:
        return
    tie = MIN_GAIN == 0 and not STRICT[0]
    if cur is None or r[0] > cur[3] + MIN_GAIN or (tie and (r[0], -r[1]) > (cur[3], -cur[0])):
        plans[cid] = r[2]


def decide(view, event, deadline=None, ins=None):
    base.use_traffic(view.get("traffic"))
    dl = None if deadline is None else deadline - 0.05
    orders = dict(view["orders"])
    plans = base.current_plans(view)
    accept = None
    if event["kind"] == "order":
        order = dict(event["order"])
        order.setdefault("picked_up", False)
        orders[order["order_id"]] = order
        view = dict(view, orders=orders)
        if ins is not None:
            best = ins(view, order, orders, plans, dl)
            accept = best is not None and 4 * best[0] >= 3 * order["price"]
        elif MU > 0:
            from . import optb
            optb.MU, optb.B0 = MU, B0
            best = optb.best_insertion(view, order, orders, plans, dl)
            accept = best is not None and 4 * best[0] >= 3 * order["price"]
        else:
            best = base.best_insertion(view, order, orders, plans)
            accept = best is not None and 4 * best[0] >= 3 * order["price"]
        if accept:
            _, cid, i, j = best
            p = list(plans.get(cid, []))
            p.insert(i, {"order_id": order["order_id"], "action": "pickup"})
            p.insert(j, {"order_id": order["order_id"], "action": "dropoff"})
            plans[cid] = p
            if ON_INSERT:
                improve(view, cid, plans, orders, dl)
    elif ON_REPORT and event["kind"] == "report" and event.get("courier_id") in view["couriers"]:
        improve(view, event["courier_id"], plans, orders, dl)
    dispatches, routes = base.dispatch(view, plans, orders)
    decision = {"plans": {cid: p for cid, p in plans.items() if p}, "dispatches": dispatches, "routes": routes}
    if accept is not None:
        decision["accept"] = accept
    return decision
