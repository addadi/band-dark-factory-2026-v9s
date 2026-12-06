"""Stage-3 starting policy: the stage-2 plan policy with traffic, shifts and scheduled orders.

A plan = the courier's route followed by pickup/dropoff stops of orders planned for it and
not yet dispatched. Value = what its orders are worth (§9) when the stops are made in turn.
Impossible if more orders on board than capacity, leaving for a pickup after promised_by or
at/after the end of the courier's shift, or an order arriving > 1800 s late.
Stage-3 changes: a trip takes the rate in force when the courier leaves; a courier whose last
report was late leaves no earlier than the highest accepted `at`; a plan starts no earlier
than the courier's shift; an order is dispatched no earlier than 1800 s before its ready_at,
and only to a courier on shift.

View v3 fields read here: traffic, max_at, couriers[cid].shift; all optional (stage-2 views
behave as before).
"""
from bisect import bisect_right

LATE_LIMIT = 1800
EARLY_DISPATCH = 1800
DEFAULT_TABLE = [{"from": 0, "seconds_per_block": 20}]

# Traffic table of the request being decided (set by use_traffic; one policy call at a time,
# under the service's state lock).
_FROM = [0]
_RATE = [20]


def use_traffic(table):
    global _FROM, _RATE
    table = table or DEFAULT_TABLE
    _FROM = [e["from"] for e in table]
    _RATE = [e["seconds_per_block"] for e in table]


def rate(t):
    return _RATE[bisect_right(_FROM, t) - 1] if t >= 0 else _RATE[0]


def travel(a, b, t=0):
    return rate(t) * (abs(a["x"] - b["x"]) + abs(a["y"] - b["y"]))


