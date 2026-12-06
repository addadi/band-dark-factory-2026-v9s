"""Stage-1's shipped logic (optb) on boundary v2: the stage-2 starting policy, but when the
fleet is congested (mean plan backlog > B0 s) every insertion is charged MU agorot per
second it adds to the courier's plan; the insertion with the largest net gain is chosen and
accepted iff net >= 3/4 price. Uncongested it is exactly the starting policy."""
import os
import time

from . import Overrun, base

MU = float(os.environ.get("OPTB_MU", "1"))
B0 = float(os.environ.get("OPTB_B0", "2000"))
THRESH = float(os.environ.get("OPTB_THRESH", "0.75"))
step, simulate, start_state = base.step, base.simulate, base.start_state


def best_insertion(view, order, orders, plans, deadline=None):
    """Raises Overrun when `deadline` (time.monotonic) passes between couriers."""
    R = view["restaurants"]
    at = base.now(view)
    oid = order["order_id"]
    pk = {"order_id": oid, "action": "pickup"}
    dp = {"order_id": oid, "action": "dropoff"}
    pres = {}
    backlog = 0
    for cid, c in view["couriers"].items():
        plan = plans.get(cid, [])
        t, loc, n, fixed = start_state(c, at, orders)
        pre = [(t, loc, n, 0)]
        for s in plan:
            pre.append(step(pre[-1], s, orders, R, base.lim(c)) if pre[-1] is not None else None)
        pres[cid] = (pre, fixed)
        end = pre[-1][0] if pre[-1] is not None else t
        backlog += max(0, end - at)
    mu = MU if backlog / max(1, len(pres)) > B0 else 0.0
    best = None
    for cid in sorted(view["couriers"]):
        if deadline is not None and time.monotonic() > deadline:
            raise Overrun("optb.best_insertion")
        c = view["couriers"][cid]
        cap = base.lim(c)
        plan = plans.get(cid, [])
        pre, fixed = pres[cid]
        if pre[-1] is None:
            continue
        old_v, old_t = pre[-1][3], pre[-1][0]
        L = len(plan)
        for i in range(1 if fixed else 0, L + 1):
            si = pre[i]
            if si is None:
                break
            sp = step(si, pk, orders, R, cap)
            if sp is None:
                continue
            for j in range(i, L + 1):
                mid = simulate(sp, plan[i:j], orders, R, cap)
                if mid is None:
                    break
                sd = step(mid, dp, orders, R, cap)
                if sd is None:
                    continue
                end = simulate(sd, plan[j:], orders, R, cap)
                if end is None:
                    continue
                net = end[3] - old_v - mu * (end[0] - old_t)
                if best is None or net > best[0]:
                    best = (net, cid, i, j + 1)
    return best


def decide(view, event, deadline=None):
    base.use_traffic(view.get("traffic"))
    orders = dict(view["orders"])
    plans = base.current_plans(view)
    accept = None
    if event["kind"] == "order":
        order = dict(event["order"])
        order.setdefault("picked_up", False)
        orders[order["order_id"]] = order
        view = dict(view, orders=orders)
        best = best_insertion(view, order, orders, plans, deadline)
        accept = best is not None and best[0] >= THRESH * order["price"]
        if accept:
            _, cid, i, j = best
            p = list(plans.get(cid, []))
            p.insert(i, {"order_id": order["order_id"], "action": "pickup"})
            p.insert(j, {"order_id": order["order_id"], "action": "dropoff"})
            plans[cid] = p
    dispatches, routes = base.dispatch(view, plans, orders)
    decision = {"plans": {cid: p for cid, p in plans.items() if p}, "dispatches": dispatches, "routes": routes}
    if accept is not None:
        decision["accept"] = accept
    return decision
