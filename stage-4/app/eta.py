"""Delivery estimates (stage 3, two pickups in stage 4): when each held order will be delivered if every courier makes the
stops of its route in turn. Pure: reads the state, writes nothing."""
from . import traffic


def courier_etas(state, c, table, floor):
    t = c["leave_at"] if c["leave_at"] is not None else floor
    loc = c["location"]
    out = {}
    for stop in c["route"]:
        o = state.orders[stop["order_id"]]
        action = stop["action"]
        if action == "pickup":
            dest, ready = state.restaurants[o["restaurant_id"]], o["ready_at"]
        elif action == "second_pickup":
            dest, ready = state.restaurants[o["second_restaurant_id"]], o["second_ready_at"]
        else:
            dest, ready = o["dropoff"], None
        t += traffic.travel(loc, dest, t, table)
        if ready is not None and t < ready:
            t = ready  # waits at either pickup for that restaurant's ready time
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
