"""Stage-4 starting policy: the stage-3 plan policy with cancellations, couriers going offline,
undone reports and two-restaurant orders.

A plan = the courier's route followed by the stops of orders planned for it and not yet
dispatched. Value = what its orders are worth (§9) when the stops are made in turn.
Impossible if more orders on board than capacity, leaving for a pickup (either kind) after
promised_by or at/after the end of the courier's shift, or an order arriving > 1800 s late.
Stage 3: a trip takes the rate in force when the courier leaves; decisions are made at the
highest accepted `at`; a plan starts no earlier than the courier's shift; an order is
dispatched no earlier than 1800 s before its ready_at, and only to a courier on shift.
Stage 4: two-restaurant orders are tried with their two pickups next to each other, in either
order; a cancelled order leaves its plan; an offline courier keeps only the orders it holds and
takes no new order, the orders that left its plan are re-tried elsewhere, earliest promised_by
first; after an undo the courier's plan starts with the stop taken back and the orders that
went back to `placed` are re-tried in every plan; an order undispatched past its promised_by
goes to the lowest idle courier on shift and not offline.

On board: an order counts 1 from its first pickup until its dropoff (a two-restaurant order
counts 1/2 per pickup made).
"""
import time
from bisect import bisect_right

LATE_LIMIT = 1800
EARLY_DISPATCH = 1800
DEFAULT_TABLE = [{"from": 0, "seconds_per_block": 20}]
PICKUPS = ("pickup", "second_pickup")

# Traffic table of the request being decided (set by use_traffic; one policy call at a time,
# under the service's state lock).
_FROM = [0]
_RATE = [20]


class Late(TimeoutError):
    """Raised when a deadline passes (callers map it to the service's Overrun)."""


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


def two(o):
    return bool(o.get("second_restaurant_id"))


def stops_for(o):
    oid = o["order_id"]
    s = [{"order_id": oid, "action": "pickup"}]
    if two(o):
        s.append({"order_id": oid, "action": "second_pickup"})
    s.append({"order_id": oid, "action": "dropoff"})
    return s


def lim(c):
    """(capacity, shift end or None): the per-courier limits step() checks."""
    sh = c.get("shift")
    return (c["capacity"], sh["end"] if sh else None)


def on_shift(c, t):
    sh = c.get("shift")
    return sh is None or sh["start"] <= t < sh["end"]


def can_work(c, t):
    return on_shift(c, t) and not c.get("offline")


def _second_done(o):
    return bool(o.get("second_picked_up") or o.get("second_picked_up_at") is not None)


def on_board_of(o):
    if two(o):
        return 0.5 * bool(o.get("picked_up")) + 0.5 * _second_done(o)
    return 1.0 if o.get("picked_up") else 0.0


def start_state(c, at, orders):
    """(t, loc, on_board, fixed) where the plan's simulation starts; fixed = keep stop 0
    (a courier on its way, or one that must start with a stop taken back by an undo).
    `at` is now(view)."""
    on_board = sum(on_board_of(orders[oid]) for oid in c["order_ids"])
    if c["route"] and (c.get("on_its_way") or c.get("must_start")):
        t = c["leave_at"] if c.get("leave_at") is not None else at
        return t, c["location"], on_board, True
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
    a = stop["action"]
    if a != "dropoff":
        if t > o["promised_by"]:
            return None
        if lm[1] is not None and t >= lm[1]:
            return None
        if a == "pickup":
            r, ready = restaurants[o["restaurant_id"]], o["ready_at"]
        else:
            r, ready = restaurants[o["second_restaurant_id"]], o["second_ready_at"]
        t = max(t + rate(t) * (abs(loc["x"] - r["x"]) + abs(loc["y"] - r["y"])), ready)
        n += 0.5 if two(o) else 1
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


def wstep(state, stop, orders, R, lm):
    """step() on (t, loc, n, v, wait): wait = seconds spent waiting for a ready time."""
    t, loc, n, v, w = state
    ns = step((t, loc, n, v), stop, orders, R, lm)
    if ns is None:
        return None
    if stop["action"] != "dropoff":
        w += ns[0] - (t + travel(loc, ns[1], t))
    return ns + (w,)


def wsim(state, stops, orders, R, lm):
    for s in stops:
        state = wstep(state, s, orders, R, lm)
        if state is None:
            return None
    return state


def plan_value(c, plan, at, orders, restaurants):
    t, loc, n, _ = start_state(c, at, orders)
    st = simulate((t, loc, n, 0), plan, orders, restaurants, lim(c))
    return None if st is None else st[3]


