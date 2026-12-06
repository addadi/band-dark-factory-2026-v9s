"""Reading the past (as_of): the day as it stood at a time, derived from the final records."""
from . import money
from .domain import ApiError

LATE_PENALTY_AFTER = 1800


def parse_as_of(query, max_at):
    """-> int, or None when `as_of` is absent. 422 for anything but an integer 0..max_at."""
    vals = query.get("as_of")
    if vals is None:
        return None
    if isinstance(vals, (list, tuple)):
        if len(vals) != 1:
            raise ApiError(422, "validation_failed", "as_of given more than once")
        v = vals[0]
    else:
        v = vals
    if not isinstance(v, str) or not (v.isascii() and v.isdigit()) or len(v) > 12:
        raise ApiError(422, "validation_failed", "as_of must be an integer time of the day")
    t = int(v)
    if t > max_at:
        raise ApiError(422, "validation_failed", "as_of is after the highest accepted at")
    return t


def _dispatch_at(order, t, log):
    """(courier_id, dispatched_at) of the dispatch in force at `t`, or (None, None).
    `log` = the order's [[courier_id, from_at, to_at|None], ...]: a dispatch is in force iff
    from_at <= t and (to_at is None or t < to_at) (an undo / offline changes things at its own `at`)."""
    if log is None:
        log = [[order["courier_id"], order["dispatched_at"], None]] if order.get("dispatched_at") is not None else []
    for cid, frm, to in log:
        if frm <= t and (to is None or t < to):
            return cid, frm
    return None, None


def order_as_of(order, t, log=None):
    """The public order dict as it stood at `t`; None if it was placed after `t`.
    `log` is the internal dispatch_log of the order (default: derived from its own dispatch fields)."""
    if order["placed_at"] > t:
        return None
    o = dict(order)
    o["dropoff"] = dict(order["dropoff"])
    o["eta"] = None  # no estimate in a read of the past (stage 3)
    for f in ("picked_up_at", "second_picked_up_at", "delivered_at", "cancelled_at"):
        if o.get(f) is not None and o[f] > t:
            o[f] = None
    o["courier_id"], o["dispatched_at"] = _dispatch_at(order, t, log)
    two = o.get("second_restaurant_id") is not None
    if o.get("cancelled_at") is not None:
        o["status"] = "cancelled"
    elif o["delivered_at"] is not None:
        o["status"] = "delivered"
    elif o["picked_up_at"] is not None and (not two or o["second_picked_up_at"] is not None):
        o["status"] = "picked_up"
    elif o["courier_id"] is not None:
        o["status"] = "dispatched"
    else:
        o["status"] = "placed"
    return o


def summary_as_of(state, t):
    accepted = delivered = cancelled = value = rest = cour = plat = 0
    for o in state.orders.values():
        if o["placed_at"] > t:
            continue
        accepted += 1
        c = o.get("cancelled_at")
        if c is not None and c <= t:
            cancelled += 1  # value 0, even if it had been counted as lost before
            continue
        d = o["delivered_at"]
        if d is not None and d <= t:
            delivered += 1
            value += money.order_value(o["price"], d - o["promised_by"])
            e = state.led[state.ledger_idx[o["order_id"]]]
            rest += e["restaurant"] + e.get("second_restaurant", 0)
            cour += e["courier"]
            plat += e["platform"]
        elif t > o["promised_by"] + LATE_PENALTY_AFTER:
            value += money.undelivered_value(o["price"])
    return {"at": t, "accepted": accepted, "cancelled": cancelled, "delivered": delivered, "value": value,
            "restaurant_total": rest, "courier_total": cour, "platform_total": plat}
