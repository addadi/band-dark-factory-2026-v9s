"""TEST-ONLY adversarial policy (never part of the product; copied into a scratch app by run-guard.sh).
Mode (env GUARD_MODE): "bad" (default) -> after one valid dispatch, adds every kind of illegal dispatch and garbage queues;
"hold" -> holds every order (no dispatch, empty queues): only the overdue guard (§1.4) may dispatch.
Counts the illegal items it emitted in $GUARD_HITS (a file) so the runner can prove they were offered."""
import os

_dispatched = set()      # orders this policy has validly dispatched (so it can name them again)
HITS = os.environ.get("GUARD_HITS")
MODE = os.environ.get("GUARD_MODE", "bad")

def _hit(n):
    if HITS and n:
        with open(HITS, "a") as f:
            f.write("%d\n" % n)

def decide(view, event, deadline):
    out = {"queues": {}, "dispatches": []}
    if event["kind"] == "order":
        out["accept"] = True
    if MODE == "hold":
        return out
    pend = dict(view["pending"])
    if event["kind"] == "order" and event.get("order"):
        pend.setdefault(event["order"]["order_id"], event["order"])
    pend_ids = sorted(pend)
    idle = sorted(c for c, v in view["couriers"].items() if v["status"] == "idle")
    busy = sorted(c for c, v in view["couriers"].items() if v["status"] != "idle")
    d = out["dispatches"]
    bad = 0
    if idle and pend_ids:                       # one legal dispatch first
        d.append([idle[0], pend_ids[0]]); _dispatched.add(pend_ids[0])
        if len(idle) > 1 and len(pend_ids) > 1:
            d.append([idle[1], pend_ids[1]]); _dispatched.add(pend_ids[1])
    legal = len(d)
    if busy and pend_ids:
        d.append([busy[0], pend_ids[-1]]); bad += 1            # busy courier
    if idle:
        d.append([idle[-1], "no-such-order"]); bad += 1       # unknown order
        for o in sorted(_dispatched)[:2]:
            d.append([idle[-1], o]); bad += 1                 # already-dispatched order
    if idle and pend_ids:
        d.append([idle[0], pend_ids[-1]]); bad += 1           # same courier twice
        if len(idle) > 1:
            d.append([idle[-1], pend_ids[0]]); bad += 1       # same order twice
    d.append(["no-such-courier", pend_ids[0] if pend_ids else "x"]); bad += 1   # unknown courier
    # garbage queues: dispatched / unknown ids and unknown courier
    out["queues"] = {c: [o for o in sorted(_dispatched)[:1]] + ["no-such-order"] for c in idle[:2]}
    out["queues"]["no-such-courier"] = pend_ids[:1]
    _hit(bad)
    return out