def prefixes(view, plans, orders):
    """Per courier: (prefix states over its plan, fixed); and the mean busy backlog in seconds
    (plan end time minus waiting, minus the start), the congestion measure of optd."""
    R = view["restaurants"]
    at = now(view)
    pres, backlog = {}, 0
    for cid, c in view["couriers"].items():
        plan = plans.get(cid, [])
        lm = lim(c)
        t, loc, n, fixed = start_state(c, at, orders)
        pre = [(t, loc, n, 0, 0)]
        for s in plan:
            pre.append(wstep(pre[-1], s, orders, R, lm) if pre[-1] is not None else None)
        pres[cid] = (pre, fixed)
        if pre[-1] is not None:
            backlog += max(0, pre[-1][0] - pre[-1][4] - max(at, t))
    return pres, backlog / max(1, len(pres))


def best_insertion(view, order, orders, plans, deadline=None, mu=0.0, pres=None, exclude=()):
    """Best place for `order`: (net, cid, new plan) or None. net = value gain − mu × added busy
    seconds. Pickups next to each other (both orders for two restaurants), dropoff after them.
    Ties: lowest courier_id, earliest pickup position, earliest dropoff position."""
    R = view["restaurants"]
    t_now = now(view)
    if pres is None:
        pres = prefixes(view, plans, orders)[0]
    st = stops_for(order)
    blocks = [st[:-1]] + ([[st[1], st[0]]] if len(st) == 3 else [])
    dp = st[-1]
    best = None
    for cid in sorted(view["couriers"]):
        if deadline is not None and time.monotonic() > deadline:
            raise Late("best_insertion")
        c = view["couriers"][cid]
        if c.get("offline") or cid in exclude:
            continue
        sh = c.get("shift")
        if sh and t_now >= sh["end"]:
            continue  # leaving for a pickup at or after the shift's end is impossible
        lm = lim(c)
        plan = plans.get(cid, [])
        pre, fixed = pres[cid]
        if pre[-1] is None:
            continue  # an impossible plan cannot take a new order
        old_v, old_b = pre[-1][3], pre[-1][0] - pre[-1][4]
        L = len(plan)
        for i in range(1 if fixed else 0, L + 1):
            si = pre[i]
            if si is None:
                break
            for blk in blocks:
                sp = wsim(si, blk, orders, R, lm)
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
                    net = end[3] - old_v
                    if mu:
                        net -= mu * max(0, (end[0] - end[4]) - old_b)
                    if best is None or net > best[0]:
                        best = (net, cid, plan[:i] + blk + plan[i:j] + [dp] + plan[j:])
    return best


def accepts(best, order):
    return best is not None and 4 * best[0] >= 3 * order["price"]


def current_plans(view):
    """Previous plans reconciled with the routes and pending orders now in the view.
    A cancelled order is not pending, so it leaves its plan; an offline courier keeps only the
    orders it holds."""
    pending = set(view["pending"])
    orders = view["orders"]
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
            elif o in pending and o not in used and not c.get("offline"):
                keep.append(s)
        planned = []
        for s in keep:
            if s["order_id"] not in held and s["order_id"] not in planned:
                planned.append(s["order_id"])
        used.update(planned)
        if [s for s in keep if s["order_id"] in held] != list(route):
            keep = list(route)
            for o in planned:
                keep += stops_for(orders[o])
        plans[cid] = keep
    return plans


def planned_ids(plans):
    return {s["order_id"] for p in plans.values() for s in p}


def reinsert(view, plans, orders, oids, deadline=None, mu_fn=None):
    """Try each order (earliest promised_by first) as a newly placed order is; an order a newly
    placed order would be refused for stays unplanned."""
    for oid in sorted(oids, key=lambda o: (orders[o]["promised_by"], o)):
        mu = mu_fn(plans) if mu_fn else 0.0
        best = best_insertion(view, orders[oid], orders, plans, deadline, mu=mu)
        if accepts(best, orders[oid]):
            plans[best[1]] = best[2]


def courier_event(event):
    """('offline'|'undo'|other, courier_id) for a courier report event (view v4 or v3 shape)."""
    kind = event.get("kind")
    ev = event.get("event")
    if kind in ("offline", "undo"):
        return kind, event.get("courier_id")
    if kind == "report" and ev in ("offline", "undo"):
        return ev, event.get("courier_id")
    return None, event.get("courier_id")


