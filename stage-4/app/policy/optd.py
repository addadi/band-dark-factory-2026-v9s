"""Candidate D (stage 4): the starting policy's insertion and acceptance, plus
- a congestion charge: when the fleet's mean busy backlog (plan end time minus waiting for
  ready times) exceeds B0 s, an insertion is charged MU agorot per busy second it adds;
- exact re-sequencing (optc) of the courier that took the new order and of the courier whose
  report this request is;
- hybrid (OPTD_HYBRID=1; off by default, measured worse on stage-4 days; computed per request): when the fleet is not congested a plan is
  re-sequenced only for a strict value gain; when congested, also for an earlier finish.
Offline and undo re-tries use the same charge."""
import os

from . import base, optc

MU = float(os.environ.get("OPTD_MU", "1"))
B0 = float(os.environ.get("OPTD_B0", "2000"))
HYBRID = os.environ.get("OPTD_HYBRID", "0") == "1"  # off: stage-4 lab tune 0.0983 vs 0.0847 on, held 0.0882 vs 0.0814


def decide(view, event, deadline=None, mu_on=True, hybrid=None):
    if "queues" in view:
        return base.decide(view, event, deadline)
    hybrid = HYBRID if hybrid is None else hybrid
    base.use_traffic(view.get("traffic"))
    dl = None if deadline is None else deadline - 0.05
    orders = dict(view["orders"])
    plans = base.current_plans(view)
    accept = None
    if event["kind"] == "order":
        order, orders, view = base.new_order(view, event)
    pres, backlog = base.prefixes(view, plans, orders)
    congested = backlog > B0
    mu = MU if (mu_on and congested) else 0.0
    strict = hybrid and not congested
    if event["kind"] == "order":
        best = base.best_insertion(view, order, orders, plans, dl, mu=mu, pres=pres)
        accept = base.accepts(best, order)
        if accept:
            plans[best[1]] = best[2]
            optc.improve(view, best[1], plans, orders, dl, strict)
    else:
        what, cid, out = base.left_orders(view, event, plans)
        if out:
            base.reinsert(view, plans, orders, out, dl, mu_fn=lambda p: mu)
        if (event["kind"] not in ("tick", "cancel") and cid in view["couriers"]
                and not view["couriers"][cid].get("offline")):
            optc.improve(view, cid, plans, orders, dl, strict)
    return base.finish(view, plans, orders, accept)