def order_value(price, late):
    if late <= 0:
        return price
    if late <= LATE_LIMIT:
        return price * (LATE_LIMIT - late) // LATE_LIMIT
    return -(price // 2)


def now(view):
    """Time decisions are made at: the highest accepted `at` (a late report's own `at` is lower)."""
    m = view.get("max_at")
    return view["at"] if m is None else max(view["at"], m)


def lim(c):
    """(capacity, shift end or None): the per-courier limits step() checks."""
    sh = c.get("shift")
    return (c["capacity"], sh["end"] if sh else None)


def on_shift(c, t):
    sh = c.get("shift")
    return sh is None or sh["start"] <= t < sh["end"]


def start_state(c, at, orders):
    """(t, loc, on_board, fixed) where the plan's simulation starts; fixed = keep stop 0.
    `at` is now(view)."""
    on_board = sum(1 for oid in c["order_ids"] if orders[oid].get("picked_up"))
    if c.get("on_its_way") and c["route"]:
        return c["leave_at"], c["location"], on_board, True
    t = at
    if c.get("leave_at") is not None and c["leave_at"] > t:
        t = c["leave_at"]
    sh = c.get("shift")
    if sh and sh["start"] > t:
        t = sh["start"]
    return t, c["location"], on_board, False


def step(state, stop, orders, restaurants, lm):
    """Advance (t, loc, on_board, value) over one stop; None if impossible.
    lm = lim(c) = (capacity, shift end or None)."""
    t, loc, n, v = state
    o = orders[stop["order_id"]]
    if stop["action"] == "pickup":
        if t > o["promised_by"]:
            return None
        if lm[1] is not None and t >= lm[1]:
            return None
        r = restaurants[o["restaurant_id"]]
        t = max(t + rate(t) * (abs(loc["x"] - r["x"]) + abs(loc["y"] - r["y"])), o["ready_at"])
        n += 1
        if n > lm[0]:
            return None
        return (t, r, n, v)
    d = o["dropoff"]
    t = t + rate(t) * (abs(loc["x"] - d["x"]) + abs(loc["y"] - d["y"]))
    late = t - o["promised_by"]
    if late > LATE_LIMIT:
        return None
    return (t, d, n - 1, v + order_value(o["price"], late))


def simulate(state, stops, orders, restaurants, lm):
    for s in stops:
        state = step(state, s, orders, restaurants, lm)
        if state is None:
            return None
    return state


def plan_value(c, plan, at, orders, restaurants):
    t, loc, n, _ = start_state(c, at, orders)
    st = simulate((t, loc, n, 0), plan, orders, restaurants, lim(c))
    return None if st is None else st[3]


def best_insertion(view, order, orders, plans):
    """(gain, cid, i, j): pickup at index i, dropoff at index j of the new plan."""
    R = view["restaurants"]
    at = now(view)
    oid = order["order_id"]
    pk = {"order_id": oid, "action": "pickup"}
    dp = {"order_id": oid, "action": "dropoff"}
    best = None
    for cid in sorted(view["couriers"]):
        c = view["couriers"][cid]
        lm = lim(c)
        plan = plans.get(cid, [])
        t, loc, n, fixed = start_state(c, at, orders)
        # prefix states: pre[k] = state after the first k stops
        pre = [(t, loc, n, 0)]
        for s in plan:
            nxt = step(pre[-1], s, orders, R, lm) if pre[-1] is not None else None
            pre.append(nxt)
        old = pre[-1][3] if pre[-1] is not None else None
        if old is None:
            continue  # an impossible plan cannot take a new order
        lo = 1 if fixed else 0
        L = len(plan)
        for i in range(lo, L + 1):
            si = pre[i]
            if si is None:
                break
            sp = step(si, pk, orders, R, lm)
            if sp is None:
                continue
            for j in range(i, L + 1):
                # stops plan[i:j] between pickup and dropoff, then the dropoff, then plan[j:]
                mid = simulate(sp, plan[i:j], orders, R, lm)
                if mid is None:
                    break
                sd = step(mid, dp, orders, R, lm)
                if sd is None:
                    continue
                end = simulate(sd, plan[j:], orders, R, lm)
                if end is None:
                    continue
                gain = end[3] - old
                if best is None or gain > best[0]:
                    best = (gain, cid, i, j + 1)
    return best


def current_plans(view):
    """Previous plans reconciled with the routes and pending orders now in the view."""
    pending = set(view["pending"])
    used = set()
    plans = {}
    for cid in sorted(view["couriers"]):
        c = view["couriers"][cid]
        route = c["route"]
        rset = {(s["order_id"], s["action"]) for s in route}
        held = set(c["order_ids"])
        keep = []
        for s in view.get("plans", {}).get(cid, []):
            o = s["order_id"]
            if o in held:
                if (o, s["action"]) in rset:
                    keep.append(s)
            elif o in pending and o not in used:
                keep.append(s)
        planned = []
        for s in keep:
            if s["order_id"] not in held and s["order_id"] not in planned:
                planned.append(s["order_id"])
        used.update(planned)
        if [s for s in keep if s["order_id"] in held] != list(route):
            keep = list(route)
            for o in planned:
                keep += [{"order_id": o, "action": "pickup"}, {"order_id": o, "action": "dropoff"}]
        plans[cid] = keep
    return plans


def dispatch(view, plans, orders=None):
    """Each courier on shift with room is dispatched, in plan order, its planned orders whose
    ready_at is at most 1800 s away (passing over the others); route = plan restricted to the
    orders it then holds."""
    orders = view["orders"] if orders is None else orders
    t = now(view)
    dispatches, routes = [], {}
    for cid in sorted(view["couriers"]):
        c = view["couriers"][cid]
        plan = plans.get(cid, [])
        held = set(c["order_ids"])
        room = c["capacity"] - len(held)
        new = []
        if room > 0 and on_shift(c, t):
            for s in plan:
                o = s["order_id"]
                if (s["action"] == "pickup" and o not in held and o not in new
                        and orders[o]["ready_at"] - EARLY_DISPATCH <= t):
                    new.append(o)
                    if len(new) == room:
                        break
        for o in new:
            dispatches.append([cid, o])
        hold = held | set(new)
        route = [s for s in plan if s["order_id"] in hold]
        if new or route != list(c["route"]):
            routes[cid] = route
    return dispatches, routes


def decide(view, event, deadline=None):
    if "queues" in view:  # stage-1 boundary
        from . import v1
        return v1.decide(view, event, deadline)
    use_traffic(view.get("traffic"))
    orders = dict(view["orders"])
    plans = current_plans(view)
    accept = None
    if event["kind"] == "order":
        order = dict(event["order"])
        order.setdefault("picked_up", False)
        orders[order["order_id"]] = order
        view = dict(view, orders=orders)
        best = best_insertion(view, order, orders, plans)
        accept = best is not None and 4 * best[0] >= 3 * order["price"]
        if accept:
            _, cid, i, j = best
            p = list(plans.get(cid, []))
            p.insert(i, {"order_id": order["order_id"], "action": "pickup"})
            p.insert(j, {"order_id": order["order_id"], "action": "dropoff"})
            plans[cid] = p
    dispatches, routes = dispatch(view, plans, orders)
    decision = {"plans": {cid: p for cid, p in plans.items() if p}, "dispatches": dispatches,
                "routes": routes}
    if accept is not None:
        decision["accept"] = accept
    return decision