def left_orders(view, event, plans):
    """Orders to re-try after an offline or undo report of courier cid, and that courier."""
    what, cid = courier_event(event)
    if what is None or cid not in view["couriers"]:
        return what, cid, []
    pending = set(view["pending"])
    returned = [o for o in (event.get("returned") or event.get("order_ids") or []) if o in pending]
    held = set(view["couriers"][cid]["order_ids"])
    prev = [s["order_id"] for s in view.get("plans", {}).get(cid, [])]
    if what == "offline":
        out = [o for o in dict.fromkeys(prev + returned) if o not in held and o in pending]
        plans[cid] = list(view["couriers"][cid]["route"])
    else:
        out = [o for o in dict.fromkeys(returned) if o in pending]
        if not returned:  # view without the list: the orders of its old plan it no longer holds
            was_route = set()
            out = [o for o in dict.fromkeys(prev) if o not in held and o in pending and o not in was_route]
        plans[cid] = [s for s in plans.get(cid, []) if s["order_id"] not in out]
    for k in plans:
        if k != cid:
            plans[k] = [s for s in plans[k] if s["order_id"] not in out]
    return what, cid, out


def dispatch(view, plans, orders=None):
    """Each courier on shift, not offline, with room is dispatched, in plan order, its planned
    orders whose ready_at is at most 1800 s away (passing over the others); route = plan
    restricted to the orders it then holds. Then an order undispatched past its promised_by goes
    to the lowest idle courier on shift and not offline."""
    orders = view["orders"] if orders is None else orders
    t = now(view)
    pending = set(view["pending"])
    dispatches, routes = [], {}
    new_by = {}
    for cid in sorted(view["couriers"]):
        c = view["couriers"][cid]
        plan = plans.get(cid, [])
        held = set(c["order_ids"])
        room = c["capacity"] - len(held)
        new = []
        if room > 0 and can_work(c, t):
            for s in plan:
                o = s["order_id"]
                if (s["action"] in PICKUPS and o not in held and o not in new
                        and orders[o]["ready_at"] - EARLY_DISPATCH <= t):
                    new.append(o)
                    if len(new) == room:
                        break
        new_by[cid] = new
    done = {o for v in new_by.values() for o in v}
    # overdue: lowest idle courier on shift and not offline
    idle = [cid for cid in sorted(view["couriers"])
            if not view["couriers"][cid]["order_ids"] and not new_by[cid]
            and can_work(view["couriers"][cid], t)]
    for oid in sorted((o for o in pending if o not in done and orders[o]["promised_by"] <= t),
                      key=lambda o: (orders[o]["promised_by"], o)):
        if not idle:
            break
        cid = idle.pop(0)
        for k in plans:
            plans[k] = [s for s in plans[k] if s["order_id"] != oid]
        plans[cid] = stops_for(orders[oid]) + plans.get(cid, [])
        new_by[cid] = [oid]
    for cid in sorted(view["couriers"]):
        c = view["couriers"][cid]
        new = new_by[cid]
        for o in new:
            dispatches.append([cid, o])
        hold = set(c["order_ids"]) | set(new)
        route = [s for s in plans.get(cid, []) if s["order_id"] in hold]
        if new or route != list(c["route"]):
            routes[cid] = route
    return dispatches, routes


def finish(view, plans, orders, accept=None):
    dispatches, routes = dispatch(view, plans, orders)
    decision = {"plans": {cid: p for cid, p in plans.items() if p}, "dispatches": dispatches,
                "routes": routes}
    if accept is not None:
        decision["accept"] = accept
    return decision


def new_order(view, event):
    order = dict(event["order"])
    order.setdefault("picked_up", False)
    orders = dict(view["orders"])
    orders[order["order_id"]] = order
    return order, orders, dict(view, orders=orders)


def decide(view, event, deadline=None):
    if "queues" in view:  # stage-1 boundary
        from . import v1
        return v1.decide(view, event, deadline)
    use_traffic(view.get("traffic"))
    orders = dict(view["orders"])
    plans = current_plans(view)
    accept = None
    if event["kind"] == "order":
        order, orders, view = new_order(view, event)
        best = best_insertion(view, order, orders, plans)
        accept = accepts(best, order)
        if accept:
            plans[best[1]] = best[2]
    else:
        what, cid, out = left_orders(view, event, plans)
        if out:
            reinsert(view, plans, orders, out)
    return finish(view, plans, orders, accept)
