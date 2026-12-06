# Builder B design notes — stage 3 (domain.py, validate.py, money.py, traffic.py)

Stage-2 notes (factory/stage-2/design-b.md) still hold except where changed here.

## v3 state document — `State.to_doc()` (Builder A wraps it as `dispatch-export-v3`)
Same keys as v2 plus:
- `"traffic"`: `[{"from": int, "seconds_per_block": 5..120}, ...]` (first `from` 0, strictly rising; always present, default `[{"from":0,"seconds_per_block":20}]`).
- courier: `"shift": {"start","end"} | null`, `"last_report_at": int | null` (the `at` of its most recent accepted report, either event; null before the first).
- order: `"scheduled_for": int | null` (internal record and public object both carry it); `ready_at = scheduled_for` when set; `promised_by = ready_at + travel(restaurant, dropoff, ready_at) + 900`.
- `max_at` is the highest accepted `at` (never lowered by a late report).
`from_doc` requires exactly these keys. Converting v1 → v2 → v3 (compat.py, Builder A): add `traffic` default, courier `shift: null`, `last_report_at: null`, order `scheduled_for: null`.

## Delta v3
`{"orders","couriers" (full records incl. shift,last_report_at),"ledger","plans","max_at","next_seq"}`; `max_at` in a delta = max(old max_at, request `at`) (a late report does not lower it).

## Rendering and `eta` (Builder A's `eta.py`)
- Public order object = stage-2 fields + `"scheduled_for"` + `"eta"`.
- `eta` for orders with status `dispatched`/`picked_up` comes from `eta.etas(state, courier_ids) -> {oid: eta}` (A). It reads, on the state: `state.couriers[cid]` (`location`, `leave_at`, `route`, `order_ids`), `state.orders[oid]` (`restaurant_id`, `dropoff`, `ready_at`), `state.restaurants[rid]` (`x`,`y`), `state.traffic` (table), `state.max_at`; use `app.traffic.travel(a, b, t, table)` with `t` = departure time. `leave_at` is the time the courier set out for `route[0]` from `location` (see below).
- Rendered by `place_order` (after its dispatches), `get_order`, `list_orders` (one `etas` call per page for the couriers of the page's in-flight orders). Orders in other statuses: `null`. If `app/eta.py` does not exist yet, `eta` is `null` (temporary ImportError fallback).

## Late reports
- Stale rule for reports only: `409 stale_time` iff `at < courier.last_report_at`, or (`picked_up` and the order is known and has a `dispatched_at` and `at < dispatched_at`). Both checked at the stale step, before `wrong_order`. A report with `at >= max_at` is ordinary (raises `max_at`).
- Effects at its own `at`: `picked_up_at`/`delivered_at = at`, courier located at the stop, `last_report_at = at`. Pay, ledger append order, value as before.
- `T = max(max_at, at)` is the time of the response's decisions: view `at` = view `max_at` = `T`; dispatches have `dispatched_at = T`; the reporter's `leave_at = T` (None if its route is now empty); on-shift tests and overdue tests use `T`; event `at` = the report's own `at`.

## Shifts, scheduled orders, guards
- Courier `shift` `{start,end}`, `0 <= start < end`; on shift at `t` iff no shift or `start <= t < end`.
- Dispatch guard adds: courier on shift at `T`. Overdue guard: only idle couriers on shift at `T`, nearest by `travel(location, restaurant, T)` (tie lowest id).
- `POST /orders` `scheduled_for`: int (not bool, not null), `>= at + prep_seconds` else 422.

## Policy view v3 (adds to stage-2 view)
`view["traffic"]` (table), `view["max_at"]` (= `view["at"]`, see Late reports), courier `"shift"` (dict or None) and `"last_report_at"` (int or None), order `"scheduled_for"` (int or None; also in `event["order"]`).
Courier public record gains `"shift"` (null without one).
