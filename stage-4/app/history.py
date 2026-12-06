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


def order_as_of(order, t):
    """The public order dict as it stood at `t`; None if it was placed after `t`."""
    if order["placed_at"] > t:
        return None
    o = dict(order)
    o["dropoff"] = dict(order["dropoff"])
    o["eta"] = None  # no estimate in a read of the past (stage 3)
    for f in ("dispatched_at", "picked_up_at", "delivered_at"):
        if o[f] is not None and o[f] > t:
            o[f] = None
    if o["dispatched_at"] is None:
        o["courier_id"] = None
    if o["delivered_at"] is not None:
        o["status"] = "delivered"
    elif o["picked_up_at"] is not None:
        o["status"] = "picked_up"
    elif o["dispatched_at"] is not None:
        o["status"] = "dispatched"
    else:
        o["status"] = "placed"
    return o


def summary_as_of(state, t):
    accepted = delivered = value = rest = cour = plat = 0
    for o in state.orders.values():
        if o["placed_at"] > t:
            continue
        accepted += 1
        d = o["delivered_at"]
        if d is not None and d <= t:
            delivered += 1
            value += money.order_value(o["price"], d - o["promised_by"])
            e = state.led[state.ledger_idx[o["order_id"]]]
            rest += e["restaurant"]
            cour += e["courier"]
            plat += e["platform"]
        elif t > o["promised_by"] + LATE_PENALTY_AFTER:
            value += money.undelivered_value(o["price"])
    return {"at": t, "accepted": accepted, "delivered": delivered, "value": value,
            "restaurant_total": rest, "courier_total": cour, "platform_total": plat}
