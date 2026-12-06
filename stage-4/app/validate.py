"""Input validation (Builder B). Every check raises ApiError(422, "validation_failed")."""
from .domain import ApiError

STATUSES = ("placed", "dispatched", "picked_up", "delivered", "cancelled")
EVENTS = ("picked_up", "second_picked_up", "delivered", "offline", "undo")
MAX_COORD = 399
PRICE_MIN, PRICE_MAX = 1000, 100000
MAX_CAPACITY = 4
RATE_MIN, RATE_MAX = 5, 120


def fail(message):
    raise ApiError(422, "validation_failed", message)


def is_int(v):
    return type(v) is int


def obj(v, what, keys, optional=()):
    """A dict with exactly `keys` (plus any of `optional`)."""
    if not isinstance(v, dict):
        fail(what + " must be an object")
    for k in v:
        if k not in keys and k not in optional:
            fail("%s has unknown field %r" % (what, k))
    for k in keys:
        if k not in v:
            fail("%s is missing %s" % (what, k))
    return v


def ident(v, what):
    if not isinstance(v, str) or not v:
        fail(what + " must be a non-empty string")
    return v


def location(v, what):
    obj(v, what, ("x", "y"))
    for k in ("x", "y"):
        if not is_int(v[k]) or not 0 <= v[k] <= MAX_COORD:
            fail("%s.%s must be an integer in 0..%d" % (what, k, MAX_COORD))
    return {"x": v["x"], "y": v["y"]}


def at(v, what="at"):
    if not is_int(v) or v < 0:
        fail(what + " must be an integer of 0 or more")
    return v


def items(body, key, fields, optional=()):
    lst = body[key]
    if not isinstance(lst, list):
        fail(key + " must be a list")
    for it in lst:
        obj(it, key + " item", fields, optional)
    return lst


def traffic_table(v):
    if not isinstance(v, list) or not v:
        fail("traffic must be a non-empty list")
    out, prev = [], None
    for e in v:
        obj(e, "traffic item", ("from", "seconds_per_block"))
        f, s = e["from"], e["seconds_per_block"]
        if not is_int(f) or f < 0:
            fail("traffic from must be an integer of 0 or more")
        if prev is None and f != 0:
            fail("the first traffic entry must start at 0")
        if prev is not None and f <= prev:
            fail("traffic from must be strictly rising")
        if not is_int(s) or not RATE_MIN <= s <= RATE_MAX:
            fail("seconds_per_block must be an integer in %d..%d" % (RATE_MIN, RATE_MAX))
        prev = f
        out.append({"from": f, "seconds_per_block": s})
    return out


def shift(v):
    obj(v, "shift", ("start", "end"))
    s, e = v["start"], v["end"]
    if not is_int(s) or not is_int(e) or s < 0 or s >= e:
        fail("shift needs integers 0 <= start < end")
    return {"start": s, "end": e}


def reset(body):
    obj(body, "body", ("restaurants", "couriers", "customers", "ops_token"), ("traffic",))
    out = {"restaurants": [], "couriers": [], "customers": [],
           "traffic": traffic_table(body["traffic"]) if "traffic" in body else [{"from": 0, "seconds_per_block": 20}]}
    tokens = set()

    def token(v, what):
        ident(v, what)
        if v in tokens:
            fail("duplicate token")
        tokens.add(v)
        return v

    seen = set()
    for r in items(body, "restaurants", ("restaurant_id", "location", "prep_seconds")):
        rid = ident(r["restaurant_id"], "restaurant_id")
        if rid in seen:
            fail("duplicate restaurant_id")
        seen.add(rid)
        if not is_int(r["prep_seconds"]) or r["prep_seconds"] < 0:
            fail("prep_seconds must be an integer of 0 or more")
        out["restaurants"].append({"restaurant_id": rid, "location": location(r["location"], "location"),
                                   "prep_seconds": r["prep_seconds"]})
    seen = set()
    for c in items(body, "couriers", ("courier_id", "location", "token"), ("capacity", "shift")):
        cid = ident(c["courier_id"], "courier_id")
        if cid in seen:
            fail("duplicate courier_id")
        seen.add(cid)
        cap = c.get("capacity", 1)
        if not is_int(cap) or not 1 <= cap <= MAX_CAPACITY:
            fail("capacity must be an integer from 1 to %d" % MAX_CAPACITY)
        out["couriers"].append({"courier_id": cid, "location": location(c["location"], "location"),
                                "token": token(c["token"], "token"), "capacity": cap,
                                "shift": shift(c["shift"]) if "shift" in c else None})
    seen = set()
    for c in items(body, "customers", ("customer_id", "token")):
        uid = ident(c["customer_id"], "customer_id")
        if uid in seen:
            fail("duplicate customer_id")
        seen.add(uid)
        out["customers"].append({"customer_id": uid, "token": token(c["token"], "token")})
    out["ops_token"] = token(body["ops_token"], "ops_token")
    return out


