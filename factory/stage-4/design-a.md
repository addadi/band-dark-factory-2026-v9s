# Builder A design (stage 4) — rule tables for my slices

Slices: A1 cancel route (`server.py`) + `as_of` (`history.py`) + `eta.py`; A2 compat (`compat.py`, `store.py`: v1/v2/v3 → v4, export `dispatch-export-v4`); A3 console (`console.html`, `demo/`). RUN.md now builds `dispatch-s4` from `stage-4`. Unit tests in `stage-4/tests/a/`, written before the code.

## A1a — cancel route (`server.py`)
`POST /orders/{id}/cancel`, role customer. Order of checks (§4): token → role (only a customer; courier/ops 403) → path id (unknown order **or another customer's** → 404) → body (`{"at": int}` only, via B's validator) → Idempotency-Key (1..200) → repeated key (same fp → stored response; other body or path → 409 idempotency_key_reuse) → domain (`stale_time`, then `too_late` unless `placed`). Success `200 {"order","dispatches","routes"}`. `GET /orders?status=cancelled` passes through B's `orders_query`.

## A1b — `as_of` for an order (`history.order_as_of(order, t, returns)`)
`returns` = B's internal per-order list `{courier_id, dispatched_at, returned_at}` (every time the order went back to placed). An event "at time x" is visible iff `x <= t`; a dispatch is active iff `dispatched_at <= t < returned_at` (an undo/offline changes things at its own `at`).
| field | rule at `t` |
|---|---|
| order placed after t | 404 |
| `cancelled_at` | null if `> t` |
| dispatch (`courier_id`, `dispatched_at`) | the active dispatch (returns entry or the current one), else null/null |
| `picked_up_at`, `second_picked_up_at`, `delivered_at` | null if `> t` (an undone report's stop is simply not in the record) |
| `status` | cancelled if `cancelled_at<=t`; else delivered if `delivered_at<=t`; else picked_up if `picked_up_at<=t` and (no second restaurant or `second_picked_up_at<=t`); else dispatched if a dispatch is active; else placed |
| `eta` | null |
`as_of` for the summary: `accepted` = placed by t; `cancelled` = `cancelled_at<=t`; `delivered` and the totals = ledger entries of orders delivered by t (restaurant total = `restaurant + second_restaurant`); value per order placed by t: 0 if cancelled by t; `order_value` if delivered by t; `−floor(price/2)` if undelivered and `t > promised_by+1800`; else 0.

## A1c — `eta.py`
Stops `pickup` (restaurant, `ready_at`), `second_pickup` (second restaurant, `second_ready_at`), `dropoff`; every stop made no earlier than the highest accepted `at` (stage 3). After an undo the state already holds the pre-report location and `leave_at` = the undo's `at`, so the walk starts there.

## A2 — compat
v1 → v2 → v3 → v4 chain; v4 adds per order `cancelled_at`, `second_restaurant_id`, `second_ready_at`, `second_picked_up_at` null and `returns` []; per courier `offline` false, undo record null, `must_start` null; per ledger entry `second_restaurant_id` null, `second_restaurant` 0 (exact shape: `factory/stage-4/design-b.md`). Stored responses byte-exact; anything else 422.

## A3 — console
`orders-status` gets a sixth option `cancelled`; a `second_pickup` stop renders as `second_pickup o4` (class like `pickup`); `summary-cancelled` (plain integer) beside the other four tiles; `cancelled` badge. Stage 1–3 states, testids and formatting unchanged.
