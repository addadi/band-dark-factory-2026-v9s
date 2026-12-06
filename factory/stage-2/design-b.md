# Builder B design notes — stage 2 (domain.py, validate.py, money.py)

Stage-1 notes (factory/stage-1/design-b.md) still hold except where changed here.

## v2 state document — `State.to_doc()` (Builder A wraps it as `dispatch-export-v2`, `{"format","state","idem"}`)
```
{"restaurants": {rid: {"x","y","prep_seconds"}},
 "couriers": {cid: {"courier_id","token","capacity":1..4,"location":{x,y},
                    "order_ids":[oid,...],            # held, dispatch order
                    "route":[{"order_id","action":"pickup"|"dropoff"},...],
                    "leave_at": int|null,             # null iff route empty
                    "delivered_count": int}},
 "customers": {uid: token}, "ops_token": str,
 "orders": [ {order_id,customer_id,restaurant_id,dropoff,price,status,placed_at,ready_at,promised_by,
              courier_id,dispatched_at,picked_up_at,delivered_at, "pay": int} ... ],  # (placed_at, order_id) order
 "ledger": [ {order_id,courier_id,restaurant_id,price,restaurant,courier,platform} ... ],
 "plans": {cid: [stop,...]},      # the policy's own plans (non-empty only); may be {}
 "max_at": int, "next_seq": int}
```
- `pay` = accumulated shared-travel share of the order (int >= 0), kept on the order record, never in public output.
- `from_doc` requires exactly these keys; a v1 `state` doc must be converted by compat.py first.

## Converting a stage-1 state doc (compat.py, Builder A)
- courier: `capacity` 1; `to_pickup` (order o): `order_ids [o]`, `route [pickup o, dropoff o]`, `leave_at = dispatched_at`; `to_dropoff`: `order_ids [o]`, `route [dropoff o]`, `leave_at = order.picked_up_at`; `idle`: `order_ids []`, `route []`, `leave_at null`. Drop `status`, `order_id`, `dispatched_at`, `token` stays.
- order: add `pay`: 0 for placed/dispatched/picked_up (the remaining legs pay `10*blocks` exactly as stage 1 did); for delivered orders `10 * blocks(restaurant, dropoff)` (informational — from_doc does not recompute ledger from it).
- `queues` v1 → `plans: {}`. Ledger, `max_at`, `next_seq`, orders, restaurants, customers, ops_token unchanged.

## Delta v2 (journal)
`{"orders":{oid: full record incl. pay}, "couriers":{cid: full record}, "ledger":[new entries], "plans":{cid:[stops]} (changed couriers only, [] = remove), "max_at", "next_seq"}`.

## Domain decisions
- **Order of work per request**: stale_time → state checks → (report: apply the stop, pay the leg) → policy decision → guards (dispatch, route, overdue) → plans stored → `max_at`.
- **on_its_way** (view, route guard): route non-empty *before* this response and this request is not that courier's own report.
- **leave_at**: set to the response's `at` whenever a courier's own report is applied (None if the route is then empty), and when a dispatch gives an empty-route courier its first route. Unchanged otherwise.
- **Shared pay**: at an accepted report for stop S, `blocks = dist(location, S)`, `n` = held orders already picked up (before S applies); each gets `10*blocks//n` into `pay`; then S applies (a pickup puts the order on board, a delivery pays `courier = min(600 + pay, price − restaurant)`). Leaving idle with nothing on board pays nothing.
- **Route guard**: a policy route is applied iff it is exactly the stops the courier's held orders (after this response's dispatches) still need, each pickup before its dropoff, and, when on its way, starts with the current first stop. Else dropped silently. `routes` in the response = the applied policy routes only (dispatches append automatically), sorted by courier_id.
- **Plans** are sanitised after every response: a stop of order o stays in courier c's plan iff o is pending, or held by c.
- **Last-resort decision**: if the selected policy and base both raise, a tiny domain-internal decision (accept when any courier has room, dispatch pending to couriers with room, nearest first) answers, so a policy defect never yields a 500.
- Courier public record key order: courier_id, status, location, order_id, delivered_count, capacity, order_ids, route.
- `State.list_couriers() -> (200, {"couriers":[...]})`, courier_id order; server route `GET /couriers` is ops-only (Builder A).
- `validate.reset` accepts courier `capacity` (int 1..4, not bool), default 1 in the normalised body.

## S1 latency investigation (stage 2, 16:36) — phase of the slow requests
Setup: stage-2 tree at 3769deb (A's server unchanged), my port 19310, simulator day make_day(7, stage=2, orders=5000, couriers=200, restaurants=300) over HTTP, server wrapped (not committed, /var/tmp/sx-builder-b/prof_main.py) to time `Service.handle` and the phases `_view/_decide/_settle/_delta` and every `gc` collection.
- Without change: slowest requests 117–154 ms; in each, one phase was inflated at random (`_view` 151 ms, `_settle` 134 ms, `_decide` 130 ms) while the same phase is 1–5 ms normally. The gc callback shows **generation-2 collections of 110–151 ms** (top eight all gen 2, 32903 collections). The stall is Python's full garbage collection over a large heap (state, journal idem store, deltas), landing in whichever phase runs.
- With `gc.set_threshold(700, 10, 1000000)` (gen-2 effectively off; gen 0/1 stay on): same day, same value (41370070), slowest request 32.6 ms (a policy-heavy `POST /orders`), top gc pause 3.7 ms, server RSS 75 MB.
- Lock wait, journal write and JSON encode are not in the top requests (domain phases sum to the request time).
Recommendation (Builder A's `main.py`): `gc.set_threshold(700, 10, 1000000)` at start (and optionally `gc.freeze()` after the journal load).