def order(body, restaurants):
    obj(body, "body", ("restaurant_id", "dropoff", "price", "at"), ("scheduled_for", "second_restaurant_id"))
    rid = ident(body["restaurant_id"], "restaurant_id")
    if rid not in restaurants:
        fail("unknown restaurant_id")
    price = body["price"]
    if not is_int(price) or not PRICE_MIN <= price <= PRICE_MAX:
        fail("price must be an integer in %d..%d" % (PRICE_MIN, PRICE_MAX))
    out = {"restaurant_id": rid, "dropoff": location(body["dropoff"], "dropoff"), "price": price,
           "at": at(body["at"]), "scheduled_for": None, "second_restaurant_id": None}
    if "second_restaurant_id" in body:
        sid = body["second_restaurant_id"]
        if not isinstance(sid, str) or sid not in restaurants or sid == rid:
            fail("second_restaurant_id must name a known restaurant other than restaurant_id")
        out["second_restaurant_id"] = sid
    if "scheduled_for" in body:
        sf = body["scheduled_for"]
        if not is_int(sf) or sf < out["at"] + restaurants[rid]["prep_seconds"]:
            fail("scheduled_for must be an integer of at least at + prep_seconds")
        out["scheduled_for"] = sf
    return out


def report(body):
    """{"event", "order_id" (None for offline), "at"}."""
    if not isinstance(body, dict):
        fail("body must be an object")
    ev = body.get("event")
    if not isinstance(ev, str) or ev not in EVENTS:
        fail("event must be one of " + ", ".join(EVENTS))
    if ev == "offline":
        obj(body, "body", ("event", "at"))  # an order_id is an unknown field here
        return {"event": ev, "order_id": None, "at": at(body["at"])}
    obj(body, "body", ("event", "order_id", "at"))
    if not isinstance(body["order_id"], str):
        fail("order_id must be a string")
    return {"event": ev, "order_id": body["order_id"], "at": at(body["at"])}


def cancel(body):
    obj(body, "body", ("at",))
    return {"at": at(body["at"])}


def tick(body):
    obj(body, "body", ("at",))
    return {"at": at(body["at"])}


def idempotency_key(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 200:
        fail("Idempotency-Key must be 1 to 200 characters")
    return value


def _single(q, name):
    v = q.get(name)
    if isinstance(v, (list, tuple)):
        if len(v) != 1:
            fail("%s given more than once" % name)
        v = v[0]
    return v


def _limit(q):
    v = _single(q, "limit")
    if v is None:
        return 50
    if not isinstance(v, str) or not (v.isascii() and v.isdigit()):
        fail("limit must be an integer from 1 to 200")
    n = int(v)
    if not 1 <= n <= 200:
        fail("limit must be an integer from 1 to 200")
    return n


def _known(known, oid):
    return known(oid) if callable(known) else oid in known


def _after(q, known):
    v = _single(q, "after")
    if v is None:
        return None
    if not isinstance(v, str) or not _known(known, v):
        fail("after must name a known order")
    return v


def orders_query(q, known):
    status = _single(q, "status")
    if status is not None and (not isinstance(status, str) or status not in STATUSES):
        fail("unknown status")
    return {"status": status, "limit": _limit(q), "after": _after(q, known)}


def ledger_query(q, known):
    return {"limit": _limit(q), "after": _after(q, known)}
