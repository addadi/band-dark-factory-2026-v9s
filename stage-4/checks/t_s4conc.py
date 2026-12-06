"""Stage 4 under concurrency: cancels racing each other, with reports and with placing orders (up to 40 requests in flight)."""
import threading, time
from lib import *
from t_s4 import rst, cancel, offline, undo, rep, summ

@check("S4conc.cancel-race", "Cancellations (§10 + 409 too_late): the same order cancelled at once with different keys: exactly one 200, the others 409 too_late, changing nothing; with the SAME key: every response is the first one")
def _():
    rst(ncouriers=1, locs=[(300, 300)])
    r = place(100, rid="r1", drop=(14, 12), extra={"scheduled_for": 30000}); need(r[0] == 201 and r[1]["order"]["status"] == "placed", "order stays placed: %s" % (r[1],))
    oid = r[1]["order"]["order_id"]
    loose().__enter__()
    res = []; lock = threading.Lock()
    def w(k):
        x = cancel(oid, 200, headers={"Idempotency-Key": "race-%d" % k})
        with lock: res.append(x)
    ts = [threading.Thread(target=w, args=(k,)) for k in range(30)]
    [t.start() for t in ts]; [t.join() for t in ts]
    ok = [x for x in res if x[0] == 200]; late = [x for x in res if x[0] == 409]
    need(len(ok) == 1 and len(late) == 29, "30 cancels with 30 keys: 200 x%d, 409 x%d, others %s" % (len(ok), len(late), sorted({x[0] for x in res})))
    need(all(x[1]["error"]["code"] == "too_late" for x in late), "409s are too_late")
    need(get_order(oid)[1]["cancelled_at"] == 200 and summ()[1]["cancelled"] == 1, "one cancellation recorded: %s" % (summ()[1],))
    rst(ncouriers=1, locs=[(300, 300)])
    r = place(100, rid="r1", drop=(14, 12), extra={"scheduled_for": 30000}); oid = r[1]["order"]["order_id"]
    res.clear()
    def w2(k):
        x = cancel(oid, 200, headers={"Idempotency-Key": "same-key"})
        with lock: res.append(x)
    ts = [threading.Thread(target=w2, args=(k,)) for k in range(30)]
    [t.start() for t in ts]; [t.join() for t in ts]
    need(all(x[0] == 200 and x[1] == res[0][1] for x in res), "30 cancels with one key: every response is the first one: %s" % sorted({x[0] for x in res}))

@check("S4conc.mixed-40-in-flight", "§1 + stage 4: orders (some from two restaurants), cancels of placed orders, ticks and reports at once: a cancelled order never has a courier or a dispatch, no order is held twice, capacity respected, summary cancelled and listing agree, every response < 1 s")
def _():
    b = reset_body(ncouriers=0)
    for i in range(1, 13):
        b["couriers"].append({"courier_id": "c%d" % i, "location": {"x": 10 + i, "y": 12}, "token": ctok(i), "capacity": 1 + i % 3})
    need(call("POST", "/_test/reset", b)[0] == 204, "reset")
    loose().__enter__()
    res = []; cres = []; lock = threading.Lock(); errs = []
    clock = [1000]
    def tk():
        with lock: clock[0] += 1; return clock[0]
    def w(i):
        try:
            rid = "r%d" % (1 + i % 3); ex = {"second_restaurant_id": "r%d" % (1 + (i + 1) % 3)} if i % 3 == 0 else None
            at = tk()
            r = place(at, rid=rid, drop=(12 + i % 7, 12 + i % 5), price=3000 + 7 * i, cust=1 + i % 2, extra=ex)
            with lock: res.append((r, 1 + i % 2))
            if r[0] == 201 and i % 2 == 0:
                c = cancel(r[1]["order"]["order_id"], tk(), token=utok(1 + i % 2))
                with lock: cres.append((r[1]["order"]["order_id"], c))
        except Exception as e:
            with lock: errs.append(repr(e))
    def t_():
        try: tick(tk())
        except Exception as e:
            with lock: errs.append(repr(e))
    ts = [threading.Thread(target=w, args=(i,)) for i in range(120)] + [threading.Thread(target=t_) for _ in range(10)]
    for k in range(0, len(ts), 40):
        [t.start() for t in ts[k:k + 40]]; [t.join() for t in ts[k:k + 40]]
    need(not errs, "connection-level failures: %s" % errs[:2])
    # a cancel sent after its own order's response can still be stale (another thread's later at already accepted): only 200 / 409 are allowed
    codes = {c[1][0] for c in cres}
    need(codes <= {200, 409}, "cancel statuses %s" % sorted(codes))
    for oid, c in cres:
        if c[0] == 409: need(c[1]["error"]["code"] in ("too_late", "stale_time"), "409 code %s" % (c[1],))
    ods = []; q = "/orders?limit=200"
    while True:
        j = call("GET", q, token=OPS)[1]; ods += j["orders"]
        if not j["has_more"]: break
        q = "/orders?limit=200&after=" + j["orders"][-1]["order_id"]
    canc = [o for o in ods if o["status"] == "cancelled"]
    need(all(o["courier_id"] is None and o["dispatched_at"] is None and o["cancelled_at"] is not None for o in canc), "a cancelled order has a courier or a dispatch time: %s" % [o for o in canc if o["courier_id"]][:1])
    need({o["order_id"] for o in canc} == {oid for oid, c in cres if c[0] == 200}, "cancelled orders = orders whose cancel answered 200")
    need(summ()[1]["cancelled"] == len(canc) and summ()[1]["accepted"] == len(ods), "summary %s vs %d cancelled of %d" % (summ()[1], len(canc), len(ods)))
    cs = call("GET", "/couriers", token=OPS)[1]["couriers"]
    held = [o for c in cs for o in c["order_ids"]]
    need(len(held) == len(set(held)), "an order is held by two couriers")
    need(all(len(c["order_ids"]) <= c["capacity"] for c in cs), "capacity exceeded")
    need(not set(held) & {o["order_id"] for o in canc}, "a cancelled order is held by a courier")
    for o in ods:
        if o["status"] == "dispatched": need(o["order_id"] in [x for c in cs for x in c["order_ids"]], "dispatched order %s not held by any courier" % o["order_id"])
