# Builder B design notes — stage 4 (domain.py, validate.py, money.py)

Stage-3 notes (factory/stage-3/design-b.md) hold except where changed here.

## v4 state document (`State.to_doc()`; A wraps it as `dispatch-export-v4`)
Same top-level keys as v3 (`traffic` etc.). Changes:
- order record (public fields + internal): public = v3 fields + `cancelled_at`, `second_restaurant_id`, `second_ready_at`, `second_picked_up_at` (all null for a plain order; `status` also `cancelled`). Internal: `pay` (int) and **`dispatch_log`**: `[[courier_id, from_at, to_at|null], ...]`, one entry per dispatch of the order, in time order; `from_at` = `dispatched_at` at that time, `to_at` = the `at` at which the order went back to `placed` (offline / undo) or null while the entry is open. The last entry is open iff the order is dispatched/picked_up/delivered now. **A (`history.py`): as-of t, an order is dispatched iff an entry has `from_at <= t` and (`to_at` null or `t < to_at`): `courier_id`/`dispatched_at` come from that entry, else `placed` with both null. `picked_up_at`, `second_picked_up_at`, `delivered_at` come from the final record (an undone stop was never made).** `cancelled_at` null as of t if `cancelled_at > t`; the status as of t then follows the dispatch entries (a cancelled order was `placed` when cancelled, possibly with earlier closed entries).
- courier record: v3 + `offline` (bool) and `undo` (the undo record: null, or `{"event": "picked_up"|"second_picked_up"|"delivered", "order_id", "location": {x,y} before the report, "pay": {order_id: share added by the report}, "index": position in `order_ids` it had (delivered only, else null), "since": [order ids dispatched to this courier after the report, in the report's response or later]}`). Any later accepted report of the courier (stop, offline, undo) replaces or clears it. `must_start` is not stored: a courier with a route is "on its way" except for its own offline / stop report, so after an undo the route (starting with the taken-back stop) is simply fixed.
- ledger entry: v3 + `second_restaurant_id` (null) and `second_restaurant` (0). `restaurant + second_restaurant = floor(price*70/100)`; `second_restaurant = floor(that/2)` for two-restaurant orders, 0 otherwise.
- stop kinds `pickup`, `second_pickup`, `dropoff`. A held order's stops: `pickup` unless `picked_up_at`, `second_pickup` iff `second_restaurant_id` and no `second_picked_up_at`, `dropoff` always; both pickups before the dropoff, pickups in either order.
- v3 → v4 (compat.py): order `cancelled_at`/`second_*` null, `dispatch_log` = `[]` if not dispatched/delivered-less… exactly: `[[courier_id, dispatched_at, null]]` if the order has a courier_id (dispatched, picked_up or delivered), else `[]`; courier `offline` false, `undo` null; ledger entries `second_restaurant_id` null, `second_restaurant` 0.
- `from_doc` requires exactly these keys.

## Delta v4
v3 delta + `"ledger_remove": [order_id, ...]` (entries an undo removed; applied before the appended `ledger` entries). Orders and couriers are full records. `pending` is rebuilt from statuses and kept in order-list order.

## Functions A calls (server.py)
- `State.cancel_order(order_id, body)` with `body = validate.cancel(raw)` (= `{"at": int}`); returns `(200, {"order","dispatches","routes"}, delta)`. Server order: token, role customer, path ids (`has_order`, `order_owner` → 404), body (`validate.cancel`), idempotency, then `cancel_order` (stale_time, then `409 too_late` unless `placed`).
- `State.report(courier_id, body)` with `validate.report(raw)`: `{"event", "order_id" (None for offline), "at"}`; events `picked_up`, `second_picked_up`, `delivered`, `offline`, `undo`.
- Public order object also: `cancelled_at`, `second_restaurant_id`, `second_ready_at`, `second_picked_up_at`; public courier record also `offline`. `summary()` has `cancelled`.
- `eta` (A): stops incl. `second_pickup` (restaurant `second_restaurant_id`, wait for `second_ready_at`); after an undo `leave_at` = undo `at`, `location` = pre-report location.

## Rule tables (each cell has a unit test)
Report refusal order (R4-1/R4-2), after token/role/path/body validation:
| event | validation 422 | stale_time | wrong_state | wrong_order | not_ready |
|---|---|---|---|---|---|
| picked_up, second_picked_up, delivered | order_id str | at < last_report_at; picked_up/second_picked_up: known order with dispatched_at > at | stop not first of route | courier does not hold order (checked first, before wrong_state) | pickup `at < ready_at`; second `at < second_ready_at` |
| offline | order_id present, or any unknown field | at < max_at | already offline | – | – |
| undo | order_id missing | at < max_at | `undo` record null (no report / last report offline or undo) | order_id != record's order | – |
Order of checks for stop reports: stale_time, wrong_order, wrong_state, not_ready (stage 2/3). A late `second_picked_up` follows the late `picked_up` rules.

Effects:
| request | effect |
|---|---|
| cancel (order `placed`) | status `cancelled`, `cancelled_at = at`, leaves `pending`/plans; decision made at `at` (event kind `cancel`); never dispatched again; value 0 |
| cancel (other status, incl. cancelled) | 409 `too_late`, nothing changes |
| second_picked_up | `second_picked_up_at = at`; courier at the second restaurant; order `picked_up` iff both pickups made |
| picked_up | `picked_up_at = at`; courier at restaurant 1; order `picked_up` iff no second pickup left |
| pay | at a stop report, orders on board = held orders with either pickup made before this report; each gets `10*blocks//n` for the leg location→stop |
| delivered | ledger entry (second part), `delivered_count += 1` |
| offline | `offline = true`; held orders with no pickup made go back to `placed` (courier/dispatched_at null, stops leave route, `dispatch_log` entry closed at `at`); other orders and route kept; `leave_at = at` if route non-empty; undo record cleared; the courier may have its remaining stops reordered in this response |
| undo | taken-back stop first in route again; order's time field null, status recomputed; delivered: ledger entry removed, `delivered_count -= 1`, order back in `order_ids` at `index`; recorded pay taken off; location = pre-report; orders in `since` go back to `placed`; `leave_at = at`; route is fixed (starts with the stop) in this response; undo record cleared |
Every report sets `last_report_at = at` (offline, undo included).

Guards (service-side, independent of the policy), in `_settle`:
- dispatch: order is `placed` (pending), not named twice, courier exists, has capacity, on shift at T, **not offline**.
- route: stops well-formed (incl. `second_pickup`), exactly the held orders' remaining stops, pickups before dropoff, a courier with a route (not the reporter for offline / stop reports) keeps its first stop.
- overdue: pending orders with `promised_by <= T`, earliest first, go to the **lowest `courier_id`** among idle couriers on shift at T and not offline (spec starting policy; stage 3 used nearest).
- an offline courier's plan keeps only stops of orders it holds.

## Policy view v4 (adds to v3)
- order (view `orders`, `event["order"]`): `second_restaurant_id`, `second_ready_at`; view orders also `picked_up` (first-restaurant stop made), `second_picked_up` (bool, False if no second restaurant), `on_board` (either pickup made).
- courier: `offline`.
- event kinds: `order`, `report` (picked_up/delivered), `second_picked_up`, `offline`, `undo`, `cancel`, `tick`. `report`/`second_picked_up`/`offline` carry `courier_id` (that courier may be reordered); `undo` carries `courier_id` but the courier counts as on its way; `offline`/`undo` also carry `returned` (ids that went back to `placed`, already in `view["pending"]`), `cancel` carries `order_id` (already gone from `pending`).
- `view["pending"]`: placed orders in order-list order.
