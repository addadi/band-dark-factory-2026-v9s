"""Stage-2 starting policy: §12 with a courier's queue replaced by a plan of stops.

A plan = the courier's route followed by pickup/dropoff stops of orders planned for it and
not yet dispatched. Value = what its orders are worth (§9) when the stops are made in turn.
Impossible if more orders on board than capacity, leaving for a pickup after promised_by,
or an order arriving > 1800 s late.
"""

LATE_LIMIT = 1800


def travel(a, b):
    return 20 * (abs(a["x"] - b["x"]) + abs(a["y"] - b["y"]))


def order_value(price, late):
    if late <= 0:
        return price
    if late <= LATE_LIMIT:
        return price * (LATE_LIMIT - late) // LATE_LIMIT
    return -(price // 2)


def stop_loc(stop, orders, restaurants):
    o = orders[stop["order_id"]]
    if stop["action"] == "pickup":
        return restaurants[o["restaurant_id"]]
    return o["dropoff"]


def start_state(c, at, orders):
    """(t, loc, on_board, fixed) where the plan's simulation starts; fixed = keep stop 0."""
    on_board = sum(1 for oid in c["order_ids"] if orders[oid].get("picked_up"))
    if c.get("on_its_way") and c["route"]:
        return c["leave_at"], c["location"], on_board, True
    return at, c["location"], on_board, False


def step(state, stop, orders, restaurants, cap):
    """Advance (t, loc, on_board, value) over one stop; None if impossible."""
    t, loc, n, v = state
    o = orders[stop["order_id"]]
    if stop["action"] == "pickup":
        if t > o["promised_by"]:
            return None
        r = restaurants[o["restaurant_id"]]
        t = max(t + travel(loc, r), o["ready_at"])
        n += 1
        if n > cap:
            return None
        return (t, r, n, v)
    d = o["dropoff"]
    t = t + travel(loc, d)
    late = t - o["promised_by"]
    if late > LATE_LIMIT:
        return None
    return (t, d, n - 1, v + order_value(o["price"], late))


def simulate(state, stops, orders, restaurants, cap):
    for s in stops:
        state = step(state, s, orders, restaurants, cap)
        if state is None:
            return None
    return state


def plan_value(c, plan, at, orders, restaurants):
    t, loc, n, _ = start_state(c, at, orders)
    st = simulate((t, loc, n, 0), plan, orders, restaurants, c["capacity"])
    return None if st is None else st[3]


def best_insertion(view, order, orders, plans):
    """(gain, cid, i, j): pickup at index i, dropoff at index j of the new plan."""
    R = view["restaurants"]
    at = view["at"]
    oid = order["order_id"]
    pk = {"order_id": oid, "action": "pickup"}
    dp = {"order_id": oid, "action": "dropoff"}
    best = None
    for cid in sorted(view["couriers"]):
        c = view["couriers"][cid]
        cap = c["capacity"]
        plan = plans.get(cid, [])
        t, loc, n, fixed = start_state(c, at, orders)
        # prefix states: pre[k] = state after the first k stops
        pre = [(t, loc, n, 0)]
        for s in plan:
            nxt = step(pre[-1], s, orders, R, cap) if pre[-1] is not None else None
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
            sp = step(si, pk, orders, R, cap)
            if sp is None:
                continue
            for j in range(i, L + 1):
                # stops plan[i:j] between pickup and dropoff, then the dropoff, then plan[j:]
                mid = simulate(sp, plan[i:j], orders, R, cap)
                if mid is None:
                    break
                sd = step(mid, dp, orders, R, cap)
                if sd is None:
                    continue
                end = simulate(sd, plan[j:], orders, R, cap)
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


def dispatch(view, plans):
    """Each courier with room gets its planned orders whose pickups come first; route = plan
    restricted to the orders it then holds."""
    dispatches, routes = [], {}
    for cid in sorted(view["couriers"]):
        c = view["couriers"][cid]
        plan = plans.get(cid, [])
        held = set(c["order_ids"])
        room = c["capacity"] - len(held)
        new = []
        if room > 0:
            for s in plan:
                if s["action"] == "pickup" and s["order_id"] not in held and s["order_id"] not in new:
                    new.append(s["order_id"])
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
    if "queues" in view:  # stage-1 boundary (until boundary v2 is wired)
        from . import v1
        return v1.decide(view, event, deadline)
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
    dispatches, routes = dispatch(view, plans)
    decision = {"plans": {cid: p for cid, p in plans.items() if p}, "dispatches": dispatches,
                "routes": routes}
    if accept is not None:
        decision["accept"] = accept
    return decision
