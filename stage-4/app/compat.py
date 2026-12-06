"""Upgrades: a stage-1 export (dispatch-export-v1) becomes a stage-2 state document, and a stage-2 state
document becomes a stage-3 one (no shifts, no schedules, 20 seconds per block all day), and a stage-3
state document becomes a stage-4 one (nothing cancelled, no second restaurants, nobody offline)."""
from . import money

V1_STATE_KEYS = {"restaurants", "couriers", "customers", "ops_token", "orders", "ledger", "queues", "max_at",
                 "next_seq"}
V1_COURIER_KEYS = {"courier_id", "token", "status", "location", "order_id", "delivered_count", "dispatched_at"}


V2_STATE_KEYS = {"restaurants", "couriers", "customers", "ops_token", "orders", "ledger", "plans", "max_at",
                 "next_seq"}
V2_COURIER_KEYS = {"courier_id", "token", "capacity", "location", "order_ids", "route", "leave_at",
                   "delivered_count"}
DEFAULT_TRAFFIC = [{"from": 0, "seconds_per_block": 20}]


def convert_v2(s):
    """v2 state document -> v3 (adds traffic, courier shift/last_report_at, order scheduled_for).
    Raises ValueError for anything that is not a well-formed stage-2 state."""
    try:
        return _convert_v2(s)
    except ValueError:
        raise
    except Exception as e:
        raise ValueError("not a stage-2 state: %r" % (e,))


def _convert_v2(s):
    if not isinstance(s, dict) or set(s) != V2_STATE_KEYS:
        raise ValueError("stage-2 state keys")
    if not isinstance(s["couriers"], dict) or not isinstance(s["orders"], list):
        raise ValueError("stage-2 state shape")
    last = {}  # a courier's previous accepted report: its latest picked_up_at / delivered_at
    for o in s["orders"]:
        if isinstance(o, dict):
            for t in (o.get("picked_up_at"), o.get("delivered_at")):
                if type(t) is int and t > last.get(o.get("courier_id"), -1):
                    last[o.get("courier_id")] = t
    couriers = {}
    for cid, c in s["couriers"].items():
        if not isinstance(c, dict) or set(c) != V2_COURIER_KEYS:
            raise ValueError("courier")
        rec = dict(c)
        rec["shift"] = None
        rec["last_report_at"] = last.get(cid)
        couriers[cid] = rec
    orders = []
    for o in s["orders"]:
        if not isinstance(o, dict) or "scheduled_for" in o:
            raise ValueError("order")
        rec = dict(o)
        rec["scheduled_for"] = None
        orders.append(rec)
    out = dict(s)
    out["couriers"] = couriers
    out["orders"] = orders
    out["traffic"] = [dict(e) for e in DEFAULT_TRAFFIC]
    return out


def convert_state(s):
    """v1 `state` -> v2 state document (capacity 1, routes from the courier's task).
    Raises ValueError for anything that is not a well-formed stage-1 state."""
    try:
        return _convert(s)
    except ValueError:
        raise
    except Exception as e:  # KeyError, TypeError, AttributeError on a hostile document
        raise ValueError("not a stage-1 state: %r" % (e,))


