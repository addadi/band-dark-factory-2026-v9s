"""TEST-ONLY adversarial policy for stage 2 (never part of the product; copied into a scratch app by run-guard.sh).
Decision boundary v2: decide(view, event, deadline) -> {"accept", "plans", "dispatches": [[cid, oid]], "routes": {cid: [stops]}}.
GUARD_MODE=bad : accepts every order; dispatches legally AND offers every illegal dispatch (courier at capacity, unknown / already dispatched /
                 twice-named orders, unknown courier) and illegal routes (missing stops, dropoff before pickup, foreign orders, first stop changed
                 for a courier on its way, a stop duplicated).
GUARD_MODE=stuff: tries to give every pending order to the lowest-id courier regardless of capacity.
GUARD_MODE=otw : (H02) fills the lowest-id courier to capacity (so routes hold several orders), then offers for every courier on its way a LEGAL
                 permutation of its stops (same stop set, every pickup before its dropoff) whose first stop differs: only the on-its-way rule can refuse it.
GUARD_MODE=offshift: (stage 3) dispatches every pending order round-robin to every courier with room, on shift or not; counts the dispatches it offers to couriers
                 that are off shift at max(view max_at, event at): only the dispatch guard's "on shift" rule can refuse them.
GUARD_MODE=hold: holds everything (no dispatch, no routes): only the overdue guard (§1.4) may dispatch.
Counts the illegal items offered in $GUARD_HITS."""
import os

_dispatched = set()
HITS = os.environ.get("GUARD_HITS")
MODE = os.environ.get("GUARD_MODE", "bad")

def _hit(n):
    if HITS and n:
        with open(HITS, "a") as f: f.write("%d\n" % n)

def _legal_other_first(r):
    for i in range(1, len(r)):
        cand = [r[i]] + r[:i] + r[i + 1:]
        if cand[0] == r[0]: continue
        pos = {}
        ok = True
        for k, st in enumerate(cand):
            if st["action"] == "pickup": pos[st["order_id"]] = k
            elif st["order_id"] in pos and pos[st["order_id"]] > k: ok = False
        for k, st in enumerate(cand):
            if st["action"] == "dropoff" and st["order_id"] in pos and pos[st["order_id"]] > k: ok = False
        if ok: return cand
    return None

def decide(view, event, deadline):
    out = {"plans": {}, "dispatches": [], "routes": {}}
    if event["kind"] == "order": out["accept"] = True
    if MODE == "hold": return out
    pend = list(view["pending"])
    if event["kind"] == "order" and event.get("order") and event["order"]["order_id"] not in pend:
        pend.append(event["order"]["order_id"])
    cs = view["couriers"]
    ids = sorted(cs)
    d = out["dispatches"]; bad = 0
    if MODE == "offshift":
        at = max(view.get("max_at") or 0, event.get("at") or 0)
        room = {c: cs[c]["capacity"] - len(cs[c]["order_ids"]) for c in ids}
        for o in pend:
            for c in ids:
                if room[c] > 0:
                    sh = cs[c].get("shift")
                    if sh and not (sh["start"] <= at < sh["end"]): bad += 1
                    d.append([c, o]); room[c] -= 1; break
        _hit(bad); return out
    if MODE == "otw":
        room = {c: cs[c]["capacity"] - len(cs[c]["order_ids"]) for c in ids}
        for o in pend:                                  # fill couriers one after the other: routes with several orders
            for c in ids:
                if room[c] > 0:
                    d.append([c, o]); room[c] -= 1; break
        for c in ids:
            r = cs[c]["route"]
            if cs[c]["on_its_way"] and len(r) >= 2 and r[0] and not any(x[0] == c for x in d):
                alt = _legal_other_first(r)
                if alt: out["routes"][c] = alt; bad += 1
        _hit(bad); return out
    if MODE == "stuff":
        if len(pend) < 3: return out                     # hold until several are pending, then give them all to the lowest-id courier at once
        for o in pend:
            d.append([ids[0], o])
        bad += max(0, len(pend) - (cs[ids[0]]["capacity"] - len(cs[ids[0]]["order_ids"])))
        _hit(bad); return out
    room = {c: cs[c]["capacity"] - len(cs[c]["order_ids"]) for c in ids}
    k = 0
    for o in list(pend):                         # legal dispatches first, round robin over couriers with room
        for c in ids:
            if room[c] > 0:
                d.append([c, o]); room[c] -= 1; _dispatched.add(o); pend.remove(o); break
    legal = len(d)
    if d:
        full = [c for c in ids if len(cs[c]["order_ids"]) + sum(1 for x in d if x[0] == c) >= cs[c]["capacity"]]
        if full: d.append([full[0], "no-such-order"]); bad += 1
        c0, o0 = d[0]
        d.append([ids[-1], o0]); bad += 1                    # order twice
        d.append(["no-such-courier", o0]); bad += 1
    for o in sorted(_dispatched)[:2]:
        d.append([ids[0], o]); bad += 1                      # already dispatched
    # courier at capacity gets one more
    capped = [c for c in ids if cs[c]["capacity"] - len(cs[c]["order_ids"]) <= 0]
    if capped and (pend or _dispatched):
        d.append([capped[0], (pend or sorted(_dispatched))[0]]); bad += 1
    # illegal routes
    for c in ids[:3]:
        r = cs[c]["route"]
        if r:
            if cs[c]["on_its_way"] and len(r) >= 2:
                out["routes"][c] = list(reversed(r)); bad += 1    # changes the first stop of a courier on its way (or breaks pickup<dropoff)
            elif len(r) >= 1:
                out["routes"][c] = r[1:]; bad += 1                # a stop missing
    if len(ids) > 1 and not out["routes"].get(ids[-1]) and cs[ids[-1]]["route"]:
        out["routes"][ids[-1]] = cs[ids[-1]]["route"] + [{"order_id": "no-such-order", "action": "pickup"}]; bad += 1
    _hit(bad)
    return out
