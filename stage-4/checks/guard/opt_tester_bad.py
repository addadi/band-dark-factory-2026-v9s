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
GUARD_MODE=notplaced (stage 4): holds each pending order for a few decisions (so customers can cancel it), then dispatches it legally; meanwhile offers, to a courier with room,
                 on shift and online, orders that are no longer placed (cancelled, or already dispatched): only the "order must be placed" rule can refuse them.
GUARD_MODE=offline (stage 4): dispatches every pending order to a courier on shift with room, offline couriers FIRST: only the "not offline" rule can refuse them.
GUARD_MODE=mustart (stage 4): in the decision for an undo, offers for the courier a legal permutation of its route whose first stop is not the first one (not the taken-back stop).
GUARD_MODE=dropbefore (stage 4): dispatches everything round-robin to couriers with room, and offers routes that put the dropoff of a two-restaurant order between its two
                 pickups (first stop unchanged): only the "dropoff after both pickups" rule can refuse them.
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
            if st["action"] in ("pickup", "second_pickup"): pos[(st["order_id"], st["action"])] = k
        for k, st in enumerate(cand):
            if st["action"] == "dropoff":
                for a in ("pickup", "second_pickup"):
                    if (st["order_id"], a) in pos and pos[(st["order_id"], a)] > k: ok = False
        if ok: return cand
    return None

_seen = set(); _age = {}

def _on_shift(c, at):
    sh = c.get("shift")
    return not sh or sh["start"] <= at < sh["end"]

def _drop_between(r):
    """a route that places the dropoff of a two-restaurant order before its later pickup stop, first stop unchanged"""
    for k, st in enumerate(r):
        if st["action"] != "dropoff": continue
        o = st["order_id"]
        P = [i for i, x in enumerate(r) if x["order_id"] == o and x["action"] in ("pickup", "second_pickup")]
        if not any(r[i]["action"] == "second_pickup" for i in P): continue
        t = max(P)
        if t >= 1 and k > t:
            return r[:t] + [st] + [x for i, x in enumerate(r[t:], t) if i != k]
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
    at = max(view.get("max_at") or 0, event.get("at") or 0)
    if MODE == "notplaced":
        for o in pend:
            _age[o] = _age.get(o, 0) + 1; _seen.add(o)
        gone = sorted(o for o in _seen if o not in pend)
        room = {c: cs[c]["capacity"] - len(cs[c]["order_ids"]) for c in ids}
        ok = [c for c in ids if not cs[c].get("offline") and _on_shift(cs[c], at)]
        for o in pend:
            if _age[o] < 6: continue
            for c in ok:
                if room[c] > 0: d.append([c, o]); room[c] -= 1; break
        for o in gone[:3]:
            for c in ok:
                if room[c] > 0: d.append([c, o]); bad += 1; break
        _hit(bad); return out
    if MODE == "offline":
        room = {c: cs[c]["capacity"] - len(cs[c]["order_ids"]) for c in ids}
        order = sorted(ids, key=lambda c: (not cs[c].get("offline"), c))
        for o in pend:
            for c in order:
                if room[c] > 0 and _on_shift(cs[c], at):
                    d.append([c, o]); room[c] -= 1
                    if cs[c].get("offline"): bad += 1
                    break
        _hit(bad); return out
    if MODE == "mustart":
        room = {c: cs[c]["capacity"] - len(cs[c]["order_ids"]) for c in ids}
        for o in pend:
            for c in ids:
                if room[c] > 0 and not cs[c].get("offline") and _on_shift(cs[c], at):
                    d.append([c, o]); room[c] -= 1; break
        if event["kind"] == "undo":
            for c in ids:
                r = cs[c]["route"]
                if len(r) >= 2 and not any(x[0] == c for x in d):
                    alt = _legal_other_first(r)
                    if alt: out["routes"][c] = alt; bad += 1
        _hit(bad); return out
    if MODE == "dropbefore":
        room = {c: cs[c]["capacity"] - len(cs[c]["order_ids"]) for c in ids}
        for o in pend:
            for c in ids:
                if room[c] > 0 and not cs[c].get("offline") and _on_shift(cs[c], at):
                    d.append([c, o]); room[c] -= 1; break
        for c in ids:
            alt = _drop_between(cs[c]["route"])
            if alt and not any(x[0] == c for x in d): out["routes"][c] = alt; bad += 1
        _hit(bad); return out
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