def _convert(s):
    if not isinstance(s, dict) or set(s) != V1_STATE_KEYS:
        raise ValueError("stage-1 state keys")
    if not isinstance(s["orders"], list) or not isinstance(s["couriers"], dict) \
            or not isinstance(s["restaurants"], dict) or not isinstance(s["queues"], dict) \
            or not isinstance(s["ledger"], list):
        raise ValueError("stage-1 state shape")
    by_id = {}
    for o in s["orders"]:
        if not isinstance(o, dict) or o["order_id"] in by_id:
            raise ValueError("order")
        by_id[o["order_id"]] = o
    couriers = {}
    for cid, c in s["couriers"].items():
        if not isinstance(c, dict) or set(c) != V1_COURIER_KEYS or c["courier_id"] != cid:
            raise ValueError("courier")
        st = c["status"]
        if st == "idle":
            if c["order_id"] is not None:
                raise ValueError("idle courier holds an order")
            ids, route, leave = [], [], None
        elif st in ("to_pickup", "to_dropoff"):
            o = by_id.get(c["order_id"])
            if o is None or o["courier_id"] != cid:
                raise ValueError("courier task")
            ids = [o["order_id"]]
            if st == "to_pickup":
                route = [{"order_id": o["order_id"], "action": "pickup"},
                         {"order_id": o["order_id"], "action": "dropoff"}]
                leave = c["dispatched_at"]
            else:
                route = [{"order_id": o["order_id"], "action": "dropoff"}]
                leave = o["picked_up_at"]
            if type(leave) is not int:
                raise ValueError("leave_at")
        else:
            raise ValueError("courier status")
        couriers[cid] = {"courier_id": cid, "token": c["token"], "capacity": 1, "location": c["location"],
                         "order_ids": ids, "route": route, "leave_at": leave,
                         "delivered_count": c["delivered_count"]}
    orders = []
    for o in s["orders"]:
        rec = dict(o)
        if o["status"] == "delivered":
            r = s["restaurants"][o["restaurant_id"]]
            rec["pay"] = money.leg_share(money.blocks(r, o["dropoff"]), 1)
        else:
            rec["pay"] = 0  # the remaining legs pay 10*blocks through the stage-2 rule, as stage 1 did
        orders.append(rec)
    return {"restaurants": s["restaurants"], "couriers": couriers, "customers": s["customers"],
            "ops_token": s["ops_token"], "orders": orders, "ledger": s["ledger"], "plans": {},
            "max_at": s["max_at"], "next_seq": s["next_seq"]}


V3_STATE_KEYS = V2_STATE_KEYS | {"traffic"}
V3_COURIER_KEYS = V2_COURIER_KEYS | {"shift", "last_report_at"}
V4_ORDER_KEYS = ("cancelled_at", "second_restaurant_id", "second_ready_at", "second_picked_up_at", "dispatch_log")


def convert_v3(s):
    """v3 state document -> v4 (order cancelled_at/second_* null and dispatch_log, courier offline/undo,
    ledger second_restaurant_id/second_restaurant). Raises ValueError for anything that is not a
    well-formed stage-3 state."""
    try:
        return _convert_v3(s)
    except ValueError:
        raise
    except Exception as e:
        raise ValueError("not a stage-3 state: %r" % (e,))


def _convert_v3(s):
    if not isinstance(s, dict) or set(s) != V3_STATE_KEYS:
        raise ValueError("stage-3 state keys")
    if not isinstance(s["couriers"], dict) or not isinstance(s["orders"], list) or not isinstance(s["ledger"], list):
        raise ValueError("stage-3 state shape")
    couriers = {}
    for cid, c in s["couriers"].items():
        if not isinstance(c, dict) or set(c) != V3_COURIER_KEYS:
            raise ValueError("courier")
        rec = dict(c)
        rec["offline"] = False
        rec["undo"] = None
        couriers[cid] = rec
    orders = []
    for o in s["orders"]:
        if not isinstance(o, dict) or any(k in o for k in V4_ORDER_KEYS):
            raise ValueError("order")
        rec = dict(o)
        for k in V4_ORDER_KEYS[:4]:
            rec[k] = None
        rec["dispatch_log"] = [[o["courier_id"], o["dispatched_at"], None]] if o["courier_id"] is not None else []
        orders.append(rec)
    ledger = []
    for e in s["ledger"]:
        if not isinstance(e, dict) or "second_restaurant" in e or "second_restaurant_id" in e:
            raise ValueError("ledger entry")
        ledger.append(dict(e, second_restaurant_id=None, second_restaurant=0))
    out = dict(s)
    out["couriers"] = couriers
    out["orders"] = orders
    out["ledger"] = ledger
    return out


def upgrade(sdoc, fmt):
    """The state document of an export in format `fmt` ("v1", "v2", "v3" or "v4") as a v4 document."""
    if fmt == "v1":
        sdoc = convert_state(sdoc)
        fmt = "v2"
    if fmt == "v2":
        sdoc = convert_v2(sdoc)
        fmt = "v3"
    if fmt == "v3":
        sdoc = convert_v3(sdoc)
    return sdoc
