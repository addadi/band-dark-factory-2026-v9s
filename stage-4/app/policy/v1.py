"""Stage-1 §12 policy, kept only so a stage-1-shaped view (with "queues") still decides until boundary v2 lands."""

LATE_LIMIT = 1800


def travel(a, b):
    return 20 * (abs(a["x"] - b["x"]) + abs(a["y"] - b["y"]))


def order_value(price, late):
    """§9 value of a delivery `late` seconds after promised_by."""
    if late <= 0:
        return price
    if late <= LATE_LIMIT:
        return price * (LATE_LIMIT - late) // LATE_LIMIT
    return -(price // 2)


def queue_value(start, loc, oids, orders, restaurants):
    """Value of carrying `oids` in turn from (start, loc); None if impossible."""
    t, total = start, 0
    for oid in oids:
        o = orders[oid]
        if t > o["promised_by"]:
            return None
        r = restaurants[o["restaurant_id"]]
        pick = max(t + travel(loc, r), o["ready_at"])
        t = pick + travel(r, o["dropoff"])
        late = t - o["promised_by"]
        if late > LATE_LIMIT:
            return None
        total += order_value(o["price"], late)
        loc = o["dropoff"]
    return total


def best_insertion(view, order, orders, queues):
    """(gain, cid, pos) of the best place for `order`; None when no queue stays possible."""
    restaurants = view["restaurants"]
    best = None
    for cid in sorted(view["couriers"]):
        c = view["couriers"][cid]
        q = queues.get(cid, [])
        old = queue_value(c["free_at"], c["free_location"], q, orders, restaurants)
        if old is None:
            old = 0  # an already-impossible queue cannot get worse by comparison
        for pos in range(len(q) + 1):
            v = queue_value(c["free_at"], c["free_location"], q[:pos] + [order["order_id"]] + q[pos:],
                            orders, restaurants)
            if v is None:
                continue
            gain = v - old
            if best is None or gain > best[0]:
                best = (gain, cid, pos)
    return best


def dispatch_idle(view, queues):
    dispatches = []
    for cid in sorted(view["couriers"]):
        c = view["couriers"][cid]
        q = queues.get(cid)
        if c["status"] == "idle" and q:
            dispatches.append([cid, q[0]])
            queues[cid] = q[1:]
    return dispatches


def decide(view, event, deadline=None):
    queues = {cid: [o for o in q if o in view["pending"]] for cid, q in view["queues"].items()}
    accept = None
    if event["kind"] == "order":
        order = event["order"]
        orders = dict(view["pending"])
        orders[order["order_id"]] = order
        best = best_insertion(view, order, orders, queues)
        accept = best is not None and 4 * best[0] >= 3 * order["price"]
        if accept:
            _, cid, pos = best
            q = queues.get(cid, [])
            queues[cid] = q[:pos] + [order["order_id"]] + q[pos:]
    dispatches = dispatch_idle(view, queues)
    decision = {"queues": {cid: q for cid, q in queues.items() if q}, "dispatches": dispatches}
    if accept is not None:
        decision["accept"] = accept
    return decision
