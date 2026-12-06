"""Delivery estimates (stage 3): when each held order will be delivered if every courier makes the
stops of its route in turn. Pure: reads the state, writes nothing."""
from . import traffic


def courier_etas(state, c, table, floor):
    t = c["leave_at"] if c["leave_at"] is not None else floor
    loc = c["location"]
    out = {}
    for stop in c["route"]:
        o = state.orders[stop["order_id"]]
        if stop["action"] == "pickup":
            dest = state.restaurants[o["restaurant_id"]]
        else:
            dest = o["dropoff"]
        t += traffic.travel(loc, dest, t, table)
        if stop["action"] == "pickup" and t < o["ready_at"]:
            t = o["ready_at"]
        if t < floor:
            t = floor  # not reported yet: made no earlier than the highest accepted `at`
        loc = dest
        if stop["action"] == "dropoff":
            out[o["order_id"]] = t
    return out


def etas(state, courier_ids=None, table=None):
    """{order_id: eta} for the orders held by `courier_ids` (default: every courier)."""
    if table is None:
        table = state.traffic
    ids = state.couriers.keys() if courier_ids is None else courier_ids
    out = {}
    for cid in ids:
        out.update(courier_etas(state, state.couriers[cid], table, state.max_at))
    return out
