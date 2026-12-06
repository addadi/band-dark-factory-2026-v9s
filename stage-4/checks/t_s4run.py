"""Stage 4 over a restart (§2): a day with a cancellation, a two-restaurant order, undo and offline survives an abrupt kill; stored responses repeat; the undo record,
the offline flag and the clock survive."""
import os
from lib import *
from t_compat4 import build_v4
from t_state import restart

@check("S4run.restart-keeps-cancel-offline-undo-two-restaurant", "§2 + stage 4: after an abrupt restart every view (orders, as_of, couriers, ledger, summary) is as before, stored responses (cancel, offline, undo, reports) repeat exactly, the undo record and the offline flag survive")
def _():
    if not os.environ.get("DISPATCH_RESTART_CMD"): raise Skip("set DISPATCH_RESTART_CMD")
    X = build_v4(); keys, c, off, two_o, cancelled, mx, snap = X["keys"], X["c"], X["off"], X["two_o"], X["cancelled"], X["mx"], X["snap"]
    before = snap()
    restart()
    after = snap()
    need(after == before, "views differ after the restart: %s" % [k for k in before if before[k] != after[k]])
    with quiet():
        for method, path, body, token, key, r in keys:
            r2 = call(method, path, body, token, headers={"Idempotency-Key": key})
            need(r2[0] == r[0] and r2[1] == r[1], "stored response for key %s repeated differently after the restart: %s vs %s" % (key, r2[1], r[1]))
    err(tick(mx - 1), 409, "stale_time")
    err(call("POST", "/couriers/c%d/reports" % c, {"event": "undo", "order_id": two_o["order_id"], "at": mx + 1}, ctok(c)), 409, "wrong_state")
    err(call("POST", "/couriers/c%d/reports" % off, {"event": "offline", "at": mx + 1}, ctok(off)), 409, "wrong_state")
    for t_ in range(mx + 60, mx + 1500, 300):
        for dd in tick(t_)[1]["dispatches"]:
            need(dd["courier_id"] != "c%d" % off, "dispatch to the offline courier after the restart")
    if cancelled:
        err(call("POST", "/orders/%s/cancel" % cancelled, {"at": mx + 5000}, utok(1)), 409, "too_late")

@check("S4run.restart-between-report-and-undo", "§2 + Undo: a restart between a report and its undo keeps the undo possible: the undo then takes back exactly that report (location, pay, ledger)")
def _():
    if not os.environ.get("DISPATCH_RESTART_CMD"): raise Skip("set DISPATCH_RESTART_CMD")
    from t_s4 import rst, undo, rep
    rst(ncouriers=1, locs=[(10, 12)])
    p = place(100, rid="r1", drop=(14, 12))
    need(p[0] == 201 and p[1]["dispatches"], "order dispatched at once")
    o = p[1]["order"]
    r1 = report(1, "picked_up", o["order_id"], o["ready_at"])
    need(r1[0] == 200, r1[1])
    r2 = report(1, "delivered", o["order_id"], o["ready_at"] + 80)
    need(r2[0] == 200, r2[1])
    led = call("GET", "/ledger", token=OPS)[1]
    need(len(led["entries"]) == 1, "one ledger entry")
    before = {"c": get_courier(1)[1], "o": get_order(o["order_id"])[1]}
    restart()
    need({"c": get_courier(1)[1], "o": get_order(o["order_id"])[1]} == before, "state differs after the restart")
    u = undo(1, o["order_id"], o["ready_at"] + 90)
    need(u[0] == 200, "undo after a restart: %s %s" % (u[0], u[1]))
    cr = u[1]["courier"]
    need(cr["delivered_count"] == 0 and cr["order_ids"] == [o["order_id"]] and cr["route"][0] == {"order_id": o["order_id"], "action": "dropoff"} and cr["location"] == {"x": 10, "y": 12}, "courier after the undo: %s" % cr)
    need(call("GET", "/ledger", token=OPS)[1]["entries"] == [], "ledger entry removed")
    r3 = report(1, "delivered", o["order_id"], o["ready_at"] + 100)
    need(r3[0] == 200, "delivered again: %s" % (r3[1],))
    e = call("GET", "/ledger", token=OPS)[1]["entries"]
    need(len(e) == 1 and e[0]["courier"] == led["entries"][0]["courier"], "re-delivery pays the same, not double: %s vs %s" % (e, led["entries"]))
