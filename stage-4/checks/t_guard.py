"""R1.guard-*: dispatch guard (capacity, order pending, no order twice), route guard (exact stop set, pickup<dropoff, on-its-way first stop,
one route per courier) and overdue guard (§1.4) with a test-only adversarial policy (see guard/run-guard.sh). Skipped in the ordinary run."""
import os
from lib import *
from t_sim2 import Sim2
from t_sim3 import Sim3, TR1

def need_mode(m):
    if os.environ.get("GUARD_RUN") != m:
        raise Skip("needs the scratch service of checks/guard/run-guard.sh (GUARD_RUN=%s)" % m)

@check("R1.guard-bad-capacity-routes-days", "§1.2/§1.3 + Routes: with a policy offering illegal dispatches and routes, no response contains them (every response replayed: capacity, exact stops, pickup<dropoff, on-its-way first stop) and the day stays consistent")
def _():
    need_mode("bad")
    Sim2(41, [1, 2, 3, 4, 2, 1], norders=70, day=2200).run()
    Sim2(42, [4, 3], norders=60, day=2000, spread=20).run()
    Sim2(43, [1, 1, 1], norders=40, day=2000).run()

@check("R1.guard-bad-burst-replay", "§1.1-1.3 (R1-8) burst: 50 orders at once, then ticks and deliveries, every response replayed")
def _():
    need_mode("bad")
    reset_ = reset_body(ncouriers=6, caps=[1, 2, 3, 4, 1, 2])
    need(call("POST", "/_test/reset", reset_)[0] == 204, "reset")
    for i in range(50):
        r = place(500 + i // 10, rid="r%d" % (1 + i % 3), drop=(11 + i % 5, 12 + i % 3), cust=1 + i % 2)
        need(r[0] in (201, 409), r[1])
    for t in (600, 660, 720):
        need(tick(t)[0] == 200, "tick")
    for c in range(1, 7):
        cur = get_courier(c)[1]
        need(len(cur["order_ids"]) <= cur["capacity"], "courier %s holds %d of %d" % (c, len(cur["order_ids"]), cur["capacity"]))

@check("R1.guard-stuff-capacity", "§1.2/§1.3 a policy that gives every pending order to one courier: the courier never holds more than its capacity")
def _():
    need_mode("stuff")
    for caps in ([1, 1, 1], [2, 1, 4], [4, 4]):
        need(call("POST", "/_test/reset", reset_body(ncouriers=len(caps), caps=caps))[0] == 204, "reset")
        for i in range(12):
            r = place(100 + i, rid="r1", drop=(11 + i % 4, 12), cust=1 + i % 2)
            need(r[0] in (201, 409), r[1])
            for c in call("GET", "/couriers", token=OPS)[1]["couriers"]:
                need(len(c["order_ids"]) <= c["capacity"], "courier %s holds %d of capacity %d" % (c["courier_id"], len(c["order_ids"]), c["capacity"]))
        for t in (200, 260):
            tick(t)
            for c in call("GET", "/couriers", token=OPS)[1]["couriers"]:
                need(len(c["order_ids"]) <= c["capacity"], "after tick: courier %s holds %d of capacity %d" % (c["courier_id"], len(c["order_ids"]), c["capacity"]))

@check("R1.guard-otw-first-stop-kept", "§Routes (explicit) a policy that returns, for a courier on its way, a legal route whose first stop differs: no response contains that route and the courier's next stop is unchanged (replay: between a response that leaves a courier with a route and its report of that stop, every route item naming it starts with that stop)")
def _():
    need_mode("otw")
    Sim2(61, [4, 3, 2, 4], norders=60, day=2200).run()
    Sim2(62, [4, 4], norders=50, day=2000, spread=15).run()
    Sim2(63, [2, 2, 3], norders=40, day=2000).run()
    reset_ = reset_body(ncouriers=3, caps=[4, 3, 2])
    need(call("POST", "/_test/reset", reset_)[0] == 204, "reset")
    for i in range(14):
        r = place(300 + i, rid="r%d" % (1 + i % 3), drop=(11 + i % 5, 12 + i % 3), cust=1 + i % 2)
        need(r[0] in (201, 409), r[1])
        if i % 3 == 2: need(tick(301 + i)[0] == 200, "tick")

@check("S3guard.offshift-never-dispatched", "Shifts (stage 3): with a policy that dispatches to couriers whether or not they are on shift, no response dispatches to a courier off shift at the request's at (lib.replay on every response), and the days stay consistent")
def _():
    need_mode("offshift")
    Sim3(81, [2, 3, 1, 2], norders=70, day=2600, shifts=[(0, 1200), (900, 2200), None, (1500, 10 ** 6)]).run()
    Sim3(82, [4, 2], norders=50, day=2400, shifts=[(300, 1300), (1000, 3000)], traffic=TR1, late=0.3, sched=0.3).run()

@check("S3guard.hold-shifts-overdue-guard", "§1.4 + Shifts (stage 3): with a policy that holds everything, the overdue guard alone dispatches to idle couriers ON SHIFT only (invariant 4 counts only couriers on shift; nothing dispatches off shift)")
def _():
    need_mode("hold")
    Sim3(83, [1, 2, 3, 1], norders=45, day=2200, shifts=[(0, 1000), None, (800, 2500), (1500, 10 ** 6)], late=0.2).run()

@check("R1.guard-hold-days", "§1.4 With a policy that holds every order, no response leaves a courier holding nothing while an accepted order is undispatched past its promised_by (overdue guard alone)")
def _():
    need_mode("hold")
    Sim2(51, [1, 2, 3, 1], norders=45, day=2200).run()
    Sim2(52, [1], norders=14, day=2000).run()

# ---- stage 4 (one mode per rule; see guard/GUARD-MODES.md)
from t_sim4 import run_sim4, used

@check("S4guard.notplaced-never-dispatched", "Cancellations/Offline (stage 4): with a policy that offers orders that are no longer placed (cancelled, already dispatched) to couriers with room, on shift and online, no response dispatches them (replay: placed-only dispatch, cancelled never dispatched) and the days stay consistent")
def _():
    need_mode("notplaced")
    s = run_sim4(101, [2, 3, 1, 2], norders=90, day=2400, pcancel=0.5, poff=0.05, pundo=0.1, ptwo=0.2)
    used(s, ncancel=8)
    s = run_sim4(102, [1, 2], norders=60, day=2200, pcancel=0.6, poff=0.0, pundo=0.15, ptwo=0.2, late=0.3)
    used(s, ncancel=5)

@check("S4guard.offline-never-dispatched", "Couriers going offline (stage 4): with a policy that dispatches to offline couriers first (on shift, with room), no response dispatches to an offline courier (replay) and invariant 4 does not count one")
def _():
    need_mode("offline")
    s = run_sim4(103, [2, 3, 2, 2, 1, 3], norders=100, day=2400, pcancel=0.1, poff=0.3, pundo=0.0, ptwo=0.2)
    used(s, noff=2)
    s = run_sim4(104, [3, 3, 2, 1], norders=80, day=2400, pcancel=0.1, poff=0.25, pundo=0.1, ptwo=0.2, shifts=[(0, 1800), None, (600, 10 ** 6), None])
    used(s, noff=1)

@check("S4guard.mustart-after-undo", "Undo (stage 4): with a policy that answers an undo with a legal route whose first stop is not the stop taken back, no response routes the courier first to anything else (replay: must_start)")
def _():
    need_mode("mustart")
    s = run_sim4(105, [3, 2, 4], norders=100, day=2400, pcancel=0.0, poff=0.0, pundo=0.5, ptwo=0.4)
    used(s, nundo=10)
    s = run_sim4(106, [4, 4], norders=80, day=2300, pcancel=0.0, poff=0.0, pundo=0.5, ptwo=0.3, late=0.2, traffic=TR1)
    used(s, nundo=8)

@check("S4guard.dropbefore-two-restaurant", "Two-restaurant orders (stage 4): with a policy that offers routes placing the dropoff between the two pickups, no response contains one (replay: dropoff after both pickups)")
def _():
    need_mode("dropbefore")
    s = run_sim4(107, [4, 3, 2], norders=90, day=2400, pcancel=0.0, poff=0.0, pundo=0.1, ptwo=0.8)
    used(s, ntwo=30)
    s = run_sim4(108, [4, 4], norders=70, day=2300, pcancel=0.1, poff=0.0, pundo=0.0, ptwo=0.9, sched=0.3)
    used(s, ntwo=30)

@check("S4guard.hold-overdue-guard", "§1.4 (stage 4): with a policy that holds everything, the overdue guard alone dispatches, to idle couriers ON SHIFT and NOT OFFLINE, never a cancelled order (cancelled orders and offline couriers do not count for invariant 4)")
def _():
    need_mode("hold")
    s = run_sim4(109, [1, 2, 3, 1, 2], norders=60, day=2400, pcancel=0.3, poff=0.2, pundo=0.1, ptwo=0.2, shifts=[(0, 1000), None, (800, 2500), (1500, 10 ** 6), None])
    used(s, ncancel=3)
